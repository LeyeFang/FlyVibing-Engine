# 编辑器 CLI 与 MCP 助手使用指南（User Guide）

> 适用：FlyVibingEngine 编辑器 + 任意终端 Agent 或 IDE MCP 客户端（VS Code Copilot / Claude Code / Cursor / Codex）。
> 本文面向**编辑器使用者与实验作者**：通过终端 CLI 或 AI 助手实时操控运行中的编辑器。
> （初次上手引擎概念请先读 [`Doc/User/getting_started.md`](getting_started.md)；内部通信协议见 [`Doc/Dev/editor_live_protocol.md`](../Dev/editor_live_protocol.md)。）

---

## 1. 这是什么 & 两种接入方式

编辑器运行时，本地回环命令服务器监听 `127.0.0.1:8977`（多实例支持 `8977..9076` 自动协商），支持两个等价通道：

| 通道 | 命令 / 形态 | 上下文成本 | 适用场景 |
|---|---|---|---|
| **CLI（推荐首选）** | `engine-editor-cli` | **0 常驻成本** | 任意能跑终端命令的 AI Agent、批处理（`batch`）、脚本（`exec`）与多步自动化 |
| **MCP `lite` 档（默认）** | `engine-editor-mcp --profile lite` | 6 个元工具（约 1k tokens） | 需要直接在对话中回看截图、或不方便直接执行 shell 的 IDE Agent |

6 个 `lite` 档 MCP 工具为：`engine_help`、`engine_call`、`engine_batch`、`engine_validate_graph`、`engine_capture`、`engine_launch`。

---

## 2. 快速接入工作区

### 第 1 步：确认编辑器或启动方式

- **手动启动**：安装包快捷方式或源码根目录 `startup.bat`，确认控制台/日志出现 `[Live] Editor command server on 127.0.0.1:8977`。
- **自动启动（多 Agent 推荐）**：
  ```powershell
  engine-editor-cli launch --port auto --language zh
  engine-editor-cli engines   # 查看本机正在运行的全部编辑器端口
  ```
  - 端口范围为 `1024..65535`，可在编辑器 **Edit ▸ Preferences… ▸ Common ▸ Port** 查看或修改（修改后下次启动生效）。

### 第 2 步：一键配置工作区

在你的实验项目工作区中执行：

```powershell
# 已有 .vscode / .claude / .cursor / .github 目录的工作区（按探测到的客户端配置，并写入 AGENTS.md）
engine-editor-cli setup --workspace C:\path\to\your-project --target auto

# 如果是全新空目录，准备用 VS Code / Copilot，请显式指定目标（仅 auto 时空目录只生成 AGENTS.md）
engine-editor-cli setup --workspace C:\path\to\your-project --target vscode
```

- 支持 `--target auto|all|vscode|claude|cursor|github|codex|generic`，也支持 `--print` 只输出配置片段而不写盘。
- 配置好后重载一次 IDE 窗口（VS Code 可在命令面板运行 `MCP: List Servers` 重启 `engine-editor-live`）。
- **安装版用户**：安装器内置 Python 运行时与 MCP 入口 `<安装目录>\engine-editor-mcp.cmd`（无需外部 Python）；如需独立终端 `engine-editor-cli`，可通过内置运行时执行 `<安装目录>\Resource\runtime\python3.14t.exe -m engine_editor_mcp.cli`，或安装 `FlyVibing-Tools-0.8.0.zip`（内含 `engine-cli.cmd`）。
- **工具链版本**：`0.8.0`（对应工具仓库 `FlyVibing-User-And-Developer-Utils`；纯 Python 工具包安装需 Python 3.10+）。

---

## 3. CLI 核心命令与 80 个公开 Op 速览

### 3.1 常用 CLI 子命令

