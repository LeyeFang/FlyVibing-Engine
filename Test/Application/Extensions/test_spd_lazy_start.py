"""On-demand SerialParallelDevice (spd-io) startup + conditional LPT reset (P0-F).

Verifies:
1. Pure core scene (`OnGameStart` -> `EntitySpawn`) -> `needs_io=False, needs_parallel=False`,
   `spd-io` is NOT started.
2. Serial-only scene (`SerialSend`) -> `needs_io=True, needs_parallel=False`,
   `start_io` is called with `reset_parallel=False` and LPT1/2/3 reset is NOT invoked.
3. Parallel scene (`ParallelSend` / `ParallelPulse` / `ParallelWrite`, plus nested macro group) ->
   `needs_io=True, needs_parallel=True`, `start_io` is called with `reset_parallel=True` and
   LPT1/2/3 (`0x3FF8`, `0x3FF0`, `0x3FE8`) reset IS invoked.
4. Escape hatch env vars `MGE_DEVICE_IO=off` and `FVE_DEVICE_IO=off` (plus `0` / `false`) ->
   `start_io("runtime")` returns `"disabled"` without starting `spd-io`.

TIER: core
"""

from __future__ import annotations

import os
import sys
import time
import types

_d = os.path.dirname(os.path.abspath(__file__))
while _d and not os.path.exists(os.path.join(_d, "_path_setup.py")):
    _d = os.path.dirname(_d)
if _d:
    sys.path.insert(0, _d)
    import _path_setup  # noqa: F401

_passed = 0
_failed: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    global _passed
    if cond:
        _passed += 1
        print(f"  [PASS] {label}")
    else:
        _failed.append(label)
        print(f"  [FAIL] {label}" + (f"  ({detail})" if detail else ""))


class _FakeParallelDriver:
    def __init__(self) -> None:
        self.writes: list[tuple[int, int]] = []

    def out8(self, addr: int, val: int) -> None:
        self.writes.append((int(addr), int(val)))


def _wait_for_writes(driver: _FakeParallelDriver, expected: int, timeout: float = 1.0) -> None:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if len(driver.writes) >= expected:
            return
        time.sleep(0.01)


def _make_canvas(*node_types: str):
    from Application.Core.NodeGraph.canvas import NodeCanvas
    from Application.Core.NodeGraph.data_model import NodeInstance

    canvas = NodeCanvas()
    for idx, ntype in enumerate(node_types, start=1):
        canvas._nodes[idx] = NodeInstance(
            id=idx,
            node_type=ntype,
            pos=(float(idx * 100), 0.0),
            props={},
            pin_ids={},
        )
    return canvas


