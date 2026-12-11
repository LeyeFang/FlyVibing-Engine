"""BCI node pack — FBCSP / CCA / Epoch 数据集节点（2026-10-20 从核心迁出）。

节点声明与 `Core/NodeGraph/node_types` 解耦；type 名保持不变。
求值器在本目录 `evaluator.py` / `evaluator_epoch.py`，由本文件注册。
本文件不得 import Editor / imgui。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _load_local(module_name: str, filename: str) -> None:
    """Load a sibling evaluator without importing the heavy package facade."""
    # Re-execute on re-registration: unregister_owner may have removed the
    # evaluator while the module object remained in sys.modules.
    sys.modules.pop(module_name, None)
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(module_name, str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load BCI evaluator: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)


def register() -> dict:
    # Evaluators live in this extension directory; import them only when the
    # BCI pack is discovered, never from Core/NodeGraph.
    _load_local("mge_bci_evaluator", "evaluator.py")
    _load_local("mge_bci_evaluator_epoch", "evaluator_epoch.py")
    algo = (0.600, 0.360, 0.720)
    epoch = (0.290, 0.680, 0.600)
    return {
        "id": "bci",
        "name": "BCI Algorithm",
        "owner": "bci",
        "signature": "@Official",
        "nodes": [
            {
                "type": "InitFBCSP", "label": "Init FBCSP", "category": "Algorithm", "color": algo,
                "props_text": "Register FBCSP spec (n_components / classifier / bands [+]) — bands empty = plain CSP",
                "has_widget": True,
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                ],
            },
            {
                "type": "TrainFBCSP", "label": "Train FBCSP", "category": "Algorithm", "color": algo,
                "props_text": "Train (blocks until done) or load a model; keep on a repeatedly-triggered chain",
                "has_widget": True,
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                ],
            },
            {
                "type": "TestFBCSP", "label": "Test FBCSP", "category": "Algorithm", "color": algo,
                "props_text": "Signal in → Label out (trained model by model_name)",
                "has_widget": True,
                "pins": [
                    {"name": "Data", "kind": "data", "direction": "input", "data_type": "variant"},
                    {"name": "Samples", "kind": "data", "direction": "input", "data_type": "int"},
                    {"name": "Label", "kind": "data", "direction": "output", "data_type": "int"},
                    {"name": "Confidence", "kind": "data", "direction": "output", "data_type": "float"},
                ],
            },
            {
                "type": "TestCCA", "label": "Test CCA", "category": "Algorithm", "color": algo,
                "props_text": "CCA (training-free): Data+Fs → Label(idx)/Score/Freq — freq groups [+], >=2",
                "has_widget": True,
                "pins": [
                    {"name": "Data", "kind": "data", "direction": "input", "data_type": "variant"},
                    {"name": "Samples", "kind": "data", "direction": "input", "data_type": "int"},
                    {"name": "Fs", "kind": "data", "direction": "input", "data_type": "float"},
                    {"name": "Label", "kind": "data", "direction": "output", "data_type": "int"},
                    {"name": "Score", "kind": "data", "direction": "output", "data_type": "float"},
                    {"name": "Freq", "kind": "data", "direction": "output", "data_type": "float"},
                ],
            },
            {
                "type": "EpochAppend", "label": "Append Epoch", "category": "Epoch", "color": epoch,
                "props_text": "Append one epoch (channels x samples) + label — link Get*Data outputs",
                "has_widget": True,
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                    {"name": "Data", "kind": "data", "direction": "input", "data_type": "variant"},
                    {"name": "Samples", "kind": "data", "direction": "input", "data_type": "int"},
                    {"name": "Fs", "kind": "data", "direction": "input", "data_type": "float"},
                    {"name": "Label", "kind": "data", "direction": "input", "data_type": "float"},
                ],
            },
            {
                "type": "EpochCount", "label": "Count Epochs", "category": "Epoch", "color": epoch,
                "props_text": "Dataset stats — gate training with Count (pure data node)",
                "has_widget": True,
                "pins": [
                    {"name": "Count", "kind": "data", "direction": "output", "data_type": "int"},
                    {"name": "Classes", "kind": "data", "direction": "output", "data_type": "int"},
                    {"name": "Channels", "kind": "data", "direction": "output", "data_type": "int"},
                    {"name": "Fs", "kind": "data", "direction": "output", "data_type": "float"},
                ],
            },
            {
                "type": "EpochClear", "label": "Clear Epochs", "category": "Epoch", "color": epoch,
                "props_text": "Clear a dataset (idempotent)",
                "has_widget": True,
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                ],
            },
            {
                "type": "EpochSave", "label": "Save Epoch Dataset", "category": "Epoch", "color": epoch,
                "props_text": "Save dataset as npz — dry-run computes path only",
                "has_widget": True,
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                ],
            },
            {
                "type": "EpochLoad", "label": "Load Epoch Dataset", "category": "Epoch", "color": epoch,
                "props_text": "Load dataset from npz (mode: replace/append)",
                "has_widget": True,
                "pins": [
                    {"name": "exec_in", "kind": "exec", "direction": "input"},
                    {"name": "exec_out", "kind": "exec", "direction": "output"},
                ],
            },
        ],
        "menu": [("BCI", [
            ("Epoch", [
                ("Append Epoch", "EpochAppend"),
                ("Count Epochs", "EpochCount"),
                ("Clear Epochs", "EpochClear"),
                ("Save Epoch Dataset", "EpochSave"),
                ("Load Epoch Dataset", "EpochLoad"),
            ]),
            ("Algorithm", [
                ("Init FBCSP", "InitFBCSP"),
                ("Train FBCSP", "TrainFBCSP"),
                ("Test FBCSP", "TestFBCSP"),
                ("Test CCA", "TestCCA"),
            ]),
        ])],
        "constraints": {
            "sources": [
                {
                    "namespace": "epoch",
                    "group": "epoch",
                    "node_types": ["EpochAppend", "EpochLoad"],
                    "prop": "epochs_name",
                    "fallback_prefix": "epochs",
                },
                {
                    "namespace": "bci_spec",
                    "group": "bci",
                    "node_types": ["InitFBCSP"],
                    "prop": "model_name",
                    "fallback_prefix": "model",
                },
                {
                    "namespace": "bci_model",
                    "group": "bci",
                    "node_types": ["TrainFBCSP"],
                    "prop": "model_name",
                    "fallback_prefix": "model",
                },
            ],
            "references": [
                {
                    "group": "epoch",
                    "code": "epoch_reference",
                    "node_types": ["EpochCount", "EpochClear", "EpochSave"],
                    "prop": "epochs_name",
                    "target_namespace": "epoch",
                    "allow_empty": False,
                    "allow_auto_single": True,
                    "missing_message": "Node {nid}<{ntype}>: dataset '{name}' has no EpochAppend/EpochLoad node (known: {known})",
                    "unbound_message": "Node {nid}<{ntype}>: unbound dataset reference — set epochs_name (canvas sources: {known})",
                },
                {
                    "group": "bci",
                    "code": "bci_reference",
                    "node_types": ["TrainFBCSP"],
                    "when_prop": {"key": "mode", "default": "train", "not_equals": "load"},
                    "prop": "model_name",
                    "target_namespace": "bci_spec",
                    "allow_empty": False,
                    "allow_auto_single": True,
                    "missing_message": "Node {nid}<{ntype}>: spec '{name}' has no InitFBCSP node (known: {known})",
                    "unbound_message": "Node {nid}<{ntype}>: unbound spec — set model_name (canvas InitFBCSP: {known})",
                },
                {
                    "group": "bci",
                    "code": "bci_reference",
                    "node_types": ["TrainFBCSP"],
                    "when_prop": {"key": "mode", "default": "train", "not_equals": "load"},
                    "prop": "dataset_name",
                    "target_namespace": "epoch",
                    "allow_empty": False,
                    "allow_auto_single": True,
                    "missing_message": "Node {nid}<{ntype}>: dataset '{name}' has no EpochAppend/EpochLoad node (known: {known})",
                    "unbound_message": "Node {nid}<{ntype}>: unbound dataset — set dataset_name (canvas sources: {known})",
                },
                {
                    "group": "bci",
                    "code": "bci_reference",
                    "node_types": ["TestFBCSP"],
                    "prop": "model_name",
                    "target_namespace": "bci_model",
                    "allow_empty": False,
                    "allow_auto_single": True,
                    "missing_message": "Node {nid}<{ntype}>: model '{name}' has no TrainFBCSP node (known: {known})",
                    "unbound_message": "Node {nid}<{ntype}>: unbound model — set model_name (canvas TrainFBCSP: {known})",
                },
            ],
            "prop_checks": [
                {
                    "group": "bci",
                    "code": "bci_reference",
                    "node_type": "TrainFBCSP",
                    "when_prop": {"key": "mode", "default": "train", "equals": "load"},
                    "prop": "model_path",
                    "rule": "non_empty",
                    "message": "Node {nid}<{ntype}>: mode=load requires model_path",
                },
                {
                    "group": "bci",
                    "code": "bci_reference",
                    "node_type": "TestCCA",
                    "prop": "freqs",
                    "rule": "min_len",
                    "min_len": 2,
                    "message": "Node {nid}<{ntype}>: needs at least 2 reference frequencies (got {n})",
                },
            ],
            "roles": {
                "epoch_append": "EpochAppend",
                "epoch_load": "EpochLoad",
                "algo_init": "InitFBCSP",
                "algo_train": "TrainFBCSP",
            },
        },
        "rules": """#### Epoch Dataset Nodes (Extension: `bci`)
