# 产品待办历史验收归档（1.0.x – 1.1.x）

---

> **已归档（2026-12-01）**：本文件收录原 Doc/Dev/product_todo.md 中已完成并附带实测验收证据的历史段落；未决待办与暂缓决议保留在 Doc/Dev/product_todo.md，版本主线排期见 Doc/Dev/roadmap_1.2.md。

---

### 3a. 节点组拖动 / 重排 / 嵌套

| 事项 | 状态 | 验收 |
|---|---|---|
| 组框可拖动 | **已完成** | 拖动 group frame → 整棵成员子树平移；`node_groups_smoke` 覆盖真实 NodeId 拖动 |
| 组感知 Rearrange | **已完成** | `group_layout.py`；组是外层布局单元，父组包住子组，节点连到组时相邻排开 |
| 组内重排 | **已完成** | 组内递归布局；`Rearrange Group` + `Fit Group`；父组自动回流 |
| 嵌套组编辑 | **已完成（首版）** | Groups 窗口显示 parent/children 树；选中子组可单独重排 |
| 组创建/删除/改父子关系 GUI | **已完成** | 多选右键 Merge；右键组框 / Groups 窗口 Ungroup·Destroy；Destroy 全删成员节点；改父子关系仍由 tools |
| 组框缩放手柄 | **已完成** | 右下角 `+` 手柄实时缩放；节点 position 按比例移动；`min_box` 限制不能缩到成员包围盒 + margin 以下；`node_group_actions` 覆盖放大与下限 |
| 组成员增删 GUI | **已完成** | 节点拖入组框 → 加入 `members` 并只扩不缩；拖出 → 移出并收紧剩余成员；`_apply_node_drop` + `node_group_actions` 覆盖 |
| 组框命名 | **已完成** | Groups 窗口 `Group name`、右键 `Rename Group`、双击标题内联编辑 → `rename_group` 同步 `node_groups[gid].alias`；重名拒绝 |
| 组描述 | **已完成** | Groups 窗口 `Description` 输入框、双击描述行内联编辑；标题行 `Description/Hide` 按钮与普通节点一致，默认展开；空描述有浅色占位 |
| 示例工程组重整 | **已完成（1.0.0）** | `refresh_examples.py` 为 MI/RestingState 写入组描述、box、GroupStart/End；RestingState 新增 `@resting_block` 嵌套 `@open_phase/@closed_phase/@cycle`；`test_examples_catalog` 断言组视觉元数据 |
| 组 exec in/out | **已完成（2026-10-23 修订）** | 每组自动维护真实 `GroupStart`/`GroupEnd` 普通节点（仅 exec_out / exec_in）；编辑器渲染为组框左右端口槽内的 `Group entry/exit` pill，pin 内容带 `●` 并用 pivot 对齐外缘；随组创建、布局、删除；不隐藏成员 Pin、不写 slots，入口可自由拖到任意成员；`e2e_node_group_live` 用真实鼠标验证 |
| 组框配色 | **已完成** | 中性浅灰底 + 浅灰描边；当前组用金色描边强调；不再用天蓝色 |
| 多选节点 | **已完成** | Shift+click 累加；框选用屏幕矩形命中，只选真实节点，不选组框 |
| 右键合并/拆分/删除 | **已完成** | 单选节点 → Delete Node；多选 → Delete Nodes / Merge；组框 → Rename / Edit Description / Ungroup / Destroy；空白无选择 → 浅色 No selected node |
| Groups 窗口动作 | **已完成** | Ungroup / Destroy Group；Destroy 删除组框、子组和全部成员节点 |
| 组操作 CLI | **已完成** | live `graph.group.*`；离线 `group-merge/ungroup/delete` + `apply-ops` |

---

### 3c. 适配视图（Fit）

- **结论：保留**。实现是 `imgui_node_editor.navigate_to_content()`，把全部节点/组框缩放进视口；用于全景检查和截图。
- 已加 tooltip（`node_editor.fit_tip`）；`node_editor_smoke` 覆盖调用路径。
- 若未来增加“适配当前组”，使用 `Fit Group`（已实现，选中组成员后 `navigate_to_selection`）。

### 3d. 面板布局 / 点击命中 / 卡片信息

| 事项 | 状态 | 验收 |
|---|---|---|
| DockSpace 占满菜单栏下空间 | **已完成** | 宿主 `DEFAULT_DOCK_RIGHT_FRACTION = 1.0`；右侧拆出 `DEFAULT_PANEL_DOCK_FRACTION = 0.30` 列，Scene / Resources / Node Editor 默认以标签页停靠，左侧显示 3D 视口 |
| 框选/组框命中坐标 | **已完成** | `canvas_to_screen` 只在 `ne.begin/end` 内可靠；绘制帧缓存节点/组框屏幕矩形。★ 节点编辑器内 `get_mouse_pos()` 返回画布坐标，已统一缓存为 `_mouse_screen` 后再与屏幕矩形比较；组框内部是“洞”，只有标题/边框参与命中，组内空白可正常框选 |
| 组标题位置 | **已完成** | 按官方顺序标题先画、`Group(size)` 后画；标题贴在组框上沿，不再用 `set_cursor_pos` 按窗口坐标漂到画布空白处。`node_group_actions` 断言标题矩形落在组框上沿 |
| 组图 Fit 时机 | **已完成** | `graph.fit` 延后到 `_draw_nodes()` 之后，等组框 `SetGroupSize` 写入本帧原生尺寸再 `NavigateToContent()`；新导入组不再缩成极小视图；`test_e2e_node_group_live` 覆盖 |
| 点击目标节点 / 框选误选 | **已完成** | 框选起点必须位于 `_canvas_rect` 内；工具栏/3D 视口点击不再产生陈旧起点；`node_group_actions` 覆盖“视口点击 → 画布空白点击不误选” |
| 面板缩放不拖动节点 | **已完成** | 组框位移仅在左键按住且指针在组框内时解释为拖拽；窗口 resize 不再平移成员 |
| 面板横向 resize 不缩放节点 | **已完成** | 节点编辑器 `CanvasSizeMode.center_only`；实测 docked/floating 宽度 468→761，zoom=0.9336 与节点屏幕宽度 121.1 均保持不变；GetTime 的 combo item width 显式钳制 110–220px（不再取面板可用宽度），GetTime 卡片宽度保持 79.2px |
| 实机 UI 输入注入 | **已完成** | live ops `ui.mouse` / `ui.mouse_button` / `ui.click` / `ui.drag` / `ui.wheel` / `ui.key`；在 backend `new_frame` 后注入并同步 GLFW 光标/焦点；`ui.panel` 返回 Node Editor view 诊断（`canvas_rect` / 节点/组框矩形 / `context_open` / `context_kind`）。节点编辑器诊断不再在渲染帧外调用原生 `get_selected_nodes()`（无 editor context 会崩溃），改用纯 Python 选择快照；`test_node_graph_gestures_live` 覆盖拉框、右键拖拽、右键菜单 |
| 卡片说明文字 | **已完成** | 移除卡片底部浅色 `props_text`；默认写入 `NodeInstance.description`，在 Description 展开区编辑 |
| 提供者签名 | **已完成（2026-10-29）** | 节点卡标题下灰色 `@Official` / `@Author`（`NodeTypeDef.signature`；核心/官方 pack 默认 `@Official`，运行期 pack 默认 `@Community`）；Example 菜单显示 `名称 @Provider`，社区示例从 `%APPDATA%/FlyVibingEngine/examples` 读取，不写主线 `Examples/` |
| 面板代码拆分 | **已完成** | `panel.py` 约 1000 行（原约 1860）；选择/组菜单/组窗口/IO/Find/Validate 拆为独立 mixin 模块 |

