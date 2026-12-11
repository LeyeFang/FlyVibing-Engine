"""NodePackRegistry — 扩展节点包（节点类型 + 求值器 + 控件字段）的单一注册入口。

职责:
  - 把扩展提供的节点声明注册到 `node_types._TYPES` / `evaluator_engine._EVALUATORS`；
  - 保存声明式控件字段（供 Node Editor 通用控件渲染，不需要扩展 import Editor）；
  - 维护 Add 菜单的扩展分区；
  - 发现并加载内置扩展的 `node_pack.py`（`Application/Functions/**/node_pack.py`）。

边界:
  - 本模块位于 Core/NodeGraph，禁止 import Editor / imgui（边界测试守卫）；
  - 扩展 `node_pack.py` 必须是纯声明 + 可选 evaluator，不得 import Editor；
  - 内置 pack 自动发现不依赖扩展 enable 状态（节点类型是项目可加载性的一部分）。
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

from Application.Core import AppIdentity
from Application.Core.Signature import COMMUNITY_PROVIDER, normalize_provider

from .data_model import NodeTypeDef, PinDef, _gen_id
from .evaluator_engine import register_evaluator, unregister_evaluator
from .node_types import register_node_type, unregister_node_type


class NodePackError(ValueError):
    """节点包声明非法或与现有类型冲突。"""


def _pin_from_spec(spec: dict) -> PinDef:
    name = str(spec.get("name", "")).strip()
    if not name:
        raise NodePackError("pin requires a name")
    kind = str(spec.get("kind", "data"))
    direction = str(spec.get("direction", "input"))
    if kind not in ("exec", "data"):
        raise NodePackError(f"pin {name!r}: kind must be exec/data, got {kind!r}")
    if direction not in ("input", "output"):
        raise NodePackError(f"pin {name!r}: direction must be input/output, got {direction!r}")
    return PinDef(
        _gen_id(), name, kind, direction,
        str(spec.get("data_type", "exec" if kind == "exec" else "variant")),
        bool(spec.get("optional", False)),
    )


class NodePackRegistry:
    """类级注册表（编辑器与运行时共用）。"""

    _packs: dict[str, dict] = {}
    _type_owner: dict[str, str] = {}
    _fields: dict[str, list[dict]] = {}
    _pin_visibility: dict[str, Any] = {}
    _has_widget: set[str] = set()
    _constraints: dict[str, dict[str, Any]] = {}
    _auto_discovered: bool = False

    # ── 注册 ────────────────────────────────────────────────────

    @classmethod
    def register(cls, pack: dict) -> dict:
        """注册一个节点包。重复注册同 owner + 同类型为幂等。

        pack 结构:
          {
            "id": "device", "name": "Device (Serial/Parallel)", "owner": "device",
            "signature": "@Official",   # 节点卡标题下灰色提供者签名
            "nodes": [{
              "type": "SerialSend", "label": "Serial Send", "category": "IO",
              "color": (0.878, 0.620, 0.314), "props_text": "...",
              "pins": [{"name":"exec_in","kind":"exec","direction":"input"}],
              "fields": [{"key":"port","label":"Port","kind":"serial_port"}],
              "evaluator": callable | None
            }],
            "menu": [("Device", [("Serial", [("Serial Send","SerialSend")])])]
          }
        """
        if not isinstance(pack, dict):
            raise NodePackError("pack must be a dict")
        pack_id = str(pack.get("id", "")).strip()
        owner = str(pack.get("owner") or pack_id).strip()
        if not pack_id or not owner:
            raise NodePackError("pack requires non-empty 'id'/'owner'")
        nodes = pack.get("nodes") or []
        if not isinstance(nodes, list):
            raise NodePackError(f"pack {pack_id!r}: nodes must be a list")

        existing_types = set(cls._packs.get(pack_id, {}).get("types") or ())
        prepared = []
        for node in nodes:
            if not isinstance(node, dict):
                raise NodePackError(f"pack {pack_id!r}: node must be a dict")
            type_name = str(node.get("type") or node.get("type_name") or "").strip()
            if not type_name:
                raise NodePackError(f"pack {pack_id!r}: node requires 'type'")
            # 同一 pack 重复注册：保留原类型，不重复登记/覆盖求值器。
            if type_name in existing_types:
                continue
            current = cls._type_owner.get(type_name)
            if current is not None:
                if current != owner:
                    raise NodePackError(
                        f"node type {type_name!r} already owned by {current!r}; "
                        f"pack {pack_id!r} cannot override it"
                    )
                # 同 owner 的另一个 pack 已登记：按幂等处理，不重复注册。
                continue
            label = str(node.get("label") or type_name)
            category = str(node.get("category") or "Extension")
            color = node.get("color") or (0.55, 0.55, 0.55)
            signature = normalize_provider(
                node.get("signature") or pack.get("signature"),
                default=COMMUNITY_PROVIDER,
            )
            pins = [_pin_from_spec(p) for p in (node.get("pins") or [])]
            if not pins:
                raise NodePackError(f"node type {type_name!r} requires at least one pin")
            fields_spec = node.get("fields")
            if fields_spec is not None and not isinstance(fields_spec, list):
                raise NodePackError(f"node type {type_name!r}: fields must be a list")
            fields = []
            for spec in fields_spec or []:
                if not isinstance(spec, dict):
                    raise NodePackError(f"node type {type_name!r}: each field must be a dict")
                if not str(spec.get("key") or "").strip():
                    raise NodePackError(f"node type {type_name!r}: field requires 'key'")
                fields.append(dict(spec))
            pin_vis = node.get("pin_visibility")
            if pin_vis is not None and not (isinstance(pin_vis, dict) or callable(pin_vis)):
                raise NodePackError(
                    f"node type {type_name!r}: pin_visibility must be a dict or callable"
                )
            prepared.append((type_name, NodeTypeDef(
                type_name, label, category, tuple(color), pins,
                str(node.get("props_text") or ""), signature,
            ), node, fields))

        # 校验全部通过后再落地，避免半注册。
        registered_types = set(existing_types)
        for type_name, type_def, node, fields in prepared:
            register_node_type(type_def)
            cls._type_owner[type_name] = owner
            registered_types.add(type_name)
            evaluator = node.get("evaluator")
            if evaluator is not None:
                register_evaluator(type_name, evaluator)
            if fields:
                cls._fields[type_name] = fields
            pin_vis = node.get("pin_visibility")
            if pin_vis is not None:
                cls._pin_visibility[type_name] = dict(pin_vis) if isinstance(pin_vis, dict) else pin_vis
            if node.get("has_widget"):
                cls._has_widget.add(type_name)

        cls._packs[pack_id] = {
            "id": pack_id,
            "name": str(pack.get("name") or pack_id),
            "owner": owner,
            "menu": list(pack.get("menu") or []),
            "types": registered_types,
            # 内置发现时记录来源目录；运行期 ctx.nodes 注册的第三方 pack 可为空。
            # 游戏导出按需收集扩展目录时使用（不依赖 Editor）。
            "dir": str(pack.get("dir") or cls._packs.get(pack_id, {}).get("dir") or ""),
        }
        raw_constraints = pack.get("constraints")
        if isinstance(raw_constraints, dict):
            cls._constraints[pack_id] = {
                "owner": owner,
                "pairs": [dict(x) for x in (raw_constraints.get("pairs") or ()) if isinstance(x, dict)],
                "sources": [dict(x) for x in (raw_constraints.get("sources") or ()) if isinstance(x, dict)],
                "references": [dict(x) for x in (raw_constraints.get("references") or ()) if isinstance(x, dict)],
                "prop_checks": [dict(x) for x in (raw_constraints.get("prop_checks") or ()) if isinstance(x, dict)],
                "roles": dict(raw_constraints.get("roles") or {}),
            }
        rules_md = str(pack.get("rules") or "").strip()
        pack_docs = pack.get("docs")
        if rules_md or pack_docs:
            from Application.Core.Extension.ExtensionDocs import ExtensionDocsRegistry

            if rules_md:
                ExtensionDocsRegistry.register_pack_rules(
                    owner, rules_md, name=str(pack.get("name") or pack_id),
                )
            if isinstance(pack_docs, list):
                for item in pack_docs:
                    if not isinstance(item, dict):
                        continue
                    t = str(item.get("topic") or "").strip()
                    c = str(item.get("content") or "").strip()
                    if t and c:
                        ExtensionDocsRegistry.register_topic(
                            owner, t, c,
                            title=str(item.get("title") or t),
                            summary=str(item.get("summary") or ""),
                            kind=str(item.get("kind") or "guide"),
                            source="pack",
                        )
        return {"pack": pack_id, "owner": owner, "types": sorted(registered_types)}

    @classmethod
    def unregister_owner(cls, owner: str) -> list[str]:
        """移除某 owner 的全部节点包（扩展 disable/unload 保险丝）。"""
        removed: list[str] = []
        for pack_id, pack in list(cls._packs.items()):
            if pack.get("owner") != owner:
                continue
            for type_name in sorted(pack.get("types") or ()):
                unregister_node_type(type_name)
                unregister_evaluator(type_name)
                cls._fields.pop(type_name, None)
                cls._pin_visibility.pop(type_name, None)
                cls._has_widget.discard(type_name)
                cls._type_owner.pop(type_name, None)
                removed.append(type_name)
            cls._packs.pop(pack_id, None)
            cls._constraints.pop(pack_id, None)
        from Application.Core.Extension.ExtensionDocs import ExtensionDocsRegistry
        ExtensionDocsRegistry.unregister_pack(owner)
        return removed

    @classmethod
    def unregister_dir(cls, directory: str) -> list[str]:
        """按扩展来源目录注销全部节点包（处理目录名与 ext_id 不同的情况）。"""
        raw = str(directory or "").strip()
        if not raw:
            return []
        target = os.path.normcase(os.path.abspath(raw))
        removed: list[str] = []
        owners: set[str] = set()
        for pack_id, pack in list(cls._packs.items()):
            pack_dir = str(pack.get("dir") or "").strip()
            if not pack_dir:
                continue
            if os.path.normcase(os.path.abspath(pack_dir)) != target:
                continue
            owner = str(pack.get("owner") or "")
            if owner:
                owners.add(owner)
            for type_name in sorted(pack.get("types") or ()):
                unregister_node_type(type_name)
                unregister_evaluator(type_name)
                cls._fields.pop(type_name, None)
                cls._pin_visibility.pop(type_name, None)
                cls._has_widget.discard(type_name)
                cls._type_owner.pop(type_name, None)
                removed.append(type_name)
            cls._packs.pop(pack_id, None)
            cls._constraints.pop(pack_id, None)
        if owners:
            from Application.Core.Extension.ExtensionDocs import ExtensionDocsRegistry
            for owner in owners:
                ExtensionDocsRegistry.unregister_pack(owner)
        return removed

    # ── 查询（agent / UI 共用）──────────────────────────────────

    @classmethod
    def is_registered(cls, type_name: str) -> bool:
        return type_name in cls._type_owner

    @classmethod
    def owner_of(cls, type_name: str) -> str:
        if type_name in cls._type_owner:
            return cls._type_owner[type_name]
        from .node_types import _TYPES
        return "core" if type_name in _TYPES else ""

    @classmethod
    def extension_dirs_for_types(
        cls,
        types,
        engine_root: str | None = None,
    ) -> tuple[set[str], set[str]]:
        """按场景节点类型收集需要随游戏分发的扩展目录。

        解析顺序（**离线优先**，2026-11-11）:
          1. `extension.json` 的 `nodes.types` 声明 —— 只读清单，不导入模块，
             因此**不要求扩展已启用**、也不要求存在 `node_pack.py`；
          2. 运行时注册表里 pack 记录的来源目录（约定式发现 / `ctx.nodes` 注册）。

        为什么要离线优先: 导出是「用户态、按场景」的决策，必须是**确定性**的。
        旧实现只看运行时 registry，导致"这个编辑器会话恰好 enable 了扩展"才能
        导出对应节点 —— 同一工程开关扩展会得到不同产物。

        Returns:
            (dirs, unresolved_types) — dirs 为绝对路径；core 类型不需要目录。
        """
        cls.load_all()
        roots = cls._manifest_roots(engine_root)
        index = cls.manifest_node_index(roots)
        owner_dirs: dict[str, str] = {}
        for pack in cls._packs.values():
            directory = str(pack.get("dir") or "").strip()
            if directory:
                owner_dirs[str(pack.get("owner") or "")] = os.path.abspath(directory)

        dirs: set[str] = set()
        unresolved: set[str] = set()
        for type_name in sorted({str(t) for t in (types or ()) if str(t).strip()}):
            # ① 清单声明（离线，最可靠）
            declared = cls._manifest_lookup(type_name, index)
            if declared:
                dirs.add(declared)
                continue
            # ② core 类型不需要目录
            owner = cls.owner_of(type_name)
            if owner == "core":
                continue
            # ③ 运行时 registry 兜底
            directory = owner_dirs.get(owner)
            if directory:
                dirs.add(directory)
            else:
                unresolved.add(type_name)
        return dirs, unresolved

    # ── 清单声明（离线解析；导出确定性来源）──────────────────────

    @staticmethod
    def _manifest_roots(engine_root: str | None = None) -> list[Path]:
        """扩展根目录列表：内置 `Application/Functions` + 用户扩展目录。"""
        if engine_root:
            roots = [Path(engine_root) / "Application" / "Functions"]
        else:
            roots = [Path(__file__).resolve().parents[2] / "Functions"]
        user_root = AppIdentity.env_get("EXTENSIONS_DIR") or os.path.join(
            os.environ.get("APPDATA", os.path.expanduser("~")),
            AppIdentity.APP_NAME, "extensions")
        roots.append(Path(user_root))
        return [r for r in roots if r.is_dir()]

    @classmethod
    def manifest_node_index(
        cls, roots: list[Path] | None = None
    ) -> list[tuple[str, str, dict]]:
        """扫描各扩展 `extension.json` 的 `nodes` 声明 → [(patterns, dir, manifest)]。

        清单格式（全部可选，缺省仍走 `node_pack.py` 约定）::

            "nodes": {
              "module": "acq_nodes", "factory": "build_pack", "dir": ".",
              "types": ["ext.acq.*", "MyExactType"]
            }

        `types` 每项是**精确类型名**或 `前缀.*` 通配。**不导入任何模块**，所以
        扩展未启用、甚至依赖缺失时也能解析 —— 这正是导出确定性所需。

        守卫: `Test/Application/Core/test_export_manifest_nodes.py`。
        """
        out: list[tuple[list[str], str, dict]] = []
        scan_roots = roots if roots is not None else cls._manifest_roots()
        for root in scan_roots:
            for manifest_path in sorted(root.glob("*/extension.json")):
                if "__pycache__" in manifest_path.parts:
                    continue
                try:
                    with open(manifest_path, "r", encoding="utf-8") as fh:
                        data = json.load(fh)
                except (OSError, ValueError):
                    continue          # 坏清单不阻断；启用时另有校验
                if not isinstance(data, dict):
                    continue
                spec = data.get("nodes")
                if not isinstance(spec, dict):
                    continue
                patterns = [str(t).strip() for t in (spec.get("types") or ())
                            if str(t).strip()]
                if not patterns:
                    continue
                base = manifest_path.parent
                rel = str(spec.get("dir") or "").strip()
                directory = os.path.abspath(str(base / rel)) if rel else str(base)
                out.append((patterns, directory, data))
        return out

    @staticmethod
    def _pattern_matches(pattern: str, type_name: str) -> bool:
        """`ext.acq.*` → 前缀匹配；其他按**精确**类型名匹配。"""
        if pattern.endswith("*"):
            return type_name.startswith(pattern[:-1])
        return pattern == type_name

    @classmethod
    def _manifest_lookup(
        cls, type_name: str, index: list[tuple[list[str], str, dict]]
    ) -> str | None:
        """在清单索引里查一个类型 → 扩展目录（绝对路径）。"""
        for patterns, directory, _manifest in index:
            for pattern in patterns:
                if cls._pattern_matches(pattern, type_name):
                    return directory
        return None

    @classmethod
    def fields_for(cls, type_name: str) -> list[dict]:
        """声明式控件字段（扩展节点在 Node Editor 卡片内自动渲染）。"""
        return list(cls._fields.get(type_name) or [])

    @classmethod
    def has_widget(cls, type_name: str) -> bool:
        """扩展节点是否拥有卡片内控件（声明了 fields 或显式 has_widget=True）。"""
        return type_name in cls._has_widget or bool(cls._fields.get(type_name))

    @classmethod
    def visible_pins_for(cls, inst, nd, canvas=None) -> list | None:
        """评估扩展节点声明的 `pin_visibility` 规则；未声明返回 None。"""
        spec = cls._pin_visibility.get(getattr(inst, "node_type", ""))
        if spec is None:
            return None
        if callable(spec):
            return list(spec(inst, nd, canvas))
        props = getattr(inst, "props", None) or {}
        hidden: set[str] = {str(p) for p in (spec.get("always_hide") or ())}
        for cond in spec.get("hide_when") or ():
            if not isinstance(cond, dict):
                continue
            prop_key = str(cond.get("prop") or "")
            if not prop_key:
                continue
            val = props.get(prop_key, cond.get("default"))
            matched = False
            if "equals" in cond:
                matched = val == cond["equals"]
            elif "not_equals" in cond:
                matched = val != cond["not_equals"]
            elif "in" in cond:
                matched = val in (cond.get("in") or ())
            if matched:
                hidden.update(str(p) for p in (cond.get("pins") or ()))
        return [p for p in nd.pins if p.name not in hidden]

    # ── 声明式图约束查询（graph_constraints 通用引擎数据源）───────

    @classmethod
    def constraint_pairs(cls, family: str | None = None) -> list[dict]:
        """全部或指定 family 的 Init⇄Kill / Create⇄Kill 配对约束。"""
        out: list[dict] = []
        for entry in cls._constraints.values():
            for rule in entry.get("pairs") or ():
                if family is None or rule.get("family") == family:
                    out.append(dict(rule))
        return out

    @classmethod
    def constraint_sources(cls, namespace: str | None = None, *, group: str | None = None) -> list[dict]:
        """全部或指定 namespace/group 的资源源声明（池/数据集/模型等）。"""
        out: list[dict] = []
        for entry in cls._constraints.values():
            for rule in entry.get("sources") or ():
                if namespace is not None and rule.get("namespace") != namespace:
                    continue
                if group is not None and rule.get("group") != group:
                    continue
                out.append(dict(rule))
        return out

    @classmethod
    def constraint_references(cls, group: str | None = None) -> list[dict]:
        """全部或指定 group 的引用约束。"""
        out: list[dict] = []
        for entry in cls._constraints.values():
            for rule in entry.get("references") or ():
                if group is None or rule.get("group") == group:
                    out.append(dict(rule))
        return out

    @classmethod
    def constraint_prop_checks(cls, group: str | None = None) -> list[dict]:
        """全部或指定 group 的属性规则约束。"""
        out: list[dict] = []
        for entry in cls._constraints.values():
            for rule in entry.get("prop_checks") or ():
                if group is None or rule.get("group") == group:
                    out.append(dict(rule))
        return out

    @classmethod
    def constraint_roles(cls) -> dict[str, Any]:
        """合并全部扩展 pack 声明的节点角色映射（dict 合并键，list 去重合并，标量取首个非空）。"""
        merged: dict[str, Any] = {}
        for entry in cls._constraints.values():
            for k, v in (entry.get("roles") or {}).items():
                if isinstance(v, dict):
                    merged.setdefault(k, {}).update(v)
                elif isinstance(v, (list, tuple)):
                    cur = merged.setdefault(k, [])
                    for item in v:
                        if item not in cur:
                            cur.append(item)
                elif v and k not in merged:
                    merged[k] = v
        return merged

    @classmethod
    def packs(cls) -> list[dict]:
        """已注册 pack 的摘要（owner/name/types；agent 发现与诊断用）。"""
        return [
            {"id": p["id"], "name": p["name"], "owner": p["owner"],
             "types": sorted(p.get("types") or ())}
            for p in cls._packs.values()
        ]

    @classmethod
    def catalog(cls, owner: str | None = None) -> list[dict]:
        """全部/指定 owner 的节点类型描述（含引脚，agent 发现入口）。"""
        from .node_types import _TYPES

        out: list[dict] = []
        for type_name, nd in sorted(_TYPES.items()):
            type_owner = cls._type_owner.get(type_name, "core")
            if owner is not None and type_owner != owner:
                continue
            out.append({
                "type": type_name,
                "label": nd.label,
                "category": nd.category,
                "owner": type_owner,
                "signature": getattr(nd, "signature", "@Official"),
                "props_text": nd.props_text,
                "fields": cls.fields_for(type_name),
                "pins": [
                    {"name": p.name, "kind": p.kind, "direction": p.direction,
                     "data_type": p.data_type, "optional": bool(p.optional)}
                    for p in nd.pins
                ],
            })
        return out

    @classmethod
    def menu_sections(cls) -> list[tuple[str, list]]:
        """扩展 Add 菜单分区（按标题合并，避免两个扩展各建一个同名顶级页）。"""
        merged: dict[str, list] = {}
        order: list[str] = []
        for pack in cls._packs.values():
            for title, items in (pack.get("menu") or []):
                title = str(title)
                if title not in merged:
                    merged[title] = []
                    order.append(title)
                merged[title].extend(list(items or []))
        return [(title, merged[title]) for title in order]

    # ── 内置 pack 自动发现 ──────────────────────────────────────

    @classmethod
    def discover_builtin(cls) -> list[dict]:
        """扫描 `Application/Functions/**/node_pack.py` 并注册。

        独立于扩展 enable 状态: 节点类型是图可加载性的一部分；扩展面板/ops 才受
        启用状态控制。导入失败只告警，不阻断编辑器/运行时启动。
        """
        if cls._auto_discovered:
            return []
        cls._auto_discovered = True
        app_root = Path(__file__).resolve().parents[2]         # .../Application
        roots = [app_root / "Functions"]
        user_root = AppIdentity.env_get("EXTENSIONS_DIR") or os.path.join(
            os.environ.get("APPDATA", os.path.expanduser("~")),
            AppIdentity.APP_NAME, "extensions")
        roots.append(Path(user_root))
        results: list[dict] = []
        seen: set[str] = set()
        for root in roots:
            if not root.is_dir():
                continue
            for path in sorted(root.glob("**/node_pack.py")):
                if "__pycache__" in path.parts:
                    continue
                key = str(path.resolve())
                if key in seen:
                    continue
                seen.add(key)
                try:
                    results.append(cls._load_pack_file(path))
                except Exception as e:  # noqa: BLE001 — 单扩展坏包不拖垮全图
                    print(f"[NodePacks] WARNING: {path}: {type(e).__name__}: {e}")
        return results

    @classmethod
    def _load_pack_file(
        cls,
        path: Path,
        *,
        force: bool = False,
        owner_override: str | None = None,
    ) -> dict:
        owner = str(owner_override).strip() if owner_override else path.parent.name.lower()
        mod_name = f"mge_nodepack_{path.parent.name.lower()}_{abs(hash(str(path.resolve()))) % 100000}"
        if force and mod_name in sys.modules:
            sys.modules.pop(mod_name, None)
            importlib.invalidate_caches()
        if mod_name in sys.modules:
            module = sys.modules[mod_name]
        else:
            spec = importlib.util.spec_from_file_location(mod_name, str(path))
            if spec is None or spec.loader is None:
                raise NodePackError(f"cannot load node pack: {path}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module
            pack_dir = str(path.parent)
            if pack_dir not in sys.path:
                sys.path.insert(0, pack_dir)
            try:
                spec.loader.exec_module(module)
            except Exception:
                sys.modules.pop(mod_name, None)
                raise
        factory = getattr(module, "register", None) or getattr(module, "get_pack", None)
        if factory is None:
            raise NodePackError("node_pack.py must define register() or get_pack()")
        pack = factory()
        if not isinstance(pack, dict):
            raise NodePackError("register()/get_pack() must return a dict")
        if owner_override:
            pack["owner"] = str(owner_override).strip()
        else:
            pack.setdefault("owner", owner)
        pack.setdefault("dir", str(path.parent))
        return cls.register(pack)

    @classmethod
    def reload_pack_file(cls, path: Path, *, owner: str | None = None) -> dict:
        """强制从磁盘重新加载 `node_pack.py` 并注册（热重载使用）。"""
        return cls._load_pack_file(Path(path), force=True, owner_override=owner)

    @classmethod
    def load_all(cls) -> list[dict]:
        """公开入口（NodeGraph 包初始化时调用；幂等）。"""
        return cls.discover_builtin()

    # ── 清单声明式节点包（运行时入口，2026-11-11）─────────────────

    @classmethod
    def load_declared_packs(
        cls,
        roots: list[Path] | None = None,
        manifest_ids: set[str] | None = None,
    ) -> list[dict]:
        """按 `extension.json` 的 `nodes{module,factory}` 声明**注册**节点包。

        为什么需要（与 `discover_builtin` 的分工）:
          - **编辑器**: 扩展 `enable` 时经 `ctx.nodes.register_pack()` 注册，
            启用状态决定节点是否可见 —— 本函数不参与，避免"禁用了却还在"；
          - **导出成品**: 成品里没有扩展管理器（`PlayerBootstrap` 只 import Core/
            Runtime），只能读清单。没有 `node_pack.py` 的扩展（走 `ctx.nodes`
            运行时注册的那些）否则**永远不会注册** —— 目录随包复制了，节点
            依然 unknown，等于白复制。

        幂等: 已注册同名 pack / 同 owner 的直接跳过，编辑器内重复调用安全。
        `manifest_ids` 可限定只加载指定扩展（成品按需加载时省掉无关模块导入）。
        """
        results: list[dict] = []
        known_owners = {str(p.get("owner") or "") for p in cls._packs.values()}
        for patterns, directory, manifest in cls.manifest_node_index(roots):
            spec = manifest.get("nodes") or {}
            module_name = str(spec.get("module") or "").strip()
            if not module_name:
                continue          # 纯声明（只用于导出解析），没有可加载的工厂
            ext_id = str(manifest.get("id") or os.path.basename(directory)).strip()
            if manifest_ids is not None and ext_id not in manifest_ids:
                continue
            if ext_id in cls._packs or ext_id in known_owners:
                continue          # 已由 node_pack.py 约定或 ctx.nodes 注册
            factory_name = str(spec.get("factory") or "build_pack").strip() or "build_pack"
            try:
                pack = cls._call_declared_factory(module_name, factory_name, directory)
                pack.setdefault("owner", ext_id)
                pack.setdefault("dir", directory)
                results.append(cls.register(pack))
                known_owners.add(str(pack.get("owner") or ext_id))
            except Exception as e:  # noqa: BLE001 — 单个坏扩展不拖垮启动
                print(f"[NodePacks] WARNING: {directory}: {type(e).__name__}: {e}")
        return results

    @classmethod
    def _call_declared_factory(cls, module_name: str, factory_name: str,
                               directory: str) -> dict:
        """从扩展目录导入 `module_name` 并调用 `factory_name()` 取 pack。"""
        if not os.path.isdir(directory):
            raise NodePackError(f"declared nodes dir not found: {directory}")
        if directory not in sys.path:
            sys.path.insert(0, directory)
        module = importlib.import_module(module_name)
        factory = getattr(module, factory_name, None)
        if not callable(factory):
            raise NodePackError(
                f"{module_name}.{factory_name} is not callable "
                f"(manifest nodes.factory)")
        pack = factory()
        if not isinstance(pack, dict):
            raise NodePackError(
                f"{module_name}.{factory_name}() must return a dict")
        return pack


__all__ = ["NodePackError", "NodePackRegistry"]
