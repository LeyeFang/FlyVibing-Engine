"""
LiveCommandServer — 编辑器实时命令总线（给 agent 的 MCP 热注入通道）。

架构（详见 Doc/Dev/editor_live_protocol.md）:
    socket 线程(仅收 JSON → 入队 → 等待回执)
        → queue.Queue（门缝）
        → 主线程 pump（EditorLayer.OnUpdate 每帧 drain）
        → op 处理器（复用编辑器现有 API：SimulationController / ViewportController / ...）

线程纪律（free-threading 无 GIL，硬约束）:
    - socket 线程只做 JSON 编解码 + 入队 + 等待回执;
    - 一切编辑器状态变更只在主线程 pump() 中执行 —
      与人类点按钮走完全相同的代码路径。

端点: 127.0.0.1:<port>（仅回环; 默认 8977; 优先级: 参数 > 环境变量 MGE_EDITOR_MCP_PORT > Settings server.port）。
协议: NDJSON — 一行一条 JSON:
    请求  {"id": 1, "op": "sim.play", "args": {}}
    回执  {"id": 1, "ok": true,  "result": {...}}
          {"id": 1, "ok": false, "error": "..."}

二进制尾随帧（v2 — 图像通道）:
    若回执行 result 中声明 binary_bytes=N（如 frame.fetch 的就绪帧）, 则该行之后
    紧跟 N 字节裸负载（RGBA8, bottom-up）; 客户端必须先读行、再精确读 N 字节。
    PNG 编码不在引擎侧 — 由 MCP 进程处理（不阻塞渲染/主线程）。
"""

from __future__ import annotations

import json
import os
import queue
import socket
import threading

DEFAULT_PORT = 8977
_ENV_PORT = "MGE_EDITOR_MCP_PORT"
_PUMP_TIMEOUT = 15.0    # 主线程回执等待上限（秒; 逐 op 可覆盖）
# 长任务 op 的主线程等待上限覆盖（引擎侧单一来源; 与 ops.py call_timeout 同口径, 服务器上限≥客户端）
_OP_PUMP_TIMEOUT_OVERRIDES = {
    "project.open": 120.0,     # 大工程资源+场景全量加载
    "project.export": 900.0,   # 游戏层复制 runtime 镜像（数百 MB / 上万文件）— 分钟级
    # 抓帧是"即时"op: 主线程若被 GL 驱动/模态阻塞, 让客户端快速拿到结论,
    # 而不是陪着等 15s（客户端侧 per-call 上限 3s, 这里要更短）
    "frame.request": 2.5,
    "frame.fetch": 2.5,
}
_MAX_OPS_PER_FRAME = 16

def _as_list(value) -> list[str]:
    """逗号串 / 列表 → 字符串列表（`instance.describe` 的 tags/touches 两种写法都收）。"""
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()] if str(value).strip() else []