---

## 4. FlyVibing 1.0.1 Release

| 事项 | 状态 | 说明 |
|---|---|---|
| 版本号 / 品牌收口 | **已完成（1.0.1）** | `pyproject.toml` 与 `installer.iss` 版本统一 1.0.1；`AppIdentity`/窗口标题保持 FlyVibingEngine |
| Release 内容冻结 | **已完成** | core **69/69**、GUI **7/7**；节点组、示例、安装器改动已入本版 |
| 安装器 / 导出成品 | **已完成** | `Utils/Dev/Installer/dist/releases/v1.0.1/windows-x64/`；安装器 `FlyVibingEngine-Setup-1.0.1-Windows-x64.exe`（约 206 MB），内置 runtime、wheelhouse、工具链与 `Examples/` |
| Release notes / 兼容矩阵 | **已完成** | 根目录 `CHANGELOG.md`（中英）；Windows 10/11 x64、Python 3.14t、`engine-editor-mcp` 0.5.x / `flyvibing-node-editor` 0.1.x |
| 发布后回归 | **部分完成** | 已完成 staging 内置 runtime 导入、两个示例 `--dry-run`、安装版编辑器启动/打开 MI；干净机安装待执行 |

## 4.1 FlyVibing 1.0.2 Release（2026-10-31）

| 事项 | 状态 | 说明 |
|---|---|---|
| 版本号收口 | **已完成（1.0.2）** | `pyproject.toml` / `installer.iss` / 根目录 `CHANGELOG.md` 统一 1.0.2 |
| 工具链对齐 | **已完成** | `engine-editor-mcp` 0.6.0、`flyvibing-node-editor` 0.1.1、`flyvibing-extension-kit` 0.1.1；安装包内置同一组 wheel |
| Release 内容冻结 | **已完成** | core **77/77**（含 SaveData / GameRuntime input / 节点图手势）；本版含设备免停止保存、通用 File IO `SaveData`、Runtime 输入系统、右键菜单手势语义 |
| 安装器成品 | **已完成** | `Utils/Dev/Installer/dist/releases/v1.0.2/windows-x64/`：`FlyVibingEngine-Setup-1.0.2-Windows-x64.exe`（约 213 MB），`CHECKSUMS.sha256` 与 `release-manifest.json` 已生成 |
| 发布后回归 | **部分完成** | staging 内置 runtime 已能导入工具链与节点注册表（83 类型）；live 手势回归、干净机安装待执行 |

---

## 7. 稳定性修复记录

| 日期 | 问题 | 处理 |
|---|---|---|
| 2026-10-21 | 手动加载 MI-SSSEP 工程时 `TextSystem.tick` 抛 `dictionary changed size during iteration` | `SceneManager` 增加实体注册表 RLock + `entity_ids_snapshot()`；SceneSync / EntityManager / PrefabManager / EditorHost / EditorLayer / SimulationController 的写入与迭代统一走锁；`test_scene_manager` 增加并发快照回归（52 checks） |
| 2026-10-21 | `startup.bat` 在 PowerShell 下出现 `'al'`/`'hon'` 等碎片命令错误 | 文件由 LF-only 转为 CRLF；`startup.bat` 启动输出已验证干净 |
| 2026-10-27 | 物理显示器拔除、向日葵远程直连时，编辑器/PIE/导出成品窗口看似全白 | **环境呈现问题，非引擎回归**；独立 GLFW 探针前缓冲为绿色、系统截图为白色；归档 `remote_display_white_screen.md`，不改渲染/场景/导出逻辑 |
| 2026-10-29 | 安装包 staging 复制本地扩展 fixture；游戏导出与安装包误共用 `export:false` 语义 | 安装包改用 `Application/Functions/official_extensions.json` mainline allowlist；游戏导出改为场景节点按需 + `export:false` opt-out；`test_release_layout.py` / `test_export_extension_scope.py` 锁定两条策略，避免错杀官方扩展或漏掉本地 fixture |
| 2026-10-29 | 扩展无法创建/检索自己的节点并刷新 GUI（设备扩展反馈） | `ctx.graph` 增加 `owned_nodes` / `find_type` / `add_node` / `update_node` / `set_props` / `replace_props` / `remove_node` / `add_link` / `remove_link` / `request_redraw`；默认限制本扩展 owner；`NodeCanvas.revision` 驱动面板缓存失效；`test_extension_graph.py` 覆盖 |
| 2026-10-30 | 扩展自带 Example 在 `File ▸ Open Example` 不可见，作者只能复制到用户目录并自行判重/清理 | 新增 `ExtensionExamplesRegistry`：扩展 enable 时自动登记 `<extension_dir>/Examples`，disable/unload 自动移除；manifest `provider` / `.myproj.provider` 决定签名；声明 `capabilities:["examples"]` 注入 `ctx.examples.register/unregister` 支持额外只读根目录；宿主不复制、不覆盖用户示例；旧式 `.injected.json` 副本在源根注册时去重；`test_extension_examples.py` 覆盖 |
| 2026-10-31 | 图内无法在录制中途保存数据，无法用 GetData 与落盘标签互证（设备/信号处理扩展反馈） | `RecordingSession.save` 支持 `elapsed_s/pump/tag`（保存前 pump、微秒+序号唯一路径）；门面 `save_record`、节点 `SaveDeviceData`（Path/MetaPath/Samples/Duration/Written/Ok）、agent op `device.save` 共用实现；兼容旧式 `save(scope)` vendor（先 `get_data` pump）；`test_device_save.py` 覆盖 |

