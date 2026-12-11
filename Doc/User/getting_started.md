# FlyVibingEngine 用户入门与核心概念

> 目标读者：**实验设计者与编辑器用户**（无需修改引擎源码）。
> 如需用 AI Agent / CLI 实时操控编辑器，请配合阅读 [`Doc/User/editor_mcp_guide.md`](editor_mcp_guide.md)。
> 如需编写自定义扩展（设备、算法、面板或节点包），请阅读 [`Doc/ExtDev/README.md`](../ExtDev/README.md)。

---

## 1. 定位与三种运行形态

FlyVibingEngine 是面向实验范式的可视化编辑器与节点图引擎，同一份工程在三个形态下共享相同的场景与节点图语义：

| 形态 | 启动方式 | 用途 | 是否保存改动 |
|---|---|---|---|
| **编辑器（Editor）** | 安装版快捷方式 / 源码根目录 `startup.bat` | 搭建模板场景、连接节点图、配置设备别名与参数 | 手动保存进 `.myproj` / `.scene` |
| **编辑器内运行（PIE）** | 点击工具栏 Play 或 CLI `sim.play` | 在独立运行时副本中实时试跑、截图、按 Esc 测试退出 | **不修改编辑器原场景** |
| **独立成品（Export）** | **File ▸ Export** 生成文件夹，双击 `run_game.cmd`（或用 `Utils/User/player.bat` 运行 `.myproj`） | 自包含 Python 运行时与离线 wheelhouse，目标实验机**免配环境双击即跑** | 运行数据写入 `output/` |

---

## 2. 新手必知的四个核心概念

1. **编辑器里的实体是“模板”，运行期靠 `EntitySpawn` 生成**
   - 场景中的静态实体默认作为模板存在；实验运行时（PIE 或独立成品），应在 `OnGameStart` 后用 `EntitySpawn` 实例化模板，再由 `EntityGet` 获取实例进行显隐切换（如 `EntitySetRenderVisible`）、变换或媒体播放。
2. **2D 场景的屏幕平面是 `XZ`**
   - 2D 模式下，**X 为水平方向、Z 为垂直方向、Y 为深度**。编辑器 Inspector / 实时 `entity.transform` op 与 `.scene` 内部存储的坐标系约定不同，不要手改错轴。
3. **运行输出默认落在 `output/`，切勿写死盘符路径**
   - 实验数据默认落盘在相对路径 `output/`；跨根引用请使用路径宏（`<OutputRoot>`、`<ProjectRoot>`、`<GameRoot>`、`<EngineRoot>`）。不要把 `C:\...` 等本机绝对路径写进节点参数（换实验机运行会断开，导出时也会触发可移植性告警）。
4. **设备与端口用逻辑名 `@alias` 解耦**
   - 串口/并口或脑电设备不要在场景与节点图里写死 `COM3` 或具体硬件端口；先在扩展面板完成当前端口到逻辑名（如 `@mydevice`）的绑定，场景中统一引用 `@alias`。

---

## 3. 设计工程 vs 独立成品目录

- **设计工程（可进 Git、体积极小）**：包含 `<Project>.myproj`、`scenes/*.scene`、以及 `Assets/` 等工程资产。换电脑只需重新打开或重新导出。
- **独立成品（File ▸ Export，默认勾选玩家/运行时层）**：包含工程场景与资源、精简引擎代码、内置 Python 运行时与依赖，以及双击即可启动被试运行的 `run_game.cmd`；实验产出落盘到同目录下的 `output/`。
- **无编辑器命令行运行工程（源码环境）**：
  ```powershell
  Utils\User\player.bat Examples\MI\MI.myproj
  ```

---

## 4. 六个内置示例工程（File ▸ Open Example）

在编辑器主菜单选择 **File ▸ Open Example** 即可直接打开以下工程；每个示例均附带独立 `README.md` 说明范式时间线与节点结构：

| 工程 | 说明 | 场景入口 |
|---|---|---|
| [`Examples/MI/MI.myproj`](../../Examples/MI/MI.myproj) | 左右手运动想象（`cue_n_way` / `cue_window` / `hide_group` / `container` 嵌套组与并口发码） | [`Examples/MI/scenes/MI.scene`](../../Examples/MI/scenes/MI.scene) |
| [`Examples/RestingState/RestingState.myproj`](../../Examples/RestingState/RestingState.myproj) | 睁眼/闭眼静息态示范（`@resting_block` 嵌套组与整树显隐） | [`Examples/RestingState/scenes/RestingState.scene`](../../Examples/RestingState/scenes/RestingState.scene) |
| [`Examples/SSVEP/SSVEP.myproj`](../../Examples/SSVEP/SSVEP.myproj) | 9 Hz / 11 Hz 二分类 SSVEP 视觉刺激与 `realtime uncapped` 频率验证 | [`Examples/SSVEP/scenes/SSVEP.scene`](../../Examples/SSVEP/scenes/SSVEP.scene) |
| [`Examples/SerialPulse/SerialPulse.myproj`](../../Examples/SerialPulse/SerialPulse.myproj) | 每 1 s 串口发码 `1..10` 循环最小可运行链路 | [`Examples/SerialPulse/scenes/SerialPulse.scene`](../../Examples/SerialPulse/scenes/SerialPulse.scene) |
| [`Examples/ParallelPulse/ParallelPulse.myproj`](../../Examples/ParallelPulse/ParallelPulse.myproj) | 每 1 s 并口发码 `1..10` 循环最小可运行链路 | [`Examples/ParallelPulse/scenes/ParallelPulse.scene`](../../Examples/ParallelPulse/scenes/ParallelPulse.scene) |
| [`Examples/UIShowcase/UIShowcase.myproj`](../../Examples/UIShowcase/UIShowcase.myproj) | 场景驱动运行期 UI 组件全清单与 ESC 退出确认对话框 | [`Examples/UIShowcase/scenes/UIShowcase.scene`](../../Examples/UIShowcase/scenes/UIShowcase.scene) |

---

## 5. 下一步入口

- **用 CLI / AI Agent 自动化操作编辑器**：[`Doc/User/editor_mcp_guide.md`](editor_mcp_guide.md)
- **扩展开发（UI / 节点包 / 扩展自带示例）**：[`Doc/ExtDev/README.md`](../ExtDev/README.md)
- **引擎内部研发契约**：[`Doc/Dev/README.md`](../Dev/README.md)