| type_name   | input pins | output pins | props |
|-------------|------------|-------------|-------|
| EpochAppend | exec_in, Data (variant), Samples (int), Fs (float), Label (float) | exec_out | epochs_name ("" → fallback key epochs#<nid>) |
| EpochCount  | (none, pure data node) | Count (int), Classes (int), Channels (int), Fs (float) | epochs_name |
| EpochClear  | exec_in | exec_out | epochs_name |
| EpochSave   | exec_in | exec_out | epochs_name, save_dir ("."=cwd) |
| EpochLoad   | exec_in | exec_out | epochs_name, file_path (npz), mode: replace/append |

Epoch dataset rules (CRITICAL):
1. One epoch = one trial segment (channels × samples); appends stack along dim0. EpochAppend trims to Samples; Data and Label pins MUST be connected (validator enforces).
2. All epochs in one dataset share channels count and fs — fixed by the first append (mismatch → error logged, epoch skipped). Samples=0 appends are skipped with a log.
3. NO Create/Kill pairing (pure in-memory container). Reference nodes (Count/Clear/Save) bind by epochs_name; empty name + exactly one source (Append/Load) on canvas = auto-bind; otherwise static error.
4. Collect-then-train pattern: append during a trial loop → EpochCount.Count → Compare → Branch gates training; EpochSave persists npz (real runs only); EpochLoad reads offline datasets (works in dry-run).

#### BCI Algorithm Nodes (Extension: `bci` — FBCSP / CCA)
| type_name   | input pins | output pins | props |
|-------------|------------|-------------|-------|
| InitFBCSP   | exec_in | exec_out | model_name ("" → model#<nid>), n_components (1..8), classifier: LDA/SVM, bands: [[lo,hi], ...] (packed list; empty = plain CSP) |
| TrainFBCSP  | exec_in | exec_out | model_name, dataset_name, mode: train/load, model_path (load), save_path (opt) |
| TestFBCSP   | Data (variant), Samples (int) | Label (int), Confidence (float) | model_name |
| TestCCA     | Data (variant), Samples (int), Fs (float) | Label (int idx), Score (float), Freq (float) | freqs: [f, ...] (>=2, no upper limit), n_harmonics (1..8) |

BCI algorithm rules (CRITICAL):
1. InitFBCSP registers a spec (hyperparams) under model_name; TrainFBCSP(train) binds the spec + an Epoch dataset (both by name; empty + single canvas source = auto-bind) and registers the trained model under the SAME key; TestFBCSP binds a trained model by name.
2. Training = SYNCHRONIZED WAIT: TrainFBCSP blocks the exec flow while a background worker trains; on completion the SAME exec walk continues downstream once. Put it on a repeatedly-triggered chain (not OnGameStart-only). Dry-run trains synchronously.
3. Training needs EXACTLY 2 classes in the dataset. Classifier math: closed-form LDA or linear SVM (scipy.optimize, deterministic) — no sklearn dependency.
4. mode=load bypasses training and loads a model from model_path; save_path (train mode) writes npz.
5. TestCCA is training-free: references = sin/cos harmonics of each candidate frequency; Label = argmax canonical correlation (index into freqs), Score = correlation, Freq = frequency value. At least 2 frequencies required.
6. bands/freqs are PACKED lists (UI unpacks into rows; MCP sets/replaces atomically). Models and datasets share the "dryrun#" namespace during validation and are purged afterwards.""",
    }