---

### 10.9 M0 已落地：运行时 UI pass + ESC 退出确认（2026-11-04）

**已完成**

| 内容 | 位置 | 说明 |
|---|---|---|
| 绘制指令 | `Application/Core/UI/layout.py`（`UIQuad`） | 纯数据：屏幕像素矩形 + 颜色 + 可选 RGBA 纹理 |
| 布局数学 | 同上（`content_box` / `resolve_rect` / `rect_hit`） | 参考分辨率 1920×1080 + `fit_height`（超宽屏居中留边）+ 9 宫格锚点/枢轴 |
| 主题 token | `Application/Core/UI/theme.py` | 颜色/字号/间距的默认值（`@color.text` 引用式），后续接 `ui_theme.json` |
| 渲染 pass | `Core/Renderer/OpenGL/OpenGLUI.py` + `Renderer.set_ui_quads` | 关深度/开 alpha/关切面；按 `key` 缓存文本纹理；**永远画在场景与 overlay 之上** |
| 运行时 UI 层 | `Application/Runtime/RuntimeUILayer.py` | 模态状态机 + 矩形命中 + 内置退出确认对话框；**模态时消费键鼠**（节点图收不到） |
| ESC 策略 | 同上 + `EditorLayer`（关窗按钮）+ `RuntimeWindow`（overlay 强制捕获） | ESC / 点 X → 弹确认；Yes → `RuntimeNodeLayer.request_stop()`（与 `ExitGame` 同链）；No/ESC → 留下 |
| 文案 | `pie.exit.title/yes/no/hint`（en+zh） | 编辑器侧 `t()` 注入；成品默认英文 |
| 测试 | `Test/Application/Core/test_runtime_ui.py`（23 checks） | 布局数学 / 命中 / 打开关闭 / Yes 停止 / 遮罩空白不触发 / 模态吞键 |

**实机验证（2026-11-04）**

- 3D 窗口化 PIE：ESC → 对话框（`Test/_runs/_overlay_probe/pie_exit_dialog.png`）；
  `No` → `sim.state=Running`；再次 ESC → `Yes` → `sim.state=Stopped`。
- Overlay PIE：ESC → 对话框；`overlay_probe --modal` 显示整窗捕获
  （`WS_EX_TRANSPARENT` 关闭，`WindowFromPoint` = `Game (PIE)`）；点 `Yes` → `Stopped`。

**未做（后续）**

- `UISelect`（segmented/dropdown/stepper 三皮肤）、`UISlider`、`UIToggle`、`UIProgress`、`UIScrollView`
- 场景驱动的 UI 实体 → **已在 §10.10 完成**（`UICanvas + UIPanel/UILabel/UIButton` + `Examples/UIShowcase`）
- 圆角/九宫格/图标、主题文件加载、文本图集、焦点键盘导航、IME

### 10.10 M1 已落地：场景驱动 UI 组件 + `Examples/UIShowcase`（2026-11-04）

> 协议正文（字段表/布局/命中/动作/线程/穿透/验收）：`Doc/Dev/runtime_ui_protocol.md`。
> 本节只记"做了什么 / 验证到什么程度 / 还差什么"。

**组件（`Application/Core/Scene/UIComponents.py`）**

| 组件 | 作用 | 关键字段 |
|---|---|---|
| `UICanvas` | 屏幕空间根 | `scale_mode`（fit_height/fit_width/**contain**/stretch）、参考分辨率、`sort_order` |
| `UIRect` | 布局 | `anchor`/`pivot`（9 宫格）、`pos`、`width/height`（0 = 撑满父级）、`visible`、`order` |
| `UIPanel` | 面板/浮窗/对话框 | 底色/描边（token）、`scrim_color`（整屏遮罩）、`modal`、`role` |
| `UILabel` | 不可编辑文字 | `text`/`size`/`color`/`align`/`bold` |
| `UIButton` | 唯一产生点击的元素 | `text`/`variant`（primary/secondary/danger/ghost）/`action`/`enabled` |

- 全部是 `DataclassContract`：随 `.scene` 读写，无额外工厂；`ComponentRegistry.ensure_defaults` 注册，
  Inspector 通用检视 + 受控枚举（anchor/pivot/scale_mode/align/variant）自动可用。
- `PIE` 模板白名单、`PrefabManager` 组件映射、`i18n` 组件显示名（`comp.ui_*`）已同步。

**编译器与运行时**

| 内容 | 位置 |
|---|---|
| 元素 → quad + 命中矩形（纯数据，可离线单测） | `Application/Core/UI/tree.py`（`build_ui` / `captures`） |
| 场景 → 元素快照（只在逻辑线程） | `Application/Core/UI/scene.py`（`collect_elements` / `find_by_role`） |
| 场景 UI + 内置兜底 + ESC + 动作派发 | `Application/Runtime/RuntimeUILayer.py` |
| 编辑期预览（不 PIE 也能看到 UI） | `Application/Editor/EditorLayer.py`（`_collect_ui_elements` / `_render_ui_preview`） |
| overlay 穿透联动（按钮上 = 捕获） | `RuntimeWindow._cursor_over_ui` + `RuntimeUILayer.captures_at` |
| 新增缩放模式 `contain`（窄视口不裁切） | `Core/UI/layout.content_box` |
---
**内置对话框改为同一编译器**：`RuntimeUILayer._builtin_elements()` 生成 `UIElement`（负 eid），
与场景 UI 共用 `build_ui` —— 只有一份布局/绘制/命中实现；`build_quads()` 行为与 M0 完全兼容（12 quad / `_rects` yes/no）。

