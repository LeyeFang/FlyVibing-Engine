"""VirtualDevice 扩展自持节点卡片控件（SigGen / DevicePool）。

编辑器侧由 `Application.Editor.UI.panels.node_editor.widgets.core.discover_extension_widgets()`
按 manifest `node_widgets` 声明自动加载；运行时链路与 `node_pack.py` 永不导入本模块。
"""

from __future__ import annotations

from imgui_bundle import imgui

from Application.Core.NodeGraph.graph_constraints import device_inventory
from Application.Editor.I18n import t
from Application.Editor.UI.panels.node_editor.widgets.core import _ne_combo


# ══════════════════════════════════════════════════════════════
# 共用设备引用控件（池下拉 + 成员设备下拉）
# ══════════════════════════════════════════════════════════════


def _device_name_field(nid: int, inst, key: str, canvas=None) -> None:
    """通用设备引用控件: 池下拉 + 设备动态下拉（Start/Stop/Kill/Get 设备节点共用）。"""
    inv = (
        device_inventory(canvas)
        if canvas is not None
        else {"pools": {}, "global": [], "inits": {}, "assignments": {}}
    )
    pool_names = ["global"] + sorted(inv["pools"].keys())
    cur_pool = str(inst.props.get("pool", "")).strip()
    if cur_pool and cur_pool not in pool_names:
        pool_names.append(cur_pool)
    cur_pool = cur_pool or "global"
    try:
        pool_idx = pool_names.index(cur_pool)
    except ValueError:
        pool_idx = 0

    imgui.dummy(imgui.ImVec2(0, 2))
    imgui.push_item_width(92)
    changed, new_idx = _ne_combo(f"##pool_{key}_{nid}", pool_idx, pool_names)
    if changed:
        inst.props["pool"] = pool_names[new_idx]
        cur_pool = pool_names[new_idx]
    imgui.same_line()
    imgui.text_disabled(t("common.pool"))
    imgui.pop_item_width()

    if cur_pool == "global" or cur_pool not in inv["pools"]:
        members = list(inv.get("global", []))
    else:
        members = list(inv["pools"][cur_pool].get("members", []))
    members = sorted(members)

    cur = str(inst.props.get("device_name", "")).strip()
    values = [""] + members
    labels = [t("common.auto")] + members
    if cur and cur not in members:
        values.append(cur)
        labels.append(t("common.unlisted", name=cur))

    imgui.push_item_width(120)
    changed, sel = _ne_combo(f"##dev_{key}_{nid}", values.index(cur), labels)
    if changed and sel < len(values):
        inst.props["device_name"] = values[sel]
    imgui.same_line()
    imgui.text_disabled(t("common.device"))
    imgui.pop_item_width()
    imgui.dummy(imgui.ImVec2(0, 2))


# ══════════════════════════════════════════════════════════════
# SigGen (虚拟信号发生器) — IO ▸ SigGen
# ══════════════════════════════════════════════════════════════


def _draw_init_siggen_widgets(nid: int, inst, _canvas) -> None:
    """虚拟正弦源配置: 名称/通道/采样率/基频/步进/幅度/噪声/种子/导出。"""
    imgui.dummy(imgui.ImVec2(0, 2))
    imgui.push_item_width(140)
    p = inst.props

    changed, v = imgui.input_text(f"##sg_name_{nid}", str(p.get("device_name", "")))
    if changed:
        p["device_name"] = v
    imgui.same_line()
    imgui.text_disabled(t("common.name"))

    changed, nv = imgui.input_int(t("widget.siggen.ch") + f"##sg_ch_{nid}", int(p.get("channels", 8)))
    if changed:
        p["channels"] = max(1, min(256, nv))
    imgui.same_line()
    imgui.text_disabled(t("widget.siggen.ch_unit"))

    changed, nv = imgui.input_int(t("widget.siggen.fs") + f"##sg_fs_{nid}", int(p.get("sampling_rate", 512)))
    if changed:
        p["sampling_rate"] = max(1, min(38400, nv))
    imgui.same_line()
    imgui.text_disabled(t("unit.hz"))

    changed, nv = imgui.input_float(t("widget.siggen.f0") + f"##sg_f0_{nid}", float(p.get("frequency", 10.0)))
    if changed:
        p["frequency"] = nv
    imgui.same_line()
    imgui.text_disabled(t("unit.hz_base"))

    changed, nv = imgui.input_float(t("widget.siggen.df") + f"##sg_df_{nid}", float(p.get("freq_step", 2.0)))
    if changed:
        p["freq_step"] = max(0.0, nv)
    imgui.same_line()
    imgui.text_disabled(t("unit.hz_per_ch"))

    changed, nv = imgui.input_float(t("widget.siggen.amp") + f"##sg_amp_{nid}", float(p.get("amplitude_uv", 50.0)))
    if changed:
        p["amplitude_uv"] = max(0.0, nv)
    imgui.same_line()
    imgui.text_disabled(t("unit.uv"))

    changed, nv = imgui.input_float(t("widget.siggen.noise") + f"##sg_noise_{nid}", float(p.get("noise_uv", 0.0)))
    if changed:
        p["noise_uv"] = max(0.0, nv)
    imgui.same_line()
    imgui.text_disabled(t("unit.uv_rms"))

    changed, nv = imgui.input_int(t("widget.siggen.seed") + f"##sg_seed_{nid}", int(p.get("seed", 0)))
    if changed:
        p["seed"] = nv
    imgui.same_line()
    imgui.text_disabled(t("widget.siggen.seed"))

    fmt_keys = ["npz", "csv"]
    fmt = str(p.get("export_format", "npz"))
    idx = fmt_keys.index(fmt) if fmt in fmt_keys else 0
    changed, new_idx = _ne_combo(f"##sg_fmt_{nid}", idx, [t("widget.siggen.npz"), t("widget.siggen.csv")])
    if changed:
        p["export_format"] = fmt_keys[new_idx]
    imgui.same_line()
    imgui.text_disabled(t("widget.siggen.format"))

    changed, v = imgui.input_text(f"##sg_dir_{nid}", str(p.get("save_dir", ".")))
    if changed:
        p["save_dir"] = v
    imgui.same_line()
    imgui.text_disabled(t("widget.siggen.save_dir"))

    changed, nv = imgui.input_float(t("widget.siggen.buffer") + f"##sg_buf_{nid}", float(p.get("buffer_seconds", 10.0)))
    if changed:
        p["buffer_seconds"] = max(0.1, min(600.0, nv))
    imgui.same_line()
    imgui.text_disabled(t("unit.seconds_window"))

    imgui.pop_item_width()
    imgui.dummy(imgui.ImVec2(0, 2))


