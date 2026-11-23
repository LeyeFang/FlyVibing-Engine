# SSVEP

## 范式

二分类 SSVEP 视觉刺激：屏幕左右两个白色方块，左 **9 Hz**、右 **11 Hz**，同时闪烁。
游戏开始先等待 5 s，然后 **10 个 trial**，每个 trial = 3 s 刺激 + 1 s 静息（黑屏）。

本示例只做刺激呈现，**不采集、不解码、不发送事件码**。

## 时间线

| 时间 | 事件 |
|---|---|
| 0 s | `OnGameStart`：生成两个方块、初始化变量、武装 phase / flicker 计时器 |
| 0–5 s | 预等待，两个方块隐藏 |
| 5 s | 第 1 个 trial 开始：显示并启动两路闪烁 |
| 5–8 s | 刺激 3 s |
| 8–9 s | 静息 1 s，方块隐藏 |
| 9 s | 第 2 个 trial 开始 |
| … | 每 4 s 一个 trial |
| 45 s | 第 10 个 trial 结束，停止（不再进入下一轮） |

## 频率实现

每路一个命名 Timer，半周期 `T/2 = 1/(2f)`：

```text
TimeTrigger(timer=f9, time=0)
  → VarGet(vis9) → 1-vis9 → × stim gate
  → VarSet(vis9) → EntitySetRenderVisible(Cue9Hz)
  → SetTimer(f9, -1/18)
```

`vis9/vis11` 保存当前方波相位；`stim` 是总门控，静息期即使 Timer 继续翻转也不会显示。
每个 trial 开始时把 `vis9/vis11` 重置为 1、把两路 Timer 重新压到 `-T/2`，保证两路从高电平同相开始。

> **时序限制（重要）**：本次开发机 PIE 渲染约 240 fps，但节点图按逻辑帧求值（约 60 Hz），
> Timer 触发存在 1 帧量化与过冲。实测 9 Hz / 11 Hz 两路在本次运行中约 **7.9 Hz / 9.2 Hz**。
> 作为流程演示足够；用于真正的 SSVEP 采集前，需要改用按渲染帧求相位的闪烁节点/组件，
> 并用光电二极管或采集设备标定实际频率与占空比。

## 节点图

| 组 | 作用 | 关键节点 |
|---|---|---|
| `init` | 生成模板、初始化状态、武装计时器 | `EntitySpawn`×2、`VarSet`、`SetTimer` |
| `trial_start` | 0 s：trial+1、开 stim、显示两方块、对齐闪烁相位 | `VarGet/Set`、`EntitySetRenderVisible`、`SetTimer` |
| `trial_mid` | 3 s：关 stim、隐藏两方块 | `VarSet`、`EntitySetRenderVisible` |
| `trial_end` | 4 s：`trial < 10` 则回卷 phase，否则结束 | `Compare`、`Branch`、`SetTimer` |
| `flicker_9hz` | 9 Hz 半周期翻转 | `TimeTrigger`、`ScalarMath`、`VarSet`、`EntitySetRenderVisible` |
| `flicker_11hz` | 11 Hz 半周期翻转 | 同上 |
| `stop_cleanup` | PIE 停止时隐藏两方块 | `EntityGet`、`EntitySetRenderVisible` |

变量：`trial`（0–10）、`stim`（0/1）、`vis9` / `vis11`（0/1）。
计时器：`phase`（trial 相位）、`f9`、`f11`（半周期）。

## 运行

```text
# 编辑器运行中
engine-editor-cli call project.open path=Examples/SSVEP/SSVEP.myproj
engine-editor-cli validate --source canvas --frames 3000    # 20 个 trial 长度，应 0 error
engine-editor-cli call sim.play
engine-editor-cli probe pie --points "532:360;747:360"      # 两方块中心（1280×720 窗口）
engine-editor-cli call sim.stop
```

`probe` 连续采样应看到 `11` / `10` / `01` / `00` 四种组合，说明两路独立闪烁；
`validate` 的干跑日志中 `tt_start` 应出现 10 次，`tt_mid` 10 次，间隔 4 s。

## 闪烁频率测试

`test_ssvep_flicker.py` 用 **realtime uncapped**（wall-clock 自由运行，不设帧率上限）
实测两路方波的上升沿周期，并与 fake 60 fps 基线对比：

```text
.venv-py314t\Scripts\python.exe Examples/SSVEP/test_ssvep_flicker.py
```

典型输出（本次开发机）：

```text
fake 60 fps : Cue9Hz 7.500 Hz, Cue11Hz 10.000 Hz (420 frames)
uncapped    : Cue9Hz 8.996 Hz (period 111.16 ms, jitter 0.22 ms),
              Cue11Hz 10.994 Hz (period 90.956 ms, jitter 0.314 ms)
iteration   : 26349.6 fps, 184447 frames, 7.000045 s
```

- `realtime` 用实际 `perf_counter` 时间推进节点图，`uncapped` 不加 `sleep` 上限；
  测试会断言实测 fps 远高于 240，并检查 9 / 11 Hz 落在 ±0.3 Hz 内。
- fake 60 fps 的 9 Hz 只剩 7.5 Hz，11 Hz 约 10 Hz，说明低帧率干跑不能用来标定频率。
- 这是**逻辑帧**的自由运行，仍不含 GPU/渲染抖动；最终视觉频率请用光电二极管或采集设备在 PIE 中标定。
- 测试约 7 s（5 s 预等待 + 2 s 刺激）+ fake 基线，总共约 10 s。

## 改参数

| 想改什么 | 改哪里 |
|---|---|
| 频率 | `half9` / `half11` 常量（负的半周期，秒） |
| 刺激时长 | `tt_mid` 的 `time`（默认 3 s） |
| 静息时长 | `tt_end.time - tt_mid.time`（默认 1 s） |
| 预等待 | `arm_phase_init` 的 `Value`（默认 -5 s） |
| trial 数 | `ten` 常量（默认 10） |
| 方块位置/大小 | 场景中 `Cue9Hz` / `Cue11Hz` 的 Transform（2D 场景：X 为水平、Z 为垂直、Y 为深度） |

## 已知边界

- 场景里的 MeshRenderer 实体只是模板；PIE 必须在 `OnGameStart` 用 `EntitySpawn` 生成，否则 `sim.play` 会警告并渲染为空。
- 2D 场景的屏幕平面是 **XZ**（Y 是深度）。`component.set` 的 `scale` 按编辑器坐标解释，和场景 JSON 的世界坐标 y/z 相反。
- 两路闪烁都在 3 s 时被硬隐藏；静息期 Timer 继续空转（`stim=0` 时写入 `visible=false`），不会显示。
- 没有随机化 trial 顺序、没有 trigger/事件码、没有 LSL/并口/串口标记；这些是后续接入采集时要补的部分。
- `TimeTrigger` 每次触发都会打印一行控制台日志；高频闪烁时日志量较大。
