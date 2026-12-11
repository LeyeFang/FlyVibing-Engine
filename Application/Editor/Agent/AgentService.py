"""AgentService — thread-safe built-in ACP agent session & state coordinator.

Zero ImGui imports; UI panels read `snapshot()` and dispatch non-blocking
`*_async()` commands. Direct background thread spawning is delegated to
`AcpClient.run_in_background` so thread registration stays single-source.
"""

from __future__ import annotations

import copy
import os
import threading
from typing import Any

from Application.Editor.Agent.AcpClient import AcpClient, AcpError, run_in_background
from Application.Editor.Agent.AcpPresets import (
    build_editor_mcp_server,
    find_repo_root,
    get_preset,
    resolve_launch_spec,
)
from Application.Editor.Agent.AgentPrompts import compose_first_turn_prompt

_AUTO_EDIT_KINDS = frozenset({"read", "search", "edit", "fetch"})


def _extract_chunk_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        if "text" in content:
            return str(content.get("text") or "")
        if "content" in content:
            return _extract_chunk_text(content.get("content"))
    if isinstance(content, list):
        return "".join(_extract_chunk_text(item) for item in content)
    return ""


def _pick_allow_option(options: list[dict], *, prefer_once: bool = True) -> str | None:
    if not options:
        return None
    order = ("allow_once", "allow_always") if prefer_once else ("allow_always", "allow_once")
    for kind in order:
        for opt in options:
            if str(opt.get("kind") or "") == kind and opt.get("optionId"):
                return str(opt["optionId"])
    for opt in options:
        kind = str(opt.get("kind") or "").lower()
        oid = str(opt.get("optionId") or "")
        if "allow" in kind or "allow" in oid.lower():
            return oid or None
    return None


def _new_set_event() -> threading.Event:
    ev = threading.Event()
    ev.set()
    return ev


