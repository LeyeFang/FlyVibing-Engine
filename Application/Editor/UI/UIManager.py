import json
import os

from imgui_bundle import imgui

from Application.Core import AppIdentity
from Application.Core.FileSystem.VendorDirs import is_vendor_dir
from Application.Core.Signature import (
    COMMUNITY_PROVIDER,
    DEFAULT_PROVIDER,
    normalize_provider,
)
from Application.Editor.UI.BasePanel import BasePanel
from Application.Editor.UI.PanelStyle import apply_custom_style, theme_vec4
from Application.Editor.UI.FileDialog import FileDialog
from Application.Editor.Services.ImportService import ImportService
from Application.Editor.I18n import t

# ── 输入状态 (状态栏显示修饰键/组合键) ──
from Application.Core.Input import (
    GetModifierMask, GetHeldKeys, GetMouseButtonLabel,
)
from Application.Core.Events.Enum.InputEnum import KeyModifier, KeyButtonCode


class UIManager:
    """面板注册中心 + DockSpace 布局管理器"""

    # ============================================================
    # 类属性
    # ============================================================

    _panels: list[BasePanel] = []
    _dockspace_id: int = 0
    _dock_layout_done: bool = False
    _style_applied: bool = False

    # 默认工作区：一个右侧面板 + 四个主标签页（Scene / Resources / Node Editor / Agent）。
    # 其余面板（Settings、扩展监视器）启动时隐藏，由菜单/扩展启用路径按需打开。
    DEFAULT_PANEL_ORDER = ("Scene", "Resources", "Node Editor", "Agent")
    DEFAULT_VISIBLE_PANELS = frozenset(DEFAULT_PANEL_ORDER)
    # DockSpace 宿主占菜单栏下完整区域；面板默认停靠在其中右侧的列。
    # 保留旧名兼容: 1.0 = 宿主全宽（面板列宽度见 DEFAULT_PANEL_DOCK_FRACTION）。
    DEFAULT_DOCK_RIGHT_FRACTION: float = 1.0
    DEFAULT_PANEL_DOCK_FRACTION: float = 0.30
    _right_dock_id: int = 0

    # 底部状态栏高度 (像素)
    STATUS_BAR_HEIGHT: float = 22.0

    # 由渲染线程在 draw_all 中写入，主线程在 ImguiLayer.OnEvent 中读取
    # (x, y, w, h) — 用于判断鼠标是否落在面板区域内
    _panel_rects: list[tuple[float, float, float, float]] = []

    # ============================================================
    # 面板注册
    # ============================================================

    @classmethod
    def register(
        cls,
        panel: BasePanel
    ) -> BasePanel:
        """注册一个面板实例，触发其 on_attach 回调"""
        panel.on_attach()
        cls._panels.append(panel)
        return panel

    @classmethod
    def find(
        cls,
        name: str
    ) -> BasePanel | None:
        """按名称查找已注册的面板"""
        for p in cls._panels:
            if p.name == name:
                return p
        return None

    @classmethod
    def unregister(
        cls,
        panel: BasePanel
    ) -> bool:
        """移除一个已注册面板（触发 on_detach 回调）。返回是否成功移除。"""
        try:
            cls._panels.remove(panel)
        except ValueError:
            return False
        try:
            panel.on_detach()
        except Exception:  # noqa: BLE001
            pass
        return True

    # ============================================================
    # 每帧绘制
    # ============================================================

    @classmethod
    def reapply_style(cls) -> None:
        """从 EditorSettings 读取当前主题/圆角/线宽并立即应用（支持热切换）。"""
        from Application.Editor.EditorSettings import EditorSettings
        apply_custom_style(
            theme_id=str(EditorSettings.get("ui.theme")),
            rounding=float(EditorSettings.get("ui.rounding")),
            border_size=float(EditorSettings.get("ui.border_size")),
        )
        if imgui.get_current_context() is not None:
            cls._style_applied = True

    @classmethod
    def draw_all(
        cls
    ) -> None:
        """每帧由 ImguiLayer 调用：菜单栏 → 右侧 DockSpace → 各面板"""
        # 首次运行时应用自定义主题
        if not cls._style_applied:
            cls.reapply_style()

        # ── 主视口 / 菜单栏 ──
        # begin_main_menu_bar 自己创建 ##MainMenuBar 窗口；不再套一层全屏
        # MainDockSpace（全屏窗口会挡住右侧面板的 tab 命中，导致标签点不动）。
        cls._draw_menu_bar()

        # 菜单栏绘制后 main viewport 的 work_pos/work_size 已经让出菜单高度。
        viewport = imgui.get_main_viewport()
        content_top = viewport.work_pos.y
        content_h = max(1.0, viewport.work_size.y - cls.STATUS_BAR_HEIGHT)

        # ── 菜单栏下完整 DockSpace ──
        # 不再只占右侧 1/3；整块工作区交给 dock host，面板可自由拆分/停靠。
        right_w = viewport.work_size.x * cls.DEFAULT_DOCK_RIGHT_FRACTION
        right_pos = imgui.ImVec2(
            viewport.work_pos.x + viewport.work_size.x - right_w,
            content_top,
        )

        first_layout = not cls._dock_layout_done
        if first_layout:
            # 启动工作区只保留三个主标签页；Settings 等内置面板默认关闭。
            # ★ 扩展面板**不在此列**（2026-11-13）: 它们自己的可见性由
            #   `ExtensionManager._restore_panel_intents` 按持久意图恢复，而这一帧
            #   发生在扩展扫描**之后** —— 以前它把刚恢复的面板又按下去，现在还会
            #   把 intent 写成 false（用户「上次开着」的选择被静默抹掉）。
            #   判定用 `ext_id` 而不是 import ExtensionPanel（避免 UI ↔ Extensions 循环）。
            for panel in cls._panels:
                if panel.name in cls.DEFAULT_VISIBLE_PANELS:
                    continue
                if getattr(panel, "ext_id", ""):
                    continue
                panel.visible = False

        right_flags = (
            imgui.WindowFlags_.no_title_bar
            | imgui.WindowFlags_.no_resize
            | imgui.WindowFlags_.no_move
            | imgui.WindowFlags_.no_collapse
            | imgui.WindowFlags_.no_saved_settings
            | imgui.WindowFlags_.no_nav_focus
            | imgui.WindowFlags_.no_bring_to_front_on_focus
            | imgui.WindowFlags_.no_scrollbar
            | imgui.WindowFlags_.no_scroll_with_mouse
            | imgui.WindowFlags_.no_docking
        )
        imgui.set_next_window_pos(right_pos)
        imgui.set_next_window_size(imgui.ImVec2(right_w, content_h))
        imgui.push_style_var(imgui.StyleVar_.window_padding, imgui.ImVec2(0, 0))
        imgui.push_style_color(imgui.Col_.window_bg, imgui.ImVec4(0, 0, 0, 0))
        imgui.begin("##MainDockHost", None, right_flags)
        imgui.pop_style_var()
        imgui.pop_style_color()
        right_dockspace_id = imgui.get_id("##MainDockSpace")
        cls._right_dock_id = right_dockspace_id
        cls._dockspace_id = right_dockspace_id
        imgui.dock_space(right_dockspace_id, (0.0, 0.0),
                         imgui.DockNodeFlags_.none)
        if first_layout and cls.DEFAULT_PANEL_DOCK_FRACTION < 0.999:
            # 完整 DockSpace 的右侧拆出一列，三个主面板默认以标签页停靠
            # 在这里；左侧 central node 保持空白/透明，3D 视口可见。
            try:
                split = imgui.internal.dock_builder_split_node(
                    right_dockspace_id, imgui.Dir_.right,
                    cls.DEFAULT_PANEL_DOCK_FRACTION)
                cls._right_dock_id = int(split.id_at_dir)
                imgui.internal.dock_builder_finish(right_dockspace_id)
            except Exception as e:  # noqa: BLE001 — 旧 ImGui 回退到根节点
                print(f"[UI] default right dock split failed: {e!r}")
                cls._right_dock_id = right_dockspace_id
        imgui.end()
        cls._dock_layout_done = True

        # ── 依次绘制所有可见面板 (快照迭代: 面板可能在处理链上被注销) ──
        # 默认三标签页按 DEFAULT_PANEL_ORDER 排序，不依赖注册顺序；扩展/其他
        # 面板保持原注册顺序排在后面。
        panels = list(cls._panels)
        by_name = {p.name: p for p in panels}
        ordered = [by_name[n] for n in cls.DEFAULT_PANEL_ORDER if n in by_name]
        ordered += [p for p in panels if p.name not in cls.DEFAULT_VISIBLE_PANELS]
        ph = cls._phases()
        cls._panel_rects.clear()
        for panel in ordered:
            if panel.visible:
                # 首帧用 set_next_window_dock_id 显式把三个主面板放到同一个
                # 右侧节点；比按窗口标题名 DockBuilderDockWindow 更可靠（标题
                # 会随语言变化，但窗口 dock 目标不会）。
                if first_layout and panel.name in cls.DEFAULT_VISIBLE_PANELS \
                        and cls._right_dock_id:
                    imgui.set_next_window_dock_id(
                        cls._right_dock_id, imgui.Cond_.always)
                with ph.phase(f"panel.{panel.name}"):
                    expanded = panel.begin_panel()
                    # 📸 无论展开还是折叠，都记录窗口矩形，防止摄像头穿透
                    pos = imgui.get_window_pos()
                    size = imgui.get_window_size()
                    cls._panel_rects.append((pos.x, pos.y, size.x, size.y))
                    if expanded:
                        panel.draw()
                    panel.end_panel()

        # ── 渲染文件对话框 (在 DockSpace 外部, 独立窗口) ──
        with ph.phase("panel.__filedialog"):
            FileDialog.render()

        # ── 底部状态栏 ──
        with ph.phase("panel.__statusbar"):
            cls._draw_status_bar()

    @classmethod
    def _phases(cls):
        """分相计时器（无 Engine 时为零成本空对象）。"""
        try:
            from Application.Editor.EditorHost import EditorHost
            return EditorHost._get_profiler().phases
        except Exception:      # noqa: BLE001
            from Application.Core.Stats.PhaseProfiler import NULL_SCOPE
            return NULL_SCOPE

    # ============================================================
    # Project 菜单回调
    # ============================================================

    @classmethod
    def _on_new_project(cls) -> None:
        """创建新项目 → 清空当前场景，恢复到默认状态。"""
        from Application.Editor.ProjectManager import ProjectManager
        from Application.Editor.EditorHost import EditorHost

        # 0. 清空旧场景注册表
        EditorHost._scenes.clear()
        EditorHost._active_scene = None

        # 1. 清空 esper 数据库
        import esper
        try:
            esper.clear_database()
        except Exception:
            pass

        # 2. 重置 SceneManager 追踪数据
        scene_mgr = EditorHost.scene
        if scene_mgr is not None:
            with scene_mgr._entities_lock:
                scene_mgr.entities.clear()
                scene_mgr._entity_names.clear()
                scene_mgr._entity_parent.clear()
                scene_mgr._editor_visible.clear()
                scene_mgr.scene_camera = None
                scene_mgr.scene_camera_id = None

        # 3. 重新创建默认实体（cameras + cube）
        scene_mgr.cam_mgr.create_defaults(scene_mgr)
        from Application.Core.Scene.SceneManager import SceneManager
        SceneManager._create_default_cube(scene_mgr)

        # 4. 清空渲染器命令队列 + 可见集合 + 注册新实体
        renderer = getattr(EditorHost, 'renderer', None)
        if renderer is not None:
            # 清空待处理命令（避免旧 entity 的注册命令被执行）
            if hasattr(renderer, '_command_queue') and renderer._command_queue is not None:
                renderer._command_queue.dequeue_all()
            # 清空可见集合
            if hasattr(renderer, '_resources') and hasattr(renderer._resources, '_visible_entities'):
                renderer._resources._visible_entities.clear()
            # 清空已注册 entity（旧 VAO 引用）
            if hasattr(renderer, 'registered_entities'):
                renderer.registered_entities.clear()
            # 注册默认实体
            from Application.Core.Renderer.RenderCommand import EntityRegistrationCommand
            for eid_str in list(scene_mgr.entities.keys()):
                renderer.enqueue(EntityRegistrationCommand(int(eid_str), register=True))

        # 5. 创建新 Project（仅内存）
        ProjectManager.create_new("Untitled")
        # ★ 主线程安全同步窗口标题
        ProjectManager._update_window_title()

        # 6. 重置视口到 3D
        try:
            from Application.Editor.UI.controllers.ViewportController import ViewportController
            ViewportController.switch_to_3d()
        except Exception:
            pass

        # 7. 清除选中
        try:
            from Application.Editor.UI.controllers.SelectionController import SelectionController
            SelectionController.clear()
        except Exception:
            pass

        print("[Project] New project created — all states reset to defaults")

    @classmethod
    def _on_open_project(cls) -> None:
        """打开已有项目 → 弹出打开对话框。"""
        from Application.Editor.UI.FileDialog import FileDialog
        FileDialog.open_project(
            callback=lambda p: cls._do_open_project(p),
        )

    @classmethod
    def _do_open_project(cls, path: str) -> None:
        if not path:
            return
        from Application.Editor.ProjectManager import ProjectManager
        ProjectManager.open_project(path)

    # ── Examples ──────────────────────────────────────────────

    @classmethod
    def _example_dirs(cls) -> list[str]:
        """示例工程目录：官方 Examples / 测试夹具 / 用户注入目录。

        社区示例必须放在用户数据目录（`%APPDATA%/FlyVibingEngine/examples`）或
        `FVE_EXAMPLES_DIR` / 旧 `MGE_EXAMPLES_DIR` 指向的目录，不能写进仓库
        `Examples/`，否则会污染主线发布。
        """
        repo = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))))
        user_root = AppIdentity.env_get("EXAMPLES_DIR") or AppIdentity.data_dir("examples")
        roots = [
            os.path.join(repo, "Examples"),
            os.path.join(repo, "Test", "TestProject", "Examples"),
            user_root,
        ]
        # 扩展贡献的示例根目录（enable 时 register，disable/unload 时移除）
        try:
            from Application.Editor.Extensions.ExtensionExamples import ExtensionExamplesRegistry
            roots.extend(item["root"] for item in ExtensionExamplesRegistry.roots())
        except Exception:  # noqa: BLE001 — 无扩展环境/导入失败时保持三处扫描
            pass
        seen: set[str] = set()
        unique: list[str] = []
        for root in roots:
            key = os.path.normcase(os.path.abspath(root))
            if key not in seen:
                seen.add(key)
                unique.append(root)
        return unique

    _EXAMPLE_SCAN_MAX_DEPTH = 4
    _EXAMPLE_SKIP_DIRS = frozenset({
        "dist", "output", "build", "assets", "scenes", "_runs", "_archive",
    })

    @classmethod
    def _skip_example_dir(cls, name: str) -> bool:
        """Example 目录树遍历时跳过的子目录（dot 目录 / vendor / 工程资产或产物）。"""
        if not name or name.startswith(".") or is_vendor_dir(name):
            return True
        return name.lower() in cls._EXAMPLE_SKIP_DIRS

    @classmethod
    def _scan_example_dir(
        cls,
        directory: str,
        depth: int = 0,
        max_depth: int = _EXAMPLE_SCAN_MAX_DEPTH,
    ) -> list[dict]:
        """递归扫描单个 Example 根目录，构建菜单节点列表（project / menu）。"""
        if not os.path.isdir(directory):
            return []
        try:
            entries = sorted(os.listdir(directory))
        except OSError:
            return []

        folder_name = os.path.basename(os.path.abspath(directory)) if depth > 0 else ""
        direct_projs: list[dict] = []
        for name in entries:
            path = os.path.join(directory, name)
            if os.path.isfile(path) and name.lower().endswith(".myproj"):
                if not cls._is_extension_injected(path):
                    direct_projs.append({
                        "kind": "project",
                        "label": os.path.splitext(name)[0],
                        "folder": folder_name,
                        "path": path,
                        "provider": cls._example_provider(path),
                    })

        # 含 .myproj 的非根子目录直接作为工程叶节点，不再向 Assets/scenes 等下钻。
        if depth > 0 and direct_projs:
            return direct_projs

        items: list[dict] = list(direct_projs)
        if depth >= max_depth:
            return items

        for name in entries:
            sub = os.path.join(directory, name)
            if not os.path.isdir(sub) or cls._skip_example_dir(name):
                continue
            children = cls._scan_example_dir(sub, depth + 1, max_depth)
            if not children:
                continue
            # 传统 <root>/<Project>/<Project>.myproj 扁平结构保持在当前层级直接展开，
            # 不为单个工程外包一层冗余子菜单。
            sub_key = os.path.normcase(os.path.abspath(sub))
            if all(
                ch.get("kind") == "project"
                and os.path.normcase(os.path.dirname(os.path.abspath(str(ch.get("path") or ""))))
                == sub_key
                for ch in children
            ):
                items.extend(children)
            else:
                items.append({
                    "kind": "menu",
                    "label": name,
                    "children": children,
                })
        return items

    @classmethod
    def _merge_example_trees(cls, nodes: list[dict]) -> list[dict]:
        """合并同名目录分支、按绝对路径去重、同层同名同 provider 加目录前缀并排序。"""
        menus: dict[str, dict] = {}
        raw_projects: list[dict] = []
        seen_paths: set[str] = set()

        for node in nodes:
            kind = node.get("kind")
            if kind == "menu":
                label = str(node.get("label") or "")
                if not label:
                    continue
                key = label.lower()
                if key not in menus:
                    menus[key] = {"kind": "menu", "label": label, "children": []}
                menus[key]["children"].extend(node.get("children") or [])
            elif kind == "project":
                path = str(node.get("path") or "")
                if not path:
                    continue
                norm = os.path.normcase(os.path.abspath(path))
                if norm in seen_paths:
                    continue
                seen_paths.add(norm)
                raw_projects.append(dict(node))

        merged_menus: list[dict] = []
        for entry in sorted(menus.values(), key=lambda m: m["label"].lower()):
            children = cls._merge_example_trees(entry["children"])
            if children:
                merged_menus.append({
                    "kind": "menu",
                    "label": entry["label"],
                    "children": children,
                })

        counts: dict[tuple[str, str], int] = {}
        for item in raw_projects:
            k = (str(item.get("label") or "").lower(), str(item.get("provider") or "").lower())
            counts[k] = counts.get(k, 0) + 1

        projects: list[dict] = []
        for item in raw_projects:
            k = (str(item.get("label") or "").lower(), str(item.get("provider") or "").lower())
            folder = str(item.get("folder") or "")
            label = str(item.get("label") or "")
            shown = f"{folder}/{label}" if counts.get(k, 0) > 1 and folder else label
            projects.append({**item, "label": shown})
        projects.sort(key=lambda p: (str(p.get("label") or "").lower(),
                                     str(p.get("provider") or "").lower()))
        return merged_menus + projects

    @classmethod
    def _example_menu_tree(cls) -> list[dict]:
        """扫描全部示例根目录并合并为级联菜单树（menu + project 节点）。"""
        raw: list[dict] = []
        for root in cls._example_dirs():
            raw.extend(cls._scan_example_dir(root, depth=0, max_depth=cls._EXAMPLE_SCAN_MAX_DEPTH))
        return cls._merge_example_trees(raw)

    @classmethod
    def _example_projects(cls) -> list[tuple[str, str]]:
        """返回 [(显示名, .myproj 绝对路径)]，支持单层与多级级联目录中的全部示例。"""
        out: list[tuple[str, str]] = []

        def _collect(nodes: list[dict]) -> None:
            for node in nodes:
                if node.get("kind") == "project":
                    out.append((str(node.get("label") or ""), str(node.get("path") or "")))
                elif node.get("kind") == "menu":
                    _collect(node.get("children") or [])

        _collect(cls._example_menu_tree())
        return sorted(out, key=lambda item: item[0].lower())

    @staticmethod
    def _example_provider(path: str) -> str:
        """Read an Example provider signature (`.myproj.provider`/`author`)."""
        repo = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))))
        official_root = os.path.abspath(os.path.join(repo, "Examples"))
        test_root = os.path.abspath(os.path.join(repo, "Test", "TestProject", "Examples"))
        abs_path = os.path.abspath(path)
        if abs_path.startswith(official_root + os.sep):
            default = DEFAULT_PROVIDER
        elif abs_path.startswith(test_root + os.sep):
            default = "@Test"
        else:
            default = COMMUNITY_PROVIDER
            try:
                from Application.Editor.Extensions.ExtensionExamples import ExtensionExamplesRegistry
                default = ExtensionExamplesRegistry.provider_for_path(abs_path) or default
            except Exception:  # noqa: BLE001 — 无扩展环境时按用户示例处理
                pass
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return default
        if not isinstance(data, dict):
            return default
        return normalize_provider(
            data.get("provider") or data.get("signature") or data.get("author"),
            default=default,
        )

    @staticmethod
    def _is_extension_injected(proj_path: str) -> bool:
        """跳过已被扩展根目录覆盖的旧式注入副本。

        兼容 v0.9.x 扩展把 `<ext>/Examples/<Name>/` 复制到用户示例目录并写
        `.injected.json` 的做法：只要 `source` 仍位于已登记的扩展根目录内，就
        以扩展目录为准，避免菜单出现两份同名同签名的示例。扩展停用后根目录
        注销，用户目录中的副本（若未被扩展清理）仍可按普通用户示例显示。
        """
        marker = os.path.join(os.path.dirname(os.path.abspath(proj_path)), ".injected.json")
        try:
            with open(marker, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return False
        if not isinstance(data, dict):
            return False
        source = str(data.get("source") or "")
        if not source or not os.path.exists(source):
            return False
        try:
            from Application.Editor.Extensions.ExtensionExamples import ExtensionExamplesRegistry
            return ExtensionExamplesRegistry.contains_path(source)
        except Exception:  # noqa: BLE001
            return False

    @classmethod
    def _count_example_projects_in_root(
        cls,
        directory: str,
        depth: int = 0,
        max_depth: int = _EXAMPLE_SCAN_MAX_DEPTH,
    ) -> int:
        """递归统计未启用扩展 `Examples/` 目录下的 `.myproj` 数（与菜单树规则一致）。"""
        if not os.path.isdir(directory):
            return 0
        try:
            entries = sorted(os.listdir(directory))
        except OSError:
            return 0
        direct = sum(
            1 for name in entries
            if name.lower().endswith(".myproj")
            and os.path.isfile(os.path.join(directory, name))
        )
        if depth > 0 and direct > 0:
            return direct
        total = direct
        if depth < max_depth:
            for name in entries:
                sub = os.path.join(directory, name)
                if os.path.isdir(sub) and not cls._skip_example_dir(name):
                    total += cls._count_example_projects_in_root(sub, depth + 1, max_depth)
        return total

    @classmethod
    def _disabled_example_hints(cls) -> list[tuple[str, int, str]]:
        """已安装但**未启用**的扩展里带 `Examples/` 的 → [(显示名, 项目数, ext_id)]。

        背景: 扩展示例只有在扩展**启用**时才登记进
        `ExtensionExamplesRegistry`。扩展停着时菜单什么都不显示，作者会以为
        "示例注入失败"。这里把"它其实有示例，只是没启用"直接说出来。
        """
        try:
            from Application.Editor.Extensions.ExtensionManager import ExtensionManager
            ExtensionManager.ensure_init()
            rows = ExtensionManager.list_infos()
        except Exception:  # noqa: BLE001 — 无扩展环境/异常 → 不提示
            return []
        out: list[tuple[str, int, str]] = []
        for row in rows:
            if row.get("enabled") or not row.get("loadable"):
                continue
            root = os.path.join(str(row.get("dir") or ""), "Examples")
            if not os.path.isdir(root):
                continue
            count = cls._count_example_projects_in_root(root)
            if count:
                out.append((str(row.get("name") or row.get("id")), count,
                            str(row.get("id") or "")))
        return out

    @classmethod
    def _draw_disabled_example_hints(cls) -> None:
        """`Open Example` 底部的灰字提示：`<扩展> — 3 examples（扩展未启用）` + 一键启用。"""
        hints = cls._disabled_example_hints()
        if not hints:
            return
        imgui.separator()
        for name, count, ext_id in hints:
            imgui.text_disabled(t("menu.file.example_disabled", name=name, count=count))
            if imgui.menu_item(t("menu.file.example_enable", name=name)
                               + "##enable_ext_" + ext_id, "", False, True)[0]:
                try:
                    from Application.Editor.Extensions.ExtensionManager import ExtensionManager
                    ExtensionManager.enable(ext_id)
                except Exception as e:  # noqa: BLE001 — 启用失败不拖垮菜单
                    print(f"[Extensions] enable {ext_id} failed: {e!r}")

    @staticmethod
    def _draw_example_menu_item(label: str, provider: str, path: str) -> bool:
        """Project name + muted provider, e.g. ``MI @Official`` (not right-aligned)."""
        imgui.push_id(path)
        label_w = max(1.0, imgui.calc_text_size(label).x)
        clicked, _ = imgui.selectable(
            f"{label}##example_item", False, 0, imgui.ImVec2(label_w, 0.0))
        imgui.same_line(0.0, 0.0)
        imgui.text_disabled(f" {provider}")
        imgui.pop_id()
        return bool(clicked)

    @classmethod
    def _draw_example_tree(cls, nodes: list[dict], prefix: str = "") -> None:
        """递归渲染 `File ▸ Open Example` 级联目录树。"""
        for node in nodes:
            kind = node.get("kind")
            if kind == "menu":
                label = str(node.get("label") or "")
                if not label:
                    continue
                key = f"{prefix}/{label}"
                if imgui.begin_menu(f"{label}##example_dir_{key}"):
                    cls._draw_example_tree(node.get("children") or [], key)
                    imgui.end_menu()
            elif kind == "project":
                path = str(node.get("path") or "")
                if not path:
                    continue
                label = str(node.get("label") or "")
                provider = str(node.get("provider") or "") or cls._example_provider(path)
                if cls._draw_example_menu_item(label, provider, path):
                    cls._do_open_project(path)
                    imgui.close_current_popup()

    @classmethod
    def _on_save_project(cls) -> None:
        from Application.Editor.ProjectManager import ProjectManager
        ProjectManager.save_project()

    @classmethod
    def _on_save_as_project(cls) -> None:
        """另存为 → 弹出保存对话框。"""
        from Application.Editor.UI.FileDialog import FileDialog
        from Application.Editor.ProjectManager import ProjectManager
        default_name = f"{ProjectManager.get_project_name()}.myproj"
        FileDialog.save_project(
            callback=lambda p: cls._do_save_as_project(p),
            default_name=default_name,
        )

    @classmethod
    def _do_save_as_project(cls, path: str) -> None:
        if not path:
            return
        from Application.Editor.ProjectManager import ProjectManager
        ProjectManager.save_project_as(path)

    @classmethod
    def _on_export_project(cls) -> None:
        """导出 → 打开目标文件夹选择对话框（非阻塞；选中目录下创建 <项目名>/）。"""
        from Application.Editor.ProjectManager import ProjectManager
        if not ProjectManager.get_project_path():
            print("[Export] Save the project first — File -> Save Project As...")
            return
        start = os.path.dirname(ProjectManager.get_project_path())
        FileDialog.open_export_dir(
            callback=lambda p: cls._do_export_project(p),
            start_dir=start,
        )

    @classmethod
    def _do_export_project(cls, target_dir: str) -> None:
        """FileDialog 回调：执行自包含工程导出（项目 + 场景 + 资源，路径全部相对化）。"""
        if not target_dir:
            return
        from Application.Editor.ProjectManager import ProjectManager
        ProjectManager.export_project_bundle(target_dir)

    @classmethod
    def _on_exit(cls) -> None:
        """退出应用 — 通过 WindowCloseEvent 走与关闭窗口相同的逻辑。"""
        from Application.Core.Events.WindowEvent import WindowCloseEvent
        from Application.Editor.EditorHost import EditorHost
        WindowCloseEvent.Pack(engine=EditorHost)

    # ============================================================
    # 菜单栏（独立 BeginMainMenuBar 窗口）
    # ============================================================

    @classmethod
    def _draw_menu_bar(
        cls
    ) -> None:
        """绘制顶层菜单栏；由 begin_main_menu_bar 自己创建窗口。"""
        if imgui.begin_main_menu_bar():

            # ── File 菜单 ──
            if imgui.begin_menu(t("menu.file.title"), True):
                if imgui.menu_item(t("menu.file.new_project"), "", False, True)[0]:
                    cls._on_new_project()
                if imgui.menu_item(t("menu.file.open_project"), "", False, True)[0]:
                    cls._on_open_project()
                example_tree = cls._example_menu_tree()
                if imgui.begin_menu(t("menu.file.open_example")):
                    cls._draw_example_tree(example_tree)
                    cls._draw_disabled_example_hints()
                    imgui.end_menu()
                imgui.separator()
                from Application.Editor.ProjectManager import ProjectManager
                has_path = bool(ProjectManager.is_open() and ProjectManager.get_project_dir())
                if not has_path:
                    imgui.begin_disabled(True)
                if imgui.menu_item(t("menu.file.save_project"), "Ctrl+S", False, True)[0]:
                    cls._on_save_project()
                if not has_path:
                    imgui.end_disabled()
                if imgui.menu_item(t("menu.file.save_project_as"), "Ctrl+Shift+S", False, True)[0]:
                    cls._on_save_as_project()
                imgui.separator()
                if imgui.menu_item(t("menu.file.export"), "", False, True)[0]:
                    cls._on_export_project()
                imgui.separator()
                if imgui.menu_item(t("menu.file.exit"), "Alt+F4", False, True)[0]:
                    cls._on_exit()
                imgui.end_menu()

            # ── Edit 菜单 ──
            if imgui.begin_menu(t("menu.edit.title"), True):
                if imgui.menu_item(t("menu.edit.undo"), "Ctrl+Z", False, False)[0]:
                    pass
                if imgui.menu_item(t("menu.edit.redo"), "Ctrl+Y", False, False)[0]:
                    pass
                imgui.separator()
                if imgui.menu_item(t("menu.edit.preferences"), "", False, True)[0]:
                    from Application.Editor.UI.panels.SettingsPanel import SettingsPanel
                    SettingsPanel.open()
                imgui.end_menu()

            # ── View 菜单：切换面板可见性（动态枚举 — 扩展窗口自动纳入） ──
            if imgui.begin_menu(t("menu.view.title"), True):
                for panel in list(cls._panels):
                    pname = str(panel.name or "")
                    if not pname or pname.startswith("##"):
                        continue
                    label = t(panel.title_key) if getattr(panel, "title_key", "") else pname
                    _, panel.visible = imgui.menu_item(
                        label, "", panel.visible, True
                    )
                imgui.end_menu()

            # ── Extensions 菜单：扩展启停 / 增量扫描入口 ──
            from Application.Editor.Extensions.ExtensionMenu import draw_extensions_menu
            draw_extensions_menu()

            # ── Help 菜单 ──
            if imgui.begin_menu(t("menu.help.title"), True):
                # Hot Keys — 只读热键总表（数据源 = Core/Input/Hotkeys 注册表，与 CLI 同源）
                if imgui.menu_item(t("menu.help.hotkeys"), "", False, True)[0]:
                    from Application.Editor.UI.panels.HotkeysPanel import open_hotkeys_panel
                    open_hotkeys_panel()
                imgui.separator()
                if imgui.menu_item(t("menu.help.about"), "", False, True)[0]:
                    pass
                imgui.end_menu()

            imgui.end_main_menu_bar()

    # ============================================================
    # 状态栏
    # ============================================================

    @classmethod
    def _draw_status_bar(cls) -> None:
        """绘制底部状态栏 — 显示当前修饰键/组合键/鼠标按键状态。"""
        viewport = imgui.get_main_viewport()
        bar_y = viewport.work_pos.y + viewport.work_size.y - cls.STATUS_BAR_HEIGHT

        imgui.set_next_window_pos(imgui.ImVec2(viewport.work_pos.x, bar_y))
        imgui.set_next_window_size(imgui.ImVec2(viewport.work_size.x, cls.STATUS_BAR_HEIGHT))

        imgui.push_style_var(imgui.StyleVar_.window_rounding, 0.0)
        imgui.push_style_var(imgui.StyleVar_.window_border_size, 0.0)
        imgui.push_style_var(imgui.StyleVar_.window_padding, imgui.ImVec2(10, 3))
        imgui.push_style_color(imgui.Col_.window_bg, theme_vec4("menubar", 1.00))

        window_flags = (
            imgui.WindowFlags_.no_title_bar
            | imgui.WindowFlags_.no_collapse
            | imgui.WindowFlags_.no_resize
            | imgui.WindowFlags_.no_move
            | imgui.WindowFlags_.no_bring_to_front_on_focus
            | imgui.WindowFlags_.no_nav_focus
            | imgui.WindowFlags_.no_scrollbar
            | imgui.WindowFlags_.no_scroll_with_mouse
        )

        imgui.begin("##StatusBar", False, window_flags)

        # ── 左下: 输入状态文字 ──
        status_text = cls._build_input_status_text()
        if status_text:
            imgui.text(status_text)

        # ── 右下: 可扩展 (FPS / 实体数 / ...) ──
        # (预留)

        imgui.end()
        imgui.pop_style_color()
        imgui.pop_style_var(3)

    @staticmethod
    def _build_input_status_text() -> str:
        """构造状态栏左下角的输入状态文字。

        格式示例:
            "Ctrl"
            "Shift"
            "Ctrl + Shift"
            "Ctrl + G"
            "Shift + Mouse Button 1"
            "Ctrl + Shift + Mouse Button 1"
        """
        mod_mask = GetModifierMask()
        held_keys = GetHeldKeys()
        mouse_label = GetMouseButtonLabel()

        parts: list[str] = []

        # ── 修饰键部分 ──
        if mod_mask & KeyModifier.CTRL:
            parts.append("Ctrl")
        if mod_mask & KeyModifier.SHIFT:
            parts.append("Shift")
        if mod_mask & KeyModifier.ALT:
            parts.append("Alt")

        # ── 普通按键部分 (取第一个非修饰键) ──
        if held_keys:
            key_name = KeyButtonCode[held_keys[0]]  # 枚举名称, 如 "G", "Space", "F1"
            parts.append(key_name)
        elif mouse_label:
            # ── 鼠标按键部分 (仅在无普通按键时显示) ──
            parts.append(mouse_label)

        if not parts:
            return ""

        return " + ".join(parts)

    # ============================================================
    # 工具方法
    # ============================================================

    @classmethod
    def toggle_panel(
        cls,
        name: str
    ) -> None:
        """切换指定面板的可见性"""
        panel = cls.find(name)
        if panel:
            panel.visible = not panel.visible
