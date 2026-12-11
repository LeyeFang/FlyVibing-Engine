"""AcpClient — JSON-RPC 2.0 over stdio transport for ACP-compatible CLI agents.

All background thread spawns in Application/Editor/Agent/ live in this module
and register cleanly with `ThreadRegistry` (threading_protocol §2/§6).
"""

from __future__ import annotations

import itertools
import json
import os
import subprocess
import threading
import time
from typing import Any, Callable

from Application.Core.ThreadRegistry import ThreadRegistry

_THREAD_SEQ = itertools.count(1)
_CLIENT_SEQ = itertools.count(1)

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def run_in_background(name: str, fn: Callable[[], None]) -> threading.Thread:
    """Spawn a tracked daemon worker thread registered in ThreadRegistry."""
    tname = f"agent:{name}:{next(_THREAD_SEQ)}"

    def _entry() -> None:
        ThreadRegistry.register(tname, owner="Editor.Agent", expect_hz=0.0, note=name)
        try:
            ThreadRegistry.heartbeat(tname)
            fn()
        finally:
            ThreadRegistry.unregister(tname)

    thread = threading.Thread(target=_entry, name=tname, daemon=True)
    thread.start()
    return thread


class AcpError(RuntimeError):
    """Error raised when an ACP request fails or times out."""

    def __init__(self, message: str, *, code: int | None = None, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


class AcpClient:
    """Line-delimited JSON-RPC 2.0 ACP client managing a single child agent CLI."""

    CLIENT_INFO = {"name": "FlyVibing-Engine", "version": "1.2.0"}
    PROTOCOL_VERSION = 1

    def __init__(
        self,
        command: str,
        args: list[str] | tuple[str, ...] = (),
        *,
        cwd: str = "",
        env: dict[str, str] | None = None,
        on_update: Callable[[dict], None] | None = None,
        on_permission_request: Callable[[int | str, dict], None] | None = None,
        on_stderr: Callable[[str], None] | None = None,
        on_exit: Callable[[int | None], None] | None = None,
    ) -> None:
        self.command = str(command)
        self.args = [str(a) for a in args]
        self.cwd = cwd or os.getcwd()
        self.env = dict(env or {})
        self._on_update = on_update
        self._on_permission_request = on_permission_request
        self._on_stderr = on_stderr
        self._on_exit = on_exit

        self._cid = next(_CLIENT_SEQ)
        self._proc: subprocess.Popen[bytes] | None = None
        self._stdout_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None
        self._write_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: dict[int, tuple[threading.Event, dict[str, Any]]] = {}
        self._next_id = itertools.count(1)
        self._closed = False
        self._exit_notified = False

    @property
    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and not self._closed

    def start(self) -> None:
        """Launch subprocess and start stdout/stderr reader threads."""
        if self._proc is not None:
            return
        merged_env = os.environ.copy()
        merged_env.update(self.env)
        merged_env.setdefault("PYTHONIOENCODING", "utf-8")

        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "cwd": self.cwd,
            "env": merged_env,
        }
        if _CREATE_NO_WINDOW:
            popen_kwargs["creationflags"] = _CREATE_NO_WINDOW

        self._proc = subprocess.Popen([self.command, *self.args], **popen_kwargs)

        out_name = f"acp-stdout:{self._cid}"
        err_name = f"acp-stderr:{self._cid}"
        self._stdout_thread = threading.Thread(
            target=self._stdout_loop, args=(out_name,), name=out_name, daemon=True
        )
        self._stderr_thread = threading.Thread(
            target=self._stderr_loop, args=(err_name,), name=err_name, daemon=True
        )
        self._stdout_thread.start()
        self._stderr_thread.start()

    def _stdout_loop(self, reg_name: str) -> None:
        ThreadRegistry.register(reg_name, owner="Editor.Agent", expect_hz=0.0, note="ACP stdout")
        proc = self._proc
        rc: int | None = None
        try:
            pipe = proc.stdout if proc is not None else None
            while pipe is not None and not self._closed:
                try:
                    raw = pipe.readline()
                except (OSError, ValueError):
                    break
                if not raw:
                    break
                ThreadRegistry.heartbeat(reg_name)
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                self._handle_line(line)
        finally:
            if proc is not None:
                rc = proc.poll()
            self._fail_pending("ACP connection closed")
            ThreadRegistry.unregister(reg_name)
            if not self._exit_notified and self._on_exit is not None:
                self._exit_notified = True
                try:
                    self._on_exit(rc)
                except Exception:  # noqa: BLE001
                    pass

    def _stderr_loop(self, reg_name: str) -> None:
        ThreadRegistry.register(reg_name, owner="Editor.Agent", expect_hz=0.0, note="ACP stderr")
        proc = self._proc
        try:
            pipe = proc.stderr if proc is not None else None
            while pipe is not None and not self._closed:
                try:
                    raw = pipe.readline()
                except (OSError, ValueError):
                    break
                if not raw:
                    break
                ThreadRegistry.heartbeat(reg_name)
                line = raw.decode("utf-8", "replace").rstrip()
                if line and self._on_stderr is not None:
                    try:
                        self._on_stderr(line)
                    except Exception:  # noqa: BLE001
                        pass
        finally:
            ThreadRegistry.unregister(reg_name)

    def _handle_line(self, line: str) -> None:
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            if self._on_stderr is not None:
                try:
                    self._on_stderr(line)
                except Exception:  # noqa: BLE001
                    pass
            return
        if not isinstance(msg, dict):
            return

        if "method" in msg and msg.get("id") is not None:
            self._handle_reverse_request(msg["id"], str(msg["method"]), msg.get("params") or {})
            return

        if "method" in msg:
            method = str(msg["method"])
            if method == "session/update" and self._on_update is not None:
                params = msg.get("params") or {}
                update = params.get("update") if isinstance(params, dict) and "update" in params else params
                if isinstance(update, dict):
                    try:
                        self._on_update(update)
                    except Exception:  # noqa: BLE001
                        pass
            return

        if "id" in msg:
            req_id = msg["id"]
            with self._pending_lock:
                entry = self._pending.get(req_id)
            if entry is not None:
                ev, box = entry
                if "error" in msg and msg["error"] is not None:
                    box["error"] = msg["error"]
                else:
                    box["result"] = msg.get("result")
                ev.set()

    def _handle_reverse_request(self, req_id: Any, method: str, params: dict) -> None:
        if method == "session/request_permission":
            if self._on_permission_request is not None:
                try:
                    self._on_permission_request(req_id, params if isinstance(params, dict) else {})
                    return
                except Exception:  # noqa: BLE001
                    pass
            self.reply_permission(req_id, None)
            return
        self._send({
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unsupported client method: {method}"},
        })

    def _send(self, payload: dict) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None or self._closed:
            raise AcpError("ACP process is not running")
        data = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        with self._write_lock:
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
            except OSError as exc:
                raise AcpError(f"ACP write failed: {exc}") from exc

    def _fail_pending(self, reason: str) -> None:
        with self._pending_lock:
            entries = list(self._pending.values())
            self._pending.clear()
        for ev, box in entries:
            if "result" not in box and "error" not in box:
                box["error"] = {"code": -32000, "message": reason}
            ev.set()

    def request(self, method: str, params: dict | None = None, *, timeout: float = 20.0) -> Any:
        """Send a JSON-RPC 2.0 request and wait for its matching response."""
        req_id = next(self._next_id)
        ev = threading.Event()
        box: dict[str, Any] = {}
        with self._pending_lock:
            if self._closed or self._proc is None:
                raise AcpError("ACP connection is closed")
            self._pending[req_id] = (ev, box)
        try:
            self._send({
                "jsonrpc": "2.0",
                "id": req_id,
                "method": method,
                "params": params if params is not None else {},
            })
            if not ev.wait(timeout=max(0.1, float(timeout))):
                raise AcpError(f"ACP request timed out: {method} ({timeout:.1f}s)")
        finally:
            with self._pending_lock:
                self._pending.pop(req_id, None)

        if "error" in box:
            err = box["error"]
            if isinstance(err, dict):
                raise AcpError(
                    str(err.get("message") or err),
                    code=err.get("code"),
                    data=err.get("data"),
                )
            raise AcpError(str(err))
        return box.get("result")

    def notify(self, method: str, params: dict | None = None) -> None:
        """Send a JSON-RPC 2.0 notification (no response expected)."""
        self._send({
            "jsonrpc": "2.0",
            "method": method,
            "params": params if params is not None else {},
        })

    def reply_permission(self, req_id: Any, option_id: str | None) -> None:
        """Send user/policy permission decision back to the agent."""
        if option_id:
            outcome = {"outcome": "selected", "optionId": str(option_id)}
        else:
            outcome = {"outcome": "cancelled"}
        try:
            self._send({"jsonrpc": "2.0", "id": req_id, "result": {"outcome": outcome}})
        except AcpError:
            pass

    # ── High-level ACP RPC wrappers ──────────────────────────────

    def initialize(self, *, timeout: float = 15.0) -> dict:
        res = self.request(
            "initialize",
            {
                "protocolVersion": self.PROTOCOL_VERSION,
                "clientCapabilities": {},
                "clientInfo": dict(self.CLIENT_INFO),
            },
            timeout=timeout,
        )
        return res if isinstance(res, dict) else {}

    def new_session(
        self,
        cwd: str,
        mcp_servers: list[dict] | None = None,
        *,
        timeout: float = 25.0,
    ) -> dict:
        res = self.request(
            "session/new",
            {
                "cwd": cwd or self.cwd,
                "mcpServers": list(mcp_servers or []),
            },
            timeout=timeout,
        )
        return res if isinstance(res, dict) else {}

    def prompt(self, session_id: str, text: str, *, timeout: float = 300.0) -> dict:
        res = self.request(
            "session/prompt",
            {
                "sessionId": session_id,
                "prompt": [{"type": "text", "text": str(text)}],
            },
            timeout=timeout,
        )
        return res if isinstance(res, dict) else {}

    def cancel(self, session_id: str) -> None:
        self.notify("session/cancel", {"sessionId": session_id})

    def set_config_option(
        self, session_id: str, config_id: str, value: str, *, timeout: float = 10.0
    ) -> dict:
        res = self.request(
            "session/set_config_option",
            {"sessionId": session_id, "configId": config_id, "value": value},
            timeout=timeout,
        )
        return res if isinstance(res, dict) else {}

    def set_mode(self, session_id: str, mode_id: str, *, timeout: float = 10.0) -> dict:
        res = self.request(
            "session/set_mode",
            {"sessionId": session_id, "modeId": mode_id},
            timeout=timeout,
        )
        return res if isinstance(res, dict) else {}

    def set_model(self, session_id: str, model_id: str, *, timeout: float = 10.0) -> dict:
        res = self.request(
            "session/set_model",
            {"sessionId": session_id, "modelId": model_id},
            timeout=timeout,
        )
        return res if isinstance(res, dict) else {}

    def _kill_process_tree(self, proc: subprocess.Popen[bytes]) -> None:
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    capture_output=True,
                    timeout=5.0,
                    creationflags=_CREATE_NO_WINDOW,
                )
            except Exception:  # noqa: BLE001
                pass
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                    proc.wait(timeout=1.5)
                except Exception:  # noqa: BLE001
                    pass

    def close(self) -> None:
        """Terminate subprocess tree cleanly and wait for tracked reader threads."""
        if self._closed and self._proc is None:
            return
        self._closed = True
        self._fail_pending("ACP connection closed")
        proc = self._proc
        if proc is not None:
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            if proc.poll() is None:
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    self._kill_process_tree(proc)
        for t in (self._stdout_thread, self._stderr_thread):
            if t is not None and t.is_alive():
                t.join(timeout=2.0)
        if proc is not None:
            for t, pipe in ((self._stdout_thread, proc.stdout), (self._stderr_thread, proc.stderr)):
                if pipe is not None and (t is None or not t.is_alive()):
                    try:
                        pipe.close()
                    except OSError:
                        pass
        self._proc = None
        self._stdout_thread = None
        self._stderr_thread = None

    @classmethod
    def ping(
        cls,
        command: str,
        args: list[str] | tuple[str, ...] = (),
        *,
        cwd: str = "",
        env: dict[str, str] | None = None,
        timeout: float = 15.0,
    ) -> dict:
        """Spawn a short-lived ACP client, run initialize handshake, and tear down."""
        started = time.monotonic()
        stderr_lines: list[str] = []
        client = cls(
            command,
            args,
            cwd=cwd,
            env=env,
            on_stderr=lambda line: stderr_lines.append(line),
        )
        try:
            client.start()
            res = client.initialize(timeout=timeout)
            elapsed_ms = int(round((time.monotonic() - started) * 1000.0))
            return {
                "ok": True,
                "command": command,
                "args": list(args),
                "elapsed_ms": elapsed_ms,
                "protocol_version": res.get("protocolVersion"),
                "agent_info": res.get("agentInfo") or {},
                "auth_methods": res.get("authMethods") or [],
                "capabilities": res.get("agentCapabilities") or {},
            }
        except Exception as exc:  # noqa: BLE001
            elapsed_ms = int(round((time.monotonic() - started) * 1000.0))
            tail = " | ".join(stderr_lines[-3:]) if stderr_lines else ""
            err_msg = f"{exc} ({tail})" if tail else str(exc)
            return {
                "ok": False,
                "command": command,
                "args": list(args),
                "elapsed_ms": elapsed_ms,
                "error": err_msg,
            }
        finally:
            client.close()
