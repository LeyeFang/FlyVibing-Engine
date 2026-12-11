"""Extension hot reload tests — single-window atomic reload & CLI watch helpers.

Covers Phase B (§6.4) contracts:
  1. Source / helper module / manifest / node_pack / node_widgets / docs reload
  2. Syntax / load error isolated as broken, then recovers cleanly after fix
  3. Safety gates: PIE running blocks even with force=True; manifest reload.allow=false
     blocks unless force=True; disabled extension refused
  4. Panel visibility snapshot preserved per window across reload
  5. Repeated 3x reload leaves zero duplicate ops / panels / packs / examples / threads
  6. Canvas rehydrate_unknown() resolves new extension node types in place
  7. External CLI reload helpers (snapshot diff + review_extension gate)

TIER: core
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time

_d = os.path.dirname(os.path.abspath(__file__))
_ROOT = _d
while _ROOT and not os.path.exists(os.path.join(_ROOT, "_path_setup.py")):
    _ROOT = os.path.dirname(_ROOT)
if _ROOT:
    sys.path.insert(0, _ROOT)
    import _path_setup  # noqa: F401
_REPO = os.path.dirname(_ROOT) if _ROOT else ""

_RESULTS = {"pass": 0, "fail": 0}


def check(label: str, cond: bool, detail: str = "") -> None:
    _RESULTS["pass" if cond else "fail"] += 1
    tag = "PASS" if cond else "FAIL"
    suffix = f"  ({detail})" if detail and not cond else ""
    print(f"  [{tag}] {label}{suffix}")


def _write(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


def _write_json(path: str, data: dict) -> None:
    _write(path, json.dumps(data, ensure_ascii=False, indent=2))


def _ext_py(tag: str) -> str:
    return f"""\
import threading
import time
from Application.Core.Extension.ExtensionBase import UIExtensionBase
import helper


class HotExt(UIExtensionBase):
    id = "uext_hot"
    name = "Hot Reload Demo"
    version = "1.0.0"

    def __init__(self):
        self._stop_seen = False

    def on_load(self, ctx):
        ctx.docs.register("hot_note", "Hot doc {tag}", title="Hot Note")
        ctx.ops.register("ping", lambda args: {{"pong": "{tag}", "helper": helper.VALUE}},
                         summary="Hot ping {tag}")
        ctx.ui.register_window("Hot Main", lambda: None, visible=True, close_policy="hide")
        ctx.ui.register_window("Hot Aux", lambda: None, visible=False,
                               close_policy="hide", show_on_enable=False)

        def _worker(cancel, beat):
            while not cancel.is_set():
                beat()
                time.sleep(0.02)

        ctx.threads.spawn_io("bg", _worker, expect_hz=0.0, note="hot bg {tag}")

    def on_ui_event(self, event, name):
        pass

    def on_unload(self):
        self._stop_seen = True


def create_extension():
    return HotExt()
"""


def _pack_py(include_second: bool = False) -> str:
    extra = ""
    if include_second:
        extra = """
        {
            "type": "ext.uext_hot.NodeB",
            "label": "Node B",
            "category": "Hot",
            "pins": [
                {"name": "exec_in", "kind": "exec", "direction": "input"},
                {"name": "exec_out", "kind": "exec", "direction": "output"}
            ],
            "evaluator": lambda node, ctx: {"ok": True}
        },
"""
    return f"""\
def get_pack():
    return {{
        "id": "uext_hot.pack",
        "owner": "uext_hot",
        "name": "Hot Pack",
        "nodes": [
            {{
                "type": "ext.uext_hot.NodeA",
                "label": "Node A",
                "category": "Hot",
                "pins": [{{"name": "exec_in", "kind": "exec", "direction": "input"}}],
            }},{extra}
        ],
        "rules": "## Hot Pack Rules\\nHot rule body.",
    }}
"""


def _widgets_py(ver: int) -> str:
    return f"""\
def _draw_node_a(nid, inst, canvas):
    pass


_draw_node_a.WIDGET_VER = {ver}


def register_widgets(register):
    register("ext.uext_hot.NodeA", _draw_node_a)
