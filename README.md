<p align="center">
  <img src="Resource/Icons/FlyVibing-Logo-github-README.jpeg" alt="FlyVibingEngine Logo" width="680" />
</p>

# FlyVibingEngine

**Language:** English | [简体中文](Doc/README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Release: 1.2.0](https://img.shields.io/badge/release-1.2.0-2ea44f.svg)](CHANGELOG.md)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D4.svg)](#quick-try)

FlyVibingEngine is an experimental-paradigm engine and visual editor built around two ideas:

- **Neuroengineering & neuroscience friendly** — Treat hardware I/O, precise trial timelines, BCI signal processing, and stimulus presentation as first-class workflows, and export zero-setup standalone builds ready to copy to any lab computer.
- **Agent-development friendly** — Keep projects as inspectable, version-controllable files and structured node graphs so human authors and AI agents collaborate on the same truth source, across both external AI toolchains and a planned **built-in Agent workspace** (never locked to external-only control).

> **Companion external toolchain**: CLI/MCP automation, offline node-graph authoring, and extension review live in [FlyVibing-User-And-Developer-Utils](https://github.com/LeyeFang/FlyVibing-User-And-Developer-Utils).

## Core idea

```mermaid
flowchart LR
    A["Author Paradigm (Visual Editor / AI Agent)"] --> B["Preview in Editor (PIE)"]
    B --> C["Export Standalone Build"]
    C --> D["Run on Lab PC (run_game.cmd)"]
```

1. **Author cleanly**: Build scenes, stimuli, and trial logic visually or collaboratively with an AI agent.
2. **Verify locally**: Preview exact runtime behavior inside the editor before touching hardware or lab PCs.
3. **Deliver anywhere**: Export a portable folder that runs directly on experimental machines and writes results to `output/`.

## Bundled paradigm examples

Open any example directly inside the editor via **File ▸ Open Example**:

| Example | Focus | Guide |
|---|---|---|
| **MI** | Motor imagery with nested trial-phase macro groups and parallel triggers | [`Examples/MI/README.md`](Examples/MI/README.md) |
| **RestingState** | Eyes-open / eyes-closed resting paradigm with phased visibility | [`Examples/RestingState/README.md`](Examples/RestingState/README.md) |
| **SSVEP** | Dual-frequency (`9 Hz` / `11 Hz`) visual flicker paradigm | [`Examples/SSVEP/README.md`](Examples/SSVEP/README.md) |
| **SerialPulse** | Minimal periodic serial-port trigger example | [`Examples/SerialPulse/README.md`](Examples/SerialPulse/README.md) |
| **ParallelPulse** | Minimal periodic parallel-port trigger example | [`Examples/ParallelPulse/README.md`](Examples/ParallelPulse/README.md) |
| **UIShowcase** | Interactive runtime UI controls and modal exit confirmation | [`Examples/UIShowcase/README.md`](Examples/UIShowcase/README.md) |

See [`Examples/README.md`](Examples/README.md) for the complete index.

## Quick try

- **End users (Windows installer)**: Run `FlyVibingEngine-Setup-*.exe`, launch FlyVibingEngine from the Start menu, and open any example from **File ▸ Open Example**.
- **From source**:
  ```powershell
  git clone https://github.com/LeyeFang/FlyVibing-Engine.git
  cd FlyVibing-Engine
  Utils\Dev\setup_env.bat
  startup.bat
  ```

## Where to go next

| If you want to… | Go to |
|---|---|
| Learn editor concepts and paradigm export | [`Doc/User/getting_started.md`](Doc/User/getting_started.md) |
| Connect an external AI agent or CLI | [End-to-End Tutorial](https://github.com/LeyeFang/FlyVibing-User-And-Developer-Utils/blob/main/docs/TUTORIAL.md) · [`Doc/User/editor_mcp_guide.md`](Doc/User/editor_mcp_guide.md) |
| Build device, BCI, UI, or node extensions | [`Doc/ExtDev/README.md`](Doc/ExtDev/README.md) |
| Contribute to the engine or review architecture docs | [`Doc/Dev/README.md`](Doc/Dev/README.md) · [`Utils/README.md`](Utils/README.md) |

## License

[MIT](LICENSE) © 2026 Leye Fang
