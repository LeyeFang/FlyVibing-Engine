# 1.2 路线图 — 范围、顺序与决策（2026-11-11 立项）

> **性质**: 规划文档（`*_plan` 类，正文留在引擎仓）。
> **上游**：`node_graph_optimization_plan.md`（2026-11-10）、`scheduler_plan.md`、
> `thread_ownership_plan.md`、`export_distribution_protocol.md`（已落地）、
> `crossplatform_plan.md`（2026-10-11）。
> **本文所有"实测"均来自代码核对或当日运行数据，不引用估算。**

---

## 0. 先定基线：1.2 不该是"性能版本"

| 事实 | 数字 | 来源 |
|---|---|---|
| 成品整帧 | **1.44–2.17 ms**（460–693 fps，vsync off） | 7 个 MI-SSSEP 成品实测 |
| 其中图求值 | **0.20 ms（10%）** | `perf_graph.py graph` |
| 成品 CPU | **116–134% of one core**（16 核机器） | `--stats-json` |
| 编辑器整帧（面板可见） | 28 ms（35 fps） | 实测 |
| ↳ 节点编辑器面板绘制 | **21.5 ms（77%）** | 同帧开关面板 |
| ↳ 图求值（编辑器内） | 0.20 ms | 与成品同 |

**三条结论：**

1. **成品不缺性能**。1.44–2.17 ms 对 200 Hz vsync 预算（5 ms）有一倍余量；真正稀缺的是
   "留给采集/推理/sidecar 的空闲核"。
2. **编辑器的问题是面板绘制**（21.5 ms），不是图求值（0.2 ms）。这两件事长期被混在
   同一个话题里。
3. 因此 1.2 的定位是 **契约 + 能力版本**，性能只做"归因、门槛、去浪费"，
   **不追 fps 指标**。

---

## 0. 第 0 步（先做，独立可交付）— 踢出 ZenGL ✅ 已完成（2026-11-15，见 §0.4）

### 0.1 为什么先做这一步

| 理由 | 说明 |
|---|---|
| 它是**维护负债** | `RendererType.ZenGL` 是个没有归属的第二后端；`EditorHost.init()` 的默认值写的是 `'ZenGL'`，实际走 OpenGL —— 接手者第一眼就会被误导 |
| 它**污染公共层** | `VertexLayout.to_zengl_format()/to_zengl_locations()` 被 `to_gl_attribs()` 和 `get_active_locations()` 调用（`VertexLayout.py:117,132`）—— 想删 ZenGL 必须先拆这层耦合 |
| 它**没有回归覆盖** | `Doc/Dev/test_nodes` 的相关条目已不存在；`archive/test_map_todo.md` 明确写"Vulkan/ZenGL 为 WIP，不承诺覆盖" |
| 它**挡 1.2 的多线程** | 每个后端各一套资源管理器 + MRO 拼装，任何"命令队列/并行提交"改动都要维护两份 |
| 它**挡 mac 适配** | `zengl` 50 KB 原生扩展；mac 基线已决定走 GIL 版，多一个原生依赖多一份风险 |

### 0.2 删除清单（逐项可勾）

**代码**

| # | 位置 | 动作 |
|---|---|---|
| 1 | `Application/Core/Renderer/ZenGL/`（7 文件 ~65 KB） | **整目录删除** |
| 2 | `Application/Core/Engine.py:53` `RendererType.ZenGL` | 删枚举成员 |
| 3 | `Application/Core/Engine.py:216-218` `_get_renderer_class` 的 ZenGL 分支 | 删 |
| 4 | `Application/Core/Engine.py` `_render_one_frame` 的 `in (OpenGL, ZenGL)` 判定 | 收敛为 OpenGL |
| 5 | `Application/Editor/EditorHost.py:306` `renderer_type='ZenGL'` 默认值 | 改 `'OpenGL'` |
| 6 | `Application/Core/Renderer/VertexLayout.py:61-76` `to_zengl_format()` / `to_zengl_locations()` | 删；**先把 `to_gl_attribs()` / `get_active_locations()` 改为自持 locations** |
| 7 | `Application/Core/Renderer/PostProcess.py` / `Renderer.py` 注释里的 ZenGL 提及 | 改注释 |
| 8 | `Application/Editor/Gizmos/{Grid,OutlinerID}.py` 注释 | 改注释（无代码依赖） |

**依赖 / 产物**

| # | 位置 | 动作 |
|---|---|---|
| 9 | `pyproject.toml:21` `zengl>=2.7.0` | 删 |
| 10 | `Utils/Dev/uv-py314t.lock` | 重新生成（`uv lock`） |
| 11 | `Resource/wheels/zengl-2.7.2-cp314-cp314t-win_amd64.whl` | 删 |
| 12 | `Resource/runtime/Lib/site-packages/{zengl*,zengl-stubs/}` | 重跑 `Utils/Dev/prepare_runtime.py` |

**测试 / 文档**

| # | 位置 | 动作 |
|---|---|---|
| 13 | `Test/Application/Renderer/test_vertex_layout.py:7,90,91` | 删 zengl 断言（保留 `to_gl_attribs`） |
| 14 | `Test/Application/Editor/测试需知.md:29` | 历史记录，保留（标注"已于 1.2 完成"） |
| 15 | `Doc/Dev/print_inventory.md` | 重跑 `Utils/Dev/print_audit.py` |
| 16 | 工具仓 `docs_content/dev/rendering_protocol.md:14,104` | **另开 PR**（引擎仓改不到） |
| 17 | `Doc/Dev/crossplatform_plan.md:15` | 删 `zengl` 行 |

### 0.3 验收

| 项 | 门槛 |
|---|---|
| 无残留 | `grep -ri zengl` 在 `Application/`、`Test/`、`pyproject.toml` 零命中（注释里的历史条目除外，需显式标注） |
| 启动 | 编辑器 + PIE + 成品三种形态正常启动、渲染、截图 |
| 回归 | `--tier core` 保持绿；`test_gl_lighting` / `test_gl_pixels` / `test_gl_render_targets` 全绿 |
| 安装包 | `dist` 体积应减少 ~50 KB（wheel）+ 运行时镜像减少 ~1 MB |
| 无新警告 | 启动日志不出现 `ZenGL` / `zengl` |

