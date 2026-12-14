"""OptionalExtensions — 引擎与**可选扩展**之间的唯一接缝。

规则（2026-11-14，外部扩展报告 O9）
----------------------------------
`Application/Core/**` 与 `Application/Runtime/**` **不得**直接
`from Application.Functions.<扩展> import ...`。

原因不是洁癖，是产物形态：导出器按**场景实际用到的节点类型**决定带哪些扩展目录
（`ProjectManager._resolve_export_extensions`）。一个纯核心场景（`OnFrameUpdate` /
`EntitySpawn` / `ext.<某个>.*` 之类不涉及设备 I/O）的产物里
`Application/Functions/<那个扩展>/` 根本不存在。此时任何硬 import 都是
`ModuleNotFoundError` → **成品连窗口都起不来**，而错误发生在引擎自己的启动路径上，
扩展作者既看不见也无法规避。

实测（2026-11-14）: 纯核心场景 `EmptyGame` 导出的成品启动即崩:

    ModuleNotFoundError: No module named 'Application.Functions.SerialParallelDevice'

### 语义（三条，别混）

| 情形 | 结果 |
|---|---|
| 扩展**目录不存在**（本次没有随包分发） | 返回 `absent`，打一行 info，**不抛** —— 这是正常形态 |
| 扩展存在，调用**成功** | 返回 `ok` |
| 扩展存在，调用**失败**（端口/服务/依赖） | `required=True` → **抛**；`required=False` → 告警 |

第三条的方向是刻意的：设备 I/O 起不来却继续跑实验 = 静默丢刺激。所以"存在但坏掉"
是硬错误；"根本不存在"不是错误。

这与 `SerialParallelDevice.extension.on_engine_start()` 的契约一致
（"失败不吞"），区别只是**调用方**从扩展换成了引擎的接缝模块 —— 于是引擎不再需要
认识任何具体扩展的名字来启动，只需在这里登记一次。

### 使用

```python
from Application.Core.Extension.OptionalExtensions import start_io, stop_io, call

start_io("runtime")          # 起不来真实故障时抛；产物没有该扩展时静默跳过
stop_io("runtime")           # 释放租约（关闭路径，失败只告警）
call("VirtualDevice", "close_all")   # 兜底清理（缺席/失败都只告警）
```

为什么住在 `Core/Extension/` 而不是 `Runtime/`：`Core/NodeGraph/validation/dry_run`
也要用它（干跑清理设备会话），放在 Runtime 会形成 Core → Runtime 反向依赖。
"""

from __future__ import annotations

import importlib
import importlib.util
import os

#: 运行时可选集成的登记表（扩展目录名 / 一句话用途）。
#: 新增一项 = 引擎自愿支持该扩展；不登记也不会崩，只是不主动集成。
INTEGRATIONS = {
    "SerialParallelDevice": "device I/O (serial / parallel writes)",
    "VirtualDevice": "virtual EEG device sessions (cleanup safety net)",
    "BCIAlgorithm": "epoch datasets (cleanup safety net)",
}

_FUNCS_PARENT = "Application.Functions"

#: 环境变量逃生阀（设为 0 / off / false 时跳过启动 spd-io，返回 "disabled"）
_IO_DISABLE_ENV_VARS = ("FVE_DEVICE_IO", "MGE_DEVICE_IO")
_IO_DISABLE_VALUES = frozenset({"0", "off", "false"})

#: 本文件位于 `<Application>/Core/Extension/OptionalExtensions.py` → 三级向上 = `<Application>`
#: （不依赖 `Application.__file__`：命名空间包下它是 None）
_APP_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _extension_dir(name: str) -> str:
    """扩展目录的绝对路径（与导出器的判定单位一致 = 目录）。"""
    name = str(name or "")
    if not name:
        return ""
    return os.path.join(_APP_DIR, "Functions", name)


def available(name: str) -> bool:
    """该扩展在**本进程可见的安装**里是否存在（不 import 扩展代码）。

    主判据是**目录存在**（与导出器同一个单位：导出器删/留的就是目录）；
    兜底再用 `find_spec`，兜住以 zip/egg 形态安装的非目录布局。
    """
    name = str(name or "")
    if not name:
        return False
    directory = _extension_dir(name)
    if directory and os.path.isdir(directory):
        return True
    try:
        return importlib.util.find_spec(f"{_FUNCS_PARENT}.{name}") is not None
    except (ImportError, AttributeError, ValueError):
        return False


