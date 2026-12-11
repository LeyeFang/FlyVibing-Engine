"""
节点编辑器 — 画布状态管理 (NodeCanvas)。

管理节点实例与连线的 CRUD、pin 查找、默认节点创建。
"""

from __future__ import annotations

from typing import Optional

from .data_model import NodeInstance, LinkInstance, _gen_id
from .node_types import _TYPES
from .graph_rules import get_node_graph_rules
from . import data_model  # 用于访问 _next_id
from Application.Core.Scene.DataContract import DataContract, register_contract


class NodeCanvas(DataContract):
    """节点画布 — 管理节点实例与连线"""

    def __init__(self):
        self._nodes: dict[int, NodeInstance] = {}
        self._links: dict[int, LinkInstance] = {}
        # 外部/扩展修改计数 — Node Editor 面板用它失效屏幕矩形缓存并请求重绘。
        self._revision: int = 0
        # 求值用索引缓存 (pin→node / pin→meta / 邻接 / 事件入口)。
        # None = 需要重建; 任何结构变更 (增删节点连线/清空/整体替换) 都必须失效，
        # 否则 GraphEvaluator 会读到过期邻接表。见 _invalidate_index()。
        self._pin_owner: Optional[dict[int, int]] = None
        self._pin_meta: Optional[dict[int, tuple[str, str, str]]] = None
        self._link_out: Optional[dict[int, list[int]]] = None
        self._link_src: Optional[dict[int, int]] = None
        self._event_nodes: Optional[dict[str, list[int]]] = None
        self._index_key: tuple = ()
        # 节点组元数据（tools 层宏的记账; 引擎只做不透明保留 — 不参与求值）。
        # 结构见 flyvibing_node_editor.node_groups; 空 dict = 无组。
        self.node_groups: dict = {}
        # 未注册的节点类型 {type_name: [node_id, ...]} — from_dict 时采集。
        # 引擎不丢节点（保留原样，方便再启用扩展），但这些节点**不会被求值**；
        # PIE 预检读它做硬拦截（见 SimulationController.preflight_problems）。
        self.unknown_node_types: dict[str, list[int]] = {}

    # ── 属性 ──────────────────────────────────────────────

    @property
    def nodes(self) -> dict[int, NodeInstance]:
        return self._nodes

    @property
    def links(self) -> dict[int, LinkInstance]:
        return self._links

    @property
    def revision(self) -> int:
        """画布变更计数（扩展/工具修改节点后通知 UI）。"""
        return self._revision

    def mark_changed(self) -> int:
        """标记画布已变更；返回新 revision。"""
        self._revision += 1
        self._invalidate_index()
        return self._revision

    # ── 索引（pin / 邻接 / 事件入口）────────────────────────

    def _invalidate_index(self) -> None:
        """丢弃索引缓存 — 下一帧首次访问时重建。"""
        self._pin_owner = None
        self._pin_meta = None
        self._link_out = None
        self._link_src = None
        self._event_nodes = None
        self._index_key = ()

    def _ensure_index(self) -> None:
        """按需重建索引。

        为什么需要: 求值热路径上 `find_pin_node` / 下游节点查询原来每次都
        线性扫全部节点 × 全部引脚 (O(nodes×pins) 每引脚读写) ——
        实测 MI-SSSEP 图 60%+ 的图求值时间花在这两个循环里。

        失效策略: 结构变更即失效 (`_invalidate_index`)；另外把
        `(revision, len(nodes), len(links), len(_TYPES))` 作为二次保险，
        防止绕过 mutator 的极端改法读到过期表。
        """
        key = (self._revision, len(self._nodes), len(self._links), len(_TYPES))
        if self._pin_owner is not None and key == self._index_key:
            return
        pin_owner: dict[int, int] = {}
        pin_meta: dict[int, tuple[str, str, str]] = {}
        event_nodes: dict[str, list[int]] = {}
        for nid, inst in self._nodes.items():
            nd = _TYPES.get(inst.node_type)
            if nd is None:
                continue           # 未注册类型 — 引脚不可解析，与旧行为一致
            if nd.category == "Event":
                event_nodes.setdefault(inst.node_type, []).append(nid)
            for p in nd.pins:
                pid = inst.pin_ids.get(p.name)
                if pid is None:
                    continue
                # setdefault: 万一出现重复 pin id（历史数据），保留**第一个**归属，
                # 与旧实现的线性扫描（先遇到谁就返回谁）完全一致。
                pin_owner.setdefault(pid, nid)
                pin_meta.setdefault(pid, (p.name, p.direction, p.data_type))
        link_out: dict[int, list[int]] = {}
        link_src: dict[int, int] = {}
        for link in self._links.values():
            nid = pin_owner.get(link.to_pin)
            if nid is not None:
                bucket = link_out.get(link.from_pin)
                if bucket is None:
                    link_out[link.from_pin] = [nid]
                elif nid not in bucket:
                    bucket.append(nid)
            # 多条连线接到同一输入引脚时保留**第一条**（与旧 _read_input 一致）
            link_src.setdefault(link.to_pin, link.from_pin)
        self._pin_owner = pin_owner
        self._pin_meta = pin_meta
        self._link_out = link_out
        self._link_src = link_src
        self._event_nodes = event_nodes
        self._index_key = key

    def pin_owner_of(self, pin_id: int) -> Optional[int]:
        """实例级 pin → 所属节点 id（O(1)）。未注册类型的引脚返回 None。"""
        self._ensure_index()
        return self._pin_owner.get(pin_id)

    def pin_meta_of(self, pin_id: int) -> Optional[tuple[str, str, str]]:
        """实例级 pin → (name, direction, data_type)（O(1)）。"""
        self._ensure_index()
        return self._pin_meta.get(pin_id)

    def downstream_of(self, output_pin_id: int) -> list[int]:
        """输出引脚 → 下游节点 id 列表（O(1)，按连线加入顺序去重）。"""
        self._ensure_index()
        return self._link_out.get(output_pin_id) or []

    def source_pin_of(self, input_pin_id: int) -> Optional[int]:
        """输入引脚 → 上游输出引脚 id（O(1)）。无连线返回 None。"""
        self._ensure_index()
        return self._link_src.get(input_pin_id)

    def event_nodes_of(self, event_type: str) -> list[int]:
        """事件节点类型 → 节点 id 列表（O(1)）。按节点加入顺序。"""
        self._ensure_index()
        return self._event_nodes.get(event_type) or []

    # ── 节点 CRUD ──────────────────────────────────────────

    def add_node(self, type_name: str, pos: tuple[float, float]) -> int:
        """添加一个节点实例，返回其 ID。

        为每个 pin 生成实例级唯一 ID（存于 inst.pin_ids），
        避免同类型多节点时 PinId 冲突导致 imgui_node_editor 内部混乱。
        """
        if type_name not in _TYPES:
            return -1
        nid = _gen_id()
        nd = _TYPES[type_name]
        pin_ids = {p.name: _gen_id() for p in nd.pins}
        self._nodes[nid] = NodeInstance(
            nid, type_name, pos, pin_ids=pin_ids,
            description=nd.props_text,
        )
        self.mark_changed()
        return nid

    def remove_node(self, nid: int) -> None:
        """删除节点及其关联的连线"""
        if nid not in self._nodes:
            return
        inst = self._nodes[nid]
        node_pins = set(inst.pin_ids.values())
        to_del = [
            lid for lid, lk in self._links.items()
            if lk.from_pin in node_pins or lk.to_pin in node_pins
        ]
        for lid in to_del:
            del self._links[lid]
        del self._nodes[nid]
        self.mark_changed()

    def add_link(self, from_pin: int, to_pin: int) -> int:
        """添加一条连线，返回连线 ID（重复返回 -1）"""
        for lk in self._links.values():
            if (lk.from_pin == from_pin and lk.to_pin == to_pin) or \
               (lk.from_pin == to_pin and lk.to_pin == from_pin):
                return -1
        lid = _gen_id()
        self._links[lid] = LinkInstance(lid, from_pin, to_pin)
        self.mark_changed()
        return lid

    def remove_link(self, lid: int) -> None:
        if self._links.pop(lid, None) is not None:
            self.mark_changed()

    # ── Pin 查找 ───────────────────────────────────────────

    def find_pin_dir(self, pin_id: int) -> Optional[str]:
        """查找实例级 Pin 的方向 ("input" / "output")"""
        meta = self.pin_meta_of(pin_id)
        return meta[1] if meta else None

    def find_pin_node(self, pin_id: int) -> Optional[int]:
        """查找实例级 Pin 所属的节点 ID"""
        return self.pin_owner_of(pin_id)

    def find_pin_name(self, pin_id: int) -> Optional[str]:
        """查找实例级 Pin 的名称 (如 "Value", "exec_in")"""
        meta = self.pin_meta_of(pin_id)
        return meta[0] if meta else None

    def find_pin_data_type(self, pin_id: int) -> str:
        """查找实例级 Pin 的 data_type (如 "float", "exec", "vec3")。

        用于连线着色——根据 pin 的数据类型决定连线颜色。
        找不到时返回 "exec"（默认为执行流样式）。
        """
        meta = self.pin_meta_of(pin_id)
        return meta[2] if meta else "exec"

    # ── 默认节点 ───────────────────────────────────────────

    def create_default_nodes(self) -> None:
        """创建必要的初始节点 — 仅 3 个事件入口。

        OnGameStart  → 图执行入口
        OnFrameUpdate → 逐帧入口
        OnGameStop   → 清理入口

        其余所有节点通过 Add 菜单按需创建。
        """
        essential = ["OnGameStart", "OnFrameUpdate", "OnGameStop"]
        for i, tn in enumerate(essential):
            if tn in _TYPES:
                nid = _gen_id()
                nd = _TYPES[tn]
                pin_ids = {p.name: _gen_id() for p in nd.pins}
                self._nodes[nid] = NodeInstance(
                    nid, tn, (80, 80 + i * 200), pin_ids=pin_ids,
                    description=nd.props_text,
                )
        self.mark_changed()

    # ── 序列化 ───────────────────────────────────────────

    def serialize(self) -> dict:
        """实现 Serializable 协议 — 序列化为纯 dict。"""
        return self.to_dict()

    @classmethod
    def deserialize(cls, data: dict) -> 'NodeCanvas':
        """实现 Serializable 协议 — 从 dict 反序列化。"""
        return cls.from_dict(data)

    def to_dict(self) -> dict:
        """序列化画布状态为纯 dict（可 JSON 导出）。

        Returns:
            {
                "version": "0.1.0",
                "nodes": {str(nid): {...}, ...},
                "links": {str(lid): {...}, ...},
                "next_id": int,
            }
        """
        import dataclasses

        # 收集所有已分配的 ID，确定 next_id 下界
        max_id = 1
        nodes_dict: dict[str, dict] = {}
        for nid, inst in self._nodes.items():
            nd = dataclasses.asdict(inst)
            if not nd.get("alias"):
                nd.pop("alias", None)
            if not nd.get("description"):
                nd.pop("description", None)
            nodes_dict[str(nid)] = nd
            max_id = max(max_id, nid)
            for pid in inst.pin_ids.values():
                max_id = max(max_id, pid)

        links_dict: dict[str, dict] = {}
        for lid, lk in self._links.items():
            links_dict[str(lid)] = dataclasses.asdict(lk)
            max_id = max(max_id, lid, lk.from_pin, lk.to_pin)

        result = {
            "version": "0.1.0",
            "nodes": nodes_dict,
            "links": links_dict,
            "next_id": max_id + 1,
            "_rules": get_node_graph_rules(),
        }
        if self.node_groups:
            result["node_groups"] = self.node_groups
        return result
    @staticmethod
    def from_dict(data: dict) -> 'NodeCanvas':
        """从 dict 恢复画布状态。

        Args:
            data: to_dict() 的输出

        Returns:
            新的 NodeCanvas 实例
        """
        canvas = NodeCanvas()

        # ── 先恢复 ID 生成器下界（版本兼容补 pin 时生成的 ID 不得与文件内 ID 冲突）──
        max_id = int(data.get("next_id", 1))
        for nid_str, nd in (data.get("nodes") or {}).items():
            max_id = max(max_id, int(nid_str))
            for pid in (nd.get("pin_ids") or {}).values():
                max_id = max(max_id, int(pid))
        for ld in (data.get("links") or {}).values():
            max_id = max(max_id, int(ld.get("id", 0)),
                         int(ld.get("from_pin", 0)), int(ld.get("to_pin", 0)))
        data_model._next_id = max(data_model._next_id, max_id + 1)

        # ── 恢复节点 ──
        unknown: dict[str, list[int]] = {}
        for nid_str, nd in data.get("nodes", {}).items():
            nid = int(nid_str)
            ntype = nd["node_type"]
            pins = {k: int(v) for k, v in nd.get("pin_ids", {}).items()}
            tdef = _TYPES.get(ntype)
            if tdef is not None:
                # 向后兼容: 为新版节点类型新增的 pin 补生成实例 ID (如 Init*.device)
                for p in tdef.pins:
                    if p.name not in pins:
                        pins[p.name] = _gen_id()
            else:
                # 已移除 / 未注册的类型 — 不丢节点，但必须显式告警（不静默）
                unknown.setdefault(str(ntype), []).append(nid)
            canvas._nodes[nid] = NodeInstance(
                id=nid,
                node_type=ntype,
                pos=tuple(nd.get("pos", (0.0, 0.0))),
                props=nd.get("props", {}),
                pin_ids=pins,
                alias=str(nd.get("alias") or ""),
                description=(str(nd.get("description") or "")
                             or (tdef.props_text if tdef is not None else "")),
            )

        if unknown:
            detail = "; ".join(
                f"{name} (node {', '.join(str(n) for n in ids[:5])}"
                + (", ..." if len(ids) > 5 else "") + ")"
                for name, ids in sorted(unknown.items())
            )
            print(f"[NodeCanvas] WARNING: unknown node type(s), kept as-is: {detail}")
            if "TimeDelay" in unknown:
                print("  TimeDelay was removed — migrate to TimeTrigger "
                      "(mode=manual, time=N) on an OnFrameUpdate chain.")
            else:
                print("  Check that the owning extension / node pack is enabled.")
            print("  These nodes are NOT evaluated — PIE will refuse to start "
                  "until they are removed or their owner is enabled.")
        canvas.unknown_node_types = unknown

        # ── 恢复连线 ──
        for lid_str, ld in data.get("links", {}).items():
            lid = int(lid_str)
            canvas._links[lid] = LinkInstance(
                id=lid,
                from_pin=int(ld["from_pin"]),
                to_pin=int(ld["to_pin"]),
            )

        # ── 恢复 ID 生成器: 已在开头完成（须先于补 pin 生成）──

        # ── 节点组元数据（不透明保留）──
        canvas.node_groups = dict(data.get("node_groups") or {})

        return canvas

    def clear(self) -> None:
        """清空画布（保留 _next_id 不重置）。"""
        self._nodes.clear()
        self._links.clear()
        self.node_groups.clear()
        self.unknown_node_types = {}
        self._invalidate_index()

    # ── 未注册类型：重判定 / 就地补全（2026-11-03 ISSUE） ────────
    def refresh_unknown_types(self) -> dict[str, list[int]]:
        """按**当前**节点类型注册表重算未注册节点集合，返回该集合。

        为什么需要: 场景加载时扩展可能未启用 → 节点被记为 unknown；之后
        `extension.enable` 已经注册了类型，但画布缓存是旧的 —— 预检会误报
        “节点不执行”（实测必须重载场景才恢复）。
        """
        unknown: dict[str, list[int]] = {}
        for nid, inst in self._nodes.items():
            if inst.node_type not in _TYPES:
                unknown.setdefault(inst.node_type, []).append(nid)
        self.unknown_node_types = unknown
        return unknown

    def rehydrate_unknown(self) -> list[int]:
        """把现在能解析的“未知节点”就地补全，返回**从 unknown 恢复成正常**的节点 id。

        扩展启用后调用：节点 id / 连线 / 位置不变。`.scene` 里本来就存了
        `pin_ids`，所以常见情况下不需要新建引脚；真正修好的标志是
        `unknown_node_types` 变空（预检不再拦 PIE）。
        这样用户按 preflight 提示 `extension.enable` 后**不需要重载场景**。
        """
        before = {nid for ids in (self.unknown_node_types or {}).values() for nid in ids}
        added_pins = 0
        for nid, inst in self._nodes.items():
            tdef = _TYPES.get(inst.node_type)
            if tdef is None:
                continue
            for p in tdef.pins:
                if p.name not in inst.pin_ids:
                    inst.pin_ids[p.name] = _gen_id()
                    added_pins += 1
        unresolved = self.refresh_unknown_types()
        after = {nid for ids in unresolved.values() for nid in ids}
        resolved = sorted(before - after)
        if resolved or added_pins:
            self.mark_changed()
        return resolved

    def replace_from(self, other: 'NodeCanvas') -> None:
        """用另一画布内容整体替换（导入路径统一入口 — GUI 面板与 agent ops 共用）。

        保留 self._next_id 不重置（与 clear() 一致; 兼容下界由 from_dict 的全局 _next_id 保证）。
        """
        self.clear()
        for nid, inst in other.nodes.items():
            self._nodes[nid] = inst
        for lid, lk in other.links.items():
            self._links[lid] = lk
        self.node_groups = dict(getattr(other, "node_groups", {}) or {})
        self._invalidate_index()


# ── 注册到 Serializable 注册表 ──
register_contract("NodeCanvas", NodeCanvas)
