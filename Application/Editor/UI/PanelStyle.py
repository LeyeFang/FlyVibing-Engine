"""编辑器 UI 主题样式引擎（基于 Themes.py 的运行时热切换支持）。"""

from __future__ import annotations

from imgui_bundle import imgui

from Application.Editor.UI.Themes import (
    DEFAULT_THEME_ID,
    EditorTheme,
    get_theme,
)


def _set_col(
    style,
    col_enum,
    r: float,
    g: float,
    b: float,
    a: float,
) -> None:
    """用 ImVec4 设置单个颜色。"""
    style.set_color_(col_enum, imgui.ImVec4(r, g, b, a))


# ============================================================
# 运行期当前主题状态
# ============================================================

_current_theme: EditorTheme = get_theme(DEFAULT_THEME_ID)
_current_rounding: float = _current_theme.default_rounding
_current_border: float = _current_theme.default_border


# ============================================================
# 兼容语义色常量（默认 Blender Dark，热切换时同步刷新）
# ============================================================

BLENDER_ORANGE      = _current_theme.colors["accent"]
BLENDER_ORANGE_DIM  = tuple(round(c * 0.8, 3) for c in BLENDER_ORANGE)
BLENDER_ORANGE_LOW  = BLENDER_ORANGE

SUCCESS_GREEN   = _current_theme.colors["success"]
WARNING_AMBER   = _current_theme.colors["warning"]
ERROR_RED       = _current_theme.colors["error"]

TEXT_DISABLED   = _current_theme.colors["text_disabled"]

# ── Node Editor 节点配色 ──────────────────────────────────────
COLOR_EVENT     = _current_theme.colors["node_event"]
COLOR_FLOW      = (0.600, 0.600, 0.600)
COLOR_EXEC_PIN  = (0.950, 0.950, 0.950)
COLOR_DATA_PIN  = (0.600, 0.800, 1.000)
COLOR_MATH      = _current_theme.colors["node_math"]
COLOR_TIME      = _current_theme.colors["node_time"]
COLOR_ENTITY    = _current_theme.colors["node_entity"]
COLOR_VARIABLE  = _current_theme.colors["node_variable"]


def _sync_module_constants(theme: EditorTheme) -> None:
    """将模块级语义常量同步为当前主题颜色，兼顾旧模块兼容。"""
    global BLENDER_ORANGE, BLENDER_ORANGE_DIM, BLENDER_ORANGE_LOW
    global SUCCESS_GREEN, WARNING_AMBER, ERROR_RED, TEXT_DISABLED
    global COLOR_EVENT, COLOR_MATH, COLOR_TIME, COLOR_ENTITY, COLOR_VARIABLE

    c = theme.colors
    BLENDER_ORANGE = c["accent"]
    BLENDER_ORANGE_DIM = tuple(round(ch * 0.8, 3) for ch in BLENDER_ORANGE)
    BLENDER_ORANGE_LOW = BLENDER_ORANGE

    SUCCESS_GREEN = c["success"]
    WARNING_AMBER = c["warning"]
    ERROR_RED = c["error"]
    TEXT_DISABLED = c["text_disabled"]

    COLOR_EVENT = c["node_event"]
    COLOR_MATH = c["node_math"]
    COLOR_TIME = c["node_time"]
    COLOR_ENTITY = c["node_entity"]
    COLOR_VARIABLE = c["node_variable"]


# ============================================================
# 运行时颜色查询
# ============================================================

def current_theme() -> EditorTheme:
    """返回当前生效的 EditorTheme。"""
    return _current_theme


def is_light_theme() -> bool:
    """当前主题是否为浅色模式。"""
    return _current_theme.mode == "light"


def theme_color(name: str, alpha: float | None = None) -> tuple:
    """按语义 token 名读取当前主题颜色（返回 RGB 3-tuple 或 RGBA 4-tuple）。"""
    rgb = _current_theme.colors.get(name, _current_theme.colors["text"])
    if alpha is None:
        return rgb
    return (rgb[0], rgb[1], rgb[2], float(alpha))


