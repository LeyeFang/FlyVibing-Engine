"""AgentPanel — built-in always-ready ACP agent workspace chat panel."""

from __future__ import annotations

from imgui_bundle import imgui

from Application.Editor.Agent.AgentPrompts import STARTER_IDS
from Application.Editor.Agent.AgentService import AgentService
from Application.Editor.I18n import t
from Application.Editor.UI.BasePanel import BasePanel
from Application.Editor.UI.PanelStyle import ERROR_RED, SUCCESS_GREEN, WARNING_AMBER
from Application.Editor.UI.panels.SettingsPanel import SettingsPanel


def _rgba(rgb: tuple[float, float, float], alpha: float = 1.0) -> imgui.ImVec4:
    """Convert PanelStyle 3-tuple RGB to ImGui 4-component ImVec4."""
    return imgui.ImVec4(float(rgb[0]), float(rgb[1]), float(rgb[2]), float(alpha))


_COL_READY = _rgba(SUCCESS_GREEN)
_COL_BUSY = _rgba(WARNING_AMBER)
_COL_ERROR = _rgba(ERROR_RED)
_COL_IDLE = imgui.ImVec4(0.65, 0.65, 0.65, 1.0)
_COL_USER = imgui.ImVec4(0.55, 0.80, 1.0, 1.0)


def _status_text_and_color(status: str) -> tuple[str, imgui.ImVec4]:
    if status == "ready":
        return t("agent.status.ready"), _COL_READY
    if status == "busy":
        return t("agent.status.busy"), _COL_BUSY
    if status == "connecting":
        return t("agent.status.connecting"), _COL_BUSY
    if status == "error":
        return t("agent.status.error"), _COL_ERROR
    return t("agent.status.disconnected"), _COL_IDLE


def _role_text(role: str) -> str:
    if role == "user":
        return t("agent.role.user")
    if role == "assistant":
        return t("agent.role.assistant")
    return t("agent.role.system")


def _text_disabled_wrapped(text: str) -> None:
    col = imgui.get_style_color_vec4(imgui.Col_.text_disabled)
    imgui.push_style_color(imgui.Col_.text, col)
    imgui.text_wrapped(text)
    imgui.pop_style_color()


def _starter_title(starter_id: str) -> str:
    if starter_id == "ssvep":
        return t("agent.starter.ssvep.title")
    if starter_id == "mi":
        return t("agent.starter.mi.title")
    if starter_id == "cue_window":
        return t("agent.starter.cue_window.title")
    return t("agent.starter.diagnose.title")


def _starter_desc(starter_id: str) -> str:
    if starter_id == "ssvep":
        return t("agent.starter.ssvep.desc")
    if starter_id == "mi":
        return t("agent.starter.mi.desc")
    if starter_id == "cue_window":
        return t("agent.starter.cue_window.desc")
    return t("agent.starter.diagnose.desc")


def _starter_prompt(starter_id: str, scene_label: str) -> str:
    scene = str(scene_label or "").strip() or t("agent.starter.default_scene")
    if starter_id == "ssvep":
        return t("agent.starter.ssvep.prompt", scene=scene)
    if starter_id == "mi":
        return t("agent.starter.mi.prompt", scene=scene)
    if starter_id == "cue_window":
        return t("agent.starter.cue_window.prompt", scene=scene)
    return t("agent.starter.diagnose.prompt", scene=scene)