**`Examples/UIShowcase`（四重身份）**

- 22 个 UI 实体：画布 + 顶部栏（2 标签）+ 控制面板（3 标签 + 5 按钮：4 变体 + disabled）+
  详情浮窗（2 标签 + Close）+ 退出确认（`role=exit_confirm`、modal、遮罩、默认隐藏、Stay/Exit）。
- 生成器 `Examples/tools/build_ui_showcase.py`（可重复执行，场景/工程一起产出）。
- 守门：`Test/Application/Core/test_ui_showcase.py`（44 checks）+ `test_ui_tree.py`（42 checks）。

**实机验证（2026-11-04，全新实例 · 3D + Overlay）**

- 编辑器预览：打开工程即看到 TopBar / Controls / 5 个按钮变体 / DetailPanel
  （`Test/_runs/_overlay_probe/editor_ui_preview2.png`、`pie_showcase_hud5.png`）。
- 3D PIE（1280×720）：HUD 布局正确 → ESC 打开**场景对话框**（整屏遮罩 + 模态，
  `pie_showcase_dialog.png`）→ `Stay` 留下（`sim.state=Running`）→ `Secondary` 切换详情浮窗
  （`pie_showcase_toggle_off.png`）→ ESC → `Exit` → `sim.state=Stopped`。
- Overlay PIE（1920×1080 无边框全屏）：`overlay_probe --content 340,560 --blank 60,1020`
  **10/10**（按钮上捕获 / 空白穿透，证明 NDC→framebuffer 换算的 UI 命中共存于 GPU pick 之前）；
  ESC 后 `overlay_probe --modal` **8/8**（整窗捕获，`pie_overlay_scene_dialog.png`）。

**联调中发现并修掉的 4 个坑（都已回归覆盖）**

1. PIE 的 Runtime `SceneManager` 只登记 MeshRenderer 实体 → UI 实体不在枚举表里 → 补
   `_sync_scene_to_runtime` 的 UI 登记（**含父链**，否则子元素全部掉到画布根）。
2. `_anchor_offset` 把 `left/right` 当成"左上/右上" → `anchor=right` 的元素跑到屏幕顶部；
   已改为"左边中/右边中"（`test_ui_tree` 两个用例锁定）。
3. `RuntimeUILayer._text_image` 丢了 `resolve_font` import → 渲染线程 NameError；
   同时给 `OnRender` 加整体兜底（UI 出错只丢这一帧的 UI，不打死渲染循环）。
4. 新增 `contain` 缩放模式：编辑器/非 16:9 窗口下 `fit_height` 会把右侧内容裁掉。

**未做（M1 之后）**

- `UISelect` / `UISlider` / `UIToggle` / `UIProgress` / `UIScrollView`（裁剪栈）→ 前三项已在 §10.11 完成
- 主题文件 `ui_theme.json` 加载 + 多主题 + 热重载（token 仍在代码）
- 文本图集/自动折行/圆角/九宫格/图标；焦点链与键盘导航
- 场景 UI 文本走字符串表（现在字面量）；世界空间 UI


### 10.11 M2 已落地：设置控件 + UI 节点（2026-11-05）

> 协议：`Doc/Dev/runtime_ui_protocol.md`（§2 组件、§4 命中、§5.1 事件→节点）。

**控件（同一套编译器，`Core/UI/controls.py`）**

| 组件 | 交互 | 关键实现 |
|---|---|---|
| `UIToggle` | 点击任意处翻转 | 轨道（开=主色）+ 方块旋钮；hover 变色 |
| `UISlider` | 按下即跳 / 拖拽跟手 / 松开提交 | 轨道 → 数值映射 + `step` 吸附 + 数值回显 |
| `UISelect(segmented)` | 点某一段直接选中 | 逐段命中矩形（index） |
| `UISelect(stepper)` | `−` / `+` 步进（端点钳制） | 两个命中矩形（index=±1） |
| `UISelect(dropdown)` | 点开→选一项 / 点空白关闭 | 弹层画在所有元素之后（命中排最后）；靠近底边**向上翻**；不透明底 |

- 控件值存 `RuntimeUILayer._values`（运行期，不写回场景）；`read_value()` 供节点读。
- 命中种类扩为 `button/toggle/slider/select/step/dropdown`（`UIHitRect.kind`）。

**节点（`Core/NodeGraph/node_types/ui.py` + `evaluators/ui.py` + `widgets/ui.py`）**

| 节点 | 语义 | 备注 |
|---|---|---|
| `SetUIVisible` | 运行期显隐任意 UI 实体（子树跟随） | `Entity` 连线优先，否则 `props.target` 名字 |
| `OnUIClick` | 每次 UI 交互触发一次（释放时） | **必须归 Event 分类**（`trigger` 只遍历 Event）；按 action/name 过滤 |
| `GetUIValue` | 读开关(0/1)/滑条/选择下标 | 纯数据节点 |

- 菜单新分组 `UI`（Set UI Visible / On UI Click / Get UI Value）+ i18n `node.*` / `menu.node_group.ui`。
- `RuntimeNodeLayer` 每帧取走 `RuntimeUILayer.drain_events()` → `trigger("OnUIClick")`；
  事件记录是**对象**（`.kind`），与 `RuntimeInputFrame` 一致。

**示例与守卫**

- `Examples/UIShowcase`：新增 `SettingsPanel`（Sound/Volume/Quality/Resolution/Theme = 三控件 + 三皮肤）
  与 `NodeHint` 标签 + 两条分支的图（`OnGameStart` 隐藏、`OnUIClick(show:DetailPanel)` 显示）。
- `Test/Application/Core/test_ui_controls.py`（55 checks）：控件数学 / 图层交互 / 值读取 / 节点求值 /
  「点击 → `OnUIClick` → `SetUIVisible` → `SetUIText`」全链（真示例场景）。
- `test_ui_showcase.py` 55 checks（新增控件齐全 + 图断言）、`test_ui_tree.py` 44 checks。

**实机验证（2026-11-05，1280×720 PIE）**

