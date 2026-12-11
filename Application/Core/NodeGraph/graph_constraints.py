"""
节点图通用约束引擎 — 由扩展节点包声明驱动（跨节点配对 / 级联删除 / 资源引用 / 属性规则，零 imgui、零 threading）。

职责:
  - 核心只提供通用约束执行引擎（`pairing_errors` / `cascade_deletes` / `source_keys` /
    `reference_errors` / `prop_check_errors` / `validate_pack_constraints` / `device_inventory`）；
  - 具体节点类型的配对/引用/角色规则全部由各扩展 `node_pack.py` 的 `"constraints"` 节向
    `NodePackRegistry` 声明（核心零硬编码扩展节点类型名）；
  - 保留既有领域查询函数名作为薄代理，兼容静态校验器、编辑器 UI 与测试套件。
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

from .node_packs import NodePackRegistry

GLOBAL_POOL = "global"

# 核心媒体驱动节点（非扩展节点）
SHOW_MEDIA = "ShowMedia"

_LEGACY_ROLE_MAP: dict[str, tuple[str, Any]] = {
    "DEVICE_INIT_PREFIX": ("device_init_prefix", {}),
    "DEVICE_REF_TYPES": ("device_ref_types", ()),
    "POOL_CREATE": ("pool_create", ""),
    "POOL_ADD": ("pool_add", ""),
    "POOL_KILL": ("pool_kill", ""),
    "EPOCH_APPEND": ("epoch_append", ""),
    "EPOCH_LOAD": ("epoch_load", ""),
    "ALGO_INIT": ("algo_init", ""),
    "ALGO_TRAIN": ("algo_train", ""),
}


def _ensure_packs() -> None:
    NodePackRegistry.load_all()


def _roles() -> dict[str, Any]:
    _ensure_packs()
    return NodePackRegistry.constraint_roles()


def __getattr__(name: str):
    if name in _LEGACY_ROLE_MAP:
        role_key, default = _LEGACY_ROLE_MAP[name]
        val = _roles().get(role_key, default)
        if isinstance(default, dict):
            return dict(val or {})
        if isinstance(default, tuple):
            return tuple(val or ())
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# ── 键规则与适配辅助 ─────────────────────────────────────────


def _node_key(nid, props, prop_name: str, fallback_prefix: str) -> str:
    name = str((props or {}).get(prop_name, "")).strip()
    return name or f"{fallback_prefix}#{nid}"


def device_session_key(node_type: str, nid, props) -> str:
    """Init 节点的会话键 — device_name 或 <prefix>#<nid> 回退（与评估器一致）。"""
    name = str((props or {}).get("device_name", "")).strip()
    if name:
        return name
    prefix_map = _roles().get("device_init_prefix") or {}
    return f"{prefix_map.get(node_type, 'device')}#{nid}"


def pool_key(nid, props) -> str:
    """Create 节点的池键 — pool_name 或 pool#<nid> 回退。"""
    return _node_key(nid, props, "pool_name", "pool")


def epoch_key(nid, props) -> str:
    """Append/Load 的数据集键 — epochs_name 或 epochs#<nid> 回退（与评估器一致）。"""
    return _node_key(nid, props, "epochs_name", "epochs")


def model_key(nid, props) -> str:
    """Init/Train 的模型键 — model_name 或 model#<nid> 回退（与评估器一致）。"""
    return _node_key(nid, props, "model_name", "model")


def nodes_as_dicts(canvas) -> dict:
    """UI/求值器适配: NodeCanvas → {nid: {"node_type", "props"}}。"""
    return {
        nid: {"node_type": o.node_type, "props": o.props}
        for nid, o in (canvas.nodes if canvas is not None else {}).items()
    }


# ── 通用约束原语：配对 / 级联删除 / 资源源 / 引用 / 属性规则 ──


def _kill_binding(kill_name: str, init_keys: list[str]) -> Optional[str]:
    """Kill 的绑定键: 显式名匹配 → 该键; 空名 + 仅 1 个 Init → 该键; 否则 None。"""
    if kill_name:
        return kill_name if kill_name in init_keys else None
    if len(init_keys) == 1:
        return init_keys[0]
    return None