| 命令 | 作用 | 示例 |
|---|---|---|
| `ops` | 列出全部 80 个公开核心 op（含非 op 通道说明） | `engine-editor-cli ops` / `ops --json` |
| `help <op\|主题>` | 查看单 op 参数/示例，或 `probe`/`exitcodes` 专题 | `engine-editor-cli help entity.add` |
| `call <op> k=v` | 执行单个 op（数组/对象建议加引号） | `engine-editor-cli call entity.transform id=5 position='[1,0,2]'` |
| `batch <file\|->` | 顺序执行一组 JSON op（`-` 从 stdin 读取） | `engine-editor-cli batch ops.json` |
| `exec <script\|->` | 脚本模式（注入 `engine` 客户端，适合只返回摘要） | `engine-editor-cli exec script.py` |
| `validate` | 节点图静态检查 + 干跑模拟 | `engine-editor-cli validate --fps 240 --frames 2400` / `--realtime --frames 240` |
| `capture` | 抓取 `editor` 或 `pie` 窗口 PNG 到磁盘（只回路径） | `engine-editor-cli capture pie --out frame.png` |
| `probe` | 对窗口/PIE 帧缓冲采样像素颜色（RGBA） | `engine-editor-cli probe pie --points "532:360;747:360"` |
| `launch` / `engines` | 启动编辑器实例 / 扫描活跃实例端口 | `engine-editor-cli launch --port auto --language zh` |
| `doc` | 分层阅读引擎内部/扩展协议与 `Utils/Dev` 工具帮助 | `engine-editor-cli doc` / `doc outline <topic>` / `doc show <topic>#节号` |

> CLI 输出约定：`stdout` 恒为 JSON（含错误），退出码 `0 = 成功`、`1 = 运行/连接错误`、`2 = 用法错误`。多实例时请在子命令前加 `--port N`（如 `engine-editor-cli --port 8978 call sim.state`）。

### 3.2 按域归类的 80 个公开核心 Op

实时命令总计注册 82 个 op（其中 2 个内部抓帧通道隐藏，对外公开 80 个）：

| 域 | 核心 Op | 说明 |
|---|---|---|
| **运行控制 / 视图** | `sim.play` / `sim.stop` / `sim.state` · `view.set_mode` / `view.set_grid` · `camera.get` / `camera.set` · `renderer.snapshot` | PIE 起停（含 `auto_fix`/`lockstep`）、2D/3D/Overlay 模式、网格、相机与渲染快照 |
| **实体与选中** | `entity.list` / `entity.get` / `entity.add` / `entity.rename` / `entity.delete` / `entity.transform` / `entity.visible` / `entity.reparent` · `selection.get` / `selection.set` / `selection.clear` | `entity.list with_transform=true` 可一次带回全部位姿；批量独立新建传 `parent="none"` |
| **组件与资源** | `component.types` / `component.list` / `component.add` / `component.remove` / `component.get` / `component.set` · `resource.list` / `resource.find` / `resource.material.get` | 支持 `Transform`、`MeshRenderer`、`Camera`、`Light`、`MediaPlayer`、`TextDisplay`、`UICanvas`/`UIRect`/`UIPanel`/`UILabel`/`UIButton`/`UIToggle`/`UISlider`/`UISelect` 等 |
| **场景与工程** | `scene.list` / `scene.switch` / `scene.create` / `scene.save` / `scene.load` · `project.open` / `project.save` / `project.export` | `scene.switch reload=true` 从磁盘重读；`project.export` 支持生成自包含成品 |
| **节点图编辑与校验** | `graph.list` / `graph.types` / `graph.add` / `graph.link` / `graph.unlink` / `graph.remove_node` / `graph.set_props` / `graph.set_description` · `graph.group.merge` / `ungroup` / `delete` / `destroy` · `graph.validate.start` / `state` / `report` / `cancel` · `graph.export` / `import` / `fit` | `graph.types` 可列出核心与扩展节点；组框架/校验/导入导出全覆盖 |
| **扩展、路径与设备** | `extension.list` / `extension.python` / `extension.enable` / `extension.disable` · `path.roots` · `device.save` | 查询已启用/未启用扩展与依赖环境、`path.roots` 解析 `<OutputRoot>`/`<ProjectRoot>` 等路径宏、`device.save` 不停采落盘 |
| **UI 面板与输入注入** | `ui.panels` / `ui.panel` / `ui.mouse` / `ui.mouse_button` / `ui.click` / `ui.drag` / `ui.wheel` / `ui.key` · `hotkeys.list` | 控制编辑器面板显隐、向编辑器发送真实指针与按键事件、读取快捷键表 |
| **设置、诊断与实例** | `settings.get` / `settings.set` · `debug.events` · `threads.snapshot` · `perf.profile` / `perf.phases` · `console.tail` · `instance.info` / `instance.describe` · `editor.quit` | 读写设置与调试开关、线程心跳与分相性能采集、多实例端口台账登记 |