- HUD/设置面板布局正确；开关翻转、分段选中、步进 +1、下拉展开并选中（`ui2_*.png`、`ui4_*.png`）。
- 启动时 `NodeHint` 被图隐藏；点 `Primary` 后出现（`ui7_node_show.png`）—— 证明事件→节点→显隐全链。
- ESC 打开场景对话框（`ui7_dialog.png`），点 `Exit` → `sim.state=Stopped`。

**联调中发现并修掉的问题（都已回归覆盖）**

1. `slider_range` 用 `x or default` → `max_value=0` 被当成缺省吞掉（0.0 合法值）。
2. `OnUIClick` 若归 "UI" 分类，`GraphEvaluator.trigger` 根本不遍历 → 必须 Event 分类。
3. UI 事件最初用 dict，而求值器按 `getattr(event,"kind")` 读 → 永远 `_blocked`；改对象记录。
4. 按钮点击最初不 `_emit`（只跑动作）→ `OnUIClick` 收不到按钮。
5. 名字解析只看 UI 快照 → `OnGameStart` 早于第一帧快照时找不到目标；回退查场景实体表。
6. 下拉弹层越界 + 半透明透字 → 向上翻 + 不透明底；弹层宽度改为控件区域（不含左侧标签）。

**未做（后续）**

- ~~`SetUIText`（标签动态文本）~~ → **2026-11-05 已落地**：`RuntimeUILayer.set_text/get_text` +
  `build_ui(texts=...)` + `SetUIText` 节点（`Text` 引脚优先、空串清除覆盖回落 `UILabel.text`）；
  示例图改为 `OnUIClick → SetUIVisible → SetUIText(DetailTitle, "Trial 1 / 12")`。
- **明确暂缓（用户决策 2026-11-05）**：`UIScrollView`（裁剪栈 + 滚动）与 `ui_theme.json` 主题加载 ——
  先把实验链路（动态文本 / 参数化）补完，再回头做 UI 表现层；`UIProgress` 同步排队。
- 焦点链与键盘导航、hover 动画、拖拽排序
- 文本图集、圆角

---

### 10.13 S1 已落地：shader 注解 + 参数化材质 + `time` 注入（2026-11-06）

**做了什么**

1. **`Application/Resource/UniformSpec.py`** —— `UniformSpec`（kind / label / group / range / step /
   unit / default / choices / owner / editable / doc）+ `parse_annotation()` + `build_spec()` +
   `build_default_uniforms()`。`build_default_uniforms` 成为**默认值唯一实现**。
2. **解析器**：`parse_shader_files` 返回值 5 → 6 元组，多一张 spec 表；注解取位支持「声明上一行」
   与「同行 `;` 之后」；无注解 → 按 GLSL 类型推断，行为与 2026-11 之前逐字段一致。
3. **三个内置 shader 全部注解**：`uColor`（color4）/ `uShininess`（1–256，默认 32）/
   `ks`·`kd`·`ka`（范围下限 > 0，避开 0 哨兵）/ `uSpecularModel`（enum Phong/Blinn）/
   `freq`（Hz 1–60）/ `phase_shift`（rad 0–2π）/ `time`（`owner=runtime`）/ 矩阵（`owner=engine`）。
4. **`time` 每帧注入** —— `OpenGLEntities._inject_runtime` + `_elapsed_seconds`；
   `runtime_uniforms` 在注册 program 时从 spec 收集。`time` 不进材质、GUI 只读、
   逐实体上传二次拦截。**SSVEP 方块从「静态黑」变成真的闪**。
5. **面板** —— `ScenePanel._draw_material_uniforms` 按 spec 分组渲染（color4 → 色盘 + 预设；
   float/int → 带范围滑杆；enum → 下拉；readonly/owner≠content → 灰显 + 原因），
   已改标记 + 单参数/整组复位；共享/内置材质提示。`_draw_color_picker` 与
   `if shader_name == 'Basic'` 分支删除。
6. **控制器** —— `get_entity_material_info` 增 `uniform_specs / shader_ref / is_builtin /
   shared_count`；新增 `count_material_users` / `reset_material_uniform(s)` /
   `LoadMaterialFromFile`（统一入口）。
7. **引用唯一性** —— `.mat` 增 `shader_ref` 与 `texture_refs`；`ResourceManager` 增
   `ShaderRef/ResolveShaderRef`、`TextureRef/ResolveTextureRef`，与既有
   `MaterialRef/ResolveMaterialRef` 同一解析顺序（builtin 精确 → 路径精确 → 文件名唯一）。
   `.mat` 里的 `shader_id` / `texture_ids` 降级为兼容回退。

**验证**

- `Test/Application/Core/test_uniform_schema.py` **50/50**（新增，已登记 test map）。
- `--tier core` **96/96**（修掉 `test_test_map` / `test_print_inventory` 两处待刷新产物）。
- GL 探针（`Test/_runs/ssvep_time_probe.py`）：10 Hz、相位 0，t=0 黑 / 0.025 s 白 / 0.075 s 黑 /
  0.125 s 白 —— `time` 注入 + 相位数学正确。
- 编辑器实拍（`Test/_runs/schema_panel4.png`）：`row` 实体切到 SSVEP 后，面板出现
  `Stimulus` 组：`Frequency 10.000 Hz`、`Phase 0.000 rad`、`Time: —（engine-driven）`；
  视口方块在连续两张截图里由白变黑 —— 即运行期闪烁。

**修掉的问题**

1. 材质面板两条渲染路径同时在画（注解路径 + 旧通用列表）→ 每个参数画两遍：旧路径现在只在
   shader 拿不到 spec 时执行。
2. `.mat` 的 `shader_id` 跨会话错位（SSVEP 材质绑到 Lighting）→ 改按 `shader_ref` 解析。
3. `.mat` 的 `texture_ids` 同理 → 改按 `texture_refs`。
4. `ResourceManager` 硬编码 `uShininess=32` 与 shader 注释「→ 默认 32」两份真相 → 只留注解。

**未做（S2+，按原计划顺序）**

- `.mat` 稀疏存储（只存改过的键）+ 旧文件 0 归一 → 哨兵约定退役、改 shader 默认值老材质自动跟随。
- 节点图侧：`SetComponent/GetComponent` 按 spec 生成参数引脚 + 通用 `Get/SetMaterialParam`
  （现在节点图里仍只有 `MaterialID`，没有逐参数读写）。