> **注意**: 第 6 项是唯一的真实风险点 —— `to_gl_attribs()` 目前复用
> `to_zengl_locations()`。删之前必须把 locations 计算抽成本类自带的能力，
> 否则 GL 顶点属性绑定会静默失效（画面可能只是"看起来不对"）。

### 0.4 落地记录（2026-11-15）

| 项 | 实际结果 |
|---|---|
| 代码 | `Core/Renderer/ZenGL/**` 删除；`RendererType.ZenGL`、`_get_renderer_class` 分支、`_render_one_frame` 的 ZenGL 判定移除；`EditorHost.init` 默认 `'OpenGL'` |
| `VertexLayout` | 三个方法直接删除，无需"先抽能力"：`to_gl_attribs()` 本就自持 locations（未走 `to_zengl_locations`），`get_active_locations()` 的唯一消费者是 ZenGL |
| 依赖 / 产物 | `pyproject`、`requirements.runtime/export`、`CHECKSUMS` 去掉 zengl；本地 wheel / `Resource/runtime` / venv 均已清（前两者 gitignore，分别靠 `collect_wheels.py` / `prepare_runtime.py` 重建） |
| 锁文件 | `uv lock` 重生成：顺带修正 stale 项目名（`your-project` → `flyvibingengine`）并移除已不在 pyproject 的 `gpype`；pillow 用 `--exclude-newer-package` 保持在 **12.3.0**（对齐 `requirements.runtime.txt`），scipy / pylsl 随锁到 1.18.1 / 1.18.7 |
| 守卫 | `test_vertex_layout` 26/26；`grep -ri zengl` 在 `Application/`、`Test/`、`pyproject.toml` 零命中；`print_inventory.md` 已重跑 |

---

## 1. 节点图性能 — 重新总结

### 1.1 已经做掉的（1.1.0）

`NodeCanvas._ensure_index()`：`pin→node` / `pin→meta` / 出向邻接 / 入向源 pin /
事件类型→节点 全部缓存，按 `(revision, len(nodes), len(links), len(_TYPES))` 失效。
**3.404 → 0.171 ms/帧（×20）**，事件序列逐条一致。守卫
`test_canvas_pin_index.py`（索引 vs 暴力扫描对拍）。

**这是唯一"值得做且已做完"的那一刀。**

### 1.2 剩余四项的重排（含对上游文档的修正）

| 项 | 图求值内收益 | **换算整帧** | 风险 | 1.2 结论 |
|---|---|---|---|---|
| 常量折叠 | 调用数 −17% | **−0.02 ms（−1%）** | 中（须 pin→props 映射） | ⏸ **不做** |
| 死链裁剪 | 当前 **0%** | 0 | 低 | 改做**编辑器提示** |
| 纯节点记忆化 | −70~85% | −0.14 ms（−7%） | 中高（假 pure → 静默错值） | ⏸ 等触发条件 |
| 运行时融合 / 闭包链 | 天花板 7–12% | −0.05 ms（−2.4%） | 高（图编译器+双校验器） | ❌ 不做 |

**修正上游文档的一处排序**: `node_graph_optimization_plan.md §4.1` 把常量折叠列为
"最稳、先做这个"。换算到整帧后它只值 −1%，而它需要引入的 `pin→props` 声明是四项里
**唯一会改变语义正确性**的开关 —— `ScalarMath` 同时有 `In_0..7` 引脚与 `a/b` props，
`Compare` 同时有 `A/B/C` 引脚与 `operation` prop。**用 1% 帧换一个静默改语义的风险，不划算。**

### 1.3 1.2 在这条线上只做三件事

| 优先 | 内容 | 工作量 |
|---|---|---|
| **P0** | **性能分相归因** —— ✅ **已实现（2026-11-11）**，见 `phase_profiling_protocol.md`；实测已推翻两处旧推断（见下） | 完成 |
| **P0** | **大规模图拐点测量** —— 200/500/1000/2000 节点合成图，把曲线画出来。现在只有一个 160 节点的点，"要不要闭包链"**无法回答** | 半天 |
| **P0** | **基线回归门** —— `perf_graph --baseline` 已支持，接进 CI | 半天 |

**分相实测（2026-11-11）直接改写了本节的判断：**

| 旧推断 | 实测 | 结论 |
|---|---|---|
| 编辑器 28 ms ≈ 面板 21.5 ms，主因是 `_ensure_default_scene` 每帧 deepcopy | `ne.scene_sync` 只占 **0.41 ms（1.3%）**；`panel.Node Editor` **22.83 ms** 分布集中（p50 32.4） | **证伪**：成本在**绘制 217 张卡片**，不在场景同步 |
| 成品 1.96 ms 里 1.76 ms 去向不明 | `frame.swap` 2.60（vsync 等待）+ **`gl.pick` 1.58（31.5%）** + `gl.entities` 0.44 | 真正 CPU 约 2.4 ms，其中 **66% 是拾取** |
| PIE 只是"线程多但没吃到并行" | `render:GameRuntime` 的 `frame.sync_wait` = **28.02 / 33.15 ms（84.5%）** | 量化：被编辑器 fps 钉死 |

### 1.4 触发条件（写死，避免反复讨论）

记忆化 / 闭包链 **同时满足**以下两条才重开：
- 出现 **≥1000 节点**的真实图，**且**
- 图求值占整帧 **>40%**

届时顺序是 **先折叠再编译**（代码更短），不是反过来。

---

## 2. 扩展线程 + 引擎瘦身

### 2.1 现状（代码核对，2026-12-01 Phase A 更新）

| 件 | 状态 |
|---|---|
| `Application/Core/ThreadRegistry.py` | ✅ 已有 `register/heartbeat/unregister/mark_orphan/snapshot`，Core 层、GUI 无关 |
| `ctx.threads` | ✅ **已落地（Phase A）**：`Core/Extension/ExtensionThreads.py`（`spawn_io` / `submit` / C1 协作取消与孤儿释放 / C2 故障隔离 / C3 `{ext_id}:{name}` 归因 / 官方硬限+三方告警），`ExtensionManager` 自动注入与卸载回收 |
| `ctx.docs` / `ExtensionDocsRegistry` | ✅ **已落地（Phase A）**：`Core/Extension/ExtensionDocs.py`（加载期从 manifest `docs` / `AGENT.md` / pack `rules` 自动注入，L0 索引 + L1 按需读取，Live op `extension.docs` 供内置/外置 Agent 消费） |
| `ctx.jobs` | ⏸ 已由 `ctx.threads.submit()` 统一承接（无需重复门面） |
| 进程内扩展线程 | ✅ 官方 3 处（SPD `spd-io`、VirtualDevice `eeg-*-service`、BCI `bci-*`）已全部迁移至 `ExtensionThreadManager`；AST 守卫 R4 已锁定 `Application/Functions/**` 零裸 `Thread(` |
| 进程外 | 夹具后端已在 sidecar（`Popen` 管理）→ **不动** |
| 引擎侧缺陷 | `spd-io` 在零设备节点的图上照样启动（P0-F，暂缓，与 Must #1 一起处理） |

