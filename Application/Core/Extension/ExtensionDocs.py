"""ExtensionDocs — 加载时扩展文档注入与两层渐进披露注册表（L0 索引 + L1 详情）。

职责:
  - 为内置/外部 Agent（含 `extension.docs` live op 与 `.scene` `_rules` 合成）提供统一文档注册表；
  - 支持两层渐进披露：L0 `index()` 仅暴露紧凑摘要与 topic 目录，L1 `get(ext_id, topic=...)` 按需返回正文、节点规格与扩展 op；
  - 区分两类来源：`source="pack"`（随 `NodePackRegistry` 发现/卸载的节点包规则）与 `source="extension"`（随 `ExtensionManager` 加载/卸载的 manifest `docs`、`AGENT.md` 及 `ctx.docs` 运行期文档）。

边界:
  - 位于 `Core/Extension/`（零 Editor / imgui 依赖），核心层 `graph_rules.py` 与编辑器/Agent 共享同一真源。
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any


def _first_line(text: str, limit: int = 160) -> str:
    """提取第一条非空非标题行作为紧凑摘要。"""
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            line = line.lstrip("#").strip()
            if not line:
                continue
        if len(line) > limit:
            return line[: limit - 3].rstrip() + "..."
        return line
    return ""


def _safe_resolve_under(base_dir: str, rel_path: str) -> Path:
    """把相对路径解析到扩展目录内，拒绝路径穿越。"""
    base = Path(base_dir).resolve()
    target = (base / rel_path).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ValueError(f"doc path escapes extension directory: {rel_path!r}") from exc
    return target


class ExtensionDocsRegistry:
    """进程级扩展文档注册表（线程安全；Core 纯净）。"""

    _lock = threading.Lock()
    # ext_id -> {"name", "version", "summary", "when_to_use", "source_dir"}
    _ext_meta: dict[str, dict[str, str]] = {}
    # ext_id -> {"name"} (来自 NodePackRegistry 的保底元信息)
    _pack_meta: dict[str, dict[str, str]] = {}
    # (ext_id, topic) -> {"ext_id", "topic", "title", "summary", "kind", "source", "content", "order"}
    _topics: dict[tuple[str, str], dict[str, Any]] = {}
    _seq: int = 0

    # ── 注册与清理 ────────────────────────────────────────────

    @classmethod
    def register_extension(
        cls,
        ext_id: str,
        *,
        name: str = "",
        version: str = "",
        summary: str = "",
        when_to_use: str = "",
        source_dir: str = "",
    ) -> None:
        key = str(ext_id or "").strip()
        if not key:
            raise ValueError("ext_id is required")
        with cls._lock:
            meta = cls._ext_meta.setdefault(key, {})
            if name:
                meta["name"] = str(name)
            if version:
                meta["version"] = str(version)
            if summary:
                meta["summary"] = str(summary).strip()
            if when_to_use:
                meta["when_to_use"] = str(when_to_use).strip()
            if source_dir:
                meta["source_dir"] = str(source_dir)

    @classmethod
    def register_topic(
        cls,
        ext_id: str,
        topic: str,
        content: str,
        *,
        title: str = "",
        summary: str = "",
        kind: str = "guide",
        source: str = "extension",
    ) -> dict[str, Any]:
        key = str(ext_id or "").strip()
        t_key = str(topic or "").strip()
        if not key or not t_key:
            raise ValueError("ext_id and topic are required")
        body = str(content or "").strip()
        if not body:
            raise ValueError(f"doc topic '{key}/{t_key}' content cannot be empty")
        with cls._lock:
            existing = cls._topics.get((key, t_key))
            if existing is not None:
                order = existing["order"]
            else:
                cls._seq += 1
                order = cls._seq
            entry = {
                "ext_id": key,
                "topic": t_key,
                "title": str(title or t_key),
                "summary": str(summary or _first_line(body)),
                "kind": str(kind or "guide"),
                "source": str(source or "extension"),
                "content": body,
                "order": order,
            }
            cls._topics[(key, t_key)] = entry
            return dict(entry)

    @classmethod
    def register_file(
        cls,
        ext_id: str,
        topic: str,
        rel_path: str,
        *,
        base_dir: str,
        title: str = "",
        summary: str = "",
        kind: str = "guide",
        source: str = "extension",
    ) -> dict[str, Any]:
        target = _safe_resolve_under(base_dir, str(rel_path or ""))
        if not target.is_file():
            raise FileNotFoundError(f"doc file not found: {target}")
        content = target.read_text(encoding="utf-8", errors="replace").strip()
        if not content:
            raise ValueError(f"doc file is empty: {target}")
        return cls.register_topic(
            ext_id,
            topic,
            content,
            title=title or target.stem,
            summary=summary,
            kind=kind,
            source=source,
        )

    @classmethod
    def register_pack_rules(
        cls,
        owner: str,
        rules_markdown: str,
        *,
        name: str = "",
        topic: str = "node_rules",
        title: str = "",
        summary: str = "",
    ) -> None:
        key = str(owner or "").strip()
        if not key:
            return
        with cls._lock:
            meta = cls._pack_meta.setdefault(key, {})
            if name:
                meta["name"] = str(name)
        text = str(rules_markdown or "").strip()
        if text:
            cls.register_topic(
                key,
                topic,
                text,
                title=title or f"{name or key} Node Rules",
                summary=summary or _first_line(text),
                kind="node_rules",
                source="pack",
            )

    @classmethod
    def unregister_extension(cls, ext_id: str) -> list[str]:
        """卸载某扩展的生命周期文档（不误删仍注册在 NodePackRegistry 的 pack 规则）。"""
        key = str(ext_id or "").strip()
        removed: list[str] = []
        with cls._lock:
            cls._ext_meta.pop(key, None)
            for k, entry in list(cls._topics.items()):
                if k[0] == key and entry.get("source") == "extension":
                    cls._topics.pop(k, None)
                    removed.append(k[1])
        return sorted(removed)

    @classmethod
    def unregister_pack(cls, owner: str) -> list[str]:
        """卸载某 owner 的节点包规则文档。"""
        key = str(owner or "").strip()
        removed: list[str] = []
        with cls._lock:
            cls._pack_meta.pop(key, None)
            for k, entry in list(cls._topics.items()):
                if k[0] == key and entry.get("source") == "pack":
                    cls._topics.pop(k, None)
                    removed.append(k[1])
        return sorted(removed)

    @classmethod
    def reset_for_tests(cls) -> None:
        with cls._lock:
            cls._ext_meta.clear()
            cls._pack_meta.clear()
            cls._topics.clear()
            cls._seq = 0

    # ── 查询（L0 索引 / L1 正文 / 节点图规则合成）──────────────

    @classmethod
    def _nodes_by_owner(cls) -> dict[str, list[dict]]:
        from Application.Core.NodeGraph.node_packs import NodePackRegistry

        by_owner: dict[str, list[dict]] = {}
        for item in NodePackRegistry.catalog():
            owner = str(item.get("owner") or "")
            if owner and owner != "core":
                by_owner.setdefault(owner, []).append(item)
        return by_owner

    @classmethod
    def index(
        cls,
        *,
        ops_by_owner: dict[str, list[dict[str, str]]] | None = None,
    ) -> list[dict[str, Any]]:
        """L0 渐进披露索引：每个扩展只给一行紧凑元信息与 topic 列表（不含正文）。"""
        nodes_map = cls._nodes_by_owner()
        ops_map = dict(ops_by_owner or {})

        with cls._lock:
            ext_meta = {k: dict(v) for k, v in cls._ext_meta.items()}
            pack_meta = {k: dict(v) for k, v in cls._pack_meta.items()}
            topics_snapshot = [dict(v) for v in cls._topics.values()]

        all_ids = sorted(
            set(ext_meta) | set(pack_meta)
            | {t["ext_id"] for t in topics_snapshot}
            | set(nodes_map) | set(ops_map)
        )
        topics_by_ext: dict[str, list[dict[str, Any]]] = {}
        for t in sorted(topics_snapshot, key=lambda x: (x["ext_id"], x["order"])):
            topics_by_ext.setdefault(t["ext_id"], []).append({
                "topic": t["topic"],
                "title": t["title"],
                "summary": t["summary"],
                "kind": t["kind"],
            })

        out: list[dict[str, Any]] = []
        for ext_id in all_ids:
            meta = ext_meta.get(ext_id) or {}
            pmeta = pack_meta.get(ext_id) or {}
            nodes = nodes_map.get(ext_id, [])
            ops = ops_map.get(ext_id, [])
            out.append({
                "id": ext_id,
                "name": meta.get("name") or pmeta.get("name") or ext_id,
                "version": meta.get("version") or "",
                "summary": meta.get("summary") or "",
                "when_to_use": meta.get("when_to_use") or "",
                "topics": topics_by_ext.get(ext_id, []),
                "node_count": len(nodes),
                "node_types": [n["type"] for n in nodes],
                "ops": [o["op"] for o in ops],
            })
        return out

    @classmethod
    def get(
        cls,
        ext_id: str,
        topic: str | None = None,
        *,
        ops_by_owner: dict[str, list[dict[str, str]]] | None = None,
    ) -> dict[str, Any]:
        """L1 详情读取：返回单扩展的完整文档、节点规格与已注册 op。"""
        key = str(ext_id or "").strip()
        if not key:
            raise ValueError("ext_id is required")

        nodes_map = cls._nodes_by_owner()
        ops_map = dict(ops_by_owner or {})

        with cls._lock:
            meta = dict(cls._ext_meta.get(key) or {})
            pmeta = dict(cls._pack_meta.get(key) or {})
            ext_topics = sorted(
                (dict(v) for (eid, _), v in cls._topics.items() if eid == key),
                key=lambda x: x["order"],
            )

        nodes = nodes_map.get(key, [])
        ops = ops_map.get(key, [])
        if not meta and not pmeta and not ext_topics and not nodes and not ops:
            raise KeyError(f"no documentation registered for extension {key!r}")

        formatted_topics = [
            {
                "topic": t["topic"],
                "title": t["title"],
                "summary": t["summary"],
                "kind": t["kind"],
                "content": t["content"],
            }
            for t in ext_topics
        ]

        if topic is not None and str(topic).strip():
            want = str(topic).strip()
            matched = [t for t in formatted_topics if t["topic"] == want]
            if not matched:
                available = [t["topic"] for t in formatted_topics]
                raise KeyError(
                    f"extension {key!r} has no topic {want!r} "
                    f"(available: {', '.join(available) or 'none'})"
                )
            return {
                "id": key,
                "name": meta.get("name") or pmeta.get("name") or key,
                "version": meta.get("version") or "",
                "topic": matched[0],
            }

        return {
            "id": key,
            "name": meta.get("name") or pmeta.get("name") or key,
            "version": meta.get("version") or "",
            "summary": meta.get("summary") or "",
            "when_to_use": meta.get("when_to_use") or "",
            "topics": formatted_topics,
            "nodes": nodes,
            "ops": ops,
        }

    @classmethod
    def node_graph_rules_markdown(cls) -> str:
        """合成全部已注册节点包贡献的 `_rules` 规则段（确定性排序）。"""
        with cls._lock:
            entries = [
                dict(v) for v in cls._topics.values()
                if v.get("kind") == "node_rules"
            ]
        if not entries:
            return ""
        entries.sort(key=lambda x: (x["ext_id"], x["order"]))
        return "\n\n".join(e["content"].strip() for e in entries if e.get("content"))


class ExtensionDocsFacade:
    """单个扩展的 `ctx.docs` 门面 — 允许在 `on_load` 注册/补充文档并在 unload 时自动清理。"""

    def __init__(
        self,
        ext_id: str,
        *,
        name: str = "",
        version: str = "",
        extension_dir: str = "",
    ) -> None:
        self._ext_id = str(ext_id or "").strip()
        self._name = str(name or "")
        self._version = str(version or "")
        self._dir = str(extension_dir or "")
        self._topics: list[str] = []

    @property
    def ext_id(self) -> str:
        return self._ext_id

    def set_summary(self, summary: str, when_to_use: str = "") -> None:
        ExtensionDocsRegistry.register_extension(
            self._ext_id,
            name=self._name,
            version=self._version,
            summary=summary,
            when_to_use=when_to_use,
            source_dir=self._dir,
        )

    def register(
        self,
        topic: str,
        content: str,
        *,
        title: str = "",
        summary: str = "",
        kind: str = "guide",
    ) -> str:
        entry = ExtensionDocsRegistry.register_topic(
            self._ext_id,
            topic,
            content,
            title=title,
            summary=summary,
            kind=kind,
            source="extension",
        )
        if entry["topic"] not in self._topics:
            self._topics.append(entry["topic"])
        return entry["topic"]

    def register_file(
        self,
        topic: str,
        rel_path: str,
        *,
        title: str = "",
        summary: str = "",
        kind: str = "guide",
    ) -> str:
        if not self._dir:
            raise ValueError("extension_dir is not set for register_file")
        entry = ExtensionDocsRegistry.register_file(
            self._ext_id,
            topic,
            rel_path,
            base_dir=self._dir,
            title=title,
            summary=summary,
            kind=kind,
            source="extension",
        )
        if entry["topic"] not in self._topics:
            self._topics.append(entry["topic"])
        return entry["topic"]

    def topics(self) -> list[str]:
        return list(self._topics)

    def unregister_all(self) -> list[str]:
        self._topics.clear()
        return ExtensionDocsRegistry.unregister_extension(self._ext_id)


def load_manifest_docs(
    ext_id: str,
    manifest: dict[str, Any],
    ext_dir: str,
) -> list[str]:
    """从 `extension.json` 的 `docs` 节与约定文件 (`AGENT.md` / `docs/agent.md`) 加载扩展文档。"""
    docs_spec = manifest.get("docs") if isinstance(manifest.get("docs"), dict) else {}
    summary = str(docs_spec.get("summary") or "").strip()
    if not summary:
        summary = _first_line(str(manifest.get("description") or ""), limit=200)
    when_to_use = str(docs_spec.get("when_to_use") or "").strip()

    ExtensionDocsRegistry.register_extension(
        ext_id,
        name=str(manifest.get("name") or ext_id),
        version=str(manifest.get("version") or ""),
        summary=summary,
        when_to_use=when_to_use,
        source_dir=ext_dir,
    )

    loaded: list[str] = []
    # 1. manifest docs.topics (内联段落)
    for item in docs_spec.get("topics") or []:
        if not isinstance(item, dict):
            continue
        topic = str(item.get("topic") or "").strip()
        content = str(item.get("content") or "").strip()
        if not topic or not content:
            continue
        ExtensionDocsRegistry.register_topic(
            ext_id,
            topic,
            content,
            title=str(item.get("title") or topic),
            summary=str(item.get("summary") or ""),
            kind=str(item.get("kind") or "guide"),
            source="extension",
        )
        loaded.append(topic)

    # 2. manifest docs.files (相对扩展目录的 markdown 文件)
    if ext_dir and os.path.isdir(ext_dir):
        for item in docs_spec.get("files") or []:
            if isinstance(item, str):
                rel = item.strip()
                topic = Path(rel).stem.lower()
                title = ""
                item_summary = ""
                kind = "guide"
            elif isinstance(item, dict):
                rel = str(item.get("path") or "").strip()
                topic = str(item.get("topic") or Path(rel).stem.lower()).strip()
                title = str(item.get("title") or "")
                item_summary = str(item.get("summary") or "")
                kind = str(item.get("kind") or "guide")
            else:
                continue
            if not rel or not topic:
                continue
            try:
                ExtensionDocsRegistry.register_file(
                    ext_id,
                    topic,
                    rel,
                    base_dir=ext_dir,
                    title=title,
                    summary=item_summary,
                    kind=kind,
                    source="extension",
                )
                loaded.append(topic)
            except (OSError, ValueError) as exc:
                print(f"[ext:{ext_id}] WARNING: failed to load doc file {rel!r}: {exc}")

        # 3. 约定自动发现: AGENT.md 或 docs/agent.md（未显式注册 'agent' 时）
        if "agent" not in loaded:
            for candidate in ("AGENT.md", os.path.join("docs", "agent.md")):
                full = os.path.join(ext_dir, candidate)
                if os.path.isfile(full):
                    try:
                        ExtensionDocsRegistry.register_file(
                            ext_id,
                            "agent",
                            candidate,
                            base_dir=ext_dir,
                            title=f"{manifest.get('name') or ext_id} Agent Guide",
                            kind="guide",
                            source="extension",
                        )
                        loaded.append("agent")
                    except (OSError, ValueError) as exc:
                        print(f"[ext:{ext_id}] WARNING: failed to load {candidate}: {exc}")
                    break

    return loaded


__all__ = [
    "ExtensionDocsRegistry",
    "ExtensionDocsFacade",
    "load_manifest_docs",
]
