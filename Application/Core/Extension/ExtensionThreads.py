"""ExtensionThreads — 扩展线程登记与可逆生命周期门面（`ctx.threads`）。

职责:
  - 为扩展提供比裸 `threading.Thread` 更省事的登记式并发原语：`spawn_io`（阻塞 I/O 循环）与 `submit`（一次性任务）；
  - 守住三条宿主不变量：C1 可退出（协作 cancel + 有界 join，超时标 `orphan` 放生不挂宿主）、
    C2 故障隔离（未捕获异常记录并隔离，按 `FVE_THREAD_TRACE` / `MGE_THREAD_TRACE` 打栈）、
    C3 可归因（统一命名 `{ext_id}:{name}`，自动登记/注销 `ThreadRegistry`）。
  - 定位是**登记与可观测性，不是审批或强控**：不做线程优先级/绑核，也不强杀线程。

边界:
  - 位于 `Core/Extension/`（零 Editor / imgui 依赖），编辑器经 `ctx.threads` 注入、
    运行时/节点求值器经 `ExtensionThreadManager.for_extension(ext_id)` 共享同一实例。
"""

from __future__ import annotations

from concurrent.futures import Future
import inspect
import threading
import time
import traceback
from typing import Any, Callable

from Application.Core import AppIdentity
from Application.Core.ThreadRegistry import ThreadRegistry

_DEFAULT_BUDGET = 16


