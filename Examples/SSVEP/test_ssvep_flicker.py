r"""SSVEP 闪烁频率测试 — realtime uncapped（不设帧率上限）。

跑法（引擎仓根目录，使用引擎 venv）:
    .venv-py314t\Scripts\python.exe Examples/SSVEP/test_ssvep_flicker.py

测试内容:
  1. fake 60 fps 基线：9 Hz 会被量化到约 7.5 Hz（证明低帧率不可信）。
  2. realtime uncapped：wall-clock 自由运行，不设帧率上限，从可见性上升沿
     测周期，给出 Cue9Hz / Cue11Hz 的实测频率、周期与抖动。
  3. 断言 uncapped 实测频率接近 9/11 Hz，且明显优于 fake 60 fps。

依赖: `FlyVibing-User-And-Developer-Utils` 与引擎仓并列；可用
`FLYVIBING_UTILS_ROOT` 指向其他位置。
"""

from __future__ import annotations

import json
import os
import sys

_ENGINE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_UTILS_ROOT = os.environ.get("FLYVIBING_UTILS_ROOT") or os.path.join(
    os.path.dirname(_ENGINE_ROOT), "FlyVibing-User-And-Developer-Utils"
)
for _path in (os.path.join(_UTILS_ROOT, "packages", "node-editor", "src"), _ENGINE_ROOT):
    if _path not in sys.path:
        sys.path.insert(0, _path)
os.environ.setdefault("MGE_ROOT", _ENGINE_ROOT)

from flyvibing_node_editor.graph_sim import simulate  # noqa: E402

SCENE_PATH = os.path.join(_ENGINE_ROOT, "Examples", "SSVEP", "scenes", "SSVEP.scene")
SECONDS = 7.0  # 5 s 预等待 + 2 s 刺激
_RESULTS = {"pass": 0, "fail": 0}


def check(label: str, cond: bool, detail: str = "") -> None:
    tag = "PASS" if cond else "FAIL"
    _RESULTS["pass" if cond else "fail"] += 1
    suffix = f"  ({detail})" if detail and not cond else ""
    print(f"  [{tag}] {label}{suffix}")


def _by_name(result: dict, kind: str) -> dict:
    return {s["name"]: s for s in (result.get("signals") or {}).get(kind, [])}


def main() -> int:
    scene = json.load(open(SCENE_PATH, "r", encoding="utf-8"))
    common = {
        "seconds": SECONDS,
        "nodes": ["@flicker_9hz", "@flicker_11hz"],
        "watch_vars": ["vis9", "vis11"],
    }

    print("== SSVEP flicker timing ==")
    fake = simulate(scene, fps=60.0, **common)
    real = simulate(scene, mode="realtime", uncapped=True, **common)

    fake_vis = _by_name(fake, "visible")
    real_vis = _by_name(real, "visible")
    for name in ("Cue9Hz", "Cue11Hz"):
        if name not in fake_vis or name not in real_vis:
            print(f"  missing visible signal {name}: fake={sorted(fake_vis)} real={sorted(real_vis)}")
            return 1

    f9 = float(fake_vis["Cue9Hz"].get("measured_hz") or 0)
    f11 = float(fake_vis["Cue11Hz"].get("measured_hz") or 0)
    r9 = float(real_vis["Cue9Hz"].get("measured_hz") or 0)
    r11 = float(real_vis["Cue11Hz"].get("measured_hz") or 0)
    tb = real.get("timebase") or {}
    measured_fps = float((tb.get("measured") or {}).get("fps") or 0)

    print(
        f"  fake 60 fps : Cue9Hz {f9:.3f} Hz, Cue11Hz {f11:.3f} Hz "
        f"({fake['timebase'].get('frames')} frames)"
    )
    print(
        f"  uncapped    : Cue9Hz {r9:.3f} Hz (period {real_vis['Cue9Hz'].get('period_ms')} ms, "
        f"jitter {real_vis['Cue9Hz'].get('period_jitter_ms')} ms), "
        f"Cue11Hz {r11:.3f} Hz (period {real_vis['Cue11Hz'].get('period_ms')} ms, "
        f"jitter {real_vis['Cue11Hz'].get('period_jitter_ms')} ms)"
    )
    print(
        f"  iteration   : {measured_fps:.1f} fps, {tb.get('frames')} frames, "
        f"{tb.get('duration')} s"
    )

    check("uncapped realtime mode", tb.get("mode") == "realtime" and tb.get("uncapped") is True,
          json.dumps(tb, ensure_ascii=False)[:300])
    check("no frame-rate cap", measured_fps > 1000.0, f"{measured_fps:.1f} fps")
    check("9 Hz measured", abs(r9 - 9.0) <= 0.3, f"{r9:.3f} Hz")
    check("11 Hz measured", abs(r11 - 11.0) <= 0.3, f"{r11:.3f} Hz")
    check("9 Hz beats fake 60", abs(r9 - 9.0) < abs(f9 - 9.0), f"fake {f9:.3f}, real {r9:.3f}")
    check("11 Hz beats fake 60", abs(r11 - 11.0) < abs(f11 - 11.0), f"fake {f11:.3f}, real {r11:.3f}")
    check("9 Hz active duty", 0.35 <= float(real_vis["Cue9Hz"].get("duty_active") or 0) <= 0.65,
          str(real_vis["Cue9Hz"].get("duty_active")))
    check("11 Hz active duty", 0.35 <= float(real_vis["Cue11Hz"].get("duty_active") or 0) <= 0.65,
          str(real_vis["Cue11Hz"].get("duty_active")))
    check("9 Hz period jitter", float(real_vis["Cue9Hz"].get("period_jitter_ms") or 0) < 10.0,
          str(real_vis["Cue9Hz"].get("period_jitter_ms")))
    check("11 Hz period jitter", float(real_vis["Cue11Hz"].get("period_jitter_ms") or 0) < 10.0,
          str(real_vis["Cue11Hz"].get("period_jitter_ms")))

    total = _RESULTS["pass"] + _RESULTS["fail"]
    print(f"RESULT: {_RESULTS['pass']}/{total} passed, {_RESULTS['fail']} failed")
    return 0 if _RESULTS["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
