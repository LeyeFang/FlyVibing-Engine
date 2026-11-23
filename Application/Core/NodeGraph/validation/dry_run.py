"""
节点图干跑 — L2 层（fake-time 确定性模拟）。**唯一实现**。

离线工具包的 `flyvibing_node_editor.node_graph_validator.dry_run_simulation` 是本函数的
薄包装（保留旧返回结构）；离线 CLI / GraphBuilder / 在线 Validate / PlayerEntry --dry-run
全部走这里 —— 干跑语义只有一份。

特性:
  - 无 print 副作用 — 全部事件走向结构化日志 (收集器)
  - 确定性: 固定 dt (默认 1/60) + 固定随机种子 (默认 0, 重置 evaluators.math 全局 RNG)
  - 双时基: realtime=False→fake-time 确定性; realtime=True→wall-clock 实速（暴露调度抖动）
  - 取消支持: cancel_event 帧间检查
  - 会话隔离: 干跑中的设备会话 (SigGen 等) 统一 "dryrun#" 前缀, 结束后自动清理
  - 进度回调: progress_cb(frame, frames)
"""

from __future__ import annotations

import threading
import time
from collections import Counter
from typing import Any, Callable

from ..canvas import NodeCanvas
from ..evaluator_engine import ExecutionContext, GraphEvaluator
from ..node_types import _TYPES
from .checks import extract_graph_data

DRY_RUN_SESSION_PREFIX = "dryrun#"
DEFAULT_FRAMES = 360          # 6s @ 60fps
DEFAULT_DT = 1.0 / 60.0
MAX_REALTIME_SECONDS = 10.0   # realtime 干跑默认上限，防止误跑长时间


class _LogCollector:
    """节点事件收集器 — 替代 DryRunLogger（结构化, 无 print）。"""

    def __init__(self) -> None:
        self.entries: list[dict] = []
        self._frame = 0

    def set_frame(self, frame: int) -> None:
        self._frame = frame

    def __call__(self, node_id: int, node_type: str, action: str, detail: str) -> None:
        self.entries.append({
            "frame": self._frame,
            "node_id": int(node_id),
            "node_type": node_type,
            "action": action,
            "detail": detail,
        })


def _seed_rng(seed: int) -> None:
    """以确定种子重置节点图全局 RNG（evaluators.math）。"""
    try:
        from ..evaluators.math import seed_global_rng

        seed_global_rng(int(seed))
    except Exception:  # noqa: BLE001 — 种子重置失败不阻塞干跑
        pass


def _extract_entities(graph_data: Any) -> dict:
    """从裸 graph / 场景 JSON / 工程 JSON 中取出 entities 表。"""
    data = graph_data if isinstance(graph_data, dict) else {}
    scene = data.get("scene") if isinstance(data.get("scene"), dict) else data
    entities = scene.get("entities") if isinstance(scene, dict) else None
    return entities if isinstance(entities, dict) else {}


class _DryScene:
    """干跑用只读假场景 —— 从场景 JSON 的 entities 建名称/层级索引。

    真实运行时 `ctx.scene` 是 SceneManager；干跑原来不注入 scene，导致
    `EntityGet` / `EntityGetTree` 等"按名/按层级"节点永远拿不到实体
    （日志每帧刷 `not found`，校验也失去意义）。这里只实现只读查询，
    可见性写入记录在 `visible`，其余写操作一律 no-op。
    """

    def __init__(self, entities: dict | None) -> None:
        self._by_name: dict[str, int] = {}
        self._children: dict[int, list[int]] = {}
        self._known: set[int] = set()
        self.visible: dict[int, bool] = {}
        self.scene_camera_id = None
        for eid_raw, entry in (entities or {}).items():
            try:
                eid = int(eid_raw)
            except (TypeError, ValueError):
                continue
            entry = entry if isinstance(entry, dict) else {}
            name = str(entry.get("name") or "")
            if name:
                self._by_name.setdefault(name, eid)
            self._known.add(eid)
            self.visible[eid] = True
            pid = entry.get("parent_id")
            if pid is not None:
                try:
                    self._children.setdefault(int(pid), []).append(eid)
                except (TypeError, ValueError):
                    pass

    # ── 只读查询（与 SceneManager 同名同义）──
    def EntityExists(self, eid) -> bool:
        try:
            return int(eid) in self._known
        except (TypeError, ValueError):
            return False

    def GetEntityByName(self, name: str) -> int:
        return int(self._by_name.get(str(name), -1))

    def GetEntityChildren(self, eid) -> list[int]:
        try:
            return list(self._children.get(int(eid), []))
        except (TypeError, ValueError):
            return []

    def GetComponent(self, eid, type_name):
        return None

    def HasComponent(self, eid, type_name) -> bool:
        return False

    def GetRegisteredComponents(self) -> list:
        return []

    # ── 写操作（干跑不落副作用）──
    def SetEntityRenderVisible(self, eid, visible) -> None:
        try:
            key = int(eid)
        except (TypeError, ValueError):
            return
        if key in self._known:
            self.visible[key] = bool(visible)

    def SetEntitiesRenderVisible(self, eids, visible) -> None:
        for eid in eids or []:
            self.SetEntityRenderVisible(eid, visible)

    def SetEntityTransform(self, eid, **kwargs) -> None:
        return None

    def SetEntityTransformEditor(self, eid, **kwargs) -> None:
        return None

    def SetEntityParent(self, eid, parent) -> None:
        return None

    def AddComponentToEntity(self, eid, type_name, **kwargs) -> None:
        return None

    def AddComponentToEntityByName(self, name, type_name, **kwargs) -> None:
        return None

    def RemoveComponent(self, eid, type_name) -> None:
        return None

    def SetCameraProperties(self, eid, **kwargs) -> None:
        return None

    def AddEntity(self, *args, **kwargs) -> int:
        raise RuntimeError("dry-run scene is read-only (AddEntity)")

    def DeleteEntity(self, eid) -> None:
        return None


