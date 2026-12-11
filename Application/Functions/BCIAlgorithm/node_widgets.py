"""BCIAlgorithm 扩展自持节点卡片控件（Epoch 数据集 + FBCSP/CCA 算法节点）。

编辑器侧由 `Application.Editor.UI.panels.node_editor.widgets.core.discover_extension_widgets()`
按 manifest `node_widgets` 声明自动加载；运行时链路与 `node_pack.py` 永不导入本模块。
"""

from __future__ import annotations

from imgui_bundle import imgui

from Application.Core.NodeGraph.graph_constraints import (
    epoch_source_keys,
    model_source_keys,
    nodes_as_dicts,
)
from Application.Editor.I18n import t
from Application.Editor.UI.panels.node_editor.widgets.core import _ne_combo


# ══════════════════════════════════════════════════════════════
# Epoch Dataset (epoch 数据集) — Append / Count / Clear / Save / Load
# ══════════════════════════════════════════════════════════════


def _draw_epochs_picker(nid: int, inst, key: str, canvas, allow_auto: bool,
                        prop: str = "epochs_name") -> None:
    """数据集下拉（画布 Append/Load 源）; allow_auto → 首项 "(Auto)"（唯一源自动绑定）。"""
    sources = epoch_source_keys(nodes_as_dicts(canvas)) if canvas is not None else {}
    names = sorted(sources.keys())
    cur = str(inst.props.get(prop, "")).strip()
    values = ([""] if allow_auto else []) + names
    labels = ([t("common.auto")] if allow_auto else []) + names
    if cur and cur not in names:
        values.append(cur)
        labels.append(t("common.unlisted", name=cur))
    if not values:
        values, labels = [""], [t("common.no_datasets")]
    try:
        sel = values.index(cur)
    except ValueError:
        sel = 0
    imgui.dummy(imgui.ImVec2(0, 2))
    imgui.push_item_width(130)
    changed, new_idx = _ne_combo(f"##epochs_sel_{key}_{nid}", sel, labels)
    if changed:
        inst.props[prop] = values[new_idx]
    imgui.same_line()
    imgui.text_disabled(t("widget.epoch.dataset"))
    imgui.pop_item_width()
    imgui.dummy(imgui.ImVec2(0, 2))


def _draw_epoch_append_widgets(nid: int, inst, _canvas) -> None:
    """名称输入 + 实时条数提示（同扩展内直读 EpochDataset，锁保护）。"""
    imgui.dummy(imgui.ImVec2(0, 2))
    imgui.push_item_width(130)
    changed, v = imgui.input_text(f"##epochs_name_{nid}",
                                  str(inst.props.get("epochs_name", "")))
    if changed:
        inst.props["epochs_name"] = v
    imgui.same_line()
    imgui.text_disabled(t("widget.epoch.epochs"))
    imgui.pop_item_width()
    name = str(inst.props.get("epochs_name", "")).strip()
    hint = t("widget.epoch.name_hint")
    if name:
        try:
            from Application.Functions.BCIAlgorithm import epoch_stats
            stats, _why = epoch_stats(name)
            hint = (
                t("widget.epoch.stats", count=stats["count"], classes=stats["classes"])
                if stats
                else t("widget.epoch.not_captured")
            )
        except Exception:  # noqa: BLE001 — 统计拿不到不影响编辑
            pass
    imgui.text_disabled(hint)
    imgui.dummy(imgui.ImVec2(0, 2))


def _draw_epoch_count_widgets(nid: int, inst, _canvas) -> None:
    _draw_epochs_picker(nid, inst, "cnt", _canvas, allow_auto=True)


def _draw_epoch_clear_widgets(nid: int, inst, _canvas) -> None:
    _draw_epochs_picker(nid, inst, "clr", _canvas, allow_auto=True)


def _draw_epoch_save_widgets(nid: int, inst, _canvas) -> None:
    _draw_epochs_picker(nid, inst, "sav", _canvas, allow_auto=True)
    imgui.push_item_width(150)
    changed, v = imgui.input_text(f"##epochs_dir_{nid}",
                                  str(inst.props.get("save_dir", ".")))
    if changed:
        inst.props["save_dir"] = v
    imgui.same_line()
    imgui.text_disabled(t("widget.epoch.save_dir"))
    imgui.pop_item_width()


