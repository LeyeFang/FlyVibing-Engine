# 导出成品的扩展节点可见性与分发策略（Export Distribution Protocol）

> ★ 本页正文已 CLI 化（2026-11-30）。markdown 只做**大方向指引** —— 回答"这份文档面对什么问题 /
> 内容去哪获得"；具体内容按节走 CLI（避免整篇加载）。方案与进度：`Doc/Dev/doc_cli_plan.md`。

## 面对什么问题

适用：`Application/Editor/ProjectManager.py` 导出链、`NodePackRegistry` 清单离线发现（`extension.json` 的 `nodes` / `export` / `deploy:"local"`）、`PlayerBootstrap` 按清单注册节点包与缺扩展显式降级。

## 去哪获得内容（逐级深入 —— 先索引后内容）

```powershell
engine-editor-cli doc                                              # 全部主题两级索引（先在这找）
engine-editor-cli doc outline dev/export_distribution_protocol     # 本章节索引（标题 + 一行预览）
engine-editor-cli doc show dev/export_distribution_protocol#<节号|标题片段>  # 单节内容
engine-editor-cli doc search <关键词>                              # 跨主题检索
```

章节：0 结论先行 · 1 症状与实测机制 · 2 四道闸门盘点（只有两道真的影响导出） · 3 真正的根因：从运行时注册表推导，而不是从清单声明推导 · 4 与 SPD 线程问题的同一根因 · 5 修复设计（四件，必须成套） · 6 与 G1/G2 的关系（明确不动） · 7 兼容性与迁移 · 8 验收 · 9 不做 · 10 复现命令 · 11 落地状态（2026-11-11）

内容权威（唯一）：工具仓 `packages/editor-mcp/src/engine_editor_mcp/docs_content/dev/export_distribution_protocol.md`。
