"""
ExtensionThreads 契约测试 — 登记式并发原语 + 三不变量 + ExtensionManager 生命周期。

验证点:
  1. C3 归因: `spawn_io` 自动按 `{ext_id}:{name}` 登记进 `ThreadRegistry` 并上报心跳
  2. C1 可退出: `stop_all()` 触发协作 `cancel` + `on_cancel` 并在有界时间内回收
  3. C1 orphan 放生: 忽略 cancel 的卡死线程在 `stop_all(timeout=0.2)` 后不挂死宿主并标为 `orphans`
  4. C2 故障隔离: 线程内未捕获异常不拖垮宿主，`stats()["errors"]` 记录且可按 `Future` 回传
  5. 预算分层: `FVE_THREAD_BUDGET=2` 时官方 (`strict_budget=True`) 抛错，第三方 (`strict_budget=False`) 告警放行
  6. 作用域区分: `scope="extension"` 随 `stop_extension(..., include_process=False)` 停止，`scope="process"` 保留至 `include_process=True`
  7. 生命周期集成: `ExtensionManager` 注入 `ctx.threads`，扩展 disable 时自动协作停止其线程

运行: python Utils/Dev/test_runner.py --only extension_threads
"""
# TIER: core

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time

_d = os.path.dirname(os.path.abspath(__file__))
while _d and not os.path.exists(os.path.join(_d, "_path_setup.py")):
    _d = os.path.dirname(_d)
if _d:
    sys.path.insert(0, _d)
    import _path_setup  # noqa: E402

_RESULTS = {"pass": 0, "fail": 0}


def check(label: str, cond: bool, detail: str = "") -> None:
    tag = "PASS" if cond else "FAIL"
    _RESULTS["pass" if cond else "fail"] += 1
    suffix = f"  ({detail})" if detail and not cond else ""
    print(f"  [{tag}] {label}{suffix}")