def _cleanup_dry_sessions() -> list[str]:
    """清理干跑命名空间下的残留设备会话与设备池（真实会话/池不受影响）。

    ★ 设备层是**可选扩展**（O9）：产物/精简安装里可能根本没有
    `Application.Functions.VirtualDevice`。所以走 `OptionalExtensions.module()`
    拿模块，缺席时直接跳过 —— 不要在这里裸 import（与 GameRuntime 同一规则）。
    """
    removed: list[str] = []
    from Application.Core.Extension.OptionalExtensions import module as _opt_module

    devices = _opt_module("VirtualDevice")
    if devices is not None:
        try:
            for name in devices.list_sessions():
                if name.startswith(DRY_RUN_SESSION_PREFIX):
                    devices.kill_device(name)
                    removed.append(name)
            for pool in devices.list_pools():
                pname = str(pool.get("name", ""))
                if pname.startswith(DRY_RUN_SESSION_PREFIX):
                    devices.destroy_pool(pname)
        except Exception as exc:  # noqa: BLE001 — 清理失败不得影响干跑结果
            print(f"[dry-run] device cleanup skipped: {type(exc).__name__}: {exc}")
    # epoch 数据集 (BCIAlgorithm) — 与设备层同一 dryrun# 命名空间
    bci = _opt_module("BCIAlgorithm")
    if bci is not None:
        try:
            clear = getattr(bci, "clear_matching", None)
            if callable(clear):
                clear(DRY_RUN_SESSION_PREFIX)
        except Exception as exc:  # noqa: BLE001
            print(f"[dry-run] epoch cleanup skipped: {type(exc).__name__}: {exc}")
    return removed


def _timebase_block(mode: str, step: float, frames: int, duration: float,
                    seed: int, measured: dict | None) -> dict:
    fps = round(1.0 / step, 3) if step else 0.0
    if mode == "realtime":
        hint = (f"wall-clock 实速（目标 {fps:.1f} fps，含调度抖动，不含 GPU/渲染抖动）；"
                "确定性基线用 fake-time")
    else:
        hint = (f"fake-time 确定性步进 @ {fps:.1f} fps（不含任何抖动）；"
                "帧抖动/调度边界请用 realtime 或 PIE 复测")
    block = {
        "mode": mode,
        "fps": fps,
        "dt": step,
        "frames": int(frames),
        "duration": round(float(duration), 6),
        "seed": int(seed),
        "modes": ["fake", "realtime"],
        "hint": hint,
    }
    if measured:
        block["measured"] = measured
    if mode == "fake" and fps and fps < 120.0:
        block["warning"] = (
            f"fake-time {fps:.1f} fps 可能把高频信号量化成假危险；"
            "结论请用 realtime 或更高 fps 复测"
        )
    elif mode == "realtime":
        block["warning"] = "realtime 只含进程调度抖动，不含 GPU/渲染抖动；渲染级问题需 PIE 复测"
    return block