- `schema.list` / `schema.get` 只读 op + `test_schema_coverage` 守卫（把“agent 工具缺口”变 CI 红灯）。
- prefab 组件级 `__version` 与未知字段告警（本次只动了 `.mat` 引用层）。

### 10.14 面板 UI 的文档化：控件目录 + 配方（2026-11-08 已落地）

**问题**：扩展面板的入口只有 `ctx.ui.register_window(name, draw_fn)`，`draw_fn` 里就是原生
`imgui.*`。此前 `extdev/ui_development.md` 只给了最小面板 / 窗口契约 / 坑表，**没有控件目录** ——
社区开发者（以及内部新面板）要自己会 ImGui：查上游英文文档、自己发现 `selectable` 返回 tuple、
自己踩 `##` 作用域与 `begin/end` 配对。仓库实测：**130 个**不同 imgui 函数、**1833 处**调用
（`VirtualDevice/extension.py` 690 行，另一个设备类扩展 2795 行，全是手写）。

**为什么可以自动化**：`imgui_bundle` 每个函数 `__doc__` 首行就是完整 Python 签名
（含类型/默认值），枚举成员也在运行时可取。所以「按用途归类」的成本不在抄签名，
而在**一张分组表**。

**落地**（`Utils/Dev/imgui_docgen.py` → 工具仓 `docs_content/dev/imgui_api.md`）：

| 层 | 内容 |
|---|---|
| 主体 | 16 个用途分组、143 个接口（文本/按钮/输入/布局/容器/表格/弹窗/交互状态/禁用/拖放/样式/原始输入/窗口/宿主侧禁止），每条 = 签名 + 用途 + 我们的约定 |
| flag 速查 | 9 个枚举（`TableFlags_` / `WindowFlags_` / `InputTextFlags_` / `TreeNodeFlags_` / `SelectableFlags_` / `ComboFlags_` / `HoveredFlags_` / `Col_` / `StyleVar_`），**值在生成时读取**，不会和库版本漂移 |
| 附录 | 未归类的 230 个函数 + 51 个枚举 + 95 个类型，只给签名（保证「搜得到」，不假装推荐） |
| 配方 | `extdev/ui_recipes.md` 9 个可复制片段：参数行 / 设置持久化 / 表格 / 日志跟随 / 波形 / 确认框 / 禁用原因 / 线程队列 / 无头自测 |

**守卫** `Test/Application/Editor/test_imgui_api_doc.py`（12 checks）：

1. 产物新鲜（磁盘 == 现渲染；升级 `imgui_bundle` 会红）；
2. 分组名真实存在且不重复（拼错/被删会红）；
3. **引擎里用到的每个函数都被归类**（新增控件用法不补文档 → 红）；
4. CLI 可寻址（`doc show dev/imgui_api#8` == 表格、`doc search` 命中）。

**实测记录**：`from imgui_bundle.imgui import ImVec2 / TableFlags_` 会 `ImportError`
（该模块不支持 from-import）；已在文档 §1 与配方里写明正确写法。

**未做（后续）**

- `ui_kit` 薄封装（`setting_row` / `table` / `log_view` / `confirm`），让 80% 面板不碰 raw imgui；
  现在先靠配方覆盖。
- 控件截图/效果图（表格里放图片，CLI 取不到，需要另建资产目录）。
- 分组表的人工收编流程：新增函数会落入附录，暂靠「未归类」守卫提醒，没有自动建议分组。

### 10.15 测试选测（affected）失效复查：入口有洞 + 规范没装（2026-11-08 已修）

**现象**：每次改完都跑 `--tier core`（98 个测试 / 4 分钟），基于测试节点图的
`--affected` / `--changed` 明明存在却没人用 —— 「改哪跑哪」的框架事实上退化成全量。

**检查结论**（不是框架丢了，是入口和规范的问题）：

| 问题 | 实测 |
|---|---|
| 规范只写在 CLI 文档 | 「内层循环用 `--affected`」只出现在工具仓 `docs_content/dev/test_protocol.md` §2；引擎侧 `Doc/Dev/test_protocol.md` 是 21 行 stub，`test_runner.py` 的用法段只列 `--tier`；`test_map_todo.md` 的 Phase 4 还把 `--affected` 标成未做 |
| 改测试文件选不到自己 | `--affected Test/.../test_port_ledger.py` → `no related tests`（covers 只描述「源码 → 测试」的边） |
| 未跟踪目录不展开 | `git status` 的 `?? dir/` 整目录形式匹配不到任何模块 |
| affected 会拉进 manual/live | 默认 `tier=all`：候选里出现 `test_live_ui`（manual，等 ESC）与 `test_e2e_*`（live，会起编辑器）——与档位表「不进默认批次」矛盾 |
| 文档改动被当成错误 | `--changed` 只命中文档 → 0 tests → 退出码 2（假失败） |

**修复**（`Utils/Dev/test_runner.py`）：

1. 测试文件 / `scenarios/*.py` 自身改动 → 直接选中它自己（`self:test` / `self:scenario`）；
2. `_changed_paths` 展开 `?? dir/`（仅 `Application/ Test/ Utils/ Example` 源码根，产物目录不展开）；
3. `--affected/--changed` 默认跳过 `manual`/`live`（显式 `--tier live|all` 仍可）；
4. 无匹配语义分开：显式 `--affected` 路径错 = 退出 2；`--changed` 只有文档改动 = 0 tests、退出 0；
5. 选中比例 > 50% 时提示「工作区积压的未提交改动会累加」；
6. 规范装回入口：模块 docstring + `--help` epilog + 引擎侧 `Doc/Dev/test_protocol.md`「默认入口」段。

**验证**：`--affected Application/Editor/Services/PortLedger.py` → 1 个测试；`StartupOptions.py` → 2 个；
`Utils/Dev/test_runner.py` → 1 个（新守卫 `test_test_runner_selection`，13 checks）。
新增节点 `core.test_runner_selection`，`test_map.py check` 104 nodes。