def _draw_start_siggen_widgets(nid: int, inst, _canvas) -> None:
    _device_name_field(nid, inst, "sgstart", _canvas)


def _draw_stop_siggen_widgets(nid: int, inst, _canvas) -> None:
    _device_name_field(nid, inst, "sgstop", _canvas)
    imgui.push_item_width(90)
    scope_keys = ["session", "buffer"]
    scope = str(inst.props.get("save_scope", "session"))
    idx = scope_keys.index(scope) if scope in scope_keys else 0
    changed, new_idx = _ne_combo(f"##sg_scope_{nid}", idx, [t("widget.siggen.session"), t("widget.siggen.buffer_scope")])
    if changed:
        inst.props["save_scope"] = scope_keys[new_idx]
    imgui.same_line()
    imgui.text_disabled(t("widget.siggen.save"))
    imgui.pop_item_width()


def _draw_kill_siggen_widgets(nid: int, inst, _canvas) -> None:
    _device_name_field(nid, inst, "sgkill", _canvas)


def _draw_get_siggen_widgets(nid: int, inst, _canvas) -> None:
    _device_name_field(nid, inst, "sgget", _canvas)


# ══════════════════════════════════════════════════════════════
# Device Pool (IO ▸ Pool) — Create / Add / Kill
# ══════════════════════════════════════════════════════════════


def _draw_create_pool_widgets(nid: int, inst, _canvas) -> None:
    """池名输入（空 → 回退池键 pool#<nid>, 与校验器一致）。"""
    imgui.dummy(imgui.ImVec2(0, 2))
    imgui.push_item_width(130)
    changed, v = imgui.input_text(f"##pool_name_{nid}",
                                  str(inst.props.get("pool_name", "")))
    if changed:
        inst.props["pool_name"] = v
    imgui.same_line()
    imgui.text_disabled(t("device.pool_name"))
    imgui.pop_item_width()
    imgui.dummy(imgui.ImVec2(0, 2))


def _draw_pool_picker(nid: int, inst, key: str, canvas, allow_auto: bool) -> None:
    """已注册(画布)池下拉; allow_auto → 首项 "(Auto)" (空名 + 唯一 Create 自动绑定)。"""
    inv = device_inventory(canvas)
    names = sorted(inv["pools"].keys())
    cur = str(inst.props.get("pool_name", "")).strip()
    values = ([""] if allow_auto else []) + names
    labels = ([t("common.auto")] if allow_auto else []) + names
    if cur and cur not in names:
        values.append(cur)
        labels.append(t("common.unlisted", name=cur))
    if not values:
        values, labels = [""], [t("common.no_pools")]
    try:
        sel = values.index(cur)
    except ValueError:
        sel = 0
    imgui.dummy(imgui.ImVec2(0, 2))
    imgui.push_item_width(130)
    changed, new_idx = _ne_combo(f"##pool_sel_{key}_{nid}", sel, labels)
    if changed:
        inst.props["pool_name"] = values[new_idx]
    imgui.same_line()
    imgui.text_disabled(t("common.pool"))
    imgui.pop_item_width()
    imgui.dummy(imgui.ImVec2(0, 2))


def _draw_add_pool_widgets(nid: int, inst, _canvas) -> None:
    """池选择 + 来源设备展示（device pin 上游 Init 的会话键）。"""
    _draw_pool_picker(nid, inst, "add", _canvas, allow_auto=False)
    inv = device_inventory(_canvas)
    src_nid = next((k for k, a in inv["assignments"].items() if a["add"] == nid), None)
    src = inv["inits"].get(src_nid, "") if src_nid is not None else ""
    imgui.text_disabled(t("device.pin_unlinked") if not src else f"  <- {src}")


def _draw_kill_pool_widgets(nid: int, inst, _canvas) -> None:
    _draw_pool_picker(nid, inst, "kill", _canvas, allow_auto=True)


# ══════════════════════════════════════════════════════════════
# 发现入口（编辑器侧 widgets.core.discover_extension_widgets 调用）
# ══════════════════════════════════════════════════════════════


def register_widgets(register) -> None:
    """注册 VirtualDevice 扩展的全部节点卡片控件。"""
    register("InitSigGenDevice", _draw_init_siggen_widgets)
    register("StartSigGenRecord", _draw_start_siggen_widgets)
    register("StopSigGenRecord", _draw_stop_siggen_widgets)
    register("KillSigGenDevice", _draw_kill_siggen_widgets)
    register("GetSigGenData", _draw_get_siggen_widgets)
    register("CreateDevicePool", _draw_create_pool_widgets)
    register("AddToDevicePool", _draw_add_pool_widgets)
    register("KillDevicePool", _draw_kill_pool_widgets)
