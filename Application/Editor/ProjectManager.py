"""
ProjectManager — 项目文件 (.myproj) 管理。

.project 文件格式 (JSON):
  {
    "version": "0.1.0",
    "name": "MyProject",
    "startup_scene": "scenes/main.scene",
    "resources": {
      "materials": ["materials/red.mat", "materials/blue.mat"],
      "shaders":   [],
      "textures":  [],
      "meshes":    []
    }
  }

职责:
  - 记录项目元数据（名称、启动场景）
  - 记录需要自动加载的资源文件路径列表
  - 打开项目时自动加载所有资源 → 再加载场景
"""

from __future__ import annotations
import json
import os
from typing import Optional

from Application.Core.Extension import ExtensionRuntimeDeps as RuntimeDeps
from Application.Core.FileSystem.VendorDirs import COPY_SKIP_DIR_NAMES, is_copy_skip_dir

# 导出游戏包时 Utils/User 下要跳过的目录（构建产物/临时文件 — 成品里只留运行时辅助）。
# 守卫: Test/Application/Editor/test_utils_layout.py::test_utils_export_selection
UTILS_EXPORT_SKIP_DIRS = {"dist", "tmp"}

# 编辑器本地状态（启用扩展、窗口布局、PIE 设置等）不能进入游戏层或安装包。
# 这些文件是 git-ignored、按机器生成的；导出后由运行时/编辑器首次启动自动重建。
# 相对 engine root 的路径；守卫: test_export_game_bundle / test_release_layout。
LOCAL_STATE_DIRS = ("Application/Editor/Config",)

# 导出时**按目录名跳过**的版本控制 / 虚拟环境 / 工具缓存目录。
#
# 为什么必须跳过（2026-11-11 范式侧 issue）: 本地扩展目录常是一个独立 git 仓库
# （`Application/Functions/<ext>/.git`），git 对象在 Windows 上是只读的 →
# `copytree` 复制时刷出数百条 `Permission denied`，真告警被淹没，而且目录处于
# "部分拷贝"状态无法判断成品完不完整。这些目录对成品毫无用处，跳过即可。
#
# 2026-11-17: 名字列表迁移到 `Core/FileSystem/VendorDirs`（单一来源）+ 前缀识别。
# 起因: 本地扩展把 `.venv-<ext>` 放进自己的源码目录后，本表只做精确匹配 →
# 219 MB / 5,434 个文件的虚拟环境被打进游戏层（`.venv` 命中、`.venv-<ext>` 不命中）。
#
# ★ 这里用 **COPY** 语义（`COPY_SKIP_DIR_NAMES`），不是扫描语义：`site-packages`
#   必须保留 —— `Resource/runtime/Lib/site-packages` 就是运行时依赖本身。曾经误用
#   扫描集，成品里 numpy 全丢（只剩 exe），见 `test_vendor_dirs` §2 的守卫。
EXPORT_SKIP_DIR_NAMES = COPY_SKIP_DIR_NAMES

# 导出时跳过的文件后缀（编译产物 — 会随运行时/解释器重建）。
EXPORT_SKIP_FILE_SUFFIXES = (".pyc", ".pyo")


def _looks_like_absolute_path(value) -> bool:
    """跨平台"看起来是绝对路径"（导出路径审计用）。"""
    from Application.Core.FileSystem.DataPaths import looks_absolute_path
    return looks_absolute_path(value)