def run_dry_run(
    graph_data: dict,
    *,
    frames: int = DEFAULT_FRAMES,
    dt: float = DEFAULT_DT,
    seed: int = 0,
    realtime: bool = False,
    allow_long: bool = False,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict:
    """执行一次干跑模拟（同步；worker 线程由调用方决定）。

    Args:
        graph_data: 裸 graph dict / scene JSON（extract_graph_data 兼容三种格式）。
        frames:     模拟帧数。
        dt:         每帧目标时间步长（秒）。
        seed:       随机种子（干跑开始前重置全局 RNG）。
        realtime:   True = wall-clock 实速步进；False = fake-time 确定性。
        allow_long: realtime 超过 MAX_REALTIME_SECONDS 时必须显式开启。
        progress_cb: 每 10 帧 + 结束时回调 (frame, frames)。
        cancel_event: 置位后帧间退出。

    Returns:
        {
          "frames_simulated": int,
          "total_events": int,
          "events_by_type": dict,
          "errors": list[str],
          "log": list[dict],          # 结构化事件条目
          "cancelled": bool,
          "exit_game_frame": int | None,
          "killed_sessions": list[str],
        }
    """
    out: dict = {
        "frames_simulated": 0,
        "total_events": 0,
        "events_by_type": {},
        "errors": [],
        "log": [],
        "cancelled": False,
        "exit_game_frame": None,
        "killed_sessions": [],
        "timebase": {},
    }

    graph = extract_graph_data(graph_data)
    if not graph.get("nodes"):
        out["errors"].append("No 'nodes' found in graph data")
        return out

    try:
        canvas = NodeCanvas.from_dict(graph)
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"Failed to deserialize NodeCanvas: {e}")
        return out

    evaluator = GraphEvaluator(canvas, _TYPES)
    ctx = ExecutionContext()
    ctx.dry_run = True
    # ★ 注入只读假场景：EntityGet / EntityGetTree 等按名/按层级的节点在干跑里
    #   也能解析到真实场景里的实体（否则每帧 not found，校验失去意义）。
    ctx.scene = _DryScene(_extract_entities(graph_data))
    collector = _LogCollector()
    ctx.log = collector

    _seed_rng(seed)
    frame_count = max(0, int(frames))
    step = float(dt) if dt and float(dt) > 0 else DEFAULT_DT
    timebase_mode = "realtime" if realtime else "fake"
    if realtime and frame_count * step > MAX_REALTIME_SECONDS and not allow_long:
        out["errors"].append(
            f"realtime 干跑约 {frame_count * step:.1f}s，超过 {MAX_REALTIME_SECONDS:.0f}s；"
            "需显式 allow_long=True"
        )
        out["timebase"] = _timebase_block(timebase_mode, step, 0, 0.0, seed, None)
        return out

    def _trigger(event_type: str) -> Exception | None:
        try:
            evaluator.trigger(event_type, ctx)
            return None
        except Exception as e:  # noqa: BLE001 — 单事件失败记录后继续收尾
            return e

    try:
        # ── OnGameStart ──
        ctx.elapsed_time = 0.0
        ctx.delta_time = 0.0
        err = _trigger("OnGameStart")
        if err is not None:
            out["errors"].append(f"OnGameStart error: {type(err).__name__}: {err}")

        # ── 逐帧 ──
        completed = 0
        scan_from = 0
        exit_frame: int | None = None
        clock = time.perf_counter
        wall_start = clock()
        next_deadline = wall_start
        prev_tick = wall_start
        dt_samples: list[float] = []
        overruns = 0
        for frame in range(1, frame_count + 1):
            if cancel_event is not None and cancel_event.is_set():
                out["cancelled"] = True
                break

            if realtime:
                next_deadline += step
                delay = next_deadline - clock()
                if delay > 0:
                    time.sleep(delay)
                else:
                    overruns += 1
                    next_deadline = clock()
                now = clock()
                actual_dt = max(0.0, now - prev_tick)
                prev_tick = now
                dt_samples.append(actual_dt)
                ctx.elapsed_time = now - wall_start
                ctx.delta_time = actual_dt
            else:
                ctx.elapsed_time += step
                ctx.delta_time = step
            collector.set_frame(frame)

            err = _trigger("OnFrameUpdate")
            if err is not None:
                out["errors"].append(f"Frame {frame} error: {type(err).__name__}: {err}")
                break

            completed = frame

            # ExitGame 检测（增量扫描: 只看新追加的条目）
            for i in range(scan_from, len(collector.entries)):
                ent = collector.entries[i]
                if ent["action"] == "stop" and ent["node_type"] == "ExitGame":
                    exit_frame = frame
                    break
            scan_from = len(collector.entries)
            if exit_frame is not None:
                break

            if progress_cb is not None and (frame % 10 == 0 or frame == frame_count):
                try:
                    progress_cb(frame, frame_count)
                except Exception:  # noqa: BLE001 — 进度回调失败不影响干跑
                    pass

        loop_end = clock()
        out["frames_simulated"] = completed
        out["exit_game_frame"] = exit_frame
        measured = None
        if realtime and dt_samples:
            ordered = sorted(dt_samples)

            def _pick(q: float) -> float:
                idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
                return ordered[idx]

            measured = {
                "fps": round(len(dt_samples) / max(1e-9, sum(dt_samples)), 3),
                "dt_ms": {
                    "min": round(ordered[0] * 1000.0, 3),
                    "p50": round(_pick(0.50) * 1000.0, 3),
                    "p95": round(_pick(0.95) * 1000.0, 3),
                    "max": round(ordered[-1] * 1000.0, 3),
                },
                "overruns": overruns,
            }
        duration = (loop_end - wall_start) if realtime else completed * step
        out["timebase"] = _timebase_block(
            timebase_mode, step, completed, duration, seed, measured
        )

        # ── OnGameStop（含被取消/失败路径 — 清理语义与真实运行一致） ──
        err = _trigger("OnGameStop")
        if err is not None:
            out["errors"].append(f"OnGameStop error: {type(err).__name__}: {err}")

    finally:
        out["killed_sessions"] = _cleanup_dry_sessions()

    out["total_events"] = len(collector.entries)
    out["events_by_type"] = dict(Counter(e["node_type"] for e in collector.entries))
    out["log"] = collector.entries
    return out