def _write(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


def main() -> int:
    print("=" * 60)
    print("ExtensionThreads — registration, C1/C2/C3 invariants & lifecycle")
    print("=" * 60)

    from Application.Core.Extension.ExtensionThreads import ExtensionThreadManager
    from Application.Core.ThreadRegistry import ThreadRegistry
    from Application.Editor.Extensions.ExtensionManager import ExtensionManager

    ExtensionThreadManager.reset_for_tests()
    ThreadRegistry.clear_orphans()

    # ── 1. C3 归因 + 心跳 + C1 协作取消 ────────────────────────
    started = threading.Event()
    woke_by_cb = threading.Event()
    facade = ExtensionThreadManager.for_extension("demo_io")

    def io_body(cancel, beat):
        started.set()
        while not cancel.is_set():
            beat()
            cancel.wait(0.02)

    handle = facade.spawn_io(
        "reader", io_body, expect_hz=20.0, note="test io",
        on_cancel=lambda: woke_by_cb.set(),
    )
    check("spawn_io thread started", started.wait(2.0))
    time.sleep(0.05)
    snap = ThreadRegistry.snapshot()
    reg_names = {e["name"]: e for e in snap["registered"]}
    check("C3: registered under '{ext_id}:{name}'",
          "demo_io:reader" in reg_names, str(list(reg_names)))
    check("C3: owner equals ext_id and beats > 0",
          reg_names.get("demo_io:reader", {}).get("owner") == "demo_io"
          and reg_names.get("demo_io:reader", {}).get("beats", 0) > 0,
          str(reg_names.get("demo_io:reader")))
    check("pending() == 1 while alive", facade.pending() == 1, str(facade.pending()))

    res = ExtensionThreadManager.stop_extension("demo_io", timeout=2.0)
    check("C1: stop_extension stops thread cleanly",
          res["stopped"] == ["demo_io:reader"] and not res["orphans"], str(res))
    check("C1: on_cancel callback invoked", woke_by_cb.is_set())
    check("C1: thread unregistered after stop",
          "demo_io:reader" not in {e["name"] for e in ThreadRegistry.snapshot()["registered"]})
    check("handle.alive is False after stop", not handle.alive)

    # ── 2. C1: orphan 放生（不挂死宿主）────────────────────────
    release_stuck = threading.Event()
    stuck_started = threading.Event()
    stuck_facade = ExtensionThreadManager.for_extension("demo_stuck")

    def stuck_body(cancel):
        stuck_started.set()
        release_stuck.wait(5.0)   # 故意忽略 cancel

    stuck_facade.spawn_io("hung", stuck_body, note="ignores cancel")
    check("stuck thread started", stuck_started.wait(2.0))
    t0 = time.monotonic()
    orphan_res = ExtensionThreadManager.stop_extension("demo_stuck", timeout=0.15)
    elapsed = time.monotonic() - t0
    check("C1: stop_extension bounded when thread hangs (< 1.0s)",
          elapsed < 1.0, f"{elapsed:.2f}s")
    check("C1: hung thread marked orphan",
          orphan_res["orphans"] == ["demo_stuck:hung"], str(orphan_res))
    snap_o = ThreadRegistry.snapshot()
    orphan_names = {o["name"] for o in snap_o["orphans"]}
    check("C1: orphan visible in ThreadRegistry.snapshot()['orphans']",
          "demo_stuck:hung" in orphan_names, str(snap_o["orphans"]))
    check("C1: orphan excluded from unregistered drift list",
          "demo_stuck:hung" not in snap_o["unregistered"], str(snap_o["unregistered"]))
    # 放行卡死线程，验证退出后自动清出 orphan
    release_stuck.set()
    time.sleep(0.08)
    ThreadRegistry.clear_orphans("demo_stuck")

    # ── 3. C2: submit Future + 故障隔离 ────────────────────────
    job_facade = ExtensionThreadManager.for_extension("demo_job")
    f_ok = job_facade.submit("add", lambda: 21 * 2)
    check("submit returns Future result", f_ok.result(timeout=2.0) == 42)

    def boom():
        raise ValueError("simulated worker error")

    f_err = job_facade.submit("boom", boom)
    got_err = None
    try:
        f_err.result(timeout=2.0)
    except ValueError as exc:
        got_err = str(exc)
    check("C2: submit exception isolated and propagated via Future",
          got_err == "simulated worker error", str(got_err))
    check("C2: error counted in facade stats",
          job_facade.stats()["errors"] >= 1, str(job_facade.stats()))

    crash_done = threading.Event()
    def crashing_io(cancel):
        try:
            raise RuntimeError("io crash")
        finally:
            crash_done.set()

    h_crash = job_facade.spawn_io("crasher", crashing_io)
    check("C2: crashing spawn_io thread terminates cleanly", crash_done.wait(2.0))
    h_crash.join(timeout=1.0)
    check("C2: crashing spawn_io exception recorded on handle",
          isinstance(h_crash.exception, RuntimeError), repr(h_crash.exception))

    # ── 4. 预算分层: 官方严格抛错 vs 第三方仅告警 ──────────────
    saved_budget = os.environ.get("FVE_THREAD_BUDGET")
    os.environ["FVE_THREAD_BUDGET"] = "2"
    try:
        gate = threading.Event()
        off_f = ExtensionThreadManager.for_extension("demo_official", strict_budget=True)
        h1 = off_f.spawn_io("w1", lambda c: c.wait(5.0))
        h2 = off_f.spawn_io("w2", lambda c: c.wait(5.0))
        raised = False
        try:
            off_f.spawn_io("w3", lambda c: c.wait(5.0))
        except RuntimeError:
            raised = True
        check("official strict_budget rejects exceeding FVE_THREAD_BUDGET", raised)
        off_f.stop_all(timeout=1.0)

        third_f = ExtensionThreadManager.for_extension("demo_third", strict_budget=False)
        third_f.spawn_io("w1", lambda c: c.wait(5.0))
        third_f.spawn_io("w2", lambda c: c.wait(5.0))
        h3 = third_f.spawn_io("w3", lambda c: c.wait(5.0))
        check("third-party budget warns but allows spawn (registration-first)",
              h3.alive and third_f.stats()["budget_warnings"] >= 1,
              str(third_f.stats()))
        third_f.stop_all(timeout=1.0)
        gate.set()
    finally:
        if saved_budget is None:
            os.environ.pop("FVE_THREAD_BUDGET", None)
        else:
            os.environ["FVE_THREAD_BUDGET"] = saved_budget

    # ── 5. scope='process' vs scope='extension' ────────────────
    sc_f = ExtensionThreadManager.for_extension("demo_scope")
    ext_h = sc_f.spawn_io("ext_worker", lambda c: c.wait(5.0), scope="extension")
    proc_h = sc_f.spawn_io("proc_worker", lambda c: c.wait(5.0), scope="process")
    time.sleep(0.03)
    sc_f.stop_all(timeout=1.0, include_process=False)
    check("scope='extension' stopped on include_process=False", not ext_h.alive)
    check("scope='process' survives include_process=False", proc_h.alive)
    sc_f.stop_all(timeout=1.0, include_process=True)
    check("scope='process' stopped on include_process=True", not proc_h.alive)

    # ── 6. ExtensionManager 生命周期集成 ──────────────────────
    tmp = tempfile.mkdtemp(prefix="fve_ext_threads_")
    user_dir = os.path.join(tmp, "user_ext")
    state_path = os.path.join(tmp, "extensions_state.json")
    data_dir = os.path.join(tmp, "ext_data")
    saved_env = {
        k: os.environ.get(k) for k in (
            "FVE_EXTENSIONS_DIR", "MGE_EXTENSIONS_DIR",
            "FVE_EXTENSIONS_STATE", "MGE_EXTENSIONS_STATE",
            "FVE_EXTENSIONS_DATA", "MGE_EXTENSIONS_DATA",
            "FVE_EXTENSIONS_BUNDLED",
        )
    }
    try:
        os.environ["FVE_EXTENSIONS_DIR"] = user_dir
        os.environ["MGE_EXTENSIONS_DIR"] = user_dir
        os.environ["FVE_EXTENSIONS_STATE"] = state_path
        os.environ["MGE_EXTENSIONS_STATE"] = state_path
        os.environ["FVE_EXTENSIONS_DATA"] = data_dir
        os.environ["MGE_EXTENSIONS_DATA"] = data_dir
        os.environ["FVE_EXTENSIONS_BUNDLED"] = "off"

        ext_root = os.path.join(user_dir, "ThreadDemo")
        _write(os.path.join(ext_root, "extension.json"), json.dumps({
            "id": "thread_demo",
            "name": "Thread Demo",
            "version": "0.1.0",
            "api_version": "1",
            "entry": "ext.py",
        }))
        _write(os.path.join(ext_root, "ext.py"), """\
from Application.Core.Extension.ExtensionBase import ExtensionBase

class ThreadDemoExt(ExtensionBase):
    id = "thread_demo"
    name = "Thread Demo"
    version = "0.1.0"

    def on_load(self, ctx):
        self.handle = ctx.threads.spawn_io("bg", lambda cancel, beat: self._loop(cancel, beat))

    def _loop(self, cancel, beat):
        while not cancel.is_set():
            beat()
            cancel.wait(0.02)

def create_extension():
    return ThreadDemoExt()
""")
        ExtensionManager.unload_all()
        ExtensionManager.scan()
        res_en = ExtensionManager.enable("thread_demo")
        check("ExtensionManager.enable('thread_demo') succeeds",
              bool(res_en.get("loaded")), str(res_en))
        time.sleep(0.05)
        reg_after_enable = {e["name"] for e in ThreadRegistry.snapshot()["registered"]}
        check("ctx.threads spawned thread visible in ThreadRegistry",
              "thread_demo:bg" in reg_after_enable, str(reg_after_enable))

        res_dis = ExtensionManager.disable("thread_demo")
        check("ExtensionManager.disable('thread_demo') succeeds",
              not bool(res_dis.get("loaded")), str(res_dis))
        reg_after_disable = {e["name"] for e in ThreadRegistry.snapshot()["registered"]}
        check("ctx.threads automatically cleaned up on disable",
              "thread_demo:bg" not in reg_after_disable, str(reg_after_disable))
    finally:
        ExtensionManager.unload_all()
        ExtensionThreadManager.reset_for_tests()
        ThreadRegistry.clear_orphans()
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)

    total = _RESULTS["pass"] + _RESULTS["fail"]
    status = "OK" if _RESULTS["fail"] == 0 else "FAIL"
    print()
    print(f"RESULT: {status} ({_RESULTS['pass']}/{total})")
    return 0 if _RESULTS["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