### 2.2 新发现：成品加载节点，但不加载扩展对象

做导出修复时确认：

```
成品:  extension.json → nodes{module,factory} → 注册节点类型    ✅（1.1.1 已做）
       扩展对象 / on_load / on_engine_start/stop              ❌ 根本没有
```

后果：SPD 在 v0.6.0 加的 `on_engine_start/on_engine_stop` **在成品里永不触发**。
成品现在能采集，是因为设备会话由**节点求值器自己建**，不是扩展生命周期建的。

这不是 bug，是一个**还没写下来的契约**，而它直接决定 `ctx.threads` 的适用域：

| 选项 | 内容 | 代价 | 评价 |
|---|---|---|---|
| **A** 成品加载扩展对象 | 与 PIE 完全对齐 | 第三方任意 `on_load` 代码在成品里跑；须禁用 UI/ops 注入 | 风险最高 |
| **B** 清单声明 `runtime` 入口 | `"runtime": {"module": "x", "factory": "on_engine_start"}`，成品只调这一个钩子 | 多一个清单字段；扩展要拆"编辑期/运行期" | ✅ **推荐** |
| **C** 只认节点 | 写进契约：引擎级生命周期必须表达为节点 | 每扩展要造"启动节点" | 与 B 并存为默认 |

**建议 B + C 并存**：默认 C（节点是运行时唯一入口），需要进程级资源的扩展用 B 显式声明。
这样 `ctx.threads` 在成品里的适用域就清楚了 —— **只有 B 声明的扩展能拿到**。

### 2.3 责任边界（已定稿，不重谈）

- **A 功能正确性 / B 性能质量** → 收缩，第三方只告警
- **C1 可退出 / C2 故障隔离 / C3 可归因** → **不收缩**（宿主不变量）

> 契约一句话：**扩展可以不好用，但不能让宿主编不了整体退出。**

### 2.4 落地顺序（Phase A 已完成 ③④⑤）

```
① P0-F  spd-io 改条件启动（needs_device_io / 场景设备类型判定）—— ⏸ 随 Must #1 暂缓
② P0    成品 runtime 契约定稿（A/B/C）—— ✅ B + C 并存（节点优先 + 清单显式声明）
③ P0    ctx.threads 托管层：spawn_io / submit / stop_all + 强制 "{ext}:{name}" —— ✅ 已落地（Phase A）
④ P1    迁移 一次性任务 → 薄桥 → SPD（最重）—— ✅ 官方 3 处已全部迁入 ExtensionThreadManager
⑤ P1    AST 守卫：Application/Functions/** 不得出现裸 threading.Thread( —— ✅ 已落地（test_thread_boundary.py R4）
```

### 2.5 「清理引擎」的具体清单（全部已收口 ✅）

| 项 | 现状 | 结果 |
|---|---|---|
| `Core → Functions` 反向依赖 | **0 处** ✅ | 保持，`test_extension_coupling_inventory.py` §1 锁死 |
| `Editor → Functions` 反向依赖 | **0 处** ✅ | 已改走扩展能力/op |
| `Core/DeviceRegistry.py` | **已删除** ✅ | Core 只保留中立凭据 `Core/DeviceAliases.py` |
| `Core/NodeGraph/graph_rules.py` | **已解耦（Phase A）** ✅ | 扩展规则迁入各扩展 `node_pack.py["rules"]`，由 `ExtensionDocsRegistry` 动态拼装（D 类清零） |
| `Core/NodeGraph/graph_constraints.py` | **已解耦（Phase A）** ✅ | 改写为纯 pack 驱动通用约束引擎，扩展规则声明在 `node_pack.py["constraints"]` |

---

## 3. 官方 SignalProcess + 经典 BCI（SSVEP / MI）

### 3.1 现状（不是从零开始）

| 扩展 | 状态 | 已有什么 |
|---|---|---|
| `sigproc` | **skeleton**（只有 `ext.sigproc.info`） | 无节点；TODO 列了 Init/滤波/参考/变换/坏道/ICA |
| `bci` | **partial** | `FBCSP.py`（CSP+LDA/scipy-SVM）、`CCA.py`（SSVEP，无训练，12 Hz ρ=0.96 已验证）、`EpochDataset.py`（epochs×channels×samples + 标签 + npz）、`ModelRegistry.py`；9 个节点 |

### 3.2 真正的瓶颈不是算法，是**输入契约**

| | SSVEP | MI |
|---|---|---|
| 输入形态 | 连续流 + **相位精度** | 分段 epoch + 标签 + 折数 |
| 已有支撑 | CCA 只需 sin/cos 参考，无需训练 ✅ | FBCSP 三节点链 ✅ |
| 真正缺口 | **刺激相位锁定**（现 40 Hz 抖动 ±5–6 ms） | **trial 切分/剔除/交叉验证**归谁管 |

**关键**：SSVEP 的精度上限由线程/调度决定，不由算法决定。40 Hz 现在均值正确
（24.97 ms）但抖动 ±5–6 ms，因为脉冲落在图 tick 边界（≈8.3 ms）。

> **顺序硬约束：§2 的 deadline 调度必须先于 §3 的 SSVEP 精度验收。**
> 否则会做出一个算法很好、刺激不准的扩展，然后反复怀疑算法。

### 3.3 分层

```
SignalProcess  = DSP 基座（无状态 in→out + 有状态流式）
                 滤波 / 参考 / 变换（含流式 SDFT）/ 坏道
                 ↑ 不认 trial、不认标签
BCIAlgorithm   = 解码器（认 trial 语义）
                 Epoch 切分 → 特征（CSP/CCA/协方差）→ 分类（LDA/Riemann）→ 决策
```

