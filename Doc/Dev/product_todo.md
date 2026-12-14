# 产品待办 — 未决缺陷、暂缓决议与功能 backlog

> 状态：活文档（2026-12-01 瘦身重整）。
> 文档分工：**本文件**只记未决缺陷、暂缓决议与功能 backlog；版本排期与取舍见 `Doc/Dev/roadmap_1.2.md`；已完成历史与实机验收复盘见根目录 `CHANGELOG.md` 及 `Doc/Dev/archive/product_todo_history_1.1.md`。

## 1. 流程、CI 与测试地图质量（暂缓 / 持续项）

| 事项 | 状态 | 说明 |
|---|---|---|
| GitHub Actions PR 门禁 | **暂缓** | 团队规模小、测试面仍在变化；触发信号：≥2 名常态维护者 / 外部 PR 增多 / 需要夜间 GUI 回归 / 发布节奏固定（计划 Running `guards + core`，GUI nightly/self-hosted） |
| 本地 pre-push 快检 | 可选 | `Utils/Dev/test_map.py check` + `ui check` + `--tier core` |
| `test_map.py check` 入门禁 | 暂缓 | 原归档 Phase 4；待 CI 启用后接入 |
| 社区扩展仓库治理 | **不接管** | 主线只保证扩展 API、审查器 `flyvibing-review` 与规范文档；社区仓库由其作者自行维护 |
| `NodeGraph` 粗粒度 `covers` 收敛 | 待办 | `Application.Core.NodeGraph` 目前被多个测试节点整包覆盖；需按实际子模块拆细，提升 `--affected` 精准度 |
| 扩展与其余模块测试缺口 | 待办 | ① `CameraManager` 主相机选择等补独立单测；② 盘点扩展测例入口，纯逻辑测试迁入 `Test/Application/Extensions/`，硬件测例标 `live`/`manual`；③ `ExtDev` 文档补最小测试骨架并对齐审查器字段 |

---

## 2. 扩展解耦与分发剩余项

| 事项 | 状态 | 说明 / 关联 |
|---|---|---|
| 包扩展点（44 处核心硬编码）+ 加载期扩展文档注入 | **已完成（Phase A）** | 44 → 0 全部清零（`pin_visibility` / `has_widget` / `constraints` / `node_widgets.py` + `ExtensionDocsRegistry` / `extension.docs` L0/L1）；棘轮 `Test/Application/Core/test_extension_coupling_inventory.py` 已锁死为 0，详见 `roadmap_1.2.md §6.3` |
| 通用 dry-run / runtime cleanup hook | 待办 | 核心 `GameRuntime` / `PlayerBootstrap` 不再直接知道具体设备/BCI 清理函数 |
| 物理独立包与 SDK 生态 | 规划中 | 仅保留 manifest 发现路径，补 `SDK/stubs/` + `SDK/ext-template/`（见 `ecosystem_plan.md`） |
| 用户目录扩展导出支持 | **已完成（1.2.0）** | `%APPDATA%/FlyVibingEngine/extensions` / `FVE_EXTENSIONS_DIR` 已支持自动打包至成品 `Application/Functions/<ExtDir>/`（含 `export: false`、`VendorDirs` 过滤、重名拦截与 `python.runtime` 契约校验）；守卫 `Test/Application/Editor/test_export_user_extension.py` |
| 仓库示例场景旧 `pin_ids` | 低优先 | `--dry-run` 会对仓库内旧场景副本报 `missing_pin`（PIE/导出会自动自愈，不阻断运行） |
| `test_bci_empty_data` 归档清理 | 待办 | 仍留在本地归档，待确认迁回或彻底淘汰 |

---

## 3. 节点编辑器与工具链 UX 剩余项

