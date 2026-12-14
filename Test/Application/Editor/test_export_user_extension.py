"""Game export — user-directory extension support (FVE_EXTENSIONS_DIR / %APPDATA%).

Verifies that extensions installed in the user extensions directory (outside
`Application/Functions/`):
  1. Are resolved by `_resolve_export_extensions` and copied into
     `<exported>/Application/Functions/<ExtDirName>/` when referenced by scenes.
  2. Skip `.venv*`, `__pycache__`, `*.pyc` via `VendorDirs.is_copy_skip_dir`
     and prune edit-time subdirectories (`Test/`, `Doc/`, etc.).
  3. Can be loaded cleanly by `NodePackRegistry` directly from the exported bundle.
  4. Respect `"export": false` (excluded from export).
  5. Undergo `ExtensionRuntimeDeps` python dependency contract validation.
  6. Raise a clear `RuntimeError` on folder-name collision with a selected built-in extension.

TIER: core
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

_d = os.path.dirname(os.path.abspath(__file__))
while _d and not os.path.exists(os.path.join(_d, "_path_setup.py")):
    _d = os.path.dirname(_d)
if _d:
    sys.path.insert(0, _d)
    import _path_setup  # noqa: F401

ROOT = os.path.dirname(_d)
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


_DEMO_NODE_PACK = '''\
"""Demo user extension node pack for export testing."""


def _eval_ping(node, ctx):
    return {"pong": "ok"}


def register():
    return {
        "id": "uexp_demo",
        "owner": "uexp_demo",
        "name": "User Export Demo",
        "nodes": [
            {
                "type": "ext.uexp_demo.Ping",
                "label": "Demo Ping",
                "category": "Extension",
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                    {"name": "pong", "kind": "data", "direction": "output", "data_type": "string"},
                ],
                "evaluator": _eval_ping,
            }
        ],
    }
'''


def _write_json(path: str, payload: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)


def _create_user_extensions(user_root: str) -> dict[str, str]:
    # 1. Exportable user extension with node_pack.py + skip dirs + prune dirs
    demo_dir = os.path.join(user_root, "UexpDemo")
    _write_json(os.path.join(demo_dir, "extension.json"), {
        "id": "uexp_demo",
        "name": "User Export Demo",
        "version": "0.1.0",
        "nodes": {"types": ["ext.uexp_demo.Ping"]},
        "python": {"mode": "engine", "runtime": {"mode": "none"}},
    })
    with open(os.path.join(demo_dir, "node_pack.py"), "w", encoding="utf-8") as fh:
        fh.write(_DEMO_NODE_PACK)
    os.makedirs(os.path.join(demo_dir, ".venv_dummy", "Scripts"), exist_ok=True)
    with open(os.path.join(demo_dir, ".venv_dummy", "Scripts", "python.txt"), "w", encoding="utf-8") as fh:
        fh.write("dummy venv")
    os.makedirs(os.path.join(demo_dir, "__pycache__"), exist_ok=True)
    with open(os.path.join(demo_dir, "__pycache__", "node_pack.cpython-314.pyc"), "wb") as fh:
        fh.write(b"\x00\x00\x00\x00")
    os.makedirs(os.path.join(demo_dir, "Test"), exist_ok=True)
    with open(os.path.join(demo_dir, "Test", "test_dummy.py"), "w", encoding="utf-8") as fh:
        fh.write("assert True\n")

    # 2. Non-exportable user extension (export: false)
    no_export_dir = os.path.join(user_root, "UexpNoExport")
    _write_json(os.path.join(no_export_dir, "extension.json"), {
        "id": "uexp_no_export",
        "name": "User Export Blocked",
        "version": "0.1.0",
        "export": False,
        "nodes": {"types": ["ext.uexp_no_export.Secret"]},
        "python": {"mode": "engine", "runtime": {"mode": "none"}},
    })

    # 3. User extension missing python.runtime contract
    no_contract_dir = os.path.join(user_root, "UexpNoContract")
    _write_json(os.path.join(no_contract_dir, "extension.json"), {
        "id": "uexp_no_contract",
        "name": "Missing Runtime Contract",
        "version": "0.1.0",
        "nodes": {"types": ["ext.uexp_no_contract.Bad"]},
    })

    # 4. User extension whose folder name collides with built-in SerialParallelDevice
    collide_dir = os.path.join(user_root, "SerialParallelDevice")
    _write_json(os.path.join(collide_dir, "extension.json"), {
        "id": "uexp_collide",
        "name": "Colliding Folder Name",
        "version": "0.1.0",
        "nodes": {"types": ["ext.uexp_collide.Node"]},
        "python": {"mode": "engine", "runtime": {"mode": "none"}},
    })

    return {
        "demo": os.path.abspath(demo_dir),
        "no_export": os.path.abspath(no_export_dir),
        "no_contract": os.path.abspath(no_contract_dir),
        "collide": os.path.abspath(collide_dir),
    }


def _create_temp_project(proj_dir: str, node_types: list[str]) -> str:
    nodes = {}
    for idx, ntype in enumerate(node_types, start=1):
        nodes[str(idx)] = {
            "id": idx,
            "node_type": ntype,
            "pos": [100.0 * idx, 100.0],
            "props": {},
        }
    scene_path = os.path.join(proj_dir, "scenes", "Main.scene")
    _write_json(scene_path, {
        "version": "0.1.0",
        "scene": {
            "name": "Main",
            "entities": {},
            "node_graph": {
                "version": "0.1.0",
                "next_id": len(nodes) + 1,
                "nodes": nodes,
                "links": {},
            },
        },
    })
    proj_path = os.path.join(proj_dir, "UserExtDemo.myproj")
    _write_json(proj_path, {
        "version": "0.1.0",
        "name": "UserExtDemo",
        "startup_scene": "scenes/Main.scene",
        "scenes": ["scenes/Main.scene"],
        "resources": {
            "materials": [],
            "shaders": [],
            "textures": [],
            "meshes": [],
            "prefabs": [],
        },
    })
    return proj_path


def main() -> int:
    print("=" * 60)
    print("Game export — user-directory extension support")
    print("=" * 60)

    old_fve = os.environ.get("FVE_EXTENSIONS_DIR")
    old_mge = os.environ.get("MGE_EXTENSIONS_DIR")

    from Application.Core.Engine import Engine
    from Application.Core.NodeGraph.node_packs import NodePackRegistry
    from Application.Core.Scene.SceneManager import SceneManager
    from Application.Editor.ProjectManager import ProjectManager
    from Application.Resource.ResourceManager import ResourceManager

    try:
        with tempfile.TemporaryDirectory(prefix="fve_user_ext_export_") as tmp:
            user_root = os.path.join(tmp, "user_extensions")
            os.makedirs(user_root, exist_ok=True)
            os.environ["FVE_EXTENSIONS_DIR"] = user_root
            os.environ.pop("MGE_EXTENSIONS_DIR", None)

            ext_dirs = _create_user_extensions(user_root)

            # ── 1. Resolution of exportable user extension ──
            print("── 1. Resolution ──")
            kept, warnings, details = ProjectManager._resolve_export_extensions(
                ROOT, {"OnGameStart", "ext.uexp_demo.Ping"},
            )
            check("user extension directory is resolved",
                  kept == {ext_dirs["demo"]}, str(kept))
            check("user_extensions records uexp_demo",
                  details.get("user_extensions") == ["uexp_demo"],
                  str(details.get("user_extensions")))
            check("valid python.runtime produces no python_problems",
                  not details.get("python_problems"),
                  str(details.get("python_problems")))
            check("python contract is recorded for uexp_demo",
                  details.get("python", {}).get("uexp_demo", {}).get("mode") == "none",
                  str(details.get("python")))

            # ── 2. export:false on user extension ──
            print("── 2. export:false safeguard ──")
            kept_no, warn_no, details_no = ProjectManager._resolve_export_extensions(
                ROOT, {"OnGameStart", "ext.uexp_no_export.Secret"},
            )
            check("user extension with export:false is excluded",
                  kept_no == set(), str(kept_no))
            check("export:false emits clear warning",
                  any("uexp_no_export" in w and "export:false" in w for w in warn_no),
                  str(warn_no))

            # ── 3. ExtensionRuntimeDeps contract validation on user extension ──
            print("── 3. Dependency contract validation ──")
            _kept_bad, _warn_bad, details_bad = ProjectManager._resolve_export_extensions(
                ROOT, {"ext.uexp_no_contract.Bad"},
            )
            check("missing python.runtime contract triggers python_problems",
                  bool(details_bad.get("python_problems"))
                  and any("uexp_no_contract" in p for p in details_bad["python_problems"]),
                  str(details_bad.get("python_problems")))

            # ── 4. Folder-name collision detection ──
            print("── 4. Folder-name collision ──")
            collision_error = ""
            try:
                ProjectManager._resolve_export_extensions(
                    ROOT, {"SerialSend", "ext.uexp_collide.Node"},
                )
            except RuntimeError as exc:
                collision_error = str(exc)
            check("folder-name collision raises RuntimeError",
                  "collision" in collision_error.lower()
                  and "SerialParallelDevice" in collision_error,
                  collision_error)

            # ── 5. Full end-to-end project export with user extension ──
            print("── 5. End-to-end project export ──")
            ResourceManager.Init(Engine)
            import Application.Core.NodeGraph.canvas  # noqa: F401
            SceneManager.Init(Engine)
            from Application.Editor.EditorHost import EditorHost
            SceneManager.Init(EditorHost)
            EditorHost.scene = SceneManager._state_for("EditorHost")

            proj_dir = os.path.join(tmp, "project")
            dist_parent = os.path.join(tmp, "dist")
            os.makedirs(dist_parent, exist_ok=True)
            proj_path = _create_temp_project(
                proj_dir,
                ["OnGameStart", "ext.uexp_demo.Ping", "ext.uexp_no_export.Secret"],
            )
            ok = ProjectManager.open_project(proj_path)
            check("temp project opens cleanly", ok)

            summary = ProjectManager.export_project_bundle(dist_parent)
            check("export_project_bundle succeeds", summary is not None)

            out_dir = os.path.join(dist_parent, "UserExtDemo")
            exported_ext = os.path.join(out_dir, "Application", "Functions", "UexpDemo")
            exported_blocked = os.path.join(out_dir, "Application", "Functions", "UexpNoExport")

            check("user extension copied to <exported>/Application/Functions/UexpDemo",
                  os.path.isdir(exported_ext), exported_ext)
            check("extension.json copied",
                  os.path.isfile(os.path.join(exported_ext, "extension.json")))
            check("node_pack.py copied",
                  os.path.isfile(os.path.join(exported_ext, "node_pack.py")))
            check(".venv_dummy/ skipped",
                  not os.path.exists(os.path.join(exported_ext, ".venv_dummy")))
            check("__pycache__/ skipped",
                  not os.path.exists(os.path.join(exported_ext, "__pycache__")))
            check("edit-time Test/ dir pruned",
                  not os.path.exists(os.path.join(exported_ext, "Test")))
            check("export:false user extension NOT copied",
                  not os.path.exists(exported_blocked))

            manifest_path = os.path.join(out_dir, "export_manifest.json")
            with open(manifest_path, "r", encoding="utf-8") as fh:
                manifest = json.load(fh)
            req_dirs = manifest.get("extensions", {}).get("required_dirs", [])
            check("manifest required_dirs records Application/Functions/UexpDemo",
                  "Application/Functions/UexpDemo" in req_dirs, str(req_dirs))
            check("manifest user_extensions records uexp_demo",
                  "uexp_demo" in (manifest.get("extensions", {}).get("user_extensions") or []),
                  str(manifest.get("extensions")))

            # ── 6. NodePackRegistry loads the exported node pack from the bundle ──
            print("── 6. Load exported node pack ──")
            NodePackRegistry.unregister_owner("uexp_demo")
            check("ext.uexp_demo.Ping unregistered before bundle load",
                  not NodePackRegistry.is_registered("ext.uexp_demo.Ping"))
            loaded = NodePackRegistry.reload_pack_file(
                Path(exported_ext) / "node_pack.py",
                owner="uexp_demo",
            )
            check("NodePackRegistry loads exported node_pack.py",
                  "ext.uexp_demo.Ping" in (loaded.get("types") or []),
                  str(loaded))
            check("ext.uexp_demo.Ping is registered from exported bundle",
                  NodePackRegistry.is_registered("ext.uexp_demo.Ping"))
    finally:
        NodePackRegistry.unregister_owner("uexp_demo")
        if old_fve is None:
            os.environ.pop("FVE_EXTENSIONS_DIR", None)
        else:
            os.environ["FVE_EXTENSIONS_DIR"] = old_fve
        if old_mge is None:
            os.environ.pop("MGE_EXTENSIONS_DIR", None)
        else:
            os.environ["MGE_EXTENSIONS_DIR"] = old_mge

    print()
    print("=" * 60)
    total = _passed + len(_failed)
    print(f"Results: {_passed}/{total} passed, {len(_failed)} failed")
    print("ALL TESTS PASSED" if not _failed else "TESTS FAILED")
    return 0 if not _failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
