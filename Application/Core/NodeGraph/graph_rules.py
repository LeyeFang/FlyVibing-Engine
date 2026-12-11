"""
节点图 JSON 参考文档 (v0.1.0) — 导出 `.scene` 时合成核心规则与已加载扩展节点包规则。

职责:
  - 核心仅维护内置节点与通用图规则（`_CORE_NODE_GRAPH_RULES`）；
  - 扩展节点包的文档段由各扩展 `node_pack.py` 的 `"rules"` 字段向 `ExtensionDocsRegistry` 注入，
    由 `get_node_graph_rules()` 按需拼接（彻底移除核心硬编码的扩展规则）。
"""

from __future__ import annotations

_CORE_NODE_GRAPH_RULES = """## Node Graph JSON Reference (v0.1.0)

### JSON Structure
The node_graph is a JSON object with these keys:
- "version": "0.1.0"
- "nodes": { "<nid>": {NodeInstance}, ... }  — nid is globally unique int (string key)
- "links": { "<lid>": {LinkInstance}, ... }  — lid is globally unique int (string key)
- "next_id": int — 1 + max(all node/link/pin IDs), ensures no collision on future additions
- "_rules": "<this document>"

### NodeInstance Format
  "id": <int>, "node_type": "<type_name>", "pos": [<x>, <y>],
  "props": {<key>: <value>, ...},  — mode-dependent props (see per-node table)
  "pin_ids": {"<pin_name>": <int>, ...},  — instance-level unique pin IDs
  "alias": "<optional_name>",  — human/agent-readable name (runtime-ignored)
  "description": "<optional_text>"  — intent/IO note (runtime-ignored; GUI/MCP editable)

### LinkInstance Format
  "id": <int>, "from_pin": <int> (output pin ID), "to_pin": <int> (input pin ID)

### Pin IDs
Every node has a pin_ids dict mapping logical pin name → instance-unique integer.
All links reference these instance-level IDs, NOT template-level PinDef IDs.
When writing a graph, assign pin IDs sequentially starting from a high base (e.g., nid*10).

### Connection Rules (CRITICAL)
1. exec pins connect exec→exec: output exec pin → input exec pin
2. data pins connect data→data: output data pin → input data pin
3. NEVER connect exec→data or data→exec
4. One output pin can fan out to multiple input pins (both exec and data)
5. An input pin can only receive from ONE output pin
6. Event nodes (OnGameStart/OnFrameUpdate/OnGameStop/OnKeyPressed/OnKeyReleased/OnMouseClicked) have NO input exec pins — they are graph roots
7. Extension-defined custom pin types (e.g. `device`) connect only to matching pin types and follow the constraints declared by their owning extension pack.

### Execution Model
- OnGameStart: fires ONCE when the game begins. Use for initialization (set variables, spawn entities).
- OnFrameUpdate: fires EVERY FRAME. Use for per-frame checks (TimeTrigger, input polling).
- OnGameStop: fires ONCE when the game ends. Use for cleanup.
- OnKeyPressed / OnKeyReleased / OnMouseClicked: fire once per matching input event.
  OnMouseClicked fires on release only when the press moved <= 6 px (a drag does not click).
  Props: key ("Space"/"A"/"Escape"/code), mods ("any"/"none"/"Shift"/"Ctrl+Shift"),
  button ("Left"/"Right"/"Middle"/"Any"), repeat (OnKeyPressed only).
- Exec chain: _walk_exec follows exec output→input links depth-first.
- Data nodes (Constant/Scale, StringConst, PathVar, IsKeyDown, IsMouseButtonDown,
  GetMousePosition, Compare, ScalarMath, MakeList, MakeVec3, BreakVec3, VecMath, Random, legacy math):
  NO exec pins. Evaluated LAZILY when their output pin is read via a data link.
- Mixed nodes (VarGet): have BOTH exec_in and data output pins. Exec triggers read; data output
  is then available for downstream data links. When data-read without exec context, lazy-eval works too.
- _blocked pattern: TimeTrigger sets _blocked=True to pause exec chain.
  Branch sets _blocked=True after manually walking the matching branch.
- Variable store: ctx._variables persists across frames. VarSet writes, VarGet reads.
  Variables are NOT cleared between triggers — use them for state (counters, timers).

### Pin Naming Convention
- exec_in / exec_out: execution flow pins
- out_0..out_7: Sequence or TimeTrigger multi-output exec pins
- Data pins have descriptive names: Value, Result, A, B, X, Y, Z, In_0..In_7, etc.
- Pin direction is determined by the node type definition (see tables below)

---

### CORE NODE TYPE REFERENCE

#### Event Nodes (graph roots — no input pins)
| type_name      | output pins                  | notes                            |
|----------------|------------------------------|----------------------------------|
| OnGameStart    | exec (exec)                  | fires once at game start         |
| OnFrameUpdate  | exec (exec), delta (float)   | fires every frame                |
| OnGameStop     | exec (exec)                  | fires once at game stop          |
| OnKeyPressed   | exec, Key (int), Mods (int)  | props: key, mods, repeat         |
| OnKeyReleased  | exec, Key (int), Mods (int)  | props: key, mods                 |
| OnMouseClicked | exec, Button/Mods/X/Y (int)  | props: button, mods              |

#### Input Data Nodes (pure data — no exec pins)
| type_name         | output pins          | props | notes |
|-------------------|----------------------|-------|-------|
| IsKeyDown         | Down (int 0/1)       | key   | current held state |
| IsMouseButtonDown | Down (int 0/1)       | button| current held state |
| GetMousePosition  | X (int), Y (int)     | —     | window/framebuffer pixels |

#### Flow Nodes
| type_name | input pins              | output pins               | props              |
|-----------|-------------------------|---------------------------|--------------------|
| Sequence  | exec_in (exec)          | out_0,out_1,out_2 (exec) | —                  |
| Branch    | exec_in,Condition(bool) | True,False (exec)         | —                  |
| GroupStart| —                       | exec_out (exec)           | group entry; auto-created with group |
| GroupEnd  | exec_in (exec)          | —                         | group exit; auto-created with group |

#### Math Nodes (pure data — no exec pins)
| type_name      | input pins                    | output pins    | props                        |
|----------------|-------------------------------|----------------|------------------------------|
| ScalarMath     | In_0..In_7 (float)           | Result (float) | operation: sum/subtract/multiply/divide (short aliases add/sub/mul/div accepted) |
| Compare        | A (variant), B (variant), C (float, optional) | Result (bool)  | operation: gt/lt/eq/neq/gte/lte/and/or/not/xor/in/not_in(out alias)/between; between uses B<=A<C unless include_end |
| MakeList       | Item_0..Item_7 (variant, optional) | List (variant) | — (unconnected items skipped) |
| MathAdd        | A,B (float)                   | Result (float) | — (legacy, hidden)           |
| MathSubtract   | A,B (float)                   | Result (float) | — (legacy, hidden)           |
| MathMultiply   | A,B (float)                   | Result (float) | — (legacy, hidden)           |
| MathDivide     | A,B (float)                   | Result (float) | — (legacy, hidden)           |
| RandomSetSeed  | exec_in,exec_out,Seed(int)   | (exec_out)     | source: manual/pin/hardware, seed: int  |
| Random         | Min,Max,Mean,StdDev (float)   | Result (float) | distribution: uniform/gaussian/discrete, mode: manual/pin |
| MathRandomUniform  | Min,Max (float)           | Result (float) | — (legacy, hidden)           |
| MathRandomGaussian | Mean,StdDev (float)       | Result (float) | — (legacy, hidden)           |
| MakeVec3       | X,Y,Z (float)                 | Vec3 (vec3)    | —                            |
| BreakVec3      | Vec3 (vec3)                   | X,Y,Z (float)  | —                            |
| VecMath        | A,B (vec3)                    | Result(var)   | operation: add/sub/mul/div/dot/cross/normalize/length |

#### Time Nodes
| type_name      | input pins               | output pins                    | props                  |
|----------------|--------------------------|--------------------------------|------------------------|
| TimeGetElapsed | exec_in (exec)           | exec_out (exec), Elapsed(float)| —                      |
| TimeGetDelta   | exec_in (exec)           | exec_out (exec), Delta(float)  | —                      |
| TimeTrigger    | exec_in,Time(float)      | Elapsed(float), out_0..out_7(exec×8) | mode: manual/pin, time: float, timer: named timer (empty=global) |
| NewTimer       | exec_in,Name(string)     | exec_out (exec)                 | mode: manual/pin, timer_name     |
| SetTimer       | exec_in,Value(float)     | exec_out (exec)                 | operate: reset/set_time, mode: manual/pin, timer_name, value, create_if_missing(default true) |
| TimeGetDate    | —                        | DateString (string)            | year,month,day,hour,minute: bool, format: str |

SetTimer behavior: if `create_if_missing` is true (default), a missing timer name is created
before reset/set_time; `NewTimer` is no longer mandatory. TimeTrigger's `_set_count` guard then
sees the SetTimer initialization.

TimeTrigger behavior: fires on the **rising edge** of `current >= threshold` (one fire per crossing).
Re-arm by raising the threshold above current via variable/pin (the pulse pattern below) or by
resetting the timer; a frozen threshold never refires. State: `_last_ok` / `_last_threshold`.

#### Basic Nodes (fundamental value types)
| type_name   | input pins | output pins    | props              |
|-------------|------------|----------------|--------------------|
| Constant    | —         | Result (float) | value: float       |
| StringConst | —         | Value (string) | value: string      |

Constant is labeled "Number" in the UI. StringConst outputs a raw string (no float coercion).

#### Variable Nodes
| type_name | input pins                    | output pins             | props                          |
|-----------|-------------------------------|-------------------------|--------------------------------|
| VarSet    | exec_in,Name(string),Value(var)| exec_out (exec)        | mode: manual/pin, var_name, value |
| VarGet    | exec_in,Name(string)          | exec_out,Value(var)     | var_name                       |

VarSet manual mode: Name from textbox prop, Value from props.value.
VarSet pin mode: Name from upstream link, Value from upstream link.
VarGet: reads ctx.get_var(name) and writes to Value output.

#### Entity Nodes
| type_name             | input pins                                  | output pins          | props            |
|-----------------------|---------------------------------------------|----------------------|------------------|
| EntitySpawn           | exec_in (exec)                              | exec_out,Entity(ref) | template: string |
| EntityDestroy         | exec_in,EntityID(int)                       | exec_out             | —                |
| EntityGet             | exec_in,Name(string)                        | exec_out,Entity(ref) | —                |
| EntityAddMesh         | exec_in,EntityID,MeshID,MaterialID (int)    | exec_out             | —                |
| EntityAddCamera       | exec_in,EntityID (int)                      | exec_out             | —                |
| EntitySetRenderVisible| exec_in,EntityID(int),Visible(bool)         | exec_out             | —                |
| EntityGroupSetVisible | exec_in,Entity1-4(ref,可选),Visible(bool)  | exec_out             | —                |
| EntityGetTree         | Entity(ref)                                | Entities(entity_list),Count(int) | — (pure data: root + descendants) |
| EntityPack            | Entity1-4(ref, optional)                   | Entities(entity_list),Count(int) | — (pure data) |
| EntityListMerge       | A,B(entity_list)                           | Entities(entity_list),Count(int) | — (pure data: concat + dedup) |
| EntityListSetVisible  | exec_in,Entities(entity_list),Visible(bool) | exec_out            | — (one atomic batch) |
| EntityListDestroy     | exec_in,Entities(entity_list)              | exec_out             | — (subtree delete) |
| SetText               | exec_in,Entity(ref),Text(string)            | exec_out             | —                |

EntitySpawn: creates entity from Scene.entities template (dropdown). Recursively spawns children.
EntityRef: type-safe wrapper with is_valid property. Output as entity_ref on data pins.
EntitySetRenderVisible: sets MeshRenderer.visible on EXACTLY ONE entity (no recursion).
  A container without MeshRenderer (e.g. a cue root) has no visual effect; target the mesh
  children instead.
EntityGroupSetVisible: show/hide up to 4 entities as ONE atomic batch (same frame).
  Use it for multi-part cues (arrow body+head, rigs) — EntitySetRenderVisible per entity
  can be split across frames by the render boundary (partial appearances).
  The node does NOT recurse: every mesh part must be passed as its own Entity ref.
EntityGetTree / EntityPack / EntityListMerge / EntityListSetVisible / EntityListDestroy:
  entity_list is a runtime list of EntityRefs. EntityGetTree = root + descendants;
  EntityPack/Merge build arbitrary length lists; SetVisible writes one atomic batch;
  Destroy uses subtree semantics. Never store editor scene ids in a list (PIE reallocates).
Editor eye icon (entity.visible editor=...) is EDITOR viewport visibility and DOES recurse
  to all descendants; it is separate from runtime MeshRenderer.visible.
SetText: sets TextDisplay.text on the target entity and re-rasterizes immediately (PIE).
  Target must have a TextDisplay component; style (font/size/bold/italic/color/bg) lives
  on the component and is editable in the inspector or via MCP component.set.

#### UI Nodes (runtime scene-driven UI — protocol runtime_ui_protocol.md)
| type_name     | input pins                              | output pins                                   | props                          |
|---------------|-----------------------------------------|-----------------------------------------------|--------------------------------|
| SetUIVisible  | exec_in, Entity(entity_ref, optional), Visible(bool, optional) | exec_out | target (UI entity name), visible |
| SetUIText     | exec_in, Entity(entity_ref, optional), Text(string, optional) | exec_out | target (UI entity name), text |
| OnUIClick     | — (graph entry)                         | exec, Action(string), Name(string), Value(float), Index(int) | action filter, name filter |
| GetUIValue    | Entity(entity_ref, optional)            | Value(float), Index(int)                      | target (UI entity name)        |

SetUIVisible: writes a RUNTIME visibility override (the .scene is never modified). Target the
  panel/control entity; the whole subtree follows (children inherit parent visibility).
  `Entity` wins when wired, otherwise props.target is resolved by entity name.
SetUIText: writes a RUNTIME text override on a UILabel entity (the .scene is never modified).
  `Text` pin wins when wired, otherwise props.text. Empty text clears the override and the
  label falls back to its serialized UILabel.text value.
OnUIClick: fires after a button/toggle/slider/select is used; outputs the control's action
  string, entity name, current value (toggle 0/1, slider value, select index) and index.
  Empty filter = any. Fires once per interaction (release), not per frame.
GetUIValue: reads the control's current value (runtime state, not the serialized default).

#### Game Nodes
| type_name    | input pins                  | output pins | notes                    |
|--------------|-----------------------------|-------------|--------------------------|
| CameraSetMain| exec_in,Entity(entity_ref)  | exec_out    | sets scene_camera_id     |
| ExitGame     | exec_in                     | —           | terminal node, no output |

#### Component Nodes
| type_name      | input pins                                    | output pins | props             |
|----------------|-----------------------------------------------|-------------|-------------------|
| ComponentAdd   | exec_in,Entity(ref),Position,Rotation,Scale(vec3),MeshID,MaterialID(int),Visible(bool) | exec_out | mode, component, per-prop enabled |
| ComponentRemove| exec_in,Entity(ref)                           | exec_out | component (dropdown) |
| SetComponent   | exec_in,Entity(ref),Position,Rotation,Scale(vec3),MeshID,MaterialID(int),Visible(bool) | exec_out | mode, component, per-prop enabled |
| GetComponent   | exec_in,Entity(ref)                           | exec_out, Position,Rotation,Scale(vec3),MeshID,MaterialID(int),Visible(bool) | component (dropdown) |

Property pins use _SKIP sentinel: unconnected (pin mode) or unchecked (manual mode) → property not modified.

#### Debug Nodes
| type_name   | input pins           | output pins | props           |
|-------------|----------------------|-------------|-----------------|
| Print       | exec_in,Value(var)   | exec_out    | —               |
| PrintString | exec_in              | exec_out    | message: string |

#### File IO Nodes (Core)
| type_name    | input pins                              | output pins | props                                      |
|--------------|-----------------------------------------|-------------|--------------------------------------------|
| PathVar      | —                                      | Path (string) | browse_mode: directory/file, path: string (支持宏), relative_to: output/project/cwd |
| TextFileWrite| exec_in,FilePath(string),FileName(string),Value(var) | exec_out | mode: manual/pin, write_mode: w/a, delimiter: none/space/newline/tab/comma, file_path (支持宏), file_name, value, relative_to: output/project/cwd |
| SaveData     | exec_in,Data(var),FilePath(string),FileName(string) | exec_out,Path(string),MetaPath(string),Rows(int),Cols(int),Samples(int),Written(int),Ok(int) | mode: manual/pin, format: npz/npy/csv/json, file_path (支持宏), file_name, unique, tag, key, compress, save_meta, csv_delimiter, csv_header, csv_mode, json_indent, value (manual fallback), relative_to: output/project/cwd |

PathVar outputs a directory or file path selected via OS file browser. browse_mode=directory uses select_folder, browse_mode=file uses open_file (.txt/.csv/.log/.json).
TextFileWrite writes str(value) + delimiter to {file_path}/{file_name}.txt. FileName auto-appends .txt suffix. Directory created if missing. write_mode="w" overwrites, "a" appends. Delimiter appended after each write: none="", space=" ", newline="\\n", tab="\\t", comma=",".
FilePath is always handled by widget (Browse button); pin connection overrides widget value.

**Write location (relative_to — 2026-11-11)**: all IO writers resolve *relative* paths
against `relative_to`, which defaults to **`output`**:
`output` = `<product>/output` (PIE: `<project>/output`; editor: `<engine>/output`),
`project` = project root (product root in a build), `cwd` = process CWD (legacy behaviour).
Absolute paths are always used as-is. See `Application/Core/FileSystem/DataPaths.py`;
export warns about absolute paths baked into scenes (`absolute_paths` in the manifest).

**Path macros (2026-11-11)**: paths may contain `<Name>` tokens, resolved at *evaluation*
time (never at save time — `.scene` keeps the literal):

| macro | alias | resolves to |
|---|---|---|
| `<EngineRoot>` | `<EditorRoot>` | engine root (holds `Application/`); equals the bundle root in a product |
| `<ProjectRoot>` | — | directory containing the `.myproj`; equals the bundle root in a product |
| `<GameRoot>` | — | game root (`game.json`); currently the same as `<ProjectRoot>` |
| `<OutputRoot>` | — | the write root (see `relative_to` above) |
| `<Cwd>` | — | process CWD (escape hatch; do not use as a default) |

Names are case-insensitive. Unknown macros **raise** (`PathMacroError`) and the node skips the write.

#### Media Nodes (Media — GIF/image playback)
| type_name | input pins | output pins | props |
|-----------|------------|-------------|-------|
| ShowMedia | exec_in, Entity (entity_ref) | exec_out | — |

ShowMedia rules (CRITICAL):
1. Editor-side editing is only a TEMPLATE (entities/MediaPlayer declare source etc.; the editor never plays). Playback takes effect ONCE the graph drives it at runtime (PIE / standalone player, GameRuntime-only).
2. Target entity: Get Entity (Name) → Entity ref → ShowMedia.Entity; unconnected Entity pin fails the static check (media_pin_unconnected).
3. Drive frequency = wiring frequency: OnFrameUpdate chain = per-frame playback (recommended); OnGameStart = single first-frame push. Unconnected exec_in = warning only (media_exec_unconnected).
4. In PIE, editor entities act as EntitySpawn TEMPLATES (they do not render directly); spawn the instance first, then target it by name — EntityGet resolves the spawned instance.
5. Duplicate drivers for one entity are de-duplicated per engine frame (single advance). Media playback state (clock/frame) is runtime-only — never serialized.

---

### COMMON PATTERNS

#### Pattern 1: Timer + Repeated Action (e.g., trigger every 1s, 10 times then exit)
```
OnGameStart → VarSet(counter=0, mode=manual) → VarSet(next_time=1.0, mode=manual)
OnFrameUpdate → VarGet("next_time") → TimeTrigger(mode=pin, Time←VarGet.Value)
TimeTrigger.out_0 → Print / <action node> → VarGet("counter") → ScalarMath(sum:+1) → VarSet("counter", mode=pin)
  → VarGet("next_time") → ScalarMath(sum:+1) → VarSet("next_time", mode=pin)
  → Branch(exec_in, Condition←Compare(A←ScalarMath.Result, B←Constant(10), gte))
  Branch.True → ExitGame
```
Key: TimeTrigger re-arms because next_time increases each fire. Compare.A uses ScalarMath(counter+1).Result directly (no need for a second VarGet).

#### Pattern 2: OnFrameUpdate per-frame action (no timer)
```
OnFrameUpdate → TimeGetElapsed → Print(Value←TimeGetElapsed.Elapsed)
```

#### Pattern 3: Spawn entity on start
```
OnGameStart → EntitySpawn(template="MyEntity") → ...
```

#### Pattern 4: Conditional branch
```
... → VarGet("some_var") → Compare(A←VarGet.Value, B←Constant(threshold), gte)
  → Branch(Condition←Compare.Result) → True: ... / False: ...
```
Note: Branch needs exec_in from the chain. The Condition is a data link from Compare.Result.
The exec_in usually comes from VarGet.exec_out (the VarGet that fed Compare.A).

#### Pattern 6: Write to text file (logging experiment data)
```
OnGameStart → VarSet(trial=1, mode=manual) → VarSet(max_trials=10, mode=manual)
OnFrameUpdate → VarGet("next_time") → TimeTrigger(mode=pin)
  TimeTrigger.out_0 → TextFileWrite(
      mode=pin,
      write_mode="a", delimiter="newline",
      FilePath←PathVar(browse_mode=directory, path="<OutputRoot>/"),
      FileName←StringConst(value="experiment_log"),  // → experiment_log.txt
      Value←VarGet("trial").Value
    )
  → VarGet("trial") → ScalarMath(sum:+1) → VarSet("trial", mode=pin)
  → Branch(Condition←Compare(A←ScalarMath.Result, B←VarGet("max_trials").Value, gte))
  Branch.True → ExitGame
```

#### Pattern 7b: Save array/trial data (SaveData — algorithm-facing)
```
OnKeyPressed(key="Space", mods="any")
  → SaveData(
      mode="pin",
      format="npz", key="epoch", compress=true, save_meta=true, unique=true,
      FilePath←PathVar(browse_mode=directory, path="<OutputRoot>/"),
      FileName←StringConst(value="trial"),
      Data←<algorithm/data node>
    )
  → Print(Value←SaveData.Path)   // optional audit trail
```
SaveData writes `{file_path}/{file_name}_{timestamp}_{tag}.npz` (+ `.meta.json`) and returns
Path/MetaPath/Rows/Cols/Samples/Written/Ok. Use it for arrays/tables; keep TextFileWrite
for human-readable logs. `format` supports `npz` (multi-array dict), `npy`, `csv`, `json`.

---

### WRITING A GRAPH — STEP BY STEP

1. Plan the exec flow: which event nodes trigger what chains.
2. Assign node IDs starting from 200 (reserve 151-199 for default event nodes).
3. For each node, assign pin IDs. Use a scheme like node_id*10+0, node_id*10+1, ... for clarity.
4. Write nodes dict with correct node_type, pin_ids mapping, and props.
5. Write links dict: exec links first (to establish execution order), then data links.
6. Compute next_id = 1 + max(all node IDs, pin IDs, link IDs).
7. Always include the 3 default event nodes (OnGameStart, OnFrameUpdate, OnGameStop).
8. Pure data nodes (Constant, Compare, ScalarMath, etc.) have NO exec pins — only connect them via data links.
9. Use VarGet/Scale → ScalarMath/Compare → VarSet for arithmetic on variables.
   Use StringConst for static string values, VarGet for numeric values.
10. For repeated TimeTrigger: feed a variable into TimeTrigger.Time pin, increment that variable after each fire."""


def get_node_graph_rules(include_extensions: bool = True) -> str:
    """合成节点图参考文档（核心规则 + 已加载扩展节点包贡献的 rules 段）。"""
    if not include_extensions:
        return _CORE_NODE_GRAPH_RULES
    from Application.Core.Extension.ExtensionDocs import ExtensionDocsRegistry
    from .node_packs import NodePackRegistry

    NodePackRegistry.load_all()
    ext_md = ExtensionDocsRegistry.node_graph_rules_markdown()
    if not ext_md:
        return _CORE_NODE_GRAPH_RULES
    return f"{_CORE_NODE_GRAPH_RULES}\n\n---\n\n### EXTENSION NODE PACKS\n\n{ext_md}"


def __getattr__(name: str):
    if name == "_NODE_GRAPH_RULES":
        return get_node_graph_rules()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["_CORE_NODE_GRAPH_RULES", "get_node_graph_rules"]