**必须先解决的一条硬约束**：流式节点（SDFT、滤波状态）**必须跨帧保持状态**，
而 `_ensure_pin_evaluated` 的去重是**帧内**的（`ctx._pin_values` 每帧清空）。
跨帧状态必须显式挂在一个 `ProcessorState` 上，按 `device_name`/`processor_name`
绑定（与设备会话同一命名空间）。**这一条不设计好，SDFT 会写成"每帧重启滤波器"，
看起来能用、实际全错。**

### 3.4 路线（按 ROI）

**SSVEP**

| 步 | 内容 | 状态 |
|---|---|---|
| 1 | CCA（正弦参考，无训练） | ✅ 已有 |
| 2 | **FBCCA**（滤波器组 + 谐波加权），通常 +10~20% 准确率 | 必做 |
| 3 | **TRCA**（任务相关成分分析，集成校准 trial），小样本最优 | 必做（主力） |
| 4 | 决策窗扫描 + 谐波/子带数做成 props（可被实验扫描） | 必做 |
| 5 | PSDA / eCCA（相位约束） | 可选 |

**MI**

| 步 | 内容 | 状态 |
|---|---|---|
| 1 | CSP / FBCSP + LDA | ✅ 已有 |
| 2 | **收缩 LDA（shrinkage）+ 正则化**，小样本比换模型更有效 | 必做（便宜） |
| 3 | **Riemannian**（协方差 + 切空间 + MDM）/ 或 TS+LR | 必做（现代经典方法的事实标准） |
| 4 | Artifact rejection（幅度/方差/漂移）+ 试次剔除 | 必做（否则 acc 不可信） |
| 5 | **交叉验证**（within-session k-fold）作为节点/op | 必做（现无 CV = 无法报告泛化） |
| 6 | 在线自适应（增量更新协方差均值） | 可选 |

### 3.5 1.2 范围（刻意收窄）

> 目标是"能跑通一个 SSVEP 实验 + 一个 MI 实验，**并且能报告数字**"，不是铺满 TODO。

- **必须**：`SignalProcessorInit` + `BandpassFilter`（SOS，流式/离线双语义）+ `Reference`
  （CAR/Laplacian）+ `SDFT` + **`ProcessorState` 状态容器**
- **必须**：FBCCA + TRCA；shrinkage-LDA + Riemannian + artifact rejection + CV
- **不做**：ICA（要 sklearn，不引依赖）、CWT、完整坏道插值
- **每节点门槛**：① 合成信号数值钉死 ② 与 scipy 对拍 <1e-6 ③ 图校验零 error
  ④ dry-run 确定性（无设备/文件 IO）

---

## 4. 多线程性能优化（1.2 主攻方向）

> 本节回答："优先瞄准编辑器与 PIE 的性能，尽可能利用用户 CPU 核数"。
> 详细分析见 §4.1–§4.7；此处给结论与顺序。

### 4.1 先纠正一个前提：架构**已经**是多线程的

| 机制 | 状态 |
|---|---|
| `CommandQueue`（SPSC，主线程 enqueue / 渲染线程 drain） | ✅ |
| **原子批** `begin_batch/end_batch`（逻辑 tick 内命令要么整批可见要么不可见） | ✅（曾修过真实帧边界竞态） |
| `FrameSync`（PIE slave 等 Editor master） | ✅ 但见 §4.4 |
| 每 Engine 独立 `_state()`（`logic:GameRuntime` / `render:EditorHost` 隔离） | ✅ |
| `ThreadRegistry` 归因 | ✅ |
| 渲染线程 | ✅ 三种形态都有 |
| 导出成品的逻辑仍在主线程 | ⚠️ 唯一缺口 |
| **free-threading** | ✅ 3.14.6t，`_is_gil_enabled() == False`，16 核 |

**"适不适合多线程"这个问题已经答了 —— 适合，而且是照着做的。缺的不是架构。**

### 4.2 但"多核"不是目标，先把目标说准

| 形态 | 现状 | 正确目标 |
|---|---|---|
| **成品** | 116–134% of one core | **不是"用更多核"，是"用更少核 + 更稳的延迟"** —— 空出来的核要给采集/推理/sidecar |
| **PIE** | 被 FrameSync 锁到编辑器帧率 | **解耦**，让实验逻辑不受 UI 影响 |
| **编辑器** | 28 ms/帧（面板 21.5 ms） | 降到 8 ms 以内（120 fps），且**不要靠堆线程** |

> 一句话：**成品的正确方向是省核，编辑器的正确方向是少做无用功，PIE 的方向是解耦。**

### 4.3 顺序：并行是最后一步，不是第一步

绝大多数"用满多核"的尝试失败在顺序上。正确顺序：

```
① 消除浪费      不该做的工作（缓存失效、视口裁剪、每帧 deepcopy）
② 归因          分相计时：剩下的究竟是 ImGui C++ 调用还是 Python 数据准备
③ 拆分离        把 CPU 工作从"必须串行的 ImGui 段"里搬出去
④ 并行          对剩下的纯计算分段并行
⑤ 跨帧流水线    用上一帧的结果（真正的"延迟隐藏"）
```

**为什么必须先 ①②**：把 21.5 ms 的循环并行到 4 线程，最乐观是 ÷4；
而"只画可见节点 + 缓存失效"通常是 ×8–×20，且不引入任何同步开销和不确定性。
**先并行等于把优化天花板锁死在 4 倍。**

### 4.4 三个已确认的具体浪费（代码核对，非推测）

| # | 位置 | 现象 | 建议 |
|---|---|---|---|
| 1 | `node_editor/panel.py:386` `self._ensure_default_scene()` | **每帧**调用，内部 `entities.clear()` + 逐实体 `copy.deepcopy`（`panel.py:664-676`）。实测 2 实体 0.044 ms → 16 实体 0.5–0.7 ms；同时也是历史竞态源 | 改为**事件驱动**（场景变更 / revision 变化时才算），并可下沉到 worker |
| 2 | 节点画布绘制 | 160 个节点全部构建 ImGui 卡片，**无视口裁剪** | 引入 ImGui clipper（只画可见卡片）；预期 21.5 ms → 数 ms |
| 3 | `FrameSync` 默认 `enabled=True` | PIE 渲染线程帧首等编辑器 master tick → **PIE fps 被编辑器 fps 直接乘上**。面板可见 35 fps 时 PIE 也只有 35 fps | 见 §4.5 |

### 4.5 FrameSync 的取舍（这是 PIE 性能的根，不是线程数）

