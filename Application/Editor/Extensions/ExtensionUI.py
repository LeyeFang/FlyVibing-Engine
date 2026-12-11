"""Extension UI 桥 — `ctx.ui` 的宿主侧实现（M1）。

协议: Doc/ExtDev/extension_dev_protocol.md §7（UI 规范）; 大纲: Doc/Dev/extension_protocol.md §5.1。

职责:
  - `register_window(name, draw_fn, ...)` — 把扩展的绘制函数注册为编辑器面板
    （创建 ExtensionPanel 并注册进 UIManager; 自动出现在 View 菜单与 DockSpace）;
  - `unregister_window(name)` / `purge(ext_id)` — 注销（卸载保险丝由 ExtensionManager 调用）;
  - **异常遏制**（协议 §7 第 3 条）: draw_fn 异常 → 本帧跳过 + 计数;
    连续 `_QUARANTINE_AFTER` 帧异常 → 自动隐藏（可经扩展 Rescan 恢复）。

线程纪律:
  - register/unregister 在装配期/主线程调用（与 ctx.ops 注册同侧）;
  - draw_fn 在渲染线程的 `UIManager.draw_all` 帧内被调用 — 禁止自建 imgui context、
    禁止跨帧持有 imgui 对象; 后台线程 → UI 数据必须经快照/`ctx.ui.post`（[M1 后续]）。

命名冲突: 窗口名与既有面板（含其它扩展）重名 → `ValueError`（不静默改写）。
"""

from __future__ import annotations

import traceback

from imgui_bundle import imgui

from Application.Editor.UI.BasePanel import BasePanel

# 连续异常帧数阈值 — 达到即隔离该窗口（协议 §7.3）
_QUARANTINE_AFTER = 120


class ExtensionPanel(BasePanel):
    """扩展贡献窗口 — 包装扩展 draw_fn（异常遏制 + 隔离记录 + 关闭策略）。

    close_policy（窗口生命周期完备性 — dev protocol §7）:
      "hide"    仅隐藏（默认）; "disable" 关闭即请求停用扩展; "custom" 仅回调。
    用户点击 X → visible True→False → `_notify_closed()` → on_ui_event("closed", name)
    + （disable 策略）ExtensionManager.request_disable。
    """

    def __init__(self, name: str, draw_fn, ext_id: str,
                 visible: bool = True, flags: imgui.WindowFlags = imgui.WindowFlags_.none,
                 on_closed=None, close_policy: str = "hide",
                 show_on_enable: bool = True,
                 first_pos: tuple[float, float] | None = None,
                 first_size: tuple[float, float] | None = None) -> None:
        super().__init__()
        self.name = str(name)
        self._ext_id = ext_id              # 先于 visible 赋值（见 visible setter 的构造保护）
        # ★ 直接写后备字段：构造期不落盘（否则扩展声明 visible=True 就会永久自开）
        self._visible = bool(visible)
        self.flags = flags
        self.first_use_pos = first_pos
        self.first_use_size = first_size
        self._draw_fn = draw_fn
        self._error_streak = 0
        self._last_error = ""
        self._on_closed = on_closed          # callable(name) — 宿主钩子（由 ExtensionUI 组装）
        self.close_policy = str(close_policy)
        self.show_on_enable = bool(show_on_enable)

    # ── 可见性（单一咽喉 — 勾选框/持久意图跟着它走） ──
    #
    # 任何路径（菜单/View 菜单/`ui.panel` op/`show_all`/`hide_all`/用户 X/隔离器）
    # 最终都落在 `panel.visible = ...`，所以在这里落盘就无需在每个入口重复 ——
    # 也不会出现“面板关了但菜单还勾着”（两者读的是同一个值）。
    @property
    def visible(self) -> bool:
        return bool(getattr(self, "_visible", False))

    @visible.setter
    def visible(self, value) -> None:
        value = bool(value)
        if getattr(self, "_visible", False) == value:
            return
        self._visible = value
        name = getattr(self, "name", "")
        if not name:
            return
        try:
            from Application.Editor.Extensions.ExtensionManager import ExtensionManager
            # 按**窗口名**记（不是 ext id）— 附属窗口也要能恢复
            ExtensionManager.set_panel_intent(name, value)
        except Exception:  # noqa: BLE001 — 持久化失败不得拖垮帧
            traceback.print_exc()

    # ── 供 ExtensionUI / ExtensionManager 读取 ──
    @property
    def ext_id(self) -> str:
        return self._ext_id

    def begin_panel(self) -> bool:
        """覆写: 检测用户关闭（X）→ 派发关闭事件（区分于 programmatic visible 翻转）。"""
        was_visible = self.visible
        expanded = super().begin_panel()
        if was_visible and not self.visible:
            print(f"[Extensions] window closed by user: '{self.name}' (policy={self.close_policy})")
            self._notify_closed()
        return expanded

    def _notify_closed(self) -> None:
        """关闭事件派发（begin_panel 自动调用; 单元测试可直接调用）。"""
        if self._on_closed is None:
            return
        try:
            self._on_closed(self.name)
        except Exception:  # noqa: BLE001 — 事件处理异常不得拖垮帧
            traceback.print_exc()

    def draw(self) -> None:
        """渲染线程帧内调用 — 异常遏制: 本帧跳过 + 连续异常隔离。"""
        try:
            self._draw_fn()
            self._error_streak = 0
        except Exception as e:  # noqa: BLE001 — 扩展绘制异常不得拖垮编辑器
            self._error_streak += 1
            self._last_error = f"{type(e).__name__}: {e}"
            # 首次异常与达到隔离阈值时打印 traceback（避免逐帧刷屏）
            if self._error_streak == 1 or self._error_streak == _QUARANTINE_AFTER:
                traceback.print_exc()
            if self._error_streak >= _QUARANTINE_AFTER:
                self.visible = False
                print(f"[Extensions] window '{self.name}' quarantined after "
                      f"{self._error_streak} consecutive draw errors: {self._last_error}")