def _draw_config_strip(snap: dict) -> None:
    """Render inline ACP Mode/Model/Config selectors (SolidCraft style)."""
    status = snap.get("status")
    disabled = status != "ready"
    imgui.begin_disabled(disabled)

    cfg_opts = snap.get("config_options") or []
    rendered_cats: set[str] = set()
    first = True
    for opt in cfg_opts:
        if opt.get("type") not in (None, "select"):
            continue
        choices = [c for c in (opt.get("options") or []) if isinstance(c, dict) and "value" in c]
        if not choices:
            continue
        cfg_id = str(opt.get("id") or "")
        cat = str(opt.get("category") or cfg_id)
        if cat:
            rendered_cats.add(cat)
        values = [str(c["value"]) for c in choices]
        labels = [str(c.get("name") or c["value"]) for c in choices]
        cur = str(opt.get("currentValue") or values[0])
        idx = values.index(cur) if cur in values else 0
        if not first:
            imgui.same_line()
        first = False
        imgui.set_next_item_width(130.0)
        title = str(opt.get("name") or cfg_id)
        changed, nidx = imgui.combo(f"{title}##acp_cfg_{cfg_id}", idx, labels)
        if changed and not disabled:
            AgentService.set_config_option_async(cfg_id, values[nidx])

    modes = snap.get("modes") or {}
    avail_modes = modes.get("availableModes") or []
    if avail_modes and "mode" not in rendered_cats:
        values = [str(m.get("id") or "") for m in avail_modes if m.get("id")]
        labels = [str(m.get("name") or m.get("id") or "") for m in avail_modes if m.get("id")]
        if values:
            cur = str(modes.get("currentModeId") or values[0])
            idx = values.index(cur) if cur in values else 0
            if not first:
                imgui.same_line()
            first = False
            imgui.set_next_item_width(130.0)
            changed, nidx = imgui.combo(f"{t('agent.config.mode')}##acp_mode", idx, labels)
            if changed and not disabled:
                AgentService.set_mode_async(values[nidx])

    models = snap.get("models") or {}
    avail_models = models.get("availableModels") or []
    if avail_models and "model" not in rendered_cats:
        values = [str(m.get("modelId") or m.get("id") or "") for m in avail_models if m.get("modelId") or m.get("id")]
        labels = [str(m.get("name") or m.get("modelId") or "") for m in avail_models if m.get("modelId") or m.get("id")]
        if values:
            cur = str(models.get("currentModelId") or values[0])
            idx = values.index(cur) if cur in values else 0
            if not first:
                imgui.same_line()
            first = False
            imgui.set_next_item_width(150.0)
            changed, nidx = imgui.combo(f"{t('agent.config.model')}##acp_model", idx, labels)
            if changed and not disabled:
                AgentService.set_model_async(values[nidx])

    imgui.end_disabled()


