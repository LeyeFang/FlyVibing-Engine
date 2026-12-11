"""Examples catalog + readable graph guard.

Covers:
  1. File ▸ Open Example catalog finds the built Examples project.
  2. Both example scenes load and pass offline static validation.
  3. MI uses one cue_n_way group with multi-entity arms.
  4. Alias + description coverage on example graphs.

TIER: core
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

_d = os.path.dirname(os.path.abspath(__file__))
while _d and not os.path.exists(os.path.join(_d, "_path_setup.py")):
    _d = os.path.dirname(_d)
if _d:
    sys.path.insert(0, _d)
    import _path_setup  # noqa: F401

ROOT = os.path.dirname(_d)
EXAMPLES = os.path.join(ROOT, "Examples")
MI_DIR = os.path.join(EXAMPLES, "MI")
REST_DIR = os.path.join(EXAMPLES, "RestingState")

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


def _graph(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["scene"]["node_graph"]


def main() -> int:
    print("Examples catalog")
    check("MI project exists", os.path.isfile(os.path.join(MI_DIR, "MI.myproj")))
    check("RestingState project exists",
          os.path.isfile(os.path.join(REST_DIR, "RestingState.myproj")))
    with open(os.path.join(MI_DIR, "MI.myproj"), encoding="utf-8") as fh:
        mi_project = json.load(fh)
    with open(os.path.join(REST_DIR, "RestingState.myproj"), encoding="utf-8") as fh:
        rest_project = json.load(fh)
    check("MI project metadata",
          mi_project.get("name") == "MI"
          and mi_project.get("startup_scene") == "scenes\\MI.scene", str(mi_project))
    check("RestingState project metadata",
          rest_project.get("name") == "RestingState"
          and rest_project.get("startup_scene") == "scenes\\RestingState.scene",
          str(rest_project))
    check("official projects carry provider metadata",
          mi_project.get("provider") == "@Official"
          and rest_project.get("provider") == "@Official")
    check("README index exists", os.path.isfile(os.path.join(EXAMPLES, "README.md")))

    from Application.Editor.UI.UIManager import UIManager
    catalog = dict(UIManager._example_projects())
    check("File menu lists MI",
          catalog.get("MI") == os.path.join(MI_DIR, "MI.myproj"), str(catalog))
    check("File menu lists RestingState",
          catalog.get("RestingState") == os.path.join(
              REST_DIR, "RestingState.myproj"), str(catalog))
    check("official MI provider signature",
          UIManager._example_provider(os.path.join(MI_DIR, "MI.myproj")) == "@Official")
    check("official RestingState provider signature",
          UIManager._example_provider(os.path.join(
              REST_DIR, "RestingState.myproj")) == "@Official")

    # 社区 Example 注入: 用户目录，不写仓库 Examples/
    with tempfile.TemporaryDirectory(prefix="mge_user_examples_") as user_root:
        community = os.path.join(user_root, "Community", "Community.myproj")
        os.makedirs(os.path.dirname(community))
        with open(community, "w", encoding="utf-8") as fh:
            json.dump({"name": "Community", "provider": "ACME"}, fh)
        no_provider = os.path.join(user_root, "NoProvider", "NoProvider.myproj")
        os.makedirs(os.path.dirname(no_provider))
        with open(no_provider, "w", encoding="utf-8") as fh:
            json.dump({"name": "NoProvider"}, fh)
        old = {k: os.environ.get(k) for k in ("FVE_EXAMPLES_DIR", "MGE_EXAMPLES_DIR")}
        os.environ["FVE_EXAMPLES_DIR"] = user_root
        try:
            user_catalog = dict(UIManager._example_projects())
            check("user example directory is scanned",
                  user_catalog.get("Community") == community, str(user_catalog))
            check("explicit provider is normalized",
                  UIManager._example_provider(community) == "@ACME")
            check("user example defaults to @Community",
                  UIManager._example_provider(no_provider) == "@Community")

            # ── 级联子菜单 + 叶节点防下钻 + vendor/空目录跳过 ──
            deep = os.path.join(user_root, "SSVEP", "Flicker", "SSVEP_40Hz", "SSVEP_40Hz.myproj")
            os.makedirs(os.path.join(os.path.dirname(deep), "scenes"))
            os.makedirs(os.path.join(os.path.dirname(deep), "Assets"))
            with open(deep, "w", encoding="utf-8") as fh:
                json.dump({"name": "SSVEP_40Hz"}, fh)
            # 工程内 Assets/scenes 即使含同名 .myproj 也不得再向下钻
            stray = os.path.join(os.path.dirname(deep), "scenes", "Stray.myproj")
            with open(stray, "w", encoding="utf-8") as fh:
                json.dump({"name": "Stray"}, fh)
            # 空目录 / vendor / output 均应跳过
            os.makedirs(os.path.join(user_root, "EmptyCategory"))
            venv_fake = os.path.join(user_root, ".venv-demo", "Bad", "Bad.myproj")
            os.makedirs(os.path.dirname(venv_fake))
            with open(venv_fake, "w", encoding="utf-8") as fh:
                json.dump({"name": "Bad"}, fh)
            dist_fake = os.path.join(user_root, "dist", "BadDist", "BadDist.myproj")
            os.makedirs(os.path.dirname(dist_fake))
            with open(dist_fake, "w", encoding="utf-8") as fh:
                json.dump({"name": "BadDist"}, fh)
            # 分类与示例同名（Category/Category/Category.myproj）不得被扁平吞掉
            same_cat = os.path.join(user_root, "MotorImagery", "MotorImagery", "MotorImagery.myproj")
            os.makedirs(os.path.dirname(same_cat))
            with open(same_cat, "w", encoding="utf-8") as fh:
                json.dump({"name": "MotorImagery"}, fh)

            tree = UIManager._example_menu_tree()
            top_menus = {n["label"]: n for n in tree if n.get("kind") == "menu"}
            top_projs = {n["label"]: n for n in tree if n.get("kind") == "project"}
            check("flat user project remains top-level leaf", "Community" in top_projs, str(list(top_projs)))
            check("nested SSVEP category forms submenu", "SSVEP" in top_menus, str(list(top_menus)))
            check("same-named nested category retains submenu",
                  "MotorImagery" in top_menus, str(list(top_menus)))
            check("empty/vendor/output dirs skipped",
                  "EmptyCategory" not in top_menus and ".venv-demo" not in top_menus
                  and "dist" not in top_menus, str(list(top_menus)))
            ssvep_sub = {n["label"]: n for n in (top_menus.get("SSVEP", {}).get("children") or [])}
            check("nested level-2 Flicker submenu present", "Flicker" in ssvep_sub, str(list(ssvep_sub)))
            flicker_leaf = {n["label"]: n for n in (ssvep_sub.get("Flicker", {}).get("children") or [])}
            check("level-3 SSVEP_40Hz leaf present",
                  (flicker_leaf.get("SSVEP_40Hz") or {}).get("path") == deep,
                  str(flicker_leaf))
            flat_catalog = dict(UIManager._example_projects())
            check("stray .myproj inside project/scenes blocked by leaf stop",
                  "Stray" not in flat_catalog and "SSVEP_40Hz" in flat_catalog,
                  str(list(flat_catalog)))

            # Headless ImGui smoke render of _draw_example_tree
            from imgui_bundle import imgui
            ctx = imgui.create_context()
            try:
                io = imgui.get_io()
                io.display_size = imgui.ImVec2(800, 600)
                io.backend_flags |= imgui.BackendFlags_.renderer_has_textures
                io.fonts.add_font_default()
                imgui.new_frame()
                if imgui.begin_main_menu_bar():
                    if imgui.begin_menu("File"):
                        UIManager._draw_example_tree(tree)
                        imgui.end_menu()
                    imgui.end_main_menu_bar()
                imgui.end_frame()
                check("headless ImGui _draw_example_tree renders cleanly", True)
            finally:
                imgui.destroy_context(ctx)
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    from flyvibing_node_editor.node_graph_validator import validate_static

    mi = _graph(os.path.join(MI_DIR, "scenes", "MI.scene"))
    resting = _graph(os.path.join(REST_DIR, "scenes", "RestingState.scene"))
    for label, graph in (("MI", mi), ("Resting", resting)):
        errors = validate_static(graph)
        check(f"{label} static validation clean", not errors, str(errors[:3]))

    mi_nodes = mi["nodes"]
    aliases = {nd.get("alias") for nd in mi_nodes.values() if nd.get("alias")}
    check("MI key aliases", {"start", "phase", "tt_cue", "next_trial"} <= aliases,
          str(sorted(aliases)))
    described = sum(1 for nd in mi_nodes.values() if nd.get("description"))
    check("MI description coverage >= 80%", described >= int(len(mi_nodes) * 0.8),
          f"{described}/{len(mi_nodes)}")
    spawn_templates = {nd.get("props", {}).get("template") for nd in mi_nodes.values()
                       if nd.get("node_type") == "EntitySpawn"}
    check("MI spawns every cue root",
          {"Cross", "LeftCue", "RightCue", "NullCue", "TaskCue"} <= spawn_templates,
          str(sorted(x for x in spawn_templates if x)))

    groups = mi.get("node_groups") or {}
    by_alias = {g.get("alias"): g for g in groups.values()}
    check("MI has four groups", len(groups) == 4, str(list(groups)))
    group = by_alias.get("class_cue") or next(iter(groups.values()))
    check("MI class group alias", group.get("alias") == "class_cue", str(group.get("alias")))
    check("MI task window group",
          (by_alias.get("task_cue") or {}).get("type") == "cue_window",
          str((by_alias.get("task_cue") or {}).get("type")))
    check("MI rest hide group",
          (by_alias.get("rest_cue") or {}).get("type") == "hide_group",
          str((by_alias.get("rest_cue") or {}).get("type")))
    trial = by_alias.get("trial") or {}
    check("MI outer container children",
          trial.get("children") == ["g1", "g2", "g3"], str(trial.get("children")))
    arms = (group.get("params") or {}).get("arms") or []
    check("MI 3 arms", [a.get("id") for a in arms] == ["left", "right", "rest"],
          str([a.get("id") for a in arms]))
    check("MI multi-entity arms", all(len(a.get("entities") or []) == 2 for a in arms),
          str(arms))

    from Application.Core.NodeGraph.group_geometry import GROUP_LAYOUT_VERSION

    def _check_group_visuals(label: str, graph: dict) -> None:
        nodes = graph["nodes"]
        groups = graph.get("node_groups") or {}
        described = [gid for gid, grp in groups.items() if grp.get("description")]
        check(f"{label} group descriptions", len(described) == len(groups),
              f"{len(described)}/{len(groups)}")
        missing_io: list[str] = []
        bad_io: list[str] = []
        bad_box: list[str] = []
        for gid, grp in groups.items():
            raw_io = grp.get("io_nodes") or {}
            start = nodes.get(str(raw_io.get("start"))) or {}
            end = nodes.get(str(raw_io.get("end"))) or {}
            if not start or not end:
                missing_io.append(gid)
            elif (start.get("node_type") != "GroupStart"
                  or end.get("node_type") != "GroupEnd"):
                bad_io.append(gid)
            box = grp.get("box") or {}
            if not (float(box.get("w") or 0) > 1 and float(box.get("h") or 0) > 1):
                bad_box.append(gid)
            if int(grp.get("layout_version") or 0) != GROUP_LAYOUT_VERSION:
                bad_box.append(gid)
        check(f"{label} groups have entry/exit nodes", not missing_io,
              str(missing_io))
        check(f"{label} entry/exit node types", not bad_io, str(bad_io))
        check(f"{label} groups have current boxes", not bad_box, str(bad_box))

    _check_group_visuals("MI", mi)
    _check_group_visuals("Resting", resting)

    rest_groups = resting.get("node_groups") or {}
    rest_alias = {grp.get("alias"): grp for grp in rest_groups.values()}
    check("Resting has four phase groups", len(rest_groups) == 4,
          str(list(rest_groups)))
    rb = rest_alias.get("resting_block") or {}
    check("Resting outer children",
          rb.get("children") == ["g2", "g3", "g4"], str(rb.get("children")))
    check("Resting child parents",
          all((rest_alias.get(a) or {}).get("parent") == "g1"
              for a in ("open_phase", "closed_phase", "cycle")),
          str({a: (rest_alias.get(a) or {}).get("parent")
               for a in ("open_phase", "closed_phase", "cycle")}))

    rest_aliases = {nd.get("alias") for nd in resting["nodes"].values()
                    if nd.get("alias")}
    check("Resting key aliases", {"start", "phase", "tt_open", "tt_closed"} <= rest_aliases,
          str(sorted(rest_aliases)))
    rest_desc = sum(1 for nd in resting["nodes"].values() if nd.get("description"))
    check("Resting description coverage >= 80%",
          rest_desc >= int(len(resting["nodes"]) * 0.8),
          f"{rest_desc}/{len(resting['nodes'])}")

    print(f"\nRESULT: {'OK' if not _failed else 'FAIL'} ({_passed}/{_passed + len(_failed)})")
    if _failed:
        print("failed: " + "; ".join(_failed))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
