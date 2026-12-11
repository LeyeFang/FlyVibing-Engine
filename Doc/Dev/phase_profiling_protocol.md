# 分相性能分析协议（PhaseProfiler）

> ★ 本页正文已 CLI 化（2026-11-30）。markdown 只做**大方向指引** —— 回答"这份文档面对什么问题 /
> 内容去哪获得"；具体内容按节走 CLI（避免整篇加载）。方案与进度：`Doc/Dev/doc_cli_plan.md`。

## 面对什么问题

适用：`Application/Core/Stats/PhaseProfiler.py`、`FrameProfiler.phases`、`perf.profile` / `perf.phases` ops、`Utils/Dev/pie_perf.py`、成品 `--stats-json` 性能分相归因。

## 去哪获得内容（逐级深入 —— 先索引后内容）

```powershell
engine-editor-cli doc                                              # 全部主题两级索引（先在这找）
engine-editor-cli doc outline dev/phase_profiling_protocol         # 本章节索引（标题 + 一行预览）
engine-editor-cli doc show dev/phase_profiling_protocol#<节号|标题片段>  # 单节内容
engine-editor-cli doc search <关键词>                              # 跨主题检索
```

章节：0 为什么需要它 · 1 用法 · 2 相清单（当前插桩点） · 3 实测基线（2026-11-11） · 4 已知限制 · 5 守卫

内容权威（唯一）：工具仓 `packages/editor-mcp/src/engine_editor_mcp/docs_content/dev/phase_profiling_protocol.md`。
