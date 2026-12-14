"""SettingsPanel — 编辑器设置面板（Edit ▸ Preferences…；面板名 `Settings`）。

协议: `Doc/Dev/ui_protocol.md` §13（Settings 面板与设置体系）。

结构（MATLAB / Blender 风格）: **左侧页面列表 + 右侧当前页内容**。

页面注册表:
  - core 内置页: `Common`（外观: 字号/语言）/ `Export`（PIE 启动窗口设置 —
    由 ScenePanel 的 ⚙ Settings 弹层迁移, 2026-10-12）;
  - **extension 贡献页与 core 页同级展示**（规划 M1: `ctx.settings(schema)` 自动生成
    并注册到此面板; 见 Doc/ExtDev/extension_dev_protocol.md §6）— `owner` 标注来源;
  - `register_page` 重名 → `ValueError`（不静默改写 — 与窗口命名红线同则）。

文本与自由度（ui_protocol §11/§12）:
  - 文案一律经 `I18n.t()`（中文显示依赖已合并的 CJK 字体 msyh）;
  - 控件自由度标注见各控件处 `[自由度: Lx]` 注释; 数值变更经 `EditorSettings`（钳制 + 落盘）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from imgui_bundle import imgui

from Application.Editor.EditorSettings import EditorSettings
from Application.Editor.I18n import t
from Application.Editor.Services.ControllerRegistry import NAME_SIMULATION, get_ctrl
from Application.Editor.UI.BasePanel import BasePanel
from Application.Editor.UI.PanelStyle import theme_vec4
from Application.Editor.UI.Themes import available_themes, get_theme, theme_label


@dataclass
class SettingsPage:
    """设置页（core 或 extension 贡献 — 同级展示）。

    title_key: I18n 键（语言切换后即时更新; I18n 无词条时回退显示键原文,
               因此扩展页可直接用自有文案作为键）。
    """
    id: str
    title_key: str
    draw_fn: Callable[[], None]
    order: int = 100           # 排序（小者靠前; 同序按 id）
    owner: str = "core"        # "core" | 扩展 id


class SettingsPanel(BasePanel):
    """设置面板 — 页面注册表 + 左列表/右内容布局。"""

    name = "Settings"
    title_key = "panel.settings"      # 窗口标题可翻译（imgui ID 仍由 ###name 固定）
    # 默认布局只显示 Scene / Resources / Node Editor 三个标签页；
    # Settings 由 Edit ▸ Preferences… / settings.* 入口按需打开。
    visible = False

    _pages: dict = {}                 # id → SettingsPage
    _active_id: str = ""

    # ════════════════════════════════════════════════════════════
    # 页面注册表（core + 未来 extension 共用）
    # ════════════════════════════════════════════════════════════

    @classmethod
    def register_page(cls, page: "SettingsPage") -> str:
        """注册设置页（重名 → ValueError — 不静默改写）。"""
        if not page.id:
            raise ValueError("settings page id must not be empty")
        if page.id in cls._pages:
            raise ValueError(f"settings page already registered: {page.id!r}")
        cls._pages[page.id] = page
        return page.id

    @classmethod
    def unregister_page(cls, page_id: str) -> bool:
        return cls._pages.pop(page_id, None) is not None

    @classmethod
    def unregister_pages_by_owner(cls, owner: str) -> int:
        """移除某来源的全部页（扩展卸载保险丝 — 与 purge_ui 对称）。"""
        ids = [pid for pid, page in cls._pages.items() if page.owner == owner]
        for pid in ids:
            cls._pages.pop(pid, None)
        if cls._active_id in ids:
            cls._active_id = ""
        return len(ids)

    @classmethod
    def pages(cls) -> list:
        """已注册页（排序: order → id）。"""
        return sorted(cls._pages.values(), key=lambda p: (p.order, p.id))

    # ════════════════════════════════════════════════════════════
    # 打开入口（菜单 / 未来的 settings.* op 同路径）
    # ════════════════════════════════════════════════════════════

    @classmethod
    def open(cls, page_id: str = "") -> bool:
        """显示面板并选中指定页（空 = 保持/首个）。返回是否成功。"""
        from Application.Editor.UI.UIManager import UIManager
        panel = UIManager.find(cls.name)
        if panel is None:
            return False
        if page_id and page_id in cls._pages:
            cls._active_id = page_id
        panel.visible = True
        return True

    # ════════════════════════════════════════════════════════════
    # 绘制（渲染线程帧内 — UIManager.draw_all 调用）
    # ════════════════════════════════════════════════════════════

    def begin_panel(self) -> bool:
        """首次出现给定尺寸。

        左列表/右内容双列布局在 imgui 自适应尺寸下会塌缩成一条
        （子窗口高度 0 — 实测 2026-10-12 截图），故首次强制一个可用尺寸。
        """
        imgui.set_next_window_size(imgui.ImVec2(880.0, 560.0), imgui.Cond_.first_use_ever)
        return super().begin_panel()

    def draw(self) -> None:
        pages = SettingsPanel.pages()
        if not pages:
            imgui.text_disabled(t("settings.pages.none"))
            return
        ids = [p.id for p in pages]
        if SettingsPanel._active_id not in ids:
            SettingsPanel._active_id = ids[0]

        # ── 左列表 [自由度: L1 受控枚举 — 页面集由注册表决定] ──
        imgui.begin_child("##settings_nav", (170.0, 0.0), True)
        for page in pages:
            selected = (page.id == SettingsPanel._active_id)
            label = t(page.title_key)
            if imgui.selectable(f"{label}##settings_page_{page.id}", selected)[0]:
                SettingsPanel._active_id = page.id
        imgui.end_child()

        imgui.same_line()

        # ── 右内容 ──
        imgui.begin_child("##settings_content", (0.0, 0.0), False)
        active = next(p for p in pages if p.id == SettingsPanel._active_id)
        imgui.push_id(f"settings_page_{active.id}")
        active.draw_fn()
        imgui.pop_id()
        imgui.end_child()


# ════════════════════════════════════════════════════════════════
# 内置页: Common（外观 — 字号 / 语言）
# ════════════════════════════════════════════════════════════════

# 字号档（[自由度: L1 受控枚举] — 只登记已实现档位; 应用侧仍做 0.7..1.6 钳制兜底）
_FONT_SIZE_CHOICES = [("settings.font.small", 0.85),
                      ("settings.font.default", 1.0),
                      ("settings.font.large", 1.15),
                      ("settings.font.xl", 1.30)]

# 语言选项 — **由语言目录动态推导**（新增 `Locale/<lang>.json` 即自动出现;
# 显示名用该语言自称, 取自 `_meta.name` — 协议 `Doc/Dev/i18n_protocol.md` §5）
def _lang_choices() -> list:
    from Application.Editor.I18n import available_languages, language_name
    return [(language_name(code), code) for code in available_languages()]


def _draw_common_page() -> None:
    """Common 页 — Appearance 区（字号 / 语言, 即时生效）。"""
    imgui.text_disabled(t("settings.common.appearance"))
    imgui.separator()

    # ── Font size [自由度: L1 受控枚举] — 写入 EditorSettings, 渲染线程帧首应用 ──
    cur = float(EditorSettings.get("ui.font_scale"))
    labels = [t("settings.font.small"), t("settings.font.default"),
              t("settings.font.large"), t("settings.font.xl")]
    values = [v for _key, v in _FONT_SIZE_CHOICES]
    idx = min(range(len(values)), key=lambda i: abs(values[i] - cur))
    if abs(values[idx] - cur) > 1e-6:
        # 值来自 agent op（连续值, 非档位）→ 追加当前项, 不误导为"最近档位"
        # （ui_protocol §11 假自由度禁令: 控件显示必须与真实值一致）
        labels = labels + [t("settings.font.custom", scale=cur)]
        values = values + [cur]
        idx = len(values) - 1
    changed, new_idx = imgui.combo(f"{t('settings.common.font_size')}##ui_font_scale", idx, labels)
    if changed:
        EditorSettings.set("ui.font_scale", values[new_idx])
    imgui.text_disabled(f"x{cur:.2f}  ({t('settings.common.instant')})")

    # ── Language [自由度: L1 受控枚举 — 选项集随语言目录变化] ──
    lang = str(EditorSettings.get("ui.language"))
    choices = _lang_choices()
    lang_labels = [lbl for lbl, _v in choices]
    lang_values = [v for _lbl, v in choices]
    lidx = lang_values.index(lang) if lang in lang_values else 0
    changed, new_idx = imgui.combo(f"{t('settings.common.language')}##ui_language", lidx, lang_labels)
    if changed:
        EditorSettings.set("ui.language", lang_values[new_idx])

    # ── Editor server [自由度: L2 开放输入 + EditorSettings 钳制] ──
    # 端口在 LiveCommandServer 启动时读取，因此本次修改在下次启动生效。
    imgui.spacing()
    imgui.text_disabled(t("settings.common.server"))
    imgui.separator()
    port = int(EditorSettings.get("server.port"))
    changed, new_port = imgui.input_int(
        f"{t('settings.common.port')}##server_port", port, 1, 100)
    if changed:
        EditorSettings.set("server.port", new_port)
    imgui.text_disabled(t("settings.common.port_note"))


# ════════════════════════════════════════════════════════════════
# 内置页: Theme（界面主题 / 圆角 / 边框线宽，即时热切换）
# ════════════════════════════════════════════════════════════════

def _draw_theme_page() -> None:
    """Theme 页 — 主题风格、圆角半径与边框线宽（即时生效）。"""
    imgui.text_disabled(t("settings.page.theme"))
    imgui.separator()

    cur_theme = str(EditorSettings.get("ui.theme"))
    theme_ids = available_themes()
    theme_labels = [theme_label(tid) for tid in theme_ids]
    tidx = theme_ids.index(cur_theme) if cur_theme in theme_ids else 0
    changed, new_tidx = imgui.combo(f"{t('settings.common.theme')}##ui_theme", tidx, theme_labels)
    if changed:
        EditorSettings.set("ui.theme", theme_ids[new_tidx])
    imgui.text_disabled(t("settings.common.instant"))

    imgui.spacing()
    cur_rounding = float(EditorSettings.get("ui.rounding"))
    changed, new_rounding = imgui.slider_float(
        f"{t('settings.common.rounding')}##ui_rounding", cur_rounding, 0.0, 12.0, "%.0f px"
    )
    if changed:
        EditorSettings.set("ui.rounding", float(round(new_rounding)))

    cur_border = float(EditorSettings.get("ui.border_size"))
    changed, new_border = imgui.slider_float(
        f"{t('settings.common.border_size')}##ui_border_size", cur_border, 0.0, 2.0, "%.1f px"
    )
    if changed:
        EditorSettings.set("ui.border_size", round(float(new_border) * 2.0) / 2.0)

    imgui.spacing()
    if imgui.small_button(f"{t('settings.common.theme_reset_shape')}##ui_theme_reset_shape"):
        theme_obj = get_theme(cur_theme)
        EditorSettings.set("ui.rounding", theme_obj.default_rounding)
        EditorSettings.set("ui.border_size", theme_obj.default_border)


# ════════════════════════════════════════════════════════════════
# 内置页: Export（PIE 启动窗口设置 — 迁自 ScenePanel ⚙ Settings 弹层）
# ════════════════════════════════════════════════════════════════

_PIE_MODES = [("settings.export.windowed", "windowed"),
              ("settings.export.borderless", "borderless"),
              ("settings.export.fullscreen", "fullscreen")]


def _draw_export_page() -> None:
    """Export 页 — PIE 初始窗口行为（持久化 PIE.json; 下次 Run 生效）。

    ★ 按场景类型差异化（与 ScenePanel 的 3D / 2D / Overlay 按钮同源）:
      - Overlay: 覆盖层 → 固定无边框全屏（标题栏隐藏 + 铺满显示器），不提供可选项
      - 2D / 3D: 窗口化（可设分辨率）/ 无边框全屏 / 独占全屏
    """
    ctrl = get_ctrl(NAME_SIMULATION)
    if ctrl is None:  # 无头/未注册环境兜底
        imgui.text_disabled(t("settings.sim.unavailable"))
        return

    # ── 当前场景类型 → 窗口偏好画像（真身判定在 SimulationController）──
    try:
        from Application.Editor.UI.controllers.SceneBrowserController import (
            SceneBrowserController as _SBC,
        )
        _game_type = _SBC.get_game_type()
    except Exception:  # noqa: BLE001 — 无场景上下文 → 按 3D 处理
        _game_type = "3d"
    prof = ctrl.get_window_profile(_game_type)
    s = ctrl.get_pie_settings()

    imgui.text_disabled(f"{t('settings.export.pie')} — {t('settings.export.note')}")
    _gt_label = {"3d": "3D", "2d": "2D", "overlay": "Overlay"}.get(
        prof["game_type"], prof["game_type"])
    imgui.text_disabled(t("settings.export.scope", type=_gt_label))
    imgui.separator()

    # 工程背景色（测试性配置；存 .myproj，完整成品常用 skybox/内容填底）
    from Application.Editor.ProjectManager import ProjectManager as _PM
    if _PM.is_open():
        imgui.text_disabled(t("settings.bg.title"))
        imgui.same_line()
        _bg = list(_PM.background_color())
        _c0 = imgui.drag_float(t("settings.bg.r") + "##bg_r", _bg[0], 0.01, 0.0, 1.0, "%.2f")
        imgui.same_line()
        _c1 = imgui.drag_float(t("settings.bg.g") + "##bg_g", _bg[1], 0.01, 0.0, 1.0, "%.2f")
        imgui.same_line()
        _c2 = imgui.drag_float(t("settings.bg.b") + "##bg_b", _bg[2], 0.01, 0.0, 1.0, "%.2f")
        if _c0[0] or _c1[0] or _c2[0]:
            _PM.set_background_color(_c0[1], _c1[1], _c2[1])
        imgui.same_line()
        for _label, _id, _rgb in ((t("settings.bg.white"), "white", (1, 1, 1)),
                                  (t("settings.bg.gray"), "gray", (0.2, 0.2, 0.2)),
                                  (t("settings.bg.black"), "black", (0, 0, 0))):
            if imgui.small_button(f"{_label}##bg_{_id}"):
                _PM.set_background_color(*_rgb)
    else:
        imgui.text_disabled(t("settings.bg.open_project"))
    imgui.separator()

    # ── Overlay: 覆盖层固定无边框全屏 [自由度: L0 固定动作 — 无可选项] ──
    if prof["fixed"]:
        imgui.text(f"{t('settings.export.mode')}: {t('settings.export.overlay_fixed')}")
        imgui.text_disabled(t("settings.export.overlay_note"))
        return

    # ── 模式 [自由度: L1 受控枚举] ──
    labels = [t("settings.export.windowed"), t("settings.export.borderless"),
              t("settings.export.fullscreen")]
    keys = [m[1] for m in _PIE_MODES]
    cur = keys.index(prof["mode"]) if prof["mode"] in keys else 0
    changed, idx = imgui.combo(f"{t('settings.export.mode')}##pie_mode", cur, labels)
    if changed:
        ctrl.set_pie_settings(mode=keys[idx])
        cur = idx

    imgui.separator()
    imgui.begin_disabled(keys[cur] != "windowed")

    # ── 预设 [自由度: L0 固定动作] ──
    imgui.text_disabled(t("settings.export.preset"))
    for label, pw, ph in (("1280 \u00d7 720", 1280, 720),
                          ("1600 \u00d7 900", 1600, 900),
                          ("1920 \u00d7 1080", 1920, 1080)):
        if imgui.small_button(f"{label}##pie"):
            ctrl.set_pie_settings(width=pw, height=ph)
            s = ctrl.get_pie_settings()
        imgui.same_line()
    imgui.new_line()

    # ── 宽高 [自由度: L2 开放输入 + 委托约束] — clamp 在 SimulationController.set_pie_settings ──
    cw, nw = imgui.input_int(f"{t('settings.export.width')}##pie_w", int(s["width"]))
    ch, nh = imgui.input_int(f"{t('settings.export.height')}##pie_h", int(s["height"]))
    if cw or ch:
        ctrl.set_pie_settings(width=nw, height=nh)

    imgui.end_disabled()


# ═══════════════════════════════════════════════
# 内置页: Debug —— Terminal 事件上报（类型勾选）
# ═══════════════════════════════════════════════

def _draw_debug_page() -> None:
    """Debug 页 — Terminal 子类：上报开关 + 事件类型勾选。

    数据源：`Application/Core/Diagnostics/DebugEvents.EVENT_CATALOG`（唯一权威）。
    勾选写入 `EditorSettings['debug.terminal.events']`（持久化），
    经 apply 钩子同步到 `DebugReportConfig`（RuntimeDebugLayer 每事件查一次）。
    """
    from Application.Core.Diagnostics.DebugEvents import EVENT_CATALOG

    imgui.text_disabled(t("settings.debug.terminal"))
    imgui.separator()

    enabled = bool(EditorSettings.get("debug.terminal.enabled"))
    changed, new_enabled = imgui.checkbox(
        f"{t('settings.debug.enabled')}##debug_enabled", enabled)
    if changed:
        EditorSettings.set("debug.terminal.enabled", bool(new_enabled))
        enabled = bool(new_enabled)
    imgui.text_disabled(t("settings.debug.note"))

    imgui.begin_disabled(not enabled)
    if imgui.small_button(f"{t('settings.debug.all')}##debug_all"):
        EditorSettings.set("debug.terminal.events", [s.key for s in EVENT_CATALOG])
    imgui.same_line()
    if imgui.small_button(f"{t('settings.debug.none')}##debug_none"):
        EditorSettings.set("debug.terminal.events", [])

    current = list(EditorSettings.get("debug.terminal.events") or [])
    selected = set(current)
    last_group = ""
    for spec in EVENT_CATALOG:
        if spec.group != last_group:
            imgui.spacing()
            imgui.text_disabled(spec.group)
            last_group = spec.group
        changed, checked = imgui.checkbox(
            f"{t(spec.label_key)}##debug_ev_{spec.key}", spec.key in selected)
        if changed:
            keys = [k for k in current if k != spec.key]
            if checked:
                keys.append(spec.key)
            EditorSettings.set("debug.terminal.events", keys)
            current = keys
            selected = set(keys)
    imgui.end_disabled()


# ═══════════════════════════════════════════════
# 内置页: Extensions —— 扩展管理（扫描 / 启停 / 诊断）
# ═══════════════════════════════════════════════

_EXT_RELOAD_FEEDBACK: dict[str, tuple[bool, str]] = {}


def _extension_example_roots(ext_id: str) -> list[str]:
    """该扩展登记的 Example 根目录（无扩展体系/未登记 → 空）。"""
    try:
        from Application.Editor.Extensions.ExtensionExamples import ExtensionExamplesRegistry
        return [item["root"] for item in ExtensionExamplesRegistry.roots()
                if item.get("owner") == ext_id]
    except Exception:  # noqa: BLE001 — 无示例注册表
        return []


def _extension_rows() -> list[dict]:
    """扩展清单（失败返回空 + 由调用方显示错误）。"""
    from Application.Editor.Extensions.ExtensionManager import ExtensionManager
    ExtensionManager.ensure_init()
    return ExtensionManager.list_infos()


def _draw_extensions_page() -> None:
    """Extensions 页 — **扩展管理的唯一入口**（主菜单只列有面板的扩展）。

    数据源: `ExtensionManager.list_infos()`。scope 三态（`ExtensionManager.scope_of`）:
      - `builtin`（allowlist = `official_extensions.json` ∪ `.gitignore` 白名单）→ 恒激活;
      - `local`（同在 `Application/Functions` 下但不在 allowlist 的本地/社区夹具）
        与 `user`（用户目录）→ 都在本页 opt-in。
    本页同时承担"为什么我的示例/面板不出现"的自检面:
    状态 / scope / has_ui / 目录 / capabilities / 解释器 / 示例根 / 已注册 op。
    """
    try:
        from Application.Editor.Extensions.ExtensionManager import ExtensionManager
        rows = _extension_rows()
    except Exception as e:  # noqa: BLE001 — 扩展体系异常不得让设置页崩
        imgui.text_disabled(t("settings.ext.error", error=repr(e)))
        return

    bundled = sum(1 for r in rows if r.get("always_on"))
    with_ui = sum(1 for r in rows if r.get("has_ui"))
    pie_running = False
    try:
        from Application.Editor.UI.controllers.SimulationController import (
            SimulationController as _SimCtrl,
        )
        pie_running = bool(_SimCtrl.is_running() or _SimCtrl.is_paused())
    except Exception:  # noqa: BLE001 — 无控制器环境
        pie_running = False
    imgui.text_disabled(t("settings.ext.summary", total=len(rows),
                          bundled=bundled, panels=with_ui))
    imgui.same_line()
    if imgui.small_button(t("settings.ext.rescan") + "##ext_rescan"):
        try:
            ExtensionManager.rescan()
            rows = _extension_rows()
        except Exception as e:  # noqa: BLE001
            print(f"[Extensions] rescan failed: {e!r}")
    imgui.separator()

    if not rows:
        imgui.text_disabled(t("settings.ext.none"))
        return

    imgui.text_wrapped(t("settings.ext.note"))
    imgui.spacing()

    for row in rows:
        ext_id = str(row.get("id", ""))
        scope_value = str(row.get("scope", ""))
        if scope_value == "builtin":
            scope_text = t("settings.ext.scope.bundled")
        elif scope_value == "local":
            scope_text = t("settings.ext.scope.local")
        else:
            scope_text = t("settings.ext.scope.user")
        ui_text = (t("settings.ext.ui.panel") if row.get("has_ui")
                   else t("settings.ext.ui.headless"))
        label = f"{row.get('name') or ext_id}  ·  {scope_text}  ·  {ui_text}"
        state = str(row.get("status", ""))
        color = {"broken": (0.85, 0.35, 0.30, 1.0),
                 "disabled": (0.60, 0.60, 0.60, 1.0)}.get(state)
        if color is not None:
            imgui.push_style_color(imgui.Col_.text, imgui.ImVec4(*color))
        opened = imgui.tree_node(f"{label}##ext_{ext_id}")
        if color is not None:
            imgui.pop_style_color(1)
        if not opened:
            continue

        imgui.bullet_text(f"{t('settings.ext.detail.id')}: {ext_id}   "
                          f"v{row.get('version', '')}   [{row.get('maturity', '')}]")
        if state == "enabled":
            status_text = t("settings.ext.status.enabled")
        elif state == "disabled":
            status_text = t("settings.ext.status.disabled")
        elif state == "broken":
            status_text = t("settings.ext.status.broken")
        elif state == "planned":
            status_text = t("settings.ext.status.planned")
        else:
            status_text = state
        imgui.bullet_text(f"{t('settings.ext.status')}: {status_text}")
        imgui.bullet_text(f"{t('settings.ext.detail.caps')}: "
                          f"{', '.join(row.get('capabilities') or []) or '-'}")
        imgui.bullet_text(f"{t('settings.ext.detail.dir')}: {row.get('dir', '')}")

        python = row.get("python") or {}
        if python.get("executable"):
            imgui.bullet_text(f"{t('settings.ext.detail.python')}: "
                              f"{python.get('executable')}  ({python.get('source', '')})")
            for problem in python.get("problems") or []:
                imgui.text_colored(theme_vec4("warning"), f"    {problem}")

        roots = _extension_example_roots(ext_id)
        if roots:
            imgui.bullet_text(f"{t('settings.ext.detail.examples')}: {len(roots)}")
            for root in roots:
                imgui.text_disabled(f"    {root}")

        ops = row.get("ops") or []
        if ops:
            imgui.bullet_text(f"{t('settings.ext.detail.ops')}: {len(ops)} "
                              f"({', '.join(ops[:4])}{'…' if len(ops) > 4 else ''})")

        if row.get("error"):
            imgui.text_colored(theme_vec4("error"), str(row["error"]))

        # ── 启停（内置只读）──
        if row.get("always_on"):
            imgui.text_disabled(t("settings.ext.bundled_locked"))
        elif not row.get("loadable"):
            imgui.text_disabled(t("settings.ext.not_loadable"))
        else:
            changed, enabled = imgui.checkbox(
                f"{t('settings.ext.enabled_box')}##ext_en_{ext_id}",
                bool(row.get("enabled")))
            if changed:
                try:
                    ExtensionManager.toggle(ext_id, bool(enabled))
                except Exception as e:  # noqa: BLE001 — 单个失败不影响其余
                    print(f"[Extensions] toggle {ext_id} failed: {e!r}")

        # ── 面板（视图 — 与上面「启用」是两件事; 与主菜单勾选读同一份状态）──
        if row.get("has_ui"):
            changed, _want = imgui.checkbox(
                f"{t('settings.ext.panel_box')}##ext_panel_{ext_id}",
                bool(row.get("panel_visible")))
            if changed:
                try:
                    # 打开 = 未装载则先装载; 关闭 = 隐藏全部窗口（不停用）
                    ExtensionManager.toggle_panels(ext_id)
                except Exception as e:  # noqa: BLE001 — 单个失败不影响其余
                    print(f"[Extensions] toggle panel {ext_id} failed: {e!r}")

        # ── 热重载（单窗口安全迭代；PIE 运行/暂停期间禁用）──
        if row.get("loaded") or state == "broken":
            imgui.begin_disabled(pie_running)
            reload_clicked = imgui.small_button(
                f"{t('settings.ext.reload')}##ext_reload_{ext_id}"
            )
            imgui.end_disabled()
            if reload_clicked:
                try:
                    res = ExtensionManager.reload(ext_id)
                    if res.get("reloaded"):
                        _EXT_RELOAD_FEEDBACK[ext_id] = (
                            True,
                            t("settings.ext.reload_ok",
                              version=res.get("version", ""),
                              ms=res.get("elapsed_ms", 0)),
                        )
                    else:
                        _EXT_RELOAD_FEEDBACK[ext_id] = (
                            False,
                            t("settings.ext.reload_err",
                              error=res.get("error") or res.get("status") or "failed"),
                        )
                except Exception as e:  # noqa: BLE001
                    _EXT_RELOAD_FEEDBACK[ext_id] = (
                        False,
                        t("settings.ext.reload_err", error=str(e)),
                    )
            if pie_running:
                imgui.same_line()
                imgui.text_disabled(t("settings.ext.reload_pie_blocked"))
            elif ext_id in _EXT_RELOAD_FEEDBACK:
                ok_fb, msg_fb = _EXT_RELOAD_FEEDBACK[ext_id]
                imgui.same_line()
                if ok_fb:
                    imgui.text_disabled(msg_fb)
                else:
                    imgui.text_colored(theme_vec4("error"), msg_fb)
        imgui.tree_pop()


# ═══════════════════════════════════════════════════════════════
# 内置页: Agent —— ACP 客户端桥接配置（预设 / 审批 / Editor MCP / Ping）
# ═══════════════════════════════════════════════════════════════

_AGENT_CMD_BUF: str = ""
_AGENT_ARGS_BUF: str = ""
_AGENT_BUF_SYNCED: bool = False


def _agent_preset_label(preset_id: str) -> str:
    if preset_id == "qodercli":
        return t("settings.agent.preset.qodercli")
    if preset_id == "codebuddy":
        return t("settings.agent.preset.codebuddy")
    if preset_id == "opencode":
        return t("settings.agent.preset.opencode")
    if preset_id == "claude":
        return t("settings.agent.preset.claude")
    return t("settings.agent.preset.custom")


def _agent_approval_label(policy: str) -> str:
    if policy == "auto_edits":
        return t("settings.agent.approval.auto_edits")
    if policy == "auto_all":
        return t("settings.agent.approval.auto_all")
    return t("settings.agent.approval.ask")


def _agent_status_label(status: str) -> str:
    if status == "connecting":
        return t("agent.status.connecting")
    if status == "ready":
        return t("agent.status.ready")
    if status == "busy":
        return t("agent.status.busy")
    if status == "error":
        return t("agent.status.error")
    return t("agent.status.disconnected")


def _draw_agent_page() -> None:
    """Agent 页 — ACP 外部 CLI 桥接配置与连通性测试（与主工作区 Agent 面板同源）。"""
    global _AGENT_CMD_BUF, _AGENT_ARGS_BUF, _AGENT_BUF_SYNCED
    from Application.Editor.Agent.AcpPresets import (
        BUILTIN_PRESETS,
        get_preset,
        resolve_launch_spec,
    )
    from Application.Editor.Agent.AgentService import AgentService
    from Application.Editor.UI.UIManager import UIManager

    if not _AGENT_BUF_SYNCED:
        _AGENT_CMD_BUF = str(EditorSettings.get("agent.acp.command", ""))
        _AGENT_ARGS_BUF = str(EditorSettings.get("agent.acp.args", ""))
        _AGENT_BUF_SYNCED = True

    imgui.text_disabled(t("settings.agent.acp_title"))
    imgui.text_disabled(t("settings.agent.acp_note"))
    imgui.separator()

    # ── Preset [自由度: L1 受控枚举] ──
    preset_ids = [p.id for p in BUILTIN_PRESETS]
    cur_preset = str(EditorSettings.get("agent.acp.preset", preset_ids[0]))
    if cur_preset not in preset_ids:
        cur_preset = preset_ids[0]
    pidx = preset_ids.index(cur_preset)
    preset_labels = [_agent_preset_label(pid) for pid in preset_ids]
    changed, new_pidx = imgui.combo(
        f"{t('settings.agent.preset')}##agent_preset", pidx, preset_labels
    )
    if changed:
        cur_preset = preset_ids[new_pidx]
        EditorSettings.set("agent.acp.preset", cur_preset)
        AgentService.on_config_changed()

    resolved, _argv, disp_cmd = resolve_launch_spec(cur_preset, _AGENT_CMD_BUF, _AGENT_ARGS_BUF)
    if resolved:
        detected_msg = t("settings.agent.detected", path=resolved)
        imgui.text_colored(theme_vec4("success"), detected_msg)
    else:
        missing_msg = t("settings.agent.not_found", cmd=disp_cmd or "-")
        imgui.text_colored(theme_vec4("warning"), missing_msg)

    # ── Command & Args override [自由度: L2 开放输入] ──
    ch_cmd, new_cmd = imgui.input_text(
        f"{t('settings.agent.command')}##agent_cmd", _AGENT_CMD_BUF
    )
    if ch_cmd:
        _AGENT_CMD_BUF = new_cmd
    if imgui.is_item_deactivated_after_edit():
        EditorSettings.set("agent.acp.command", _AGENT_CMD_BUF)
        AgentService.on_config_changed()

    ch_args, new_args = imgui.input_text(
        f"{t('settings.agent.args')}##agent_args", _AGENT_ARGS_BUF
    )
    if ch_args:
        _AGENT_ARGS_BUF = new_args
    if imgui.is_item_deactivated_after_edit():
        EditorSettings.set("agent.acp.args", _AGENT_ARGS_BUF)
        AgentService.on_config_changed()

    preset_obj = get_preset(cur_preset)
    imgui.text_disabled(
        t("settings.agent.args_hint", args=" ".join(preset_obj.args) or "-")
    )
    if imgui.small_button(f"{t('settings.agent.apply')}##agent_apply"):
        EditorSettings.set("agent.acp.command", _AGENT_CMD_BUF)
        EditorSettings.set("agent.acp.args", _AGENT_ARGS_BUF)
        AgentService.on_config_changed()

    imgui.spacing()

    # ── Tool approval policy [自由度: L1 受控枚举] ──
    approval_ids = ["ask", "auto_edits", "auto_all"]
    cur_approval = str(EditorSettings.get("agent.acp.approval", "ask"))
    if cur_approval not in approval_ids:
        cur_approval = "ask"
    aidx = approval_ids.index(cur_approval)
    approval_labels = [_agent_approval_label(aid) for aid in approval_ids]
    changed, new_aidx = imgui.combo(
        f"{t('settings.agent.approval')}##agent_approval", aidx, approval_labels
    )
    if changed:
        EditorSettings.set("agent.acp.approval", approval_ids[new_aidx])

    # ── Attach Editor MCP ──
    attach_mcp = bool(EditorSettings.get("agent.acp.attach_mcp", True))
    changed, new_attach = imgui.checkbox(
        f"{t('settings.agent.attach_mcp')}##agent_attach_mcp", attach_mcp
    )
    if changed:
        EditorSettings.set("agent.acp.attach_mcp", bool(new_attach))
        AgentService.on_config_changed()
    port = int(EditorSettings.get("server.port", 8977))
    imgui.text_disabled(t("settings.agent.mcp_port_hint", port=port))

    # ── First-turn Workspace Preamble ──
    ws_prompt = bool(EditorSettings.get("agent.acp.workspace_prompt", True))
    changed, new_ws_prompt = imgui.checkbox(
        f"{t('settings.agent.workspace_prompt')}##agent_workspace_prompt", ws_prompt
    )
    if changed:
        EditorSettings.set("agent.acp.workspace_prompt", bool(new_ws_prompt))
    imgui.text_disabled(t("settings.agent.workspace_prompt_hint"))

    imgui.separator()
    snap = AgentService.snapshot()
    ping_running = bool(snap.get("ping_running"))

    imgui.begin_disabled(ping_running)
    if imgui.button(f"{t('settings.agent.ping')}##agent_ping"):
        EditorSettings.set("agent.acp.command", _AGENT_CMD_BUF)
        EditorSettings.set("agent.acp.args", _AGENT_ARGS_BUF)
        AgentService.ping_configured_async()
    imgui.end_disabled()

    imgui.same_line()
    if imgui.button(f"{t('settings.agent.open_panel')}##agent_open_panel"):
        panel = UIManager.find("Agent")
        if panel is not None:
            panel.visible = True

    if ping_running:
        imgui.text_disabled(t("settings.agent.ping_running"))
    elif snap.get("last_ping"):
        ping_res = snap["last_ping"]
        if ping_res.get("ok"):
            info = ping_res.get("agent_info") or {}
            title = info.get("title") or info.get("name") or ping_res.get("preset", "")
            ver = info.get("version") or "-"
            proto = ping_res.get("protocol_version") or "-"
            ms = ping_res.get("elapsed_ms") or 0
            ok_line = t("settings.agent.ping_ok", title=title, version=ver, proto=proto, ms=ms)
            imgui.text_colored(theme_vec4("success"), ok_line)
        else:
            err_line = t("settings.agent.ping_err", error=ping_res.get("error") or "failed")
            imgui.text_colored(theme_vec4("error"), err_line)

    sess_id = snap.get("session_id") or "-"
    st_label = _agent_status_label(str(snap.get("status") or "disconnected"))
    imgui.text_disabled(t("settings.agent.session_line", status=st_label, session=sess_id))


# ── 内置页注册（import 即注册 — 与面板类同批加载; id 稳定不可改名） ──
SettingsPanel.register_page(SettingsPage(
    id="common", title_key="settings.page.common", draw_fn=_draw_common_page, order=0))
SettingsPanel.register_page(SettingsPage(
    id="theme", title_key="settings.page.theme", draw_fn=_draw_theme_page, order=3))
SettingsPanel.register_page(SettingsPage(
    id="export", title_key="settings.page.export", draw_fn=_draw_export_page, order=10))
SettingsPanel.register_page(SettingsPage(
    id="extensions", title_key="settings.page.extensions",
    draw_fn=_draw_extensions_page, order=20))
SettingsPanel.register_page(SettingsPage(
    id="agent", title_key="settings.page.agent", draw_fn=_draw_agent_page, order=25))
SettingsPanel.register_page(SettingsPage(
    id="debug", title_key="settings.page.debug", draw_fn=_draw_debug_page, order=30))
