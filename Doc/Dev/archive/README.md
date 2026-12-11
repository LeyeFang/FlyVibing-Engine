# Doc/Dev/archive — 历史计划与验收归档

> 本目录收纳**已落地或已被主线计划取代**的历史规划、阶段复盘与反馈治理文档，保留完整上下文以备溯源；日常开发请以 `Doc/Dev/` 活跃文档及 `engine-editor-cli doc` 为准。

## 归档清单

| 文件 | 原用途 | 现状与当前替代入口 |
|---|---|---|
| `rebrand_plan.md` | FlyVibingEngine 品牌改名执行清单（2026-10-14） | 主体已落地；当前活跃文档与工具元数据已完成对齐，剩余极少安装版实机复测见 `../product_todo.md` |
| `examples_plan.md` | Examples 构建进度板与节点组早期规划 | 6 个内置示例与 `node_groups` 体系已落地；编写指南见 CLI 主题 `extdev/example_development` |
| `tooling_friction_triage.md` | 2026-11-01/11-03 社区反馈 20+ 条摩擦分诊与处置 | 除 `C6` 外已全部结案并修入代码/文档；遗留 `C6` 已并入 `../product_todo.md` |
| `roadmap_next.md` | 线程治理（T）/ 资源管线（R）/ 动态媒体（M）/ 渲染（G）早期蓝图 | T/M/G 主体已交付（对应 `threading_protocol` / `media_protocol` / `rendering_protocol` / `shader_protocol`）；后续版本规划见 `../roadmap_1.2.md` |
| `ui_refactor_plan.md` | 编辑器 UI 大文件拆分计划（`widgets.py` / `panel.py` / `ScenePanel.py`） | `widgets/` 与 `node_editor/panel.py` 已拆包；`ScenePanel.py` 可选后续拆分已转入 `../product_todo.md` |
| `test_map_todo.md` | 测试节点图（`test_nodes.json`）与 UI 展开图分阶段待办 | Phase 1–3 与 `--affected`/`--changed` 已落地；剩余覆盖质量与扩展测试项转入 `../product_todo.md` |
| `product_todo_history_1.1.md` | 1.0.x–1.1.x 已完成功能与稳定性战役长篇验收复盘（原 `product_todo.md` 历史章节） | 版本变更摘要见根目录 `CHANGELOG.md`，未决待办保留在 `../product_todo.md` |