class ProjectManager:
    """项目文件管理器 — 纯数据层，不依赖渲染/窗口。"""

    _instance: Optional['ProjectManager'] = None
    _project_path: str = ""           # .myproj 文件路径 (空 = 未保存)
    _project_name: str = ""           # 项目名 (独立于文件路径)
    _data: dict = {}
    _is_saved: bool = False           # ★ 是否已保存到磁盘
    _window_title_base: str = "FlyVibingEngine"
    _engine_root: str = ""            # ★ 引擎根目录 (懒加载)
    _last_missing_assets: list = []   # ★ 最近一次扫描到的缺失资产 (外改断链识别)
    # ★ 最近一次打开/加载后的资源引用审计（材质/网格 id 不在活表 → 点名告警）
    last_reference_audit: dict = {}

    # ════════════════════════════════════════════════════════════
    # 引擎根目录 & 内置资源判断
    # ════════════════════════════════════════════════════════════

    @classmethod
    def _get_engine_root(cls) -> str:
        """返回引擎根目录（懒加载）。
        
        ProjectManager.py 位于 Application/Editor/，
        引擎根目录为其上两级。
        """
        if not cls._engine_root:
            cls._engine_root = os.path.abspath(
                os.path.join(os.path.dirname(__file__), "..", "..")
            )
        return cls._engine_root

    @classmethod
    def _is_builtin_resource(cls, abs_path: str) -> bool:
        """判断一个绝对路径是否落在引擎内置 Resource 目录内。"""
        if not abs_path:
            return False
        engine_resource_dir = os.path.join(cls._get_engine_root(), "Resource")
        try:
            return os.path.commonpath([
                os.path.normpath(abs_path),
                os.path.normpath(engine_resource_dir),
            ]) == os.path.normpath(engine_resource_dir)
        except ValueError:
            return False  # 不同盘符

    # ════════════════════════════════════════════════════════════
    # 单例
    # ════════════════════════════════════════════════════════════

    @classmethod
    def get(cls) -> 'ProjectManager':
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ════════════════════════════════════════════════════════════
    # Project I/O
    # ════════════════════════════════════════════════════════════

    # ── 背景色（测试性配置，存工程文件；完整成品常用 skybox/内容填底）──
    DEFAULT_BACKGROUND_COLOR = (0.2, 0.2, 0.2)

    @classmethod
    def background_color(cls) -> tuple:
        """工程背景色 [r,g,b]（0-1，越界钳位；坏值回退默认）。"""
        try:
            v = cls._data.get("background_color") or list(cls.DEFAULT_BACKGROUND_COLOR)
            return tuple(max(0.0, min(1.0, float(v[i]))) for i in range(3))
        except Exception:  # noqa: BLE001
            return cls.DEFAULT_BACKGROUND_COLOR

    @classmethod
    def set_background_color(cls, r: float, g: float, b: float) -> None:
        """写工程背景色并立即应用到渲染器（PIE 与编辑器共用）。"""
        cls._data["background_color"] = [max(0.0, min(1.0, float(r))),
                                          max(0.0, min(1.0, float(g))),
                                          max(0.0, min(1.0, float(b)))]
        cls.apply_background_color()

    @classmethod
    def apply_background_color(cls) -> None:
        """把工程配色应用到渲染器清屏色（经 SetClearColorCommand 入队 — 主线程命令通道）。

        无法取渲染器时静默跳过 —— 无头/未初始化环境。
        """
        try:
            from Application.Editor.EditorHost import EditorHost
            from Application.Core.Renderer.RenderCommand import SetClearColorCommand
            r = EditorHost.get_editor_renderer()
            if r is not None and hasattr(r, "enqueue"):
                _cr, _cg, _cb = cls.background_color()
                r.enqueue(SetClearColorCommand(_cr, _cg, _cb, 1.0))
        except Exception:  # noqa: BLE001
            pass

    @classmethod
    def _path_within_project(cls, abs_path: str) -> bool:
        """路径是否位于当前工程目录内（工程数据自包含守卫 — 数据隔离）。

        用于: 保存时拒绝将外工程场景写入本工程; 加载时拒绝外工程场景条目。
        """
        if not cls._project_path or not abs_path:
            return False
        proj_dir = os.path.normcase(os.path.abspath(os.path.dirname(cls._project_path)))
        try:
            target = os.path.normcase(os.path.abspath(abs_path))
        except (OSError, ValueError):
            return False
        try:
            return os.path.commonpath([target, proj_dir]) == proj_dir
        except ValueError:  # 不同盘符
            return False

    @classmethod
    def _sync_data_roots(cls) -> None:
        """把工程根同步给 Engine 的路径服务（宏 `<ProjectRoot>` / `<OutputRoot>`）。

        为什么在编辑器侧做: 根是“当前工程”的属性，而 Engine 不知道工程的存在。
        不同步的话编辑器里 `<ProjectRoot>` 会退化成引擎根，同一个节点在
        编辑器 / PIE / 成品里会指向三个不同目录。
        """
        try:
            from Application.Editor.EditorHost import EditorHost
            if cls._project_path:
                proj_dir = os.path.dirname(os.path.abspath(cls._project_path))
                EditorHost.set_data_roots(
                    project_root=proj_dir,
                    output_root=os.path.join(proj_dir, "output"))
            else:
                # 未保存工程 → 清掉（clear 也会打戳，避免沿用上一个工程的根）
                EditorHost.clear_data_roots()
        except Exception as e:      # noqa: BLE001 — 根同步失败不阻断工程操作
            print(f"[Project] data roots skipped: {e!r}")

    @classmethod
    def create_new(cls, name: str = "Untitled") -> None:
        """创建新项目（仅内存，不写盘）。标记为未保存。

        同时重置编辑器视口到默认 3D 模式。
        """
        cls._project_path = ""
        cls._project_name = name
        cls._is_saved = False
        cls._data = {
            "version": "0.1.0",
            "name": name,
            "startup_scene": "",
            "background_color": [0.2, 0.2, 0.2],   # [r,g,b] 0-1; 测试性配置 (完整成品常用 skybox/内容填底)
            "scenes": [],
            "resources": {
                "materials": [],
                "shaders": [],
                "textures": [],
                "meshes": [],
                "prefabs": [],
            },
        }
        # ★ 新项目 → 重置视口为 3D
        try:
            from Application.Editor.UI.controllers.ViewportController import ViewportController
            ViewportController.switch_to_3d()
        except Exception:
            pass
        # ★ 新项目 → 清空旧场景 + 创建默认场景 + 重置节点编辑器画布
        try:
            from Application.Editor.EditorHost import EditorHost
            EditorHost._scenes.clear()
            EditorHost._active_scene = None
            # ★ 创建默认场景（放入 _scenes，后续 _ensure_default_scene 会同步 ECS 实体）
            EditorHost.create_scene("Default")
            from Application.Editor.UI.UIManager import UIManager
            panel = UIManager.find("Node Editor")
            if panel is not None:
                from Application.Core.NodeGraph.canvas import NodeCanvas
                panel._canvas = NodeCanvas()
                panel._canvas.create_default_nodes()
                panel._canvas_initialized = True
        except Exception as e:
            print(f"[Project] create_new cleanup failed: {e}")
        cls._sync_data_roots()
        print(f"[Project] Created (unsaved): {name}")

    @classmethod
    def open_project(cls, path: str) -> bool:
        """打开 .myproj 文件 → 自动加载所有资源。"""
        if not os.path.isfile(path):
            print(f"[Project] File not found: {path}")
            return False
        try:
            with open(path, "r", encoding="utf-8") as fh:
                cls._data = json.load(fh)
            cls._project_path = os.path.abspath(path)
            cls._project_name = cls._data.get("name", os.path.splitext(os.path.basename(path))[0])
            cls._is_saved = True
            cls._update_window_title()
            cls.apply_background_color()   # 工程背景色（测试性配置）→ 清屏色

            # ★ 清空旧项目的场景列表，避免跨项目累积
            from Application.Editor.EditorHost import EditorHost
            EditorHost._scenes.clear()
            EditorHost._active_scene = None

            print(f"[Project] Opened: {cls._project_name}  ({len(cls._get_all_resource_paths())} resources)")
            # ★ 自动加载所有资源 → 获取 ID 映射
            id_map = cls._load_all_resources()
            # ★ 加载所有 scene 文件到 _scenes 字典
            cls._load_all_scenes(id_map)
            # ★ 设置启动场景为活跃
            startup = cls._data.get("startup_scene", "")
            if startup:
                cls._activate_scene(startup)
            # ★ 缺失资产识别 (记录在案但磁盘缺失 → 集中报告, 不静默断链)
            cls._report_missing_assets("open")
            # ★ 引用审计 (2026-11-03): 材质/网格 id 是会话级自增的, 跨会话可能错位;
            #   这里在打开后立即点名告警，而不是等到“画出来是白的”反推
            cls.last_reference_audit = cls._audit_scene_references()
            # ★ 路径根：工程根/输出根（宏 `<ProjectRoot>` / `<OutputRoot>`）
            cls._sync_data_roots()
            return True
        except Exception as e:
            print(f"[Project] Failed to open: {e}")
            return False

    @classmethod
    def save_project(cls) -> bool:
        """保存到当前路径。自动先保存场景。未保存过则返回 False。"""
        if not cls._project_path:
            print("[Project] Save failed: no path (use Save As first)")
            return False
        cls._save_scene_if_needed()
        cls._save()
        cls._is_saved = True
        cls._update_window_title()
        print(f"[Project] Saved: {cls._project_path}")
        return True

    @classmethod
    def save_project_as(cls, path: str) -> bool:
        """另存为 → 更新路径并保存。自动先保存场景。"""
        if not path:
            return False
        if not path.endswith(".myproj"):
            path += ".myproj"
        # ★ 换根前先把存量相对路径固化为绝对路径 —
        #   相对路径的语义是"相对于当前 .myproj 目录", 换根后会指向错误位置
        cls._denormalize_paths_to_absolute()
        cls._project_path = os.path.abspath(path)
        cls._project_name = os.path.splitext(os.path.basename(path))[0]
        cls._data["name"] = cls._project_name
        # ★ 工程文件夹提交点 (2026-10-15): 凝固当前编辑器已加载内容 —
        #   工程目录外的场景重指入列; 资源拷入 <proj>/assets/<类别>/;
        #   记录改指新文件; id 表在随后的 _save 刷新为活 id
        try:
            summary = cls._consolidate_into_project_dir()
            print(f"[Project] Consolidate: scenes_repointed={summary.get('scenes', 0)} "
                  f"assets_copied={summary.get('assets', 0)}")
        except Exception as e:  # noqa: BLE001
            print(f"[Project] Consolidate failed: {e}")
        cls._save_scene_if_needed()
        cls._save()
        cls._is_saved = True
        cls._update_window_title()
        cls._sync_data_roots()      # 换根后 <ProjectRoot>/<OutputRoot> 必须跟着变
        print(f"[Project] Saved As: {cls._project_path}")
        return True

    @classmethod
    def get_project_path(cls) -> str:
        """返回当前 .myproj 绝对路径（未保存时为空串）。"""
        return cls._project_path

    # ════════════════════════════════════════════════════════════
    # 自包含导出 (Export Project Bundle)
    # ════════════════════════════════════════════════════════════

    @staticmethod
    def _sanitize_name(name: str, fallback: str = "Untitled") -> str:
        """文件名/目录名安全化（保留中英文与常见符号，替换路径分隔符等）。"""
        safe = "".join(
            c if (c.isalnum() or c in "._- ") else "_" for c in (name or "")
        ).strip()
        return safe or fallback

    @staticmethod
    def _unique_name(name: str, used: set) -> str:
        """批内同名去重: a.mat → a.mat, a_2.mat, ..."""
        if name not in used:
            used.add(name)
            return name
        stem, ext = os.path.splitext(name)
        i = 2
        while f"{stem}_{i}{ext}" in used:
            i += 1
        unique = f"{stem}_{i}{ext}"
        used.add(unique)
        return unique

    @classmethod
    def export_project_bundle(cls, target_parent_dir: str, include_player: bool = True) -> dict | None:
        """导出自包含工程包 — 项目文件 + 全部场景 + 用户资源，路径全部相对化。

        include_player=True（默认, File ▸ Export 使用）时额外附游戏层:
          game.json + Application/ 引擎副本 + Resource/ 内置资源
          + runtime/ 预装 Python 环境 + wheelhouse/ 离线重建材料 + run_game.cmd 启动器
          → 双击即玩（详见 Doc/Dev/runtime_packaging_protocol.md）。

        输出结构::

            <target_parent>/<ProjectName>/
                <ProjectName>.myproj        # scenes/resources/startup 全部相对路径
                scenes/<Name>.scene          # 全部场景（活跃场景先同步，节点图随场景）
                assets/<category>/<file>     # materials / prefabs / ...（builtin:// 不复制）
                export_manifest.json         # 导出清单（来源 / 时间 / 文件 / 告警）

        行为约定:
          - 不修改当前工程的任何状态与磁盘文件（纯快照）
          - 未保存过的工程不可导出（先 Save Project As）
          - 目标目录已存在且非空时：仅当它是本工具的旧导出（含 manifest）才允许覆盖，
            否则拒绝，防止误写用户目录；不会写入当前工程目录本身
          - 工程目录外的资源会被复制进导出包 → 导出物可整体拷贝/迁移

        Returns: 摘要 dict {dir, project, scenes, assets, bytes, warnings} | None
        """
        import copy as _copy
        import shutil as _shutil
        from datetime import datetime as _dt

        from Application.Editor.EditorHost import EditorHost

        if not cls._project_path:
            print("[Export] Project is not saved yet — use File -> Save Project As... first")
            return None
        if not target_parent_dir or not os.path.isdir(target_parent_dir):
            print(f"[Export] Parent folder not found: {target_parent_dir}")
            return None

        # ★ 只做内存同步（最新编辑 → Scene / 节点图），不写盘
        cls._save_scene_if_needed()

        name = cls.get_project_name()
        safe = cls._sanitize_name(name)
        out_dir = os.path.abspath(os.path.join(target_parent_dir, safe))
        cur_dir = os.path.dirname(os.path.abspath(cls._project_path))
        if os.path.normcase(out_dir) == os.path.normcase(cur_dir):
            print("[Export] Target equals the current project folder — choose another location")
            return None

        manifest_path = os.path.join(out_dir, "export_manifest.json")
        if os.path.isdir(out_dir) and os.listdir(out_dir) and not os.path.isfile(manifest_path):
            print(f"[Export] Target folder is not empty (not a previous export): {out_dir}")
            return None

        # ★ 覆盖行为: 目标是旧导出（manifest 有效）→ 干净重建，
        #    防止上次导出的残留（改名场景 / 旧轮子 / 旧引擎文件）混入新包。
        #    例外: 保留 output/（实验数据）不动。
        if os.path.isdir(out_dir) and os.path.isfile(manifest_path):
            for entry in os.listdir(out_dir):
                if entry == "output":
                    print("[Export]   preserving output/ (experiment data)")
                    continue
                p = os.path.join(out_dir, entry)
                try:
                    if os.path.isdir(p):
                        _shutil.rmtree(p)
                    else:
                        os.remove(p)
                except OSError as e:
                    print(f"[Export]   WARNING: stale cleanup failed: {p} ({e})")

        os.makedirs(out_dir, exist_ok=True)
        # 先写占位清单：作为覆盖保护标记，同时保证中断后重试不被拒绝
        cls._write_json(manifest_path, {
            "type": "project_bundle",
            "version": "0.1.0",
            "name": name,
            "status": "in_progress",
            "created_iso": _dt.now().isoformat(timespec="seconds"),
        })

        warnings: list[str] = []
        files: list[str] = []
        total_bytes = 0
        engine_root = cls._get_engine_root()

        # ── 0. 第三方许可声明（随导出包根目录分发） ──
        notices_src = os.path.join(engine_root, "THIRD_PARTY_NOTICES.md")
        if os.path.isfile(notices_src):
            notices_dst = os.path.join(out_dir, "THIRD_PARTY_NOTICES.md")
            _shutil.copy2(notices_src, notices_dst)
            files.append("THIRD_PARTY_NOTICES.md")
            total_bytes += os.path.getsize(notices_dst)

        # ── 1. 场景 ──
        scenes_rel: list[str] = []
        scene_keys: list[tuple[str, str]] = []   # (源 scene._file_path 键, 导出相对路径)
        used_scene_names: set = set()
        for sname, scene_obj in EditorHost._scenes.items():
            fname = cls._unique_name(cls._sanitize_name(sname) + ".scene", used_scene_names)
            dst = os.path.join(out_dir, "scenes", fname)
            try:
                scene_obj.save_to_file(dst)
            except Exception as e:
                warnings.append(f"scene '{sname}' save failed: {e}")
                continue
            rel = f"scenes/{fname}"
            scenes_rel.append(rel)
            files.append(rel)
            total_bytes += os.path.getsize(dst) if os.path.isfile(dst) else 0
            src = getattr(scene_obj, "_file_path", "") or ""
            scene_keys.append((cls._path_key(src), rel))

        # ── 2. 资源（全部类别；builtin:// 保留不复制） ──
        res_out: dict[str, list] = {}
        res = cls._data.get("resources", {})
        id_keys = {"materials": "material_id", "prefabs": "prefab_id"}
        # ★ 导出对齐不变量 (2026-10-16): 场景从内存态写出 → 引用是"当前会话活 id";
        #   资源记录 id 必须同步取活 id, 否则导出包下次加载时 id_map 重映射落空
        #   (典型触发: 会话中已加载过其他工程 → 活 id 空间漂移, 记录停在旧值。
        #    注意: 进程内重复打开同一工程会让同一文件存在多条注册, 因此
        #    "活 id" 以场景实际引用的 id 为准, 未被引用时才回退最近注册。)
        from Application.Resource.ResourceManager import ResourceManager
        live_ids: dict[str, dict[str, int]] = {"materials": {}, "prefabs": {}}
        for _scene in EditorHost._scenes.values():
            for _ed in _scene.entities.values():
                _mr = _ed.components.get("MeshRenderer") if hasattr(_ed, "components") else None
                if _mr is None:
                    continue
                _rid = _mr.get("material_id") if isinstance(_mr, dict) \
                    else getattr(_mr, "material_id", None)
                if not isinstance(_rid, int):
                    continue
                _m = ResourceManager.GetMaterial(_rid)
                _fp = (getattr(_m, "_file_path", "") or "") if _m is not None else ""
                if _fp:
                    live_ids["materials"][cls._path_key(_fp)] = _rid
        for _mid, _mat in ResourceManager.loaded_material.items():
            _fp = getattr(_mat, "_file_path", "") or ""
            if _fp:
                live_ids["materials"].setdefault(cls._path_key(_fp), int(_mid))
        for _pid, _pdata in ResourceManager.loaded_prefab.items():
            _fp = _pdata.get("path", "") if isinstance(_pdata, dict) else ""
            if _fp:
                live_ids["prefabs"][cls._path_key(_fp)] = int(_pid)  # 最近注册优先
        copied = 0
        for category in ("materials", "shaders", "textures", "meshes", "prefabs"):
            res_out[category] = []
            used_asset_names: set = set()
            for entry in res.get(category, []):
                rel_path, rid = cls._parse_resource_entry(entry)
                if not rel_path:
                    continue
                item: dict = {"path": rel_path}
                id_key = id_keys.get(category)
                if id_key and rid is not None:
                    item[id_key] = rid
                if rel_path.startswith("builtin://"):
                    res_out[category].append(item)
                    continue
                abs_path = cls._resolve_path(rel_path)
                if not (abs_path and os.path.isfile(abs_path)):
                    warnings.append(f"{category}: file missing, dropped from bundle: {rel_path}")
                    continue
                fname = cls._unique_name(os.path.basename(abs_path), used_asset_names)
                dst_rel = f"assets/{category}/{fname}"
                dst = os.path.join(out_dir, dst_rel)
                try:
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    _shutil.copy2(abs_path, dst)
                except OSError as e:
                    warnings.append(f"{category}: copy failed ({e}): {abs_path}")
                    continue
                item["path"] = dst_rel
                # ★ 活 id 对齐: 场景引用 = 活 id ⇒ 记录 id 也取活 id (找不到时保留原值)
                if id_key:
                    _live = live_ids[category].get(cls._path_key(abs_path))
                    if _live is not None:
                        item[id_key] = _live
                res_out[category].append(item)
                files.append(dst_rel)
                total_bytes += os.path.getsize(dst)
                copied += 1

        # ── 3. 启动场景映射（按真实文件路径 → 导出相对路径） ──
        startup = cls._data.get("startup_scene", "")
        startup_key = cls._path_key(cls._resolve_path(startup)) if startup else ""
        startup_rel = ""
        for src_key, rel in scene_keys:
            if startup_key and src_key and src_key == startup_key:
                startup_rel = rel
                break
        if not startup_rel and scenes_rel:
            startup_rel = scenes_rel[0]
            if startup:
                warnings.append(
                    f"startup scene '{startup}' not found among project scenes → using '{startup_rel}'"
                )

        # ── 4. 项目文件（路径重写副本，不改动当前工程数据） ──
        data = _copy.deepcopy(cls._data)
        data["name"] = name
        data["scenes"] = scenes_rel
        data["startup_scene"] = startup_rel
        data.setdefault("resources", {})
        for category, items in res_out.items():
            data["resources"][category] = items
        proj_file = f"{safe}.myproj"
        cls._write_json(os.path.join(out_dir, proj_file), data)
        total_bytes += os.path.getsize(os.path.join(out_dir, proj_file))

        # ── 5. 游戏层（include_player）: 清单 + 冻结引擎 + Python 环境 + 启动器 ──
        game_info: dict | None = None
        export_excluded: set[str] = set()
        # ★ 复制失败与可移植性审计分开收 —— 前者是导出器自己的错，
        #   后者是"你刚把开发机路径打进成品了"，两者都不该沉默。
        copy_errors: list[str] = []
        path_audit: list[dict] = []
        ext_details: dict = {"mode": "project_only", "scene_node_types": [],
                             "required_dirs": [], "non_mainline": [],
                             "local_only": [], "redistributable": True,
                             "deploy": {}, "unresolved_types": []}
        if include_player:
            # 5a. game.json（播放器清单）
            cls._write_json(os.path.join(out_dir, "game.json"), {
                "format": "mge.game/1",
                "title": name,
                "project": proj_file,
                "startup_scene": startup_rel,
                "background_color": list(data.get("background_color", [0.2, 0.2, 0.2])),
                # mode=auto → 由场景 game_type 决定 (overlay → 无边框全屏, 其余 → 窗口化);
                # width/height 仅窗口化生效 (PlayerBootstrap.apply_start_preferences)
                "window": {"mode": "auto", "width": 1280, "height": 720},
                "output_dir": "output",
                "engine": {
                    "version": data.get("version", ""),
                    "exported_iso": _dt.now().isoformat(timespec="seconds"),
                },
            })

            # 5b. 冻结引擎副本（Resource 不含 wheels/ 与 runtime/ — 另放顶层）
            # 游戏层按需带扩展：只收场景实际用到的 node pack；export:false 仍排除。
            # 安装包不复用该规则（mainline allowlist，版权边界更严格）。
            scene_types = cls._scene_node_types(out_dir, scenes_rel)
            required_ext_dirs, ext_warnings, ext_details = cls._resolve_export_extensions(
                engine_root, scene_types
            )
            warnings.extend(ext_warnings)
            # ★ 依赖契约是**强制**的：非法/缺失 → 在写任何大文件之前失败。
            #   见 Application/Core/Extension/ExtensionRuntimeDeps.py 的模块文档。
            python_problems = list(ext_details.get("python_problems") or ())
            if python_problems:
                for line in python_problems:
                    print(f"[Export] ERROR: {line}")
                raise RuntimeError(
                    "extension python dependency contract invalid — "
                    f"{len(python_problems)} issue(s); see the lines above or run "
                    f"`Utils/Dev/check_extension_python.py --all`"
                )
            export_excluded = (cls._export_excluded_paths(engine_root, required_ext_dirs)
                               | cls._local_state_paths(engine_root))
            ext_details = dict(ext_details)
            ext_details["required_dirs"] = sorted(
                "Application/Functions/" + cls._export_ext_target_rel(p, engine_root).replace("\\", "/")
                for p in required_ext_dirs
            )
            app_files, app_bytes = cls._copy_tree_for_export(
                os.path.join(engine_root, "Application"),
                os.path.join(out_dir, "Application"), warnings,
                exclude_paths=export_excluded, errors=copy_errors,
            )
            ext_files, ext_bytes = cls._copy_external_extensions(
                out_dir, engine_root, required_ext_dirs, warnings, errors=copy_errors,
            )
            app_files += ext_files
            app_bytes += ext_bytes
            # 5b-1. 扩展目录瘦身: 文档/测试/示例/wheels 与成品无关（2026-11-14）
            pruned = cls._prune_extension_dirs(out_dir, engine_root, required_ext_dirs)
            if pruned:
                ext_details = dict(ext_details)
                ext_details["pruned_subdirs"] = pruned
                print(f"[Export]   extension dirs pruned: {len(pruned)} subdir(s) "
                      f"({', '.join(sorted({p.split(':')[-1] for p in pruned}))})")
            res_files, res_bytes = cls._copy_tree_for_export(
                os.path.join(engine_root, "Resource"),
                os.path.join(out_dir, "Resource"), warnings,
                exclude_dirs={"wheels", "runtime"}, errors=copy_errors,
            )

            # 5b-3. 可移植性审计: 成品里写死的绝对路径（换机器就断）
            #   扩展把开发机路径写进 prop 是最容易漏的一类（范式侧 issue P3）。
            path_audit = cls._scan_absolute_props(out_dir, scenes_rel)
            for hit in path_audit:
                warnings.append(
                    f"scene '{hit['scene']}' node {hit['node']}<{hit['type']}>.{hit['prop']} "
                    f"is an absolute path ({hit['value']}) — this build will write to a "
                    f"machine-specific location; prefer empty (output/) or a relative path"
                )

            # 5b-2. Utils 工具（仅 User 层 — Dev/ExtDev 工具链不进游戏包）
            utils_files, utils_bytes = cls._copy_tree_for_export(
                os.path.join(engine_root, "Utils", "User"),
                os.path.join(out_dir, "Utils", "User"), warnings,
                exclude_dirs=UTILS_EXPORT_SKIP_DIRS,
            )
            _utils_init = os.path.join(engine_root, "Utils", "__init__.py")
            if os.path.isfile(_utils_init):
                _dst_init = os.path.join(out_dir, "Utils", "__init__.py")
                os.makedirs(os.path.dirname(_dst_init), exist_ok=True)
                _shutil.copy2(_utils_init, _dst_init)
                utils_files += 1

            # 5c. Python 运行时镜像（预装环境, 双轨制主轨）
            runtime_info = {"included": False, "files": 0, "bytes": 0}
            runtime_src = os.path.join(engine_root, "Resource", "runtime")
            if os.path.isdir(runtime_src):
                rf, rb = cls._copy_tree_for_export(
                    runtime_src, os.path.join(out_dir, "runtime"), warnings)
                runtime_info = {"included": True, "files": rf, "bytes": rb}
            else:
                warnings.append(
                    "runtime image missing (Resource/runtime) — run "
                    "Utils/Dev/prepare_runtime.py first; exported game "
                    "will not be standalone"
                )

            # 5c-2. 离线校验后端（节点图校验单一实现）随包分发 —
            #       PlayerEntry --dry-run / 成品自检需要它；纯 Python、零第三方依赖。
            validator_files = 0
            if runtime_info["included"]:
                pkg_src = cls._locate_python_package("flyvibing_node_editor")
                if pkg_src:
                    validator_files, _vb = cls._copy_tree_for_export(
                        pkg_src,
                        os.path.join(out_dir, "runtime", "Lib", "site-packages",
                                     "flyvibing_node_editor"),
                        warnings,
                    )
                else:
                    warnings.append(
                        "离线校验后端 flyvibing-node-editor 未安装 — 成品包 "
                        "--dry-run 将不可用（pip install -e <tools>/packages/node-editor）"
                    )

            # 5d. wheelhouse（离线重建材料, 双轨制备轨）
            wh_files, wh_bytes = 0, 0
            wheels_src = os.path.join(engine_root, "Resource", "wheels")
            if os.path.isdir(wheels_src):
                wh_files, wh_bytes = cls._copy_tree_for_export(
                    wheels_src, os.path.join(out_dir, "wheelhouse"), warnings)
            # 5d. 扩展依赖分发（manifest `python.runtime` 契约 → 产物）
            #     engine: 包装进 runtime/Lib/site-packages（节点进程内 import）
            #     bundle: 整个环境拷进 extensions/<id>/env（只给子进程）
            #     见 Application/Core/Extension/ExtensionRuntimeDeps.py
            ext_src_dirs: dict[str, str] = {}
            for _ext_dir in sorted(required_ext_dirs):
                _ext_id = os.path.basename(_ext_dir)
                _mf = os.path.join(_ext_dir, "extension.json")
                try:
                    with open(_mf, "r", encoding="utf-8") as _fh:
                        _mdata = json.load(_fh)
                    if isinstance(_mdata, dict) and _mdata.get("id"):
                        _ext_id = str(_mdata["id"])
                except (OSError, ValueError):
                    pass
                ext_src_dirs[_ext_id] = _ext_dir
            python_info = cls._distribute_extension_python(
                out_dir, engine_root, ext_details.get("python") or {},
                runtime_included=bool(runtime_info["included"]),
                warnings=warnings,
                ext_dirs=ext_src_dirs,
            )
            for ext_id, item in python_info.get("extensions", {}).items():
                for failure in item.get("failed") or ():
                    warnings.append(
                        f"extension '{ext_id}' dependency not installed: "
                        f"{failure.get('requirement')} ({failure.get('reason') or failure.get('detail')})"
                    )

            # 5e. 启动器（ASCII only — 避免代码页问题）
            launcher = "\r\n".join([
                "@echo off",
                "setlocal",
                'cd /d "%~dp0"',
                'set "PYTHONNOUSERSITE=1"',
                'set "PYTHONDONTWRITEBYTECODE=1"',
                'set "PYTHON_GIL=0"',
                'set "PYEXE=runtime\\python3.14t.exe"',
                'if not exist "%PYEXE%" set "PYEXE=runtime\\python.exe"',
                'if not exist "%PYEXE%" (',
                "    echo [ERROR] runtime interpreter missing - re-export after preparing the runtime image",
                "    pause",
                "    exit /b 1",
                ")",
                '"%PYEXE%" -Xgil=0 "Application\\PlayerEntry.py" "game.json" %*',
                "if errorlevel 1 pause",
                "endlocal",
            ]) + "\r\n"
            with open(os.path.join(out_dir, "run_game.cmd"), "w",
                      encoding="ascii", newline="") as fh:
                fh.write(launcher)

            game_info = {
                "game_json": "game.json",
                "launcher": "run_game.cmd",
                "runtime": runtime_info,
                "extension_python": python_info,
                "application_files": app_files,
                "resource_files": res_files,
                "utils_files": utils_files,
                "validator_files": validator_files,
                "wheelhouse_files": wh_files,
                "engine_bytes": app_bytes + res_bytes + utils_bytes,
                "wheelhouse_bytes": wh_bytes,
            }
            print(
                f"[Export]   game layer: App {app_files}f / Resource {res_files}f / "
                f"Utils {utils_files}f / validator {validator_files}f / "
                f"runtime {'yes' if runtime_info['included'] else 'MISSING'} / "
                f"wheelhouse {wh_files}f"
            )
            if python_info.get("extensions"):
                print(f"[Export]   extension python: {python_info.get('summary', '')}")

        # ── 6. 清单（覆盖占位版本） ──
        cls._write_json(manifest_path, {
            "type": "project_bundle",
            "version": "0.1.0",
            "name": name,
            "created_iso": _dt.now().isoformat(timespec="seconds"),
            "source_project": cls._project_path,
            "engine_root": cls._get_engine_root(),
            "project_file": proj_file,
            "scenes": scenes_rel,
            "assets_copied": copied,
            "files": ["export_manifest.json", proj_file] + files,
            "export_excluded": [os.path.relpath(p, engine_root).replace("\\", "/")
                                 for p in sorted(export_excluded)],
            "extensions": ext_details,
            # 逐文件复制失败（非空 = 成品可能不完整，不能当成功交付）
            "copy_errors": copy_errors[:50],
            "copy_error_count": len(copy_errors),
            # 场景里写死的绝对路径（跨机器不可移植）
            "absolute_paths": path_audit,
            "game": game_info,
            "warnings": warnings,
        })

        summary = {
            "dir": out_dir,
            "project": proj_file,
            "scenes": len(scenes_rel),
            "assets": copied,
            "bytes": total_bytes,
            "game": game_info,
            "extensions": ext_details,
            "copy_errors": copy_errors[:20],
            "copy_error_count": len(copy_errors),
            "absolute_paths": path_audit,
            "export_excluded": [os.path.relpath(p, cls._get_engine_root()).replace("\\", "/")
                                for p in sorted(export_excluded)],
            "warnings": warnings,
        }
        print(f"[Export] Bundle exported → {out_dir}")
        print(f"[Export]   project: {proj_file} | scenes: {len(scenes_rel)} | "
              f"assets: {copied} | {total_bytes / 1024:.1f} KB")
        # ★ 复制失败与可移植性风险单独大声报 —— 混在 warnings 里会被淹没
        #   （2026-11-11 实测: 一个 .git 目录能刷出数百条，真正的告警看不见）。
        if copy_errors:
            print(f"[Export]   ERROR: {len(copy_errors)} file(s) failed to copy — "
                  f"this bundle may be incomplete")
            for e in copy_errors[:5]:
                print(f"[Export]     {e}")
        if path_audit:
            print(f"[Export]   PORTABILITY: {len(path_audit)} absolute path(s) baked into "
                  f"scenes — this build is machine-specific")
            for hit in path_audit[:5]:
                print(f"[Export]     {hit['type']}.{hit['prop']} = {hit['value']}")
        for w in warnings:
            print(f"[Export]   WARNING: {w}")
        return summary

    @staticmethod
    def _locate_python_package(name: str) -> str | None:
        """定位已安装/可导入的 Python 包目录（导出随包分发用）。"""
        import importlib.util

        try:
            spec = importlib.util.find_spec(name)
        except Exception:  # noqa: BLE001 — 环境异常时静默降级为“未安装”
            return None
        if spec is None:
            return None
        for loc in (spec.submodule_search_locations or []):
            if os.path.isdir(loc):
                return loc
        if spec.origin:
            return os.path.dirname(spec.origin)
        return None

    @staticmethod
    def _export_excluded_paths(engine_root: str, required_dirs: set[str] | None = None) -> set[str]:
        """扫描 `Application/Functions/**/extension.json`，返回不进入游戏层的绝对目录集。

        - `required_dirs is None`（旧口径：整棵 Functions 都进包）时 `export:false`
          仍是无条件排除；
        - 传了 `required_dirs` 时 Supersede 规则变了：`_resolve_export_extensions`
          已经做完**许可决策**（`export:false` + `deploy:"local"` 会进 `required`），
          这里只做**目录筛选**，不再二次否决 —— 否则 `deploy:"local"` 会被这一层
          静默吃掉（2026-11-11 实测：清单写 local_only 但目录没进产物）。
        """
        excluded: set[str] = set()
        required = (None if required_dirs is None else
                    {os.path.normcase(os.path.abspath(p)) for p in required_dirs})
        funcs = os.path.join(engine_root, "Application", "Functions")
        if not os.path.isdir(funcs):
            return excluded
        for dirpath, _dirnames, filenames in os.walk(funcs):
            if "extension.json" not in filenames:
                continue
            path = os.path.join(dirpath, "extension.json")
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            key = os.path.normcase(os.path.abspath(dirpath))
            if required is not None:
                # 允许集合由上层给出；不在其中的一律不进包（含未被场景引用的官方扩展）
                if key not in required:
                    excluded.add(os.path.abspath(dirpath))
            elif data.get("export", True) is False:
                excluded.add(os.path.abspath(dirpath))
        return excluded

    @staticmethod
    def _local_state_paths(engine_root: str) -> set[str]:
        """返回不随游戏层/安装包分发的编辑器本地状态目录（绝对路径）。"""
        return {
            os.path.abspath(os.path.join(engine_root, *rel.split("/")))
            for rel in LOCAL_STATE_DIRS
        }

    @staticmethod
    def _scene_node_types(out_dir: str, scenes_rel: list[str]) -> set[str]:
        """从已写出的导出场景收集 node_type（不加载引擎、不执行节点）。"""
        types: set[str] = set()
        for rel in scenes_rel:
            path = os.path.join(out_dir, rel)
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                continue
            graph = data.get("node_graph") if isinstance(data, dict) else None
            if graph is None and isinstance(data, dict):
                # Scene.save_to_file writes {"version": ..., "scene": {...}};
                # tolerate both wrapped and bare scene JSON (tests/fixtures).
                nested = data.get("scene")
                if isinstance(nested, dict):
                    graph = nested.get("node_graph")
            nodes = graph.get("nodes") if isinstance(graph, dict) else None
            if isinstance(nodes, dict):
                values = nodes.values()
            elif isinstance(nodes, list):
                values = nodes
            else:
                values = ()
            for node in values:
                if not isinstance(node, dict):
                    continue
                node_type = node.get("node_type") or node.get("type")
                if node_type:
                    types.add(str(node_type))
        return types

    @staticmethod
    def _extension_data_dir(ext_id: str) -> str:
        """扩展的可写数据目录（与 `ExtensionManager._data_dir` 同一规则）。

        只用于展开依赖契约里的 `%EXT_DATA%` —— 导出器不读这里的文件，但它必须
        能**解析**（bundle 模式的 venv 通常就装在这里）。
        """
        from Application.Core import AppIdentity

        base = (AppIdentity.env_get("EXTENSIONS_DATA")
                or AppIdentity.data_dir("extensions_data"))
        return os.path.join(base, str(ext_id or ""))

    @staticmethod
    def _official_extension_ids(engine_root: str) -> set[str]:
        """Read the mainline installer allowlist (empty when unavailable)."""
        path = os.path.join(engine_root, "Application", "Functions",
                            "official_extensions.json")
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return set()
        return {
            str(entry.get("id"))
            for entry in (data.get("extensions") or ())
            if isinstance(entry, dict) and entry.get("id")
        }

    @staticmethod
    def _scan_absolute_props(out_dir: str, scenes_rel: list[str]) -> list[dict]:
        """审计导出场景里的**绝对路径 prop**（可移植性检查）。

        为什么需要（2026-11-11 范式侧 issue P3）: 扩展把开发机绝对路径
        （`C:\\WorkSpace\\...\\recordings\\<paradigm>`）写进节点 prop，然后被打进成品。
        成品换机器 / 换用户名 / 换盘符就写不进去，或者**悄悄写到别人的同名目录**。
        这类缺陷不会报错，只会让"数据去哪了"变成考古。

        导出器是唯一能在**交付前**发现它的地方 —— 所以在这里扫，并作为告警返回。

        Returns:
            `[{"scene", "node", "type", "prop", "value"}]`（顺序稳定，便于对比）。
        """
        hits: list[dict] = []
        for rel in scenes_rel:
            path = os.path.join(out_dir, rel)
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                continue
            graph = data.get("node_graph") if isinstance(data, dict) else None
            if graph is None and isinstance(data, dict):
                nested = data.get("scene")
                if isinstance(nested, dict):
                    graph = nested.get("node_graph")
            nodes = graph.get("nodes") if isinstance(graph, dict) else None
            if isinstance(nodes, dict):
                items = nodes.items()
            elif isinstance(nodes, list):
                items = ((str(i), n) for i, n in enumerate(nodes))
            else:
                items = ()
            for nid, node in items:
                if not isinstance(node, dict):
                    continue
                props = node.get("props")
                if not isinstance(props, dict):
                    continue
                node_type = str(node.get("node_type") or node.get("type") or "")
                for key, value in props.items():
                    if not isinstance(value, str) or not _looks_like_absolute_path(value):
                        continue
                    hits.append({"scene": rel, "node": str(nid),
                                 "type": node_type, "prop": str(key),
                                 "value": value})
        hits.sort(key=lambda h: (h["scene"], h["type"], h["node"], h["prop"]))
        return hits

    @staticmethod
    def _user_extensions_root() -> str:
        """返回用户扩展根目录（`FVE_EXTENSIONS_DIR` / `MGE_EXTENSIONS_DIR` 或 `%APPDATA%/FlyVibingEngine/extensions`）。"""
        from Application.Core import AppIdentity
        raw = AppIdentity.env_get("EXTENSIONS_DIR") or os.path.join(
            AppIdentity.appdata_root(), AppIdentity.APP_NAME, "extensions"
        )
        return os.path.abspath(os.path.expandvars(os.path.expanduser(raw)))

    @staticmethod
    def _is_under_dir(path: str, root: str) -> bool:
        """判断 `path` 是否严格位于 `root` 目录树下（跨盘符安全、Windows 大小写无关）。"""
        if not path or not root:
            return False
        try:
            abs_path = os.path.normcase(os.path.abspath(path))
            abs_root = os.path.normcase(os.path.abspath(root))
            return os.path.commonpath([abs_path, abs_root]) == abs_root and abs_path != abs_root
        except ValueError:
            return False

    @classmethod
    def _export_ext_target_rel(cls, ext_dir: str, engine_root: str) -> str:
        """返回扩展在导出产物 `Application/Functions/` 下的目标相对路径。

        - 内置/本地扩展（位于 `<engine_root>/Application/Functions/` 内）：保持原相对路径；
        - 用户目录扩展（位于 `Application/Functions/` 外）：按目录名落到 `<ExtDirName>`。
        """
        abs_dir = os.path.abspath(ext_dir)
        funcs = os.path.abspath(os.path.join(engine_root, "Application", "Functions"))
        if cls._is_under_dir(abs_dir, funcs):
            return os.path.relpath(abs_dir, funcs)
        return os.path.basename(abs_dir)

    @classmethod
    def _copy_external_extensions(
        cls,
        out_dir: str,
        engine_root: str,
        required_dirs,
        warnings: list[str],
        errors: list[str] | None = None,
    ) -> tuple[int, int]:
        """把位于 `Application/Functions` 之外的已选扩展（如用户扩展目录）复制到产物。

        复用 `_copy_tree_for_export`，自动跳过 `.venv*` / `.git` / `__pycache__` / `*.pyc`。
        """
        funcs = os.path.abspath(os.path.join(engine_root, "Application", "Functions"))
        total_files = 0
        total_bytes = 0
        for directory in sorted(required_dirs or ()):
            abs_dir = os.path.abspath(directory)
            if cls._is_under_dir(abs_dir, funcs):
                continue
            rel = cls._export_ext_target_rel(abs_dir, engine_root)
            dst = os.path.join(out_dir, "Application", "Functions", rel)
            ef, eb = cls._copy_tree_for_export(
                abs_dir, dst, warnings, errors=errors,
            )
            total_files += ef
            total_bytes += eb
        return total_files, total_bytes

    @classmethod
    def _resolve_export_extensions(
        cls, engine_root: str, scene_types: set[str]
    ) -> tuple[set[str], list[str], dict]:
        """按场景实际节点类型选出随游戏层分发的扩展目录。

        两条独立策略（2026-11-11 拆开，别混）:

        | 字段 | 值 | 语义 |
        |---|---|---|
        | `export` | `true`（默认）/ `false` | `false` = **禁止再分发** |
        | `deploy` | `"any"`（默认）/ `"local"` | `"local"` = 可打进**本机**产物 |

        `export:false` + `deploy:"local"` 的组合表示：**本机可以跑，但不得再分发**。
        产物清单会写 `extensions.redistributable=false` 并列出 `local_only`，
        调用方据此决定是否交付给第三方。

        常见误读：`export:false` 曾同时表达"别再分发"和"别进任何产物"，结果
        数据采集类扩展连自己机器上的成品都用不了。**污染只发生在分发，不发生在部署。**

        支持内置/本地扩展（`Application/Functions/`）与用户目录扩展
        （`%APPDATA%/FlyVibingEngine/extensions` / `FVE_EXTENSIONS_DIR` / `MGE_EXTENSIONS_DIR`）。
        安装包不复用本规则（走 `official_extensions.json` mainline allowlist）。
        """
        from Application.Core.NodeGraph.node_packs import NodePackRegistry

        warnings: list[str] = []
        required, unresolved = NodePackRegistry.extension_dirs_for_types(
            scene_types, engine_root=engine_root)
        funcs = os.path.abspath(os.path.join(engine_root, "Application", "Functions"))
        user_root = cls._user_extensions_root()
        official_ids = cls._official_extension_ids(engine_root)
        kept: set[str] = set()
        non_mainline: list[str] = []
        local_only: list[str] = []
        user_extensions: list[str] = []
        deploy_modes: dict[str, str] = {}
        python_contracts: dict = {}
        python_problems: list[str] = []
        target_map: dict[str, tuple[str, str]] = {}
        ordered_required = sorted(
            required,
            key=lambda d: (0 if cls._is_under_dir(d, funcs) else 1, os.path.abspath(d)),
        )
        for directory in ordered_required:
            abs_dir = os.path.abspath(directory)
            under_funcs = cls._is_under_dir(abs_dir, funcs)
            under_user = (not under_funcs) and cls._is_under_dir(abs_dir, user_root)
            if not under_funcs and not under_user:
                warnings.append(
                    f"extension node pack outside Application/Functions and user extensions dir "
                    f"cannot be bundled into the game: {abs_dir}"
                )
                continue
            manifest = os.path.join(abs_dir, "extension.json")
            manifest_id = os.path.basename(abs_dir)
            data: dict = {}
            try:
                with open(manifest, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    manifest_id = str(data.get("id") or manifest_id)
                    exportable = data.get("export", True) is not False
                    deploy = str(data.get("deploy") or "any").strip().lower()
                    deploy_modes[manifest_id] = deploy or "any"
                    if not exportable:
                        if deploy == "local":
                            local_only.append(manifest_id)
                            warnings.append(
                                f"extension '{manifest_id}' declares export:false "
                                f"+ deploy:local — bundled for LOCAL use only; "
                                f"do not redistribute this build"
                            )
                        else:
                            warnings.append(
                                f"scene uses nodes from extension '{manifest_id}' but its "
                                f"extension.json declares export:false — excluded from game"
                            )
                            continue
            except (OSError, ValueError):
                warnings.append(
                    f"extension manifest unreadable, directory kept for game export: {manifest}"
                )
            # ── 导出目录名碰撞检查 ──────────────────────────────────────────
            # 内置扩展与用户目录扩展最终都落到 `<out>/Application/Functions/<target_rel>`；
            # 若两个已选扩展映射到同一目标目录，静默覆盖会混合文件，必须直接报错。
            target_rel = cls._export_ext_target_rel(abs_dir, engine_root)
            target_key = os.path.normcase(target_rel)
            if target_key in target_map:
                prev_id, prev_dir = target_map[target_key]
                raise RuntimeError(
                    f"extension export folder collision at "
                    f"'Application/Functions/{target_rel.replace(os.sep, '/')}': "
                    f"'{prev_id}' ({prev_dir}) vs '{manifest_id}' ({abs_dir})"
                )
            target_map[target_key] = (manifest_id, abs_dir)
            if under_user:
                user_extensions.append(manifest_id)
            if official_ids and manifest_id not in official_ids:
                non_mainline.append(manifest_id)
                warnings.append(
                    f"non-mainline extension '{manifest_id}' is included in the game export "
                    f"because the scene uses its nodes; verify redistribution rights"
                )
            # ── 依赖契约（强制）─────────────────────────────────────────────
            # 随产物分发的扩展**必须**显式声明 python.runtime：产物用独立运行时
            # 镜像，未声明的三方依赖在成品里必然缺失（2026-11-14 落盘事故）。
            contract = RuntimeDeps.parse(
                data if isinstance(data, dict) else {},
                ext_id=manifest_id, ext_dir=abs_dir,
                data_dir=cls._extension_data_dir(manifest_id),
                engine_root=engine_root,
            )
            problems = RuntimeDeps.export_problems(contract, ships_code=True)
            if problems:
                python_problems.extend(
                    [f"extension '{manifest_id}': {p}" for p in problems])
            python_contracts[manifest_id] = contract
            kept.add(abs_dir)
        for node_type in sorted(unresolved):
            warnings.append(
                f"scene node type '{node_type}' has no registered extension directory — "
                f"game may fail to load this graph"
            )
        details = {
            "mode": "on_demand",
            "scene_node_types": sorted(scene_types),
            "required_dirs": sorted(kept),
            "non_mainline": sorted(non_mainline),
            "local_only": sorted(local_only),
            "user_extensions": sorted(user_extensions),
            # 有任何 local_only 扩展 → 整个产物不可再分发（保守口径）
            "redistributable": not local_only,
            "deploy": dict(sorted(deploy_modes.items())),
            "unresolved_types": sorted(unresolved),
            # 依赖契约（`python.runtime`）—— 原样进导出清单，成品据此 probe
            "python": {ext_id: contract.to_dict()
                       for ext_id, contract in sorted(python_contracts.items())},
            "python_problems": python_problems,
        }
        return kept, warnings, details

    #: 扩展目录里与**运行无关**的子目录（导出时删除）。
    #: `Test`/`Doc`/`Examples` 只有编辑期价值（示例菜单在成品里不存在），
    #: `wheels` 已在顶部 wheelhouse 统一分发，扩展自带副本只是重复。
    EXTENSION_SKIP_SUBDIRS = ("Test", "Doc", "Docs", "tests", "Examples", "wheels")

    @classmethod
    def _prune_extension_dirs(cls, out_dir: str, engine_root: str,
                              required_dirs) -> list[str]:
        """删掉随包扩展目录里的编辑期子目录 → `["<ext>:<subdir>", ...]`。

        2026-11-14: 本地扩展的 `Test/` + `Doc/` + `Examples/` 会整棵打进产物，
        既占体积又把"开发期脚本"暴露给终端用户。
        """
        import shutil as _shutil

        pruned: list[str] = []
        for directory in sorted(required_dirs or ()):
            rel = cls._export_ext_target_rel(directory, engine_root)
            target = os.path.join(out_dir, "Application", "Functions", rel)
            if not os.path.isdir(target):
                continue
            for sub in cls.EXTENSION_SKIP_SUBDIRS:
                path = os.path.join(target, sub)
                if not os.path.isdir(path):
                    continue
                try:
                    _shutil.rmtree(path)
                    pruned.append(f"{rel}:{sub}")
                except OSError:
                    pass
        return pruned

    @classmethod
    def _distribute_extension_python(cls, out_dir: str, engine_root: str,
                                     contracts: dict, *, runtime_included: bool,
                                     warnings: list[str],
                                     ext_dirs: dict[str, str] | None = None) -> dict:
        """按 `python.runtime` 契约把依赖装进产物；总是写出两份元数据。

        * `extensions/python_contracts.json` — 成品启动时据此 probe（缺包要大声报）
        * `extensions/python_envs.json` — bundle 模式的环境路径 → `FVE_EXT_PYTHON_<ID>`

        Returns: `{extensions: {id: result}, summary: "<one line>"}`
        """
        from Application.Editor.Extensions import ExtensionPythonDist as _Dist

        info: dict = {"extensions": {}, "summary": ""}
        if not contracts:
            cls._write_json(os.path.join(out_dir, "extensions", "python_contracts.json"), {
                "version": RuntimeDeps.SPEC_VERSION, "extensions": {},
            })
            return info

        site_packages = os.path.join(out_dir, "runtime", "Lib", "site-packages")
        runtime_python = ""
        for candidate in ("python3.14t.exe", "python.exe"):
            path = os.path.join(out_dir, "runtime", candidate)
            if os.path.isfile(path):
                runtime_python = path
                break

        envs: dict = {}
        bits: list[str] = []
        for ext_id, raw in sorted(contracts.items()):
            contract = cls._contract_from_dict(ext_id, raw)
            if contract.mode == "engine":
                if not runtime_included:
                    info["extensions"][ext_id] = {
                        "mode": "engine", "requires": list(contract.requires),
                        "installed": [], "present": [], "skipped": False,
                        "failed": [{"requirement": "*",
                                    "reason": "runtime image not included in this export"}],
                    }
                    bits.append(f"{ext_id}:no-runtime")
                    continue
                wheel_dirs = [
                    os.path.join(engine_root, "Application", "Functions", ext_id, "wheels"),
                    os.path.join(engine_root, "Resource", "wheels"),
                ]
                ext_src = (ext_dirs or {}).get(ext_id)
                if ext_src:
                    ext_wheels = os.path.join(ext_src, "wheels")
                    if os.path.normcase(os.path.abspath(ext_wheels)) != os.path.normcase(os.path.abspath(wheel_dirs[0])):
                        wheel_dirs.insert(0, ext_wheels)
                result = _Dist.install_contract(
                    contract, runtime_python=runtime_python,
                    site_packages=site_packages, wheel_dirs=wheel_dirs,
                )
                info["extensions"][ext_id] = result
                if result.get("skipped"):
                    bits.append(f"{ext_id}:none")
                else:
                    bits.append(
                        f"{ext_id}:{len(result['installed'])} new + "
                        f"{len(result['present'])} present"
                        + (f" / {len(result['failed'])} FAILED" if result["failed"] else ""))
            elif contract.mode == "bundle":
                result = _Dist.bundle_environment(contract, out_dir)
                info["extensions"][ext_id] = result
                if result.get("executable"):
                    envs[ext_id] = {"executable": result["executable"],
                                    "dir": result["dir"], "source": result["source"]}
                    bits.append(f"{ext_id}:bundled {result['files']}f")
                else:
                    warnings.append(
                        f"extension '{ext_id}' bundle env unavailable: "
                        f"{result.get('error')}")
                    bits.append(f"{ext_id}:bundle-FAILED")
            else:
                info["extensions"][ext_id] = {"mode": "none", "skipped": True}
                bits.append(f"{ext_id}:no third-party deps")

        cls._write_json(os.path.join(out_dir, "extensions", "python_contracts.json"),
                        {"version": RuntimeDeps.SPEC_VERSION,
                         "extensions": dict(contracts)})
        if envs:
            cls._write_json(os.path.join(out_dir, "extensions", "python_envs.json"),
                            {"version": RuntimeDeps.SPEC_VERSION, "extensions": envs})
        info["summary"] = ", ".join(bits)
        return info

    @staticmethod
    def _contract_from_dict(ext_id: str, raw: dict) -> "RuntimeDeps.RuntimeContract":
        """导出清单里的契约 dict → `RuntimeContract`（只取数据字段）。"""
        fields = RuntimeDeps.RuntimeContract.__dataclass_fields__
        data = {k: v for k, v in (raw or {}).items() if k in fields}
        data["ext_id"] = ext_id
        data["problems"] = []
        return RuntimeDeps.RuntimeContract(**data)

    @staticmethod
    def _copy_tree_for_export(src: str, dst: str, warnings: list[str],
                              exclude_dirs: set | None = None,
                              exclude_paths: set | None = None,
                              errors: list[str] | None = None) -> tuple[int, int]:
        """复制目录树用于游戏层（跳过 VCS/虚拟环境/缓存 + 指定目录名/绝对路径）。

        2026-11-11 加固（范式侧 issue P1）：
          - 按**目录名**跳过 `.git` / `.venv` / `__pycache__` 等（见
            `EXPORT_SKIP_DIR_NAMES`）—— 本地扩展常是独立 git 仓库，git 对象只读，
            复制会刷出数百条 `Permission denied` 并留下"部分拷贝"的成品；
          - 单个文件复制失败不再中断整棵树，而是**收集**到 `errors` 并继续；
          - 供调用方把 `errors` 升级成显式告警（而不是淹没在 warnings 里）。

        Args:
            errors: 传入列表则收集**逐文件**失败（`"<src> → <dst>: <err>"`）。

        Returns:
            (文件数, 字节数)
        """
        import shutil as _shutil

        skip = set(EXPORT_SKIP_DIR_NAMES) | (set(exclude_dirs) if exclude_dirs else set())
        blocked = {os.path.normcase(os.path.abspath(p)) for p in (exclude_paths or ())}
        failures: list[str] = []

        def _ignore(_dir, names):
            ignored = set()
            for n in names:
                if n in skip or is_copy_skip_dir(n):
                    ignored.add(n)
                    continue
                if n.lower().endswith(EXPORT_SKIP_FILE_SUFFIXES):
                    ignored.add(n)
                    continue
                p = os.path.normcase(os.path.abspath(os.path.join(_dir, n)))
                if p in blocked:
                    ignored.add(n)
            return list(ignored)

        def _copy(source, target):
            """逐文件拷贝：失败不抛出（记录后继续），成功返回目标路径。"""
            try:
                _shutil.copy2(source, target)
                return target
            except OSError as exc:
                failures.append(f"{source} → {target}: {exc}")
                return target

        try:
            _shutil.copytree(src, dst, ignore=_ignore, dirs_exist_ok=True,
                             copy_function=_copy)
        except OSError as e:
            warnings.append(f"copy failed: {src} → {e}")
            if errors is not None:
                errors.append(f"{src}: {e}")
            return 0, 0
        if failures:
            msg = (f"{len(failures)} file(s) failed to copy under "
                   f"{os.path.basename(src)}/ (first: {failures[0]})")
            warnings.append(msg)
            if errors is not None:
                errors.extend(failures[:20])
        files = 0
        total = 0
        for dp, _dn, fn in os.walk(dst):
            for f in fn:
                files += 1
                try:
                    total += os.path.getsize(os.path.join(dp, f))
                except OSError:
                    pass
        return files, total

    @staticmethod
    def _write_json(path: str, data: dict) -> None:
        """写 JSON 文件（自动建目录）。"""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)

    @classmethod
    def is_open(cls) -> bool:
        return bool(cls._data)

    @classmethod
    def is_saved(cls) -> bool:
        return cls._is_saved

    @classmethod
    def get_project_name(cls) -> str:
        """获取当前项目名（供窗口标题等使用）。"""
        return cls._project_name or "Untitled"

    @classmethod
    def get_project_dir(cls) -> str:
        """返回项目根目录（.myproj 所在目录）。"""
        if cls._project_path:
            return os.path.dirname(cls._project_path)
        return ""

    @classmethod
    def _update_window_title(cls) -> None:
        """更新窗口标题：dirty 时加 * 前缀。"""
        try:
            from Application.Editor.EditorHost import EditorHost
            window = EditorHost.get_window()
            if window is None:
                return
            if cls._project_name:
                dirty = "*" if not cls._is_saved else ""
                window.SetTitle(f"Project: {dirty}{cls._project_name}")
            else:
                window.SetTitle(cls._window_title_base)
        except Exception:
            pass  # 窗口未创建时静默失败

    # ════════════════════════════════════════════════════════════
    # Resource 管理
    # ════════════════════════════════════════════════════════════

    @classmethod
    def register_material(cls, file_path: str, material_id: int | None = None) -> None:
        """将 .mat 文件路径及运行时 ID 注册到项目资源列表（按真实路径去重）。"""
        cls._register_resource("materials", file_path, "material_id", material_id)

    @classmethod
    def register_prefab(cls, file_path: str, prefab_id: int | None = None) -> None:
        """将 .prefab 文件路径及运行时 ID 注册到项目资源列表（按真实路径去重）。"""
        cls._register_resource("prefabs", file_path, "prefab_id", prefab_id)

    @classmethod
    def register_scene(cls, scene_name: str) -> None:
        """注册场景名称（用于项目文件 scenes 列表）。"""
        scenes: list = cls._data.setdefault("scenes", [])
        if scene_name not in scenes:
            scenes.append(scene_name)
            cls._mark_dirty()
            print(f"[Project] Registered scene: {scene_name}")

    @classmethod
    def set_startup_scene(cls, scene_path: str) -> None:
        """设置启动场景路径。"""
        rel = cls._to_relative(scene_path)
        if not rel:
            return
        cls._data["startup_scene"] = rel
        cls._mark_dirty()

    @classmethod
    def get_startup_scene(cls) -> str:
        """获取启动场景的绝对路径。"""
        rel = cls._data.get("startup_scene", "")
        if rel and cls._project_path:
            return os.path.join(os.path.dirname(cls._project_path), rel)
        return ""

    # ════════════════════════════════════════════════════════════
    # 内部
    # ════════════════════════════════════════════════════════════

    @classmethod
    def _save(cls) -> None:
        """保存项目文件 — 同步活跃场景后再保存所有场景到各自文件。

        关键: 不再对非活跃场景调用 SyncToScene，避免将活跃场景的 esper 数据
        写入其他 Scene 对象造成跨场景数据污染。
        """
        if not cls._project_path:
            return

        from Application.Editor.EditorHost import EditorHost
        scene_list: list[str] = []
        proj_dir = os.path.dirname(cls._project_path)

        # ★ 1. 先同步活跃场景 (捕获 esper 中最新的编辑 → Scene.entities)
        #    同时同步节点图 → Scene.node_graph
        active = EditorHost._active_scene
        if active is not None:
            try:
                EditorHost.scene.SyncToScene(active)
                EditorHost._sync_node_graph_to_scene()
            except Exception as e:
                print(f"[Project] Failed to sync active scene: {e}")

        # ★ 2. 保存所有场景到各自文件
        #    直接使用 Scene.entities 中已有的数据 (非活跃场景在切换时已同步)
        saved_entries: list[tuple[object, str]] = []   # (scene_obj, rel_path)
        for sname, scene_obj in EditorHost._scenes.items():
            scene_path = getattr(scene_obj, '_file_path', None)
            if scene_path:
                # ★ 数据隔离: 路径不在本工程目录内 → 外工程场景, 跳过
                #   (不重写外工程文件, 也不进入本工程 scenes 列表)
                if not cls._path_within_project(scene_path):
                    print(f"[Project] Skipped foreign scene '{sname}' → {scene_path}")
                    continue
                # 已有路径 → 保存到原路径 (确保目录存在)
                try:
                    os.makedirs(os.path.dirname(scene_path), exist_ok=True)
                    scene_obj.save_to_file(scene_path)
                    rel = cls._to_relative(scene_path)
                    if rel:
                        scene_list.append(rel)
                        saved_entries.append((scene_obj, rel))
                    continue
                except Exception as e:
                    print(f"[Project] Failed to save scene '{sname}' to {scene_path}: {e}")
                    # 回退: 清除错误路径, 走 auto-save
                    scene_obj._file_path = None

            # 无路径或保存失败 → 自动保存到项目目录
            safe_name = sname.replace(" ", "_").replace("/", "_").replace("\\", "_")
            auto_path = os.path.join(proj_dir, "scenes", f"{safe_name}.scene")
            try:
                os.makedirs(os.path.dirname(auto_path), exist_ok=True)
                scene_obj.save_to_file(auto_path)
                scene_obj._file_path = auto_path
                rel = cls._to_relative(auto_path)
                if rel:
                    scene_list.append(rel)
                    saved_entries.append((scene_obj, rel))
                print(f"[Project] Auto-saved scene '{sname}' → {rel}")
            except Exception as e:
                print(f"[Project] Failed to auto-save scene '{sname}': {e}")

        cls._data["scenes"] = scene_list

        # ★ 3. 维护 startup_scene 的有效性 (先按真实文件路径重映射, 再回退首个场景)
        startup = cls._data.get("startup_scene", "")
        if startup:
            startup_key = cls._path_key(cls._resolve_path(startup))
            for scene_obj, rel in saved_entries:
                sp = getattr(scene_obj, '_file_path', '') or ''
                if startup_key and cls._path_key(sp) == startup_key and rel != startup:
                    print(f"[Project] startup_scene remapped: '{startup}' → '{rel}'")
                    startup = rel
                    break
        if not startup and scene_list:
            startup = scene_list[0]
        elif startup and startup not in scene_list and scene_list:
            print(f"[Project] startup_scene '{startup}' no longer exists, using '{scene_list[0]}'")
            startup = scene_list[0]
        cls._data["startup_scene"] = startup

        # ── 收集用户 prefab ──
        cls._sync_prefabs_to_data()
        # ── ★ 编辑器内资产更改的持久化: 场景引用的无文件材质 (编辑克隆) 落盘 + 登记 ──
        cls._persist_referenced_materials()
        # ── ★ 材料记录刷新为活 id (对齐不变量: 记录 == 场景引用 == 活 id) ──
        cls._sync_material_records_to_live()
        # ── ★ 缺失资产识别 (记录在案但磁盘缺失 → 集中报告) ──
        cls._report_missing_assets("save")
        # ── 资源路径规范化: 旧绝对路径/旧相对写法 → 相对当前项目目录 ──
        cls._canonicalize_resources()

        os.makedirs(os.path.dirname(cls._project_path), exist_ok=True)
        with open(cls._project_path, "w", encoding="utf-8") as fh:
            json.dump(cls._data, fh, indent=2, ensure_ascii=False)

    @classmethod
    def _sync_prefabs_to_data(cls) -> None:
        """将 ResourceManager 中已注册的 prefab 同步到 _data['resources']['prefabs']。"""
        from Application.Resource.ResourceManager import ResourceManager
        prefabs: list[dict] = []
        for pid_str, pdata in ResourceManager.loaded_prefab.items():
            path = pdata.get('path', '')
            if not path:
                continue
            rel = cls._to_relative(path)
            if rel:
                prefabs.append({"path": rel, "prefab_id": int(pid_str)})
        cls._data.setdefault("resources", {})["prefabs"] = prefabs

    # ════════════════════════════════════════════════════════════
    # 工程文件夹提交点 / 材质记录同步 / 缺失资产识别 (2026-10-15)
    # ════════════════════════════════════════════════════════════

    @staticmethod
    def _sanitize_name(name: str) -> str:
        """文件名净化 — 去除路径分隔符与违规字符。"""
        for ch in '\\/:*?"<>|':
            name = name.replace(ch, "_")
        name = name.strip().rstrip(".")
        return name or "asset"

    @classmethod
    def _point_record_at(cls, category: str, old_abs: str, new_abs: str) -> None:
        """将 category 记录中指向 old_abs 的条目改指 new_abs (保留 id 等字段)。

        前置: save_project_as 已调用 _denormalize_paths_to_absolute, 记录均为绝对路径。
        无匹配条目时追加新条目 (id 由后续 _sync_material_records_to_live 补齐)。
        """
        entries: list = cls._data.setdefault("resources", {}).setdefault(category, [])
        old_key = cls._path_key(old_abs)
        for idx, entry in enumerate(entries):
            rel = entry if isinstance(entry, str) else entry.get("path", "")
            if rel and cls._path_key(cls._resolve_path(rel)) == old_key:
                if isinstance(entry, dict):
                    entry["path"] = new_abs
                else:
                    entries[idx] = {"path": new_abs}
                cls._mark_dirty()
                return
        entries.append({"path": new_abs})
        cls._mark_dirty()

    @classmethod
    def _consolidate_into_project_dir(cls) -> dict:
        """工程文件夹提交点 — 把当前编辑器已加载内容凝固进新工程目录。

        触发: save_project_as (首次保存 / 另存为)。
        - 场景: 目录外的 → 重指 `<proj>/scenes/<basename>` (由 _save 携带内存态写入,
          原文件不动 = fork 语义)
        - 资源: 目录外且有文件的 materials/shaders/textures/meshes/prefabs →
          拷入 `<proj>/assets/<类别>/`; 材料从内存态重存 (含未落盘编辑)
        - 记录: 同步改指新文件 (id 保留; _save 随后刷新为活 id)
        - builtin:// 与已在工程目录内的文件不动; 幂等 (重复另存为不重复拷贝)
        """
        import shutil

        from Application.Editor.EditorHost import EditorHost
        from Application.Resource.ResourceManager import ResourceManager

        if not cls._project_path:
            return {"scenes": 0, "assets": 0}
        proj_dir = os.path.dirname(os.path.abspath(cls._project_path))
        repointed = 0
        copied = 0

        # ── 1. 场景归位 (重指路径; 内容由 _save 从内存态写入) ──
        scene_dir = os.path.join(proj_dir, "scenes")
        used: set[str] = set()
        for scene in EditorHost._scenes.values():
            fp = getattr(scene, "_file_path", "") or ""
            if fp and cls._path_within_project(fp):
                used.add(os.path.basename(fp).lower())
        startup_abs = cls._resolve_path(cls._data.get("startup_scene", ""))
        for sname, scene in EditorHost._scenes.items():
            fp = getattr(scene, "_file_path", "") or ""
            if fp and cls._path_within_project(fp):
                continue  # 已在工程目录内
            base = os.path.basename(fp) if fp else \
                cls._sanitize_name(sname) + ".scene"
            stem, ext = os.path.splitext(base)
            if not ext:
                ext = ".scene"
            cand, i = base, 2
            while cand.lower() in used:
                cand = f"{stem}_{i}{ext}"
                i += 1
            used.add(cand.lower())
            dst = os.path.join(scene_dir, cand)
            if fp and startup_abs and cls._path_key(fp) == cls._path_key(startup_abs):
                # 启动场景跟随重指 (绝对路径; _save 再相对化)
                cls._data["startup_scene"] = dst
            scene._file_path = dst
            repointed += 1
            print(f"[Project] Scene '{sname}' → {cls._to_relative(dst)}")

        # ── 2. 资源归位 (拷入 assets/<类别>/; 材料从内存态重存) ──
        def _place(category: str, name: str, ext: str) -> str:
            d = os.path.join(proj_dir, "assets", category)
            os.makedirs(d, exist_ok=True)
            stem = cls._sanitize_name(name)
            cand, i = f"{stem}{ext}", 2
            while os.path.exists(os.path.join(d, cand)):
                cand = f"{stem}_{i}{ext}"
                i += 1
            return os.path.join(d, cand)

        for mid_str, mat in sorted(
            ResourceManager.loaded_material.items(),
            key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0,
        ):
            if getattr(mat, "builtin_name", None):
                continue
            fp = getattr(mat, "_file_path", "") or ""
            if not fp or not os.path.isfile(fp) or cls._path_within_project(fp):
                continue
            stem = os.path.splitext(os.path.basename(fp))[0] or getattr(mat, "name", "")
            dst = _place("materials", stem, ".mat")
            mat.save_to_file(dst)          # 内存态写出 + 更新 _file_path/_is_saved
            cls._point_record_at("materials", fp, dst)
            copied += 1
            print(f"[Project] Material '{mat.name}' → {cls._to_relative(dst)}")

        for category, table in (
            ("shaders", ResourceManager.loaded_shader),
            ("textures", ResourceManager.loaded_texture),
            ("meshes", ResourceManager.loaded_mesh),
            ("prefabs", ResourceManager.loaded_prefab),
        ):
            for _rid, info in list(table.items()):
                if not isinstance(info, dict) or info.get("builtin_name"):
                    continue
                fp = info.get("path", "") or ""
                if not fp or not os.path.isfile(fp) or cls._path_within_project(fp):
                    continue
                ext = os.path.splitext(fp)[1]
                stem = os.path.splitext(os.path.basename(fp))[0] or category
                dst = _place(category, stem, ext)
                shutil.copy2(fp, dst)
                info["path"] = dst
                cls._point_record_at(category, fp, dst)
                copied += 1

        return {"scenes": repointed, "assets": copied}

    @classmethod
    def _persist_referenced_materials(cls) -> list:
        """编辑器内材质更改的持久化 — 场景引用但无文件落点的材质 (编辑克隆) 落盘。

        - 目标: `<proj>/assets/materials/<name>[_N].mat`, 并登记记录 (活 id)
        - 跳过: builtin 模板 / 已有文件落点 / 已在记录中
        - 孤儿引用 (id 无对应材质) 仅告警, 不阻断保存
        """
        from Application.Editor.EditorHost import EditorHost
        from Application.Resource.ResourceManager import ResourceManager

        if not cls._project_path:
            return []
        proj_dir = os.path.dirname(os.path.abspath(cls._project_path))

        # 收集场景引用的材质 id (组件可能是 dict 或对象两种形态)
        refs: set[int] = set()
        for scene in EditorHost._scenes.values():
            for ed in scene.entities.values():
                comp = ed.components.get("MeshRenderer") if hasattr(ed, "components") else None
                if comp is None:
                    continue
                mid = comp.get("material_id") if isinstance(comp, dict) \
                    else getattr(comp, "material_id", None)
                if isinstance(mid, int):
                    refs.add(mid)

        written: list = []
        mat_dir = os.path.join(proj_dir, "assets", "materials")
        for mid in sorted(refs):
            mat = ResourceManager.GetMaterial(mid)
            if mat is None:
                print(f"[Project] WARNING: scene references missing material #{mid} (orphan ref)")
                continue
            if getattr(mat, "builtin_name", None):
                continue
            fp = getattr(mat, "_file_path", "") or ""
            if fp and os.path.isfile(fp):
                continue  # 已有落点
            os.makedirs(mat_dir, exist_ok=True)
            name = cls._sanitize_name(getattr(mat, "name", "") or f"material_{mid}")
            dst, i = os.path.join(mat_dir, f"{name}.mat"), 2
            while os.path.exists(dst):
                dst = os.path.join(mat_dir, f"{name}_{i}.mat")
                i += 1
            mat.save_to_file(dst)
            cls.register_material(dst, mid)
            written.append(dst)
            print(f"[Project] Persisted edited material '{mat.name}' → {cls._to_relative(dst)}")
        return written

    @classmethod
    def _sync_material_records_to_live(cls) -> int:
        """材料记录的 material_id 刷新为当前活 id。

        对齐不变量: 记录 id == 场景引用 id == 运行时活 id (同一会话内),
        从而下次加载的 id_map 重映射必然命中 (镜像 _sync_prefabs_to_data 的语义)。
        按文件真实路径匹配; 活表中找不到对应对象时保留原值。
        """
        from Application.Resource.ResourceManager import ResourceManager

        entries = cls._data.get("resources", {}).get("materials", [])
        live: dict[str, int] = {}
        for mid_str, mat in ResourceManager.loaded_material.items():
            fp = getattr(mat, "_file_path", "") or ""
            if fp:
                live.setdefault(cls._path_key(fp), int(mid_str))
        changed = 0
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            rel = entry.get("path", "")
            if not rel or rel.startswith("builtin://"):
                continue
            mid = live.get(cls._path_key(cls._resolve_path(rel)))
            if mid is not None and entry.get("material_id") != mid:
                entry["material_id"] = mid
                changed += 1
                cls._mark_dirty()
        return changed

    @classmethod
    def collect_missing_assets(cls) -> list:
        """识别"记录在案但磁盘缺失"的资产 (编辑器外改动/移动 → 断链不静默)。

        返回 [{"category": ..., "path": ...}] — 记录保持原样 (不删除),
        供 UI/日志提示用户修复或重新定位。
        """
        out: list = []
        if not cls._project_path:
            return out
        res = cls._data.get("resources", {})
        for category in ("materials", "shaders", "textures", "meshes", "prefabs"):
            for entry in res.get(category, []):
                rel = entry if isinstance(entry, str) else entry.get("path", "")
                if not rel or str(rel).startswith("builtin://"):
                    continue
                abs_path = cls._resolve_path(rel)
                if not abs_path or not os.path.isfile(abs_path):
                    out.append({"category": category, "path": rel})
        for rel in cls._data.get("scenes", []):
            abs_path = cls._resolve_path(rel)
            if not abs_path or not os.path.isfile(abs_path):
                out.append({"category": "scenes", "path": rel})
        return out

    @classmethod
    def get_missing_assets(cls) -> list:
        """返回最近一次 open/save 扫描到的缺失资产 (供面板/脚本查询)。"""
        return list(cls._last_missing_assets)

    @classmethod
    def _report_missing_assets(cls, stage: str) -> list:
        """扫描并集中报告缺失资产 (open/save 均调用)。"""
        missing = cls.collect_missing_assets()
        cls._last_missing_assets = missing
        if missing:
            print(f"[Project] MISSING assets ({len(missing)}) @{stage}:")
            for m in missing[:10]:
                print(f"  - [{m['category']}] {m['path']}")
            if len(missing) > 10:
                print(f"  ... ({len(missing) - 10} more)")
        return missing

    @classmethod
    def _audit_scene_references(cls) -> dict:
        """打开工程后审计场景里的资源引用（材质/网格 id → 活资源表）。

        为什么需要（ISSUE 2026-11-03）: 材质 id 是**会话级自增**的。只要有任何一条
        路径让 id 空间漂移（旧 `.myproj` 没记 `material_id`、手改场景、内置重复注册…），
        实体就会拿到"存在但不对"的材质 —— 渲染成默认白，且一句提示都没有。
        这里把"错位"变成明确告警：实体名 + 引用 id + 实际指向。

        同时统计 `MeshRenderer.material_path` 稳定引用的自愈结果：
          - `resolved_by_ref`: 靠 `material_path` 还原正确 id 的数量
          - `unresolved_refs`: 有引用但解析失败（资产缺失/路径变了）
        """
        from Application.Resource.ResourceManager import ResourceManager
        from Application.Editor.EditorHost import EditorHost

        live_mats = {int(k) for k in ResourceManager.loaded_material.keys()}
        live_meshes = {int(k) for k in ResourceManager.loaded_mesh.keys()}
        audit: dict = {
            "scenes": 0,
            "entities_with_mesh": 0,
            "missing_materials": [],
            "missing_meshes": [],
            "unresolved_refs": [],
        }
        warnings: list[str] = []
        for sname, scene in list(EditorHost._scenes.items()):
            audit["scenes"] += 1
            warnings.extend(str(w) for w in getattr(scene, "reference_warnings", []) or [])
            for eid, ed in (getattr(scene, "entities", {}) or {}).items():
                mr = (ed.components or {}).get("MeshRenderer")
                if mr is None:
                    continue
                audit["entities_with_mesh"] += 1
                mid = mr.get("material_id") if isinstance(mr, dict) else getattr(mr, "material_id", None)
                mesh_id = mr.get("mesh_id") if isinstance(mr, dict) else getattr(mr, "mesh_id", None)
                if mid is not None and int(mid) not in live_mats:
                    audit["missing_materials"].append(
                        {"scene": sname, "entity": ed.name, "entity_id": int(eid),
                         "material_id": int(mid)})
                if mesh_id is not None and int(mesh_id) not in live_meshes:
                    audit["missing_meshes"].append(
                        {"scene": sname, "entity": ed.name, "entity_id": int(eid),
                         "mesh_id": int(mesh_id)})

        if warnings or audit["missing_materials"] or audit["missing_meshes"]:
            print(f"[Project] REFERENCE audit: "
                  f"{len(audit['missing_materials'])} material refs / "
                  f"{len(audit['missing_meshes'])} mesh refs not in the live table")
            for w in warnings[:10]:
                print(f"  - {w}")
            for item in audit["missing_materials"][:10]:
                print(f"  - [{item['scene']}] {item['entity']} (#{item['entity_id']})"
                      f" material_id={item['material_id']} not registered")
            for item in audit["missing_meshes"][:10]:
                print(f"  - [{item['scene']}] {item['entity']} (#{item['entity_id']})"
                      f" mesh_id={item['mesh_id']} not registered")
        return audit

    @classmethod
    def _save_scene_if_needed(cls) -> None:
        """保存项目前先同步活跃场景 (将 esper 变更写入 Scene.entities)。

        实际的 .scene 文件写入由 _save() 统一处理，避免重复写入或路径错误。
        """
        from Application.Editor.EditorHost import EditorHost
        active = EditorHost._active_scene
        if active is None:
            return
        try:
            EditorHost.scene.SyncToScene(active)
            EditorHost._sync_node_graph_to_scene()
        except Exception as e:
            print(f"[Project] Failed to sync active scene: {e}")

    @classmethod
    def _auto_save(cls) -> None:
        """自动保存：仅当已有文件路径时写入（未 Save As 的项目不写盘）。"""
        if cls._project_path:
            cls._save()

    @classmethod
    def _mark_dirty(cls) -> None:
        """标记 project 有未保存的更改。"""
        cls._is_saved = False

    # ════════════════════════════════════════════════════════════
    # Resource 路径规范化 (注册 / 换根 / 保存)
    # ════════════════════════════════════════════════════════════

    @staticmethod
    def _path_key(path: str) -> str:
        """路径比较键 — 统一大小写/分隔符, 用于跨写法去重。"""
        return os.path.normcase(os.path.normpath(path)) if path else ""

    @classmethod
    def _register_resource(
        cls,
        category: str,
        file_path: str,
        id_key: str,
        resource_id: int | None,
    ) -> None:
        """注册一条资源记录。

        - 相对路径先绝对化 → 再规范化为 builtin:// 或相对当前项目目录
        - 按"真实绝对路径"去重：旧条目（绝对路径 / 旧相对路径写法）就地更新而非重复追加
        """
        if not file_path:
            return
        abs_path = file_path if os.path.isabs(file_path) else os.path.abspath(file_path)
        rel = cls._to_relative(abs_path)
        if not rel:
            return

        entries: list = cls._data.setdefault("resources", {}).setdefault(category, [])
        key = cls._path_key(abs_path)
        for idx, entry in enumerate(entries):
            existing = entry if isinstance(entry, dict) else {"path": entry}
            old_path = existing.get("path", "")
            old_abs = cls._resolve_path(old_path) if old_path else ""
            if (old_abs and cls._path_key(old_abs) == key) or old_path == rel:
                merged: dict = {"path": rel}
                rid = resource_id if resource_id is not None else existing.get(id_key)
                if rid is not None:
                    merged[id_key] = rid
                entries[idx] = merged
                cls._mark_dirty()
                return

        new_entry: dict = {"path": rel}
        if resource_id is not None:
            new_entry[id_key] = resource_id
        entries.append(new_entry)
        cls._mark_dirty()

    @classmethod
    def _denormalize_paths_to_absolute(cls) -> None:
        """将存量路径固化为绝对路径 — 必须在切换项目根 (Save As) 之前调用。

        存储中的相对路径语义是"相对于当前 .myproj 所在目录"；项目根一旦切换，
        旧相对路径将指向错误位置，因此先解析为绝对路径再换根。
        """
        if not cls._project_path:
            return
        res = cls._data.get("resources", {})
        for category in ("materials", "shaders", "textures", "meshes", "prefabs"):
            entries = res.get(category, [])
            for i, entry in enumerate(entries):
                if isinstance(entry, dict):
                    p = entry.get("path", "")
                    if p and not p.startswith("builtin://") and not os.path.isabs(p):
                        entry["path"] = cls._resolve_path(p)
                elif isinstance(entry, str) and entry and not entry.startswith("builtin://") \
                        and not os.path.isabs(entry):
                    entries[i] = cls._resolve_path(entry)
        scenes = cls._data.get("scenes", [])
        for i, sp in enumerate(scenes):
            if sp and not os.path.isabs(sp):
                scenes[i] = cls._resolve_path(sp)
        startup = cls._data.get("startup_scene", "")
        if startup and not os.path.isabs(startup):
            cls._data["startup_scene"] = cls._resolve_path(startup)

    @classmethod
    def _canonicalize_resources(cls) -> None:
        """保存前重建 resources 路径 — 真实文件统一为 builtin:// 或相对当前项目目录。

        - 旧条目里的绝对路径 / 旧项目根的相对路径 → 按当前项目根重算
        - 同一真实文件的多条记录 (abs 与 rel 混写) 合并为一条, 保留 id
        - 找不到的文件保留原写法 (不静默丢弃), builtin:// 原样保留
        """
        if not cls._project_path:
            return
        res = cls._data.setdefault("resources", {})
        id_keys = {"materials": "material_id", "prefabs": "prefab_id"}
        for category in ("materials", "shaders", "textures", "meshes", "prefabs"):
            merged: list = []
            seen: dict[str, int] = {}
            for entry in res.get(category, []):
                rel_path, rid = cls._parse_resource_entry(entry)
                if not rel_path:
                    continue
                if rel_path.startswith("builtin://"):
                    new_rel, key = rel_path, rel_path.lower()
                else:
                    abs_path = cls._resolve_path(rel_path)
                    if abs_path and os.path.isfile(abs_path):
                        new_rel = cls._to_relative(abs_path)
                        key = cls._path_key(abs_path)
                    else:
                        new_rel = rel_path
                        key = cls._path_key(abs_path or rel_path)
                id_key = id_keys.get(category)
                if key in seen:
                    idx = seen[key]
                    if id_key and rid is not None:
                        merged[idx][id_key] = rid
                    continue
                seen[key] = len(merged)
                item: dict = {"path": new_rel}
                if id_key and rid is not None:
                    item[id_key] = rid
                merged.append(item)
            res[category] = merged

    @classmethod
    def _to_relative(cls, abs_path: str) -> str:
        """绝对路径 → 项目相对路径 或 builtin:// URI。

        - 内置资源（引擎 Resource/ 目录下）→ "builtin://资源名"
        - 用户资源 → 相对于项目根目录的路径
        - 项目尚未 Save As（无 project path）→ 保留绝对路径
        """
        if not abs_path:
            return ""

        # ★ 优先判断是否为引擎内置资源
        if cls._is_builtin_resource(abs_path):
            return cls._path_to_builtin_uri(abs_path)

        if not cls._project_path:
            return abs_path  # 未保存项目 → 暂存绝对路径
        proj_dir = os.path.dirname(cls._project_path)
        try:
            return os.path.relpath(abs_path, proj_dir)
        except ValueError:
            return abs_path  # 不同盘符，保留绝对路径

    @classmethod
    def _path_to_builtin_uri(cls, abs_path: str) -> str:
        """将引擎内置资源的绝对路径转为 builtin://Name URI。

        例如: D:\\Engine\\Resource\\Meshes\\Builtin\\3D\\Cube.obj → builtin://Cube
        """
        from Application.Resource.ResourceManager import ResourceManager

        # 遍历已加载资源，找匹配路径的内置资源名
        for loaded_dict in [
            ResourceManager.loaded_mesh,
            ResourceManager.loaded_shader,
            ResourceManager.loaded_texture,
            ResourceManager.loaded_material,
            ResourceManager.loaded_prefab,
        ]:
            for rid, info in loaded_dict.items():
                # Material 是对象，其他资源是 dict，兼容两种存储格式
                if isinstance(info, dict):
                    if info.get('path') == abs_path and 'builtin_name' in info:
                        return f"builtin://{info['builtin_name']}"
                elif hasattr(info, 'builtin_name'):
                    info_path = getattr(info, '_file_path', '') or getattr(info, 'path', '')
                    if info_path == abs_path:
                        return f"builtin://{info.builtin_name}"

        # fallback: 用文件名 stem 作为名称
        return f"builtin://{os.path.splitext(os.path.basename(abs_path))[0]}"

    @classmethod
    def _get_all_resource_paths(cls) -> list[str]:
        """获取所有注册的资源路径（相对于项目根目录）。兼容新旧格式。"""
        result = []
        for category in ("materials", "shaders", "textures", "meshes", "prefabs"):
            for entry in cls._data.get("resources", {}).get(category, []):
                path = entry if isinstance(entry, str) else entry.get("path", "")
                if path:
                    result.append(path)
        return result

    @classmethod
    def _resolve_path(cls, rel_path: str) -> str:
        """相对路径 或 builtin:// URI → 绝对路径。

        - "builtin://Name" → 从引擎 Resource 目录解析
        - 绝对路径 → 直接返回
        - 相对路径 → 相对于项目根目录拼接
        """
        if not rel_path:
            return ""

        # ★ 识别 builtin:// 协议
        if rel_path.startswith("builtin://"):
            return cls._resolve_builtin_uri(rel_path)

        if os.path.isabs(rel_path):
            return rel_path
        proj_dir = os.path.dirname(cls._project_path) if cls._project_path else ""
        return os.path.join(proj_dir, rel_path)

    @classmethod
    def _resolve_builtin_uri(cls, uri: str) -> str:
        """将 builtin://Name 解析为引擎内的绝对路径。

        例如: builtin://Cube → D:\\Engine\\Resource\\Meshes\\Builtin\\3D\\Cube.obj
        """
        from Application.Resource.ResourceManager import ResourceManager

        name = uri[len("builtin://"):]
        path = ResourceManager.ResolveBuiltinPath(name)
        if path:
            return path

        # fallback: 在引擎 Resource 目录下搜索同名文件
        engine_resource = os.path.join(cls._get_engine_root(), "Resource")
        for root, dirs, files in os.walk(engine_resource):
            for f in files:
                stem = os.path.splitext(f)[0]
                if stem == name:
                    return os.path.join(root, f)

        print(f"[Project] WARNING: Cannot resolve builtin URI: {uri}")
        return ""

    @classmethod
    def _load_all_resources(cls) -> dict[int, int]:
        """加载项目引用的所有资源文件到 ResourceManager。
        
        Returns:
            {old_material_id: new_material_id} 映射，供场景加载时重映射 entity 引用。
        """
        from Application.Resource.ResourceManager import ResourceManager

        id_map: dict[int, int] = {}
        loaded_count = 0
        for category in ("materials", "shaders", "textures", "meshes", "prefabs"):
            for entry in cls._data.get("resources", {}).get(category, []):
                rel_path, old_id = cls._parse_resource_entry(entry)

                # ★ 跳过内置资源 — ResourceManager.Init() 已经加载过了
                if rel_path.startswith("builtin://"):
                    continue

                abs_path = cls._resolve_path(rel_path)
                if not os.path.isfile(abs_path):
                    print(f"[Project] WARNING: Resource not found: {abs_path}")
                    continue
                try:
                    if category == "materials":
                        # ★ 统一走 ResourceManager（shader_ref 解析 + 默认值来自 shader 注解）
                        new_id = ResourceManager.LoadMaterialFromFile(abs_path)
                        mat = ResourceManager.GetMaterial(new_id)
                        loaded_count += 1
                        if old_id is not None:
                            id_map[old_id] = new_id
                        print(f"[Project] Loaded material '{mat.name}' → #{new_id}")
                    elif category == "prefabs":
                        from Application.Core.Scene.PrefabManager import PrefabManager
                        # 跳过已加载的同名 prefab (如 builtin)
                        pdata = PrefabManager.load(abs_path)
                        if pdata is None:
                            continue
                        already_loaded = any(
                            pd.get('name') == pdata.prefab_name
                            for pd in ResourceManager.loaded_prefab.values()
                        )
                        if not already_loaded:
                            pid = ResourceManager.LoadPrefab(abs_path)
                            if pid is not None:
                                loaded_count += 1
                except Exception as e:
                    print(f"[Project] Failed to load {abs_path}: {e}")
        if loaded_count:
            print(f"[Project] Loaded {loaded_count} resources, id_map={id_map}")
        return id_map

    @classmethod
    def _parse_resource_entry(cls, entry) -> tuple[str, int | None]:
        """解析资源条目：兼容旧格式 "path" 和新格式 {"path": ..., "material_id": ...}。"""
        if isinstance(entry, dict):
            return entry.get("path", ""), entry.get("material_id")
        return entry, None  # 旧格式：纯路径字符串

    @classmethod
    def _load_all_scenes(cls, id_map: dict[int, int] | None = None) -> None:
        """加载项目文件中 scenes 列表里的所有场景到 EditorHost._scenes。"""
        from Application.Core.Scene.Scene import Scene
        from Application.Editor.EditorHost import EditorHost

        for rel_path in cls._data.get("scenes", []):
            abs_path = cls._resolve_path(rel_path)
            if not os.path.isfile(abs_path):
                print(f"[Project] WARNING: Scene not found: {abs_path}")
                continue
            # ★ 数据隔离: 拒绝工程目录之外的场景条目（历史污染/跨工程引用）
            if not cls._path_within_project(abs_path):
                print(f"[Project] WARNING: Skipped out-of-project scene entry: {rel_path}")
                continue
            try:
                scene = Scene.load_from_file(abs_path)
                # ★ 记住来源文件 — 后续 Project 保存/另存不会重复落盘到 scenes/ 自动目录
                scene._file_path = abs_path
                # ★ 重映射 material_id
                if id_map:
                    cls._remap_scene_materials(scene, id_map)
                EditorHost._scenes[scene.name] = scene
                print(f"[Project] Loaded scene: {scene.name} ({len(scene.entities)} entities)")
            except Exception as e:
                print(f"[Project] Failed to load scene {abs_path}: {e}")

    @classmethod
    def _activate_scene(cls, rel_path: str) -> None:
        """激活指定路径的场景 (设为当前编辑场景)。"""
        from Application.Editor.EditorHost import EditorHost
        abs_path = cls._resolve_path(rel_path)
        for sname, scene in EditorHost._scenes.items():
            if getattr(scene, '_file_path', '') == abs_path:
                EditorHost.switch_scene(sname)
                return
        # 场景不在 _scenes 中 → 直接加载
        cls._load_startup_scene(rel_path, None)

    @classmethod
    def _load_startup_scene(cls, rel_path: str, id_map: dict[int, int] | None = None) -> None:
        abs_path = cls._resolve_path(rel_path)
        if not os.path.isfile(abs_path):
            print(f"[Project] WARNING: Startup scene not found: {abs_path}")
            return
        from Application.Editor.EditorHost import EditorHost
        EditorHost.load_scene_from_file(abs_path)
        # ★ 重映射 entity material_id：旧 ID → 新 ID
        if id_map:
            cls._remap_entity_materials(id_map)

    @classmethod
    def _remap_scene_materials(cls, scene, id_map: dict[int, int]) -> None:
        """遍历 Scene 对象的 EntityData，将 material_id 从旧 ID 映射到新 ID。"""
        for eid, ed in scene.entities.items():
            mr = ed.components.get("MeshRenderer")
            if mr is None:
                continue
            if isinstance(mr, dict):
                old = mr.get("material_id", 0)
                if old in id_map:
                    mr["material_id"] = id_map[old]
            elif hasattr(mr, 'material_id') and mr.material_id in id_map:
                mr.material_id = id_map[mr.material_id]

    @classmethod
    def _remap_entity_materials(cls, id_map: dict[int, int]) -> None:
        """遍历所有 entity 的 MeshRenderer，将 material_id 从旧 ID 映射到新 ID。"""
        import esper
        from Application.Core.Scene.BasicComponents import MeshRenderer
        from Application.Editor.EditorHost import EditorHost

        remapped = 0
        for entity_id, mr in esper.get_component(MeshRenderer):
            if mr.material_id in id_map:
                old = mr.material_id
                mr.material_id = id_map[old]
                remapped += 1
                # ★ 通知渲染器重新注册（新 material 需要新 GPU 资源）
                _renderer = getattr(EditorHost, 'renderer', None)
                if _renderer is not None:
                    from Application.Core.Renderer.RenderCommand import EntityRegistrationCommand
                    _renderer.enqueue(EntityRegistrationCommand(entity_id, register=True))
        if remapped:
            print(f"[Project] Remapped {remapped} entity materials: {id_map}")