def _pair_partition(nodes, rule: dict) -> tuple[list[tuple], list[tuple]]:
    init_type = str(rule.get("init_type") or "")
    kill_type = str(rule.get("kill_type") or "")
    prop = str(rule.get("prop") or "")
    prefix = str(rule.get("fallback_prefix") or rule.get("family") or "item")
    inits: list[tuple] = []
    kills: list[tuple] = []
    for nid, ntype, props in nodes:
        if ntype == init_type:
            inits.append((nid, _node_key(nid, props, prop, prefix)))
        elif ntype == kill_type:
            kills.append((nid, str((props or {}).get(prop, "")).strip()))
    return inits, kills


def _eval_pair_rule(nodes: dict, rule: dict) -> list[str]:
    inits, kills = _pair_partition(
        ((nid, nd.get("node_type", ""), nd.get("props", {}))
         for nid, nd in (nodes or {}).items()),
        rule,
    )
    if not inits and not kills:
        return []

    init_type = str(rule.get("init_type") or "")
    kill_type = str(rule.get("kill_type") or "")
    prop = str(rule.get("prop") or "")
    family_label = str(rule.get("family_label") or rule.get("family") or init_type)
    noun = str(rule.get("entity_noun") or "item")
    pair_label = str(rule.get("pair_label") or "Init/Kill")
    article = str(rule.get("article") or "an")
    ambiguous_label = str(rule.get("ambiguous_label") or f"{family_label} items registered")
    missing_tmpl = str(
        rule.get("missing_kill_msg")
        or "Node {nid}<{kill_type}>: {noun} '{name}' has no matching {init_type}"
    )

    errors: list[str] = []
    init_keys = [k for _, k in inits]

    if not inits:
        for nid, name in kills:
            bound = f"'{name}'" if name else "(unbound)"
            errors.append(
                f"Node {nid}<{kill_type}>: requires {article} {init_type} "
                f"with the same {noun} — none found for {bound}"
            )
        return errors

    if not kills:
        names = ", ".join(k for _, k in inits)
        errors.append(
            f"{family_label}: {init_type} ({names}) requires a matching {kill_type} — "
            f"{pair_label} must appear together"
        )
        return errors

    for nid, key in inits:
        if not any(_kill_binding(name, init_keys) == key for _, name in kills):
            errors.append(
                f"Node {nid}<{init_type}>: no {kill_type} bound to '{key}' — "
                f"{pair_label} must appear together"
            )

    for nid, name in kills:
        if _kill_binding(name, init_keys) is None:
            if not name:
                errors.append(
                    f"Node {nid}<{kill_type}>: ambiguous binding — multiple {ambiguous_label}, "
                    f"set {prop}"
                )
            else:
                errors.append(
                    missing_tmpl.format(
                        nid=nid, kill_type=kill_type, init_type=init_type,
                        noun=noun, name=name,
                    )
                )
    return errors


def pairing_errors(nodes: dict, family: str | None = None) -> list[str]:
    """按 pack 声明的配对约束校验节点图（family=None 表示全部已注册配对族）。"""
    _ensure_packs()
    errors: list[str] = []
    for rule in NodePackRegistry.constraint_pairs(family=family):
        errors.extend(_eval_pair_rule(nodes, rule))
    return errors


def cascade_deletes(canvas, node_ids: Iterable[int], family: str | None = None) -> set[int]:
    """按 pack 声明的配对约束计算删除级联集合（family=None 表示全部已注册配对族并集）。"""
    _ensure_packs()
    result = {nid for nid in node_ids if nid in canvas.nodes}
    rules = NodePackRegistry.constraint_pairs(family=family)
    if not rules or not result:
        return result

    changed = True
    while changed:
        changed = False
        node_rows = [
            (nid, inst.node_type, inst.props)
            for nid, inst in canvas.nodes.items()
        ]
        for rule in rules:
            inits, kills = _pair_partition(node_rows, rule)
            if not inits or not kills:
                continue
            init_keys = [k for _, k in inits]
            init_by_key = {k: nid for nid, k in inits}
            kill_by_nid = {nid: name for nid, name in kills}

            for nid in list(result):
                if nid in kill_by_nid:
                    bound = _kill_binding(kill_by_nid[nid], init_keys)
                    if bound is not None:
                        init_nid = init_by_key.get(bound)
                        if init_nid is not None and init_nid not in result:
                            result.add(init_nid)
                            changed = True
                else:
                    key = next((k for i_nid, k in inits if i_nid == nid), None)
                    if key is not None:
                        for kill_nid, name in kills:
                            if kill_nid not in result and _kill_binding(name, init_keys) == key:
                                result.add(kill_nid)
                                changed = True
    return result