| 事项 | 状态 | 说明 |
|---|---|---|
| ImGui 循环内稳定 ID AST 守卫 | 待办 | `selectable` / `menu_item` 在循环内缺少 `##<stable-id>` 时静止检查报警（对应 `ui_protocol.md §2`） |
| 工程/场景首次载入自动 Fit | 待办 | 保留上次视图状态，但启动时自动修正过小缩放导致的节点不可读问题 |
| Find Node 快捷键与过滤增强 | 待办 | 如 `Ctrl+F`、仅看当前组 / 仅看未命名、模糊匹配 / 拼音 |
| 干跑报告附带设备侧摘要 | 待办 | 原反馈 `C6`：当前先用 `console.tail` 查看；后续直接在 Validate 报告附带设备 warning/error 摘要 |
| `ScenePanel.py` 拆分（可选） | 暂缓 | 如继续膨胀可拆为 `scene_panel/` mixin（`panel` / `scene_io` / `entity_tree` / `inspector`），保持 `ScenePanel` 导入兼容 |

---

## 4. 稳定性、并发与性能开放项

| 编号 / 主题 | 状态 | 要点与验收目标 |
|---|---|---|
| **P0-C** 远程/SSH 窗口创建 | **已结案（1.2.0 移除）** | 保护链与 `Utils/Dev/display_diag.py` 已落地并经实测确认无问题，移出待办 |
| **P0-D** 编辑器 idle 占用 ~2 核 | **不修改（设计接受）** | 保持内联主循环交给系统调度，不人为加 sleep 限帧 |
| **P0-E** 节点编辑器面板成本 | **移出 P0（1.2.x 低优）** | FrameSync 已默认解耦，160 节点同时展开属边界场景；后续按需做“开 PIE 自动折叠面板”即可 |
| **P0-F** `spd-io` 无条件启动与写并口 | **已完成（1.2.0）** | `GameRuntime` 按场景节点图按需懒启动 `spd-io`、仅含并口节点时才复位 LPT1/2/3、新增 `FVE_DEVICE_IO`/`MGE_DEVICE_IO=off` 逃生开关；守卫 `Test/Application/Extensions/test_spd_lazy_start.py` |
| **P0-H** `ctx.threads` 托管层 | **已完成（Phase A）** | `ExtensionThreadManager` / `ctx.threads`（`spawn_io`/`submit` + `{ext_id}:{name}` 归因 + 协作取消与孤儿释放 + AST 禁裸 spawn 守卫 R4）已落地并完成官方 3 处扩展迁移；守卫 `test_extension_threads.py` + `test_thread_boundary.py` |
| 并发矩阵与确定性压测 | 待办 | 共享注册表（`SceneManager`/`ThreadRegistry`/`Executor`）补读写锁矩阵与静态扫描、`test_registry_race.py`、`LiveCommandServer`/校验单任务槽竞态压测、`--stress N` |
| 材质压力测试既存回归 | **暂缓（Must #1）** | `Test/Application/stress/test_material_cycle_stress.py`（`heavy` 档）`shift` 场景自 1.1.0 起出现 `bindFail=4`，待单独排查 |
| Debug / 热路径裸 `print` 治理 | 待办 | 清单见 `Doc/Dev/print_inventory.md`；收敛热路径（求值器/运行时循环）裸 print 至 `ctx.emit_log` 或节点限流，并将 `LogBus` 改为显式 `level` |
| 安装版复测与环境杂项 | 待办 | 干净机实机验证安装版（含改名双读兼容）及文件关联 `.myproj` 启动参数传递；设备类 env 双读（`FVE_*`/`MGE_*`） |

---

## 5. 运行时场景、运行期 UI 与内容 Schema 剩余项

> 详细设计参考 `runtime_scene_ui_input_plan.md` 与 `content_schema_plan.md`。

