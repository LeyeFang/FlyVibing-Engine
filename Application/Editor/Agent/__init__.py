"""Application/Editor/Agent — Built-in ACP (Agent Client Protocol) bridge."""

from Application.Editor.Agent.AcpClient import AcpClient, AcpError
from Application.Editor.Agent.AcpPresets import (
    BUILTIN_PRESETS,
    PRESET_IDS,
    AcpPreset,
    build_editor_mcp_server,
    discover_presets,
    get_preset,
    resolve_command,
    resolve_launch_spec,
)
from Application.Editor.Agent.AgentPrompts import (
    STARTER_IDS,
    build_workspace_preamble,
    compose_first_turn_prompt,
)
from Application.Editor.Agent.AgentService import AgentService

__all__ = [
    "AcpClient",
    "AcpError",
    "AcpPreset",
    "BUILTIN_PRESETS",
    "PRESET_IDS",
    "STARTER_IDS",
    "AgentService",
    "build_editor_mcp_server",
    "build_workspace_preamble",
    "compose_first_turn_prompt",
    "discover_presets",
    "get_preset",
    "resolve_command",
    "resolve_launch_spec",
]