def source_keys(nodes: dict, namespace: str) -> dict[str, Any]:
    """收集某资源命名空间在画布上登记的全部源键 `{key: nid}`。"""
    _ensure_packs()
    sources: dict[str, Any] = {}
    for rule in NodePackRegistry.constraint_sources(namespace=namespace):
        node_types = set(rule.get("node_types") or ())
        prop = str(rule.get("prop") or "")
        prefix = str(rule.get("fallback_prefix") or namespace)
        for nid, nd in (nodes or {}).items():
            if nd.get("node_type") in node_types:
                sources[_node_key(nid, nd.get("props", {}), prop, prefix)] = nid
    return sources


def source_duplicate_errors(
    nodes: dict,
    *,
    group: str | None = None,
    namespace: str | None = None,
) -> list[str]:
    """检查声明了 `unique=True` 的资源源是否有重复键。"""
    _ensure_packs()
    errors: list[str] = []
    for rule in NodePackRegistry.constraint_sources(namespace=namespace, group=group):
        if not rule.get("unique"):
            continue
        node_types = set(rule.get("node_types") or ())
        prop = str(rule.get("prop") or "")
        prefix = str(rule.get("fallback_prefix") or rule.get("namespace") or "item")
        tmpl = str(
            rule.get("duplicate_message")
            or "Node {nid}<{ntype}>: duplicate {namespace} '{key}' (also node {prev_nid})"
        )
        seen: dict[str, Any] = {}
        for nid, nd in (nodes or {}).items():
            ntype = nd.get("node_type", "")
            if ntype not in node_types:
                continue
            key = _node_key(nid, nd.get("props", {}), prop, prefix)
            if key in seen:
                errors.append(
                    tmpl.format(
                        nid=nid, ntype=ntype, key=key, prev_nid=seen[key],
                        namespace=rule.get("namespace", "item"),
                    )
                )
            else:
                seen[key] = nid
    return errors


def _matches_when_prop(props: dict, when_prop: dict | None) -> bool:
    if not isinstance(when_prop, dict) or not when_prop.get("key"):
        return True
    raw = props.get(when_prop["key"], when_prop.get("default", ""))
    val = str(raw).strip().lower()
    if "equals" in when_prop:
        return val == str(when_prop["equals"]).strip().lower()
    if "not_equals" in when_prop:
        return val != str(when_prop["not_equals"]).strip().lower()
    if "in" in when_prop:
        choices = {str(x).strip().lower() for x in (when_prop.get("in") or ())}
        return val in choices
    return True


def reference_errors(nodes: dict, *, group: str | None = None) -> list[str]:
    """校验 pack 声明的资源引用约束。"""
    _ensure_packs()
    rules = NodePackRegistry.constraint_references(group=group)
    if not rules:
        return []
    ns_cache: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for nid, nd in (nodes or {}).items():
        ntype = nd.get("node_type", "")
        props = nd.get("props", {}) or {}
        for rule in rules:
            if ntype not in (rule.get("node_types") or ()):
                continue
            if not _matches_when_prop(props, rule.get("when_prop")):
                continue
            ns = str(rule.get("target_namespace") or "")
            if ns not in ns_cache:
                ns_cache[ns] = source_keys(nodes, ns)
            targets = ns_cache[ns]
            known = ", ".join(sorted(targets)) or "(none)"

            prop = str(rule.get("prop") or "")
            name = str(props.get(prop, "")).strip()
            ignore = {str(v) for v in (rule.get("ignore_values") or ())}
            allow_empty = bool(rule.get("allow_empty", False))
            allow_auto_single = bool(rule.get("allow_auto_single", False))

            if name:
                if name in ignore:
                    continue
                if name not in targets:
                    tmpl = str(
                        rule.get("missing_message")
                        or "Node {nid}<{ntype}>: reference '{name}' not found (known: {known})"
                    )
                    errors.append(tmpl.format(nid=nid, ntype=ntype, name=name, known=known))
            elif allow_empty:
                continue
            elif allow_auto_single:
                if len(targets) != 1:
                    tmpl = str(
                        rule.get("unbound_message")
                        or "Node {nid}<{ntype}>: unbound reference — set {prop} (known: {known})"
                    )
                    errors.append(tmpl.format(nid=nid, ntype=ntype, prop=prop, known=known))
            else:
                tmpl = str(
                    rule.get("empty_message")
                    or "Node {nid}<{ntype}>: {prop} is empty"
                )
                errors.append(tmpl.format(nid=nid, ntype=ntype, prop=prop, known=known))
    return errors