class AgentPanel(BasePanel):
    """Primary Agent chat workspace powered by always-ready local ACP sessions."""

    name = "Agent"
    title_key = "panel.agent"
    visible = True

    def __init__(self) -> None:
        super().__init__()
        self._input_text: str = ""
        self._last_seen_version: int = -1

    def draw(self) -> None:
        AgentService.maybe_auto_connect()
        snap = AgentService.snapshot()
        status = str(snap.get("status") or "disconnected")
        info = snap.get("agent_info") or {}
        agent_title = str(info.get("title") or info.get("name") or snap.get("preset") or "")
        agent_ver = str(info.get("version") or "")

        # ── Toolbar (always-ready dsh-ntr style; no Connect gate) ──
        st_label, st_color = _status_text_and_color(status)
        header = f"{st_label} - {agent_title} {agent_ver}".strip() if agent_title else st_label
        imgui.text_colored(st_color, header)

        imgui.begin_disabled(status in ("connecting", "busy"))
        if imgui.small_button(f"{t('agent.action.new_session')}##agent_new_sess"):
            AgentService.new_session_async()
        imgui.end_disabled()

        imgui.same_line()
        imgui.begin_disabled(status == "connecting")
        if imgui.small_button(f"{t('agent.action.reconnect')}##agent_reconnect"):
            AgentService.connect_async()
        imgui.end_disabled()

        imgui.same_line()
        if imgui.small_button(f"{t('agent.action.settings')}##agent_settings"):
            SettingsPanel.open("agent")

        if snap.get("mcp_attached"):
            imgui.same_line()
            imgui.text_disabled(t("agent.mcp.attached"))

        # ── Inline ACP config options ──
        if (snap.get("config_options") or (snap.get("modes") or {}).get("availableModes")
                or (snap.get("models") or {}).get("availableModels")):
            _draw_config_strip(snap)

        if snap.get("last_error"):
            imgui.text_colored(_COL_ERROR, str(snap["last_error"]))

        # ── Pending permission gate ──
        pending = snap.get("pending_permissions") or []
        if pending:
            req = pending[0]
            imgui.separator()
            perm_title = t("agent.permission.title", title=str(req.get("title") or "tool"))
            imgui.text_colored(_COL_BUSY, perm_title)
            req_id = req.get("id")
            for idx, opt in enumerate(req.get("options") or []):
                opt_id = str(opt.get("optionId") or "")
                opt_name = str(opt.get("name") or opt_id)
                if not opt_id:
                    continue
                if idx > 0:
                    imgui.same_line()
                if imgui.small_button(f"{opt_name}##perm_{idx}"):
                    AgentService.resolve_permission(req_id, opt_id)
            if req.get("options"):
                imgui.same_line()
            if imgui.small_button(f"{t('agent.action.cancel')}##perm_cancel"):
                AgentService.resolve_permission(req_id, None)
            imgui.separator()

        # ── Transcript (unconditional end_child!) ──
        footer_h = 104.0
        child_open = imgui.begin_child(
            "##agent_transcript",
            imgui.ImVec2(0.0, -footer_h),
            imgui.ChildFlags_.borders,
        )
        if child_open:
            messages = snap.get("messages") or []
            if not messages:
                _text_disabled_wrapped(t("agent.empty_hint"))
                imgui.spacing()
                imgui.separator()
                imgui.text_disabled(t("agent.starter.header"))
                scene_label = str(snap.get("active_scene") or "").strip()
                for sid in STARTER_IDS:
                    lbl = _starter_title(sid)
                    if imgui.button(f"{lbl}##agent_starter_{sid}", imgui.ImVec2(-1.0, 0.0)):
                        self._input_text = _starter_prompt(sid, scene_label)
                    if imgui.is_item_hovered():
                        imgui.set_tooltip(_starter_desc(sid))
            for idx, msg in enumerate(messages):
                if idx > 0:
                    imgui.separator()
                role = str(msg.get("role") or "system")
                role_lbl = _role_text(role)
                if role == "user":
                    imgui.text_colored(_COL_USER, role_lbl)
                elif role == "assistant":
                    imgui.text_colored(_COL_READY, role_lbl)
                else:
                    imgui.text_disabled(role_lbl)

                thought = str(msg.get("thought") or "")
                if thought:
                    if imgui.tree_node(f"{t('agent.thought.label')}##thought_{idx}"):
                        imgui.text_wrapped(thought)
                        imgui.tree_pop()

                for tc in msg.get("tool_calls") or []:
                    tc_line = t(
                        "agent.tool.line",
                        status=str(tc.get("status") or "pending"),
                        title=str(tc.get("title") or "tool"),
                    )
                    imgui.text_disabled(tc_line)

                body = str(msg.get("text") or "")
                if body:
                    imgui.text_wrapped(body)

            ver = int(snap.get("version") or 0)
            if ver != self._last_seen_version:
                imgui.set_scroll_here_y(1.0)
                self._last_seen_version = ver
        imgui.end_child()

        # ── Always-available prompt composer ──
        changed, new_text = imgui.input_text_multiline(
            "##agent_prompt",
            self._input_text,
            imgui.ImVec2(-1.0, 62.0),
        )
        if changed:
            self._input_text = new_text

        ctrl_enter = (
            imgui.is_item_focused()
            and imgui.get_io().key_ctrl
            and (imgui.is_key_pressed(imgui.Key.enter, False)
                 or imgui.is_key_pressed(imgui.Key.keypad_enter, False))
        )
        can_send = status != "busy" and bool(self._input_text.strip())
        if ctrl_enter and can_send:
            prompt_to_send = self._input_text.strip()
            self._input_text = ""
            AgentService.send_prompt_async(prompt_to_send)

        imgui.begin_disabled(not can_send)
        if imgui.button(f"{t('agent.action.send')}##agent_send"):
            prompt_to_send = self._input_text.strip()
            self._input_text = ""
            AgentService.send_prompt_async(prompt_to_send)
        imgui.end_disabled()

        if status == "busy":
            imgui.same_line()
            if imgui.button(f"{t('agent.action.stop')}##agent_stop"):
                AgentService.cancel_prompt()

        imgui.same_line()
        if imgui.small_button(f"{t('agent.action.clear')}##agent_clear"):
            AgentService.clear_messages()

        imgui.same_line()
        imgui.text_disabled(t("agent.prompt.hint"))