def main() -> int:
    print("=" * 64)
    print("SerialParallelDevice lazy start & conditional LPT reset (P0-F)")
    print("=" * 64)

    from Application.Core.Extension import OptionalExtensions as Opt
    from Application.Core.Scene.Scene import Scene
    from Application.Runtime.GameRuntime import GameRuntime
    from Application.Functions import SerialParallelDevice as SPD

    # Ensure clean baseline
    SPD.stop_all()
    saved_env = {k: os.environ.get(k) for k in ("FVE_DEVICE_IO", "MGE_DEVICE_IO")}
    saved_pp = SPD._test_get_parallel_driver()
    saved_layers = list(GameRuntime._state()["layer_stack"])
    saved_scene_mgr = GameRuntime.scene
    saved_lease = GameRuntime._io_lease_acquired

    try:
        for k in ("FVE_DEVICE_IO", "MGE_DEVICE_IO"):
            os.environ.pop(k, None)

        # ── 1. Pure core scene (OnGameStart -> EntitySpawn) ───────
        core_canvas = _make_canvas("OnGameStart", "EntitySpawn")
        core_scene = Scene(name="PureCore", node_graph=core_canvas)
        needs_io, needs_parallel = Opt.scene_device_io_needs(core_scene)
        check("pure core Scene: needs_io=False, needs_parallel=False",
              (needs_io, needs_parallel) == (False, False),
              f"got {(needs_io, needs_parallel)}")

        core_dict = {
            "node_graph_data": {
                "nodes": {
                    "1": {"node_type": "OnGameStart", "props": {"type": "ParallelFakeProp"}},
                    "2": {"node_type": "EntitySpawn"},
                }
            }
        }
        check("pure core dict (ignoring node props): needs_io=False, needs_parallel=False",
              Opt.scene_device_io_needs(core_dict) == (False, False),
              f"got {Opt.scene_device_io_needs(core_dict)}")

        # GameRuntime._start_device_io_if_needed with pure core layer
        fake_layer = types.SimpleNamespace(_canvas=core_canvas, _scene=core_scene)
        GameRuntime._state()["layer_stack"] = [fake_layer]
        GameRuntime.scene = None
        res = GameRuntime._start_device_io_if_needed()
        check("pure core GameRuntime does NOT start spd-io",
              res is False and not SPD.is_running() and not GameRuntime._io_lease_acquired,
              f"res={res} running={SPD.is_running()} lease={GameRuntime._io_lease_acquired}")

        # ── 2. Serial-only scene (SerialSend) ─────────────────────
        serial_canvas = _make_canvas("OnGameStart", "SerialSend")
        serial_scene = Scene(name="SerialOnly", node_graph=serial_canvas)
        check("serial-only Scene: needs_io=True, needs_parallel=False",
              Opt.scene_device_io_needs(serial_scene) == (True, False),
              f"got {Opt.scene_device_io_needs(serial_scene)}")

        # Also check nested macro group containing SerialSend
        serial_macro_dict = {
            "node_graph": {
                "nodes": {"1": {"node_type": "OnGameStart"}},
                "node_groups": {
                    "g1": {"name": "SendCmd", "nodes": [{"type": "SerialSend"}]}
                },
            }
        }
        check("serial-only nested macro group: needs_io=True, needs_parallel=False",
              Opt.scene_device_io_needs(serial_macro_dict) == (True, False),
              f"got {Opt.scene_device_io_needs(serial_macro_dict)}")

        # Verify GameRuntime forwards reset_parallel=False AND LPT reset is NOT invoked
        fake_pp = _FakeParallelDriver()
        SPD._test_inject_parallel(fake_pp)
        calls: list[tuple[str, bool]] = []
        orig_start_io = Opt.start_io

        def _spy_start_io(owner: str = "runtime", *, reset_parallel: bool = True):
            calls.append((owner, reset_parallel))
            return orig_start_io(owner, reset_parallel=reset_parallel)

        Opt.start_io = _spy_start_io
        try:
            GameRuntime._state()["layer_stack"] = [
                types.SimpleNamespace(_canvas=serial_canvas, _scene=serial_scene)
            ]
            res = GameRuntime._start_device_io_if_needed()
            time.sleep(0.08)  # allow io_loop to drain anything queued
            check("serial-only GameRuntime calls start_io(reset_parallel=False)",
                  calls == [("runtime", False)] and res is True and SPD.is_running(),
                  f"calls={calls} res={res} running={SPD.is_running()}")
            check("serial-only startup does NOT invoke LPT reset",
                  len(fake_pp.writes) == 0,
                  f"writes={fake_pp.writes}")
            check("GameRuntime tracks acquired IO lease",
                  GameRuntime._io_lease_acquired is True)
        finally:
            Opt.start_io = orig_start_io
            SPD.stop_all()

        # ── 3. Parallel scene (ParallelPulse / ParallelWrite / ParallelSend) ──
        for ptype in ("ParallelSend", "ParallelPulse", "ParallelWrite"):
            p_dict = {"node_graph": {"nodes": [{"type": "OnGameStart"}, {"type": ptype}]}}
            check(f"parallel scene ({ptype}): needs_io=True, needs_parallel=True",
                  Opt.scene_device_io_needs(p_dict) == (True, True),
                  f"got {Opt.scene_device_io_needs(p_dict)}")

        # Nested macro group with ParallelWrite
        parallel_macro_canvas = _make_canvas("OnGameStart")
        parallel_macro_canvas.node_groups = {
            "m1": {"subgraph": {"nodes": {"9": {"node_type": "ParallelWrite"}}}}
        }
        check("parallel nested macro group: needs_io=True, needs_parallel=True",
              Opt.scene_device_io_needs(parallel_macro_canvas) == (True, True),
              f"got {Opt.scene_device_io_needs(parallel_macro_canvas)}")

        # Verify GameRuntime forwards reset_parallel=True AND LPT1/2/3 reset IS invoked
        fake_pp2 = _FakeParallelDriver()
        SPD._test_inject_parallel(fake_pp2)
        calls.clear()
        Opt.start_io = _spy_start_io
        try:
            parallel_canvas = _make_canvas("OnGameStart", "ParallelPulse")
            parallel_scene = Scene(name="ParallelTrigger", node_graph=parallel_canvas)
            GameRuntime._state()["layer_stack"] = [
                types.SimpleNamespace(_canvas=parallel_canvas, _scene=parallel_scene)
            ]
            res = GameRuntime._start_device_io_if_needed()
            _wait_for_writes(fake_pp2, 3, timeout=1.0)
            check("parallel GameRuntime calls start_io(reset_parallel=True)",
                  calls == [("runtime", True)] and res is True and SPD.is_running(),
                  f"calls={calls} res={res} running={SPD.is_running()}")
            expected_writes = [(0x3FF8, 0), (0x3FF0, 0), (0x3FE8, 0)]
            check("parallel startup resets LPT1/2/3 to 0",
                  fake_pp2.writes == expected_writes,
                  f"writes={fake_pp2.writes}")
        finally:
            Opt.start_io = orig_start_io
            SPD.stop_all()

        # ── 4. Escape hatch env vars (MGE_DEVICE_IO / FVE_DEVICE_IO) ──
        for env_key in ("MGE_DEVICE_IO", "FVE_DEVICE_IO"):
            for val in ("off", "OFF", "0", "false", "False"):
                os.environ.pop("FVE_DEVICE_IO", None)
                os.environ.pop("MGE_DEVICE_IO", None)
                os.environ[env_key] = val
                ret = Opt.start_io("runtime")
                check(f"{env_key}={val} returns 'disabled' without starting spd-io",
                      ret == "disabled" and not SPD.is_running(),
                      f"ret={ret!r} running={SPD.is_running()}")

        # FVE_DEVICE_IO=1 overrides MGE_DEVICE_IO=off
        os.environ["MGE_DEVICE_IO"] = "off"
        os.environ["FVE_DEVICE_IO"] = "1"
        ret = Opt.start_io("runtime", reset_parallel=False)
        check("FVE_DEVICE_IO=1 overrides MGE_DEVICE_IO=off",
              ret is True and SPD.is_running(),
              f"ret={ret!r} running={SPD.is_running()}")
        SPD.stop_all()

    finally:
        SPD.stop_all()
        SPD._test_inject_parallel(saved_pp)
        GameRuntime._state()["layer_stack"] = saved_layers
        GameRuntime.scene = saved_scene_mgr
        GameRuntime._io_lease_acquired = saved_lease
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    print("-" * 64)
    print(f"  {_passed} passed, {len(_failed)} failed")
    if _failed:
        for label in _failed:
            print(f"  FAILED: {label}")
        return 1
    print("  RESULT: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