def prop_check_errors(nodes: dict, *, group: str | None = None) -> list[str]:
    """校验 pack 声明的节点属性规则（如条件必填 / 列表最小长度）。"""
    _ensure_packs()
    rules = NodePackRegistry.constraint_prop_checks(group=group)
    if not rules:
        return []
    errors: list[str] = []
    for nid, nd in (nodes or {}).items():
        ntype = nd.get("node_type", "")
        props = nd.get("props", {}) or {}
        for rule in rules:
            if ntype != rule.get("node_type"):
                continue
            if not _matches_when_prop(props, rule.get("when_prop")):
                continue
            prop = str(rule.get("prop") or "")
            kind = str(rule.get("rule") or "")
            if kind == "non_empty":
                if not str(props.get(prop, "")).strip():
                    tmpl = str(rule.get("message") or "Node {nid}<{ntype}>: requires {prop}")
                    errors.append(tmpl.format(nid=nid, ntype=ntype, prop=prop))
            elif kind == "min_len":
                min_len = int(rule.get("min_len", 1))
                val = props.get(prop) or []
                n = len(val) if isinstance(val, (list, tuple)) else 0
                if n < min_len:
                    tmpl = str(
                        rule.get("message")
                        or "Node {nid}<{ntype}>: {prop} needs at least {min_len} items (got {n})"
                    )
                    errors.append(tmpl.format(nid=nid, ntype=ntype, prop=prop, min_len=min_len, n=n))
    return errors


def validate_pack_constraints(
    nodes: dict,
    *,
    exclude_codes: Iterable[str] = (),
) -> list[tuple[str, str]]:
    """运行全部已注册 pack 声明的静态约束，返回 `[(code, message), ...]`。"""
    _ensure_packs()
    skip = set(exclude_codes)
    out: list[tuple[str, str]] = []

    for rule in NodePackRegistry.constraint_pairs():
        code = str(rule.get("code") or "pack_pairing")
        if code in skip:
            continue
        for msg in _eval_pair_rule(nodes, rule):
            out.append((code, msg))

    for rule in NodePackRegistry.constraint_sources():
        if not rule.get("unique"):
            continue
        code = str(rule.get("code") or "pack_reference")
        if code in skip:
            continue
        for msg in source_duplicate_errors(nodes, namespace=rule.get("namespace")):
            out.append((code, msg))

    ref_groups = sorted({
        (str(r.get("group") or ""), str(r.get("code") or "pack_reference"))
        for r in NodePackRegistry.constraint_references()
    })
    for grp, code in ref_groups:
        if code in skip:
            continue
        for msg in reference_errors(nodes, group=grp):
            out.append((code, msg))

    prop_groups = sorted({
        (str(r.get("group") or ""), str(r.get("code") or "pack_prop_check"))
        for r in NodePackRegistry.constraint_prop_checks()
    })
    for grp, code in prop_groups:
        if code in skip:
            continue
        for msg in prop_check_errors(nodes, group=grp):
            out.append((code, msg))
    return out


# ── 画布级设备/池清单（按扩展声明的 roles 组装）──────────────