**副产品（重要）**：`--changed` 把 heavy 档的 `test_material_cycle_stress` 拉进来说了；
`shift` 场景（引擎中途新增内置材质）在**干净 HEAD worktree 上同样失败**（`bindFail=4`，
`a1,a2,a3,s2_a1,s2_a2` 绑定丢失）—— 说明这是 1.1.0 起就存在的回归，而 `--tier core` 不含 heavy，
所以一直没被门禁看见。已确认为**既存缺陷**，待单独定位（与 2026-10-15 的材质 id 重映射修复相关）。

**仍未做**：

- 11 个 core 节点 `covers` 为空（boundary / hygiene 类）→ 编辑其目标区域时选不到；
- `Application.Core.NodeGraph` 被 29 个节点当**整包**覆盖（粗粒度）：按当前精确匹配，
  改 `NodeGraph/canvas.py` 只命中显式写了该模块的 9 个；改成前缀匹配又会一次拉 30+ —— 需要按模块收敛地图；
- `test_map.py check` 在 CI 中的接入（Phase 4 原计划，仍暂缓）。

### 10.16 扩展「内置」定义修正 + 示例可见性（2026-11-10）

**起因**：社区范式作者反馈「示例注入不到引擎」。首次定位发现扩展默认停用（示例根不登记），
于是把激活策略改成「在 `Application/Functions` 里 = 内置 = 恒激活」。随后修正口径：
**「在 Functions 里」≠「内置」** —— 整个 `Application/Functions` 在 `.gitignore` 里，
只有放行行 `!Application/Functions/<Dir>/` 覆盖的目录才随仓库/安装包分发；
本地/社区夹具（开发副本、社区插件）也常驻该目录，把它们的扩展锁成「不可停用、标成内置」是错的。

**现在的口径**（唯一实现 `ExtensionManager.scope_of()`）：

| scope | 判定 | 激活 |
|---|---|---|
| `builtin` | 位于 Functions **且** ∈ `official_extensions.json`（与 `.gitignore` 白名单互为镜像） | 恒激活、不可停用（`FVE_EXTENSIONS_BUNDLED=off` 安全模式） |
| `local` | 位于 Functions 但不在 allowlist | opt-in（设置页/`extension.enable`） |
| `user` | `%APPDATA%/FlyVibingEngine/extensions` | opt-in |

**同时补上的可见性**：`File ▸ Open Example` 对「已安装、带 `Examples/`、但未启用」的扩展
显示灰字 `「<扩展> — N 个示例（扩展未启用）」` 并给一键启用项 —— 这是作者真正需要的诊断面
（他不需要知道 registry 机制，只需要知道"东西在，点一下就行"）。设置页每行显示 scope 三态。

**守卫**：`test_extension_builtin_scope`（allowlist ↔ .gitignore 互为镜像、指向真实 manifest、
`scope_of` 三态、非白名单一律 local）；`test_extension_activation` 增「builtin 必须来自 allowlist」；
`test_live_command_server` 的 op 注销用例改用用户目录扩展（内置已不可停用）。

**踩到的坑（已修）**：`ExtensionManager` 在早期实现里，扫描时会**清理状态文件中的 bundled 条目**
（"恒激活所以不需要状态"）。当判定口径从「在 Functions 里」收窄到 allowlist 后，这段清理
把本地夹具的启用状态也删掉了 —— 属于"策略变更 + 自动清理"叠加的隐蔽副作用。
教训：自动清理类操作必须绑定**稳定的身份判据**，不能用会随策略变化而变化的判据。

---

---

### 11.1 P0-A 场景字典无锁竞态 → 编辑器直接退出 —— **已完成（1.1.0）**

**修复摘要**（详见 `CHANGELOG.md` 1.1.0）：`Scene` 新增 `_entities_lock` + `entities_snapshot()` /
`entities_items_snapshot()` / **`replace_entities()`（整表原子替换）** / `clear_entities()`；
自定义 `__deepcopy__`（锁内快照 + 离线构造 + 新建 RLock）。两个写方（`_ensure_default_scene` /
`_sync_ecs_to_scene`）都改成"旁边建新表 → 一次原子替换"。

**关于 Python 3.14 官方特性（实测 `Utils/Dev/py_dict_concurrency_probe.py`）**：
free-threading 让 `dict.copy()` / `list(d)` 成为**锁下原子快照**（20000 次零不一致），
但**没有任何内置类型**能让"边迭代边被改"变安全 —— `copy.deepcopy` 内部仍是 Python 层迭代
（首次即抛）、`MappingProxyType` 是视图不是快照。所以：快照官方给了，"谁什么时候写"必须我们自己管。

| 项 | 内容 |
|---|---|
| 现象 | `RuntimeError: dictionary changed size during iteration` 抛在 `_render_loop` 里 → 编辑器 `exit code 1`，无对话框 |
| 触发点 1 | `SimulationController._try_consume_start` → `copy.deepcopy(editor_scene)`（`SimulationController.py:431`）|
| 触发点 2 | `graph.import` / `replace_from` 替换画布，渲染线程正在 `_draw_nodes` 遍历 |
| 写者 A（渲染线程，**每帧**）| `NodeEditorPanel.draw()` → `_ensure_default_scene()`（`panel.py:608`）→ `scene.entities.clear()` + 逐条 `add_entity` |
| 写者 B（主线程）| `SimulationController._sync_ecs_to_scene()`（`:157`）→ 同样 `clear()` + `add_entity` |
| 复现率排序 | ① 场景实体多 + 点 Play（16 实体时几乎必崩）② `graph.import` ③ 批量 `entity.add/delete` ④ `extension.enable`（rehydrate）⑤ 1–5 实体时几乎不撞 |
| **实际修复** | 原子替换（原方案 D）+ 锁（原方案 B 的轻量版，只保护单条增删）+ 安全 `__deepcopy__`。原方案 A（脏标记）未做 —— 原子替换已足够，脏标记留作后续性能优化（§11.5） |
| 验收 | ✅ `test_scene_concurrency.py` 20/20（含"旧写法确实会崩"对照）✅ 活体 14 轮 Play/Stop + 反复 open 零崩溃（修复前 7 个示例中途崩 3 次）|

### 11.2 P0-B 脉冲调度 —— **责任移交 SPD 扩展（2026-11-10 主线裁定）**