现状语义：`slave_wait()` 每帧阻塞，**强 lockstep**。好处是确定性；代价是性能耦合。

**已决策并落地（2026-11-11）**：默认**解耦**，`lockstep` 降级为调试开关。

```
① 保存 lockstep（调试对照）    sim.play lockstep=true
② 默认解耦（与成品同路径）      sim.play（默认）→ GameRuntime._frame_sync = None
③ 逻辑锁步、渲染解耦           ✗ 不必要：逻辑本来就是独立线程自由跑，再锁一遍等于造新耦合
④ 子步骤: 刺激 deadline 调度    spd-io 线程内，与本议题独立
```

**实测（同一会话 A/B，Node Editor 在前台）**

| | lockstep | decoupled |
|---|---:|---:|
| PIE fps | 29.2 | **199.6**（vsync on）|
| PIE 帧 p50 | 33.45 ms | **5.01 ms** |
| `frame.sync_wait` | 28.47 ms（83%）| 0（相不存在）|
| 编辑器 fps | 29.2 | 29.1（**不变**）|
| vsync off | —— | **517.7 fps**（1.93 ms）|

7 个 MI-SSSEP 示例（解耦 + vsync on）：PIE 189.9–199.4 fps。

**刺激时序不回退**（核心安全论证：时序在 `spd-io` + 逻辑帧上，不在渲染帧上）：
20 Hz Block 两种模式均 81 脉冲、p50 = **50.000 ms**，\|dev\| p95 0.83 → **0.44 ms**。

> 副作用要记住的两条：① 解耦后 PIE 会撞 **vsync 天花板**（200 Hz 显示器 = 199.6 fps），
> 想看真实上限要 `MGE_VSYNC=0`；② 逻辑线程实测 ~202 Hz（`time.sleep` 过冲），
> 不构成渲染瓶颈，但会决定"图求值频率"，需要时再用 deadline 补偿。

> 注意与 §2/§3 的关系：**刺激时序本来就不该由图 tick 或帧率决定** —— 最终形态是
> `spd-io` 线程里的 deadline 调度。FrameSync 的 C 选项是过渡，不是终点。

### 4.6 free-threading 下"能不能真并行"的冷判断

| 场景 | 真并行？ | 原因 |
|---|---|---|
| 两个线程改**同一个 dict/list** | ❌ 串行 | 3.14t 是**每对象锁**，争用即串行 |
| 两个线程读共享 + 写**各自私有缓冲** | ✅ | 无争用 |
| ImGui 任意调用 | ❌ 必须串行 | 全局上下文 + 单一 draw-data |
| GL 调用 | ❌ 必须同一上下文线程 | 除非多上下文/共享上下文（复杂度极高） |
| numpy/scipy 大数组运算 | ✅（且多数已释放 GIL） | 天然 |

**推论**：可并行的必须满足"**数据不相交 + 结果后合并**"。这正好是我们已有的
`CommandQueue` 模式 —— 逻辑线程写命令、渲染线程执行。**扩展这个模式，而不是另造一套。**

另一条 3.14t 的现实：**单线程代码在 free-threading 构建上通常慢 10–20%**（每对象锁）。
所以"加线程"只有在真拿到并行收益时才划算；为 0.2 ms 的图求值开线程池是净亏。

### 4.7 我建议的 1.2 多线程落地（按 ROI）

| 优先 | 项 | 预期 | 是否并行 |
|---|---|---|---|
| **P0** | **分相计时**（§1.3）+ 每相 P50/P99 | 让后面所有决策有据 | 否 |
| **P0** | 面板 `_ensure_default_scene` 事件驱动；ImGui clipper | 21.5 ms → **数 ms**（编辑器和 PIE 同时受益） | 否 |
| **P0** | **FrameSync 默认解耦** | ✅ **已落地 2026-11-11**：PIE 29 → 199.6 fps（vsync）/ 517.7 fps（不限帧） | 否 |
| **P1** | 成品逻辑线程定速方案（现在内联，因为 `logic_target_fps=0` 会 busy-spin） | 行为一致 + 不烧核 | 否 |
| **P1** | **帧快照流水线**：worker 池算"下一帧输入"（矩阵/可见性/文本排版/节点卡片布局），渲染线程**永不阻塞**，取最近完成快照 | 真正的延迟隐藏；慢 worker 只掉一帧，不拖帧率 | ✅ |
| **P2** | 场景遍历 / 剔除 / 拾取并行化 | 仅当实体数上百才划算（现 13 实体，收益≈0） | ✅ |
| **不做** | 并行图求值 | 0.2 ms，线程调度开销同级 | — |
| **不做** | 多 GL 上下文 / 并行命令提交 | 复杂度极高，收益要 1000+ draw call 才显现 | — |

**P1 的"帧快照流水线"是本节唯一真正的架构增量**，形态：

```
Frame N-1 完成 → 发布 snapshot(epoch=N-1)  ← 原子替换引用
Frame N 渲染：
    render thread 取 snapshot(最新完整 epoch)   ← 永不阻塞
    worker 池同时算 epoch=N（私有缓冲）
    若 worker 未完成 → 本帧重复用 N-1（降级但不断帧）
```

这与 `Scene.entities_snapshot()` / `replace_entities()` 的既有做法同构 —— **不是新发明，
是把已验证的模式推广到渲染输入**。

### 4.8 与 mac 的关系（这条会影响线程模型，必须现在知道）

`crossplatform_plan.md` 已把这条列为**最高优先级风险**：

> macOS Cocoa 要求**窗口与事件在进程主线程**；现架构是**渲染线程持窗**（`_render_loop`
> 里 `MakeContextCurrent` + 渲染）。若属实，mac 适配会迫使线程模型加平台适配层。

**含义**：§4.7 的 P1（帧快照流水线）设计时**不要**假设"渲染线程就是持窗线程"。
把"窗口/事件线程"与"GPU 提交线程"在概念上分开（哪怕在 Windows 上仍是同一个线程），
否则 mac 上要重写一遍。

---

## 5. 渲染后端与 Vulkan（结论：不做，理由不是性能）

### 5.1 ImGui 在 Python 绑定里**没有** Vulkan 渲染后端

```
imgui_bundle 1.92.5  →  imgui.backends 只有：
    opengl2_* / opengl3_*（init / new_frame / render_draw_data / shutdown）
    glfw_init_for_vulkan        ← 平台侧回调，不是渲染后端
hasattr(imgui.backends, "vulkan")  →  False
```