def device_inventory(canvas) -> dict:
    """画布级设备/池清单（UI 下拉数据源）:

    Returns:
        {
          "pools": {pool_key: {"members": [session_key, ...], "node": create_nid}},
          "global": [session_key, ...],            # 未入显式池的设备
          "inits": {init_nid: session_key},
          "assignments": {init_nid: {"pool": pool_key, "add": add_nid}},
          "issues": [str, ...],                    # 重复键 / 多池连线等
        }
    """
    roles = _roles()
    pool_create_type = str(roles.get("pool_create") or "")
    pool_add_type = str(roles.get("pool_add") or "")
    init_prefixes = dict(roles.get("device_init_prefix") or {})

    issues: list[str] = []
    pools: dict[str, dict] = {}
    for nid, inst in canvas.nodes.items():
        if pool_create_type and inst.node_type == pool_create_type:
            k = pool_key(nid, inst.props)
            if k in pools:
                issues.append(f"duplicate pool '{k}' (nodes {pools[k]['node']}, {nid})")
            else:
                pools[k] = {"members": [], "node": nid}

    inits: dict[int, str] = {}
    for nid, inst in canvas.nodes.items():
        if inst.node_type in init_prefixes:
            inits[nid] = device_session_key(inst.node_type, nid, inst.props)

    assignments: dict[int, dict] = {}
    for nid, inst in canvas.nodes.items():
        if not pool_add_type or inst.node_type != pool_add_type:
            continue
        dp = inst.pin_ids.get("device")
        src = None
        if dp is not None:
            for lk in canvas.links.values():
                if lk.to_pin == dp:
                    src = canvas.find_pin_node(lk.from_pin)
                    break
        if src is None or src not in inits:
            continue
        if src in assignments:
            issues.append(f"device '{inits[src]}' connected to multiple Add nodes")
            continue
        assignments[src] = {
            "pool": str(inst.props.get("pool_name", "")).strip(),
            "add": nid,
        }

    glob: list[str] = []
    for init_nid, key in inits.items():
        a = assignments.get(init_nid)
        if a and a["pool"] in pools:
            pools[a["pool"]]["members"].append(key)
        else:
            glob.append(key)

    return {
        "pools": pools,
        "global": sorted(glob),
        "inits": inits,
        "assignments": assignments,
        "issues": issues,
    }


# ── 向后兼容领域代理（零硬编码扩展节点名，全部委派至通用引擎）──


def siggen_pairing_errors(nodes: dict) -> list[str]:
    """检查 SigGen Init/Kill 配对。"""
    return pairing_errors(nodes, family="siggen")


def siggen_cascade_deletes(canvas, node_ids: Iterable[int]) -> set[int]:
    """返回删除 node_ids 时需一并删除的 SigGen 节点集合（含自身）。"""
    return cascade_deletes(canvas, node_ids, family="siggen")


def pool_pairing_errors(nodes: dict) -> list[str]:
    """检查设备池 Create/Kill 配对。"""
    return pairing_errors(nodes, family="pool")


def pool_reference_errors(nodes: dict) -> list[str]:
    """检查设备池重复 Create 与 Add/设备引用节点池名有效性。"""
    return source_duplicate_errors(nodes, group="pool") + reference_errors(nodes, group="pool")


def pool_cascade_deletes(canvas, node_ids: Iterable[int]) -> set[int]:
    """返回删除 node_ids 时需一并删除的设备池节点集合（含自身）。"""
    return cascade_deletes(canvas, node_ids, family="pool")


def device_cascade_deletes(canvas, node_ids: Iterable[int]) -> set[int]:
    """全部已注册配对族（设备族 + 设备池 + 第三方扩展）的删除级联并集。"""
    return cascade_deletes(canvas, node_ids)


def epoch_source_keys(nodes: dict) -> dict:
    """画布上的数据集源 `{key: nid}`。"""
    return source_keys(nodes, "epoch")


def epoch_reference_errors(nodes: dict) -> list[str]:
    """检查数据集引用节点的 `epochs_name` 绑定。"""
    return reference_errors(nodes, group="epoch")


def model_source_keys(nodes: dict) -> dict:
    """画布模型源: `{"specs": {key: nid}, "models": {key: nid}}`。"""
    return {
        "specs": source_keys(nodes, "bci_spec"),
        "models": source_keys(nodes, "bci_model"),
    }


def bci_reference_errors(nodes: dict) -> list[str]:
    """检查 BCI 算法节点的模型/数据集引用与属性规则。"""
    return prop_check_errors(nodes, group="bci") + reference_errors(nodes, group="bci")
