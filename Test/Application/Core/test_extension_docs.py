"""
ExtensionDocs 契约测试 — 加载时文档注入 + L0/L1 渐进披露 + graph_rules D 类解耦。

验证点:
  1. D 类解耦: `_CORE_NODE_GRAPH_RULES` 零扩展节点类型名；`get_node_graph_rules()` 与 `NodeCanvas.to_dict()['_rules']` 动态拼入已加载扩展包规则
  2. 运行期 pack 规则: `NodePackRegistry.register(pack)` 自动注入 `node_rules`，`unregister_owner` 自动移除
  3. L0 / L1 渐进披露: L0 `index()` 不含正文 `content`（省上下文）；L1 `get(id)` / `get(id, topic=...)` 返回完整正文、节点规格与 op
  4. manifest `docs` + `AGENT.md` 自动发现 + `ctx.docs` 运行期注册 + disable 自动卸载清理 + 路径穿越拦截
  5. `LiveCommandServer._op_extension_docs` L0/L1/单 topic/受控错误处理

运行: python Utils/Dev/test_runner.py --only extension_docs
"""
# TIER: core

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile

_d = os.path.dirname(os.path.abspath(__file__))
while _d and not os.path.exists(os.path.join(_d, "_path_setup.py")):
    _d = os.path.dirname(_d)
if _d:
    sys.path.insert(0, _d)
    import _path_setup  # noqa: E402

_RESULTS = {"pass": 0, "fail": 0}


def check(label: str, cond: bool, detail: str = "") -> None:
    tag = "PASS" if cond else "FAIL"
    _RESULTS["pass" if cond else "fail"] += 1
    suffix = f"  ({detail})" if detail and not cond else ""
    print(f"  [{tag}] {label}{suffix}")


