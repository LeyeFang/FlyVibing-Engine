"""
节点编辑器 — 各节点类型的内联控件 (Widget)。

采用注册表模式：
- 核心节点类型的 widget 函数通过 @register 装饰器注册；
- 扩展节点优先使用 node_pack.py 的声明式 `fields`（由 _draw_declared_fields 通用渲染），
  复杂联动控件由扩展目录自持 `node_widgets.py`（manifest `node_widgets` 或约定名，
  由 `discover_extension_widgets()` 在编辑器侧自动发现）或经 `ctx.ui.register_node_widget()`
  动态注册；
- panel.py 只需调用 draw_node_widgets(nid, inst, canvas) 即可自动分发。
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Callable

from imgui_bundle import imgui

from Application.Core.NodeGraph.component_registry import (
    get_properties,
    get_registered_component_names,
)
from Application.Editor.I18n import t
# ═══════════════════════════════════════════════════════════════
# Widget 注册表（核心 + 扩展插件化注册）
# ═══════════════════════════════════════════════════════════════

_WIDGET_REGISTRY: dict[str, Callable] = {}
# node_type -> (owner, source) — 仅记录扩展注册项；核心 @register 不在此表且不可被扩展覆盖。
# source: "discovered"（扩展目录 node_widgets.py，随画布编辑长期可用）
#       | "runtime"（ctx.ui.register_node_widget，随 ExtensionUI.purge 回收）
_WIDGET_OWNERS: dict[str, tuple[str, str]] = {}
_EXTENSIONS_DISCOVERED: bool = False


def register(node_type: str):
    """装饰器：将函数注册为指定核心 node_type 的 widget 绘制函数。

    使用方式:
        @register("VarSet")
        def _draw_var_set_widgets(nid, inst, canvas): ...
    """
    def decorator(fn: Callable) -> Callable:
        _WIDGET_REGISTRY[node_type] = fn
        return fn
    return decorator


def register_extension_widget(
    owner: str,
    node_type: str,
    fn: Callable,
    *,
    source: str = "runtime",
) -> None:
    """为扩展节点注册卡片内联控件（编辑器侧入口；禁止覆盖核心或其他扩展的控件）。"""
    owner_key = str(owner or "").strip()
    type_key = str(node_type or "").strip()
    if not owner_key:
        raise ValueError("owner must not be empty")
    if not type_key:
        raise ValueError("node_type must not be empty")
    if not callable(fn):
        raise TypeError(f"widget draw_fn for {type_key!r} must be callable")
    if source not in ("discovered", "runtime"):
        raise ValueError(f"invalid widget source: {source!r}")

    if type_key in _WIDGET_REGISTRY:
        existing = _WIDGET_OWNERS.get(type_key)
        if existing is None:
            raise ValueError(f"cannot override core node widget: {type_key!r}")
        if existing[0] != owner_key:
            raise ValueError(
                f"node widget {type_key!r} already registered by {existing[0]!r}"
            )
    _WIDGET_REGISTRY[type_key] = fn
    _WIDGET_OWNERS[type_key] = (owner_key, source)


def unregister_extension_widget(
    owner: str,
    node_type: str,
    *,
    include_discovered: bool = False,
) -> bool:
    """注销指定扩展注册的单个节点控件（仅允许注销自己的注册项）。"""
    owner_key = str(owner or "").strip()
    type_key = str(node_type or "").strip()
    existing = _WIDGET_OWNERS.get(type_key)
    if existing is None or existing[0] != owner_key:
        return False
    if existing[1] == "discovered" and not include_discovered:
        return False
    _WIDGET_OWNERS.pop(type_key, None)
    _WIDGET_REGISTRY.pop(type_key, None)
    return True


def unregister_extension_widgets(
    owner: str,
    *,
    include_discovered: bool = False,
) -> list[str]:
    """批量注销某扩展的节点控件（默认只回收 runtime 注册项；热重载可传 include_discovered=True）。"""
    owner_key = str(owner or "").strip()
    removed: list[str] = []
    for type_key, (rec_owner, rec_source) in list(_WIDGET_OWNERS.items()):
        if rec_owner != owner_key:
            continue
        if rec_source == "discovered" and not include_discovered:
            continue
        _WIDGET_OWNERS.pop(type_key, None)
        _WIDGET_REGISTRY.pop(type_key, None)
        removed.append(type_key)
    return sorted(removed)


def has_registered_widget(node_type: str) -> bool:
    """查询节点类型是否拥有已注册的自定义卡片控件（触发惰性发现）。"""
    if not _EXTENSIONS_DISCOVERED:
        discover_extension_widgets()
    return str(node_type) in _WIDGET_REGISTRY


def widget_owner(node_type: str) -> str | None:
    """返回扩展控件的归属 ext_id；核心控件或未注册返回 None。"""
    rec = _WIDGET_OWNERS.get(str(node_type))
    return rec[0] if rec is not None else None


def _resolve_widget_file(ext_dir: Path, manifest: dict) -> Path | None:
    """解析扩展的节点控件模块路径：manifest `node_widgets` 优先，缺省回退 `node_widgets.py`。"""
    declared = manifest.get("node_widgets")
    if declared is not None:
        rel = str(declared).strip()
        if not rel:
            return None
        candidate = (ext_dir / rel).resolve()
        base = ext_dir.resolve()
        try:
            if os.path.commonpath([str(base), str(candidate)]) != str(base):
                raise ValueError(f"node_widgets path escapes extension directory: {rel!r}")
        except ValueError:
            raise ValueError(f"node_widgets path escapes extension directory: {rel!r}")
        return candidate if candidate.is_file() else None
    convention = ext_dir / "node_widgets.py"
    return convention if convention.is_file() else None


def discover_extension_widgets(
    roots: list[Path] | None = None,
    *,
    force: bool = False,
) -> int:
    """在编辑器侧发现并加载扩展自持的 `node_widgets.py`（幂等；运行时永不调用）。

    协议：扩展模块导出 `register_widgets(register)`，其中 `register(node_type, draw_fn)`
    已绑定该扩展的 `ext_id` 与 `source="discovered"`。单扩展加载失败只告警不拖垮编辑器。
    """
    global _EXTENSIONS_DISCOVERED
    if roots is None:
        if _EXTENSIONS_DISCOVERED and not force:
            return 0
        _EXTENSIONS_DISCOVERED = True
        from Application.Core.NodeGraph.node_packs import NodePackRegistry
        scan_roots = NodePackRegistry._manifest_roots()
    else:
        scan_roots = [Path(r) for r in roots if Path(r).is_dir()]

    loaded = 0
    seen_files: set[str] = set()
    for root in scan_roots:
        if not root.is_dir():
            continue
        for manifest_path in sorted(root.glob("*/extension.json")):
            if "__pycache__" in manifest_path.parts:
                continue
            ext_dir = manifest_path.parent
            try:
                with open(manifest_path, "r", encoding="utf-8") as fh:
                    manifest = json.load(fh)
            except (OSError, ValueError):
                continue
            if not isinstance(manifest, dict):
                continue
            ext_id = str(manifest.get("id") or ext_dir.name).strip()
            if not ext_id:
                continue
            try:
                widget_path = _resolve_widget_file(ext_dir, manifest)
            except ValueError as e:
                print(f"[NodeWidgets] WARNING: {manifest_path}: {e}")
                continue
            if widget_path is None:
                continue
            resolved_key = str(widget_path.resolve())
            if resolved_key in seen_files:
                continue
            seen_files.add(resolved_key)
            try:
                loaded += _load_widget_module(ext_id, widget_path, force=force)
            except Exception as e:  # noqa: BLE001 — 单扩展坏控件不得拖垮编辑器
                print(f"[NodeWidgets] WARNING: {widget_path}: {type(e).__name__}: {e}")
    return loaded


def _load_widget_module(ext_id: str, path: Path, *, force: bool = False) -> int:
    mod_name = f"fve_ext_widgets_{ext_id}_{abs(hash(str(path.resolve()))) % 100000}"
    if force and mod_name in sys.modules:
        sys.modules.pop(mod_name, None)
        importlib.invalidate_caches()
    if mod_name in sys.modules:
        module = sys.modules[mod_name]
    else:
        spec = importlib.util.spec_from_file_location(mod_name, str(path))
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load widget module: {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        ext_dir = str(path.parent)
        if ext_dir not in sys.path:
            sys.path.insert(0, ext_dir)
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(mod_name, None)
            raise

    entry = getattr(module, "register_widgets", None) or getattr(module, "register", None)
    if not callable(entry):
        raise ValueError("node_widgets module must define register_widgets(register)")

    count = 0

    def _bind(node_type: str, draw_fn: Callable) -> None:
        nonlocal count
        register_extension_widget(ext_id, node_type, draw_fn, source="discovered")
        count += 1

    entry(_bind)
    return count


def reload_extension_widgets(
    ext_id: str,
    ext_dir: str | Path,
    manifest: dict | None = None,
) -> int:
    """注销并从磁盘重新加载单个扩展的 `node_widgets.py`（热重载使用）。"""
    unregister_extension_widgets(ext_id, include_discovered=True)
    widget_path = _resolve_widget_file(Path(ext_dir), manifest or {})
    if widget_path is None:
        return 0
    return _load_widget_module(ext_id, widget_path, force=True)


def draw_node_widgets(nid: int, inst, canvas) -> None:
    """根据节点类型分发到自定义 widget；扩展节点无自定义控件时渲染声明字段。"""
    if not _EXTENSIONS_DISCOVERED:
        discover_extension_widgets()
    fn = _WIDGET_REGISTRY.get(inst.node_type)
    if fn:
        if inst.node_type in _WIDGET_OWNERS:
            try:
                fn(nid, inst, canvas)
            except Exception as e:  # noqa: BLE001 — 扩展控件异常不得拖垮节点编辑器帧
                imgui.text_disabled(t("widget.ext.error", error=type(e).__name__))
        else:
            fn(nid, inst, canvas)
        return
    from Application.Core.NodeGraph.node_packs import NodePackRegistry
    fields = NodePackRegistry.fields_for(inst.node_type)
    if fields:
        _draw_declared_fields(nid, inst, fields)


def _draw_declared_fields(nid: int, inst, fields: list[dict]) -> None:
    """渲染 node_pack 声明的通用字段（扩展无需 import Editor）。"""
    imgui.dummy(imgui.ImVec2(0, 2))
    imgui.push_item_width(120)
    for spec in fields:
        if not isinstance(spec, dict):
            continue
        key = str(spec.get("key") or "").strip()
        if not key:
            continue
        label = str(spec.get("label") or key)
        kind = str(spec.get("kind") or "text")
        tag = f"##ext_{key}_{nid}"
        current = inst.props.get(key, spec.get("default"))
        if kind == "serial_port":
            ports = _list_com_ports()
            try:
                # 逻辑设备名由**扩展**提供（核心只做能力凭据，见 DeviceAliases）。
                # 产物/精简安装里没有该扩展 → names() 返回 []，只显示物理端口。
                from Application.Core.DeviceAliases import names as _alias_names

                ports = ports + ["@" + name for name in _alias_names()]
            except Exception:  # noqa: BLE001 — 无注册表环境降级
                pass
            if ports:
                try:
                    idx = ports.index(str(current or ""))
                except ValueError:
                    idx = -1
                if idx < 0:
                    ports.append(str(current or ""))
                    idx = len(ports) - 1
                changed, new_idx = _ne_combo(label + tag, idx, ports)
                if changed:
                    inst.props[key] = ports[new_idx]
            else:
                changed, text = imgui.input_text(label + tag, str(current or ""))
                if changed:
                    inst.props[key] = text
        elif kind == "int":
            changed, value = imgui.input_int(label + tag, int(current or 0))
            if changed:
                lo, hi = spec.get("min"), spec.get("max")
                if lo is not None:
                    value = max(int(lo), value)
                if hi is not None:
                    value = min(int(hi), value)
                inst.props[key] = value
        elif kind == "float":
            changed, value = imgui.input_float(label + tag, float(current or 0.0))
            if changed:
                inst.props[key] = value
        elif kind == "bool":
            changed, value = imgui.checkbox(label + tag, bool(current))
            if changed:
                inst.props[key] = bool(value)
        elif kind == "enum":
            choices = spec.get("choices") or []
            labels, values = [], []
            for choice in choices:
                if isinstance(choice, (list, tuple)) and len(choice) >= 2:
                    labels.append(str(choice[0]))
                    values.append(choice[1])
                else:
                    labels.append(str(choice))
                    values.append(choice)
            if labels:
                try:
                    idx = values.index(current)
                except ValueError:
                    idx = 0
                changed, new_idx = _ne_combo(label + tag, idx, labels)
                if changed:
                    inst.props[key] = values[new_idx]
        else:  # text
            changed, text = imgui.input_text(label + tag, str(current or ""))
            if changed:
                inst.props[key] = text
    imgui.pop_item_width()


# ═══════════════════════════════════════════════════════════════
# 辅助: combo 弹窗
# ═══════════════════════════════════════════════════════════════

def _ne_combo(label: str, idx: int, items: list[str]) -> tuple[bool, int]:
    """node editor 内 combo — 用 BeginCombo/EndCombo 避免 popup 定位偏移。

    ★ 必须显式钳制 item width：BeginCombo 默认使用当前窗口可用宽度，
    而节点编辑器里的“可用宽度”会随面板横向 resize 增长，导致组合框
    （最先暴露的是 GetTime 的 timer 下拉框）越拉越宽，整个节点卡片也
    跟着变宽。宽度只由预览文字决定，与面板宽度无关。
    """
    preview = items[idx] if 0 <= idx < len(items) else ""
    preview_w = float(imgui.calc_text_size(preview).x)
    combo_w = max(110.0, min(220.0, preview_w + 38.0))
    changed = False
    new_idx = idx
    imgui.push_item_width(combo_w)
    try:
        if imgui.begin_combo(label, preview):
            for i, item in enumerate(items):
                selected = (i == idx)
                clicked, _ = imgui.selectable(item, selected)
                if clicked:
                    changed = True
                    new_idx = i
                if selected:
                    imgui.set_item_default_focus()
            imgui.end_combo()
    finally:
        imgui.pop_item_width()
    return changed, new_idx


# ═══════════════════════════════════════════════════════════════
# 静态辅助函数
# ═══════════════════════════════════════════════════════════════

def _list_com_ports() -> list[str]:
    """枚举可用串口。失败时返回空列表。"""
    try:
        import serial.tools.list_ports
        return sorted([p.device for p in serial.tools.list_ports.comports()])
    except Exception:
        return []


def _get_scene_template_names() -> list[str]:
    """从 EditorHost 获取当前 Scene 的实体模板名列表。"""
    from Application.Editor.EditorHost import EditorHost
    scene = EditorHost.get_active_scene()
    if scene is None:
        return []
    return scene.get_entity_names()


def _get_component_type_names() -> list[str]:
    """获取已注册的组件类型名列表。"""
    return get_registered_component_names()


def _collect_var_names(canvas, exclude_nid: int | None = None) -> list[str]:
    """收集画布上所有 VarSet/VarGet 已使用的变量名，去重排序。"""
    names: set[str] = set()
    for nid, inst in canvas.nodes.items():
        if nid == exclude_nid:
            continue
        if inst.node_type in ("VarSet", "VarGet"):
            n = inst.props.get("var_name", "")
            if n:
                names.add(n)
    return sorted(names)


def _draw_var_name_combo(label: str, nid: int, inst, canvas) -> None:
    """绘制变量名选择下拉框：已有名称列表 + 可自定义输入。"""
    existing = _collect_var_names(canvas, nid)
    current = inst.props.get("var_name", "")

    items = existing + ["+ New..."]
    try:
        idx = existing.index(current)
    except ValueError:
        idx = len(existing)

    changed, new_idx = _ne_combo(f"##var_{label}_{nid}", idx, items)
    if changed:
        if new_idx < len(existing):
            inst.props["var_name"] = existing[new_idx]

    if idx >= len(existing) or not existing:
        imgui.push_item_width(90)
        changed, txt = imgui.input_text(
            f"##var_{label}_txt_{nid}", current,
        )
        if changed:
            inst.props["var_name"] = txt
        imgui.pop_item_width()


# ── Timer 名称收集 (用于 TimeTrigger / GetTime 下拉框) ──

def _collect_timer_names(canvas) -> list[str]:
    """收集画布上所有 NewTimer 节点创建的 Timer 名称，去重排序。"""
    names: set[str] = set()
    for nid, inst in canvas.nodes.items():
        if inst.node_type == "NewTimer":
            n = inst.props.get("timer_name", "")
            if n:
                names.add(n)
    return sorted(names)


def _draw_timer_name_combo(label: str, nid: int, inst, canvas) -> None:
    """绘制 Timer 选择下拉框：global + 已有 Timer 列表。丢失则自动回退 global。"""
    existing = _collect_timer_names(canvas)
    current = inst.props.get("timer", "")

    items = ["global"] + existing
    try:
        idx = existing.index(current) + 1 if current else 0
    except ValueError:
        idx = 0  # 未找到 → 回退 global

    changed, new_idx = _ne_combo(f"##timer_{label}_{nid}", idx, items)
    if changed:
        if new_idx == 0:
            inst.props["timer"] = ""  # global
        else:
            inst.props["timer"] = existing[new_idx - 1]


