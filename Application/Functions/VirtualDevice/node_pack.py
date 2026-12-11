"""VirtualDevice node pack — SigGen + DevicePool 节点（2026-10-20 从核心迁出）。

节点声明与 `Core/NodeGraph/node_types` 解耦；type 名保持不变。
求值器在本目录 `evaluator_siggen.py` / `evaluator_pool.py`，由本文件注册。
本文件不得 import Editor / imgui。
"""

from __future__ import annotations


def register() -> dict:
    # Evaluators live in this extension directory; register them with the pack.
    from Application.Functions.VirtualDevice import (  # noqa: F401
        evaluator_data, evaluator_pool, evaluator_siggen,
    )
    pool = (0.930, 0.780, 0.220)
    sig = (0.350, 0.780, 0.850)
    save = (0.850, 0.620, 0.220)
    return {
        "id": "virtual",
        "name": "Virtual Device",
        "owner": "virtual",
        "signature": "@Official",
        "nodes": [
            {
                "type": "CreateDevicePool", "label": "Create Device Pool",
                "category": "Pool", "color": pool,
                "props_text": "Register a device pool (pool_name; members added via AddToDevicePool)",
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                ],
                "fields": [{"key": "pool_name", "label": "Pool Name", "kind": "text"}],
            },
            {
                "type": "AddToDevicePool", "label": "Add To Device Pool",
                "category": "Pool", "color": pool,
                "props_text": "Add the device from 'device' pin into pool_name (chain right after its Init)",
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                    {"name": "device", "kind": "data", "direction": "input", "data_type": "device"},
                ],
                "fields": [{"key": "pool_name", "label": "Pool Name", "kind": "text"}],
            },
            {
                "type": "KillDevicePool", "label": "Kill Device Pool",
                "category": "Pool", "color": pool,
                "props_text": "Unregister pool; members fall back to global (must pair with Create)",
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                ],
                "fields": [{"key": "pool_name", "label": "Pool Name", "kind": "text"}],
            },
            {
                "type": "InitSigGenDevice", "label": "Init SigGen Device",
                "category": "SigGen", "color": sig,
                "props_text": "Create virtual sine source; device pin → AddToDevicePool (default: global)",
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                    {"name": "device", "kind": "data", "direction": "output",
                     "data_type": "device", "optional": True},
                ],
                "fields": [
                    {"key": "device_name", "label": "Device", "kind": "text"},
                    {"key": "channels", "label": "Channels", "kind": "int", "default": 1, "min": 1, "max": 256},
                    {"key": "sampling_rate", "label": "Fs", "kind": "int", "default": 250, "min": 1, "max": 38400},
                    {"key": "frequency", "label": "F0", "kind": "float", "default": 10.0},
                    {"key": "freq_step", "label": "dF", "kind": "float", "default": 0.0},
                    {"key": "amplitude_uv", "label": "Amp", "kind": "float", "default": 100.0},
                    {"key": "noise_uv", "label": "Noise", "kind": "float", "default": 0.0},
                ],
            },
            {
                "type": "StartSigGenRecord", "label": "Start SigGen Record",
                "category": "SigGen", "color": sig,
                "props_text": "Begin synthesis into window buffer",
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                ],
                "fields": [{"key": "device_name", "label": "Device", "kind": "text"},
                           {"key": "pool", "label": "Pool", "kind": "text", "default": "global"}],
            },
            {
                "type": "StopSigGenRecord", "label": "Stop SigGen Record",
                "category": "SigGen", "color": sig,
                "props_text": "Stop synthesis + save to save_dir",
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                ],
                "fields": [{"key": "device_name", "label": "Device", "kind": "text"},
                           {"key": "pool", "label": "Pool", "kind": "text", "default": "global"},
                           {"key": "save_scope", "label": "Scope", "kind": "enum",
                            "choices": [["Session", "session"], ["Buffer", "buffer"]],
                            "default": "session"}],
            },
            {
                "type": "KillSigGenDevice", "label": "Kill SigGen Device",
                "category": "SigGen", "color": sig,
                "props_text": "Stop + close device (must pair with Init)",
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                ],
                "fields": [{"key": "device_name", "label": "Device", "kind": "text"},
                           {"key": "pool", "label": "Pool", "kind": "text", "default": "global"}],
            },
            {
                "type": "SaveDeviceData", "label": "Save Device Data",
                "category": "Device", "color": save,
                "props_text": "Save recording without stopping (session|buffer; pump first)",
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                    {"name": "Path", "kind": "data", "direction": "output", "data_type": "string"},
                    {"name": "MetaPath", "kind": "data", "direction": "output", "data_type": "string"},
                    {"name": "Samples", "kind": "data", "direction": "output", "data_type": "int"},
                    {"name": "Duration", "kind": "data", "direction": "output", "data_type": "float"},
                    {"name": "Written", "kind": "data", "direction": "output", "data_type": "int"},
                    {"name": "Ok", "kind": "data", "direction": "output", "data_type": "int"},
                ],
                "fields": [
                    {"key": "device_name", "label": "Device", "kind": "text"},
                    {"key": "pool", "label": "Pool", "kind": "text", "default": "global"},
                    {"key": "save_scope", "label": "Scope", "kind": "enum",
                     "choices": [["Session", "session"], ["Buffer", "buffer"]],
                     "default": "session"},
                    {"key": "pump", "label": "Pump", "kind": "bool", "default": True},
                    {"key": "tag", "label": "Tag", "kind": "text"},
                ],
            },
            {
                "type": "GetSigGenData", "label": "Get SigGen Data",
                "category": "SigGen", "color": sig,
                "props_text": "Copy of window buffer (channels x samples)",
                "pins": [
                    {"name": "Data", "kind": "data", "direction": "output", "data_type": "variant"},
                    {"name": "Channels", "kind": "data", "direction": "output", "data_type": "int"},
                    {"name": "Samples", "kind": "data", "direction": "output", "data_type": "int"},
                    {"name": "Fs", "kind": "data", "direction": "output", "data_type": "float"},
                ],
                "fields": [{"key": "device_name", "label": "Device", "kind": "text"},
                           {"key": "pool", "label": "Pool", "kind": "text", "default": "global"}],
            },
        ],
        "menu": [("Device", [
            ("SigGen", [
                ("Init SigGen Device", "InitSigGenDevice"),
                ("Start SigGen Record", "StartSigGenRecord"),
                ("Stop SigGen Record", "StopSigGenRecord"),
                ("Kill SigGen Device", "KillSigGenDevice"),
                ("Get SigGen Data", "GetSigGenData"),
            ]),
            ("Save", [
                ("Save Device Data", "SaveDeviceData"),
            ]),
            ("Pool", [
                ("Create Device Pool", "CreateDevicePool"),
                ("Add To Device Pool", "AddToDevicePool"),
                ("Kill Device Pool", "KillDevicePool"),
            ]),
        ])],
        "constraints": {
            "pairs": [
                {
                    "family": "siggen",
                    "init_type": "InitSigGenDevice",
                    "kill_type": "KillSigGenDevice",
                    "prop": "device_name",
                    "fallback_prefix": "siggen",
                    "family_label": "SigGen",
                    "entity_noun": "device",
                    "pair_label": "Init/Kill",
                    "article": "an",
                    "ambiguous_label": "SigGen devices registered",
                    "missing_kill_msg": "Node {nid}<{kill_type}>: device '{name}' has no matching {init_type}",
                    "code": "siggen_pairing",
                },
                {
                    "family": "pool",
                    "init_type": "CreateDevicePool",
                    "kill_type": "KillDevicePool",
                    "prop": "pool_name",
                    "fallback_prefix": "pool",
                    "family_label": "DevicePool",
                    "entity_noun": "pool",
                    "pair_label": "Create/Kill",
                    "article": "a",
                    "ambiguous_label": "pools created",
                    "missing_kill_msg": "Node {nid}<{kill_type}>: pool '{name}' has no {init_type}",
                    "code": "pool_pairing",
                },
            ],
            "sources": [
                {
                    "namespace": "pool",
                    "group": "pool",
                    "node_types": ["CreateDevicePool"],
                    "prop": "pool_name",
                    "fallback_prefix": "pool",
                    "unique": True,
                    "duplicate_message": "Node {nid}<{ntype}>: duplicate pool '{key}' (also node {prev_nid})",
                    "code": "pool_reference",
                },
            ],
            "references": [
                {
                    "group": "pool",
                    "code": "pool_reference",
                    "node_types": ["AddToDevicePool"],
                    "prop": "pool_name",
                    "target_namespace": "pool",
                    "allow_empty": False,
                    "allow_auto_single": False,
                    "empty_message": "Node {nid}<{ntype}>: pool_name is empty — select a created pool",
                    "missing_message": "Node {nid}<{ntype}>: pool '{name}' has no CreateDevicePool node (known: {known})",
                },
                {
                    "group": "pool",
                    "code": "pool_reference",
                    "node_types": ["StartSigGenRecord", "StopSigGenRecord", "KillSigGenDevice", "GetSigGenData"],
                    "prop": "pool",
                    "target_namespace": "pool",
                    "allow_empty": True,
                    "allow_auto_single": False,
                    "ignore_values": ["global"],
                    "missing_message": "Node {nid}<{ntype}>: pool '{name}' has no CreateDevicePool node (known: {known})",
                },
            ],
            "roles": {
                "device_init_prefix": {"InitSigGenDevice": "siggen"},
                "device_ref_types": [
                    "StartSigGenRecord", "StopSigGenRecord", "KillSigGenDevice", "GetSigGenData",
                ],
                "pool_create": "CreateDevicePool",
                "pool_add": "AddToDevicePool",
                "pool_kill": "KillDevicePool",
            },
        },
        "rules": """#### SigGen & Device Pool Nodes (Extension: `virtual`)
Device pin rules:
- device pins connect device→device: Init*Device.device (output) → AddToDevicePool.device (input). These are NOT exec/data pins.
- A device output pin feeds AT MOST ONE AddToDevicePool (a device belongs to one pool — exclusive membership). Devices never added to a pool stay in the implicit "global" pool.

| type_name        | input pins               | output pins | props |
|------------------|--------------------------|-------------|-------|
| InitSigGenDevice | exec_in                  | exec_out, device(device) | device_name, channels (1..256), sampling_rate (1..38400), frequency (Hz; ≤0 → 10), freq_step, amplitude_uv, noise_uv, seed, export_format: npz/csv, save_dir, buffer_seconds |
| StartSigGenRecord| exec_in                  | exec_out    | device_name, pool: global/<pool_name> |
| StopSigGenRecord | exec_in                  | exec_out    | device_name, pool, save_scope: session/buffer |
| KillSigGenDevice | exec_in                  | exec_out    | device_name, pool |
| GetSigGenData    | (none, pure data node)   | Data (variant ndarray channels×samples), Channels (int), Samples (int), Fs (float) | device_name, pool |
| SaveDeviceData   | exec_in                  | exec_out, Path, MetaPath, Samples, Duration, Written, Ok | device_name, pool, save_scope: session/buffer, pump: bool, tag |
| CreateDevicePool | exec_in                  | exec_out    | pool_name ("" → fallback key pool#<nid>) |
| AddToDevicePool  | exec_in, device (device) | exec_out    | pool_name (must match a CreateDevicePool) |
| KillDevicePool   | exec_in                  | exec_out    | pool_name ("" + single Create = auto-bind) |

SigGen & Device Pool rules (CRITICAL):
1. InitSigGenDevice ⇄ KillSigGenDevice and CreateDevicePool ⇄ KillDevicePool MUST appear as pairs (validator + editor deletion cascade).
2. Pure software sine source — runs on any machine (no hardware). Channel i frequency = f0 + i·step Hz; amplitude in µV float32; optional deterministic Gaussian noise via seed.
3. All device families share one session registry — device_name must be unique across families.
4. AddToDevicePool.device MUST link from an Init*Device.device output and run on the SAME exec chain right after Init.
5. Devices not added to any pool stay in implicit "global" pool; "global" cannot be created or destroyed.
6. Device reference nodes (Start/Stop/Kill/Get/Save) select pool (default "global"); empty device_name auto-binds the SOLE device of that pool.
7. KillDevicePool unregisters the pool only — member devices keep running and fall back to "global". Dry-run pools/sessions share the "dryrun#" namespace and are cleaned up afterwards.

#### Pattern (virtual): Device + Pool
```
OnGameStart → CreateDevicePool(pool_name="eeg") → InitSigGenDevice(device_name="SG1")
  → AddToDevicePool(pool_name="eeg", device←InitSigGenDevice.device)
  → StartSigGenRecord(pool="eeg", device_name="")
OnFrameUpdate → GetSigGenData(pool="eeg", device_name="") → ...
OnGameStop → StopSigGenRecord(pool="eeg") → KillSigGenDevice(pool="eeg", device_name="SG1")
  → KillDevicePool(pool_name="eeg")
```""",
    }