class LiveCommandServer:
    """编辑器命令总线（类级单例; 随编辑器生命周期启停）。"""

    _sock: socket.socket | None = None
    _thread: threading.Thread | None = None
    _queue: "queue.Queue[dict] | None" = None
    _ops: dict[str, object] = {}
    # ── 扩展 op（增量扫描通道: ExtensionManager 注册, 不入核心注册表/守卫计数） ──
    _ext_ops: dict[str, object] = {}          # op 名 → handler
    _ext_ops_owner: dict[str, str] = {}       # op 名 → 扩展 id
    _ext_ops_summary: dict[str, str] = {}     # op 名 → 摘要
    # 逐帧输入动作（ui.click / ui.drag）: 渲染帧在 backend new_frame 之后推进一步。
    _input_actions: "list[dict]" = []
    _input_events: "list[tuple]" = []
    _input_frame: int = 0
    port: int = 0
    _running: bool = False

    # ════════════════════════════════════════════════════════════
    # 生命周期（主线程调用）
    # ════════════════════════════════════════════════════════════

    @classmethod
    def start(cls, port: int | None = None) -> bool:
        """启动监听（幂等）。

        端口优先级: 显式参数 > 环境变量 MGE_EDITOR_MCP_PORT > Settings 的 server.port > 8977。
        port=0 → 系统分配（测试用）。
        """
        if cls._running:
            return True
        if port is None:
            raw = os.environ.get(_ENV_PORT, "").strip()
            if raw:
                try:
                    port = int(raw)
                except ValueError:
                    port = DEFAULT_PORT
            else:
                try:
                    from Application.Editor.EditorSettings import EditorSettings
                    port = int(EditorSettings.get("server.port", DEFAULT_PORT))
                except Exception:  # noqa: BLE001 — 设置不可用/无头 → 默认端口
                    port = DEFAULT_PORT

        cls._queue = queue.Queue()
        cls._register_ops()

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
            sock.listen(4)
        except OSError as e:
            print(f"[Live] WARNING: cannot bind 127.0.0.1:{port} ({e}) — command server disabled")
            try:
                sock.close()
            except OSError:
                pass
            return False

        cls.port = sock.getsockname()[1]
        cls._sock = sock
        cls._running = True
        # 端口台账: 后来者（另一个 agent / 编辑器）查端口时能看到「谁 / 为什么 / 涉及什么」。
        # 只有配置端口才登记（port=0 是测试用的系统分配端口，登记会污染共享台账）。
        if int(port or 0) > 0:
            try:
                from Application.Editor.Services.PortLedger import register as ledger_register
                ledger_register(cls.port)
            except Exception as e:  # noqa: BLE001 — 台账不可用不应阻塞命令总线
                print(f"[Live] port ledger register failed: {e}")
        cls._thread = threading.Thread(
            target=cls._accept_loop, name="LiveCommandServer", daemon=True
        )
        cls._thread.start()
        print(
            f"[Live] Editor command server on 127.0.0.1:{cls.port} "
            f"(NDJSON) — ops: {', '.join(sorted(cls._ops))}"
        )
        return True

    @classmethod
    def stop(cls) -> None:
        """停止监听（编辑器关闭时调用; 幂等）。"""
        cls._running = False
        cls._input_actions.clear()
        cls._input_events.clear()
        try:
            from Application.Editor.Services.PortLedger import unregister as ledger_unregister
            ledger_unregister()
        except Exception:  # noqa: BLE001 — 退出路径不因台账失败而中断
            pass
        sock, cls._sock = cls._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    # ════════════════════════════════════════════════════════════
    # socket 线程（绝不触碰编辑器状态）
    # ════════════════════════════════════════════════════════════

    @classmethod
    def _accept_loop(cls) -> None:
        from Application.Core.ThreadRegistry import ThreadRegistry

        _reg = "LiveCommandServer"
        ThreadRegistry.register(_reg, owner="LiveCommandServer", expect_hz=2.0,
                                note="accept 循环 (0.5s 超时); 空闲正常")
        try:
            while cls._running and cls._sock is not None:
                ThreadRegistry.heartbeat(_reg)
                try:
                    cls._sock.settimeout(0.5)
                    conn, _addr = cls._sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                threading.Thread(
                    target=cls._handle_client, args=(conn,), daemon=True
                ).start()
        finally:
            ThreadRegistry.unregister(_reg)

    @classmethod
    def _handle_client(cls, conn: socket.socket) -> None:
        from Application.Core.ThreadRegistry import ThreadRegistry

        _reg = f"live-client:{threading.get_ident()}"
        ThreadRegistry.register(_reg, owner="LiveCommandServer", expect_hz=0.0,
                                note="每连接一线程; 阻塞 recv 不推进心跳=正常")
        try:
            reader = conn.makefile("r", encoding="utf-8", newline="\n")
            for line in reader:
                line = line.strip()
                if not line:
                    continue
                ThreadRegistry.heartbeat(_reg)
                resp = cls._dispatch_line(line)
                payload = None
                result = resp.get("result")
                if isinstance(result, dict) and "_payload" in result:
                    payload = result.pop("_payload")   # 二进制尾随帧: 行后追加, 不入 JSON
                conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
                if payload:
                    conn.sendall(payload)
        except (OSError, ValueError):
            pass
        finally:
            ThreadRegistry.unregister(_reg)
            try:
                conn.close()
            except OSError:
                pass

    @classmethod
    def _dispatch_line(cls, line: str) -> dict:
        """解析一条请求 → 入队 → 等待主线程回执 → 组装响应。"""
        try:
            req = json.loads(line)
            if not isinstance(req, dict):
                raise ValueError("request must be a JSON object")
            rid = req.get("id")
            op = str(req.get("op") or "")
            args = req.get("args") or {}
            if not isinstance(args, dict):
                raise ValueError("args must be a JSON object")
        except ValueError as e:
            return {"id": None, "ok": False, "error": f"invalid request: {e}"}

        if cls._queue is None or not cls._running:
            return {"id": rid, "ok": False, "error": "server not running"}

        work = {"id": rid, "op": op, "args": args, "event": threading.Event()}
        cls._queue.put(work)
        wait_timeout = _OP_PUMP_TIMEOUT_OVERRIDES.get(op, _PUMP_TIMEOUT)
        if not work["event"].wait(timeout=wait_timeout):
            return {"id": rid, "ok": False, "error": "timeout waiting for editor main thread"}
        if work.get("ok"):
            return {"id": rid, "ok": True, "result": work.get("result")}
        return {"id": rid, "ok": False, "error": work.get("error")}

    # ════════════════════════════════════════════════════════════
    # 主线程 pump（EditorLayer.OnUpdate 每帧调用）
    # ════════════════════════════════════════════════════════════

    @classmethod
    def pump(cls, max_ops: int = _MAX_OPS_PER_FRAME) -> None:
        """取队列中的命令在本线程执行（每帧限量，保证帧率）。"""
        # 主线程维护点: 扩展挂起的停用请求（窗口 X 关闭等 — 每帧, 与 op 同线程）
        try:
            from Application.Editor.Extensions.ExtensionManager import ExtensionManager
            ExtensionManager.consume_pending_disables()
        except Exception:  # noqa: BLE001 — 无扩展体系环境跳过
            pass
        q = cls._queue
        if q is None:
            return
        for _ in range(max_ops):
            try:
                work = q.get_nowait()
            except queue.Empty:
                return
            try:
                handler = cls._ops.get(work["op"])
                if handler is None:
                    handler = cls._ext_ops.get(work["op"])
                if handler is None:
                    raise ValueError(
                        f"unknown op: '{work['op']}' "
                        f"(core: {len(cls._ops)}; extension ops: {', '.join(sorted(cls._ext_ops)) or 'none'} "
                        f"— see extension.list)"
                    )
                work["result"] = handler(work["args"])
                work["ok"] = True
            except Exception as e:  # noqa: BLE001
                work["ok"] = False
                work["error"] = f"{type(e).__name__}: {e}"
            tag = "ok" if work.get("ok") else f"ERR {work.get('error')}"
            print(f"[Live] id={work['id']} op={work['op']} → {tag}")
            work["event"].set()

    # ════════════════════════════════════════════════════════════
    # op 处理器（全部在主线程执行; 复用编辑器现有 API）
    # ════════════════════════════════════════════════════════════

    @classmethod
    def _register_ops(cls) -> None:
        cls._ops = {
            "sim.play": cls._op_sim_play,
            "sim.stop": cls._op_sim_stop,
            "sim.state": cls._op_sim_state,
            "instance.info": cls._op_instance_info,
            "instance.describe": cls._op_instance_describe,
            "view.set_mode": cls._op_view_set_mode,
            "view.set_grid": cls._op_view_set_grid,
            "ui.panels": cls._op_ui_panels,
            "ui.panel": cls._op_ui_panel,
            "ui.mouse": cls._op_ui_mouse,
            "ui.mouse_button": cls._op_ui_mouse_button,
            "ui.click": cls._op_ui_click,
            "ui.drag": cls._op_ui_drag,
            "ui.wheel": cls._op_ui_wheel,
            "ui.key": cls._op_ui_key,
            "camera.get": cls._op_camera_get,
            "camera.set": cls._op_camera_set,
            "graph.list": cls._op_graph_list,
            "graph.types": cls._op_graph_types,
            "graph.add": cls._op_graph_add,
            "graph.link": cls._op_graph_link,
            "graph.unlink": cls._op_graph_unlink,
            "graph.remove_node": cls._op_graph_remove_node,
            "graph.set_props": cls._op_graph_set_props,
            "graph.set_description": cls._op_graph_set_description,
            "graph.group.merge": cls._op_graph_group_merge,
            "graph.group.ungroup": cls._op_graph_group_ungroup,
            "graph.group.delete": cls._op_graph_group_delete,
            "graph.group.destroy": cls._op_graph_group_destroy,
            "graph.export": cls._op_graph_export,
            "graph.import": cls._op_graph_import,
            "graph.fit": cls._op_graph_fit,
            "graph.validate.start": cls._op_graph_validate_start,
            "graph.validate.state": cls._op_graph_validate_state,
            "graph.validate.report": cls._op_graph_validate_report,
            "graph.validate.cancel": cls._op_graph_validate_cancel,
            # ── 诊断：控制台日志（stdout/stderr tee 环形缓冲） ──
            "console.tail": cls._op_console_tail,
            # ── 诊断：Debug ▸ Terminal 事件上报配置 ──
            "debug.events": cls._op_debug_events,
            "project.open": cls._op_project_open,
            "project.save": cls._op_project_save,
            "project.export": cls._op_project_export,
            # ── 扩展体系（L1, M0; 扩展 op 本身经 register_extension_ops 增量注册） ──
            "extension.list": cls._op_extension_list,
            "extension.docs": cls._op_extension_docs,
            "extension.python": cls._op_extension_python,
            "extension.enable": cls._op_extension_enable,
            "extension.disable": cls._op_extension_disable,
            "extension.reload": cls._op_extension_reload,
            "extension.rescan": cls._op_extension_rescan,
            # ── settings（编辑器全局设置; 与设置面板同一业务单点 EditorSettings） ──
            "settings.get": cls._op_settings_get,
            "settings.set": cls._op_settings_set,
            "frame.request": cls._op_frame_request,
            "frame.fetch": cls._op_frame_fetch,
            "threads.snapshot": cls._op_threads_snapshot,
            "renderer.snapshot": cls._op_renderer_snapshot,
            "perf.profile": cls._op_perf_profile,
            "perf.phases": cls._op_perf_phases,
            "path.roots": cls._op_path_roots,
            # ── v3: 实体 / 选中 / 组件 / 场景 / 资源 ──
            "entity.list": cls._op_entity_list,
            "entity.get": cls._op_entity_get,
            "entity.add": cls._op_entity_add,
            "entity.rename": cls._op_entity_rename,
            "entity.delete": cls._op_entity_delete,
            "entity.transform": cls._op_entity_transform,
            "entity.visible": cls._op_entity_visible,
            "entity.reparent": cls._op_entity_reparent,
            "selection.get": cls._op_selection_get,
            "selection.set": cls._op_selection_set,
            "selection.clear": cls._op_selection_clear,
            "component.types": cls._op_component_types,
            "component.list": cls._op_component_list,
            "component.add": cls._op_component_add,
            "component.remove": cls._op_component_remove,
            "component.get": cls._op_component_get,
            "component.set": cls._op_component_set,
            "scene.list": cls._op_scene_list,
            "scene.switch": cls._op_scene_switch,
            "scene.create": cls._op_scene_create,
            "scene.save": cls._op_scene_save,
            "scene.load": cls._op_scene_load,
            "device.save": cls._op_device_save,
            "resource.list": cls._op_resource_list,
            "resource.find": cls._op_resource_find,
            "resource.material.get": cls._op_resource_material_get,
            "hotkeys.list": cls._op_hotkeys_list,
            "editor.quit": cls._op_editor_quit,
        }

    @staticmethod
    def _op_hotkeys_list(args: dict) -> dict:
        """热键总表（Help ▸ Hot Keys 面板同源）。`scope` 可选：过滤作用域。"""
        from Application.Core.Input.Hotkeys import SCOPE_ORDER, snapshot
        from Application.Editor.HotkeyActions import register_editor_hotkeys
        from Application.Editor.I18n import t_optional

        register_editor_hotkeys()      # 面板/CLI 先于装配期调用时的保险（幂等）
        scope = str(args.get("scope") or "").strip().lower() or None
        if scope is not None and scope not in SCOPE_ORDER:
            raise ValueError(f"unknown scope {scope!r} (expected one of {', '.join(SCOPE_ORDER)})")
        rows = snapshot(t_optional, scope=scope)
        return {"count": len(rows), "scopes": list(SCOPE_ORDER), "hotkeys": rows}

    @staticmethod
    def _op_threads_snapshot(args: dict) -> dict:
        """线程注册表快照（协议: Doc/Dev/threading_protocol.md; 工具: Utils/Dev/thread_probe.py）。"""
        from Application.Core.ThreadRegistry import ThreadRegistry

        return ThreadRegistry.snapshot()

    @staticmethod
    def _op_device_save(args: dict) -> dict:
        """不停采保存设备会话（与图节点 SaveDeviceData 同实现）。

        args: device/device_name（空 = 自动绑定唯一会话）、save_scope/
              scope（session|buffer）、elapsed_s、pool、tag、pump。

        ★ 设备层是**可选扩展**（O9 同一规则）: 精简安装/产物里可能没有
          `Application.Functions.VirtualDevice`，此时返回可操作错误而不是抛
          ImportError（后者会让整个 op 变成引擎崩溃）。
        """
        from Application.Core.Extension.OptionalExtensions import module as _opt_module

        devices = _opt_module("VirtualDevice")
        if devices is None or not callable(getattr(devices, "save_record", None)):
            return {
                "ok": False,
                "error": "extension_unavailable",
                "detail": "device extension ('virtual') is not installed in this build — "
                          "SaveDeviceData needs it; enable/install the Virtual Device "
                          "extension, or add the node's extension to the export",
            }

        def _as_bool(value, default=True):
            if value is None:
                return default
            if isinstance(value, bool):
                return value
            return str(value).strip().lower() not in ("", "0", "false", "no", "off")

        try:
            elapsed = float(args.get("elapsed_s", 0.0) or 0.0)
        except (TypeError, ValueError):
            elapsed = 0.0
        name = str(args.get("device") or args.get("device_name") or "").strip()
        scope = str(args.get("save_scope") or args.get("scope") or "session").strip().lower()
        pool = str(args.get("pool") or "").strip() or None
        ok, detail, info = devices.save_record(
            name, save_scope=scope, elapsed_s=elapsed, pool=pool,
            tag=str(args.get("tag") or ""), pump=_as_bool(args.get("pump", True)))
        result = {"ok": bool(ok), "detail": detail}
        result.update(info)
        return result

    @staticmethod
    def _op_renderer_snapshot(args: dict) -> dict:
        """渲染器状态快照（协议: Doc/Dev/rendering_protocol.md）。

        后端类型 / GL 信息 (渲染线程采集缓存) / 资源计数 / 视口 / 帧统计。
        无渲染器（无头/未初始化）→ available=false, 不报错。
        """
        from Application.Editor.EditorHost import EditorHost

        renderer = (getattr(EditorHost, "editor_renderer", None)
                    or getattr(EditorHost, "renderer", None))
        if renderer is None:
            return {"available": False, "reason": "no renderer (headless / not initialized)"}

        def _count(attr: str) -> int:
            return len(getattr(renderer, attr, None) or {})

        stats: dict = {}
        try:
            stats = EditorHost._get_profiler().get_current_stats()
        except Exception:  # noqa: BLE001
            pass
        # overlay 真身: OpenGL 后端存于 _resources._overlay_gpu_resources（基类占位字典未使用）
        overlay_res = (getattr(renderer, "_overlay_gpu_resources", None)
                       or getattr(renderer, "registered_overlays", None) or {})
        overlays = sorted(overlay_res.keys())
        return {
            "available": True,
            "backend": type(renderer).__name__,
            "gl": dict(getattr(renderer, "gl_info", None) or {}),
            "viewport": [int(getattr(renderer, "viewport_width", 0)),
                         int(getattr(renderer, "viewport_height", 0))],
            "counts": {
                "entities": _count("registered_entities"),
                "meshes": _count("registered_meshes"),
                "shaders": _count("registered_shaders"),
                "textures": _count("registered_textures"),
                "overlays": len(overlay_res),
            },
            "overlays": overlays,
            "stats": stats,
            "phases": _phase_snapshot(),
        }

    @staticmethod
    def _op_path_roots(args: dict) -> dict:
        """路径根与宏（`path.roots [resolve=<spec>]`）。

        为什么要有这个 op: 宏的代价是"看不出最终落点"，而这个 op 就是那个出口 ——
        agent / 扩展开发者不用翻文档或猜 `os.getcwd()`，直接问引擎"我现在在哪、
        这个 spec 会落在哪"。与 `ctx.paths`（扩展侧门面）同源同实现。

        Args:
            resolve: 可选。一个路径 spec（可含 `<Macro>`），返回解析后的绝对路径。
            text:    true = 附带人读摘要。
        """
        from Application.Core.FileSystem.DataPaths import (
            MACRO_NAMES,
            PathMacroError,
            data_roots,
            expand_macros,
        )

        roots = data_roots()
        macros = {
            f"<{name}>": roots.get(key, "")
            for name, key in (("EngineRoot", "engine"), ("ProjectRoot", "project"),
                              ("GameRoot", "game"), ("OutputRoot", "output"),
                              ("Cwd", "cwd"))
        }
        out: dict = {
            "roots": dict(roots),
            "macros": macros,
            "known_macros": [f"<{n}>" for n in MACRO_NAMES],
            "aliases": {"<EditorRoot>": "<EngineRoot>"},
            "relative_to": {"output": roots.get("output", ""),
                            "project": roots.get("project", ""),
                            "cwd": roots.get("cwd", "")},
        }
        spec = str(args.get("resolve") or "").strip()
        if spec:
            try:
                out["resolve"] = {
                    "spec": spec,
                    "expanded": expand_macros(spec, roots),
                    "absolute": _resolve_for_op(spec, roots),
                }
            except PathMacroError as exc:
                out["resolve"] = {"spec": spec, "error": str(exc)}
        if _truthy(args.get("text")):
            lines = [f"{k} = {v}" for k, v in out["roots"].items()]
            if out.get("resolve"):
                r = out["resolve"]
                lines.append(f"resolve({r['spec']!r}) -> "
                             f"{r.get('absolute') or r.get('error')}")
            out["text"] = "\n".join(lines)
        return out

    @staticmethod
    def _op_perf_profile(args: dict) -> dict:
        """开关分相计时（`perf.profile on=true|false [target=editor|pie|all]`）。

        为什么是独立 op: 分相有开销（每相两次 `perf_counter`），测量本身会
        改变被测对象。默认关，需要时打开、看完关掉。
        """
        target = str(args.get("target") or "editor").strip().lower()
        want = args.get("on", args.get("enabled"))
        profilers = _perf_profilers(target)
        if not profilers:
            return {"target": target, "enabled": {},
                    "reason": "no profiler for target (PIE not running?)"}
        if want is None:
            if _truthy(args.get("reset")):
                for prof in profilers.values():
                    prof.phases.reset()
            return {"target": target,
                    "enabled": {name: bool(p.phases.enabled)
                                for name, p in profilers.items()},
                    "diag": {name: {"started": p._is_started,
                                    "window_frames": (len(p._frame_times_ms)
                                                      if p._frame_times_ms else 0),
                                    "phase_states": len(p.phases._states),
                                    "last_tick": p._last_tick_time}
                             for name, p in profilers.items()},
                    "hint": "pass on=true/false to toggle; reset=true to clear samples"}
        enabled = {name: p.phases.set_enabled(_truthy(want))
                   for name, p in profilers.items()}
        # ★ 已开启时 set_enabled 不会清样本（避免误丢数据）；要干净的降温实验
        #   必须显式 reset，否则两段不同状态的样本会混在一起（实测踩过）。
        if _truthy(want) and _truthy(args.get("reset")):
            for prof in profilers.values():
                prof.phases.reset()
        return {"target": target, "enabled": enabled,
                "reset": _truthy(args.get("reset")),
                "note": "samples are cleared when enabling"}

    @staticmethod
    def _op_perf_phases(args: dict) -> dict:
        """分相统计快照（`perf.phases [target=editor|pie|all] [text=true]`）。"""
        target = str(args.get("target") or "all").strip().lower()
        profilers = _perf_profilers(target)
        out: dict = {"target": target, "profiles": {}}
        for name, prof in profilers.items():
            entry: dict = {"snapshot": prof.phases.snapshot()}
            if _truthy(args.get("text")):
                entry["text"] = prof.phases.report_text()
            out["profiles"][name] = entry
        if not profilers:
            out["reason"] = "no profiler for target (PIE not running?)"
        return out

    @staticmethod
    def _pie_runnability_warning() -> str | None:
        """PIE 可运行性检查 (2026-10-16): 场景有 MeshRenderer 实体但节点图里
        没有任何 EntitySpawn 生成器 → 运行时画面将是空的。

        语义依据: 编辑器实体只是"模板"; PIE/成品只渲染节点图生成的内容
        (graph_rules §PIE 模板语义)。该检查专门拦截"建完场景直接 Play,
        画面什么都没有"的误判 — 检查自身任何失败都不影响 play。
        """
        try:
            import esper
            from Application.Core.Scene.BasicComponents import MeshRenderer

            mesh_count = sum(1 for _eid, _mr in esper.get_component(MeshRenderer))
            if mesh_count == 0:
                return None
            canvas = None
            try:
                canvas = _node_canvas()
            except Exception:  # noqa: BLE001 — 面板未创建 (无头) → 回退场景内图
                scene = _editor_host().get_active_scene()
                canvas = getattr(scene, "node_graph", None) if scene is not None else None
            if canvas is not None:
                for _nid, inst in (canvas.nodes.items() if hasattr(canvas, "nodes") else []):
                    if getattr(inst, "node_type", None) == "EntitySpawn":
                        return None
            return ("scene has %d MeshRenderer entit%s but the node graph has no "
                    "EntitySpawn node — PIE will render nothing (editor entities are "
                    "templates; runtime content is spawned by the graph, e.g. "
                    "OnGameStart -> EntitySpawn(template=<entity name>))"
                    % (mesh_count, "y" if mesh_count == 1 else "ies"))
        except Exception:  # noqa: BLE001 — 检查失败不阻塞 play
            return None

    @staticmethod
    def _op_sim_play(args: dict) -> dict:
        """Run 按钮语义 — 请求 PIE 启动（主线程帧末由 SimulationController 消费）。

        启动前跑硬预检（`SimulationController.preflight_problems`）：有未注册节点类型
        等"必然不生效"的问题时**拒绝启动**并返回 error（`force=true` 可强制）。
        """
        from Application.Editor.UI.controllers.SimulationController import (
            SimulationController,
            SimulationState,
        )

        if SimulationController.get_state() != SimulationState.STOPPED:
            return {
                "requested": False,
                "state": SimulationController.get_state_label(),
                "note": "already running/paused",
            }
        force = bool(args.get("force"))
        auto_fix = bool(args.get("auto_fix"))
        problems = [] if force else SimulationController.preflight_problems()
        fixed: list[str] = []
        if problems and auto_fix:
            # 一键修复: 启用缺失扩展 → 画布就地补位 → 重跑预检
            from Application.Editor.Extensions.ExtensionManager import ExtensionManager
            for p in problems:
                for ext_id in p.get("owners", []) or []:
                    try:
                        ExtensionManager.enable(str(ext_id))
                        fixed.append(str(ext_id))
                    except Exception as exc:  # noqa: BLE001 — 单个扩展失败不拖垮尝试
                        print(f"[Live] auto_fix: enable {ext_id} failed: {exc}")
            if fixed:
                problems = SimulationController.preflight_problems()
        if problems:
            for p in problems:
                print(f"[Live] ERROR: {p.get('message')}")
            payload = {
                "requested": False,
                "error": "preflight_failed",
                "problems": problems,
                "note": "run aborted before PIE start; pass force=true to override, "
                        "auto_fix=true to enable the missing extensions first",
            }
            if fixed:
                payload["auto_fix_applied"] = fixed
            return payload
        if force:
            unknown = getattr(SimulationController._active_canvas(), "unknown_node_types", None) or {}
            SimulationController.forced_unknown_types = dict(unknown)
            if unknown:
                print(f"[Live] WARNING: force=true — running with unregistered node types: "
                      f"{', '.join(sorted(unknown))}")
        else:
            SimulationController.forced_unknown_types = {}
        warning = LiveCommandServer._pie_runnability_warning()
        if warning:
            print(f"[Live] WARNING: {warning}")
        lockstep = _truthy(args.get("lockstep"))
        started = bool(SimulationController.play(lockstep=lockstep))
        result: dict = {"requested": started, "lockstep": lockstep}
        if started:
            result["state"] = "pending_start"
        else:
            result["state"] = SimulationController.get_state_label()
            result["error"] = SimulationController.last_error or "play refused"
        if fixed:
            result["auto_fix_applied"] = fixed
        if warning:
            result["warning"] = warning
        return result

    @staticmethod
    def _op_view_set_mode(args: dict) -> dict:
        """场景类型按钮语义（Scene Type: 3D / 2D / Overlay）— 与 ScenePanel 按钮同路径。

        ① SceneBrowserController.set_game_type: 写 scene.game_type（决定 PIE 启动时用哪台
           场景摄像机; game_type=2d → 运行时使用 DefaultCamera2D 俯视正交）;
        ② ViewportController.switch_to_*: 编辑器视口（EditorCamera）切换 + 矩阵刷新。
        无活跃场景时（无头环境）只执行 ②。
        """
        from Application.Editor.UI.controllers.ViewportController import ViewportController

        mode = str(args.get("mode", "2d")).lower()
        if mode not in ("2d", "3d", "overlay"):
            raise ValueError(f"unsupported mode: {mode!r} (expected '2d', '3d' or 'overlay')")

        game_type = None
        try:
            from Application.Editor.EditorHost import EditorHost
            from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController
            if getattr(EditorHost, "scene", None) is not None:
                SceneBrowserController.set_game_type(mode)
                game_type = SceneBrowserController.get_game_type()
        except Exception as e:  # noqa: BLE001 — 场景侧失败不阻塞视口切换
            game_type = f"<scene error: {e}>"

        if mode == "2d":
            ViewportController.switch_to_2d()
        elif mode == "3d":
            ViewportController.switch_to_3d()
        else:
            ViewportController.switch_to_overlay()
        return {"mode": mode, "label": ViewportController.get_mode_label(), "game_type": game_type}

    @staticmethod
    def _op_view_set_grid(args: dict) -> dict:
        """显示/隐藏编辑器网格 — 与 View 菜单 Show Grid 同路径 (Grid.set_visible)。"""
        from Application.Editor.Gizmos.Grid import Grid

        if "visible" not in args:
            raise ValueError("visible is required (true/false)")
        state = Grid.set_visible(bool(args.get("visible")))
        return {"visible": state}

    # ── 界面面板（打开/关闭闭环 — 与 View 菜单同路径: 写 panel.visible） ──

    @staticmethod
    def _panel_state(panel) -> dict:
        ext_id = getattr(panel, "ext_id", "")
        return {
            "name": str(getattr(panel, "name", "")),
            "visible": bool(getattr(panel, "visible", False)),
            "kind": "extension" if ext_id else "builtin",
            "ext_id": str(ext_id or ""),
            "title_key": str(getattr(panel, "title_key", "") or ""),
        }

    @classmethod
    def _op_ui_panels(cls, args: dict) -> dict:
        """列出编辑器面板（内置 + 扩展窗口）及其可见性 — agent 侧发现入口。"""
        from Application.Editor.UI.UIManager import UIManager

        panels = [cls._panel_state(p) for p in list(UIManager._panels)
                  if not str(getattr(p, "name", "")).startswith("##")]
        return {"panels": panels, "count": len(panels),
                "visible": sum(1 for p in panels if p["visible"])}

    @staticmethod
    def _op_ui_panel(args: dict) -> dict:
        """单个面板的读/写（闭环）: 省略 visible/toggle = 只读; 两者都省略也能查状态。

        ``visible=true`` 等同 View 菜单勾选（打开）; ``visible=false`` 关闭;
        ``toggle=true`` 取反。返回写入后的真实状态（下一渲染帧生效）。
        """
        from Application.Editor.UI.UIManager import UIManager

        name = str(args.get("name", "")).strip()
        if not name:
            names = [str(p.name) for p in list(UIManager._panels)]
            raise ValueError(f"name is required; available panels: {names}")
        panel = UIManager.find(name)
        if panel is None:
            names = [str(p.name) for p in list(UIManager._panels)]
            raise ValueError(f"unknown panel {name!r}; available panels: {names}")

        before = bool(panel.visible)
        if "visible" in args:
            panel.visible = bool(args.get("visible"))
        elif bool(args.get("toggle")):
            panel.visible = not panel.visible
        state = LiveCommandServer._panel_state(panel)
        state["changed"] = bool(panel.visible) != before
        if name == "Node Editor":
            # 只读诊断：面板宽度 / 缩放 / 节点屏幕矩形 / 选中态
            canvas = getattr(panel, "_canvas", None)
            selected = sorted(getattr(panel, "_selection_snapshot", set()) or set())
            selected_groups: list[str] = []
            if canvas is not None:
                try:
                    # ★ 不能用 node-editor 原生 get_selected_nodes()：该 op 在
                    #   渲染帧之外执行，Node Editor 标签页未激活时没有当前
                    #   editor context，会直接访问空指针崩溃。选择快照和
                    #   组 id 映射都是纯 Python，可安全查询。
                    selected_groups = sorted({
                        gid for eid in selected
                        if (gid := panel._group_for_editor_id(canvas, int(eid)))
                    })
                except Exception:  # noqa: BLE001
                    pass
            try:
                from imgui_bundle import imgui as _imgui

                # 无头测试/编辑器尚未创建 ImGui 上下文时，任何 imgui 状态
                # 读取都会触发原生访问违例（Python 无法捕获）。先判空。
                if _imgui.get_current_context() is None:
                    mouse_view = None
                    mouse_down = False
                else:
                    mouse = _imgui.get_mouse_pos()
                    if abs(float(mouse.x)) > 1e6 or abs(float(mouse.y)) > 1e6:
                        mouse_view = None
                    else:
                        mouse_view = [round(float(mouse.x), 1),
                                      round(float(mouse.y), 1)]
                    mouse_down = bool(_imgui.is_mouse_down(0))
            except Exception:  # noqa: BLE001
                mouse_view = None
                mouse_down = False
            canvas_rect = getattr(panel, "_canvas_rect", None)
            state["view"] = {
                "canvas_w": float(getattr(panel, "_last_canvas_width", 0.0) or 0.0),
                "canvas_rect": ([round(float(v), 1) for v in canvas_rect]
                                if canvas_rect else None),
                "zoom": float(getattr(panel, "_last_zoom", 0.0) or 0.0),
                "mouse": mouse_view,
                "mouse_down": mouse_down,
                "hovered_pin_id": int(getattr(panel, "_hovered_pin_id", 0) or 0),
                "selected_nodes": selected,
                "selected_groups": selected_groups,
                "last_box_apply": getattr(panel, "_last_box_apply", {}),
                "context_open": bool(getattr(panel, "_group_context_open", False)),
                "context_kind": str(getattr(panel, "_group_context_kind", "") or ""),
                "context_gid": str(getattr(panel, "_group_context_gid", "") or ""),
                "context_selection": sorted(int(n) for n in
                                             (getattr(panel, "_group_context_selection", set()) or set())),
                "box": {
                    "selecting": bool(getattr(panel, "_box_selecting", False)),
                    "released": bool(getattr(panel, "_box_select_released", False)),
                    "settle": int(getattr(panel, "_box_settle", 0) or 0),
                    "start": (list(getattr(panel, "_box_start_screen", ()) or ())
                              or None),
                    "hovered": int(getattr(panel, "_hovered_node_id", 0) or 0),
                },
                "nodes": {int(k): [round(v, 1) for v in rect]
                          for k, rect in
                          (getattr(panel, "_node_screen_rects", {}) or {}).items()},
                "groups": {str(k): [round(v, 1) for v in rect]
                           for k, rect in
                           (getattr(panel, "_group_screen_rects", {}) or {}).items()},
                "group_titles": {str(k): [round(v, 1) for v in rect]
                                 for k, rect in
                                 (getattr(panel, "_group_title_rects", {}) or {}).items()},
                "group_title_texts": dict(
                    getattr(panel, "_group_title_texts", {}) or {}),
                "group_descriptions": dict(
                    getattr(panel, "_group_description_texts", {}) or {}),
                "group_description_rects": {
                    str(k): [round(v, 1) for v in rect]
                    for k, rect in
                    (getattr(panel, "_group_description_rects", {}) or {}).items()
                },
                "group_desc_buttons": {
                    str(k): [round(v, 1) for v in rect]
                    for k, rect in
                    (getattr(panel, "_group_desc_button_rects", {}) or {}).items()
                },
                "group_io_rects": {
                    str(k): {name: [round(v, 1) for v in rect]
                             for name, rect in rects.items()}
                    for k, rects in
                    (getattr(panel, "_group_io_rects", {}) or {}).items()
                },
                "group_frames": {str(k): [round(v, 1) for v in rect]
                                 for k, rect in
                                 (getattr(panel, "_group_frame_rects", {}) or {}).items()},
                "group_boxes": {
                    str(gid): [round(float(grp.get("box", {}).get(k, 0.0)), 1)
                               for k in ("x", "y", "w", "h")]
                    for gid, grp in
                    (getattr(canvas, "node_groups", {}) or {}).items()
                    if isinstance(grp, dict) and isinstance(grp.get("box"), dict)
                },
                "group_io": {
                    str(gid): {k: info.get(k) for k in
                               ("start_node", "end_node", "in_pin", "out_pin",
                                "start_type", "end_type")}
                    for gid, info in
                    (getattr(panel, "_group_io", {}) or {}).items()
                },
            }
        return state

    # ── 界面输入注入（agent 物理点击/拖拽/键盘; 主线程 pump 内生效） ──

    @staticmethod
    def _move_os_cursor(x: float, y: float) -> None:
        """把真实 GLFW 光标移动到窗口坐标（与 ImGui 屏幕坐标同系）。

        GLFW backend 每帧会把真实光标位置写回 IO；只调用
        add_mouse_pos_event 会在下一帧被覆盖，点击就会落到旧位置。
        """
        try:
            import glfw

            from Application.Editor.EditorHost import EditorHost

            window = EditorHost.get_editor_window()
            handle = getattr(window, "glfw_window", None)
            if handle is not None:
                # 编辑器窗口必须真实聚焦；否则 ImGui 的 hover/click 会被
                # “窗口未聚焦”路径吞掉，只剩残留选中。
                glfw.focus_window(handle)
                glfw.set_cursor_pos(handle, float(x), float(y))
        except Exception:  # noqa: BLE001 — 无窗口/无 glfw 环境跳过
            pass

    @staticmethod
    def _ui_pos(args: dict) -> tuple[float, float]:
        if "x" not in args or "y" not in args:
            raise ValueError("x and y are required (screen coordinates)")
        return float(args["x"]), float(args["y"])

    @classmethod
    def _op_ui_mouse(cls, args: dict) -> dict:
        """移动鼠标到屏幕坐标（Imgui 逻辑像素，左上角原点）。"""
        x, y = cls._ui_pos(args)
        cls._input_events.append(("move", x, y))
        return {"x": x, "y": y, "frame": cls._input_frame}

    @classmethod
    def _op_ui_mouse_button(cls, args: dict) -> dict:
        """按下/抬起鼠标键。down=true 按下，false 抬起；0/1/2 = 左/右/中。"""
        if "down" not in args:
            raise ValueError("down is required (true=press, false=release)")
        button = int(args.get("button", 0))
        if button not in (0, 1, 2):
            raise ValueError("button must be 0 (left), 1 (right) or 2 (middle)")
        if "x" in args and "y" in args:
            cls._input_events.append(("move", float(args["x"]), float(args["y"])))
        down = bool(args.get("down"))
        cls._input_events.append(("button", button, down))
        return {"button": button, "down": down, "frame": cls._input_frame}

    @classmethod
    def _schedule_input(cls, steps: list[tuple]) -> dict:
        if not steps:
            raise ValueError("input action has no steps")
        cls._input_actions.append({"steps": steps, "index": 0})
        return {
            "scheduled": True,
            "frames": len(steps),
            "pending": len(cls._input_actions),
            "frame": cls._input_frame,
        }

    @classmethod
    def _op_ui_click(cls, args: dict) -> dict:
        """在 (x,y) 完成一次真实点击（移动 → 按下 → 抬起，跨 3 帧）。"""
        x, y = cls._ui_pos(args)
        button = int(args.get("button", 0))
        if button not in (0, 1, 2):
            raise ValueError("button must be 0 (left), 1 (right) or 2 (middle)")
        return cls._schedule_input([
            ("move", x, y),
            ("button", button, True),
            ("button", button, False),
        ])

    @classmethod
    def _op_ui_drag(cls, args: dict) -> dict:
        """从 (x0,y0) 拖到 (x1,y1)，steps 为中间移动帧数（默认 8，1..120）。"""
        for key in ("x0", "y0", "x1", "y1"):
            if key not in args:
                raise ValueError(f"{key} is required (screen coordinates)")
        x0, y0 = float(args["x0"]), float(args["y0"])
        x1, y1 = float(args["x1"]), float(args["y1"])
        button = int(args.get("button", 0))
        if button not in (0, 1, 2):
            raise ValueError("button must be 0 (left), 1 (right) or 2 (middle)")
        steps = max(1, min(120, int(args.get("steps", 8))))
        plan: list[tuple] = [("move", x0, y0), ("button", button, True)]
        for i in range(1, steps + 1):
            t = i / steps
            plan.append(("move", x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
        plan.append(("button", button, False))
        return cls._schedule_input(plan)

    @classmethod
    def _op_ui_wheel(cls, args: dict) -> dict:
        """滚轮输入（dy 正数向上；dy 用于节点画布缩放）。"""
        if "dy" not in args:
            raise ValueError("dy is required")
        dx = float(args.get("dx", 0.0))
        dy = float(args["dy"])
        cls._input_events.append(("wheel", dx, dy))
        return {"dx": dx, "dy": dy, "frame": cls._input_frame}

    @classmethod
    def _op_ui_key(cls, args: dict) -> dict:
        """按下/抬起键盘键；key 支持 ImGui 名称（escape/delete/shift…）或整数。"""
        from imgui_bundle import imgui

        raw = args.get("key")
        if raw is None:
            raise ValueError("key is required (name or ImGui key code)")
        if isinstance(raw, str):
            name = raw.strip()
            key = getattr(imgui.Key, name.lower(), None)
            if key is None:
                key = getattr(imgui.Key, name, None)
            if key is None:
                raise ValueError(f"unknown key {raw!r}")
            key_code = int(key)
        else:
            key_code = int(raw)
        down = bool(args.get("down", True))
        cls._input_events.append(("key", key_code, down))
        return {"key": key_code, "down": down, "frame": cls._input_frame}

    @classmethod
    def apply_input(cls) -> None:
        """渲染帧输入注入 — 必须在 backend new_frame 之后、imgui.new_frame 之前调用。

        GLFW backend 每帧会把真实鼠标位置写回 IO；如果在 OnUpdate/pump 里
        add_mouse_pos_event，会被真实光标覆盖，导致“点击没反应”。这里在
        backend 之后排队，下一行 imgui.new_frame 才能消费到目标坐标。
        """
        cls._input_frame += 1
        if not cls._input_events and not cls._input_actions:
            return
        try:
            from imgui_bundle import imgui

            io = imgui.get_io()
        except Exception:  # noqa: BLE001 — 无 ImGui 上下文时丢弃，避免卡住队列
            cls._input_events.clear()
            cls._input_actions.clear()
            return
        if io is None:
            cls._input_events.clear()
            cls._input_actions.clear()
            return

        events = cls._input_events
        cls._input_events = []
        for step in events:
            if step[0] == "move":
                cls._move_os_cursor(float(step[1]), float(step[2]))
                io.add_mouse_pos_event(float(step[1]), float(step[2]))
            elif step[0] == "button":
                io.add_mouse_button_event(int(step[1]), bool(step[2]))
            elif step[0] == "key":
                io.add_key_event(int(step[1]), bool(step[2]))
            elif step[0] == "wheel":
                io.add_mouse_wheel_event(float(step[1]), float(step[2]))

        active: list[dict] = []
        for action in cls._input_actions:
            steps = action["steps"]
            index = action["index"]
            if index < len(steps):
                step = steps[index]
                if step[0] == "move":
                    cls._move_os_cursor(float(step[1]), float(step[2]))
                    io.add_mouse_pos_event(float(step[1]), float(step[2]))
                elif step[0] == "button":
                    io.add_mouse_button_event(int(step[1]), bool(step[2]))
                action["index"] = index + 1
            if action["index"] < len(steps):
                active.append(action)
        cls._input_actions = active

    @staticmethod
    def _op_sim_stop(args: dict) -> dict:
        """Stop 按钮语义 — 请求 PIE 停止（主线程帧末由 SimulationController 消费）。"""
        from Application.Editor.UI.controllers.SimulationController import (
            SimulationController,
            SimulationState,
        )

        if SimulationController.get_state() == SimulationState.STOPPED:
            return {"requested": False, "state": "Stopped", "note": "already stopped"}
        SimulationController.stop()
        return {"requested": True, "state": "pending_stop"}

    @staticmethod
    def _op_sim_state(args: dict) -> dict:
        """模拟状态查询（只读）— state: Stopped / Running / Paused; runtime_alive: PIE 线程存活。

        额外返回 PIE 帧率与帧同步模式（1.2 解耦后验证用）::

            lockstep      : true = 与编辑器逐帧交替（旧行为）; false = 解耦
            sync          : FrameSync.describe()（lockstep 时才有意义）
            pie_fps       : PIE 渲染线程当前帧率（未运行时 0）
            pie_frame     : PIE 渲染帧时间分布（mean/p50/p95/p99/max）
        """
        from Application.Editor.UI.controllers.SimulationController import SimulationController

        try:
            from Application.Runtime.GameRuntime import GameRuntime
            running = bool(GameRuntime.is_running())
        except Exception:  # noqa: BLE001
            running = False
        out = {"state": SimulationController.get_state_label(), "runtime_alive": running,
               "last_error": getattr(SimulationController, "last_error", ""),
               "forced_unknown_types": dict(getattr(
                   SimulationController, "forced_unknown_types", {}) or {}),
               "lockstep": bool(getattr(SimulationController, "last_lockstep", False))}
        # ── PIE 帧率（解耦验证的主指标；未运行时省略）──
        if running:
            try:
                pie = GameRuntime._get_profiler().snapshot_stats()
                out["pie_fps"] = pie.get("avg_fps", 0.0)
                out["pie_frame"] = {k: pie.get(k) for k in
                                    ("mean_ms", "p50_ms", "p95_ms", "p99_ms", "max_ms",
                                     "stalls")}
            except Exception:  # noqa: BLE001 — 统计不得影响查询
                pass
            sync = getattr(GameRuntime, "_frame_sync", None)
            out["sync"] = sync.describe() if sync is not None else None
        return out

    # ── 实例自述（端口台账: 让后来者知道这个端口在做什么）──────────

    @staticmethod
    def _op_instance_info(args: dict) -> dict:
        """本实例自述（只读）— 端口 / 目的 / 归属 / 工程 / 场景 / 运行状态。

        用途: 另一个 agent 启动前先查，判断能否复用这个实例、会不会撞同一个工程。
        台账（`PortLedger`）里的静态信息 + 本帧实时状态（PIE / 运行期线程）。
        """
        from Application.Editor.Services.PortLedger import current, entry_path, read

        entry = dict(current() or read(LiveCommandServer.port) or {})
        entry.setdefault("port", int(LiveCommandServer.port))
        entry.setdefault("pid", os.getpid())
        try:
            from Application.Editor.UI.controllers.SimulationController import (
                SimulationController,
            )
            entry["state"] = SimulationController.get_state_label()
        except Exception:  # noqa: BLE001 — 无头环境没有 UI 控制器
            pass
        try:
            from Application.Runtime.GameRuntime import GameRuntime
            entry["runtime_alive"] = bool(GameRuntime.is_running())
        except Exception:  # noqa: BLE001
            entry["runtime_alive"] = False
        entry["uptime_s"] = LiveCommandServer._entry_uptime(entry.get("started_at"))
        return {"instance": entry, "ledger_path": str(entry_path(int(LiveCommandServer.port)))}

    @staticmethod
    def _op_instance_describe(args: dict) -> dict:
        """改写本实例的对外描述（purpose / owner / tags / touches / notes）。

        写进端口台账后**立即**对后来者可见（不需要重启）; 用于「这个实例接下来做什么」。
        """
        from Application.Editor.Services import PortLedger

        fields: dict = {}
        for key in ("purpose", "owner", "notes"):
            if key in args and args[key] is not None:
                fields[key] = str(args[key])
        for key in ("tags", "touches"):
            if key in args and args[key] is not None:
                fields[key] = _as_list(args[key])
        if not fields:
            raise ValueError("nothing to describe: pass purpose/owner/tags/touches/notes")
        if PortLedger.current() is None:
            PortLedger.register(int(LiveCommandServer.port))
        updated = PortLedger.update(**fields) or {}
        return {"instance": updated, "changed": sorted(fields)}

    @staticmethod
    def _entry_uptime(started_at) -> int:
        """台账 `started_at` → 已运行秒数（解析失败 → 0）。"""
        from datetime import datetime

        try:
            return max(0, int((datetime.now().astimezone()
                               - datetime.fromisoformat(str(started_at))).total_seconds()))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _op_camera_get(args: dict) -> dict:
        """读取场景摄像机实体（role: '3d' / '2d' / 'overlay'）。"""
        from Application.Core.Scene.BasicComponents import Camera, Transform

        role = str(args.get("role", "3d")).lower()
        scene, eid = _camera_entity_for_role(role)
        xform = scene.GetComponent(eid, Transform)
        cam = scene.GetComponent(eid, Camera)
        projection = getattr(cam.projection_type, "value", str(cam.projection_type))
        return {
            "role": role,
            "entity_id": int(eid),
            "position": [float(xform.position_x), float(xform.position_y), float(xform.position_z)],
            "rotation": [float(xform.rotation_x), float(xform.rotation_y), float(xform.rotation_z)],
            "projection": projection,
            "fov": float(cam.fov),
            "ortho_size": float(cam.ortho_size),
            "near_plane": float(cam.near_plane),
            "far_plane": float(cam.far_plane),
        }

    @staticmethod
    def _op_camera_set(args: dict) -> dict:
        """修改场景摄像机实体（仅编辑器场景; 只改传入字段）。

        args: role, 可选 position / rotation（[x,y,z]）、projection（'persp'|'ortho'）、
              ortho_size / fov / near_plane / far_plane。
        """
        from Application.Core.Scene.BasicComponents import ProjectionType

        role = str(args.get("role", "3d")).lower()
        scene, eid = _camera_entity_for_role(role)

        position = args.get("position")
        rotation = args.get("rotation")
        if position is not None:
            if len(position) != 3:
                raise ValueError("position must be [x, y, z]")
            scene.SetEntityTransform(eid, position_xyz=tuple(float(v) for v in position))
        if rotation is not None:
            if len(rotation) != 3:
                raise ValueError("rotation must be [x, y, z]")
            scene.SetEntityTransform(eid, rotation_xyz=tuple(float(v) for v in rotation))

        cam_kwargs: dict = {}
        if args.get("projection") is not None:
            p = str(args["projection"]).lower()
            if p in ("persp", "perspective"):
                cam_kwargs["projection_type"] = ProjectionType.PERSPECTIVE
            elif p in ("ortho", "orthographic"):
                cam_kwargs["projection_type"] = ProjectionType.ORTHOGRAPHIC
            else:
                raise ValueError(f"unsupported projection: {p!r} (expected 'persp' or 'ortho')")
        for key in ("ortho_size", "fov", "near_plane", "far_plane"):
            if args.get(key) is not None:
                cam_kwargs[key] = float(args[key])
        if cam_kwargs:
            scene.SetCameraProperties(eid, **cam_kwargs)
        return LiveCommandServer._op_camera_get({"role": role})

    @staticmethod
    def _op_graph_list(args: dict) -> dict:
        """节点图只读快照（nodes: id/type/alias/props/pins; links; node_groups 摘要）。"""
        canvas = _node_canvas()
        from Application.Core.NodeGraph.node_packs import NodePackRegistry
        nodes = []
        for nid, inst in canvas.nodes.items():
            item = {
                "id": int(nid),
                "type": inst.node_type,
                "owner": NodePackRegistry.owner_of(inst.node_type),
                "props": dict(inst.props),
                "pins": {str(name): int(pid) for name, pid in inst.pin_ids.items()},
            }
            alias = str(getattr(inst, "alias", "") or "")
            if alias:
                item["alias"] = alias
            description = str(getattr(inst, "description", "") or "")
            if description:
                item["description"] = description
            nodes.append(item)
        links = [
            {"id": int(lid), "from_pin": int(lk.from_pin), "to_pin": int(lk.to_pin)}
            for lid, lk in canvas.links.items()
        ]
        result = {"nodes": nodes, "links": links}
        groups = getattr(canvas, "node_groups", None) or {}
        if groups:
            result["node_groups"] = {
                str(gid): {
                    "type": str(grp.get("type", "")),
                    "alias": str(grp.get("alias", "")),
                    "description": str(grp.get("description") or ""),
                    "version": int(grp.get("version", 1)),
                    "arms": [str(a.get("id")) for a in
                             (grp.get("params", {}).get("arms") or [])],
                    "members": len([
                        m for m in (grp.get("members") or [])
                        if int(m) not in {
                            int(v) for v in (grp.get("io_nodes") or {}).values()
                            if v is not None
                        }
                    ]),
                    "io_nodes": {
                        str(name): int(nid)
                        for name, nid in (grp.get("io_nodes") or {}).items()
                        if nid is not None
                    },
                    "slots": {
                        str(name): (int(pin) if pin is not None else None)
                        for name, pin in (grp.get("slots") or {}).items()
                    },
                    "parent": str(grp.get("parent") or ""),
                    "children": [str(c) for c in (grp.get("children") or [])],
                }
                for gid, grp in groups.items()
            }
        return result

    @staticmethod
    def _op_graph_group_merge(args: dict) -> dict:
        """把选中节点合并为组（等同画布右键 Merge into Group）。args: nodes, alias(可选)。"""
        from Application.Core.NodeGraph.group_ops import merge_nodes

        canvas = _node_canvas()
        result = merge_nodes(canvas, args.get("nodes") or args.get("node_ids") or [],
                             args.get("alias"))
        if not result.get("ok"):
            raise ValueError("; ".join(result.get("errors") or ["merge failed"]))
        from Application.Core.NodeGraph.group_nodes import ensure_group_io_nodes

        ensure_group_io_nodes(canvas, str(result.get("gid") or ""))
        print(f"[Live] group merged: {result.get('gid')} "
              f"({result.get('nodes')} nodes)")
        return result

    @staticmethod
    def _op_graph_group_ungroup(args: dict) -> dict:
        """拆分组框（保留成员节点与子组）。args: group(gid / alias)。"""
        from Application.Core.NodeGraph.group_ops import ungroup

        result = ungroup(_node_canvas(), args.get("group") or args.get("gid"))
        if not result.get("ok"):
            raise ValueError("; ".join(result.get("errors") or ["ungroup failed"]))
        print(f"[Live] group ungrouped: {result.get('gid')}")
        return result

    @staticmethod
    def _op_graph_group_delete(args: dict) -> dict:
        """删除组框（默认连同子组；只删元数据，成员节点保留）。args: group, recursive。"""
        from Application.Core.NodeGraph.group_ops import delete_group

        result = delete_group(
            _node_canvas(),
            args.get("group") or args.get("gid"),
            recursive=args.get("recursive") is not False,
        )
        if not result.get("ok"):
            raise ValueError("; ".join(result.get("errors") or ["delete failed"]))
        print(f"[Live] group deleted: {result.get('gid')} "
              f"({len(result.get('removed') or [])} group frame(s))")
        return result

    @staticmethod
    def _op_graph_group_destroy(args: dict) -> dict:
        """销毁组：组框、子组和全部成员节点一起删除。args: group, recursive。"""
        from Application.Core.NodeGraph.group_ops import destroy_group

        result = destroy_group(
            _node_canvas(),
            args.get("group") or args.get("gid"),
            recursive=args.get("recursive") is not False,
        )
        if not result.get("ok"):
            raise ValueError("; ".join(result.get("errors") or ["destroy failed"]))
        print(f"[Live] group destroyed: {result.get('gid')} "
              f"({len(result.get('removed_groups') or [])} group frame(s), "
              f"{len(result.get('removed_nodes') or [])} node(s))")
        return result

    @staticmethod
    def _op_graph_fit(args: dict) -> dict:
        """视图适配全部节点（下一渲染帧执行 — 与节点编辑器工具栏 Fit 按钮同路径）。"""
        from Application.Editor.UI.UIManager import UIManager

        panel = UIManager.find("Node Editor")
        if panel is None:
            raise ValueError("Node Editor panel is not registered")
        setattr(panel, "_fit_requested", True)
        return {"requested": True, "panel": "Node Editor"}

    @staticmethod
    def _op_graph_types(args: dict) -> dict:
        """发现可用节点类型（含扩展 node_pack）: type/label/category/owner/signature/pins。

        args: owner（可选 — 只看某扩展，如 "device"）；category（可选）。
        """
        from Application.Core.NodeGraph.node_packs import NodePackRegistry

        owner = str(args.get("owner") or "") or None
        category = str(args.get("category") or "")
        items = NodePackRegistry.catalog(owner)
        if category:
            items = [t for t in items if t.get("category") == category]
        return {"types": items, "count": len(items), "packs": NodePackRegistry.packs()}

    @staticmethod
    def _op_graph_add(args: dict) -> dict:
        """添加节点（等同 Add 菜单 — 同一 canvas API）。args: type, props(可选), position(可选)。

        不要求连线；孤立节点是合法画布状态（agent 可分批建节点池后再接线）。
        """
        from Application.Core.NodeGraph import _TYPES
        from Application.Core.NodeGraph.node_packs import NodePackRegistry

        type_name = str(args.get("type", ""))
        if type_name not in _TYPES:
            candidates = [name for name in sorted(_TYPES) if type_name.lower() in name.lower()]
            raise ValueError(
                f"unknown node type: {type_name!r}"
                + (f" (did you mean: {', '.join(candidates[:8])})" if candidates else "")
                + " — use graph.types to discover core/extension node types"
            )
        pos = args.get("position") or (80.0, 80.0)
        props = args.get("props") or {}
        if props and not isinstance(props, dict):
            raise ValueError("props must be a JSON object (dict)")
        if not isinstance(pos, (list, tuple)) or len(pos) < 2:
            raise ValueError("position must be [x, y]")
        canvas = _node_canvas()
        nid = int(canvas.add_node(type_name, (float(pos[0]), float(pos[1]))))
        if props:
            canvas.nodes[nid].props.update(dict(props))
        description = args.get("description")
        if description is not None:
            canvas.nodes[nid].description = str(description)
        nd = _TYPES[type_name]
        return {
            "node_id": nid, "type": type_name,
            "owner": NodePackRegistry.owner_of(type_name),
            "pins": {p.name: int(canvas.nodes[nid].pin_ids[p.name]) for p in nd.pins
                     if p.name in canvas.nodes[nid].pin_ids},
            "props": dict(canvas.nodes[nid].props),
            "description": str(canvas.nodes[nid].description or ""),
        }

    @staticmethod
    def _op_graph_set_props(args: dict) -> dict:
        """更新节点属性（等同内联控件改属性）。args: node, props。"""
        canvas = _node_canvas()
        nid = int(args.get("node", -1))
        inst = canvas.nodes.get(nid)
        if inst is None:
            raise ValueError(f"node {nid} not found")
        props = args.get("props") or {}
        inst.props.update(dict(props))
        canvas.mark_changed()
        return {"node_id": nid, "props": dict(inst.props)}

    @staticmethod
    def _op_graph_set_description(args: dict) -> dict:
        """读写节点描述（省略 description = 读取; 空串 = 清除）。args: node, description(可选)。"""
        canvas = _node_canvas()
        nid = int(args.get("node", -1))
        inst = canvas.nodes.get(nid)
        if inst is None:
            raise ValueError(f"node {nid} not found")
        if "description" in args and args.get("description") is not None:
            inst.description = str(args.get("description") or "")
            canvas.mark_changed()
        return {"node_id": nid, "description": str(inst.description or "")}

    @staticmethod
    def _op_graph_link(args: dict) -> dict:
        """连接两个引脚（等同画布拖线）。args: from={node,pin}, to={node,pin}。"""
        canvas = _node_canvas()
        lid = int(canvas.add_link(
            _resolve_pin_spec(args.get("from"), "from", canvas),
            _resolve_pin_spec(args.get("to"), "to", canvas),
        ))
        if lid < 0:
            return {"link_id": -1, "created": False, "reason": "already linked"}
        return {"link_id": lid, "created": True}

    @staticmethod
    def _op_graph_unlink(args: dict) -> dict:
        """删除连线（等同画布选中连线 Delete）。

        args:
          link: 连线 ID（可从 graph.list 的 links[].id 取）; 或
          from / to: 两端 `{node, pin}`（无方向要求）
        """
        canvas = _node_canvas()
        lid = args.get("link")
        if lid is not None:
            lid = int(lid)
            link = canvas.links.get(lid)
            if link is None:
                raise ValueError(f"link {lid} not found — use graph.list to list links")
        else:
            from_pin = _resolve_pin_spec(args.get("from"), "from", canvas)
            to_pin = _resolve_pin_spec(args.get("to"), "to", canvas)
            link = None
            for k, lk in canvas.links.items():
                if {int(lk.from_pin), int(lk.to_pin)} == {from_pin, to_pin}:
                    lid, link = k, lk
                    break
            if link is None:
                raise ValueError(f"no link between pins {from_pin} and {to_pin}")
        canvas.remove_link(int(lid))
        return {"link_id": int(lid), "from_pin": int(link.from_pin),
                "to_pin": int(link.to_pin), "removed": True}

    @staticmethod
    def _op_graph_remove_node(args: dict) -> dict:
        """删除节点及其所有连线（等同画布选中节点 Delete）。

        args: node=<id> 或 nodes=[id, ...]。不存在的 id 进 `missing`，不报错中断。
        """
        canvas = _node_canvas()
        raw = args.get("nodes")
        if isinstance(raw, (list, tuple)):
            targets = [int(n) for n in raw]
        else:
            targets = [int(args.get("node", -1))]
        removed: list[dict] = []
        missing: list[int] = []
        for nid in targets:
            inst = canvas.nodes.get(nid)
            if inst is None:
                missing.append(nid)
                continue
            type_name = inst.node_type
            before = set(canvas.links)
            canvas.remove_node(nid)   # 内部级联删连线 + mark_changed
            removed.append({
                "node_id": nid,
                "type": type_name,
                "removed_links": sorted(before - set(canvas.links)),
            })
        if not removed:
            raise ValueError(f"node(s) not found: {missing} — use graph.list")
        return {"removed": removed, "removed_count": len(removed), "missing": missing}

    # ── v4: 图校验（引擎内服务） / 图导入导出 / 工程 ──

    @staticmethod
    def _op_graph_validate_start(args: dict) -> dict:
        """启动节点图校验任务（静态 + 干跑, worker 线程; 立即返回 task_id）。

        args:
          source: "canvas"（当前画布快照, 默认）| "graph"（直接传 graph dict）
          graph:  仅 source="graph" 时必填
          frames / verbose / seed: 干跑选项（默认 360 帧 / true / 0）
        """
        from Application.Core.NodeGraph.validation import get_service

        source = str(args.get("source") or "canvas")
        if source == "canvas":
            graph = _node_canvas().to_dict()
        elif source == "graph":
            graph = args.get("graph")
            if not isinstance(graph, dict) or "nodes" not in graph:
                raise ValueError("graph must be a dict with 'nodes' (or use source='canvas')")
        else:
            raise ValueError(f"unknown source: {source!r} (expected 'canvas' or 'graph')")

        options = {
            "frames": args.get("frames"),
            "dt": args.get("dt"),
            "verbose": args.get("verbose"),
            "seed": args.get("seed"),
            "realtime": args.get("realtime"),
            "allow_long": args.get("allow_long"),
        }
        result = get_service().start(graph, options)
        result["source"] = source
        return result

    @staticmethod
    def _op_graph_validate_state(args: dict) -> dict:
        """校验任务状态（task_id 省略 → 最新任务）。"""
        from Application.Core.NodeGraph.validation import get_service

        return get_service().state(args.get("task_id"))

    @staticmethod
    def _op_graph_validate_report(args: dict) -> dict:
        """取回校验报告（task_id 省略 → 最新; save_path 可落盘 .json/.txt）。"""
        from Application.Core.NodeGraph.validation import get_service

        service = get_service()
        task_id = args.get("task_id")
        report = service.report(task_id)
        if report is None:
            latest = service.latest_task_id()
            if task_id is not None and latest is not None:
                raise ValueError(f"no report for task {task_id} (latest task: {latest})")
            raise ValueError("no validation report yet — run graph.validate.start first")
        result: dict = {"found": True, "report": report}
        save_path = args.get("save_path")
        if save_path:
            result["saved_path"] = _save_validation_report(report, str(save_path))
        return result

    @staticmethod
    def _op_graph_validate_cancel(args: dict) -> dict:
        """取消当前校验任务（帧间生效）。"""
        from Application.Core.NodeGraph.validation import get_service

        return get_service().cancel(args.get("task_id"))

    @staticmethod
    def _op_graph_export(args: dict) -> dict:
        """导出当前画布为 graph JSON（含 _rules 文档; 可落盘 path）。

        args: path(可选, 落盘; 自动补 .json), include_rules(默认 true), inline(默认 true — 返回完整 JSON)
        实现: Application/Core/NodeGraph/graph_io.export_graph（与 GUI Export 同源）。
        """
        from Application.Core.NodeGraph.graph_io import export_graph

        canvas = _node_canvas()
        result = export_graph(
            canvas,
            path=args.get("path"),
            include_rules=args.get("include_rules") is not False,
            inline=bool(args.get("inline", True)),
        )
        if result["saved_path"]:
            print(f"[Live] graph exported: {result['nodes']} nodes → {result['saved_path']}")
        return result

    @staticmethod
    def _op_graph_import(args: dict) -> dict:
        """导入 graph JSON 替换当前画布（validate_first 默认开 — 静态 error 时拒绝）。

        args: graph(dict) 或 path(.json 文件), validate_first(默认 true)
        实现: graph_io.prepare_import + apply_to_canvas（与 GUI Import 同源）。
        顺序契约: 读入/校验先于画布获取（无画布时仍先报输入错误 — 回环测试依赖）。
        """
        from Application.Core.NodeGraph.graph_io import apply_to_canvas, prepare_import

        data, refused = prepare_import(
            graph=args.get("graph"),
            path=args.get("path"),
            validate_first=bool(args.get("validate_first", True)),
        )
        if refused is not None:
            return refused
        canvas = _node_canvas()
        result = apply_to_canvas(canvas, data)
        print(f"[Live] graph imported: {result['nodes']} nodes, {result['links']} links")
        return result

    @staticmethod
    def _op_console_tail(args: dict) -> dict:
        """读取引擎控制台最近日志（stdout/stderr tee 的环形缓冲）。

        args:
          since: 只返回 seq > since 的行（轮询用, 默认 0 = 从头可取）
          lines: 最多返回多少行（默认 200, 上限 4000）
          level: 可选过滤 —— info / warn / error（启发式分类）

        返回: {"lines": [{"seq","level","text"}], "next_since", "dropped", "buffered"}
        """
        from Application.Core.Diagnostics.LogBus import LogBus

        try:
            since = int(args.get("since", 0) or 0)
        except (TypeError, ValueError):
            since = 0
        try:
            lines = int(args.get("lines", 200) or 200)
        except (TypeError, ValueError):
            lines = 200
        level = args.get("level")
        return LogBus.tail(since=since, lines=lines,
                           level=str(level) if level else None)

    @staticmethod
    def _op_debug_events(args: dict) -> dict:
        """读写 Debug ▸ Terminal 事件上报配置（持久化到编辑器设置）。

        args（全部可选，省略即只读）:
          enabled: bool —— 总开关
          events:  [key, ...] 或 "a,b" —— 事件类型白名单（未知 key 丢弃）

        返回: {"enabled", "events", "catalog": [{key,group,label_key,default,hot,types}]}
        """
        from Application.Core.Diagnostics.DebugEvents import DebugReportConfig, catalog
        from Application.Editor.EditorSettings import EditorSettings

        changed: list[str] = []
        if "enabled" in args and args.get("enabled") is not None:
            value = EditorSettings.set("debug.terminal.enabled", args.get("enabled"))
            DebugReportConfig.set_enabled(value)
            changed.append("debug.terminal.enabled")
        if "events" in args and args.get("events") is not None:
            value = EditorSettings.set("debug.terminal.events", args.get("events"))
            DebugReportConfig.set_keys(value)
            changed.append("debug.terminal.events")
        result = dict(DebugReportConfig.state())
        result["catalog"] = catalog()
        if changed:
            result["changed"] = changed
        return result

    @staticmethod
    def _op_project_open(args: dict) -> dict:
        """打开 .myproj 工程（等同 File ▸ Open Project — 资源 + 场景全加载, 启动场景激活）。

        args: path(.myproj)
        """
        from Application.Editor.ProjectManager import ProjectManager
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        path = str(args.get("path") or "")
        if not path:
            raise ValueError("path is required (.myproj)")
        if not os.path.isfile(path):
            raise ValueError(f"project file not found: {path}")

        previous_name = ProjectManager.get_project_name() if ProjectManager.is_open() else ""
        previous_saved = ProjectManager.is_saved() if ProjectManager.is_open() else True

        ok = bool(ProjectManager.open_project(path))
        if not ok:
            raise RuntimeError(f"failed to open project: {path}")

        result: dict = {
            "opened": True,
            "name": ProjectManager.get_project_name(),
            "path": ProjectManager.get_project_path(),
            "scenes": SceneBrowserController.get_scene_names(),
            "active": SceneBrowserController.get_active_scene_name(),
        }
        # 引用审计（材质/网格 id 不在活表 → 点名，避免“静默变白”）
        audit = dict(getattr(ProjectManager, "last_reference_audit", {}) or {})
        if audit:
            result["reference_audit"] = audit
            if audit.get("missing_materials") or audit.get("missing_meshes"):
                result["warning"] = (
                    f"{len(audit.get('missing_materials', []))} material / "
                    f"{len(audit.get('missing_meshes', []))} mesh references are not "
                    "registered in this session — entities render with the default material")
        # 缺失扩展（图里有 ext.<id>.* 节点但扩展未启用 → 提前告知）
        missing_exts = LiveCommandServer._missing_extensions_for_graph()
        if missing_exts:
            result["missing_extensions"] = missing_exts
            result.setdefault("hint", "enable them: extension.enable id=<ext>")
        if previous_name and not previous_saved:
            result["warning"] = f"previous project '{previous_name}' had unsaved changes"
        # 端口台账跟随工程/场景（后来者查端口即可知道这个实例在用哪个工程）
        try:
            from Application.Editor.Services.PortLedger import update as ledger_update
            ledger_update(project=result.get("path"), project_name=result.get("name"),
                          scene=result.get("active"))
        except Exception:  # noqa: BLE001 — 台账失败不影响打开工程
            pass
        return result

    @staticmethod
    def _missing_extensions_for_graph() -> list[str]:
        """当前画布用到的 `ext.<id>.*` 节点里，对应扩展**未启用**的 id 清单。

        用途: 打开工程时就告诉用户"这张图需要哪些扩展"（ISSUE 2026-11-03 §4.2），
        不用等到 `sim.play` 预检才暴露。派生自节点类型前缀，不需要改 `.myproj` schema。
        """
        canvas = None
        try:
            from Application.Editor.UI.UIManager import UIManager
            panel = UIManager.find("Node Editor")
            canvas = getattr(panel, "_canvas", None) if panel is not None else None
        except Exception:  # noqa: BLE001 — 无头环境没有面板
            canvas = None
        if canvas is None:
            try:
                from Application.Editor.EditorHost import EditorHost
                scene = EditorHost.get_active_scene()
                canvas = getattr(scene, "node_graph", None) if scene is not None else None
            except Exception:  # noqa: BLE001
                canvas = None
        nodes = getattr(canvas, "nodes", None) or {}
        owners: set[str] = set()
        for inst in nodes.values():
            ntype = str(getattr(inst, "node_type", "") or "")
            if ntype.startswith("ext.") and ntype.count(".") >= 2:
                owners.add(ntype.split(".", 2)[1])
        if not owners:
            return []
        try:
            from Application.Editor.Extensions.ExtensionManager import ExtensionManager
            ExtensionManager.ensure_init()
            enabled = {str(info.get("id", "")) for info in ExtensionManager.list_infos()
                       if info.get("enabled")}
        except Exception:  # noqa: BLE001 — 扩展体系不可用 → 不误报
            return []
        return sorted(owners - enabled)

    @staticmethod
    def _op_project_save(args: dict) -> dict:
        """保存工程（等同 File ▸ Save Project；提供 path 则为 Save As 语义 — 换根保存, 不复制文件）。

        args: path? (.myproj — 省略 = 保存到当前路径, 需已保存过)
        """
        from Application.Editor.ProjectManager import ProjectManager

        path = args.get("path")
        if path:
            if not ProjectManager.save_project_as(str(path)):
                raise RuntimeError(f"Save As failed: {path}")
            mode = "save_as"
        else:
            if not ProjectManager.get_project_path():
                raise ValueError(
                    "project is not saved yet — pass 'path' (Save As) for the first save")
            if not ProjectManager.save_project():
                raise RuntimeError("save_project failed — see editor log")
            mode = "save"
        return {
            "saved": True,
            "mode": mode,
            "path": ProjectManager.get_project_path(),
            "name": ProjectManager.get_project_name(),
        }

    @staticmethod
    def _op_project_export(args: dict) -> dict:
        """导出工程包（等同 File ▸ Export；include_player=true 时附游戏层 → 自包含成品）。

        args: target_parent (str 必填 — 输出到 <target_parent>/<ProjectName>/),
              include_player (bool, 默认 true — false = 纯工程包不含运行时)

        注意: 游戏层复制 runtime 镜像 (数百 MB / 上万文件), 耗时可达分钟级;
        客户端超时已在 op 注册表 call_timeout 放宽 (600s)。
        """
        from Application.Editor.ProjectManager import ProjectManager

        target = str(args.get("target_parent") or "")
        if not target:
            raise ValueError("target_parent is required (parent dir for <Name>/ bundle)")
        include_player = bool(args.get("include_player", True))
        summary = ProjectManager.export_project_bundle(target, include_player=include_player)
        if not summary:
            raise RuntimeError(
                "export failed — check editor log (project unsaved / target missing / "
                "non-empty non-export folder)")
        result = dict(summary)
        result["exported"] = True
        result["include_player"] = include_player
        return result

    # ════════════════════════════════════════════════════════════
    # 扩展 op 注册表（增量扫描通道 — 见 Doc/ExtDev/extension_dev_protocol.md §9）
    # ════════════════════════════════════════════════════════════

    @classmethod
    def register_extension_ops(cls, owner_id: str, ops: dict, summaries: dict | None = None) -> None:
        """注册扩展 op（强制命名 `ext.<owner_id>.*`）。由 ExtensionManager/ctx.ops 调用。"""
        prefix = f"ext.{owner_id}."
        for name, fn in ops.items():
            if not str(name).startswith(prefix):
                raise ValueError(f"extension op must start with '{prefix}': {name!r}")
            cls._ext_ops[str(name)] = fn
            cls._ext_ops_owner[str(name)] = owner_id
            if summaries and name in summaries:
                cls._ext_ops_summary[str(name)] = str(summaries[name])

    @classmethod
    def unregister_extension_ops(cls, owner_id: str) -> list[str]:
        """注销某扩展的全部 op（disable/unload 时调用）。返回被移除的 op 名。"""
        removed = [n for n, o in cls._ext_ops_owner.items() if o == owner_id]
        for n in removed:
            cls._ext_ops.pop(n, None)
            cls._ext_ops_owner.pop(n, None)
            cls._ext_ops_summary.pop(n, None)
        return removed

    @classmethod
    def extension_ops_snapshot(cls) -> dict:
        """当前扩展 op 快照 {op: {owner, summary}}（agent 侧经 `extension.list` 发现）。"""
        return {
            n: {"owner": cls._ext_ops_owner.get(n, ""), "summary": cls._ext_ops_summary.get(n, "")}
            for n in sorted(cls._ext_ops)
        }

    # ── extension.* ops ──

    @staticmethod
    def _op_extension_list(args: dict) -> dict:
        """列出扩展（发现/装载状态/贡献 ops/nodes）+ 已增量扫描到的扩展 op 清单。"""
        from Application.Editor.Extensions.ExtensionManager import ExtensionManager
        from Application.Core.NodeGraph.node_packs import NodePackRegistry

        ExtensionManager.ensure_init()
        infos = ExtensionManager.list_infos()
        by_owner: dict[str, list[dict]] = {}
        for item in NodePackRegistry.catalog():
            if item["owner"] != "core":
                by_owner.setdefault(item["owner"], []).append(item)
        for info in infos:
            info["nodes"] = by_owner.get(str(info.get("id", "")), [])
        return {
            "extensions": infos,
            "extension_ops": LiveCommandServer.extension_ops_snapshot(),
            "extension_nodes": by_owner,
        }

    @staticmethod
    def _op_extension_docs(args: dict) -> dict:
        """读取扩展文档（两层渐进披露：省略 id → L0 索引；给 id [topic] → L1 详情）。"""
        from Application.Core.Extension.ExtensionDocs import ExtensionDocsRegistry
        from Application.Core.NodeGraph.node_packs import NodePackRegistry
        from Application.Editor.Extensions.ExtensionManager import ExtensionManager

        ExtensionManager.ensure_init()
        NodePackRegistry.load_all()

        ops_by_owner: dict[str, list[dict[str, str]]] = {}
        for op_name, meta in LiveCommandServer.extension_ops_snapshot().items():
            owner = str(meta.get("owner") or "")
            if owner:
                ops_by_owner.setdefault(owner, []).append({
                    "op": op_name,
                    "summary": str(meta.get("summary") or ""),
                })

        ext_id = str(args.get("id") or "").strip()
        topic = str(args.get("topic") or "").strip() or None
        if not ext_id:
            if topic:
                raise ValueError("topic requires id")
            items = ExtensionDocsRegistry.index(ops_by_owner=ops_by_owner)
            return {"tier": "L0", "count": len(items), "extensions": items}
        try:
            detail = ExtensionDocsRegistry.get(ext_id, topic=topic, ops_by_owner=ops_by_owner)
        except KeyError as exc:
            raise ValueError(str(exc)) from exc
        return {"tier": "L1", **detail}

    @staticmethod
    def _op_extension_python(args: dict) -> dict:
        """读/写扩展解释器（含运行期覆盖）— `extension.python id=device [path=...] [probe=true]`。

        - 给 `path` → 写入覆盖并**立即生效**（空串 = 清除，回落 env → manifest → 引擎）；
        - 不给 `path` → 只读解析结果（`probe=false` 跳过 import 自检，省时间）。
        """
        from Application.Editor.Extensions.ExtensionManager import ExtensionManager

        ext_id = str(args.get("id") or "").strip()
        if not ext_id:
            raise ValueError("id is required")
        if "path" in args:
            return ExtensionManager.set_python_override(ext_id, str(args.get("path") or ""))
        probe = bool(args.get("probe", True))
        return ExtensionManager.python_status(ext_id, probe=probe)

    @staticmethod
    def _op_extension_enable(args: dict) -> dict:
        """启用扩展（加载 on_load/on_enable; 持久化）。

        等同于 **设置 ▸ Extensions 页的“启用”勾选** —— 主菜单 Extensions 的勾选框
        从 2026-11-13 起只表示“面板可见”（见 `ExtensionMenu`）；面板关闭不等于停用。
        """
        ext_id = str(args.get("id") or "")
        if not ext_id:
            raise ValueError("id is required")
        from Application.Editor.Extensions.ExtensionManager import ExtensionManager

        info = ExtensionManager.enable(ext_id)
        result = {"extension": info, "extension_ops": LiveCommandServer.extension_ops_snapshot()}
        recovered = list(getattr(ExtensionManager, "last_rehydrated_nodes", []) or [])
        if recovered:
            result["rehydrated_nodes"] = recovered
            result["note"] = ("previously-unknown nodes were re-resolved in the open canvas; "
                              "no scene reload needed")
            ExtensionManager.last_rehydrated_nodes = []
        return result

    @staticmethod
    def _op_extension_disable(args: dict) -> dict:
        """停用扩展（on_disable/on_unload + 注销其全部 ext.<id>.* ops; 持久化）。"""
        ext_id = str(args.get("id") or "")
        if not ext_id:
            raise ValueError("id is required")
        from Application.Editor.Extensions.ExtensionManager import ExtensionManager

        info = ExtensionManager.disable(ext_id)
        result = {"extension": info, "extension_ops": LiveCommandServer.extension_ops_snapshot()}
        unresolved = int(getattr(ExtensionManager, "last_disable_unresolved", 0) or 0)
        if unresolved:
            result["unresolved_nodes"] = unresolved
            result["warning"] = (
                f"{unresolved} node(s) in the open graph use this extension and are no "
                f"longer evaluated — sim.play will refuse until you re-enable it "
                f"(or pass auto_fix=true)")
        return result

    @staticmethod
    def _op_extension_reload(args: dict) -> dict:
        """热重载单个扩展（卸载清理 → 重读 manifest → 重新装载；PIE 运行时拒绝）。"""
        ext_id = str(args.get("id") or "").strip()
        if not ext_id:
            raise ValueError("id is required")
        force = bool(args.get("force", False))
        from Application.Editor.Extensions.ExtensionManager import ExtensionManager

        return ExtensionManager.reload(ext_id, force=force)

    @staticmethod
    def _op_extension_rescan(args: dict) -> dict:
        """增量重扫扩展发现目录（发现新增/变更/移除的未装载扩展；不中断已装载扩展）。"""
        from Application.Editor.Extensions.ExtensionManager import ExtensionManager

        return ExtensionManager.rescan()

    # ── settings.* ops（UI 同路径: Settings 面板 ▸ Common / Edit ▸ Preferences） ──

    @staticmethod
    def _op_settings_get(args: dict) -> dict:
        """读取编辑器设置（省略 key = 全量; UI: Settings 面板 Common 页）。"""
        from Application.Editor.EditorSettings import EditorSettings

        key = str(args.get("key") or "")
        if not key:
            return {"settings": EditorSettings.all()}
        return {"key": key, "value": EditorSettings.get(key)}

    @staticmethod
    def _op_settings_set(args: dict) -> dict:
        """写入编辑器设置（校验+钳制 → 立即持久化 → 下一渲染帧生效）。"""
        from Application.Editor.EditorSettings import EditorSettings

        key = str(args.get("key") or "")
        if not key:
            raise ValueError("key is required")
        if "value" not in args:
            raise ValueError("value is required")
        value = EditorSettings.set(key, args.get("value"))
        return {"key": key, "value": value, "applied": "next render frame"}

    @staticmethod
    def _op_frame_request(args: dict) -> dict:
        """请求抓取目标窗口“下一渲染帧”（立即返回; 结果用 frame.fetch 取回）。

        target: 'editor'（编辑器窗口）/ 'pie'（运行时窗口 — 必须运行中）。
        lease_s: 可选租约（秒）; 超时未产帧 → frame.fetch 返回 state=expired。
        回执带 window_state / framebuffer, 让客户端在"窗口最小化"时快速失败而不是盲等。
        """
        target = str(args.get("target", "editor")).lower()
        engine_cls = _capture_engine_cls(target)
        raw_lease = args.get("lease_s")
        lease_s = float(raw_lease) if raw_lease is not None else None
        info = engine_cls.request_capture(lease_s)
        result = {"target": target, "generation": int(info["generation"])}
        result.update(_window_state(engine_cls))
        return result

    @staticmethod
    def _op_frame_fetch(args: dict) -> dict:
        """按代数取帧; 就绪时随回执附带二进制负载（result.binary_bytes 声明长度）。

        state: pending（未抓到）/ expired（超过租约仍无帧）/ superseded（该代已被更新请求覆盖）/ error / ready。
        """
        target = str(args.get("target", "editor")).lower()
        engine_cls = _capture_engine_cls(target)
        raw_gen = args.get("generation")
        generation = int(raw_gen) if raw_gen is not None else None

        info = engine_cls.fetch_capture(generation)
        result: dict = {
            "target": target,
            "generation": generation,
            "ready": bool(info.get("ready")),
            "state": info.get("state"),
        }
        if not info.get("ready"):
            if info.get("error"):
                result["error"] = info["error"]
            if info.get("pending_ms") is not None:
                result["pending_ms"] = info["pending_ms"]
            if info.get("latest_generation") is not None:
                result["latest_generation"] = int(info["latest_generation"])
            return result
        payload = info["payload"]
        result.update({
            "generation": int(info["generation"]),
            "width": int(info["width"]),
            "height": int(info["height"]),
            "format": "rgba8",
            "origin": "bottom-left",
            "blank": bool(info.get("blank")),
            "binary_bytes": len(payload),
            "_payload": payload,  # socket 线程: 行后追加裸负载; 不入 JSON
        })
        return result

    @staticmethod
    def _op_editor_quit(args: dict) -> dict:
        """关闭引擎 — 窗口关闭按钮语义（优先走 GLFW 正常关闭流程）。"""
        from Application.Editor.EditorHost import EditorHost

        window = None
        try:
            window = EditorHost.get_window()
        except Exception:  # noqa: BLE001
            window = None
        glfw_win = getattr(window, "glfw_window", None) if window is not None else None
        if glfw_win is not None:
            import glfw

            glfw.set_window_should_close(glfw_win, True)
            return {"closing": True, "via": "window_close_request"}
        EditorHost.run_state = False
        return {"closing": True, "via": "run_state"}

    # ════════════════════════════════════════════════════════════
    # op 处理器 — v3: 实体 / 选中 / 组件 / 场景 / 资源
    # （全部复用 SceneBrowserController / SelectionController / EditorHost / ResourceManager 现有 API）
    # ════════════════════════════════════════════════════════════

    @staticmethod
    def _op_entity_list(args: dict) -> dict:
        """实体列表（roots_only=true 时仅根实体；with_transform=true 附带 transform）。

        with_transform 避免 agent 逐个 `entity.get`（编辑单位是编辑器坐标, 旋转角度制）：
        每项多一个 `transform: {position, rotation_deg, scale}`。
        """
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        _require_editor_scene()
        infos = SceneBrowserController.get_all_entity_infos()
        if bool(args.get("roots_only")):
            roots = set(SceneBrowserController.get_root_entities())
            infos = [i for i in infos if i["entity_id"] in roots]
        if bool(args.get("with_transform")):
            for info in infos:
                summary = SceneBrowserController.get_summary(int(info["entity_id"]))
                if summary is None:
                    continue
                info["transform"] = {
                    "position": [float(v) for v in summary.position],
                    "rotation_deg": [float(v) for v in summary.rotation],
                    "scale": [float(v) for v in summary.scale],
                }
        return {"entities": infos, "count": len(infos)}

    @staticmethod
    def _op_entity_get(args: dict) -> dict:
        """实体快照: 名称/组件/层级/可见性/transform（编辑器坐标, 角度制）。"""
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        eid, extras = _resolve_entity(args)
        info = SceneBrowserController.get_entity_info(eid) or {}
        summary = SceneBrowserController.get_summary(eid)
        result: dict = {
            "entity_id": eid,
            "name": info.get("name", ""),
            "components": SceneBrowserController.get_entity_components(eid),
            "parent": SceneBrowserController.get_entity_parent(eid),
            "children": SceneBrowserController.get_entity_children(eid),
            "editor_visible": SceneBrowserController.is_editor_visible(eid),
            "render_visible": bool(info.get("render_visible", False)),
            "has_camera": bool(info.get("has_camera", False)),
            "mesh_id": info.get("mesh_id", -1),
            "material_id": info.get("material_id", -1),
        }
        if summary is not None:
            result["transform"] = {
                "position": [float(v) for v in summary.position],
                "rotation_deg": [float(v) for v in summary.rotation],
                "scale": [float(v) for v in summary.scale],
            }
        result.update(extras)
        return result

    @staticmethod
    def _op_entity_add(args: dict) -> dict:
        """新建实体（仅 Transform）。与面板 +New 一致: 有选中时成为其子级; 可用 parent 显式指定/解除。"""
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        _require_editor_scene()
        name = str(args.get("name") or "")
        eid = SceneBrowserController.add_entity(name)
        if "parent" in args:
            parent = args.get("parent")
            if parent in (None, "none", 0):
                SceneBrowserController.set_entity_parent(eid, 0)
            else:
                SceneBrowserController.set_entity_parent(eid, _entity_id_from_value(parent))
        result = LiveCommandServer._op_entity_get({"id": eid})
        result["created"] = True
        return result

    @staticmethod
    def _op_entity_rename(args: dict) -> dict:
        """重命名实体。名称不强制唯一 — 返回重名警告与模板索引提醒。"""
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        eid, extras = _resolve_entity(args)
        new_name = str(args.get("new_name") or "").strip()
        if not new_name:
            raise ValueError("new_name is required")
        SceneBrowserController.set_name(eid, new_name)
        result: dict = {"entity_id": eid, "name": new_name}
        duplicates = [
            i["entity_id"]
            for i in SceneBrowserController.get_all_entity_infos()
            if i["name"] == new_name and i["entity_id"] != eid
        ]
        if duplicates:
            result["duplicate_ids"] = duplicates
            result["warning"] = "name is not unique — 按名索引（如 EntitySpawn 模板）将匹配第一个"
        return result

    @staticmethod
    def _op_entity_delete(args: dict) -> dict:
        """删除实体（scope: one/tree/list；默认 tree，与面板 Delete 一致）。

        - ``tree`` / ``list``: 每个根按子树删除；
        - ``one``: 只删目标；有子实体时默认重挂到父级（``reparent_children=true``）。
        """
        from Application.Core.Scene.EntityTargets import delete_scope
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController
        from Application.Editor.UI.controllers.SelectionController import SelectionController

        scene = _require_editor_scene()
        roots = _entity_roots(args)
        scope = str(args.get("scope") or "tree")
        reparent = bool(args.get("reparent_children", True))
        res = delete_scope(scene, roots, scope, reparent_children=reparent)
        if not res["deleted"]:
            raise ValueError(f"delete failed: {roots} not found")

        selected = SelectionController.get_selected()
        if selected is not None:
            try:
                if not scene.EntityExists(selected):
                    SelectionController.clear()
            except Exception:  # noqa: BLE001 — 选中清理失败不阻断删除
                pass
        deleted_ids = res.pop("deleted")
        res["deleted_ids"] = deleted_ids
        res["deleted"] = bool(deleted_ids)
        res["deleted_count"] = len(deleted_ids)
        res["deleted_entity"] = bool(deleted_ids)
        return res

    @staticmethod
    def _op_entity_transform(args: dict) -> dict:
        """设置 transform（编辑器坐标系、角度制、含 NaN/范围钳制 — 与 Inspector 一致）。

        relative=true 时相对调整（位移加法 / 旋转加法 / 缩放乘法 — gizmo 拖拽语义）;
        scale 可传标量（等比缩放）。
        """
        eid, extras = _resolve_entity(args)
        spec = {key: args.get(key) for key in ("position", "rotation", "scale")}
        applied = _apply_transform_fields(
            eid, spec,
            use_local=bool(args.get("local", False)),
            relative=bool(args.get("relative", False)),
        )
        if not applied:
            raise ValueError("nothing to set — provide position / rotation / scale")
        result = LiveCommandServer._op_entity_get({"id": eid})
        result["applied"] = applied
        return result

    @staticmethod
    def _op_entity_visible(args: dict) -> dict:
        """实体可见性（scope: one/tree/list；domain: editor/render）。

        - ``editor``: 默认 scope=tree（与 ScenePanel 眼图标一致；仅编辑器视口）
        - ``render``: 默认 scope=one（与 Inspector Visible 一致；MeshRenderer.visible）
        - 多实体 render 统一走 ``SetEntitiesRenderVisible`` 单批命令。
        """
        from Application.Core.Scene.EntityTargets import resolve_scope
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        scene = _require_editor_scene()
        roots = _entity_roots(args)
        scope_arg = args.get("scope")
        if args.get("editor") is None and args.get("render") is None:
            raise ValueError("nothing to set — provide editor and/or render")

        result: dict = {"entity_id": roots[0], "targets": roots}
        if args.get("editor") is not None:
            scope = str(scope_arg or "tree")
            eids = resolve_scope(scene, roots, scope)
            for eid in eids:
                SceneBrowserController.set_editor_visible(eid, bool(args["editor"]))
            result["editor"] = {"scope": scope, "ids": eids, "count": len(eids)}
        if args.get("render") is not None:
            scope = str(scope_arg or "one")
            eids = resolve_scope(scene, roots, scope)
            if eids:
                scene.SetEntitiesRenderVisible(eids, visible=bool(args["render"]))
            result["render"] = {"scope": scope, "ids": eids, "count": len(eids)}

        info = SceneBrowserController.get_entity_info(roots[0]) or {}
        result["editor_visible"] = SceneBrowserController.is_editor_visible(roots[0])
        result["render_visible"] = bool(info.get("render_visible", False))
        return result

    @staticmethod
    def _op_entity_reparent(args: dict) -> dict:
        """设置父实体（parent: id/name; None/"none" 解除）。"""
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        eid, extras = _resolve_entity(args)
        parent = args.get("parent")
        if parent in (None, "none", 0):
            SceneBrowserController.set_entity_parent(eid, 0)
        else:
            pid = _entity_id_from_value(parent)
            if pid == eid:
                raise ValueError("cannot parent an entity to itself")
            SceneBrowserController.set_entity_parent(eid, pid)
        return {
            "entity_id": eid,
            "parent": SceneBrowserController.get_entity_parent(eid),
            "children": SceneBrowserController.get_entity_children(eid),
        }

    @staticmethod
    def _op_selection_get(args: dict) -> dict:
        """当前选中实体（无选中返回 null）。"""
        from Application.Editor.UI.controllers.SelectionController import SelectionController

        eid = SelectionController.get_selected()
        if eid is None:
            return {"entity_id": None}
        scene = getattr(_editor_host(), "scene", None)
        name = scene.GetEntityName(eid) if scene is not None else ""
        return {"entity_id": int(eid), "name": name}

    @staticmethod
    def _op_selection_set(args: dict) -> dict:
        """选中实体（gizmo=true 显示变换 gizmo — 等同视口点选）。"""
        from Application.Editor.UI.controllers.SelectionController import SelectionController

        eid, extras = _resolve_entity(args)
        if bool(args.get("gizmo", True)):
            SelectionController.select_with_gizmo(eid)
            via = "gizmo"
        else:
            SelectionController.select(eid)
            via = "plain"
        return {"entity_id": eid, "via": via}

    @staticmethod
    def _op_selection_clear(args: dict) -> dict:
        """清除选中。"""
        from Application.Editor.UI.controllers.SelectionController import SelectionController

        SelectionController.clear()
        return {"cleared": True}

    @staticmethod
    def _op_component_types(args: dict) -> dict:
        """已注册的组件类型名（注册表）。"""
        scene = _require_editor_scene()
        return {"types": sorted(scene.GetRegisteredComponents().keys())}

    @staticmethod
    def _op_component_list(args: dict) -> dict:
        """实体当前拥有的组件名列表。"""
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        eid, extras = _resolve_entity(args)
        return {"entity_id": eid, "components": SceneBrowserController.get_entity_components(eid)}

    @staticmethod
    def _op_component_add(args: dict) -> dict:
        """按名添加组件（等同 Inspector Add Component; MeshRenderer 自动绑定 Cube 默认网格）。"""
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        eid, extras = _resolve_entity(args)
        type_name = _migrate_type_name(str(args.get("type") or ""))
        available = SceneBrowserController.get_available_components()
        if type_name not in available:
            raise ValueError(
                f"unknown component type: {type_name!r} "
                f"(available: {', '.join(sorted(available))})"
            )
        ok = bool(SceneBrowserController.add_component(eid, type_name))
        result = {"entity_id": eid, "type": type_name, "added": ok}
        if not ok:
            result["note"] = "component already present"
        result["components"] = SceneBrowserController.get_entity_components(eid)
        return result

    @staticmethod
    def _op_component_remove(args: dict) -> dict:
        """移除组件（Transform 为实体必需 — 不可移除; MeshRenderer 会同步注销 GPU 资源）。"""
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        eid, extras = _resolve_entity(args)
        type_name = _migrate_type_name(str(args.get("type") or ""))
        ok = bool(SceneBrowserController.remove_component(eid, type_name))
        return {
            "entity_id": eid,
            "type": type_name,
            "removed": ok,
            "components": SceneBrowserController.get_entity_components(eid),
        }

    @staticmethod
    def _op_component_get(args: dict) -> dict:
        """组件字段快照（DataclassContract.serialize 通用序列化）。

        MeshRenderer 额外附带 meta: 网格与材质的语义化摘要（名称/颜色/shader — 便于“读后再改”）。
        """
        eid, extras = _resolve_entity(args)
        type_name = _migrate_type_name(str(args.get("type") or ""))
        comp = _get_component_by_name(eid, type_name)
        result: dict = {"entity_id": eid, "type": type_name, "fields": comp.serialize()}
        if type_name == "MeshRenderer":
            meta: dict = {}
            mesh_id = result["fields"].get("mesh_id")
            if isinstance(mesh_id, int) and mesh_id >= 0:
                match = next((e for e in _resource_entries("mesh") if e["id"] == mesh_id), None)
                if match is not None:
                    meta["mesh"] = match
            material_id = result["fields"].get("material_id")
            if isinstance(material_id, int) and material_id >= 0:
                try:
                    meta["material"] = LiveCommandServer._op_resource_material_get({"id": material_id})
                except Exception:  # noqa: BLE001 — 摘要失败不影响字段快照
                    pass
            if meta:
                result["meta"] = meta
        return result

    @staticmethod
    def _op_component_set(args: dict) -> dict:
        """修改组件字段（专用路径优先 — Transform/MeshRenderer/Camera 与 UI 同路径）。

        fields 示例:
          Transform:    {"position": [..], "rotation": [..度], "scale": [..标量或三分量]}
                        （配合 local / relative 参数; relative=位移加法/旋转加法/缩放乘法）
          MeshRenderer: {"mesh": "Cube"|id, "material": id|名称, "color": [r,g,b(,a)], "visible": bool,
                         "blend": "opaque"|"alpha",
                         "material_name": str, "shader": id|名称, "uniform": {名: 值},
                         "texture": 名称|id (+"texture_slot"), "texture_add": 名称|id, "texture_remove": slot}
          Camera:       {"fov": .., "ortho_size": .., "near_plane": .., "far_plane": .., "projection": "persp"|"ortho"}
          其它注册组件: {dataclass 字段名: 值}（直写）
        """
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        eid, extras = _resolve_entity(args)
        type_name = _migrate_type_name(str(args.get("type") or ""))
        fields = args.get("fields") or {}
        if not isinstance(fields, dict) or not fields:
            raise ValueError("fields must be a non-empty object")
        applied: list[str] = []

        if type_name == "Transform":
            unknown = set(fields) - {"position", "rotation", "scale"}
            if unknown:
                raise ValueError(f"unknown Transform field(s): {', '.join(sorted(unknown))}")
            applied.extend(_apply_transform_fields(
                eid, fields,
                use_local=bool(args.get("local", False)),
                relative=bool(args.get("relative", False)),
            ))

        elif type_name == "MeshRenderer":
            mr = _get_component_by_name(eid, "MeshRenderer")
            for key, value in fields.items():
                if key == "color":
                    rgba = [float(c) for c in value]
                    if len(rgba) == 3:
                        rgba.append(1.0)
                    if len(rgba) != 4:
                        raise ValueError("color must be [r,g,b] or [r,g,b,a]")
                    SceneBrowserController.set_material_color(eid, *rgba)
                elif key in ("mesh", "mesh_id"):
                    SceneBrowserController.set_entity_mesh(eid, _resource_id_from_value("mesh", value))
                elif key in ("material", "material_id"):
                    SceneBrowserController.set_entity_material(eid, _resource_id_from_value("material", value))
                elif key == "material_name":
                    SceneBrowserController.set_material_name(eid, str(value))
                elif key == "shader":
                    SceneBrowserController.set_material_shader(eid, _resource_id_from_value("shader", value))
                elif key == "blend":
                    SceneBrowserController.set_material_blend(eid, str(value))
                elif key == "uniform":
                    if not isinstance(value, dict) or not value:
                        raise ValueError("uniform must be a non-empty object {name: value}")
                    from Application.Resource.ResourceManager import ResourceManager
                    mat = ResourceManager.GetMaterial(_require_editor_scene().GetEntityMaterial(eid))
                    invalid = [k for k in value if k not in mat.uniforms_data]
                    if invalid:
                        raise ValueError(
                            f"unknown uniform(s): {', '.join(invalid)} "
                            f"(available: {', '.join(sorted(mat.uniforms_data))})"
                        )
                    for u_name, u_value in value.items():
                        SceneBrowserController.set_material_uniform(eid, u_name, u_value)
                elif key == "texture":
                    slot = int(fields.get("texture_slot", 0))
                    _require_editor_scene().SetEntityTexture(
                        eid, _resource_id_from_value("texture", value), slot=slot)
                elif key == "texture_slot":
                    continue   # 与 texture 搭配使用（单独出现无意义）
                elif key == "texture_add":
                    SceneBrowserController.add_material_texture(
                        eid, _resource_id_from_value("texture", value))
                elif key == "texture_remove":
                    SceneBrowserController.remove_material_texture(eid, int(value))
                elif key == "visible":
                    SceneBrowserController.set_entity_render_visible(eid, bool(value))
                else:
                    if not hasattr(mr, key):
                        raise ValueError(f"unknown MeshRenderer field: {key!r}")
                    setattr(mr, key, value)
                applied.append(key)

        elif type_name == "Camera":
            from Application.Core.Scene.BasicComponents import ProjectionType

            cam_kwargs: dict = {}
            for key, value in fields.items():
                if key == "projection":
                    p = str(value).lower()
                    if p in ("persp", "perspective"):
                        cam_kwargs["projection_type"] = ProjectionType.PERSPECTIVE
                    elif p in ("ortho", "orthographic"):
                        cam_kwargs["projection_type"] = ProjectionType.ORTHOGRAPHIC
                    else:
                        raise ValueError(f"unsupported projection: {value!r} (expected 'persp' or 'ortho')")
                elif key in ("fov", "ortho_size", "near_plane", "far_plane", "aspect_ratio"):
                    cam_kwargs[key] = float(value)
                else:
                    raise ValueError(f"unknown Camera field: {key!r}")
                applied.append(key)
            if cam_kwargs:
                _require_editor_scene().SetCameraProperties(eid, **cam_kwargs)

        else:
            import dataclasses
            from Application.Core.Scene.ComponentRegistry import clamp_component_field

            comp = _get_component_by_name(eid, type_name)
            valid = {f.name for f in dataclasses.fields(comp)}
            for key, value in fields.items():
                if key not in valid:
                    raise ValueError(
                        f"unknown {type_name} field: {key!r} (available: {', '.join(sorted(valid))})"
                    )
                setattr(comp, key, clamp_component_field(type_name, key, value))
                applied.append(key)

        result = LiveCommandServer._op_component_get({"id": eid, "type": type_name})
        result["applied"] = applied
        return result

    @staticmethod
    def _op_scene_list(args: dict) -> dict:
        """场景列表 + 当前活跃场景名。"""
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        return {
            "scenes": SceneBrowserController.get_scene_names(),
            "active": SceneBrowserController.get_active_scene_name(),
        }

    @staticmethod
    def _op_scene_switch(args: dict) -> dict:
        """切换场景（等同 Scene 下拉选择 — **内存态**切换: 保存内存状态/加载内存态/视口同步）。

        ⚠️ 不写盘。`switch_scene` 只是把 ECS + 画布切到内存里的另一份场景；
        手改过 .scene 文件后要生效，传 `reload=true`（从磁盘重新读取）或改用 `scene.load`。
        """
        from Application.Editor.EditorHost import EditorHost
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        name = str(args.get("name") or "")
        if not name:
            raise ValueError("name is required")
        if bool(args.get("reload")):
            scene = EditorHost._scenes.get(name)
            path = str(getattr(scene, "_file_path", "") or "") if scene is not None else ""
            if not path:
                return {
                    "switched": False,
                    "reloaded": False,
                    "error": f"scene {name!r} has no file path — pass scene.load path=…",
                    "active": SceneBrowserController.get_active_scene_name(),
                }
            ok = bool(EditorHost.load_scene_from_file(path))
            return {
                "switched": ok,
                "reloaded": ok,
                "path": path,
                "active": SceneBrowserController.get_active_scene_name(),
            }
        ok = bool(SceneBrowserController.switch_scene(name))
        return {
            "switched": ok,
            "reloaded": False,
            "active": SceneBrowserController.get_active_scene_name(),
        }

    @staticmethod
    def _op_scene_create(args: dict) -> dict:
        """新建场景并设为活跃（等同 + 按钮）。"""
        from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

        name = str(args.get("name") or "").strip()
        if not name:
            raise ValueError("name is required")
        SceneBrowserController.create_scene(name)
        return {"created": name, "active": SceneBrowserController.get_active_scene_name()}

    @staticmethod
    def _op_scene_save(args: dict) -> dict:
        """保存当前场景到 .scene 文件（等同 💾; 省略 path 时用最近保存路径）。"""
        from Application.Editor.EditorHost import EditorHost

        scene = EditorHost.get_active_scene()
        path = args.get("path") or getattr(scene, "_file_path", None)
        if not path:
            raise ValueError("no path available — pass 'path' (scene was never saved)")
        path = str(path)
        if not path.endswith(".scene"):
            path += ".scene"
        ok = bool(EditorHost.save_active_scene_to_file(path))
        if ok:
            try:
                from Application.Editor.ProjectManager import ProjectManager
                if ProjectManager.is_open():
                    ProjectManager.set_startup_scene(path)
            except Exception:  # noqa: BLE001 — 启动场景联动失败不影响保存结果
                pass
            print(f"[Live] scene saved: {path}")
        return {"saved": ok, "path": path}

    @staticmethod
    def _op_scene_load(args: dict) -> dict:
        """从 .scene 文件加载并设为活跃（等同 📂）。"""
        from Application.Editor.EditorHost import EditorHost

        path = str(args.get("path") or "")
        if not path:
            raise ValueError("path is required")
        scene = EditorHost.load_scene_from_file(path)
        if scene is None:
            raise ValueError(f"failed to load scene: {path}")
        return {"loaded": True, "path": path, "active": getattr(scene, "name", "")}

    @staticmethod
    def _op_resource_list(args: dict) -> dict:
        """资源列表（kind: mesh/shader/texture/material/prefab）。"""
        kind = str(args.get("kind") or "")
        items = _resource_entries(kind)
        return {"kind": kind, "count": len(items), "items": items}

    @staticmethod
    def _op_resource_find(args: dict) -> dict:
        """按名查找资源（线性扫描; 名称不保证唯一 — 返回全部匹配）。"""
        kind = str(args.get("kind") or "")
        name = str(args.get("name") or "")
        if not name:
            raise ValueError("name is required")
        matches = [e for e in _resource_entries(kind) if e.get("name") == name]
        return {"kind": kind, "name": name, "matches": matches, "count": len(matches)}

    @staticmethod
    def _op_resource_material_get(args: dict) -> dict:
        """材质详情（名称/shader/颜色/纹理槽/uniform 键）。"""
        from Application.Resource.ResourceManager import ResourceManager

        ref = args.get("id", args.get("name"))
        if ref is None:
            raise ValueError("either 'id' or 'name' is required")
        if isinstance(ref, int):
            mid = int(ref)
        elif str(ref).isdigit():
            mid = int(str(ref))
        else:
            matches = [e["id"] for e in _resource_entries("material") if e.get("name") == str(ref)]
            if not matches:
                raise ValueError(f"material not found: {ref!r}")
            mid = int(matches[0])
        mat = ResourceManager.GetMaterial(mid)
        result: dict = {
            "id": mid,
            "name": getattr(mat, "name", None),
            "shader_id": int(getattr(mat, "shader_id", 0)),
            "blend": getattr(mat, "blend", "opaque"),
            "texture_ids": list(getattr(mat, "texture_id_list", []) or []),
            "uniform_keys": sorted(getattr(mat, "uniforms_data", {}).keys()),
        }
        try:
            result["shader_name"] = ResourceManager.GetShaderName(result["shader_id"])
        except Exception:  # noqa: BLE001
            pass
        color = ResourceManager.GetMaterialColor(mid)
        if color is not None:
            result["color"] = [float(c) for c in color]
        return result


# ════════════════════════════════════════════════════════════════
# 工具: 目标解析（模块级; 不接触编辑器状态, 只做类/实体查找）
# ════════════════════════════════════════════════════════════════


def _capture_engine_cls(target: str):
    """抓帧目标 → Engine 子类（editor=EditorHost / pie=GameRuntime, 需运行中）。"""
    if target == "editor":
        from Application.Editor.EditorHost import EditorHost
        return EditorHost
    if target == "pie":
        from Application.Runtime.GameRuntime import GameRuntime
        try:
            running = bool(GameRuntime.is_running())
        except Exception:  # noqa: BLE001 — 未初始化/属性缺失均视为未运行
            running = False
        if not running:
            raise ValueError("PIE is not running — start it first (sim.play)")
        return GameRuntime
    raise ValueError(f"unknown target: {target!r} (expected 'editor' or 'pie')")


def _window_state(engine_cls) -> dict:
    """目标窗口状态（是否最小化 / framebuffer 尺寸）— 只读, 任何异常降级为 unknown。

    用途: 客户端在"窗口最小化 → 渲染线程不产帧"时快速给出可执行结论,
    而不是把 6s 预算盲等完。GLFW 查询必须在持有窗口的线程（pump = 主线程）调用。
    """
    out: dict = {"window_state": "unknown"}
    try:
        window = engine_cls.get_window()
    except Exception:  # noqa: BLE001
        return out
    glfw_win = getattr(window, "glfw_window", None)
    if glfw_win is None:
        return out
    try:
        import glfw

        out["window_state"] = (
            "iconified" if glfw.get_window_attrib(glfw_win, glfw.ICONIFIED) else "normal"
        )
        width, height = glfw.get_framebuffer_size(glfw_win)
        out["framebuffer"] = [int(width), int(height)]
    except Exception:  # noqa: BLE001 — 无 GLFW/窗口已销毁: 保持 unknown
        return out
    return out


def _camera_entity_for_role(role: str):
    """摄像机角色 → (编辑器场景 SceneManager, 实体 ID)。"""
    from Application.Editor.EditorHost import EditorHost

    scene = getattr(EditorHost, "scene", None)
    if scene is None:
        raise ValueError("no active scene")
    ids = {
        "3d": getattr(scene, "main_camera_id", None),
        "2d": getattr(scene, "main_camera_2d_id", None),
        "overlay": getattr(scene, "main_camera_overlay_id", None),
    }
    if role not in ids:
        raise ValueError(f"unknown camera role: {role!r} (expected '3d', '2d' or 'overlay')")
    eid = ids[role]
    if eid is None:
        raise ValueError(f"camera role {role!r} has no entity in current scene")
    return scene, int(eid)


def _node_canvas():
    """Node Editor 面板的画布（与 PIE 注入的是同一实例）。"""
    from Application.Editor.UI.UIManager import UIManager

    panel = UIManager.find("Node Editor")
    canvas = getattr(panel, "_canvas", None) if panel is not None else None
    if canvas is None:
        raise ValueError("node editor canvas not available (panel not created yet)")
    return canvas


def _resolve_pin_spec(spec, side: str, canvas) -> int:
    """`{node, pin}` → 实例级 pin id（供 graph.link / graph.unlink 共用）。"""
    if not isinstance(spec, dict) or "node" not in spec or "pin" not in spec:
        raise ValueError(f"{side} must be {{'node': int, 'pin': str}}")
    nid = int(spec["node"])
    inst = canvas.nodes.get(nid)
    if inst is None:
        raise ValueError(f"node {nid} not found")
    pin_name = str(spec["pin"])
    pid = inst.pin_ids.get(pin_name)
    if pid is None:
        raise ValueError(
            f"pin {pin_name!r} not found on node {nid} "
            f"(available: {', '.join(inst.pin_ids)})"
        )
    return int(pid)


def _editor_host():
    """EditorHost 类（延迟导入, 避免模块级循环）。"""
    from Application.Editor.EditorHost import EditorHost
    return EditorHost


def _truthy(value) -> bool:
    """宽松布尔（CLI 传 "1"/"true"/"on" 或 bool）。"""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in ("1", "true", "on", "yes")


def _resolve_for_op(spec: str, roots: dict) -> str:
    """`path.roots` 的 resolve 分支（独立成函数便于单测/复用）。"""
    from Application.Core.FileSystem.DataPaths import resolve_write_path
    return resolve_write_path(spec, roots=roots)


def _perf_profilers(target: str) -> dict:
    """按 target 取 profiler 表：`{"editor": ..., "pie": ...}`。

    PIE 的 `GameRuntime` 是类级单例，未运行时也拿得到 profiler 实例 ——
    但那里没有样本，直接跳过。
    """
    wanted = str(target or "all").strip().lower()
    if wanted not in ("editor", "pie", "all"):
        raise ValueError(f"target must be editor|pie|all, got {target!r}")
    out: dict = {}
    if wanted in ("editor", "all"):
        try:
            out["editor"] = _editor_host()._get_profiler()
        except Exception:      # noqa: BLE001
            pass
    if wanted in ("pie", "all"):
        try:
            from Application.Runtime.GameRuntime import GameRuntime
            running = getattr(GameRuntime, "is_running", None)
            if running is None or running():
                out["pie"] = GameRuntime._get_profiler()
        except Exception:      # noqa: BLE001 — PIE 未起 / 已停
            pass
    return out


def _phase_snapshot() -> dict:
    """分相快照（供 renderer.snapshot 附带；失败返回空 dict）。"""
    try:
        return _editor_host()._get_profiler().phases.snapshot()
    except Exception:      # noqa: BLE001
        return {}


def _require_editor_scene():
    """编辑器活跃场景（SceneManager 实例; 无则受控错误）。"""
    scene = getattr(_editor_host(), "scene", None)
    if scene is None:
        raise ValueError("no active scene")
    return scene


# 旧组件名迁移表 — MCP/CLI 全链兼容 (DirectionalLight 已改名为 Light)
_COMP_TYPE_MIGRATIONS = {
    "DirectionalLight": "Light",
}


def _migrate_type_name(name: str) -> str:
    """旧组件名 → 当前注册名（无迁移则原样返回）。"""
    return _COMP_TYPE_MIGRATIONS.get(name, name)


def _resolve_entity(args: dict) -> tuple[int, dict]:
    """实体寻址: {"id": N} 或 {"name": "..."} → (eid, extras)。

    名称不强制唯一（引擎不做查重）— 命中多个时返回首个 + duplicate_ids 警告。
    """
    scene = _require_editor_scene()
    raw_id = args.get("id")
    if raw_id is not None:
        eid = int(raw_id)
        if not scene.EntityExists(eid):
            raise ValueError(f"entity id {eid} not found")
        return eid, {}
    name = args.get("name")
    if not name:
        raise ValueError("either 'id' or 'name' is required")
    eid = scene.GetEntityByName(str(name))
    if eid < 0:
        raise ValueError(f"entity not found: {name!r}")
    extras: dict = {}
    duplicates = [
        i["entity_id"]
        for i in scene.GetAllEntityInfos()
        if i["name"] == str(name) and i["entity_id"] != eid
    ]
    if duplicates:
        extras["duplicate_ids"] = duplicates
        extras["warning"] = "name is not unique — first match returned"
    return int(eid), extras


def _entity_id_from_value(value) -> int:
    """父实体引用: int → id; str → name。"""
    if isinstance(value, bool):
        raise ValueError("entity reference must be int id or string name")
    if isinstance(value, int):
        return int(value)
    scene = _require_editor_scene()
    eid = scene.GetEntityByName(str(value))
    if eid < 0:
        raise ValueError(f"entity not found: {value!r}")
    return int(eid)


def _entity_roots(args: dict) -> list[int]:
    """实体目标集合: args.ids（id/name 列表）优先，否则 id/name 单实体。"""
    raw = args.get("ids")
    if raw is not None:
        if not isinstance(raw, (list, tuple)) or not raw:
            raise ValueError("ids must be a non-empty list of entity ids/names")
        return [_entity_id_from_value(v) for v in raw]
    eid, _extras = _resolve_entity(args)
    return [int(eid)]


def _get_component_by_name(entity_id: int, type_name: str):
    """按注册表名取实体组件实例（不存在则受控错误）。"""
    scene = _require_editor_scene()
    registered = scene.GetRegisteredComponents()
    comp_cls = registered.get(type_name)
    if comp_cls is None:
        raise ValueError(
            f"unknown component type: {type_name!r} "
            f"(available: {', '.join(sorted(registered))})"
        )
    if not scene.HasComponent(entity_id, comp_cls):
        raise ValueError(f"entity {entity_id} has no component {type_name!r}")
    return scene.GetComponent(entity_id, comp_cls)


_RESOURCE_KINDS = ("mesh", "shader", "texture", "material", "prefab")


def _resource_entries(kind: str) -> list[dict]:
    """资源列表（id/name/builtin_name/path 概要; 名称不保证唯一）。"""
    from Application.Resource.ResourceManager import ResourceManager

    containers = {
        "mesh": ResourceManager.loaded_mesh,
        "shader": ResourceManager.loaded_shader,
        "texture": ResourceManager.loaded_texture,
        "material": ResourceManager.loaded_material,
        "prefab": ResourceManager.loaded_prefab,
    }
    if kind not in containers:
        raise ValueError(f"unknown resource kind: {kind!r} (expected {'/'.join(_RESOURCE_KINDS)})")
    out: list[dict] = []
    for rid, entry in containers[kind].items():
        item: dict = {"id": int(rid)}
        if isinstance(entry, dict):
            item["name"] = entry.get("name") or entry.get("builtin_name")
            if entry.get("builtin_name"):
                item["builtin_name"] = entry["builtin_name"]
            if entry.get("path"):
                item["path"] = entry["path"]
        else:
            item["name"] = getattr(entry, "name", None)   # Material 等对象容器
        out.append(item)
    return out


def _resource_id_from_value(kind: str, value) -> int:
    """资源引用: int → id; str → 名称精确匹配（首个）。"""
    if isinstance(value, bool):
        raise ValueError(f"{kind} reference must be int id or string name")
    if isinstance(value, int):
        return int(value)
    name = str(value)
    matches = [e["id"] for e in _resource_entries(kind) if e.get("name") == name]
    if not matches:
        raise ValueError(f"{kind} not found: {name!r}")
    return int(matches[0])


def _apply_transform_fields(entity_id: int, spec: dict, *, use_local: bool, relative: bool) -> list[str]:
    """应用 transform 字段（position/rotation(度)/scale）。

    - scale 支持标量（等比）;
    - relative=true: 位移加法 / 旋转加法(度) / 缩放乘法（gizmo 拖拽的结果语义）。
    """
    from Application.Editor.UI.controllers.SceneBrowserController import SceneBrowserController

    setters = (
        ("position", SceneBrowserController.set_position),
        ("rotation", SceneBrowserController.set_rotation),
        ("scale", SceneBrowserController.set_scale),
    )
    applied: list[str] = []
    current = None
    for key, setter in setters:
        value = spec.get(key)
        if value is None:
            continue
        if key == "scale" and isinstance(value, (int, float)) and not isinstance(value, bool):
            value = [float(value)] * 3
        if not isinstance(value, (list, tuple)) or len(value) != 3:
            raise ValueError(
                f"{key} must be [x, y, z]" + (", or a scalar for scale" if key == "scale" else "")
            )
        if relative:
            if current is None:
                current = SceneBrowserController.get_summary(entity_id, use_local=use_local)
                if current is None:
                    raise ValueError("cannot read current transform")
            base = getattr(current, key)
            if key == "scale":
                value = [float(c) * float(v) for c, v in zip(base, value)]
            else:
                value = [float(c) + float(v) for c, v in zip(base, value)]
        setter(entity_id, tuple(float(v) for v in value), use_local=use_local)
        applied.append(key)
    return applied


def _save_validation_report(report: dict, path: str) -> str:
    """校验报告落盘（.txt → 人类可读; 其它 → JSON）。返回实际写入路径。"""
    saved = path if path.lower().endswith((".json", ".txt")) else path + ".json"
    os.makedirs(os.path.dirname(os.path.abspath(saved)), exist_ok=True)
    if saved.lower().endswith(".txt"):
        lines = [
            "Node Graph Validation Report",
            "=" * 60,
            f"task_id : {report.get('task_id')}",
            f"state   : {report.get('state')}   ok: {report.get('ok')}",
            f"graph   : {report.get('graph', {}).get('nodes')} nodes, "
            f"{report.get('graph', {}).get('links')} links, hash={report.get('graph', {}).get('hash')}",
            f"options : {report.get('options')}",
            f"timing  : {report.get('timing', {}).get('duration_ms')} ms",
            "",
        ]
        static = report.get("static") or {}
        for label, key in (("STATIC ERRORS", "errors"), ("STATIC WARNINGS", "warnings")):
            entries = static.get(key) or []
            lines.append(f"── {label} ({len(entries)}) ──")
            for e in entries:
                nid = e.get("node_id")
                where = f" [node {nid}]" if nid is not None else ""
                lines.append(f"  ✗{where} {e.get('message')}")
            lines.append("")
        runtime = report.get("runtime") or {}
        lines.append(f"── RUNTIME ({runtime.get('frames_simulated', 0)} frames, "
                     f"{runtime.get('total_events', 0)} events) ──")
        for err in runtime.get("errors") or []:
            lines.append(f"  ✗ {err}")
        lines.append("")
        log = report.get("log") or []
        lines.append(f"── EVENT LOG ({len(log)}) ──")
        for ent in log:
            lines.append(
                f"  f{ent.get('frame'):>4}  #{ent.get('node_id')}<{ent.get('node_type')}> "
                f"{ent.get('action')} | {ent.get('detail')}"
            )
        with open(saved, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    else:
        with open(saved, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False)
    return saved