class AgentService:
    """Process-level singleton managing the active ACP session & chat state."""

    _lock = threading.Lock()
    _client: AcpClient | None = None
    _connect_seq: int = 0
    _connect_event: threading.Event = _new_set_event()
    _auto_connect_allowed: bool = True
    _auto_connect_key: tuple[str, str, str, bool] | None = None
    _status: str = "disconnected"  # disconnected | connecting | ready | busy | error
    _preset: str = ""
    _command: str = ""
    _agent_info: dict = {}
    _protocol_version: int | None = None
    _session_id: str = ""
    _cwd: str = ""
    _mcp_attached: bool = False
    _preamble_sent: bool = False
    _messages: list[dict] = []
    _active_assistant_idx: int | None = None
    _pending_permissions: list[dict] = []
    _config_options: list[dict] = []
    _modes: dict = {}
    _models: dict = {}
    _usage: dict = {}
    _last_error: str = ""
    _last_ping: dict | None = None
    _ping_running: bool = False
    _stderr_tail: list[str] = []
    _version: int = 0

    @classmethod
    def snapshot(cls) -> dict:
        """Return a thread-safe, frame-render-ready snapshot for ImGui panels."""
        active_scene = cls.resolve_active_scene_path()
        with cls._lock:
            return {
                "status": cls._status,
                "preset": cls._preset,
                "command": cls._command,
                "agent_info": copy.deepcopy(cls._agent_info),
                "protocol_version": cls._protocol_version,
                "session_id": cls._session_id,
                "cwd": cls._cwd,
                "active_scene": active_scene,
                "mcp_attached": cls._mcp_attached,
                "preamble_sent": cls._preamble_sent,
                "messages": copy.deepcopy(cls._messages),
                "pending_permissions": copy.deepcopy(cls._pending_permissions),
                "config_options": copy.deepcopy(cls._config_options),
                "modes": copy.deepcopy(cls._modes),
                "models": copy.deepcopy(cls._models),
                "usage": copy.deepcopy(cls._usage),
                "last_error": cls._last_error,
                "last_ping": copy.deepcopy(cls._last_ping),
                "ping_running": cls._ping_running,
                "stderr_tail": list(cls._stderr_tail),
                "version": cls._version,
            }

    @classmethod
    def resolve_active_scene_path(cls) -> str:
        """Return open Editor scene file path or name if any, else empty string."""
        try:
            from Application.Editor.EditorHost import EditorHost

            scene = EditorHost.get_active_scene()
            if scene is None:
                return ""
            fpath = str(getattr(scene, "_file_path", "") or "").strip()
            if fpath:
                return fpath
            return str(getattr(scene, "name", "") or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    @classmethod
    def resolve_workspace_cwd(cls) -> str:
        """Return open project directory if any, else FlyVibing-Engine root."""
        try:
            from Application.Editor.ProjectManager import ProjectManager

            if ProjectManager.is_open():
                pdir = ProjectManager.get_project_dir()
                if pdir and os.path.isdir(pdir):
                    return pdir
        except Exception:  # noqa: BLE001
            pass
        return find_repo_root()

    @classmethod
    def _live_server_port(cls) -> int:
        try:
            from Application.Editor.Services.LiveCommandServer import LiveCommandServer

            if LiveCommandServer.port > 0:
                return int(LiveCommandServer.port)
        except Exception:  # noqa: BLE001
            pass
        try:
            from Application.Editor.EditorSettings import EditorSettings

            return int(EditorSettings.get("server.port", 8977))
        except Exception:  # noqa: BLE001
            return 8977

    @classmethod
    def _configured_params(
        cls,
        preset_id: str | None = None,
        command: str | None = None,
        args: str | None = None,
        attach_mcp: bool | None = None,
    ) -> tuple[str, str, str, bool]:
        try:
            from Application.Editor.EditorSettings import EditorSettings

            eff_preset = str(
                preset_id if preset_id is not None else EditorSettings.get("agent.acp.preset", "qodercli")
            )
            eff_cmd = str(
                command if command is not None else EditorSettings.get("agent.acp.command", "")
            )
            eff_args = str(
                args if args is not None else EditorSettings.get("agent.acp.args", "")
            )
            eff_mcp = bool(
                attach_mcp if attach_mcp is not None else EditorSettings.get("agent.acp.attach_mcp", True)
            )
        except Exception:  # noqa: BLE001
            eff_preset = str(preset_id or "qodercli")
            eff_cmd = str(command or "")
            eff_args = str(args or "")
            eff_mcp = bool(True if attach_mcp is None else attach_mcp)
        return eff_preset, eff_cmd, eff_args, eff_mcp

    @classmethod
    def _open_session_with_fallback(
        cls,
        client: AcpClient,
        work_cwd: str,
        mcp_servers: list[dict],
    ) -> tuple[dict, bool]:
        mcp_attached = bool(mcp_servers)
        try:
            sess_res = client.new_session(work_cwd, mcp_servers=mcp_servers, timeout=25.0)
        except AcpError as exc:
            if not mcp_servers:
                raise
            mcp_attached = False
            sess_res = client.new_session(work_cwd, mcp_servers=[], timeout=25.0)
            cls._append_system_note(f"Editor MCP attach skipped by agent: {exc}")
        return sess_res, mcp_attached

    @classmethod
    def maybe_auto_connect(cls) -> bool:
        """Auto-connect once per configured preset/args on panel draw (dsh-ntr style)."""
        if not cls._auto_connect_allowed or os.environ.get("MGE_AGENT_NO_AUTOCONNECT") == "1":
            return False
        key = cls._configured_params()
        with cls._lock:
            if cls._status != "disconnected" or cls._auto_connect_key == key:
                return False
        resolved, _argv, _raw = resolve_launch_spec(key[0], key[1], key[2])
        with cls._lock:
            if cls._status != "disconnected" or cls._auto_connect_key == key:
                return False
            cls._auto_connect_key = key
        if not resolved:
            return False
        cls.connect_async()
        return True

    @classmethod
    def on_config_changed(cls) -> None:
        """Reconnect smoothly when ACP settings change in Preferences > Agent."""
        with cls._lock:
            cls._auto_connect_key = None
            should_reconnect = cls._status in ("ready", "connecting", "error")
        if should_reconnect:
            cls.connect_async()

    @classmethod
    def connect(
        cls,
        *,
        preset_id: str | None = None,
        command: str | None = None,
        args: str | None = None,
        cwd: str | None = None,
        attach_mcp: bool | None = None,
    ) -> dict:
        """Synchronously launch ACP subprocess, initialize, and open a session."""
        cls.disconnect()
        eff_preset, eff_cmd, eff_args, eff_mcp = cls._configured_params(
            preset_id, command, args, attach_mcp
        )
        key = (eff_preset, eff_cmd, eff_args, eff_mcp)
        resolved, argv, raw_cmd = resolve_launch_spec(eff_preset, eff_cmd, eff_args)
        work_cwd = cwd or cls.resolve_workspace_cwd()
        if not resolved:
            msg = f"ACP command not found: {raw_cmd or '(empty)'}"
            with cls._lock:
                cls._auto_connect_key = key
                cls._preset = eff_preset
                cls._command = raw_cmd
                cls._status = "error"
                cls._last_error = msg
                cls._version += 1
                cls._connect_event.set()
            return {"ok": False, "error": msg}

        port = cls._live_server_port()
        mcp_servers: list[dict] = []
        if eff_mcp:
            entry = build_editor_mcp_server(port)
            if entry is not None:
                mcp_servers.append(entry)

        with cls._lock:
            cls._connect_seq += 1
            my_seq = cls._connect_seq
            cls._auto_connect_key = key
            cls._connect_event.clear()
            cls._status = "connecting"
            cls._preset = eff_preset
            cls._command = resolved
            cls._cwd = work_cwd
            cls._last_error = ""
            cls._agent_info = {}
            cls._protocol_version = None
            cls._session_id = ""
            cls._config_options = []
            cls._modes = {}
            cls._models = {}
            cls._usage = {}
            cls._pending_permissions = []
            cls._stderr_tail = []
            cls._mcp_attached = False
            cls._preamble_sent = False
            cls._version += 1

        client = AcpClient(
            resolved,
            argv,
            cwd=work_cwd,
            env={"MGE_EDITOR_MCP_PORT": str(port)},
            on_update=lambda u: cls._on_update(my_seq, u),
            on_permission_request=lambda rid, p: cls._on_permission_request(my_seq, rid, p),
            on_stderr=lambda line: cls._on_stderr(my_seq, line),
            on_exit=lambda rc: cls._on_exit(my_seq, rc),
        )

        try:
            client.start()
            init_res = client.initialize(timeout=20.0)
            sess_res, mcp_attached = cls._open_session_with_fallback(client, work_cwd, mcp_servers)

            session_id = str(sess_res.get("sessionId") or "")
            if not session_id:
                raise AcpError("Agent returned empty sessionId from session/new")

            with cls._lock:
                if my_seq != cls._connect_seq:
                    client.close()
                    return {"ok": False, "error": "superseded by newer connect/disconnect"}
                cls._client = client
                cls._status = "ready"
                cls._protocol_version = init_res.get("protocolVersion")
                cls._agent_info = dict(init_res.get("agentInfo") or {})
                if not cls._agent_info.get("title"):
                    cls._agent_info.setdefault("title", get_preset(eff_preset).label)
                cls._session_id = session_id
                cls._mcp_attached = mcp_attached
                if isinstance(sess_res.get("configOptions"), list):
                    cls._config_options = list(sess_res["configOptions"])
                if isinstance(sess_res.get("modes"), dict):
                    cls._modes = dict(sess_res["modes"])
                if isinstance(sess_res.get("models"), dict):
                    cls._models = dict(sess_res["models"])
                cls._last_error = ""
                cls._version += 1
                agent_info_copy = copy.deepcopy(cls._agent_info)

            return {
                "ok": True,
                "session_id": session_id,
                "agent_info": agent_info_copy,
                "mcp_attached": mcp_attached,
            }
        except Exception as exc:  # noqa: BLE001
            client.close()
            with cls._lock:
                if my_seq == cls._connect_seq:
                    cls._client = None
                    cls._status = "error"
                    cls._last_error = str(exc)
                    cls._version += 1
            return {"ok": False, "error": str(exc)}
        finally:
            with cls._lock:
                if my_seq == cls._connect_seq:
                    cls._connect_event.set()

    @classmethod
    def connect_async(
        cls,
        *,
        preset_id: str | None = None,
        command: str | None = None,
        args: str | None = None,
        cwd: str | None = None,
        attach_mcp: bool | None = None,
    ) -> None:
        """Non-blocking wrapper around `connect()` for UI buttons."""
        run_in_background(
            "connect",
            lambda: cls.connect(
                preset_id=preset_id,
                command=command,
                args=args,
                cwd=cwd,
                attach_mcp=attach_mcp,
            ),
        )

    @classmethod
    def disconnect(cls) -> None:
        """Close any active ACP session and terminate its subprocess."""
        with cls._lock:
            cls._connect_seq += 1
            client = cls._client
            cls._client = None
            cls._status = "disconnected"
            cls._session_id = ""
            cls._active_assistant_idx = None
            cls._pending_permissions = []
            cls._mcp_attached = False
            cls._preamble_sent = False
            cls._version += 1
            cls._connect_event.set()
        if client is not None:
            client.close()

    @classmethod
    def shutdown(cls) -> None:
        """Clean shutdown hook called from EditorModule.on_unload()."""
        cls.disconnect()

    @classmethod
    def new_session(cls) -> dict:
        """Open a fresh session on the connected client (or connect if idle)."""
        with cls._lock:
            client = cls._client
            work_cwd = cls._cwd or cls.resolve_workspace_cwd()
        _, _, _, attach = cls._configured_params()
        if client is None or not client.is_alive:
            return cls.connect()
        mcp_servers = [e] if (attach and (e := build_editor_mcp_server(cls._live_server_port()))) else []
        try:
            sess_res, mcp_attached = cls._open_session_with_fallback(client, work_cwd, mcp_servers)
            session_id = str(sess_res.get("sessionId") or "")
            if not session_id:
                raise AcpError("Agent returned empty sessionId from session/new")
            with cls._lock:
                cls._session_id = session_id
                cls._mcp_attached = mcp_attached
                cls._preamble_sent = False
                cls._messages = []
                cls._active_assistant_idx = None
                cls._pending_permissions = []
                if isinstance(sess_res.get("configOptions"), list):
                    cls._config_options = list(sess_res["configOptions"])
                if isinstance(sess_res.get("modes"), dict):
                    cls._modes = dict(sess_res["modes"])
                if isinstance(sess_res.get("models"), dict):
                    cls._models = dict(sess_res["models"])
                cls._last_error = ""
                cls._version += 1
            return {"ok": True, "session_id": session_id}
        except Exception as exc:  # noqa: BLE001
            with cls._lock:
                cls._last_error = str(exc)
                cls._version += 1
            return {"ok": False, "error": str(exc)}

    @classmethod
    def new_session_async(cls) -> None:
        run_in_background("new-session", cls.new_session)

    @classmethod
    def send_prompt(cls, text: str, *, timeout: float = 300.0) -> dict:
        """Send a user prompt, auto-connecting or awaiting connect first if needed."""
        body = str(text or "").strip()
        if not body:
            return {"ok": False, "error": "empty prompt"}

        with cls._lock:
            if cls._status == "busy":
                return {"ok": False, "error": "ACP session is busy"}
            cls._messages.append({"role": "user", "text": body})
            cls._version += 1
            cur_status = cls._status
            ev = cls._connect_event

        if cur_status == "connecting":
            ev.wait(timeout=30.0)

        with cls._lock:
            need_connect = not (
                cls._status == "ready"
                and cls._client is not None
                and cls._client.is_alive
                and cls._session_id
            )
        if need_connect:
            conn = cls.connect()
            if not conn.get("ok"):
                return conn

        try:
            from Application.Editor.EditorSettings import EditorSettings

            use_preamble = bool(EditorSettings.get("agent.acp.workspace_prompt", True))
        except Exception:  # noqa: BLE001
            use_preamble = True
        active_scene = cls.resolve_active_scene_path() if use_preamble else ""

        inject_preamble = False
        with cls._lock:
            if cls._status == "busy":
                return {"ok": False, "error": "ACP session is busy"}
            client = cls._client
            sid = cls._session_id
            seq = cls._connect_seq
            work_cwd = cls._cwd
            mcp_attached = cls._mcp_attached
            if client is None or not sid or cls._status != "ready":
                return {"ok": False, "error": f"ACP session not ready (status={cls._status})"}
            inject_preamble = use_preamble and not cls._preamble_sent
            if inject_preamble:
                cls._preamble_sent = True
            cls._messages.append({
                "role": "assistant",
                "text": "",
                "thought": "",
                "tool_calls": [],
                "stop_reason": "",
            })
            cls._active_assistant_idx = len(cls._messages) - 1
            cls._status = "busy"
            cls._last_error = ""
            cls._version += 1

        wire_body = (
            compose_first_turn_prompt(
                body,
                cwd=work_cwd,
                scene_path=active_scene,
                mcp_attached=mcp_attached,
            )
            if inject_preamble
            else body
        )

        try:
            res = client.prompt(sid, wire_body, timeout=timeout)
            stop_reason = str(res.get("stopReason") or "end_turn")
            with cls._lock:
                if seq == cls._connect_seq:
                    idx = cls._active_assistant_idx
                    if idx is not None and 0 <= idx < len(cls._messages):
                        cls._messages[idx]["stop_reason"] = stop_reason
                    cls._active_assistant_idx = None
                    cls._status = "ready"
                    cls._version += 1
            return {"ok": True, "stop_reason": stop_reason}
        except Exception as exc:  # noqa: BLE001
            with cls._lock:
                if seq == cls._connect_seq:
                    idx = cls._active_assistant_idx
                    had_output = False
                    if idx is not None and 0 <= idx < len(cls._messages):
                        m = cls._messages[idx]
                        had_output = bool(m.get("text") or m.get("thought") or m.get("tool_calls"))
                    if inject_preamble and not had_output:
                        cls._preamble_sent = False
                    cls._active_assistant_idx = None
                    cls._status = "ready" if client.is_alive else "error"
                    cls._last_error = str(exc)
                    cls._version += 1
            return {"ok": False, "error": str(exc)}

    @classmethod
    def send_prompt_async(cls, text: str) -> None:
        run_in_background("prompt", lambda: cls.send_prompt(text))

    @classmethod
    def cancel_prompt(cls) -> None:
        """Request cooperative cancellation of an in-flight ACP prompt."""
        with cls._lock:
            client = cls._client
            sid = cls._session_id
        if client is not None and sid:
            try:
                client.cancel(sid)
            except AcpError:
                pass

    @classmethod
    def resolve_permission(cls, req_id: Any, option_id: str | None) -> bool:
        """Deliver user's permission selection back to the waiting ACP agent."""
        with cls._lock:
            client = cls._client
            remaining = [p for p in cls._pending_permissions if p.get("id") != req_id]
            matched = len(remaining) != len(cls._pending_permissions)
            cls._pending_permissions = remaining
            if matched:
                cls._version += 1
        if client is not None and matched:
            client.reply_permission(req_id, option_id)
        return matched

    @classmethod
    def set_config_option(cls, config_id: str, value: str) -> dict:
        with cls._lock:
            client = cls._client
            sid = cls._session_id
        if client is None or not sid:
            return {"ok": False, "error": "not connected"}
        try:
            res = client.set_config_option(sid, config_id, value)
            with cls._lock:
                if isinstance(res.get("configOptions"), list):
                    cls._config_options = list(res["configOptions"])
                else:
                    for opt in cls._config_options:
                        if opt.get("id") == config_id:
                            opt["currentValue"] = value
                cls._sync_mode_model_from_config_locked()
                cls._version += 1
            return {"ok": True}
        except Exception as exc:  # noqa: BLE001
            with cls._lock:
                cls._last_error = str(exc)
                cls._version += 1
            return {"ok": False, "error": str(exc)}

    @classmethod
    def set_config_option_async(cls, config_id: str, value: str) -> None:
        run_in_background("set-config", lambda: cls.set_config_option(config_id, value))

    @classmethod
    def set_mode(cls, mode_id: str) -> dict:
        with cls._lock:
            client = cls._client
            sid = cls._session_id
        if client is None or not sid:
            return {"ok": False, "error": "not connected"}
        try:
            client.set_mode(sid, mode_id)
            with cls._lock:
                cls._modes["currentModeId"] = mode_id
                cls._version += 1
            return {"ok": True}
        except Exception as exc:  # noqa: BLE001
            with cls._lock:
                cls._last_error = str(exc)
                cls._version += 1
            return {"ok": False, "error": str(exc)}

    @classmethod
    def set_mode_async(cls, mode_id: str) -> None:
        run_in_background("set-mode", lambda: cls.set_mode(mode_id))

    @classmethod
    def set_model(cls, model_id: str) -> dict:
        with cls._lock:
            client = cls._client
            sid = cls._session_id
        if client is None or not sid:
            return {"ok": False, "error": "not connected"}
        try:
            client.set_model(sid, model_id)
            with cls._lock:
                cls._models["currentModelId"] = model_id
                cls._version += 1
            return {"ok": True}
        except Exception as exc:  # noqa: BLE001
            with cls._lock:
                cls._last_error = str(exc)
                cls._version += 1
            return {"ok": False, "error": str(exc)}

    @classmethod
    def set_model_async(cls, model_id: str) -> None:
        run_in_background("set-model", lambda: cls.set_model(model_id))

    @classmethod
    def ping_configured(
        cls,
        *,
        preset_id: str | None = None,
        command: str | None = None,
        args: str | None = None,
        cwd: str | None = None,
    ) -> dict:
        """Probe the configured ACP executable via initialize handshake."""
        eff_preset, eff_cmd, eff_args, _eff_mcp = cls._configured_params(preset_id, command, args)
        resolved, argv, raw_cmd = resolve_launch_spec(eff_preset, eff_cmd, eff_args)
        with cls._lock:
            cls._ping_running = True
            cls._version += 1
        try:
            if not resolved:
                res = {
                    "ok": False,
                    "preset": eff_preset,
                    "command": raw_cmd,
                    "error": f"Executable not found: {raw_cmd or '(empty)'}",
                }
            else:
                res = AcpClient.ping(resolved, argv, cwd=cwd or cls.resolve_workspace_cwd())
                res["preset"] = eff_preset
            with cls._lock:
                cls._last_ping = dict(res)
                cls._version += 1
            return res
        finally:
            with cls._lock:
                cls._ping_running = False
                cls._version += 1

    @classmethod
    def ping_configured_async(cls) -> None:
        with cls._lock:
            if cls._ping_running:
                return
        run_in_background("ping", cls.ping_configured)

    @classmethod
    def clear_messages(cls) -> None:
        with cls._lock:
            cls._messages = []
            cls._active_assistant_idx = None
            cls._version += 1

    @classmethod
    def _sync_mode_model_from_config_locked(cls) -> None:
        for opt in cls._config_options:
            cat = str(opt.get("category") or opt.get("id") or "")
            val = opt.get("currentValue")
            if val is None:
                continue
            if cat == "mode" and cls._modes:
                cls._modes["currentModeId"] = val
            elif cat == "model" and cls._models:
                cls._models["currentModelId"] = val

    @classmethod
    def _ensure_assistant_msg_locked(cls) -> dict:
        idx = cls._active_assistant_idx
        if idx is None or not (0 <= idx < len(cls._messages)):
            cls._messages.append({
                "role": "assistant",
                "text": "",
                "thought": "",
                "tool_calls": [],
                "stop_reason": "",
            })
            idx = len(cls._messages) - 1
            cls._active_assistant_idx = idx
        return cls._messages[idx]

    @classmethod
    def _append_system_note(cls, text: str) -> None:
        with cls._lock:
            cls._messages.append({"role": "system", "text": str(text)})
            cls._version += 1

    @classmethod
    def _on_update(cls, seq: int, update: dict) -> None:
        kind = str(update.get("sessionUpdate") or update.get("type") or "")
        with cls._lock:
            if seq != cls._connect_seq:
                return
            if kind == "agent_message_chunk":
                chunk = _extract_chunk_text(update.get("content"))
                if chunk:
                    cls._ensure_assistant_msg_locked()["text"] += chunk
                    cls._version += 1
            elif kind == "agent_thought_chunk":
                chunk = _extract_chunk_text(update.get("content"))
                if chunk:
                    cls._ensure_assistant_msg_locked()["thought"] += chunk
                    cls._version += 1
            elif kind in ("tool_call", "tool_call_update"):
                msg = cls._ensure_assistant_msg_locked()
                calls = msg.setdefault("tool_calls", [])
                tc_id = str(update.get("toolCallId") or "")
                entry = None
                if tc_id:
                    entry = next((c for c in calls if c.get("id") == tc_id), None)
                if entry is None:
                    entry = {
                        "id": tc_id,
                        "title": str(update.get("title") or update.get("name") or "tool"),
                        "kind": str(update.get("kind") or ""),
                        "status": str(update.get("status") or "pending"),
                    }
                    calls.append(entry)
                else:
                    if update.get("title"):
                        entry["title"] = str(update["title"])
                    if update.get("kind"):
                        entry["kind"] = str(update["kind"])
                    if update.get("status"):
                        entry["status"] = str(update["status"])
                cls._version += 1
            elif kind == "config_option_update":
                opts = update.get("configOptions")
                if isinstance(opts, list):
                    cls._config_options = list(opts)
                    cls._sync_mode_model_from_config_locked()
                    cls._version += 1
            elif kind == "current_mode_update":
                if update.get("currentModeId") is not None:
                    cls._modes["currentModeId"] = update["currentModeId"]
                    cls._version += 1
            elif kind == "usage_update":
                cls._usage = {
                    "used": update.get("used"),
                    "size": update.get("size"),
                }
                cls._version += 1

    @classmethod
    def _on_permission_request(cls, seq: int, req_id: Any, params: dict) -> None:
        tool_call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
        options = params.get("options") if isinstance(params.get("options"), list) else []
        title = str(tool_call.get("title") or tool_call.get("toolCallId") or "Tool call")
        kind = str(tool_call.get("kind") or "")

        try:
            from Application.Editor.EditorSettings import EditorSettings

            policy = str(EditorSettings.get("agent.acp.approval", "ask"))
        except Exception:  # noqa: BLE001
            policy = "ask"

        auto_opt: str | None = None
        if policy == "auto_all":
            auto_opt = _pick_allow_option(options, prefer_once=False)
        elif policy == "auto_edits" and kind.lower() in _AUTO_EDIT_KINDS:
            auto_opt = _pick_allow_option(options, prefer_once=True)

        client: AcpClient | None = None
        with cls._lock:
            if seq != cls._connect_seq:
                return
            client = cls._client
            if auto_opt is None:
                cls._pending_permissions.append({
                    "id": req_id,
                    "title": title,
                    "kind": kind,
                    "options": copy.deepcopy(options),
                })
                cls._version += 1
                return

        if client is not None and auto_opt is not None:
            client.reply_permission(req_id, auto_opt)

    @classmethod
    def _on_stderr(cls, seq: int, line: str) -> None:
        with cls._lock:
            if seq != cls._connect_seq:
                return
            cls._stderr_tail.append(line)
            if len(cls._stderr_tail) > 20:
                cls._stderr_tail = cls._stderr_tail[-20:]

    @classmethod
    def _on_exit(cls, seq: int, returncode: int | None) -> None:
        with cls._lock:
            if seq != cls._connect_seq:
                return
            if cls._status != "disconnected":
                cls._client = None
                cls._session_id = ""
                cls._active_assistant_idx = None
                cls._pending_permissions = []
                if cls._status != "error" and returncode not in (None, 0):
                    cls._last_error = f"ACP process exited with code {returncode}"
                    cls._status = "error"
                elif cls._status != "error":
                    cls._status = "disconnected"
                cls._version += 1

    @classmethod
    def _reset_for_tests(cls, *, allow_auto_connect: bool = False) -> None:
        """Reset singleton state cleanly between test cases."""
        cls.disconnect()
        with cls._lock:
            cls._auto_connect_allowed = bool(allow_auto_connect)
            cls._auto_connect_key = None
            cls._connect_event.set()
            cls._preset = ""
            cls._command = ""
            cls._agent_info = {}
            cls._protocol_version = None
            cls._cwd = ""
            cls._preamble_sent = False
            cls._messages = []
            cls._pending_permissions = []
            cls._config_options = []
            cls._modes = {}
            cls._models = {}
            cls._usage = {}
            cls._last_error = ""
            cls._last_ping = None
            cls._ping_running = False
            cls._stderr_tail = []
            cls._version = 0