def _write(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


def main() -> int:
    print("=" * 60)
    print("ExtensionDocs — load-time doc injection, L0/L1 & graph_rules decoupling")
    print("=" * 60)

    from Application.Core.Extension.ExtensionDocs import (
        ExtensionDocsFacade,
        ExtensionDocsRegistry,
    )
    from Application.Core.NodeGraph.canvas import NodeCanvas
    from Application.Core.NodeGraph.graph_rules import (
        _CORE_NODE_GRAPH_RULES,
        get_node_graph_rules,
    )
    from Application.Core.NodeGraph.node_packs import NodePackRegistry
    from Application.Editor.Extensions.ExtensionManager import ExtensionManager
    from Application.Editor.Services.LiveCommandServer import LiveCommandServer

    # ── 1. D 类解耦: graph_rules.py 核心纯净 + 扩展规则动态合成 ──
    NodePackRegistry.load_all()
    ext_only_types = [
        "SerialSend", "ParallelSend",
        "InitSigGenDevice", "CreateDevicePool", "AddToDevicePool", "KillDevicePool",
        "EpochAppend", "EpochCount", "InitFBCSP", "TrainFBCSP", "TestFBCSP", "TestCCA",
    ]
    leaked = [t for t in ext_only_types if t in _CORE_NODE_GRAPH_RULES]
    check("D-class: _CORE_NODE_GRAPH_RULES has zero extension node names",
          not leaked, str(leaked))

    composed = get_node_graph_rules(include_extensions=True)
    missing_in_composed = [t for t in ext_only_types if t not in composed]
    check("get_node_graph_rules() composes all builtin extension pack rules",
          not missing_in_composed, str(missing_in_composed))

    canvas_rules = NodeCanvas().to_dict()["_rules"]
    check("NodeCanvas.to_dict()['_rules'] includes composed extension rules",
          "InitFBCSP" in canvas_rules and "SerialSend" in canvas_rules and "InitSigGenDevice" in canvas_rules)

    # ── 2. 运行期 pack rules 注册与反注册 ─────────────────────
    NodePackRegistry.register({
        "id": "doc_probe_pack",
        "name": "Doc Probe Pack",
        "owner": "doc_probe",
        "nodes": [{
            "type": "ext.doc_probe.Ping",
            "label": "Doc Probe Ping",
            "category": "Probe",
            "pins": [{"name": "exec_in", "kind": "exec", "direction": "input"}],
        }],
        "rules": "#### Doc Probe Rules\nUse `ext.doc_probe.Ping` to probe dynamic rules.",
    })
    check("runtime pack rules injected into get_node_graph_rules()",
          "ext.doc_probe.Ping" in get_node_graph_rules())
    NodePackRegistry.unregister_owner("doc_probe")
    check("runtime pack rules removed on unregister_owner()",
          "ext.doc_probe.Ping" not in get_node_graph_rules())

    # ── 3. 路径穿越防护 ───────────────────────────────────────
    tmp_guard = tempfile.mkdtemp(prefix="fve_doc_guard_")
    try:
        outside = os.path.join(tmp_guard, "secret.md")
        ext_sub = os.path.join(tmp_guard, "ext")
        os.makedirs(ext_sub, exist_ok=True)
        _write(outside, "top secret")
        facade = ExtensionDocsFacade("path_probe", extension_dir=ext_sub)
        blocked = False
        try:
            facade.register_file("escape", "../secret.md")
        except ValueError:
            blocked = True
        check("register_file blocks path traversal outside extension dir", blocked)
        facade.unregister_all()
    finally:
        shutil.rmtree(tmp_guard, ignore_errors=True)

    # ── 4. ExtensionManager 生命周期 + manifest docs + AGENT.md + ctx.docs ──
    tmp = tempfile.mkdtemp(prefix="fve_ext_docs_")
    user_dir = os.path.join(tmp, "user_ext")
    state_path = os.path.join(tmp, "extensions_state.json")
    data_dir = os.path.join(tmp, "ext_data")
    saved_env = {
        k: os.environ.get(k) for k in (
            "FVE_EXTENSIONS_DIR", "MGE_EXTENSIONS_DIR",
            "FVE_EXTENSIONS_STATE", "MGE_EXTENSIONS_STATE",
            "FVE_EXTENSIONS_DATA", "MGE_EXTENSIONS_DATA",
            "FVE_EXTENSIONS_BUNDLED",
        )
    }
    try:
        os.environ["FVE_EXTENSIONS_DIR"] = user_dir
        os.environ["MGE_EXTENSIONS_DIR"] = user_dir
        os.environ["FVE_EXTENSIONS_STATE"] = state_path
        os.environ["MGE_EXTENSIONS_STATE"] = state_path
        os.environ["FVE_EXTENSIONS_DATA"] = data_dir
        os.environ["MGE_EXTENSIONS_DATA"] = data_dir
        os.environ["FVE_EXTENSIONS_BUNDLED"] = "on"

        ext_root = os.path.join(user_dir, "DocDemo")
        _write(os.path.join(ext_root, "AGENT.md"),
               "# Doc Demo Agent Guide\nAlways call `ext.doc_demo.ping` before starting.")
        _write(os.path.join(ext_root, "docs", "quickstart.md"),
               "# Quickstart\nStep 1: enable `doc_demo`.")
        _write(os.path.join(ext_root, "extension.json"), json.dumps({
            "id": "doc_demo",
            "name": "Doc Demo",
            "version": "1.2.3",
            "api_version": "1",
            "entry": "ext.py",
            "docs": {
                "summary": "Demo extension verifying load-time doc injection.",
                "when_to_use": "Use when testing L0/L1 extension doc retrieval.",
                "files": [
                    {"topic": "quickstart", "path": "docs/quickstart.md", "title": "Quickstart"},
                ],
                "topics": [
                    {"topic": "faq", "title": "FAQ", "content": "Q: Works? A: Yes."},
                ],
            },
        }))
        _write(os.path.join(ext_root, "ext.py"), """\
from Application.Core.Extension.ExtensionBase import ExtensionBase

class DocDemoExt(ExtensionBase):
    id = "doc_demo"
    name = "Doc Demo"
    version = "1.2.3"

    def on_load(self, ctx):
        ctx.ops.register("ping", lambda args: {"ok": True}, summary="demo ping")
        ctx.docs.register("runtime", "Registered dynamically in on_load().", title="Runtime Topic")

def create_extension():
    return DocDemoExt()
""")
        ExtensionManager.unload_all()
        ExtensionManager.scan()

        # 官方内置扩展应已被加载进 L0 索引（含 manifest docs + pack rules）
        l0_before = LiveCommandServer._op_extension_docs({})
        check("Live op extension.docs (no id) returns L0 tier",
              l0_before.get("tier") == "L0" and l0_before.get("count", 0) >= 4,
              str(l0_before.get("count")))
        by_id_before = {e["id"]: e for e in l0_before["extensions"]}
        check("L0 index has builtin bci/virtual/device with when_to_use",
              all(by_id_before.get(k, {}).get("when_to_use") for k in ("bci", "virtual", "device")),
              str({k: by_id_before.get(k, {}).get("when_to_use") for k in ("bci", "virtual", "device")}))
        # L0 不得泄露正文 content
        has_content_in_l0 = any(
            "content" in t
            for e in l0_before["extensions"]
            for t in e.get("topics", [])
        )
        check("L0 index omits full topic content (progressive disclosure)", not has_content_in_l0)

        # 启用 doc_demo → manifest docs + AGENT.md + ctx.docs + op 全部出现
        res_en = ExtensionManager.enable("doc_demo")
        check("enable('doc_demo') loaded", bool(res_en.get("loaded")), str(res_en))

        l1_demo = LiveCommandServer._op_extension_docs({"id": "doc_demo"})
        topic_names = {t["topic"]: t for t in l1_demo.get("topics", [])}
        check("L1 doc_demo includes manifest file, inline topic, AGENT.md & ctx.docs",
              {"quickstart", "faq", "agent", "runtime"} <= set(topic_names),
              str(sorted(topic_names)))
        check("L1 doc_demo includes registered extension ops",
              any(o["op"] == "ext.doc_demo.ping" for o in l1_demo.get("ops", [])),
              str(l1_demo.get("ops")))
        check("L1 AGENT.md content loaded",
              "ext.doc_demo.ping" in topic_names.get("agent", {}).get("content", ""))

        # 单 topic 读取
        l1_topic = LiveCommandServer._op_extension_docs({"id": "doc_demo", "topic": "runtime"})
        check("L1 single topic retrieval works",
              l1_topic.get("tier") == "L1"
              and l1_topic.get("topic", {}).get("content") == "Registered dynamically in on_load().",
              str(l1_topic))

        # 未知 id/topic → 受控 ValueError
        bad_err = False
        try:
            LiveCommandServer._op_extension_docs({"id": "nonexistent_ext_xyz"})
        except ValueError:
            bad_err = True
        check("unknown extension id raises controlled ValueError", bad_err)

        # 停用 doc_demo → 生命周期文档与 op 全部自动清理
        res_dis = ExtensionManager.disable("doc_demo")
        check("disable('doc_demo') unloaded", not bool(res_dis.get("loaded")), str(res_dis))
        l0_after = LiveCommandServer._op_extension_docs({})
        ids_after = {e["id"] for e in l0_after["extensions"]}
        check("doc_demo purged from ExtensionDocsRegistry after disable",
              "doc_demo" not in ids_after, str(sorted(ids_after)))

        # 官方内置 bci L1 应含 node_rules + 9 个节点
        l1_bci = LiveCommandServer._op_extension_docs({"id": "bci"})
        check("L1 bci returns node_rules topic + 9 nodes",
              any(t["topic"] == "node_rules" for t in l1_bci.get("topics", []))
              and len(l1_bci.get("nodes", [])) == 9,
              f"topics={[t['topic'] for t in l1_bci.get('topics', [])]} nodes={len(l1_bci.get('nodes', []))}")
    finally:
        ExtensionManager.unload_all()
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)

    total = _RESULTS["pass"] + _RESULTS["fail"]
    status = "OK" if _RESULTS["fail"] == 0 else "FAIL"
    print()
    print(f"RESULT: {status} ({_RESULTS['pass']}/{total})")
    return 0 if _RESULTS["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