**结论：现在"ImGui + Vulkan"在 Python 绑定层做不了。** 不是适配不好，是没有这个后端。

### 5.2 我们自己的 Vulkan 后端状态

| 项 | 状态 |
|---|---|
| `VulkanCore.py` 46 KB / `VulkanResourceManager.py` 24 KB | 有体量 |
| 测试 | **无**（只剩 `.pyc`，源文件已不在） |
| 选择入口 | 无（`EditorHost` / `GameRuntime` 默认全 OpenGL） |
| 架构契合 | 全 `@classmethod` 单例 + MRO 拼装，双后端维护成本高 |

### 5.3 重开条件（写死）

**同时满足**：
1. `imgui_bundle` 上游提供 Vulkan 渲染后端，**且**
2. 我们真需要 GL 4.2+ 特性（compute / indirect / 多线程命令缓冲）

现在两条都不成立。

### 5.4 macOS：障碍不是"没有 OpenGL"，是线程模型

| 检查项 | 结果 |
|---|---|
| 窗口请求的 GL 版本 | **4.4 core**（`EditorWindow.py:82-84`、`RuntimeWindow.py:94-96`） |
| macOS 上限 | **4.1 core** |
| shader | 6 个文件全部 `#version 440 core` |
| **代码里的 4.2+ 特性** | **0 个**（无 DSA / SSBO / compute / `layout(binding)` / instancing） |
| 实际能力需求 | 等价 GL 3.3 级别 |

**所以 mac 路径是 GL 4.4 → 4.1 化，不是上 Vulkan**：
shader 版本号（半天）→ 全 GL 回归（1 天）→ mac 上补 GLFW cocoa 窗口 + 无框全屏
（真工作量）→ 打包/签名/公证（独立大话题）。
**真正的风险是 §4.8 的主线程约束，不是图形 API。**

---

## 6. 三档范围

| 档 | 内容 |
|---|---|
| **Must** | ⓿ ZenGL 全删（§0）✅ · ① 分相计时 ✅ ② 面板去浪费（⏸ 随 Must #1 暂缓） ③ FrameSync 解耦 ✅ ④ `ctx.threads` 托管层 ✅（P0-F 随 Must #1 暂缓） ⑤ 成品 runtime 契约定稿（A/B/C）✅ ⑥ DeviceRegistry 收尾 ✅ + `Editor→Functions` 那 1 处 ✅ · ⑦ **文件读写落点统一 ✅**（§6.2） · ⑧ **包扩展点 + 加载期扩展文档注入 ✅（§6.3，44 → 0 清零）** |
| **Should** | ⑧ 帧快照流水线（P1） ⑨ SignalProcess 基座（Init/滤波/参考/SDFT + `ProcessorState`） ⑩ FBCCA + TRCA ⑪ shrinkage-LDA + Riemannian + CV ⑫ **扩展热重载 ✅（§6.4：Phase B 已完成）** ⑬ **内置 Agent 工作空间（§6.6：ACP 桥接外部 CLI + 现代 Agent Harness 自建扩展，与外置工具链并存，Phase C）** ⑭ **面向 Agent 的实验范式 Benchy 基准评测（§6.7：定性/定量衡量上下文与耗时，Phase C）** |
| **Could** | ⑫ 大规模图拐点测量 → 决定闭包链 ⑬ PerfHUD ⑭ GL 4.1 化实验分支 ⑮ 死链检测做成编辑器提示 ⑯ 按需 pick（见 §6.1） ⑰ **扩展 Example 按目录结构展开级联菜单 ✅（§6.5：Phase B 已完成）** ⑱ **全仓代码注释凝练化（§6.8：单文件职责声明，面向设计模式审查）** |
| **Won't** | Vulkan · 运行时融合 · 并行图求值 · 常量折叠 · ICA（要 sklearn） · 多 GL 上下文 |

### 6.1 记着但按住：按需 pick
`gl.pick` 是**成品真实 CPU 的 66%**、PIE 的 32%（1.0–2.0 ms/帧）。成品里没有任何
`pick_at()` 消费者；PIE 里只有 **overlay 点击穿透**真的需要它。

正确形态是 **demand-driven**：编辑器永远要（点选是核心交互）、overlay PIE 要
（`_is_click_through_target` 用它做命中判定）、windowed PIE / 成品只在被显式申请时跑。
**能力不删，只在没人要时不付钱。**

按住的原因：一次只引一个不确定因素（解耦已验证完再动）。重开条件 = 有人提出
"成品/PIE 需要鼠标拾取"或准备做跨机器性能验收。

### 6.2 文件读写落点统一（2026-11-11 落地第一批）

起因是范式侧的 issue：成品能跑，但"文件往哪写"是散的 —— 写文件节点按进程 CWD 解析
（成品里凭空造出深目录、装到只读位置直接失败）、扩展把开发机绝对路径写进场景 prop、
成品自带的 `output/` 没有任何写入走它。四件事同一个病：**引擎没有"输出根"概念**。

| 项 | 结果 |
|---|---|
| 输出根 | `Application/Core/FileSystem/DataPaths.py`；`Engine.set_data_roots()`；成品 = `output/`，PIE = `<工程>/output`，`MGE_OUTPUT_DIR` 可改道 |
| 节点语义 | `PathVar` / `TextFileWrite` / `SaveData` 新增 `relative_to`（`output` 默认 / `project` / `cwd`）；绝对路径原样 |
| dry-run | 真正零副作用（旧实现先 `mkdir` 再判 dry-run） |
| 扩展接口 | `ctx.output_dir`（绝对路径）+ `resolve_write_path()`；`save_data(..., base_dir=)` |
| 导出卫生 | 按名跳过 `.git`/`.venv`/`__pycache__` 等 + `*.pyc`；逐文件失败不中断，`copy_error_count` 上报。**2026-11-17 加固**：判定迁到 `Core/FileSystem/VendorDirs`（单一来源）并改**前缀识别** `.venv*`/`venv*` —— 本地扩展把 `.venv-<ext>` 放进自己的源码目录后，旧的精确名匹配会把这个 219 MB 虚拟环境整棵打进游戏层；`print_audit` / `imgui_docgen` 同用（守卫 `test_vendor_dirs`）。**同日事故**：把"扫描"的目录集误用到"复制产物"上 → `site-packages` 也被跳过，成品 `runtime/Lib/site-packages` 整层丢失（只剩 exe，numpy 全没）。现已拆成 `is_vendor_dir`（扫描）/ `is_copy_skip_dir`（复制，保留 site-packages）两套语义，导出与安装包 staging 都用后者；守卫 `test_vendor_dirs` §2b + `test_export_game_bundle`（断言 41 个顶层包一个不少） |
| 可移植性审计 | 场景 prop 里的绝对路径 → 清单 `absolute_paths` + `[Export] PORTABILITY:` 告警（Windows 盘符 / POSIX 根 / UNC；`builtin://` 不算） |

