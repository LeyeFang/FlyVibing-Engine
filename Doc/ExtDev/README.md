# Doc/ExtDev — 扩展开发者文档（社区）

本页是扩展开发文档的入口。正文通过 `engine-editor-cli doc` 按节读取。

## 读者

为引擎编写扩展（Extension）的社区开发者。本区文档自包含，开发扩展不需要阅读 `Doc/Dev/` 内部协议。

## 阅读方式

```powershell
engine-editor-cli doc                                   # 全部主题两级索引
engine-editor-cli doc outline extdev/README             # 本章节索引（标题 + 一行预览）
engine-editor-cli doc show extdev/README#<节号|标题片段>  # 单节内容
engine-editor-cli doc search <关键词>                    # 跨主题检索
```

章节：1 从这里开始 · 2 官方示例扩展（对照学习 — 推荐先读源码） · 3 获取方式与生态（过渡期 → 目标） · 4 硬性约定速览（详细见规范全文） · 5 文档地图（本区）

工具仓开发指南索引：`FlyVibing-User-And-Developer-Utils/docs/DEVELOPMENT_GUIDES.md`
（扩展 / 编辑器 UI / 节点包 / Example 四条路径）。扩展正文与 CLI 文档的唯一来源仍是
`packages/editor-mcp/src/engine_editor_mcp/docs_content/extdev/**`。

文档源文件：工具仓 `packages/editor-mcp/src/engine_editor_mcp/docs_content/extdev/README.md`。