"""


def main() -> int:
    print("=" * 60)
    print("Extension hot reload — atomic reload / gates / CLI watch")
    print("=" * 60)

    from Application.Core.Extension.ExtensionDocs import ExtensionDocsRegistry
    from Application.Core.Extension.ExtensionThreads import ExtensionThreadManager
    from Application.Core.NodeGraph.canvas import NodeCanvas
    from Application.Core.NodeGraph.node_packs import NodePackRegistry
    from Application.Core.Scene.Scene import Scene
    from Application.Editor.EditorHost import EditorHost
    from Application.Editor.Extensions.ExtensionExamples import ExtensionExamplesRegistry
    from Application.Editor.Extensions.ExtensionManager import ExtensionManager
    from Application.Editor.Extensions.ExtensionUI import ExtensionPanel, ExtensionUI
    from Application.Editor.Services.LiveCommandServer import LiveCommandServer
    from Application.Editor.UI.UIManager import UIManager
    from Application.Editor.UI.controllers.SimulationController import (
        SimulationController,
        SimulationState,
    )
    from Application.Editor.UI.panels.node_editor.widgets import (
        has_registered_widget,
        unregister_extension_widgets,
    )
    from Application.Editor.UI.panels.node_editor.widgets.core import _WIDGET_REGISTRY

    tmp = tempfile.mkdtemp(prefix="fve_ext_reload_")
    exts = os.path.join(tmp, "extensions")
    state = os.path.join(tmp, "state.json")
    data = os.path.join(tmp, "data")
    user_examples = os.path.join(tmp, "user_examples")
    ext_dir = os.path.join(exts, "uext_hot")

    env_keys = (
        "FVE_EXTENSIONS_DIR", "MGE_EXTENSIONS_DIR",
        "FVE_EXTENSIONS_STATE", "MGE_EXTENSIONS_STATE",
        "FVE_EXTENSIONS_DATA", "MGE_EXTENSIONS_DATA",
        "FVE_EXAMPLES_DIR", "MGE_EXAMPLES_DIR",
        "FVE_EXTENSIONS_BUNDLED",
    )
    saved_env = {k: os.environ.get(k) for k in env_keys}
    orig_active_scene = EditorHost._active_scene
    orig_sim_state = SimulationController._state

    os.environ["FVE_EXTENSIONS_DIR"] = exts
    os.environ["MGE_EXTENSIONS_DIR"] = exts
    os.environ["FVE_EXTENSIONS_STATE"] = state
    os.environ["MGE_EXTENSIONS_STATE"] = state
    os.environ["FVE_EXTENSIONS_DATA"] = data
    os.environ["MGE_EXTENSIONS_DATA"] = data
    os.environ["FVE_EXAMPLES_DIR"] = user_examples
    os.environ.pop("MGE_EXAMPLES_DIR", None)
    os.environ["FVE_EXTENSIONS_BUNDLED"] = "off"

    try:
        # ── Initial extension setup ──
        _write_json(os.path.join(ext_dir, "extension.json"), {
            "id": "uext_hot",
            "name": "Hot Reload Demo",
            "version": "1.0.0",
            "api_version": "1",
            "maturity": "partial",
            "description": "Hot reload test extension",
            "entry": "extension.py:create_extension",
            "capabilities": ["ops", "ui", "nodes", "threads", "examples"],
            "node_widgets": "node_widgets.py",
            "python": {"mode": "engine", "runtime": {"mode": "none"}},
            "docs": {"summary": "Hot v1", "when_to_use": "Testing hot reload"},
        })
        _write(os.path.join(ext_dir, "helper.py"), 'VALUE = "h1"\n')
        _write(os.path.join(ext_dir, "extension.py"), _ext_py("v1"))
        _write(os.path.join(ext_dir, "node_pack.py"), _pack_py(include_second=False))
        _write(os.path.join(ext_dir, "node_widgets.py"), _widgets_py(1))
        _write_json(os.path.join(ext_dir, "Examples", "HotDemo", "HotDemo.myproj"), {
            "name": "HotDemo", "startup_scene": "scenes/HotDemo.scene",
        })

        ExtensionExamplesRegistry.clear()
        ExtensionManager.ensure_init(force=True)
        en_info = ExtensionManager.enable("uext_hot")
        check("initial enable succeeds", bool(en_info.get("loaded")))

        # Trigger lazy widget discovery if needed, then verify v1 state
        from Application.Editor.UI.panels.node_editor.widgets import reload_extension_widgets
        reload_extension_widgets("uext_hot", ext_dir, {"node_widgets": "node_widgets.py"})

        LiveCommandServer._register_ops()

        def _call_op(op_name: str, op_args: dict):
            fn = LiveCommandServer._ops.get(op_name) or LiveCommandServer._ext_ops.get(op_name)
            assert fn is not None, f"op not registered: {op_name}"
            return fn(op_args)

        ops = LiveCommandServer.extension_ops_snapshot()
        check("v1 op registered", "ext.uext_hot.ping" in ops)
        check("v1 op returns v1+h1",
              _call_op("ext.uext_hot.ping", {}) == {"pong": "v1", "helper": "h1"})
        check("v1 widget loaded",
              has_registered_widget("ext.uext_hot.NodeA")
              and getattr(_WIDGET_REGISTRY.get("ext.uext_hot.NodeA"), "WIDGET_VER", None) == 1)
        check("v1 worker alive", len(ExtensionThreadManager.active_threads("uext_hot")) == 1)

        # Customize panel visibility: Main=False, Aux=True (inverted from defaults!)
        main_p = UIManager.find("Hot Main")
        aux_p = UIManager.find("Hot Aux")
        main_p.visible = False
        aux_p.visible = True

        # Attach canvas with unknown NodeB so reload rehydrates it
        scene = Scene("HotScene")
        canvas = NodeCanvas.from_dict({
            "nodes": {
                "1": {
                    "id": 1,
                    "node_type": "ext.uext_hot.NodeB",
                    "position": [0.0, 0.0],
                    "props": {},
                    "pin_ids": {},
                }
            },
            "links": {},
            "node_groups": {},
        })
        scene.node_graph = canvas
        EditorHost._active_scene = scene
        check("NodeB initially unknown on canvas", "ext.uext_hot.NodeB" in canvas.unknown_node_types)

        # ── 1. Modify files on disk -> reload() ──
        print("── 1. source / helper / pack / widget / docs reload ──")
        _write_json(os.path.join(ext_dir, "extension.json"), {
            "id": "uext_hot",
            "name": "Hot Reload Demo",
            "version": "1.0.1",
            "api_version": "1",
            "maturity": "partial",
            "description": "Hot reload test extension",
            "entry": "extension.py:create_extension",
            "capabilities": ["ops", "ui", "nodes", "threads", "examples"],
            "node_widgets": "node_widgets.py",
            "python": {"mode": "engine", "runtime": {"mode": "none"}},
            "docs": {"summary": "Hot v2", "when_to_use": "Testing hot reload"},
        })
        _write(os.path.join(ext_dir, "helper.py"), 'VALUE = "h2"\n')
        _write(os.path.join(ext_dir, "extension.py"), _ext_py("v2"))
        _write(os.path.join(ext_dir, "node_pack.py"), _pack_py(include_second=True))
        _write(os.path.join(ext_dir, "node_widgets.py"), _widgets_py(2))

        res = ExtensionManager.reload("uext_hot")
        check("reload receipt reloaded=True", res.get("reloaded") is True, str(res))
        check("manifest version updated", res.get("version") == "1.0.1", str(res.get("version")))
        check("op returns v2+h2 from disk",
              _call_op("ext.uext_hot.ping", {}) == {"pong": "v2", "helper": "h2"})
        check("node_pack NodeB registered", NodePackRegistry.is_registered("ext.uext_hot.NodeB"))
        check("canvas rehydrated unknown NodeB",
              1 in (res.get("rehydrated_nodes") or []) and not canvas.unknown_node_types,
              str(res.get("rehydrated_nodes")))
        check("node_widgets updated to WIDGET_VER=2",
              getattr(_WIDGET_REGISTRY.get("ext.uext_hot.NodeA"), "WIDGET_VER", None) == 2)
        doc_l1 = ExtensionDocsRegistry.get("uext_hot", topic="hot_note")
        check("docs updated on reload", "Hot doc v2" in str(doc_l1), str(doc_l1))
        check("panel visibility preserved (Main=False, Aux=True)",
              UIManager.find("Hot Main").visible is False
              and UIManager.find("Hot Aux").visible is True,
              str(res.get("panel_state")))
        check("no orphaned threads on reload", not res.get("orphaned_threads"), str(res.get("orphaned_threads")))

        # ── 2. Broken isolation + recovery ──
        print("── 2. broken isolation and recovery ──")
        _write(os.path.join(ext_dir, "extension.py"), "def broken_syntax(:\n")
        bad_res = ExtensionManager.reload("uext_hot")
        check("syntax error isolated as broken",
              bad_res.get("reloaded") is False
              and bad_res.get("status") == "broken"
              and bool(bad_res.get("error")),
              str(bad_res))
        _write(os.path.join(ext_dir, "extension.py"), _ext_py("v3"))
        rec_res = ExtensionManager.reload("uext_hot")
        check("recovers cleanly after fix",
              rec_res.get("reloaded") is True and rec_res.get("status") == "enabled",
              str(rec_res))
        check("v3 op active after recovery",
              _call_op("ext.uext_hot.ping", {}) == {"pong": "v3", "helper": "h2"})

        # ── 3. Safety gates ──
        print("── 3. safety gates (PIE / reload.allow=false / disabled) ──")
        SimulationController._state = SimulationState.RUNNING
        try:
            pie_blocked = False
            try:
                ExtensionManager.reload("uext_hot", force=True)
            except ValueError as exc:
                pie_blocked = "PIE" in str(exc)
            check("PIE running blocks reload even with force=True", pie_blocked)
        finally:
            SimulationController._state = orig_sim_state

        _write_json(os.path.join(ext_dir, "extension.json"), {
            "id": "uext_hot",
            "name": "Hot Reload Demo",
            "version": "1.0.2",
            "api_version": "1",
            "maturity": "partial",
            "description": "Hot reload test extension",
            "entry": "extension.py:create_extension",
            "capabilities": ["ops", "ui", "nodes", "threads", "examples"],
            "node_widgets": "node_widgets.py",
            "python": {"mode": "engine", "runtime": {"mode": "none"}},
            "reload": {"allow": False, "reason": "native hardware handle"},
        })
        # Apply updated manifest via force=True once so reload_policy is active
        forced = ExtensionManager.reload("uext_hot", force=True)
        check("force=True overrides reload.allow=false", forced.get("reloaded") is True)
        policy_blocked = False
        try:
            ExtensionManager.reload("uext_hot", force=False)
        except ValueError as exc:
            policy_blocked = "native hardware handle" in str(exc)
        check("manifest reload.allow=false blocks without force", policy_blocked)

        # Re-allow for remaining tests
        _write_json(os.path.join(ext_dir, "extension.json"), {
            "id": "uext_hot",
            "name": "Hot Reload Demo",
            "version": "1.0.2",
            "api_version": "1",
            "maturity": "partial",
            "description": "Hot reload test extension",
            "entry": "extension.py:create_extension",
            "capabilities": ["ops", "ui", "nodes", "threads", "examples"],
            "node_widgets": "node_widgets.py",
            "python": {"mode": "engine", "runtime": {"mode": "none"}},
        })
        ExtensionManager.reload("uext_hot", force=True)

        # ── 4. Repeated 3x reload -> zero duplication ──
        print("── 4. 3x repeated reload zero leak/duplication ──")
        for _ in range(3):
            ExtensionManager.reload("uext_hot")
        panels = [p for p in UIManager._panels if isinstance(p, ExtensionPanel) and p.ext_id == "uext_hot"]
        ext_ops = [op for op, m in LiveCommandServer.extension_ops_snapshot().items()
                   if m.get("owner") == "uext_hot"]
        packs = [p for p in NodePackRegistry.packs() if p.get("owner") == "uext_hot"]
        ex_roots = [r for r in ExtensionExamplesRegistry.roots() if r.get("owner") == "uext_hot"]
        threads = ExtensionThreadManager.active_threads("uext_hot")
        check("single ExtensionPanel per window (2)", len(panels) == 2, str(len(panels)))
        check("single op registration (1)", ext_ops == ["ext.uext_hot.ping"], str(ext_ops))
        check("single NodePackRegistry pack (1)", len(packs) == 1, str(packs))
        check("single ExtensionExamplesRegistry root (1)", len(ex_roots) == 1, str(ex_roots))
        check("single active thread handle (1)", len(threads) == 1, str(threads))

        # Disable blocks reload
        ExtensionManager.disable("uext_hot")
        dis_blocked = False
        try:
            ExtensionManager.reload("uext_hot")
        except ValueError as exc:
            dis_blocked = "disabled" in str(exc)
        check("disabled extension refuses reload", dis_blocked)

        # Re-enable and verify Live op extension.reload endpoint directly
        ExtensionManager.enable("uext_hot")
        op_res = _call_op("extension.reload", {"id": "uext_hot"})
        check("LiveCommandServer extension.reload op works", op_res.get("reloaded") is True)

        # ── 5. External CLI watch/review helpers ──
        print("── 5. CLI reload helpers (snapshot diff + review gate) ──")
        mcp_src = os.path.join(_REPO, "Utils", "ExtDev", "EditorMcp", "src")
        if mcp_src not in sys.path:
            sys.path.insert(0, mcp_src)
        from engine_editor_mcp import cli as cli_mod

        snap1 = cli_mod.snapshot_extension_files(ext_dir)
        check("snapshot captures .py and extension.json",
              "extension.py" in snap1 and "extension.json" in snap1, str(sorted(snap1)))
        _write(os.path.join(ext_dir, "__pycache__", "ignored.py"), "# ignored\n")
        snap2 = cli_mod.snapshot_extension_files(ext_dir)
        check("snapshot ignores __pycache__",
              not cli_mod.detect_file_changes(snap1, snap2))

        _write(os.path.join(ext_dir, "helper.py"), 'VALUE = "h3"\n')
        snap3 = cli_mod.snapshot_extension_files(ext_dir)
        diff = cli_mod.detect_file_changes(snap1, snap3)
        check("detect_file_changes finds helper.py", diff == ["helper.py"], str(diff))

        # Bad code with C8 violation -> review=True blocks before calling sender
        _write(os.path.join(ext_dir, "extension.py"),
               "from imgui_bundle import imgui\n"
               "def draw():\n"
               "    if imgui.begin_child('x', (10, 10), True):\n"
               "        imgui.end_child()\n")
        called = {"n": 0}

        def _fake_sender(op, args):
            called["n"] += 1
            return {"reloaded": True, "status": "enabled"}

        rc_bad, payload_bad = cli_mod.run_reload_once(
            "uext_hot", ext_dir=ext_dir, review=True, sender=_fake_sender,
        )
        check("CLI run_reload_once blocks on review FAIL",
              rc_bad == 1 and payload_bad.get("error") == "review_failed" and called["n"] == 0,
              str(payload_bad))

        _write(os.path.join(ext_dir, "extension.py"), _ext_py("v4"))
        rc_ok, payload_ok = cli_mod.run_reload_once(
            "uext_hot", ext_dir=ext_dir, review=True, sender=_fake_sender,
        )
        check("CLI run_reload_once calls sender when review clean",
              rc_ok == 0 and payload_ok.get("ok") is True and called["n"] == 1,
              str(payload_ok))
    finally:
        SimulationController._state = orig_sim_state
        EditorHost._active_scene = orig_active_scene
        try:
            ExtensionManager.unload_all()
        except Exception:
            pass
        NodePackRegistry.unregister_owner("uext_hot")
        NodePackRegistry.unregister_dir(ext_dir)
        ExtensionDocsRegistry.unregister_extension("uext_hot")
        ExtensionDocsRegistry.unregister_pack("uext_hot")
        unregister_extension_widgets("uext_hot", include_discovered=True)
        ExtensionExamplesRegistry.clear()
        ExtensionManager._infos = {}
        ExtensionManager._instances = {}
        ExtensionManager._doc_facades.clear()
        ExtensionManager._node_facades.clear()
        ExtensionManager._example_facades.clear()
        ExtensionManager._python_facades.clear()
        ExtensionManager._scanned = False
        while ext_dir in sys.path:
            sys.path.remove(ext_dir)
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(tmp, ignore_errors=True)

    total = _RESULTS["pass"] + _RESULTS["fail"]
    status = "OK" if _RESULTS["fail"] == 0 else "FAIL"
    print()
    print(f"RESULT: {status} ({_RESULTS['pass']}/{total})")
    return 0 if _RESULTS["fail"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
