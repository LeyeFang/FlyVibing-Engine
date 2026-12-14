"""Extension incremental rescan tests — non-disruptive live discovery & LiveCommandServer op.

Covers:
  1. Adding a brand-new valid extension in user dir after initial scan -> rescan() finds it
     (added contains id) and it can immediately be enabled & loaded.
  2. Already-loaded extension remains loaded, enabled, and preserves its exact runtime instance
     across rescan() without disruption.
  3. Adding a broken extension manifest -> rescan() records it in broken (and added); fixing it
     on disk -> second rescan() updates it to loadable (updated contains id, removed from broken).
  4. Removing an unloaded extension directory -> rescan() removes it (removed contains id).
  5. Calling LiveCommandServer._op_extension_rescan({}) works cleanly and returns JSON-serializable
     receipt with expected schema.

TIER: core
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile

_d = os.path.dirname(os.path.abspath(__file__))
_ROOT = _d
while _ROOT and not os.path.exists(os.path.join(_ROOT, "_path_setup.py")):
    _ROOT = os.path.dirname(_ROOT)
if _ROOT:
    sys.path.insert(0, _ROOT)
    import _path_setup  # noqa: F401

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


def _make_ext_py(ext_id: str, tag: str) -> str:
    return (
        "from Application.Core.Extension.ExtensionBase import ExtensionBase\n\n"
        f"class Ext_{ext_id}(ExtensionBase):\n"
        f"    id = {ext_id!r}\n"
        f"    name = {ext_id!r}\n"
        "    version = '1.0.0'\n\n"
        "    def __init__(self):\n"
        f"        self.tag = {tag!r}\n\n"
        "    def on_load(self, ctx):\n"
        f"        ctx.ops.register('ping', lambda args: {{'id': {ext_id!r}, 'tag': self.tag}}, "
        f"summary='ping {ext_id}')\n\n"
        "def create_extension():\n"
        f"    return Ext_{ext_id}()\n"
    )


def main() -> int:
    _RESULTS["pass"] = 0
    _RESULTS["fail"] = 0

    print("=" * 60)
    print("Extension rescan — non-disruptive discovery / broken recovery / op")
    print("=" * 60)

    from Application.Editor.Extensions.ExtensionManager import ExtensionManager
    from Application.Editor.Services.LiveCommandServer import LiveCommandServer

    tmp = tempfile.mkdtemp(prefix="fve_ext_rescan_")
    user_dir = os.path.join(tmp, "extensions")
    state_path = os.path.join(tmp, "state.json")
    data_dir = os.path.join(tmp, "data")
    os.makedirs(user_dir, exist_ok=True)

    env_keys = (
        "FVE_EXTENSIONS_DIR", "MGE_EXTENSIONS_DIR",
        "FVE_EXTENSIONS_STATE", "MGE_EXTENSIONS_STATE",
        "FVE_EXTENSIONS_DATA", "MGE_EXTENSIONS_DATA",
        "FVE_EXTENSIONS_BUNDLED",
    )
    saved_env = {k: os.environ.get(k) for k in env_keys}

    os.environ["FVE_EXTENSIONS_DIR"] = user_dir
    os.environ["MGE_EXTENSIONS_DIR"] = user_dir
    os.environ["FVE_EXTENSIONS_STATE"] = state_path
    os.environ["MGE_EXTENSIONS_STATE"] = state_path
    os.environ["FVE_EXTENSIONS_DATA"] = data_dir
    os.environ["MGE_EXTENSIONS_DATA"] = data_dir
    os.environ["FVE_EXTENSIONS_BUNDLED"] = "off"

    ext_dirs: list[str] = []

    try:
        # ── Initial state: one loaded extension + one unloaded extension ──
        stay_dir = os.path.join(user_dir, "uext_stay")
        drop_dir = os.path.join(user_dir, "uext_drop")
        ext_dirs.extend([stay_dir, drop_dir])

        _write_json(os.path.join(stay_dir, "extension.json"), {
            "id": "uext_stay",
            "name": "Stay Loaded",
            "version": "1.0.0",
            "api_version": "1",
            "maturity": "skeleton",
            "entry": "extension.py:create_extension",
            "capabilities": ["ops"],
        })
        _write(os.path.join(stay_dir, "extension.py"), _make_ext_py("uext_stay", "stay_v1"))

        _write_json(os.path.join(drop_dir, "extension.json"), {
            "id": "uext_drop",
            "name": "Drop Me",
            "version": "1.0.0",
            "api_version": "1",
            "maturity": "skeleton",
            "entry": "extension.py:create_extension",
        })
        _write(os.path.join(drop_dir, "extension.py"), _make_ext_py("uext_drop", "drop_v1"))

        ExtensionManager.ensure_init(force=True)
        en = ExtensionManager.enable("uext_stay")
        check("initial extension uext_stay loaded", en.get("loaded") is True)
        stay_instance_before = ExtensionManager._instances.get("uext_stay")
        stay_info_before = ExtensionManager.get("uext_stay")
        check("uext_stay runtime instance recorded", stay_instance_before is not None)
        check("uext_drop initially discovered and unloaded",
              ExtensionManager.get("uext_drop") is not None
              and ExtensionManager.get("uext_drop").loaded is False)

        # ── 1. Brand-new valid extension added after initial scan ──
        print("── 1. add new valid extension -> rescan -> enable ──")
        new_dir = os.path.join(user_dir, "uext_fresh")
        ext_dirs.append(new_dir)
        _write_json(os.path.join(new_dir, "extension.json"), {
            "id": "uext_fresh",
            "name": "Fresh Extension",
            "version": "1.0.0",
            "api_version": "1",
            "maturity": "skeleton",
            "entry": "extension.py:create_extension",
            "capabilities": ["ops"],
        })
        _write(os.path.join(new_dir, "extension.py"), _make_ext_py("uext_fresh", "fresh_v1"))

        res1 = ExtensionManager.rescan()
        # Must be JSON-serializable
        json.dumps(res1)
        check("rescan reports uext_fresh in added", "uext_fresh" in res1["added"], str(res1["added"]))
        check("rescan updated/removed empty", res1["updated"] == [] and res1["removed"] == [], str(res1))
        check("rescan total matches extensions list",
              res1["total"] == len(res1["extensions"]) and res1["total"] >= 3, str(res1["total"]))
        fresh_summary = next((e for e in res1["extensions"] if e["id"] == "uext_fresh"), None)
        check("uext_fresh summary has expected fields",
              fresh_summary is not None
              and fresh_summary["status"] == "disabled"
              and fresh_summary["scope"] == "user"
              and fresh_summary["loaded"] is False
              and fresh_summary["enabled"] is False
              and fresh_summary["error"] == "",
              str(fresh_summary))

        # Immediately enable & verify op
        en_fresh = ExtensionManager.enable("uext_fresh")
        check("newly rescanned uext_fresh immediately enableable", en_fresh.get("loaded") is True, str(en_fresh))
        ops = LiveCommandServer.extension_ops_snapshot()
        check("uext_fresh op registered after enable", "ext.uext_fresh.ping" in ops, str(sorted(ops)))

        # ── 2. Already-loaded extension preserved untouched ──
        print("── 2. already-loaded extension untouched across rescan ──")
        # Even if manifest on disk is modified while loaded, rescan must not unload/overwrite it
        _write_json(os.path.join(stay_dir, "extension.json"), {
            "id": "uext_stay",
            "name": "Stay Loaded Edited",
            "version": "9.9.9",
            "api_version": "1",
            "maturity": "skeleton",
            "entry": "extension.py:create_extension",
            "capabilities": ["ops"],
        })
        res2 = ExtensionManager.rescan()
        check("loaded uext_stay not in added/updated/removed",
              "uext_stay" not in res2["added"]
              and "uext_stay" not in res2["updated"]
              and "uext_stay" not in res2["removed"],
              str(res2))
        check("loaded uext_stay preserves exact instance and info",
              ExtensionManager._instances.get("uext_stay") is stay_instance_before
              and ExtensionManager.get("uext_stay") is stay_info_before
              and ExtensionManager.get("uext_stay").loaded is True
              and ExtensionManager.get("uext_stay").enabled is True
              and "ext.uext_stay.ping" in LiveCommandServer.extension_ops_snapshot())

        # ── 3. Broken manifest -> recorded in broken -> fixed -> updated to loadable ──
        print("── 3. broken manifest isolation & fix recovery ──")
        bad_dir = os.path.join(user_dir, "uext_fixme")
        ext_dirs.append(bad_dir)
        _write_json(os.path.join(bad_dir, "extension.json"), {
            "id": "uext_fixme",
            "name": "Fix Me",
            "version": "1.0.0",
            "api_version": "99",
            "maturity": "skeleton",
            "entry": "extension.py:create_extension",
        })
        _write(os.path.join(bad_dir, "extension.py"), _make_ext_py("uext_fixme", "fixed_v1"))

        res3 = ExtensionManager.rescan()
        check("broken extension recorded in added & broken",
              "uext_fixme" in res3["added"] and "uext_fixme" in res3["broken"],
              str({"added": res3["added"], "broken": res3["broken"]}))
        bad_info = ExtensionManager.get("uext_fixme")
        check("broken extension status is broken and not loadable",
              bad_info is not None and bad_info.status() == "broken" and bad_info.loadable is False,
              str(bad_info))

        # Fix manifest on disk
        _write_json(os.path.join(bad_dir, "extension.json"), {
            "id": "uext_fixme",
            "name": "Fix Me",
            "version": "1.0.1",
            "api_version": "1",
            "maturity": "skeleton",
            "entry": "extension.py:create_extension",
            "capabilities": ["ops"],
        })
        res4 = ExtensionManager.rescan()
        check("fixed extension reported in updated and cleared from broken",
              "uext_fixme" in res4["updated"] and "uext_fixme" not in res4["broken"],
              str({"updated": res4["updated"], "broken": res4["broken"]}))
        fixed_info = ExtensionManager.get("uext_fixme")
        check("fixed extension is loadable and disabled",
              fixed_info is not None
              and fixed_info.loadable is True
              and fixed_info.status() == "disabled"
              and fixed_info.version == "1.0.1",
              str(fixed_info))
        en_fixed = ExtensionManager.enable("uext_fixme")
        check("fixed extension enables cleanly", en_fixed.get("loaded") is True, str(en_fixed))

        # ── 4. Removing an unloaded extension directory -> removed ──
        print("── 4. remove unloaded extension directory -> removed ──")
        shutil.rmtree(drop_dir)
        res5 = ExtensionManager.rescan()
        check("removed directory reported in removed",
              "uext_drop" in res5["removed"], str(res5["removed"]))
        check("removed extension no longer in registry",
              ExtensionManager.get("uext_drop") is None)

        # ── 5. LiveCommandServer._op_extension_rescan({}) ──
        print("── 5. LiveCommandServer extension.rescan op ──")
        LiveCommandServer._register_ops()
        check("extension.rescan registered in LiveCommandServer._ops",
              "extension.rescan" in LiveCommandServer._ops)
        op_res = LiveCommandServer._op_extension_rescan({})
        json.dumps(op_res)
        check("LiveCommandServer._op_extension_rescan({}) returns expected keys",
              set(op_res.keys()) == {"added", "updated", "removed", "broken", "total", "extensions"}
              and op_res["added"] == []
              and op_res["updated"] == []
              and op_res["removed"] == []
              and op_res["total"] == len(op_res["extensions"]),
              str(op_res))
        check("already-loaded extensions still loaded after op call",
              ExtensionManager._instances.get("uext_stay") is stay_instance_before
              and ExtensionManager.get("uext_fresh").loaded is True
              and ExtensionManager.get("uext_fixme").loaded is True)
    finally:
        try:
            ExtensionManager.unload_all()
        except Exception:
            pass
        LiveCommandServer._ext_ops.clear()
        LiveCommandServer._ext_ops_owner.clear()
        LiveCommandServer._ext_ops_summary.clear()
        ExtensionManager._infos = {}
        ExtensionManager._instances = {}
        ExtensionManager._doc_facades.clear()
        ExtensionManager._node_facades.clear()
        ExtensionManager._example_facades.clear()
        ExtensionManager._python_facades.clear()
        ExtensionManager._scanned = False
        for d in ext_dirs:
            while d in sys.path:
                sys.path.remove(d)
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


def test_extension_rescan() -> None:
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