def module(name: str):
    """导入可选扩展并返回模块对象；**不存在时返回 None**（不抛）。

    给需要多个函数的调用点用（例: 干跑清理要 `list_sessions`/`kill_device`/
    `destroy_pool` 一起用）。单个函数请用 `call()` —— 它把"缺席/失败"的差别
    已经包好了。
    """
    if not available(name):
        return None
    try:
        return importlib.import_module(f"{_FUNCS_PARENT}.{name}")
    except Exception as exc:  # noqa: BLE001 — 目录在但 import 炸（缺依赖等）
        print(f"[Runtime] WARNING: optional integration {name} failed to import: "
              f"{type(exc).__name__}: {exc}")
        return None


def call(name: str, func: str, *args, required: bool = False, **kwargs):
    """调用可选扩展里的一个函数 → `(ok, detail)`。

    Args:
        required: 扩展**存在**但调用失败时是否上抛。缺席永远不上抛。
    """
    if not available(name):
        return False, "absent"
    try:
        module = importlib.import_module(f"{_FUNCS_PARENT}.{name}")
    except Exception as exc:  # noqa: BLE001 — 目录在但 import 炸（缺依赖等）
        if required:
            raise
        print(f"[Runtime] WARNING: optional integration {name} failed to import: "
              f"{type(exc).__name__}: {exc}")
        return False, f"{type(exc).__name__}: {exc}"
    fn = getattr(module, func, None)
    if not callable(fn):
        detail = f"{name}.{func} is not callable"
        if required:
            raise AttributeError(detail)
        print(f"[Runtime] WARNING: optional integration {detail}")
        return False, detail
    try:
        fn(*args, **kwargs)
        return True, "ok"
    except Exception as exc:  # noqa: BLE001
        if required:
            raise
        print(f"[Runtime] WARNING: optional integration {name}.{func} failed: "
              f"{type(exc).__name__}: {exc}")
        return False, f"{type(exc).__name__}: {exc}"


def _io_disabled_by_env() -> bool:
    """检查是否通过环境变量显式禁用设备 I/O 启动。"""
    for env_name in _IO_DISABLE_ENV_VARS:
        raw = os.environ.get(env_name)
        if raw is not None and raw.strip() != "":
            return raw.strip().lower() in _IO_DISABLE_VALUES
    return False


_GRAPH_CONTAINER_KEYS = (
    "node_graph", "node_graph_data", "graph", "canvas",
    "nodes", "node_groups", "groups", "macros", "subgraphs", "subgraph", "scenes",
)
_NODE_DICT_SKIP_KEYS = frozenset({"props", "pin_ids", "pos", "links", "alias", "description"})