| 工作流 | 未完成项 |
|---|---|
| 运行时场景切换（A1–A3） | `RuntimeSceneService` 安全帧边界事务切换、`SwitchScene` 节点（含清理清单与失败回滚）、PIE/导出切场景 e2e |
| 虚拟输入与交互（B0 / B3 / B5） | 工具链高层 `input.*` 封装（组合键、`target=editor\|pie\|game`）、通用 Popup/Modal/焦点与禁用态、`MI`/`RestingState` ESC 安全退出与零残留清理 |
| 暂停与时间作用域（§10.7 提案） | `RuntimeClock`（`time_scale` + `pause_reasons` + `pause_scope={graph,timers,media,device_io,render}`）、`InputRouter` 模态栈、`SetPaused`/`OnPauseChanged` 节点 |
| 运行期 UI 后续能力 | `UIScrollView`（裁剪栈+滚动）、`UIProgress`、`ui_theme.json` 加载/热重载、文本图集/自动折行/圆角/九宫格/图标、焦点链与键盘导航、字符串表、世界空间 UI；编辑器扩展侧 `ui_kit` 薄封装（`setting_row`/`table`/`log_view`/`confirm`） |
| 内容 Schema（S2+） | `.mat` 稀疏覆盖存储 + 哨兵退役、节点图按 spec 读写组件/材质参数（`Get/SetMaterialParam`）、`schema.list`/`schema.get` + 覆盖守卫、prefab 组件级 `__version` |

---

## 6. macOS 适配与发布（1.0 之后）

> 原则：**先让源码在 macOS 跑起来，再谈发布**；未经真实 macOS 回归前不承诺安装包可用。完整计划见 `Doc/Dev/crossplatform_plan.md`。

| 风险域 | 重点验证事项 |
|---|---|
| OpenGL / GLFW | 在 macOS 走 OpenGL 4.1+ 核心剖面（imgui 无 Vulkan 后端，主要风险在 Cocoa 主线程事件循环） |
| Python 3.14t & 依赖 | `uv python install 3.14t` 及科学/GUI 轮子可用性矩阵（含 GIL 回退预案） |
| 字体与路径 | 字体回退链（中文 UI 无 `?`）、反斜杠/大小写敏感/`Utils/ExtDev` 符号链接替代方案 |
| 设备 SDK 与打包 | 虚拟设备先通，硬件 SDK 单独评估；先源码启动与 `core` 冒烟，再决定 `.app`/`.dmg` 与 CI runner |

---

## 7. 扩展开发体验与示例组织（2026-11-30 立项，2026-12-01 Phase B 完成 ✅）

### 7.1 扩展热重载（功能 / 规范 / 外部接口与工具配套）✅ 已完成

> 目标：方便扩展开发者在**单编辑器窗口**内进行短周期、安全的更新与验证，避免每次修改扩展代码都重启编辑器。详细设计见 `roadmap_1.2.md §6.4`。

| 项 | 落地内容 | 关联 |
|---|---|---|
| 引擎单扩展热重载 | `ExtensionManager.reload(ext_id, *, force=False)`：PIE/disabled/manifest `reload`/原生二进制安全门禁 → 面板可见快照 → `_unload` + 清理归属 `sys.modules`、`NodePackRegistry`、`node_widgets` → 重读 manifest + `_load` + 恢复面板与 `rehydrate_unknown()`；故障隔离为 `broken` | [ExtensionManager.py](Application/Editor/Extensions/ExtensionManager.py)、[node_packs.py](Application/Core/NodeGraph/node_packs.py)、[core.py](Application/Editor/UI/panels/node_editor/widgets/core.py) |
| 安全边界规范 | 已写入 `extdev/extension_dev_protocol.md §5.1`，明确安全热重载范围、门禁与整进程重启边界及 `ctx.threads` 零泄漏契约 | `extdev/extension_dev_protocol`、`thread_ownership_plan.md` |
| 外部接口与 UI | 新增 Live op `extension.reload`（`id`, `force=false`；83 → 84 ops），同步登记工具仓 `ops.py` 与 `ui_protocol.md` §10；Settings ▸ Extensions 每行新增 `Reload` 按钮（PIE 下禁用 + i18n 回执） | [LiveCommandServer.py](Application/Editor/Services/LiveCommandServer.py)、[SettingsPanel.py](Application/Editor/UI/panels/SettingsPanel.py) |
| 外部工具配套 | `engine-editor-cli reload <id> [--watch] [--review]` 支持文件变更防抖、先跑 `review_extension`（新增 `M10` / `C13` 检查）再调 `extension.reload` | `editor-mcp`、`extension-kit` |
| 验收门槛 | `test_extension_reload.py`、`test_extension_review.py`（`M10`/`C13`）与 `test_action_contract.py` 全绿 | [test_extension_reload.py](Test/Application/Extensions/test_extension_reload.py) |

