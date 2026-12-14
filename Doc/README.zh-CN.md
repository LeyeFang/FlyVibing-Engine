<p align="center">
  <img src="../Resource/Icons/FlyVibing-Logo-github-README.jpeg" alt="FlyVibingEngine Logo" width="680" />
</p>

# FlyVibingEngine

**语言：** [English](../README.md) | 简体中文

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](../LICENSE)
[![Release: 1.1.0](https://img.shields.io/badge/release-1.1.0-2ea44f.svg)](../CHANGELOG.md)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D4.svg)](#快速体验)

FlyVibingEngine 是一个围绕两大核心理念构建的实验范式引擎与可视化编辑器：

- **神经工程与神经科学友好** —— 将硬件触发 I/O、试次时间线、BCI 信号处理与刺激呈现作为一等工作流，可直接导出“拷到实验机双击即跑”的独立成品。
- **Agent 开发友好** —— 工程文件保持纯文本可版本控制、逻辑以可检视的节点图表达，使人类设计者与 AI Agent 围绕同一事实源协作；既支持外置 Agent 工具链，也将演进出编辑器**内置 Agent 工作空间**并与外置生态长期并存（不被单一外置流程锁定）。

> **配套外置工具链**：CLI/MCP 自动化、离线构图工具与扩展静态检查器维护在独立仓库：[FlyVibing-User-And-Developer-Utils](https://github.com/LeyeFang/FlyVibing-User-And-Developer-Utils)。

## 核心思路

```mermaid
flowchart LR
    A["构建范式 (可视化编辑 / AI Agent)"] --> B["编辑器内实时预览 (PIE)"]
    B --> C["导出独立成品"]
    C --> D["实验机直接运行 (run_game.cmd)"]
```

1. **轻量构建**：用可视化场景与节点图搭好刺激与试次逻辑，或交由 AI Agent 协同完成搭建与微调。
2. **本地试跑**：在编辑器内直接预览与验证运行期表现，无需先部署到实验机。
3. **随处运行**：一键导出自包含成品目录，独立运行且实验数据统一落盘到 `output/`。

## 内置示例工程

安装或源码启动后，在菜单栏通过 **File ▸ Open Example** 即可直接打开以下示范范式：

| 示例 | 重点演示 | 说明 |
|---|---|---|
| **MI** | 左右手运动想象（嵌套阶段组与并行打标） | [`Examples/MI/README.md`](../Examples/MI/README.md) |
| **RestingState** | 睁眼 / 闭眼静息态分段切换 | [`Examples/RestingState/README.md`](../Examples/RestingState/README.md) |
| **SSVEP** | 双目标频率视觉闪烁刺激 | [`Examples/SSVEP/README.md`](../Examples/SSVEP/README.md) |
| **SerialPulse** | 周期性串口脉冲发码最小示范 | [`Examples/SerialPulse/README.md`](../Examples/SerialPulse/README.md) |
| **ParallelPulse** | 周期性并口脉冲发码最小示范 | [`Examples/ParallelPulse/README.md`](../Examples/ParallelPulse/README.md) |
| **UIShowcase** | 运行期 UI 控件集与模态退出确认框 | [`Examples/UIShowcase/README.md`](../Examples/UIShowcase/README.md) |

全部示例总览见 [`Examples/README.md`](../Examples/README.md)。

## 快速体验

- **直接使用（推荐终端用户）**：运行 `FlyVibingEngine-Setup-*.exe` 安装，从开始菜单启动后即可打开示例试跑。
- **从源码启动**：
  ```powershell
  git clone https://github.com/LeyeFang/FlyVibing-Engine.git
  cd FlyVibing-Engine
  Utils\Dev\setup_env.bat
  startup.bat
  ```

## 深入文档

| 你想了解 | 对应入口 |
|---|---|
| 编辑器核心概念、导出结构与新手指引 | [`Doc/User/getting_started.md`](User/getting_started.md) |
| 用 AI Agent / CLI 协同搭实验 | [端到端教学](https://github.com/LeyeFang/FlyVibing-User-And-Developer-Utils/blob/main/docs/TUTORIAL.md) · [`Doc/User/editor_mcp_guide.md`](User/editor_mcp_guide.md) |
| 编写设备、算法、面板或节点扩展 | [`Doc/ExtDev/README.md`](ExtDev/README.md) |
| 引擎架构协议、开发守则与工具分工 | [`Doc/Dev/README.md`](Dev/README.md) · [`Utils/README.md`](../Utils/README.md) |

## 许可证

[MIT](../LICENSE) © 2026 Leye Fang