def _thread_budget() -> int:
    """线程数软预算（env `FVE_THREAD_BUDGET` / `MGE_THREAD_BUDGET`，默认 16）。"""
    raw = str(AppIdentity.env_get("THREAD_BUDGET", "") or "").strip()
    if raw:
        try:
            val = int(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return _DEFAULT_BUDGET


def _trace_enabled() -> bool:
    """是否打印线程未捕获异常完整栈（env `FVE_THREAD_TRACE` / `MGE_THREAD_TRACE`）。"""
    raw = str(AppIdentity.env_get("THREAD_TRACE", "") or "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def _invoke_body(body: Callable, cancel: threading.Event,
                 beat: Callable[[], None]) -> Any:
    """按参数个数适配 body 签名: `body()` / `body(cancel)` / `body(cancel, beat)`。"""
    try:
        params = [
            p for p in inspect.signature(body).parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                          inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(
            p.kind == inspect.Parameter.VAR_POSITIONAL
            for p in inspect.signature(body).parameters.values()
        )
    except (TypeError, ValueError):
        return body(cancel)

    if has_varargs or len(params) >= 2:
        return body(cancel, beat)
    if len(params) == 1:
        return body(cancel)
    return body()


class ThreadHandle:
    """单个托管扩展线程句柄（协作取消 + 心跳 + 有界等待）。"""

    def __init__(
        self,
        *,
        ext_id: str,
        short_name: str,
        full_name: str,
        kind: str,
        scope: str,
        note: str,
        cancel_event: threading.Event,
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        self.ext_id: str = ext_id
        self.short_name: str = short_name
        self.full_name: str = full_name
        self.kind: str = kind               # "io" | "job"
        self.scope: str = scope             # "extension" | "process"
        self.note: str = note
        self.cancel_event: threading.Event = cancel_event
        self._on_cancel = on_cancel
        self._thread: threading.Thread | None = None
        self.started_at: float = time.monotonic()
        self.finished_at: float | None = None
        self.exception: BaseException | None = None
        self.orphaned: bool = False

    @property
    def alive(self) -> bool:
        t = self._thread
        return bool(t is not None and t.is_alive())

    def heartbeat(self) -> None:
        """上报一次线程心跳。"""
        ThreadRegistry.heartbeat(self.full_name)

    def cancel(self) -> None:
        """置位协作取消事件，并触发可选唤醒回调（如关闭阻塞 socket）。"""
        self.cancel_event.set()
        cb = self._on_cancel
        if cb is not None:
            try:
                cb()
            except Exception as exc:  # noqa: BLE001 — 唤醒回调失败不阻断清理
                print(f"[ext:{self.ext_id}] thread '{self.full_name}' on_cancel failed: "
                      f"{type(exc).__name__}: {exc}")

    def join(self, timeout: float | None = 2.0) -> bool:
        """有界等待线程结束；返回 True 表示线程已退出。"""
        t = self._thread
        if t is None or not t.is_alive():
            return True
        if t is threading.current_thread():
            return False
        t.join(timeout=timeout)
        return not t.is_alive()

    def to_dict(self) -> dict:
        return {
            "ext_id": self.ext_id,
            "name": self.full_name,
            "kind": self.kind,
            "scope": self.scope,
            "alive": self.alive,
            "cancelled": self.cancel_event.is_set(),
            "orphaned": self.orphaned,
            "note": self.note,
            "error": (f"{type(self.exception).__name__}: {self.exception}"
                      if self.exception is not None else ""),
        }


class ExtensionThreads:
    """单扩展的线程登记门面（`ctx.threads`）。"""

    def __init__(self, ext_id: str, *, strict_budget: bool = False) -> None:
        self._ext_id: str = str(ext_id or "").strip() or "unknown"
        self._strict_budget: bool = bool(strict_budget)
        self._lock = threading.Lock()
        self._handles: dict[str, ThreadHandle] = {}
        self._seq: int = 0
        self._error_count: int = 0
        self._budget_warnings: int = 0

    @property
    def ext_id(self) -> str:
        return self._ext_id

    @property
    def strict_budget(self) -> bool:
        return self._strict_budget

    def set_strict_budget(self, strict: bool) -> None:
        self._strict_budget = bool(strict)

    def _allocate_name(self, short_name: str) -> str:
        clean = str(short_name or "").strip() or "worker"
        base = f"{self._ext_id}:{clean}"
        if base not in self._handles:
            return base
        self._seq += 1
        return f"{base}#{self._seq}"

    def _check_budget_locked(self, full_name: str) -> None:
        """检查线程预算：官方扩展抛错拦截泄漏，第三方只告警放行（登记制）。"""
        budget = _thread_budget()
        active = sum(1 for h in self._handles.values() if h.alive)
        if active < budget:
            return
        self._budget_warnings += 1
        msg = (f"[ext:{self._ext_id}] thread budget exceeded ({active}/{budget}) "
               f"while spawning '{full_name}'")
        if self._strict_budget:
            raise RuntimeError(msg)
        print(f"WARNING: {msg} (allowed for third-party extension)")

    def spawn_io(
        self,
        name: str,
        body: Callable,
        *,
        expect_hz: float = 0.0,
        note: str = "",
        on_cancel: Callable[[], None] | None = None,
        scope: str = "extension",
    ) -> ThreadHandle:
        """登记并启动一条独占阻塞 I/O 循环线程（不可池化）。

        Args:
            name: 短名，实际线程名自动归因为 `{ext_id}:{name}`。
            body: 循环函数，支持 `body()` / `body(cancel)` / `body(cancel, beat)`。
            expect_hz: 0 表示事件/阻塞驱动（永不判 stale）；>0 表示期望频率。
            note: 诊断说明（出现在 `threads.snapshot`）。
            on_cancel: 取消时的协作唤醒回调（例如 shutdown socket）。
            scope: `"extension"`（随扩展 disable/unload 自动回收）或
                   `"process"`（跨扩展面板生命周期的进程级多租约硬件桥）。
        """
        if not callable(body):
            raise TypeError("spawn_io requires a callable body")
        if scope not in ("extension", "process"):
            raise ValueError(f"unknown thread scope: {scope!r}")

        cancel = threading.Event()
        with self._lock:
            full_name = self._allocate_name(name)
            self._check_budget_locked(full_name)
            handle = ThreadHandle(
                ext_id=self._ext_id,
                short_name=str(name or "").strip() or "io",
                full_name=full_name,
                kind="io",
                scope=scope,
                note=str(note or ""),
                cancel_event=cancel,
                on_cancel=on_cancel,
            )
            self._handles[full_name] = handle

        def _runner() -> None:
            ThreadRegistry.register(
                full_name, owner=self._ext_id,
                expect_hz=float(expect_hz), note=handle.note,
            )
            try:
                _invoke_body(body, cancel, handle.heartbeat)
            except Exception as exc:  # noqa: BLE001 — C2 故障隔离：不得拖垮宿主
                handle.exception = exc
                with self._lock:
                    self._error_count += 1
                print(f"[ext:{self._ext_id}] thread '{full_name}' crashed: "
                      f"{type(exc).__name__}: {exc}")
                if _trace_enabled():
                    traceback.print_exc()
            finally:
                handle.finished_at = time.monotonic()
                ThreadRegistry.unregister(full_name)
                with self._lock:
                    if self._handles.get(full_name) is handle:
                        self._handles.pop(full_name, None)

        thread = threading.Thread(target=_runner, name=full_name, daemon=True)
        handle._thread = thread
        thread.start()
        return handle

    def submit(
        self,
        name: str,
        body: Callable,
        *,
        timeout_s: float | None = None,
        note: str = "",
        scope: str = "extension",
    ) -> Future:
        """提交一个一次性后台任务，返回标准 `Future`。"""
        if not callable(body):
            raise TypeError("submit requires a callable body")
        if scope not in ("extension", "process"):
            raise ValueError(f"unknown thread scope: {scope!r}")

        fut: Future = Future()
        cancel = threading.Event()
        with self._lock:
            full_name = self._allocate_name(name)
            self._check_budget_locked(full_name)
            handle = ThreadHandle(
                ext_id=self._ext_id,
                short_name=str(name or "").strip() or "job",
                full_name=full_name,
                kind="job",
                scope=scope,
                note=str(note or (f"job timeout={timeout_s}s" if timeout_s else "one-shot job")),
                cancel_event=cancel,
            )
            self._handles[full_name] = handle

        def _runner() -> None:
            if not fut.set_running_or_notify_cancel():
                with self._lock:
                    if self._handles.get(full_name) is handle:
                        self._handles.pop(full_name, None)
                return
            ThreadRegistry.register(
                full_name, owner=self._ext_id, expect_hz=0.0, note=handle.note,
            )
            try:
                result = _invoke_body(body, cancel, handle.heartbeat)
            except Exception as exc:  # noqa: BLE001 — C2 故障隔离并回填 Future
                handle.exception = exc
                with self._lock:
                    self._error_count += 1
                print(f"[ext:{self._ext_id}] job '{full_name}' failed: "
                      f"{type(exc).__name__}: {exc}")
                if _trace_enabled():
                    traceback.print_exc()
                fut.set_exception(exc)
            else:
                fut.set_result(result)
            finally:
                handle.finished_at = time.monotonic()
                ThreadRegistry.unregister(full_name)
                with self._lock:
                    if self._handles.get(full_name) is handle:
                        self._handles.pop(full_name, None)

        thread = threading.Thread(target=_runner, name=full_name, daemon=True)
        handle._thread = thread
        thread.start()
        return fut

    def pending(self) -> int:
        """当前本扩展存活的托管线程/任务数。"""
        with self._lock:
            return sum(1 for h in self._handles.values() if h.alive)

    def handles(self) -> list[dict]:
        """当前活跃句柄快照。"""
        with self._lock:
            return [h.to_dict() for h in self._handles.values()]

    def stats(self) -> dict:
        with self._lock:
            return {
                "ext_id": self._ext_id,
                "pending": sum(1 for h in self._handles.values() if h.alive),
                "errors": self._error_count,
                "budget_warnings": self._budget_warnings,
                "strict_budget": self._strict_budget,
                "handles": [h.to_dict() for h in self._handles.values()],
            }

    def stop_all(self, timeout: float = 2.0, *, include_process: bool = False) -> dict:
        """协作取消并有界等待本扩展全部托管线程；超期未退标为 orphan 放生。"""
        with self._lock:
            targets = [
                h for h in self._handles.values()
                if include_process or h.scope == "extension"
            ]
        for h in targets:
            h.cancel()

        deadline = time.monotonic() + max(0.0, float(timeout))
        stopped: list[str] = []
        orphans: list[str] = []
        for h in targets:
            remain = max(0.0, deadline - time.monotonic())
            if h.join(timeout=remain):
                stopped.append(h.full_name)
            else:
                h.orphaned = True
                orphans.append(h.full_name)
                ThreadRegistry.mark_orphan(
                    h.full_name, owner=self._ext_id,
                    reason="join_timeout_on_stop", thread=h._thread,
                )
                print(f"[ext:{self._ext_id}] WARNING: thread '{h.full_name}' did not exit "
                      f"within {timeout:.1f}s — marked orphan (daemon)")
                with self._lock:
                    if self._handles.get(h.full_name) is h:
                        self._handles.pop(h.full_name, None)
        return {"stopped": stopped, "orphans": orphans}


class ExtensionThreadManager:
    """进程级扩展线程注册中心（编辑器与运行时共享同一按 ext_id 索引的门面）。"""

    _lock = threading.Lock()
    _facades: dict[str, ExtensionThreads] = {}

    @classmethod
    def for_extension(
        cls,
        ext_id: str,
        *,
        strict_budget: bool | None = None,
    ) -> ExtensionThreads:
        key = str(ext_id or "").strip() or "unknown"
        with cls._lock:
            facade = cls._facades.get(key)
            if facade is None:
                facade = ExtensionThreads(key, strict_budget=bool(strict_budget))
                cls._facades[key] = facade
            elif strict_budget is not None:
                facade.set_strict_budget(bool(strict_budget))
            return facade

    @classmethod
    def active_threads(cls, ext_id: str) -> list[tuple[str, str]]:
        """返回指定扩展当前存活的托管线程 [(full_name, scope), ...]。"""
        key = str(ext_id or "").strip()
        with cls._lock:
            facade = cls._facades.get(key)
        if facade is None:
            return []
        with facade._lock:
            return [(h.full_name, h.scope) for h in facade._handles.values() if h.alive]

    @classmethod
    def stop_extension(cls, ext_id: str, timeout: float = 2.0, *,
                       include_process: bool = False) -> dict:
        key = str(ext_id or "").strip()
        with cls._lock:
            facade = cls._facades.get(key)
        if facade is None:
            return {"stopped": [], "orphans": []}
        return facade.stop_all(timeout=timeout, include_process=include_process)

    @classmethod
    def stop_all(cls, timeout: float = 2.0, *, include_process: bool = True) -> dict:
        with cls._lock:
            facades = list(cls._facades.values())
        stopped: list[str] = []
        orphans: list[str] = []
        deadline = time.monotonic() + max(0.0, float(timeout))
        for facade in facades:
            remain = max(0.0, deadline - time.monotonic())
            res = facade.stop_all(timeout=remain, include_process=include_process)
            stopped.extend(res["stopped"])
            orphans.extend(res["orphans"])
        return {"stopped": stopped, "orphans": orphans}

    @classmethod
    def snapshot(cls) -> dict:
        with cls._lock:
            facades = list(cls._facades.items())
        return {ext_id: facade.stats() for ext_id, facade in sorted(facades)}

    @classmethod
    def reset_for_tests(cls) -> None:
        """测试隔离辅助：停止并清空门面映射。"""
        cls.stop_all(timeout=1.0, include_process=True)
        with cls._lock:
            cls._facades.clear()


__all__ = ["ThreadHandle", "ExtensionThreads", "ExtensionThreadManager"]