def theme_vec4(name: str, alpha: float = 1.0) -> imgui.ImVec4:
    """按语义 token 名读取当前主题颜色为 ImVec4。"""
    rgb = _current_theme.colors.get(name, _current_theme.colors["text"])
    return imgui.ImVec4(rgb[0], rgb[1], rgb[2], float(alpha))


# ============================================================
# 主入口
# ============================================================

def apply_custom_style(
    theme_id: str | None = None,
    rounding: float | None = None,
    border_size: float | None = None,
) -> EditorTheme:
    """应用指定主题、圆角和边框粗细到 ImGui 全局样式（支持运行时热切换）。"""
    global _current_theme, _current_rounding, _current_border

    theme = get_theme(theme_id if theme_id is not None else _current_theme.id)
    r_val = _current_rounding if rounding is None else float(rounding)
    b_val = _current_border if border_size is None else float(border_size)
    r_val = max(0.0, min(12.0, r_val))
    b_val = max(0.0, min(2.0, b_val))

    _current_theme = theme
    _current_rounding = r_val
    _current_border = b_val
    _sync_module_constants(theme)

    if imgui.get_current_context() is None:
        return theme

    style = imgui.get_style()
    is_light = theme.mode == "light"
    if is_light:
        imgui.style_colors_light(style)
    else:
        imgui.style_colors_dark(style)

    c = theme.colors

    # ── 基本颜色基调 ────────────────────────────────────────────
    _set_col(style, imgui.Col_.window_bg,        *c["panel"], 1.00)
    _set_col(style, imgui.Col_.child_bg,         *c["panel"], 1.00)
    _set_col(style, imgui.Col_.popup_bg,         *c["popup"], 1.00)
    _set_col(style, imgui.Col_.frame_bg,         *c["frame"], 1.00)
    _set_col(style, imgui.Col_.frame_bg_hovered, *c["frame_hover"], 1.00)
    _set_col(style, imgui.Col_.frame_bg_active,  *c["frame_active"], 1.00)

    # 标题栏
    _set_col(style, imgui.Col_.title_bg,           *c["title"], 1.00)
    _set_col(style, imgui.Col_.title_bg_active,    *c["frame_hover"], 1.00)
    _set_col(style, imgui.Col_.title_bg_collapsed, *c["title"], 1.00)

    # 菜单栏
    _set_col(style, imgui.Col_.menu_bar_bg, *c["menubar"], 1.00)

    # 选中 / 高亮
    if is_light:
        _set_col(style, imgui.Col_.header,         *c["header"], 0.25)
        _set_col(style, imgui.Col_.header_hovered, *c["header"], 0.38)
        _set_col(style, imgui.Col_.header_active,  *c["header"], 0.50)
    else:
        sel_rgb = c["accent"] if theme.id == DEFAULT_THEME_ID else c["header"]
        _set_col(style, imgui.Col_.header,         *sel_rgb, 0.55)
        _set_col(style, imgui.Col_.header_hovered, *sel_rgb, 0.70)
        _set_col(style, imgui.Col_.header_active,  *sel_rgb, 0.85)

    # 按钮
    btn_alpha = 1.00 if is_light else 0.80
    _set_col(style, imgui.Col_.button,         *c["frame"], btn_alpha)
    _set_col(style, imgui.Col_.button_hovered, *c["frame_hover"], 1.00)
    _set_col(style, imgui.Col_.button_active,  *c["frame_active"], 1.00)

    # 边框 / 分割线
    _set_col(style, imgui.Col_.border,            *c["border"], 1.00)
    _set_col(style, imgui.Col_.border_shadow,     0.000, 0.000, 0.000, 0.00)
    _set_col(style, imgui.Col_.separator,         *c["separator"], 1.00)
    _set_col(style, imgui.Col_.separator_hovered, *c["accent"], 0.55)
    _set_col(style, imgui.Col_.separator_active,  *c["accent"], 0.80)

    # 文字
    _set_col(style, imgui.Col_.text,             *c["text"], 1.00)
    _set_col(style, imgui.Col_.text_disabled,    *c["text_disabled"], 1.00)
    _set_col(style, imgui.Col_.text_selected_bg, *c["accent"], 0.30)

    # 滚动条
    _set_col(style, imgui.Col_.scrollbar_bg,           *c["scrollbar"], 0.60)
    _set_col(style, imgui.Col_.scrollbar_grab,         *c["scroll_grab"], 1.00)
    _set_col(style, imgui.Col_.scrollbar_grab_hovered, *c["frame_hover"], 1.00)
    _set_col(style, imgui.Col_.scrollbar_grab_active,  *c["accent"], 1.00)

    # 选项卡
    _set_col(style, imgui.Col_.tab,         *c["tab"], 1.00)
    _set_col(style, imgui.Col_.tab_hovered, *c["frame_hover"], 1.00)
    tab_active_rgba = (*c["tab_active"], 1.00) if is_light or theme.id != DEFAULT_THEME_ID else (*c["accent"], 0.35)
    tab_unfocused_active_rgba = (*c["tab_active"], 0.75) if is_light or theme.id != DEFAULT_THEME_ID else (*c["accent"], 0.20)
    for _col, _val in [
        ("tab_active",           tab_active_rgba),
        ("tab_unfocused",        (*c["tab"], 1.00)),
        ("tab_unfocused_active", tab_unfocused_active_rgba),
    ]:
        try:
            _set_col(style, getattr(imgui.Col_, _col), *_val)
        except AttributeError:
            pass

    # 停靠 / Docking
    _set_col(style, imgui.Col_.docking_preview,  *c["accent"], 0.50)
    _set_col(style, imgui.Col_.docking_empty_bg, 0.000, 0.000, 0.000, 0.00)

    # 尺寸调整手柄 / 滑条 / 勾选框（旧版 imgui_bundle 可能没有这些枚举）
    for _col, _val in [
        ("resize_grip",         (*c["frame"], 0.00)),
        ("resize_grip_hovered", (*c["accent"], 0.55)),
        ("resize_grip_active",  (*c["accent"], 0.80)),
        ("slider_grab",         (*c["accent"], 0.80)),
        ("slider_grab_active",  (*c["accent"], 1.00)),
        ("check_mark",          (*c["accent"], 1.00)),
    ]:
        try:
            _set_col(style, getattr(imgui.Col_, _col), *_val)
        except AttributeError:
            pass

    # ── 尺寸 / 圆角 ─────────────────────────────────────────────
    style.frame_rounding     = r_val
    style.child_rounding     = r_val
    style.window_rounding    = r_val
    style.popup_rounding     = r_val
    style.scrollbar_rounding = r_val
    style.grab_rounding      = r_val
    style.tab_rounding       = r_val

    # ── 间距 / 内边距 — 紧凑工业风 ──────────────────────────────
    style.frame_padding      = (6.0, 3.0)
    style.window_padding     = (6.0, 6.0)
    style.item_spacing       = (6.0, 4.0)
    style.item_inner_spacing = (4.0, 4.0)
    style.indent_spacing     = 16.0

    # ── 边框粗细 ────────────────────────────────────────────────
    style.window_border_size = b_val
    style.child_border_size  = b_val
    style.popup_border_size  = min(b_val, 1.0)
    style.frame_border_size  = 1.0 if (is_light and b_val > 0.0) else 0.0
    style.tab_border_size    = 0.0

    # ── 其他 ───────────────────────────────────────────────────
    style.scrollbar_size     = 10.0
    style.grab_min_size      = 6.0

    return theme
