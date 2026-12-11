"""
ACP Agent Workspace (Settings > Agent + AgentPanel + AcpClient + AgentService).

TIER: core

Covers:
  1. AcpPresets: built-in presets (qodercli/codebuddy/opencode/claude/custom),
     executable resolution, Editor MCP spec discovery.
  2. EditorSettings + settings.* ops: agent.acp.* defaults, coercion/fallbacks,
     persistence round-trip.
  3. End-to-end ACP subprocess protocol against temporary mock server:
     ping, connect, mcpServers fallback, streaming updates (thought / tool_call /
     message_chunk), reverse session/request_permission (ask vs auto_all),
     config/mode/model switches, cancel, new_session, clean ThreadRegistry exit.
  4. UI registration & headless ImGui smoke (including 0x0 clipped resize frames).

Run: python Utils/Dev/test_runner.py --only agent_acp
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import textwrap
import time
from contextlib import contextmanager
from pathlib import Path

_d = os.path.dirname(os.path.abspath(__file__))
while _d and not os.path.exists(os.path.join(_d, "_path_setup.py")):
    _d = os.path.dirname(_d)
if _d:
    sys.path.insert(0, _d)
    import _path_setup  # noqa: F401
ROOT = os.path.dirname(_d)

# Isolate EditorSettings before importing any editor module.
_TMP = tempfile.mkdtemp(prefix="mge_agent_acp_")
os.environ["MGE_EDITOR_SETTINGS"] = os.path.join(_TMP, "settings.json")

from Application.Core.ThreadRegistry import ThreadRegistry  # noqa: E402
from Application.Editor.Agent import (  # noqa: E402
    BUILTIN_PRESETS,
    PRESET_IDS,
    STARTER_IDS,
    AcpClient,
    AgentService,
    build_editor_mcp_server,
    build_workspace_preamble,
    compose_first_turn_prompt,
    discover_presets,
    get_preset,
    resolve_command,
    resolve_launch_spec,
)
from Application.Editor.EditorSettings import DEFAULTS, EditorSettings  # noqa: E402
from Application.Editor.I18n import get_language, set_language  # noqa: E402
from Application.Editor.Services.LiveCommandServer import LiveCommandServer  # noqa: E402
from Application.Editor.UI.UIManager import UIManager  # noqa: E402
from Application.Editor.UI.panels.AgentPanel import AgentPanel, _starter_prompt, _starter_title  # noqa: E402
from Application.Editor.UI.panels.SettingsPanel import SettingsPanel, _draw_agent_page  # noqa: E402

_RESULTS = {"pass": 0, "fail": 0}


def check(label: str, cond: bool, detail: str = "") -> None:
    tag = "PASS" if cond else "FAIL"
    _RESULTS["pass" if cond else "fail"] += 1
    suffix = f"  ({detail})" if detail and not cond else ""
    print(f"  [{tag}] {label}{suffix}")


_MOCK_SERVER_CODE = textwrap.dedent(
    """\
    import json
    import os
    import sys

    def send(obj):
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\\n")
        sys.stdout.flush()

    mode = "default"
    model = "m-fast"
    seq = 0
    seen_cancel = False

    def config_payload():
        return [
            {
                "type": "select",
                "id": "mode",
                "name": "Mode",
                "category": "mode",
                "currentValue": mode,
                "options": [
                    {"value": "default", "name": "Ask"},
                    {"value": "auto", "name": "Auto"},
                ],
            },
            {
                "type": "select",
                "id": "model",
                "name": "Model",
                "category": "model",
                "currentValue": model,
                "options": [
                    {"value": "m-fast", "name": "Fast"},
                    {"value": "m-pro", "name": "Pro"},
                ],
            },
        ]

    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        msg = json.loads(raw)
        rid = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}

        if method == "initialize":
            send({
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "protocolVersion": 1,
                    "agentInfo": {"name": "mock-acp", "title": "Mock ACP", "version": "0.1.0"},
                    "agentCapabilities": {"loadSession": True},
                },
            })
        elif method == "session/new":
            if params.get("mcpServers") and "--reject-mcp" in sys.argv:
                send({
                    "jsonrpc": "2.0",
                    "id": rid,
                    "error": {"code": -32602, "message": "mcpServers unsupported in mock"},
                })
                continue
            seq += 1
            send({
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "sessionId": f"mock-{os.getpid()}-sess-{seq}",
                    "modes": {
                        "currentModeId": mode,
                        "availableModes": [{"id": "default", "name": "Ask"}, {"id": "auto", "name": "Auto"}],
                    },
                    "models": {
                        "currentModelId": model,
                        "availableModels": [{"modelId": "m-fast", "name": "Fast"}, {"modelId": "m-pro", "name": "Pro"}],
                    },
                    "configOptions": config_payload(),
                },
            })
        elif method == "session/set_config_option":
            if params.get("configId") == "mode":
                mode = str(params.get("value") or mode)
            elif params.get("configId") == "model":
                model = str(params.get("value") or model)
            send({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": params.get("sessionId"),
                "update": {"sessionUpdate": "config_option_update", "configOptions": config_payload()},
            }})
            send({"jsonrpc": "2.0", "id": rid, "result": {"configOptions": config_payload()}})
        elif method == "session/set_mode":
            mode = str(params.get("modeId") or mode)
            send({"jsonrpc": "2.0", "id": rid, "result": {}})
        elif method == "session/set_model":
            model = str(params.get("modelId") or model)
            send({"jsonrpc": "2.0", "id": rid, "result": {}})
        elif method == "session/cancel":
            seen_cancel = True
        elif method == "session/prompt":
            sid = params.get("sessionId")
            prompt_list = params.get("prompt") or []
            prompt_text = "".join(p.get("text", "") for p in prompt_list if isinstance(p, dict))
            send({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": sid,
                "update": {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "thinking..."}},
            }})
            send({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": sid,
                "update": {"sessionUpdate": "tool_call", "toolCallId": "tc-1", "title": "Inspect scene", "kind": "edit", "status": "in_progress"},
            }})
            if "NEED_PERM" in prompt_text:
                send({
                    "jsonrpc": "2.0",
                    "id": 9001,
                    "method": "session/request_permission",
                    "params": {
                        "sessionId": sid,
                        "toolCall": {"toolCallId": "tc-1", "title": "Write extension", "kind": "execute"},
                        "options": [
                            {"optionId": "allow_once", "name": "Allow once", "kind": "allow_once"},
                            {"optionId": "reject_once", "name": "Reject", "kind": "reject_once"},
                        ],
                    },
                })
                reply = json.loads(sys.stdin.readline().strip())
                outcome = ((reply.get("result") or {}).get("outcome") or {})
                choice = outcome.get("optionId") or outcome.get("outcome")
                send({"jsonrpc": "2.0", "method": "session/update", "params": {
                    "sessionId": sid,
                    "update": {"sessionUpdate": "tool_call_update", "toolCallId": "tc-1", "status": "completed"},
                }})
                send({"jsonrpc": "2.0", "method": "session/update", "params": {
                    "sessionId": sid,
                    "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": f"PERM:{choice}"}},
                }})
            else:
                send({"jsonrpc": "2.0", "method": "session/update", "params": {
                    "sessionId": sid,
                    "update": {"sessionUpdate": "tool_call_update", "toolCallId": "tc-1", "status": "completed"},
                }})
                out = f"ECHO:{prompt_text}|cancel={seen_cancel}|mode={mode}|model={model}"
                send({"jsonrpc": "2.0", "method": "session/update", "params": {
                    "sessionId": sid,
                    "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": out}},
                }})
            send({"jsonrpc": "2.0", "id": rid, "result": {"stopReason": "end_turn"}})
    """
)


@contextmanager
def _headless_imgui(sizes=((1280, 720),)):
    from imgui_bundle import imgui

    imgui.create_context()
    io = imgui.get_io()
    io.delta_time = 0.016
    io.backend_flags |= imgui.BackendFlags_.renderer_has_textures
    io.set_ini_filename("")
    try:
        def run(draw_fn):
            for w, h in sizes:
                io.display_size = (float(w), float(h))
                imgui.new_frame()
                draw_fn()
                imgui.end_frame()
                imgui.render()
        yield run
    finally:
        imgui.destroy_context()


def _acp_threads_alive() -> list[str]:
    snap = ThreadRegistry.snapshot()
    return [
        entry["name"]
        for entry in snap.get("registered", [])
        if str(entry.get("owner") or "") == "Editor.Agent"
        or str(entry.get("name") or "").startswith(("acp-", "agent:"))
    ]


def main() -> int:
    print("=" * 60)
    print("Editor Agent ACP workspace tests (presets / settings / mock ACP / UI)")
    print("=" * 60)

    mock_path = Path(_TMP) / "mock_acp.py"
    mock_path.write_text(_MOCK_SERVER_CODE, encoding="utf-8")

    # ═══════════════════════════════════════════════════════════
    # 1. Presets & launch resolution
    # ═══════════════════════════════════════════════════════════
    print("-- 1. ACP presets & command resolution --")
    check("BUILTIN_PRESETS has qodercli/codebuddy/opencode/claude/custom",
          PRESET_IDS == ("qodercli", "codebuddy", "opencode", "claude", "custom"),
          str(PRESET_IDS))
    check("get_preset returns matching entry", get_preset("codebuddy").args == ("--acp",))
    check("resolve_command handles absolute python",
          resolve_command(sys.executable) == os.path.normpath(sys.executable))
    resolved, argv, disp = resolve_launch_spec("custom", sys.executable, f"{mock_path} --reject-mcp")
    check("resolve_launch_spec parses custom command & args",
          resolved == os.path.normpath(sys.executable) and argv == [str(mock_path), "--reject-mcp"],
          f"{resolved!r} {argv!r}")
    rows = discover_presets()
    check("discover_presets covers all presets", len(rows) == len(BUILTIN_PRESETS))
    mcp_spec = build_editor_mcp_server(8977)
    check("build_editor_mcp_server resolves or cleanly returns None",
          mcp_spec is None or (mcp_spec["name"] == "flyvibing-editor" and "command" in mcp_spec),
          str(mcp_spec))

    # ═══════════════════════════════════════════════════════════
    # 1b. Workspace preamble & BCI starter registry
    # ═══════════════════════════════════════════════════════════
    print("-- 1b. Workspace preamble & BCI starter templates --")
    check("STARTER_IDS exposes ssvep/mi/cue_window/diagnose",
          STARTER_IDS == ("ssvep", "mi", "cue_window", "diagnose"),
          str(STARTER_IDS))
    pre_nomcp = build_workspace_preamble(cwd="/proj", scene_path="scenes/mi.scene", mcp_attached=False)
    pre_mcp = build_workspace_preamble(cwd="/proj", scene_path="scenes/mi.scene", mcp_attached=True)
    check("preamble is compact (< 2200 chars) & cites CLI/scene/mode=pin",
          len(pre_mcp) < 2200
          and "[FlyVibing Neuro-Engineering Workspace]" in pre_mcp
          and "scenes/mi.scene" in pre_mcp
          and '"mode":"pin"' in pre_mcp
          and "flyvibing-editor" in pre_mcp and "flyvibing-editor" not in pre_nomcp,
          f"len={len(pre_mcp)}")
    composed = compose_first_turn_prompt("build SSVEP", cwd="/proj", scene_path="scenes/mi.scene")
    check("compose_first_turn_prompt places separator before user query",
          composed.endswith("\n\n---\n\nbuild SSVEP"), composed[-60:])

    # ═══════════════════════════════════════════════════════════
    # 2. EditorSettings agent.acp.* & Live ops parity
    # ═══════════════════════════════════════════════════════════
    print("-- 2. EditorSettings agent.acp.* --")
    EditorSettings._reset_for_tests()
    EditorSettings.load()
    expected_keys = {
        "agent.acp.preset": "qodercli",
        "agent.acp.command": "",
        "agent.acp.args": "",
        "agent.acp.approval": "ask",
        "agent.acp.attach_mcp": True,
        "agent.acp.workspace_prompt": True,
    }
    check("all agent.acp.* defaults exist",
          all(EditorSettings.get(k) == v for k, v in expected_keys.items()),
          str({k: EditorSettings.get(k) for k in expected_keys}))
    check("invalid preset falls back to default",
          EditorSettings.set("agent.acp.preset", "no-such-cli") == "qodercli")
    check("valid preset codebuddy persists",
          EditorSettings.set("agent.acp.preset", "codebuddy") == "codebuddy")
    check("approval coercion auto_edits & invalid fallback",
          EditorSettings.set("agent.acp.approval", "auto_edits") == "auto_edits"
          and EditorSettings.set("agent.acp.approval", "bad") == "ask")
    check("attach_mcp & workspace_prompt bool coercion",
          EditorSettings.set("agent.acp.attach_mcp", "false") is False
          and EditorSettings.set("agent.acp.attach_mcp", "true") is True
          and EditorSettings.set("agent.acp.workspace_prompt", "false") is False
          and EditorSettings.set("agent.acp.workspace_prompt", "true") is True)
    LiveCommandServer._register_ops()
    res = LiveCommandServer._op_settings_set({"key": "agent.acp.preset", "value": "custom"})
    check("settings.set updates agent.acp.preset",
          res.get("value") == "custom" and EditorSettings.get("agent.acp.preset") == "custom")
    check("settings.get returns agent.acp.* in DEFAULTS",
          set(expected_keys).issubset(set(DEFAULTS)))

    # ═══════════════════════════════════════════════════════════
    # 3. End-to-end Mock ACP Subprocess Protocol
    # ═══════════════════════════════════════════════════════════
    print("-- 3. Mock ACP subprocess protocol --")
    AgentService._reset_for_tests()
    EditorSettings.set("agent.acp.preset", "custom")
    EditorSettings.set("agent.acp.command", sys.executable)
    EditorSettings.set("agent.acp.args", f"{mock_path} --reject-mcp")
    EditorSettings.set("agent.acp.approval", "ask")
    EditorSettings.set("agent.acp.attach_mcp", True)
    EditorSettings.set("agent.acp.workspace_prompt", False)

    ping_res = AgentService.ping_configured(cwd=ROOT)
    check("AcpClient/AgentService ping succeeds",
          ping_res.get("ok") is True and ping_res.get("protocol_version") == 1
          and (ping_res.get("agent_info") or {}).get("name") == "mock-acp",
          str(ping_res))

    conn_res = AgentService.connect(cwd=ROOT)
    snap = AgentService.snapshot()
    check("connect succeeds with mcpServers fallback to []",
          conn_res.get("ok") is True and snap["status"] == "ready"
          and snap["session_id"].endswith("-sess-1") and snap["mcp_attached"] is False,
          str(conn_res))
    check("connect loads modes, models, and config_options",
          len(snap["config_options"]) == 2
          and (snap["modes"] or {}).get("currentModeId") == "default"
          and (snap["models"] or {}).get("currentModelId") == "m-fast",
          str(snap))

    p_res = AgentService.send_prompt("hello-phase-c")
    snap = AgentService.snapshot()
    assistant_msgs = [m for m in snap["messages"] if m.get("role") == "assistant"]
    last_msg = assistant_msgs[-1] if assistant_msgs else {}
    check("prompt streams thought, tool_call, and final text",
          p_res.get("ok") is True and p_res.get("stop_reason") == "end_turn"
          and last_msg.get("thought") == "thinking..."
          and len(last_msg.get("tool_calls") or []) == 1
          and (last_msg.get("tool_calls")[0].get("status") == "completed")
          and "ECHO:hello-phase-c|" in (last_msg.get("text") or ""),
          str(last_msg))

    # Test permission approval flow under "ask"
    AgentService.send_prompt_async("run NEED_PERM")
    deadline = time.monotonic() + 10.0
    perm_req = None
    while time.monotonic() < deadline:
        s = AgentService.snapshot()
        if s["pending_permissions"]:
            perm_req = s["pending_permissions"][0]
            break
        time.sleep(0.05)
    check("permission request queued under approval=ask", perm_req is not None)
    if perm_req is not None:
        check("resolve_permission unblocks agent",
              AgentService.resolve_permission(perm_req["id"], "allow_once") is True)
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline and AgentService.snapshot()["status"] == "busy":
        time.sleep(0.05)
    snap = AgentService.snapshot()
    last_msg = [m for m in snap["messages"] if m.get("role") == "assistant"][-1]
    check("prompt receives selected allow_once permission",
          snap["status"] == "ready" and "PERM:allow_once" in (last_msg.get("text") or ""),
          str(last_msg))

    # Test auto_all permission policy
    EditorSettings.set("agent.acp.approval", "auto_all")
    p_auto = AgentService.send_prompt("auto NEED_PERM")
    snap = AgentService.snapshot()
    last_msg = [m for m in snap["messages"] if m.get("role") == "assistant"][-1]
    check("approval=auto_all auto-approves without queuing",
          p_auto.get("ok") is True and not snap["pending_permissions"]
          and "PERM:allow_once" in (last_msg.get("text") or ""),
          str(last_msg))

    # Test config/mode/model switches, cancel, and new_session
    cfg_res = AgentService.set_config_option("model", "m-pro")
    AgentService.set_mode("auto")
    AgentService.cancel_prompt()
    p_cfg = AgentService.send_prompt("after-cfg")
    last_msg = [m for m in AgentService.snapshot()["messages"] if m.get("role") == "assistant"][-1]
    check("set_config_option / set_mode / cancel reflected in mock agent",
          cfg_res.get("ok") is True and p_cfg.get("ok") is True
          and "cancel=True|mode=auto|model=m-pro" in (last_msg.get("text") or ""),
          str(last_msg))

    ns_res = AgentService.new_session()
    check("new_session increments sessionId and clears transcript",
          ns_res.get("ok") is True and ns_res.get("session_id", "").endswith("-sess-2")
          and AgentService.snapshot()["messages"] == []
          and AgentService.snapshot()["preamble_sent"] is False,
          str(ns_res))

    # First-turn workspace preamble injection & turn-2 suppression
    EditorSettings.set("agent.acp.workspace_prompt", True)
    ws_turn1 = AgentService.send_prompt("wire-turn-1")
    snap_ws1 = AgentService.snapshot()
    ws1_user = next((m for m in snap_ws1["messages"] if m.get("role") == "user"), {})
    ws1_asst = [m for m in snap_ws1["messages"] if m.get("role") == "assistant"][-1]
    check("turn 1 injects preamble on wire while keeping user bubble clean",
          ws_turn1.get("ok") is True
          and snap_ws1["preamble_sent"] is True
          and ws1_user.get("text") == "wire-turn-1"
          and "[FlyVibing Neuro-Engineering Workspace]" in (ws1_asst.get("text") or "")
          and "wire-turn-1" in (ws1_asst.get("text") or ""),
          str(ws1_asst))
    ws_turn2 = AgentService.send_prompt("wire-turn-2")
    ws2_asst = [m for m in AgentService.snapshot()["messages"] if m.get("role") == "assistant"][-1]
    check("turn 2 does not re-inject workspace preamble",
          ws_turn2.get("ok") is True
          and "ECHO:wire-turn-2|" in (ws2_asst.get("text") or "")
          and "[FlyVibing Neuro-Engineering Workspace]" not in (ws2_asst.get("text") or ""),
          str(ws2_asst))
    ns2_res = AgentService.new_session()
    check("new_session resets preamble_sent flag",
          ns2_res.get("ok") is True and AgentService.snapshot()["preamble_sent"] is False)
    EditorSettings.set("agent.acp.workspace_prompt", False)

    AgentService.shutdown()
    time.sleep(0.1)
    leaked = _acp_threads_alive()
    check("shutdown leaves zero Agent/ACP threads in ThreadRegistry",
          AgentService.snapshot()["status"] == "disconnected" and not leaked,
          str(leaked))

    # Test always-sendable lazy auto-connect from disconnected state
    lazy_res = AgentService.send_prompt("lazy-from-disconnected")
    lazy_snap = AgentService.snapshot()
    lazy_assistant = [m for m in lazy_snap["messages"] if m.get("role") == "assistant"]
    check("send_prompt from disconnected auto-connects & streams reply",
          lazy_res.get("ok") is True and lazy_snap["status"] == "ready"
          and bool(lazy_assistant)
          and "ECHO:lazy-from-disconnected|" in (lazy_assistant[-1].get("text") or ""),
          str(lazy_res))

    # Test maybe_auto_connect() rate-limiting and on_config_changed() reconnect
    AgentService._reset_for_tests(allow_auto_connect=True)
    started_auto = AgentService.maybe_auto_connect()
    repeat_auto = AgentService.maybe_auto_connect()
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline and AgentService.snapshot()["status"] in ("disconnected", "connecting"):
        time.sleep(0.05)
    check("maybe_auto_connect launches once & reaches ready",
          started_auto is True and repeat_auto is False
          and AgentService.snapshot()["status"] == "ready",
          str(AgentService.snapshot()["status"]))

    prev_sid = AgentService.snapshot()["session_id"]
    prev_ver = AgentService.snapshot()["version"]
    AgentService.on_config_changed()
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        cur = AgentService.snapshot()
        if (cur["status"] == "ready" and cur["version"] > prev_ver
                and cur["session_id"] and cur["session_id"] != prev_sid):
            break
        time.sleep(0.05)
    check("on_config_changed reconnects with a fresh session",
          AgentService.snapshot()["status"] == "ready"
          and AgentService.snapshot()["session_id"] != prev_sid,
          f"prev={prev_sid} now={AgentService.snapshot()['session_id']}")

    AgentService.shutdown()
    time.sleep(0.1)
    check("second shutdown leaves zero Agent/ACP threads",
          not _acp_threads_alive(), str(_acp_threads_alive()))

    # ═══════════════════════════════════════════════════════════
    # 4. UI registration & all-state headless ImGui smoke
    # ═══════════════════════════════════════════════════════════
    print("-- 4. UI registration & all-state headless ImGui smoke --")
    page_ids = [p.id for p in SettingsPanel.pages()]
    check("SettingsPanel has agent page at order=25",
          "agent" in page_ids and next(p.order for p in SettingsPanel.pages() if p.id == "agent") == 25,
          str(page_ids))
    check("UIManager includes Agent in default primary tabs",
          "Agent" in UIManager.DEFAULT_PANEL_ORDER and "Agent" in UIManager.DEFAULT_VISIBLE_PANELS,
          str(UIManager.DEFAULT_PANEL_ORDER))
    panel = AgentPanel()
    check("AgentPanel metadata matches i18n/UIManager contract",
          panel.name == "Agent" and panel.title_key == "panel.agent" and panel.visible is True)

    from imgui_bundle import imgui

    render_states = [
        ("disconnected", {
            "_status": "disconnected", "_agent_info": {}, "_mcp_attached": False,
            "_last_error": "", "_pending_permissions": [], "_messages": [],
            "_config_options": [], "_modes": {}, "_models": {},
        }),
        ("connecting", {
            "_status": "connecting", "_preset": "qodercli", "_agent_info": {"title": "Qoder CLI"},
            "_mcp_attached": False, "_last_error": "", "_pending_permissions": [], "_messages": [],
        }),
        ("ready_rich", {
            "_status": "ready", "_preset": "qodercli",
            "_agent_info": {"title": "Qoder CLI", "version": "1.1.86"},
            "_session_id": "sess-ui-1", "_mcp_attached": True, "_last_error": "",
            "_config_options": [
                {"type": "select", "id": "mode", "name": "Mode", "category": "mode",
                 "currentValue": "default", "options": [{"value": "default", "name": "Default"}]},
            ],
            "_modes": {"currentModeId": "default", "availableModes": [{"id": "default", "name": "Default"}]},
            "_models": {"currentModelId": "auto", "availableModels": [{"modelId": "auto", "name": "Auto"}]},
            "_messages": [
                {"role": "system", "text": "System 100% note"},
                {"role": "user", "text": "Hello %s %d"},
                {"role": "assistant", "text": "Reply 100% done", "thought": "Step 1: check scene",
                 "tool_calls": [{"id": "tc1", "title": "graph.list", "status": "completed"}]},
            ],
            "_pending_permissions": [],
        }),
        ("busy_perm_error", {
            "_status": "busy", "_last_error": "transient 50% warning %s",
            "_pending_permissions": [{
                "id": 42, "title": "Run tool", "kind": "execute",
                "options": [{"optionId": "allow_once", "name": "Allow once", "kind": "allow_once"}],
            }],
        }),
        ("error", {
            "_status": "error", "_last_error": "boom", "_pending_permissions": [],
        }),
    ]

    all_states_ok = True
    detail = ""
    try:
        AgentService._reset_for_tests(allow_auto_connect=False)
        with _headless_imgui(sizes=[(1280, 720), (0, 0), (1, 1), (1280, 720)]) as run_frames:
            for state_name, fields in render_states:
                with AgentService._lock:
                    for attr, val in fields.items():
                        setattr(AgentService, attr, val)
                    AgentService._version += 1

                def _draw_both():
                    imgui.begin("TestSettingsHost")
                    _draw_agent_page()
                    imgui.end()
                    if panel.begin_panel():
                        panel.draw()
                    panel.end_panel()

                run_frames(_draw_both)
    except Exception as exc:  # noqa: BLE001
        all_states_ok = False
        detail = f"{state_name}: {exc!r}"
    check("Settings > Agent & AgentPanel render headless across all statuses (incl. 0x0 clips)",
          all_states_ok, detail)

    prev_lang = get_language()
    try:
        lang_ok = True
        for lang_code in ("en", "zh"):
            set_language(lang_code)
            for sid in STARTER_IDS:
                st_title = _starter_title(sid)
                st_prompt = _starter_prompt(sid, "mi_lab.scene")
                if not st_title or "mi_lab.scene" not in st_prompt:
                    lang_ok = False
        check("BCI starter chips format title & {scene} across en and zh", lang_ok)
    finally:
        set_language(prev_lang)

    AgentService._reset_for_tests()
    EditorSettings._reset_for_tests()
    shutil.rmtree(_TMP, ignore_errors=True)

    total = _RESULTS["pass"] + _RESULTS["fail"]
    status = "OK" if _RESULTS["fail"] == 0 else "FAIL"
    print("-" * 60)
    print(f"RESULT: {status} ({_RESULTS['pass']}/{total})")
    return 0 if _RESULTS["fail"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
