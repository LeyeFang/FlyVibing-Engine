"""编辑器 UI 主题定义与注册表（6 套精选风格）。

包含原有 Blender Dark 与 5 套新增精选主题：
  - blender_dark:     Blender Dark（默认）
  - houdini:          Houdini
  - vscode_dark:      VS Code Dark+
  - vscode_light:     VS Code Light+
  - solarized_light:  Solarized Light
  - catppuccin_latte: Catppuccin Latte
"""

from __future__ import annotations

from dataclasses import dataclass

RGB = tuple[float, float, float]


def _hex(value: str) -> RGB:
    """将 `#RRGGBB` 转换为 0..1 浮点 RGB 元组（保留 3 位小数）。"""
    clean = value.lstrip("#").strip()
    if len(clean) != 6:
        raise ValueError(f"Expected #RRGGBB hex color, got {value!r}")
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    return (round(r / 255.0, 3), round(g / 255.0, 3), round(b / 255.0, 3))


def _palette(raw: dict[str, str], overrides: dict[str, RGB] | None = None) -> dict[str, RGB]:
    colors = {key: _hex(val) for key, val in raw.items()}
    if overrides:
        colors.update(overrides)
    return colors


@dataclass(frozen=True)
class EditorTheme:
    """单个编辑器主题的完整语义色板与默认形态参数。"""

    id: str
    label: str
    mode: str  # "dark" | "light"
    default_rounding: float
    default_border: float
    colors: dict[str, RGB]


DEFAULT_THEME_ID = "blender_dark"

THEME_ORDER: tuple[str, ...] = (
    "blender_dark",
    "houdini",
    "vscode_dark",
    "vscode_light",
    "solarized_light",
    "catppuccin_latte",
)

_BLENDER_DARK_COLORS = _palette(
    {
        "bg": "#1C1C1C",
        "panel": "#1C1C1C",
        "panel_alt": "#181818",
        "popup": "#232323",
        "frame": "#2D2D2D",
        "frame_hover": "#3A3A3A",
        "frame_active": "#4A4A4A",
        "title": "#2D2D2D",
        "menubar": "#2D2D2D",
        "border": "#595959",
        "separator": "#3D3D3D",
        "text": "#C0C0C0",
        "text_muted": "#8E8E8E",
        "text_disabled": "#666666",
        "accent": "#E06A27",
        "accent_hover": "#EE7D3B",
        "accent_text": "#FFFFFF",
        "header": "#894520",
        "success": "#78B678",
        "warning": "#C9B878",
        "error": "#C97878",
        "scrollbar": "#181818",
        "scroll_grab": "#4A4A4A",
        "tab": "#1C1C1C",
        "tab_active": "#5A321C",
        "viewport_bg": "#151515",
        "grid": "#282828",
        "node_event": "#6BA6EB",
        "node_math": "#6B8CEB",
        "node_time": "#E0C050",
        "node_entity": "#50C878",
        "node_variable": "#A66BEB",
    },
    overrides={
        "border": (0.350, 0.350, 0.350),
        "node_event": (0.420, 0.650, 0.920),
        "node_math": (0.420, 0.550, 0.920),
        "node_variable": (0.650, 0.420, 0.920),
    },
)

