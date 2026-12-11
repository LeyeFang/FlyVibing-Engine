"""
EditorImguiLayer — ImGui 上下文 + 字体 + Backend + 面板（从 EditorLayer 拆分）。

职责:
  - ImGui 上下文创建/销毁
  - 字体加载 (含 Font Awesome 6 图标)
  - GLFW + OpenGL3 Backend 初始化
  - UI 面板注册
  - OnRender: ImGui 帧绘制

设计:
  - 必须在 EditorLayer 之前 OnAttach（EditorLayer 依赖 ImGui 上下文）
  - 零 EditorLayer 依赖 — 仅依赖 imgui_bundle + UIManager
"""

from __future__ import annotations
import ctypes
import os

from imgui_bundle import imgui

from Application.Core.Layers.Layer import Layer
from Application.Core.Events.Event import Event
from Application.Editor.EditorHost import EditorHost
from Application.Editor.UI.UIManager import UIManager
from Application.Editor.UI.panels import (ScenePanel, SettingsPanel, NodeEditorPanel,
                                          ResourcePanel, HotkeysPanel, AgentPanel)


class EditorImguiLayer(Layer):
    """ImGui 层 — 管理 ImGui 生命周期与帧渲染。"""

    FONT_SIZE: float = 17
    FONT_CANDIDATES: list[str] = [
        "Resource/Fonts/Roboto-Regular.ttf",
        "Resource/Fonts/Inter-Regular.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ]
    # CJK 兜底候选（旧目录未声明 `_meta.fonts` 时使用；正常路径见 I18n.font_candidates）
    CJK_FONT_CANDIDATES: list[str] = [
        "C:/Windows/Fonts/msyh.ttc",            # 微软雅黑（Windows）
        "/System/Library/Fonts/PingFang.ttc",  # 苹方（macOS）
        "C:/Windows/Fonts/simhei.ttf",          # 黑体（Windows 兜底）
    ]

    _config_dir: str = ""
    _panels_registered: bool = False

    # ════════════════════════════════════════════════════════════
    # 生命周期
    # ════════════════════════════════════════════════════════════

    @classmethod
    def OnAttach(cls):
        """初始化 ImGui — 上下文、字体、Backend、UI 面板。"""
        super().OnAttach()

        imgui.create_context()
        cls._config_dir = os.path.join(os.path.dirname(__file__), "..", "Config")
        os.makedirs(cls._config_dir, exist_ok=True)

        io = imgui.get_io()
        io.config_flags |= imgui.ConfigFlags_.docking_enable
        io.set_ini_filename("")

        cls._load_fonts()

        # 编辑器设置（字号 / 语言）— 载入并全量应用（装配阶段, 渲染线程尚未使用 style）
        from Application.Editor.EditorSettings import EditorSettings
        EditorSettings.load()
        EditorSettings.apply_all()

        editor_window = EditorHost.get_editor_window()
        window_address = ctypes.cast(editor_window.glfw_window, ctypes.c_void_p).value
        imgui.backends.glfw_init_for_opengl(window_address, True)
        imgui.backends.opengl3_init("#version 440 core")

        w, h = editor_window.GetSize()
        io.display_size = (float(w), float(h))

        cls._init_ui_panels()

        # ── 启动时自动创建新 Project ──
        from Application.Editor.ProjectManager import ProjectManager
        if not ProjectManager.is_open():
            ProjectManager.create_new("Untitled")

    @classmethod
    def OnDetach(cls):
        """关闭 ImGui 后端 (需在 GL 上下文有效时调用)。"""
        imgui.backends.opengl3_shutdown()
        imgui.backends.glfw_shutdown()
        imgui.destroy_context()

    @classmethod
    def OnUpdate(cls):
        pass

    @classmethod
    def OnEvent(cls, event: Event) -> None:
        pass

    @classmethod
    def OnRender(cls):
        """ImGui 帧绘制 — new_frame → draw → render。

        分相（1.2）刻意把 **构建 draw list**（Python）与 **提交 GPU**（C++）
        分开：`imgui.panels` 是我们可以优化/并行的那部分，`imgui.submit`
        基本只能在渲染线程串行。两着混在一起时，21.5 ms 到底谁占的说不清。
        """
        if imgui.get_current_context() is None:
            return
        ph = cls._phases()
        # 设置变更应用点（渲染线程帧首 — style 是渲染线程资产; 见 EditorSettings 线程模型）
        from Application.Editor.EditorSettings import EditorSettings
        with ph.phase("imgui.settings"):
            EditorSettings.apply_pending()
        with ph.phase("imgui.new_frame"):
            imgui.backends.glfw_new_frame()
            imgui.backends.opengl3_new_frame()
            # agent 输入注入必须位于 backend 之后：否则真实鼠标状态会覆盖
            # ui.mouse/ui.click 的目标坐标（见 LiveCommandServer.apply_input）。
            try:
                from Application.Editor.Services.LiveCommandServer import LiveCommandServer
                LiveCommandServer.apply_input()
            except Exception:  # noqa: BLE001 — 无 live server/无头测试跳过
                pass
            imgui.new_frame()
        # ── 热键派发（注册表 = 唯一事实源；文本框聚焦时自动让路）──
        with ph.phase("imgui.hotkeys"):
            from Application.Editor.HotkeyDispatch import poll as _poll_hotkeys
            _poll_hotkeys()
        with ph.phase("imgui.panels"):
            UIManager.draw_all()
        with ph.phase("imgui.submit"):
            imgui.render()
            imgui.backends.opengl3_render_draw_data(imgui.get_draw_data())

    @classmethod
    def _phases(cls):
        """本引擎的分相计时器（无 Engine / 未初始化时为零成本空对象）。"""
        try:
            from Application.Editor.EditorHost import EditorHost
            return EditorHost._get_profiler().phases
        except Exception:      # noqa: BLE001
            from Application.Core.Stats.PhaseProfiler import NULL_SCOPE
            return NULL_SCOPE

    # ════════════════════════════════════════════════════════════
    # 初始化辅助
    # ════════════════════════════════════════════════════════════

    @classmethod
    def _load_fonts(cls) -> None:
        """加载 UI 字体并合并 Font Awesome 6 图标字体。"""
        from imgui_bundle import hello_imgui as _hi

        _resource_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), "..", "..", "Resource"))
        _hi.set_assets_folder(_resource_dir)

        io = imgui.get_io()
        font_loaded = False

        _font_candidates = [
            "Fonts/Roboto-Regular.ttf",
            "Fonts/Inter-Regular.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
        for rel_path in _font_candidates:
            if _hi.asset_exists(rel_path):
                _hi.load_font_ttf_with_font_awesome_icons(rel_path, cls.FONT_SIZE)
                print(f"[Font] Loaded + FA6: {rel_path} ({cls.FONT_SIZE}px)")
                font_loaded = True
                break

        if not font_loaded:
            io.fonts.add_font_default()
            print(
                "[Font] No bundled font found. Using ImGui default.\n"
                "       Place a .ttf in Resource/Fonts/, e.g. Roboto-Regular.ttf"
            )

        cls._merge_cjk_font(_hi)

    @classmethod
    def _merge_cjk_font(cls, hi) -> None:
        """合并各语言目录声明的字体（中文/日文/用户数据字形）。

        `Locale/<lang>.json` 的 `_meta.fonts` 是唯一语言字体表；新增语言只加字体路径，
        不改本层代码。字体列表按所有已装载目录（含草稿）收集，因为即使用户数据是中文、
        UI 仍可能是英文。1.92 动态字体按需光栅化，合并成本低。
        """
        from Application.Editor.I18n import font_candidates

        candidates = font_candidates() or cls.CJK_FONT_CANDIDATES
        merged = 0
        for path in candidates:
            if not os.path.isfile(path):
                continue
            try:
                from imgui_bundle import hello_imgui as _hi
                params = _hi.FontLoadingParams()
                params.merge_to_last_font = True
                # 绝对路径系统字体: 必须绕过 hello_imgui assets 解析 (否则按 assets 相对路径
                # 查找 → "assetFileFullPath failed"; 实测 2026-10-12)
                params.inside_assets = False
                _hi.load_font(path, cls.FONT_SIZE, params)
                print(f"[Font] Merged locale font: {path}")
                merged += 1
            except Exception as e:  # noqa: BLE001 — 合并失败不阻塞启动
                print(f"[Font] locale font merge failed ({path}): {e!r}")
        if not merged:
            print("[Font] No locale font found — CJK/user text may render as '?'")

    @classmethod
    def apply_font_scale(cls, scale: float) -> None:
        """应用 UI 字体缩放（imgui 1.92 动态字体即时生效）。

        由 EditorSettings（`ui.font_scale`）经 apply_pending/apply_all 驱动;
        调用点: 装配期 + 每帧渲染线程帧首。
        """
        try:
            imgui.get_style().font_scale_main = float(scale)
        except Exception as e:  # noqa: BLE001
            print(f"[Font] apply_font_scale failed: {e!r}")

    @classmethod
    def _init_ui_panels(cls):
        """注册编辑器 UI 面板 (幂等, 仅首次调用生效)。"""
        if cls._panels_registered:
            return
        UIManager.register(ScenePanel())
        UIManager.register(ResourcePanel())
        UIManager.register(NodeEditorPanel())
        UIManager.register(AgentPanel())
        UIManager.register(SettingsPanel())
        UIManager.register(HotkeysPanel())      # Help ▸ Hot Keys…（默认隐藏）
        # 热键表在装配期一次登记（面板 / CLI / poll 读同一份）
        from Application.Editor.HotkeyActions import register_editor_hotkeys
        register_editor_hotkeys()
        cls._panels_registered = True
