"""节点编辑器 — 各节点类型的内联控件 (Widget) 包。

注册表模式：核心 widget 函数通过 @register 装饰器注册（注册表在 core.py），
扩展节点卡片控件由各扩展自持 `node_widgets.py`（`discover_extension_widgets()` 自动发现）
或经 `ctx.ui.register_node_widget()` 动态注册；panel.py 调用 draw_node_widgets(nid, inst, canvas)
自动分发。

核心子模块在末尾统一导入 —— import 即注册：
  flow_io       通用/流程节点（IO·逻辑·计时·变量·常量）
  flow_input    输入事件/状态节点（OnKeyPressed / IsKeyDown 等）
  entity_comp   实体/组件节点
  media         动态媒体节点（ShowMedia — PIE 播放驱动）
  text          文字节点（SetText）
  ui            运行期 UI 节点（SetUIVisible / OnUIClick / GetUIValue）
"""

from __future__ import annotations

from .core import (  # noqa: F401 — 对外兼容面 (panel.py 只需 draw_node_widgets)
    discover_extension_widgets,
    draw_node_widgets,
    has_registered_widget,
    register,
    register_extension_widget,
    reload_extension_widgets,
    unregister_extension_widget,
    unregister_extension_widgets,
    widget_owner,
    _ne_combo,
)

# ── 核心子模块：导入即注册（不要删除）──
from . import flow_io  # noqa: F401,E402
from . import flow_input  # noqa: F401,E402
from . import entity_comp  # noqa: F401,E402
from . import media  # noqa: F401,E402
from . import text  # noqa: F401,E402
from . import ui  # noqa: F401,E402

# ── 扩展自持节点控件：按 manifest `node_widgets` / `node_widgets.py` 自动发现 ──
discover_extension_widgets()