THEMES: dict[str, EditorTheme] = {
    "blender_dark": EditorTheme(
        id="blender_dark",
        label="Blender Dark",
        mode="dark",
        default_rounding=2.0,
        default_border=2.0,
        colors=_BLENDER_DARK_COLORS,
    ),
    "houdini": EditorTheme(
        id="houdini",
        label="Houdini",
        mode="dark",
        default_rounding=2.0,
        default_border=1.0,
        colors=_palette({
            "bg": "#262626",
            "panel": "#303030",
            "panel_alt": "#282828",
            "popup": "#363636",
            "frame": "#202020",
            "frame_hover": "#3C3C3C",
            "frame_active": "#484848",
            "title": "#353535",
            "menubar": "#2A2A2A",
            "border": "#454545",
            "separator": "#3A3A3A",
            "text": "#D2D2D2",
            "text_muted": "#909090",
            "text_disabled": "#606060",
            "accent": "#D97B29",
            "accent_hover": "#ED8D39",
            "accent_text": "#FFFFFF",
            "header": "#99571D",
            "success": "#6CB86C",
            "warning": "#D9BA5B",
            "error": "#D45F5F",
            "scrollbar": "#202020",
            "scroll_grab": "#505050",
            "tab": "#282828",
            "tab_active": "#3A3A3A",
            "viewport_bg": "#222428",
            "grid": "#34373D",
            "node_event": "#5998D6",
            "node_math": "#7088CC",
            "node_time": "#D9B44A",
            "node_entity": "#5BB87B",
            "node_variable": "#9D72CC",
        }),
    ),
    "vscode_dark": EditorTheme(
        id="vscode_dark",
        label="VS Code Dark+",
        mode="dark",
        default_rounding=3.0,
        default_border=1.0,
        colors=_palette({
            "bg": "#1E1E1E",
            "panel": "#252526",
            "panel_alt": "#1E1E1E",
            "popup": "#252526",
            "frame": "#3C3C3C",
            "frame_hover": "#474747",
            "frame_active": "#525252",
            "title": "#2D2D2D",
            "menubar": "#323233",
            "border": "#3E3E42",
            "separator": "#333337",
            "text": "#CCCCCC",
            "text_muted": "#8E8E93",
            "text_disabled": "#5E5E63",
            "accent": "#007ACC",
            "accent_hover": "#1A8AD4",
            "accent_text": "#FFFFFF",
            "header": "#094771",
            "success": "#89D185",
            "warning": "#CCA700",
            "error": "#F14C4C",
            "scrollbar": "#1E1E1E",
            "scroll_grab": "#424242",
            "tab": "#2D2D2D",
            "tab_active": "#1E1E1E",
            "viewport_bg": "#181818",
            "grid": "#2B2B2E",
            "node_event": "#569CD6",
            "node_math": "#4EC9B0",
            "node_time": "#DCDCAA",
            "node_entity": "#6A9955",
            "node_variable": "#C586C0",
        }),
    ),
    "vscode_light": EditorTheme(
        id="vscode_light",
        label="VS Code Light+",
        mode="light",
        default_rounding=3.0,
        default_border=1.0,
        colors=_palette({
            "bg": "#F3F3F3",
            "panel": "#FFFFFF",
            "panel_alt": "#F3F3F3",
            "popup": "#FFFFFF",
            "frame": "#F5F5F5",
            "frame_hover": "#E8E8E8",
            "frame_active": "#DCE8F6",
            "title": "#ECECEC",
            "menubar": "#DDDDDD",
            "border": "#D4D4D4",
            "separator": "#E0E0E0",
            "text": "#333333",
            "text_muted": "#717171",
            "text_disabled": "#A5A5A5",
            "accent": "#005FB8",
            "accent_hover": "#0070D6",
            "accent_text": "#FFFFFF",
            "header": "#0060C0",
            "success": "#388A34",
            "warning": "#BF8803",
            "error": "#E51400",
            "scrollbar": "#F0F0F0",
            "scroll_grab": "#C2C2C2",
            "tab": "#ECECEC",
            "tab_active": "#FFFFFF",
            "viewport_bg": "#E6E9EE",
            "grid": "#D2D7E0",
            "node_event": "#0070C1",
            "node_math": "#267F99",
            "node_time": "#795E26",
            "node_entity": "#008000",
            "node_variable": "#AF00DB",
        }),
    ),
    "solarized_light": EditorTheme(
        id="solarized_light",
        label="Solarized Light",
        mode="light",
        default_rounding=3.0,
        default_border=1.0,
        colors=_palette({
            "bg": "#EEE8D5",
            "panel": "#FDF6E3",
            "panel_alt": "#EAE3CE",
            "popup": "#FDF6E3",
            "frame": "#F5EFDC",
            "frame_hover": "#E6DFCB",
            "frame_active": "#D8D0BA",
            "title": "#E8E1CC",
            "menubar": "#E4DEC9",
            "border": "#CFC8B4",
            "separator": "#DDD6C1",
            "text": "#586E75",
            "text_muted": "#839496",
            "text_disabled": "#A5B2B3",
            "accent": "#268BD2",
            "accent_hover": "#1A76B8",
            "accent_text": "#FDF6E3",
            "header": "#268BD2",
            "success": "#859900",
            "warning": "#B58900",
            "error": "#DC322F",
            "scrollbar": "#EAE3CE",
            "scroll_grab": "#BDB5A0",
            "tab": "#EAE3CE",
            "tab_active": "#FDF6E3",
            "viewport_bg": "#EAE3CE",
            "grid": "#D6CEB8",
            "node_event": "#268BD2",
            "node_math": "#6C71C4",
            "node_time": "#B58900",
            "node_entity": "#2AA198",
            "node_variable": "#D33682",
        }),
    ),
    "catppuccin_latte": EditorTheme(
        id="catppuccin_latte",
        label="Catppuccin Latte",
        mode="light",
        default_rounding=6.0,
        default_border=1.0,
        colors=_palette({
            "bg": "#EFF1F5",
            "panel": "#FFFFFF",
            "panel_alt": "#E6E9EF",
            "popup": "#FFFFFF",
            "frame": "#E6E9EF",
            "frame_hover": "#DCE0E8",
            "frame_active": "#CCD0DA",
            "title": "#E6E9EF",
            "menubar": "#DCE0E8",
            "border": "#BCC0CC",
            "separator": "#CCD0DA",
            "text": "#4C4F69",
            "text_muted": "#6C6F85",
            "text_disabled": "#9CA0B0",
            "accent": "#8839EF",
            "accent_hover": "#7225D6",
            "accent_text": "#FFFFFF",
            "header": "#7287FD",
            "success": "#40A02B",
            "warning": "#DF8E1D",
            "error": "#D20F39",
            "scrollbar": "#E6E9EF",
            "scroll_grab": "#ACB0BE",
            "tab": "#DCE0E8",
            "tab_active": "#FFFFFF",
            "viewport_bg": "#DCE0E8",
            "grid": "#C5CAD6",
            "node_event": "#1E66F5",
            "node_math": "#04A5E5",
            "node_time": "#DF8E1D",
            "node_entity": "#40A02B",
            "node_variable": "#EA76CB",
        }),
    ),
}


def available_themes() -> list[str]:
    """返回已注册主题 ID 列表（固定展示顺序）。"""
    return list(THEME_ORDER)


def get_theme(theme_id: str | None = None) -> EditorTheme:
    """按 ID 获取主题；未知或为空时回退至默认主题。"""
    if theme_id and theme_id in THEMES:
        return THEMES[theme_id]
    return THEMES[DEFAULT_THEME_ID]


def theme_label(theme_id: str) -> str:
    """返回主题显示名。"""
    return get_theme(theme_id).label