def _collect_node_types(obj, out: set[str], seen: set[int]) -> None:
    """递归提取场景/画布/字典（含嵌套宏组）中的所有节点类型名。"""
    if obj is None or isinstance(obj, (str, bytes, int, float, bool)):
        return
    oid = id(obj)
    if oid in seen:
        return
    seen.add(oid)

    if isinstance(obj, dict):
        is_node_dict = False
        for key in ("node_type", "type"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                out.add(val.strip())
                is_node_dict = True
        if not is_node_dict and ("pin_ids" in obj or "props" in obj):
            is_node_dict = True

        # 已知图/场景/宏组容器键优先递归
        for key in _GRAPH_CONTAINER_KEYS:
            if key in obj:
                _collect_node_types(obj[key], out, seen)

        # 处理 {node_id: node_dict} / {group_id: group_dict} / {scene_name: Scene} 等映射
        if not is_node_dict:
            for key, val in obj.items():
                if key in _GRAPH_CONTAINER_KEYS or key in _NODE_DICT_SKIP_KEYS:
                    continue
                _collect_node_types(val, out, seen)
        return

    if isinstance(obj, (list, tuple, set, frozenset)):
        for item in obj:
            _collect_node_types(item, out, seen)
        return

    # 对象形式（Scene / NodeCanvas / NodeInstance / SceneManager 等）
    ntype = getattr(obj, "node_type", None)
    if isinstance(ntype, str) and ntype.strip():
        out.add(ntype.strip())

    for attr in ("node_graph", "node_graph_data", "node_groups"):
        sub = getattr(obj, attr, None)
        if sub is not None:
            _collect_node_types(sub, out, seen)

    nodes_attr = getattr(obj, "nodes", None)
    if isinstance(nodes_attr, dict):
        for inst in nodes_attr.values():
            _collect_node_types(inst, out, seen)
    elif nodes_attr is not None:
        _collect_node_types(nodes_attr, out, seen)

    unknown_attr = getattr(obj, "unknown_node_types", None)
    if isinstance(unknown_attr, dict):
        for unk_type in unknown_attr:
            if isinstance(unk_type, str) and unk_type.strip():
                out.add(unk_type.strip())

    scene_attr = getattr(obj, "scene", None)
    if isinstance(scene_attr, dict):
        for scn in scene_attr.values():
            _collect_node_types(scn, out, seen)
    elif scene_attr is not None:
        _collect_node_types(scene_attr, out, seen)


def _spd_registered_node_types() -> set[str]:
    """从 NodePackRegistry 收集归属 SerialParallelDevice 的节点类型名（不触发导入扩展）。"""
    types: set[str] = set()
    try:
        from Application.Core.NodeGraph.node_packs import NodePackRegistry
    except Exception:  # noqa: BLE001
        return types

    packs = getattr(NodePackRegistry, "_packs", None) or {}
    for pack in packs.values():
        if not isinstance(pack, dict):
            continue
        owner = str(pack.get("owner") or "").strip().lower()
        pack_id = str(pack.get("id") or "").strip().lower()
        pack_dir = str(pack.get("dir") or "").strip()
        dir_name = os.path.basename(os.path.normpath(pack_dir)) if pack_dir else ""
        if owner == "device" or pack_id == "device" or dir_name == "SerialParallelDevice":
            for t in (pack.get("types") or ()):
                if isinstance(t, str) and t.strip():
                    types.add(t.strip())

    type_owner = getattr(NodePackRegistry, "_type_owner", None) or {}
    for t, owner in type_owner.items():
        if str(owner or "").strip().lower() == "device":
            types.add(str(t))
    return types


def _node_type_category(type_name: str) -> str:
    """查询已注册节点类型的 category（未注册或不可用返回空串）。"""
    try:
        from Application.Core.NodeGraph.node_types import _TYPES
    except Exception:  # noqa: BLE001
        return ""
    tdef = _TYPES.get(type_name)
    return str(getattr(tdef, "category", "") or "") if tdef is not None else ""


def scene_device_io_needs(scenes) -> tuple[bool, bool]:
    """检查场景/节点图是否需要设备 I/O 线程及并口复位 → `(needs_io, needs_parallel)`。

    支持 `Scene`、`NodeCanvas`、字典（`node_graph` / `node_graph_data` / `nodes` /
    嵌套 `node_groups` 宏组）以及它们的可迭代集合。
    """
    node_types: set[str] = set()
    _collect_node_types(scenes, node_types, set())
    if not node_types:
        return False, False

    spd_types = _spd_registered_node_types()
    needs_io = False
    needs_parallel = False

    for ntype in node_types:
        lower = ntype.lower()
        cat_lower = _node_type_category(ntype).lower()
        is_parallel = (
            ntype.startswith("Parallel")
            or "parallel" in lower
            or "parallel" in cat_lower
        )
        is_io = (
            is_parallel
            or ntype in spd_types
            or ntype.startswith("Serial")
        )
        if is_parallel:
            needs_parallel = True
            needs_io = True
        elif is_io:
            needs_io = True
        if needs_io and needs_parallel:
            break

    return needs_io, needs_parallel


def start_io(owner: str = "runtime", *, reset_parallel: bool = True) -> bool | str:
    """启动设备 I/O 层（串口/并口发送线程）。

    返回值:
      - `"disabled"`: 被 `FVE_DEVICE_IO` / `MGE_DEVICE_IO` 环境变量显式关闭
      - `True`: 已启动 / 已获取租约
      - `False`: 产物不含该扩展（正常：纯核心 / 纯采集场景）

    含该扩展但起不来 → **抛**（继续跑 = 静默丢刺激）。
    """
    if _io_disabled_by_env():
        print("[Runtime] SerialParallelDevice skipped — disabled via FVE_DEVICE_IO / MGE_DEVICE_IO")
        return "disabled"
    name = "SerialParallelDevice"
    ok, detail = call(name, "start", owner, required=True, reset_parallel=reset_parallel)
    if ok:
        return True
    if detail == "absent":
        print(f"[Runtime] {name} not in this build — {INTEGRATIONS[name]} disabled "
              f"(scene uses no {name} nodes; expected for extension-free products)")
    return False


def stop_io(owner: str = "runtime") -> None:
    """释放设备 I/O 租约（关闭路径：缺席/失败都只告警，绝不阻断退出）。"""
    call("SerialParallelDevice", "stop", owner)


def stop_all_io() -> None:
    """进程退出时释放**全部** I/O 租约（含编辑器残留；同样不阻断退出）。"""
    call("SerialParallelDevice", "stop_all")


def status() -> dict:
    """诊断快照（`extension.list` / 日志 / 测试用）。"""
    return {
        "integrations": {
            name: {"available": available(name), "purpose": purpose}
            for name, purpose in sorted(INTEGRATIONS.items())
        }
    }


__all__ = [
    "INTEGRATIONS", "available", "module", "call",
    "scene_device_io_needs", "start_io", "stop_io", "stop_all_io", "status",
]