**没做（明确留给对方/后续）**：导出器不会替用户改场景里的绝对路径（只报）；
`output/` 不做自动清理；扩展侧 prop 的**默认值**要各自改（引擎只提供机制 + 拦截）。

守卫：`Test/Application/Core/test_data_paths.py`（38）。

### 6.3 包扩展点与加载期文档注入 ✅ 已完成（2026-12-01 Phase A，44 → 0 清零）

**落地结果**：全部 44 处 C 类核心/编辑器硬编码引用及 D 类 `graph_rules.py` 扩展契约文本已通过真实扩展点迁回各自扩展包，无任何转移至新核心常量表的妥协。

| 顺序 | 扩展点 | 吃掉的耦合 | 落地位置 |
|---|---|---|---|
| 1 | `docs` / `rules`（加载期文档注入） | D 类 `graph_rules.py` + `extension.docs` Live op | `Core/Extension/ExtensionDocs.py`、`ctx.docs`、4 官方 `extension.json["docs"]`、3 官方 `node_pack.py["rules"]`、三方 op 契约（82 → 83 ops） |
| 2 | `pin_visibility` + `has_widget` | `visible_pins.py` 1 处 + `group_layout.py` 7 处（44 → 36） | `NodePackRegistry.visible_pins_for()` / `has_widget()`、`SerialParallelDevice` / `BCIAlgorithm` `node_pack.py` |
| 3 | `constraints` | `graph_constraints.py` 19 处（36 → 17） | `NodePackRegistry.constraint_*()`、`graph_constraints.py` 纯 pack 驱动通用引擎、`VirtualDevice` / `BCIAlgorithm` `node_pack.py`、工具仓校验器 `#13` |
| 4 | `node_widgets` / `ctx.ui.register_node_widget` | 4 个 widget 文件 17 处（17 → 0） | `widgets/core.py` 编辑器侧自动发现 + `ExtensionUI.register_node_widget()`、`VirtualDevice/node_widgets.py`、`BCIAlgorithm/node_widgets.py`（删除编辑器内 5 份旧文件） |

**棘轮守卫**：`Test/Application/Core/test_extension_coupling_inventory.py` 基线已锁死为 **0**（`0 code reference(s) in 0 file(s)`），新增守卫 `test_extension_threads.py` 与 `test_extension_docs.py`。

### 6.4 扩展热重载（单窗口迭代开发与工具配套）✅ 已完成（2026-12-01 Phase B）

- **目标**：方便扩展开发者在**单编辑器窗口**内短周期、安全地修改并重载扩展代码，加快“改代码 → 验证面板 / 节点 / ops”的迭代节奏，减少整进程重启。

| 维度 | 实际落地内容 |
|---|---|
| **引擎原子重载** | `ExtensionManager.reload(ext_id, *, force=False)`：PIE 运行/暂停门禁（始终拒绝）+ disabled 门禁 + manifest `reload.allow=false` / 原生 `.pyd`/`.so`/`.dll` 模块检测（默认拒绝，`force=True` 带 warning 放行）→ 面板逐窗口可见态快照 → `_unload`（协作回收 `extension` 作用域托管线程、`ctx.docs`、ops、pack、examples、UI、子进程）→ `NodePackRegistry.unregister_dir()` + `unregister_extension_widgets()` + `_purge_extension_modules()` 清理归属 `ext_dir` 的纯 Python `sys.modules` → 重读 `extension.json` → `reload_pack_file()` + `_load()` + `on_enable()` + `reload_extension_widgets()` → 恢复面板可见态 + `canvas.rehydrate_unknown()`；异常隔离为 `broken` 不崩溃编辑器 |
| **安全边界规范** | 已写入 `extdev/extension_dev_protocol.md` §5 / §5.1 / §6 / §13，明确可安全热重载面、拒绝门禁与需重启边界，以及 `ctx.threads` 零泄漏契约 |
| **外部接口与 UI** | 1. **Live op**（83 → 84 ops）：新增 `extension.reload`（`id`, `force=false`），同步登记 `LiveCommandServer.py`、工具仓 `ops.py` 与 `ui_protocol.md` §10；<br>2. **编辑器 UI**：`Settings ▸ Extensions` 每行新增 `Reload` 按钮，PIE 运行期自动禁用并显示中英文 i18n 状态回执；<br>3. **外部工具链**：`engine-editor-cli reload <id> [--dir] [--review/--no-review] [--force] [--watch]` 支持变更轮询防抖 + 先运行 `review_extension`（含新增 `M10` `reload` 声明 / `C13` 裸 `Thread(` 告警）再热重载 |
| **回归守卫** | `Test/Application/Extensions/test_extension_reload.py` 覆盖源码/子模块/manifest/pack/widget/文档热重载、故障隔离恢复、PIE 与 manifest 门禁、面板可见态保持、3× 反复重载零重复以及 CLI 监听/审查辅助；`test_extension_review.py` 覆盖 `M10`/`C13` |

### 6.5 扩展 Example 按文件目录结构展开级联菜单 ✅ 已完成（2026-12-01 Phase B）

- **目标**：支持官方与扩展携带较多 Example 时，按 `Examples/` 下文件夹层级展开多级级联子菜单，避免 `File ▸ Open Example` 平铺过长。