### 7.2 扩展 Example 按目录结构展开级联菜单 ✅ 已完成

> 目标：支持官方与扩展携带大量示例工程时，按 `Examples/` 下文件夹层级展开级联子菜单。详细设计见 `roadmap_1.2.md §6.5`。

| 项 | 落地内容 | 关联 |
|---|---|---|
| 目录树扫描与叶节点 | `_example_menu_tree()` / `_scan_example_dir()`（上限 4 层，`VendorDirs` 与 `_EXAMPLE_SKIP_DIRS` 过滤）；含 `.myproj` 目录作为叶节点停止下钻；多级非空目录渲染为 `_draw_example_tree()` 级联子菜单 | [UIManager.py](Application/Editor/UI/UIManager.py)、[ExtensionExamples.py](Application/Editor/Extensions/ExtensionExamples.py) |
| 向后兼容与提示 | 单层目录保持平铺显示，保留 `@Provider`、`.injected.json` 去重与同名消歧；`_disabled_example_hints()` 改为 `_count_example_projects_in_root()` 递归计数 | [UIManager.py](Application/Editor/UI/UIManager.py) |
| 文档与测试 | 已更新 `extdev/example_development.md §1.3`；已扩展 `test_examples_catalog.py` 与 `test_extension_examples.py` | [test_examples_catalog.py](Test/Application/Editor/test_examples_catalog.py)、[test_extension_examples.py](Test/Application/Extensions/test_extension_examples.py) |

---

## 8. Agent 工作空间、量化评测与代码架构治理（2026-12-01 立项）

### 8.1 内置 Agent 工作空间（与外置工具链并存）

> 详细背景见 `Doc/Dev/roadmap_1.2.md` §6.6。

- **定位**：在编辑器内构建类似 SolidCraft 形态的原生内置 Agent 工作空间，经 **ACP** 桥接各类开源/主流外部 Agent CLI（类似 `dsh-ntr`），并沿用现代 Agent Harness 思路支持用户让内置 Agent 自建/热重载扩展，与外置 CLI / MCP / 离线节点图工具链并存；底层文档与规则注入已由 Phase A `ExtensionDocsRegistry` / `extension.docs`（L0/L1）打通。
- **待规划事项**：ACP 桥接会话层与内置工作空间 UI、复用与外置工具链同源的场景/图/校验/预览服务、自建扩展 Harness（衔接 Phase B 热重载）、编辑期安全边界与撤销/快照回滚、长任务与 PIE 并发隔离。

### 8.2 面向 Agent 的实验范式构建 Benchy 评测

> 详细规划见 `Doc/Dev/roadmap_1.2.md` §6.7。

- **目标**：建立从简单操作到复杂神经范式构建的分级基准任务（`L0`–`L3`），以**通过率 + 上下文字节/Token + 调用次数 + 耗时**量化评估每次 Agent 优化，杜绝无据改动甚至负优化。
- **已有基础与待办**：工具仓 `benchy/` 已有离线 `L0`–`L2` 原型（`harness.py` / `tasks/level0..2.json`），后续收编入版本控制，并补齐完整神经范式构建、`L3` 实机 PIE/导出/触发任务以及内置 vs 外置对照评测。

### 8.3 全仓代码注释凝练化（面向设计模式审查的职责声明）

> 详细规范见 `Doc/Dev/roadmap_1.2.md` §6.8。

- **目标**：压缩冗余实现细节与历史注释，每个源码文件只保留一份简洁清晰的**职责声明**（职责、依赖方向、公开契约与边界），便于设计模式与架构依赖审查；同时完整保留 GLSL `//!`、`TIER:` 等机器可读标记。