**裁定结果**：绝对时刻调度归 **SPD 扩展**（只有它掌握自己的 I/O 线程/端口/载荷规则；
放到主线等于把设备语义搬回核心，与解耦方向相反）。主线只负责"图里的开始/停止表达"
与"验收工具与回归门槛"。

**已发出**：`Application/Functions/SerialParallelDevice/Doc/REPLY_TO_MAINLINE_2026-11-10.md`
**§〇之二 主线第二批回执** —— 含实测数据、根因、责任划分、新工作项（`StartPulseTrain` /
`StopPulseTrain` 节点而非"更准的计时器节点"）、四条契约要点、四条验收门槛。

| 项 | 内容 |
|---|---|
| 实测 | 20 Hz：间隔 p50 **50.0000 ms**、\|偏差\| p99 1.0 ms（已达标）；40 Hz：mean 24.97 ms 但**单次间隔 16–35 ms**，\|偏差\| p50 5 ms |
| 根因 | 脉冲由 `TimeTrigger` 在**图求值帧**触发，而图只在逻辑 tick 的奇数帧跑（≈8.3 ms 一格）→ 25 ms 无法整除，只能落 16.7/25/33.3 |
| 关键结论 | **与帧率无关**：掉到 34 fps 时 40 Hz 平均值仍是 24.94 ms，只是抖动扩大到 ±10 ms。所以"优化渲染"不能修这条 |
| 为什么不是"更准的计时器节点" | 只要节点仍在图求值帧里被拉取，8.3 ms 天花板就还在。必须"图声明意图、I/O 线程负责时刻" |
| 主线待做（本轮未做） | ① 图侧"何时开始/停止一串脉冲"的表达（现有 `OnGameStart`/`SetTimer`/`VarSet` 已够，等 SPD 节点落地后写范式文档）② `_PARADIGM_BASE.md` 里写明现实上限 |
| 验收（主线复验口径） | 40 Hz 连发 60 s \|偏差\| p99 < 1 ms 且无漏发；20 Hz 不得回退；34 fps 下重跑不恶化；`OnGameStop` 后 200 ms 内零 TX/PX |

---

### 11.8 P0-G 导出成品缺扩展节点时**静默 no-op**（数据采集扩展的成品全不可用）—— **已修（2026-11-11）**

> 详细分析、四道闸门盘点与修复设计：**`export_distribution_protocol.md`**。

| 项 | 内容 |
|---|---|
| 现象 | mi-sssep 发现 + 本地采集夹具提报：采集节点在 PIE 正常，**导出成品里永不执行**，但画面/时间轴全部正常（`output/` 落盘为空）|
| 为什么静默 | `NodeCanvas.from_dict` 对未注册类型**保留节点但不求值**；硬拦截只在 PIE 预检与 `--dry-run`，窗口模式 `run()` **不跑静态校验** |
| 真因（不是版权） | `NodePackRegistry.discover_builtin()` 只扫 `**/node_pack.py`；`<fixture>`/`SignalProcess` 走 `ctx.nodes.register_pack` **运行时注册** → 未启用时导出器连目录都找不到（`unresolved`）|
| 第二道杀手 | `Functions/<fixture>/extension.json` 的 `export:false` 一票否决 —— 即使解析到目录也整包剔除 |
| 两条路都失败 | 启用 → 被 `export:false` 剔除；未启用 → `unresolved`。**警告文案不同，结果一样坏** |
| 修复方向 | ① 清单新增 `nodes{module,factory,dir,types}` 声明（修发现）；② `export`（再分发）与 `deploy:"local"`（本机部署）拆开；③ 导出改为离线解析（不依赖运行时 registry）；④ 缺扩展时**显式降级**（日志/标题标记）而非静默 |
| 不动 | G1 品牌探针、G2 安装包 allowlist、`.gitignore` 白名单 —— 三者与本文无关 |
| 验收 | 夹具扩展本机导出的成品能采集；`package_release` 仍不含夹具；扩展开/关导出结果一致；缺扩展有显式警告 |
| 关联 | `thread_ownership_plan.md §4`（同一根因：声明式 vs 运行时）；REPLY_TO_MAINLINE 待发 §〇之四 |

**落地（同日）** —— 实现细节与验收数据见 `export_distribution_protocol.md §11`：

- A 清单声明：`NodePackRegistry.extension_dirs_for_types` 改为**清单优先 + 离线**
  （`manifest_node_index` 只读 JSON，不导入模块）；
- A″ **只做 A 不够**（实测才发现）：目录进包了，成品里却没人**注册**这些节点 ——
  成品没有扩展管理器，`NodeGraph/__init__` 只扫 `**/node_pack.py`。新增
  `NodePackRegistry.load_declared_packs()`，由 `PlayerBootstrap.prepare_offline()`
  在**场景加载前**调用；编辑器路径不变（启用状态仍决定节点可见性）；
- B 双轴：`export:false` + `deploy:"local"` → 目录进产物，清单记
  `local_only` / `redistributable:false`；
- B′ **实现期新缺陷**: `_export_excluded_paths` 会拿 `export:false` 再否决一次，
  把 B 静默吃掉（清单说 local_only、目录却不在产物里）—— 已改为"许可决策只有一个裁判"；
- D 显式降级：`PlayerBootstrap._report_missing_node_types` 启动横幅 + 类型清单 +
  模块级 `_MISSING_NODE_TYPES`；顺带把 `✗`/`⚠` 换成 ASCII（GBK 控制台会把校验
  错误列表噎死）；
- 守卫 `Test/Application/Editor/test_export_manifest_nodes.py`（37 项）；`--tier core` 108/108。

**实机验收（同日）**：两个 Block 示例从编辑器导出后，成品 `--dry-run` PASSED，
8 s 运行均 199 fps，`ext.<fixture>.SaveData` 真落盘
（11232×65 / 15120×65 float32）。详见 `export_distribution_protocol.md §11.5`。

**遗留**：① 用户目录扩展（`%APPDATA%/**/extensions`）仍被
"outside `Application/Functions`"拒绝，单独立项；② 仓库内示例场景 `pin_ids` 陈旧，
`--dry-run` 会对 repo 副本报 `missing_pin`（PIE/成品不受影响，导出会自愈）。