| 项 | 实际落地内容 |
|---|---|
| **目录树扫描** | `UIManager._example_menu_tree()` / `_scan_example_dir()`（深度上限 `4` 层）对 `Examples/`、测试夹具、用户目录与 `ExtensionExamplesRegistry` 递归建树，统一通过 `VendorDirs.is_vendor_dir` 及 `_EXAMPLE_SKIP_DIRS` 跳过 `.venv*`/`.git`/`__pycache__`/`dist`/`output`/`assets`/`scenes`/`_runs` |
| **叶节点与合并渲染** | 含 `.myproj` 的子目录作为叶节点停止下钻；单层 `<root>/<Project>/<Project>.myproj` 保持顶层直接展开，仅多级分类文件夹生成 `imgui.begin_menu(f"{label}##example_dir_{key}")` 级联子菜单（由 `_draw_example_tree()` 递归绘制）；同名分类跨根合并并按层消除同名同 provider 冲突 |
| **兼容与提示** | `_example_projects()` 从 `_example_menu_tree()` 扁平导出保持兼容；`_disabled_example_hints()` 改为调用 `_count_example_projects_in_root()` 递归计数；文档更新至 `extdev/example_development.md §1.3`，守卫扩展至 `test_examples_catalog.py` 与 `test_extension_examples.py` |


### 6.6 内置 Agent 工作空间（ACP 桥接 + Harness 自建扩展，Phase C / 核心演进方向）

- **目标**：在编辑器内部提供原生内置的 Agent 工作空间（类似 SolidCraft 的内置交互与编排体验），通过 **ACP（Agent Client Protocol）** 桥接各类开源/主流外部 Agent CLI（类似 `dsh-ntr` 形态），与外置 CLI / MCP / 离线工具链长期并存；引擎不预先被定性为“必须依赖外部 IDE 流程控制”。
- **架构原则**：
  - **单一事实源**：内置 Agent 工作空间与外置 `editor-mcp` / `node-editor` 复用同一套底层场景/节点图/校验/预览/导出服务与扩展文档注入（Phase A `ExtensionDocsRegistry` + `extension.docs` L0/L1），不在编辑器内复制第二套修改语义。
  - **自建扩展 Harness 闭环**：沿用现代 Agent Harness 思路，允许用户直接通过内置 Agent 生成、审查并热重载（衔接 Phase B `§6.4`）自己的专用扩展/插件，优先选用开源技术选型。
  - **定位分工**：内置工作空间主打**单窗口开箱即用、对话式实验构建与即时视觉反馈**；外置工具链继续服务外部 IDE（VS Code / Claude Code / Cursor / Codex）、跨仓库源码联调、批量离线构图与 CI。
  - **边界契约**：后续单独补齐内置 Agent 的权限与安全边界（撤销/快照回滚、长任务与 PIE 并发隔离、上下文索引按需加载以及扩展 op 暴露策略）。

### 6.7 面向 Agent 的实验范式构建 Benchy 评测（Should）

- **目标**：建立覆盖“简单到复杂实验范式构建”的量化评测基准（Benchy），用**定性通过率 + 定量成本**验证面向 Agent 的每一次文档、工具链或工作空间改动是否真的省下了上下文与时间、且能稳妥完成任务，避免“凭感觉优化甚至负优化”。
- **已有基础**：工具仓已存在离线原型 `FlyVibing-User-And-Developer-Utils/benchy/`（含 `harness.py`、`tasks/level0.json`–`level2.json`、`fixtures/lab.scene`，已具备按 `calls` / `stdout_bytes` / `seconds` 预算与 oracle checks 评分的框架）。
- **演进方向**：
  - 将现有原型纳入版本控制与规范流程，并向上扩展至完整神经范式与端到端实机任务分级（`L0` 规则/引脚检索 → `L1` 局部查询与事务改图 → `L2` 完整范式构建与离线频时仿真 → `L3` 实机 PIE 预览、导出与设备触发验证）；
  - 统一输出对比报告，支持同一任务集在**外置工具链**与**内置 Agent 工作空间**之间做前后对比回归。

### 6.8 全仓代码注释凝练化（职责声明导向，Could / 持续架构治理）

- **目标**：全仓清理冗余过程性注释与历史叙述，让每个源码文件只在头部（及关键模块边界）暴露**一份凝练的职责声明**，直接服务于设计模式与架构依赖审查。
- **规范与边界**：
  - 每份代码文件顶部统一简洁说明：**文件职责定位、上下游依赖方向、对外契约接口、明确不负责什么**（不展开具体算法或演化流水账）；
  - 按目录分批收口 `Application/{Core,Editor,Runtime,Functions}/` 等核心源码；
  - 保留机器解析必需的专用标记（如 GLSL `//!` uniform 注解、`Test/` 头部 `TIER:` 声明与少量解释“非显而易见的为什么”的单行注释）。


---

## 7. 决策表（待拍板）

| # | 问题 | 影响 | 建议 |
|---|---|---|---|
| D1 | 有没有 ≥1000 节点的真实图？ | §1 是"只做归因"还是重开记忆化/编译 | 若有 → 提前 |
| D2 | 成品要不要加载扩展对象？ | `ctx.threads` 适用域 | **B + C 并存** |
| D3 | 1.2 的 SSVEP 是否要求"报告准确率"？ | 决定 deadline 调度是否必须先做 | 是 → 先做 §2 |
| D4 | Mac 是 1.2 交付目标还是"架构不挡路"？ | 是否要真机/打包 | 建议只做"不挡路" |
| D5 | FrameSync 走 C 还是先开 `enabled=False` 顶一阵？ | PIE 性能 | ✅ **已决**：默认解耦（不挂载同步对象，与成品同路径），`lockstep=true` 仅作调试对照；C（逻辑锁步）判定为不必要 |
| D6 | 成品逻辑线程定速方案 | 行为一致性 | 用事件等待而非 sleep 轮询 |

---

## 8. 复现命令

```powershell
# 当前基线（发版前必跑）
.venv-py314t\Scripts\python.exe Utils\Dev\test_runner.py --tier core

# 图求值 / 大规模图
.venv-py314t\Scripts\python.exe Utils\Dev\perf_graph.py graph --dir Application\Functions\missssep\Examples --frames 600
.venv-py314t\Scripts\python.exe Utils\Dev\perf_graph.py graph --synthetic 1000 --frames 300

# 成品性能 + 线程清单
<product>\runtime\python3.14t.exe -Xgil=0 Application\PlayerEntry.py game.json --seconds 8 --stats-json out.json

# 线程表
.venv-py314t\Scripts\python.exe Utils\Dev\thread_probe.py

# ZenGL 残留检查（第 0 步验收 — 应为零命中）
Select-String -Path Application\**\*.py,Test\**\*.py,pyproject.toml -Pattern "zengl|ZenGL" -SimpleMatch
```