class ExtensionUI:
    """注入到 `ExtensionContext.ui` 的窗口注册门面（每个扩展一个实例）。"""

    def __init__(self, ext_id: str, instance=None) -> None:
        self._ext_id = ext_id
        self._instance = instance      # 扩展实例（关闭事件回派 on_ui_event; 可为 None）

    # ── 注册 / 注销 ──────────────────────────────────────────────

    def register_window(self, name: str, draw_fn, visible: bool = False, flags=None,
                        close_policy: str = "hide",
                        show_on_enable: bool = True,
                        first_pos: tuple[float, float] | None = None,
                        first_size: tuple[float, float] | None = None) -> str:
        """注册扩展窗口。

        Args:
            name:   窗口显示名（全局唯一 — 与内置面板/其它扩展重名则报错）;
            draw_fn: 无参绘制函数（在 imgui.begin/end 之间被调用 — 只画内容）;
            visible: 初始可见性（默认 False — 启动只保留主工作区三个标签页;
                     用户启用扩展时 ExtensionManager.enable → show_all 会重新打开）;
            flags:  imgui.WindowFlags（None = 默认）;
            close_policy: 窗口关闭（X）语义 —
                "hide"（默认）仅隐藏 / "disable" 关闭即请求停用扩展（菜单勾选同步消失） /
                "custom" 仅回调 on_ui_event。生命周期完备性见 dev protocol §7。
            show_on_enable: enable 时是否自动弹出。主面板保持 True；
                附属/管理窗口设 False（由主面板按钮或 View 菜单按需打开）。
            first_pos: 首次出现位置 (x, y)（None = ImGui 默认级联）。
                附属窗口用它错开主面板。
            first_size: 首次出现尺寸 (w, h)（None = 自动适应内容）。
        Returns:
            注册后的窗口名（与 name 相同 — 供 unregister_window 使用）。
        """
        if close_policy not in ("hide", "disable", "custom"):
            raise ValueError(f"unknown close_policy: {close_policy!r} (expected hide/disable/custom)")
        from Application.Editor.UI.UIManager import UIManager
        full = str(name)
        if not full:
            raise ValueError("window name must not be empty")
        if UIManager.find(full) is not None:
            raise ValueError(f"window name already registered: {full!r}")
        panel = ExtensionPanel(full, draw_fn, self._ext_id,
                               visible=visible,
                               flags=flags if flags is not None else imgui.WindowFlags_.none,
                               on_closed=self._make_on_closed(close_policy),
                               close_policy=close_policy,
                               show_on_enable=show_on_enable,
                               first_pos=first_pos,
                               first_size=first_size)
        UIManager.register(panel)
        return full

    def _make_on_closed(self, policy: str):
        """组装关闭回调: 回派 on_ui_event + （disable 策略）入队停用请求。"""
        def _callback(name: str) -> None:
            instance = self._instance
            if instance is not None:
                handler = getattr(instance, "on_ui_event", None)
                if callable(handler):
                    try:
                        handler("closed", name)
                    except Exception:  # noqa: BLE001 — 扩展回调异常隔离
                        traceback.print_exc()
            if policy == "disable":
                try:
                    from Application.Editor.Extensions.ExtensionManager import ExtensionManager
                    ExtensionManager.request_disable(self._ext_id)
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
        return _callback

    def unregister_window(self, name: str) -> bool:
        """注销本扩展注册的窗口。返回是否找到并移除。"""
        from Application.Editor.UI.UIManager import UIManager
        panel = UIManager.find(str(name))
        if isinstance(panel, ExtensionPanel) and panel.ext_id == self._ext_id:
            return UIManager.unregister(panel)
        return False

    def show_window(self, name: str) -> bool:
        """把本扩展的某个窗口置为可见（供面板内“打开 XXX”按钮使用，与 View 菜单同路径）。

        Returns: 是否找到并打开了该窗口（非本扩展/不存在 → False，不抛错）。
        """
        from Application.Editor.UI.UIManager import UIManager
        panel = UIManager.find(str(name))
        if isinstance(panel, ExtensionPanel) and panel.ext_id == self._ext_id:
            panel.visible = True
            return True
        return False

    # ── 节点卡片自定义控件注册（动态注册，随 purge 回收） ────────

    def register_node_widget(self, node_type: str, draw_fn) -> str:
        """为本扩展的节点类型注册自定义卡片内联控件（不能覆盖核心或其他扩展控件）。"""
        from Application.Editor.UI.panels.node_editor.widgets.core import (
            register_extension_widget,
        )
        register_extension_widget(self._ext_id, node_type, draw_fn, source="runtime")
        return str(node_type)

    def unregister_node_widget(self, node_type: str) -> bool:
        """注销本扩展经 `register_node_widget` 注册的卡片控件。"""
        from Application.Editor.UI.panels.node_editor.widgets.core import (
            unregister_extension_widget,
        )
        return unregister_extension_widget(self._ext_id, node_type)

    # ── 宿主保险丝（ExtensionManager 卸载路径调用） ───────────────

    @classmethod
    def purge(cls, ext_id: str) -> None:
        """移除某扩展的全部已注册窗口与动态节点控件（on_disable/on_unload 后由管理器调用）。"""
        from Application.Editor.UI.UIManager import UIManager
        for panel in list(UIManager._panels):
            if isinstance(panel, ExtensionPanel) and panel.ext_id == ext_id:
                UIManager.unregister(panel)
        try:
            from Application.Editor.UI.panels.node_editor.widgets.core import (
                unregister_extension_widgets,
            )
            unregister_extension_widgets(ext_id, include_discovered=False)
        except Exception:  # noqa: BLE001 — 无节点编辑器环境降级
            pass

    @classmethod
    def show_all(cls, ext_id: str) -> None:
        """把某扩展的主窗口置为可见（enable 时宿主重置 — “勾选启用 = 想看面板”）。

        配合 close_policy="hide": 用户 X 隐藏后, 再次勾选启用即重新打开
        （菜单勾选/窗口可见性闭环）; 由 ExtensionManager.enable 调用。
        注册时 `show_on_enable=False` 的附属窗口不受影响（按需打开）。
        """
        from Application.Editor.UI.UIManager import UIManager
        for panel in list(UIManager._panels):
            if (isinstance(panel, ExtensionPanel) and panel.ext_id == ext_id
                    and getattr(panel, "show_on_enable", True)):
                panel.visible = True

    @classmethod
    def hide_all(cls, ext_id: str) -> int:
        """隐藏某扩展的**全部**窗口（不停用 — 对称于 `show_all`）。

        与 `show_all` 不同，这里不管 `show_on_enable`：用户点“关”就该全关。
        注意：这里走 programmatic 路径（直接置 visible=False），不会触发
        `_notify_closed`，所以不产生 on_ui_event("closed") 也不会触发 disable 策略。
        Returns: 实际被隐藏的窗口数。
        """
        from Application.Editor.UI.UIManager import UIManager
        hidden = 0
        for panel in list(UIManager._panels):
            if (isinstance(panel, ExtensionPanel) and panel.ext_id == ext_id
                    and bool(panel.visible)):
                panel.visible = False
                hidden += 1
        return hidden