def _draw_epoch_load_widgets(nid: int, inst, _canvas) -> None:
    imgui.dummy(imgui.ImVec2(0, 2))
    imgui.push_item_width(130)
    changed, v = imgui.input_text(f"##epochs_name_{nid}",
                                  str(inst.props.get("epochs_name", "")))
    if changed:
        inst.props["epochs_name"] = v
    imgui.same_line()
    imgui.text_disabled(t("widget.epoch.epochs"))
    imgui.pop_item_width()
    imgui.push_item_width(220)
    changed, v = imgui.input_text(f"##epochs_file_{nid}",
                                  str(inst.props.get("file_path", "")))
    if changed:
        inst.props["file_path"] = v
    imgui.same_line()
    imgui.text_disabled(t("widget.epoch.npz_path"))
    imgui.pop_item_width()
    modes = ["replace", "append"]
    cur = str(inst.props.get("mode", "replace"))
    idx = modes.index(cur) if cur in modes else 0
    changed, ni = _ne_combo(f"##epochs_mode_{nid}", idx, [t("widget.epoch.replace"), t("widget.epoch.append")])
    if changed:
        inst.props["mode"] = modes[ni]
    imgui.same_line()
    imgui.text_disabled(t("widget.epoch.mode"))
    imgui.dummy(imgui.ImVec2(0, 2))


# ══════════════════════════════════════════════════════════════
# BCI Algorithm (FBCSP / CCA) — Init / Train / Test
# ══════════════════════════════════════════════════════════════


def _draw_band_editor(nid: int, inst) -> None:
    """bands 动态组编辑器（打包 props["bands"]: [[lo,hi], ...]; 空 = 普通 CSP）。"""
    bands = inst.props.get("bands")
    if not isinstance(bands, list):
        bands = [[4.0, 8.0], [8.0, 13.0], [13.0, 30.0]]
        inst.props["bands"] = bands
    imgui.text_disabled(t("widget.algorithm.bands", count=len(bands)))
    remove_idx = None
    for i, band in enumerate(list(bands)):
        if not isinstance(band, list) or len(band) < 2:
            band = [4.0, 8.0]
            bands[i] = band
        try:
            lo, hi = float(band[0]), float(band[1])
        except (TypeError, ValueError):
            lo, hi = 4.0, 8.0
        imgui.push_item_width(58)
        changed, v = imgui.input_float(f"##bd_lo_{nid}_{i}", lo, format="%.1f")
        if changed and 0.1 <= v < 500.0:
            band[0] = round(float(v), 2)
        imgui.same_line()
        imgui.text_disabled("-")
        imgui.same_line()
        changed, v = imgui.input_float(f"##bd_hi_{nid}_{i}", hi, format="%.1f")
        if changed and 0.1 < v <= 500.0:
            band[1] = round(float(v), 2)
        imgui.same_line()
        if imgui.small_button(f"-##bd_rm_{nid}_{i}"):
            remove_idx = i
        imgui.pop_item_width()
    if remove_idx is not None and 0 <= remove_idx < len(bands):
        bands.pop(remove_idx)
    if len(bands) < 16 and imgui.small_button(f"+##bd_add_{nid}"):
        bands.append([8.0, 13.0])
    imgui.same_line()
    imgui.text_disabled(t("widget.algorithm.add_band"))


def _draw_freq_editor(nid: int, inst) -> None:
    """freqs 动态组编辑器（>= 2 不限上限; props["freqs"]: [f, ...]）。"""
    freqs = inst.props.get("freqs")
    if not isinstance(freqs, list):
        freqs = [10.0, 12.0, 15.0]
        inst.props["freqs"] = freqs
    imgui.text_disabled(t("widget.algorithm.freqs", count=len(freqs)))
    remove_idx = None
    for i, f in enumerate(list(freqs)):
        try:
            v0 = float(f)
        except (TypeError, ValueError):
            v0 = 10.0
        imgui.push_item_width(70)
        changed, v = imgui.input_float(f"##fq_{nid}_{i}", v0, format="%.1f")
        if changed and 0.1 <= v <= 500.0:
            freqs[i] = round(float(v), 2)
        imgui.same_line()
        if imgui.small_button(f"-##fq_rm_{nid}_{i}"):
            remove_idx = i
        imgui.pop_item_width()
    if remove_idx is not None and len(freqs) > 2:
        freqs.pop(remove_idx)
    if imgui.small_button(f"+##fq_add_{nid}"):
        freqs.append(12.0)
    imgui.same_line()
    imgui.text_disabled(t("widget.algorithm.add_freq"))


def _draw_model_picker(nid: int, inst, key: str, canvas, kind: str) -> None:
    """模型下拉: kind="specs"（InitFBCSP 源） / "models"（TrainFBCSP 源）。"""
    src: dict = {}
    if canvas is not None:
        src = model_source_keys(nodes_as_dicts(canvas)).get(kind, {})
    names = sorted(src.keys())
    cur = str(inst.props.get("model_name", "")).strip()
    values = [""] + names
    labels = [t("common.auto")] + names
    if cur and cur not in names:
        values.append(cur)
        labels.append(t("common.unlisted", name=cur))
    try:
        sel = values.index(cur)
    except ValueError:
        sel = 0
    imgui.dummy(imgui.ImVec2(0, 2))
    imgui.push_item_width(130)
    changed, ni = _ne_combo(f"##model_sel_{key}_{nid}", sel, labels)
    if changed:
        inst.props["model_name"] = values[ni]
    imgui.same_line()
    imgui.text_disabled(t("widget.algorithm.model"))
    imgui.pop_item_width()
    imgui.dummy(imgui.ImVec2(0, 2))