> 官方内置示例工程可在编辑器 **File ▸ Open Example** 中打开：`MI`、`RestingState`、`SSVEP`、`SerialPulse`、`ParallelPulse`、`UIShowcase`。节点图离线批量构建、规则按节阅读与模拟分析另见工具仓 `flyvibing-node-editor`。

---

## 4. 环境变量与注意事项

| 变量 | 作用 | 默认 |
|---|---|---|
| `MGE_EDITOR_MCP_PORT` | 引擎命令端口（客户端与编辑器需一致；优先于 Settings） | `8977` |
| `FVE_ENGINE_ROOT` / `MGE_ENGINE_ROOT` | `launch` 找不到 `startup.bat` 时指定的引擎根目录 | 从当前目录向上查找 |
| `MGE_MCP_FRAMES_DIR` | 抓帧 PNG 根目录（MCP 启动时清空目录，重要截图请另存） | `<临时目录>/engine_editor_mcp` |
| `MGE_MCP_PROFILE` | 默认 MCP 档位：`lite` / `full`（启动参数 `--profile` 优先） | 安装默认写入 `lite` |

**重要行为约束**：
- **命令与手动操作同源**：所有 live op 与界面操作走同一编辑器状态机，并限制在本机 `127.0.0.1`。
- **重名提示**：实体名称不强制唯一；按名定位重名实体时建议改用 `id` 精确指定。
- **`pie` 截图要求 PIE 运行中**：抓运行期画面前先确认 `sim.state` 为 Running；节点图里的静态场景实体需通过 `OnGameStart → EntitySpawn` 生成。

---

## 5. 常见问题排查

| 现象 | 处理方式 |
|---|---|
| Agent 提示"编辑器未运行" | 启动引擎并确认控制台有 `[Live] Editor command server on 127.0.0.1:8977`；或运行 `engine-editor-cli launch --port auto` |
| 空目录 `setup --target auto` 只生成了 `AGENTS.md` | 空目录无 `.vscode`/`.claude` 标记时不会主动创建；用 VS Code 请显式加 `--target vscode` |
| 聊天界面里 MCP 工具没生效 / 更新后还是旧工具 | 重载 IDE 窗口，或重启 MCP server (`engine-editor-live`) |
| 需要确认实体坐标、缩放或 `.scene` 结构 | 注意实时 `entity.transform` 用编辑器坐标系，2D 平面为 XZ；`.scene` 内部结构详见 `engine-editor-cli doc show dev/scene_format` |
| 扩展节点导致 `sim.play` 被预检拦截 | 提示 `preflight_failed` 时查看返回的 `owners` / `fix`，启用对应扩展或传 `sim.play auto_fix=true` |
| 端口冲突或双开串线 | 每个 Agent 使用 `launch --port auto` 并通过 `--port N` 隔离；可用 `engine-editor-cli engines` 核对实例列表 |

---

## 附录：`full` 档兼容旧工具名对照

> 仅在旧提示词或工作流硬绑定 `editor_*` 工具名时使用（启动参数 `--profile full` 或环境变量 `MGE_MCP_PROFILE=full`）。新项目一律推荐 **CLI 或 MCP `lite` 档**。

- `sim.*` ↔ `editor_run_pie` / `editor_stop_pie` / `editor_sim_state`
- `view.set_mode` / `camera.*` ↔ `editor_switch_2d` / `editor_set_scene_type` / `editor_camera_get` / `editor_camera_set`
- `entity.*` ↔ `editor_entity_list` / `get` / `add` / `rename` / `delete` / `transform` / `visible` / `reparent`
- `selection.*` ↔ `editor_selection_get` / `set` / `clear`
- `component.*` ↔ `editor_component_types` / `list` / `add` / `remove` / `get` / `set`
- `scene.*` ↔ `editor_scene_list` / `switch` / `create` / `save` / `load`
- `resource.*` ↔ `editor_resource_list` / `find` / `material_get`
- `graph.*` ↔ `editor_graph_list` / `add` / `link` / `set_props` / `set_description` / `validate` / `validate_report` / `validate_cancel` / `export` / `import`
- `project.*` / 杂项 ↔ `editor_project_open` / `save` / `export` / `editor_capture` / `editor_quit` / `engine_launch`
