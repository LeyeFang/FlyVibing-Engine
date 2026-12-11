# UI 开发指南（Extension UI）

> 本页是 CLI 文档指针 stub；正文唯一来源在工具仓：
> `packages/editor-mcp/src/engine_editor_mcp/docs_content/extdev/ui_development.md`。

阅读：

```powershell
engine-editor-cli doc outline extdev/ui_development
engine-editor-cli doc show extdev/ui_development#<节号|标题片段>
```

章节：1 先决条件 · 2 最小可运行面板 · 3 窗口契约 · 4 线程与数据 · 5 测试与审查 · 6 常见坑 · 7 参考实现 · 8 控件怎么查（别去翻 ImGui 上游文档）

配套两篇（写面板时几乎一定用得上）：

| 文档 | 什么时候读 |
|---|---|
| `extdev/ui_recipes` | 要抄一个现成片段：参数行 / 表格 / 日志 / 波形 / 确认框 / 后台线程 |
| `dev/imgui_api` | 想知道某个操作该调哪个 `imgui.*`、返回什么、有哪些坑（按用途归类） |