def _draw_init_fbcsp_widgets(nid: int, inst, _canvas) -> None:
    imgui.dummy(imgui.ImVec2(0, 2))
    imgui.push_item_width(110)
    changed, v = imgui.input_text(f"##fb_name_{nid}",
                                  str(inst.props.get("model_name", "")))
    if changed:
        inst.props["model_name"] = v
    imgui.same_line()
    imgui.text_disabled(t("widget.algorithm.model"))
    imgui.pop_item_width()
    imgui.push_item_width(60)
    changed, v = imgui.input_int(f"##fb_m_{nid}",
                                 int(inst.props.get("n_components", 2)))
    if changed:
        inst.props["n_components"] = max(1, min(8, int(v)))
    imgui.same_line()
    imgui.text_disabled(t("widget.algorithm.csp_pairs"))
    imgui.pop_item_width()
    cls_keys = ["LDA", "SVM"]
    cur = str(inst.props.get("classifier", "LDA")).upper()
    idx = cls_keys.index(cur) if cur in cls_keys else 0
    changed, ni = _ne_combo(f"##fb_clf_{nid}", idx, cls_keys)
    if changed:
        inst.props["classifier"] = cls_keys[ni]
    imgui.same_line()
    imgui.text_disabled(t("widget.algorithm.classifier"))
    _draw_band_editor(nid, inst)


def _draw_train_fbcsp_widgets(nid: int, inst, _canvas) -> None:
    _draw_model_picker(nid, inst, "tr", _canvas, "specs")
    _draw_epochs_picker(nid, inst, "trds", _canvas, allow_auto=True,
                        prop="dataset_name")
    modes = ["train", "load"]
    cur = str(inst.props.get("mode", "train")).lower()
    idx = modes.index(cur) if cur in modes else 0
    changed, ni = _ne_combo(f"##tr_mode_{nid}", idx, [t("widget.algorithm.train"), t("widget.algorithm.load")])
    if changed:
        inst.props["mode"] = modes[ni]
    imgui.same_line()
    imgui.text_disabled(t("widget.algorithm.mode"))
    if modes[idx] == "load":
        imgui.push_item_width(200)
        changed, v = imgui.input_text(f"##tr_path_{nid}",
                                      str(inst.props.get("model_path", "")))
        if changed:
            inst.props["model_path"] = v
        imgui.same_line()
        imgui.text_disabled(t("widget.algorithm.model_npz"))
        imgui.pop_item_width()
    else:
        imgui.push_item_width(150)
        changed, v = imgui.input_text(f"##tr_save_{nid}",
                                      str(inst.props.get("save_path", "")))
        if changed:
            inst.props["save_path"] = v
        imgui.same_line()
        imgui.text_disabled(t("widget.algorithm.save_npz"))
        imgui.pop_item_width()
    imgui.text_disabled(t("widget.algorithm.blocks_exec"))


def _draw_test_fbcsp_widgets(nid: int, inst, _canvas) -> None:
    _draw_model_picker(nid, inst, "te", _canvas, "models")


def _draw_test_cca_widgets(nid: int, inst, _canvas) -> None:
    _draw_freq_editor(nid, inst)
    imgui.push_item_width(50)
    changed, v = imgui.input_int(f"##cca_h_{nid}",
                                 int(inst.props.get("n_harmonics", 3)))
    if changed:
        inst.props["n_harmonics"] = max(1, min(8, int(v)))
    imgui.same_line()
    imgui.text_disabled(t("widget.algorithm.harmonics"))
    imgui.pop_item_width()


# ══════════════════════════════════════════════════════════════
# 发现入口（编辑器侧 widgets.core.discover_extension_widgets 调用）
# ══════════════════════════════════════════════════════════════


def register_widgets(register) -> None:
    """注册 BCIAlgorithm 扩展的全部节点卡片控件。"""
    register("EpochAppend", _draw_epoch_append_widgets)
    register("EpochCount", _draw_epoch_count_widgets)
    register("EpochClear", _draw_epoch_clear_widgets)
    register("EpochSave", _draw_epoch_save_widgets)
    register("EpochLoad", _draw_epoch_load_widgets)
    register("InitFBCSP", _draw_init_fbcsp_widgets)
    register("TrainFBCSP", _draw_train_fbcsp_widgets)
    register("TestFBCSP", _draw_test_fbcsp_widgets)
    register("TestCCA", _draw_test_cca_widgets)
