"""ACP presets, executable discovery, and Editor MCP launch specification.

Pure configuration/path resolution (zero ImGui or thread dependencies).
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import os
import shlex
import shutil
import sys


@dataclass(frozen=True)
class AcpPreset:
    """Built-in or custom ACP agent server preset."""

    id: str
    label: str
    command: str
    args: tuple[str, ...]
    description: str


BUILTIN_PRESETS: tuple[AcpPreset, ...] = (
    AcpPreset(
        id="qodercli",
        label="Qoder CLI",
        command="qodercli",
        args=("--acp",),
        description="Local Qoder CLI over ACP stdio",
    ),
    AcpPreset(
        id="codebuddy",
        label="CodeBuddy CLI",
        command="codebuddy",
        args=("--acp",),
        description="Local CodeBuddy CLI over ACP stdio",
    ),
    AcpPreset(
        id="opencode",
        label="OpenCode",
        command="opencode",
        args=("acp",),
        description="Local OpenCode CLI over ACP stdio",
    ),
    AcpPreset(
        id="claude",
        label="Claude Code (ACP)",
        command="npx",
        args=("-y", "@agentclientprotocol/claude-agent-acp"),
        description="Claude Code via npx ACP adapter",
    ),
    AcpPreset(
        id="custom",
        label="Custom ACP",
        command="",
        args=(),
        description="Custom local ACP executable and arguments",
    ),
)

PRESET_IDS: tuple[str, ...] = tuple(p.id for p in BUILTIN_PRESETS)
_PRESET_MAP: dict[str, AcpPreset] = {p.id: p for p in BUILTIN_PRESETS}


def get_preset(preset_id: str) -> AcpPreset:
    """Return preset matching id, falling back to qodercli."""
    return _PRESET_MAP.get(str(preset_id or "").strip(), BUILTIN_PRESETS[0])


def resolve_command(command: str) -> str | None:
    """Resolve executable path cleanly for subprocess.Popen (Windows .cmd safe).

    On Windows, npm installs both `.ps1` and `.cmd` shims. `subprocess.Popen`
    cannot execute `.ps1` directly without a PowerShell wrapper, so we prefer
    `.cmd`/`.exe`/`.bat` before generic `shutil.which`.
    """
    raw = str(command or "").strip().strip('"')
    if not raw:
        return None
    if os.path.isabs(raw) and os.path.isfile(raw):
        return os.path.normpath(raw)
    if os.name == "nt":
        stem, ext = os.path.splitext(raw)
        if not ext or ext.lower() == ".ps1":
            for suffix in (".cmd", ".exe", ".bat", ".com"):
                hit = shutil.which(stem + suffix)
                if hit:
                    return os.path.normpath(hit)
        hit = shutil.which(raw)
        if hit:
            hit_stem, hit_ext = os.path.splitext(hit)
            if hit_ext.lower() == ".ps1":
                for suffix in (".cmd", ".exe", ".bat", ".com"):
                    alt = hit_stem + suffix
                    if os.path.isfile(alt):
                        return os.path.normpath(alt)
            return os.path.normpath(hit)
        return None
    hit = shutil.which(raw)
    return os.path.normpath(hit) if hit else None


def parse_args(args_override: str, default_args: tuple[str, ...] = ()) -> list[str]:
    """Split user-supplied CLI argument string into argv tokens."""
    raw = str(args_override or "").strip()
    if not raw:
        return list(default_args)
    parts = shlex.split(raw, posix=(os.name != "nt"))
    if os.name == "nt":
        cleaned = []
        for token in parts:
            if len(token) >= 2 and token[0] == token[-1] and token[0] in ('"', "'"):
                cleaned.append(token[1:-1])
            else:
                cleaned.append(token)
        return cleaned
    return parts


def resolve_launch_spec(
    preset_id: str,
    command_override: str = "",
    args_override: str = "",
) -> tuple[str | None, list[str], str]:
    """Return (resolved_executable, argv, display_command) for a launch config."""
    preset = get_preset(preset_id)
    raw_cmd = str(command_override or "").strip() or preset.command
    args = parse_args(args_override, preset.args)
    resolved = resolve_command(raw_cmd)
    return resolved, args, raw_cmd


def discover_presets() -> list[dict]:
    """Probe availability of every built-in preset on the local machine."""
    rows: list[dict] = []
    for preset in BUILTIN_PRESETS:
        resolved = resolve_command(preset.command) if preset.command else None
        rows.append({
            "id": preset.id,
            "label": preset.label,
            "command": preset.command,
            "args": list(preset.args),
            "resolved": resolved,
            "available": bool(resolved),
            "description": preset.description,
        })
    return rows


def find_repo_root() -> str:
    """Locate FlyVibing-Engine root directory (marker: startup.bat)."""
    cur = os.path.dirname(os.path.abspath(__file__))
    while cur:
        if os.path.isfile(os.path.join(cur, "startup.bat")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.getcwd()


def _tools_repo_dir() -> str | None:
    env_dir = os.environ.get("FLYVIBING_UTILS_DIR", "").strip()
    candidates = []
    if env_dir:
        candidates.append(env_dir)
    repo = find_repo_root()
    candidates.append(os.path.join(os.path.dirname(repo), "FlyVibing-User-And-Developer-Utils"))
    for cand in candidates:
        pkg_dir = os.path.join(cand, "packages", "editor-mcp", "src", "engine_editor_mcp")
        if os.path.isdir(pkg_dir):
            return os.path.normpath(cand)
    return None


def build_editor_mcp_server(port: int) -> dict | None:
    """Build ACP mcpServers entry attaching FlyVibing Editor MCP when discoverable."""
    port_str = str(int(port))
    exe = shutil.which("engine-editor-mcp")
    if exe:
        return {
            "name": "flyvibing-editor",
            "command": os.path.normpath(exe),
            "args": [],
            "env": [{"name": "MGE_EDITOR_MCP_PORT", "value": port_str}],
        }
    if importlib.util.find_spec("engine_editor_mcp") is not None:
        return {
            "name": "flyvibing-editor",
            "command": sys.executable,
            "args": ["-m", "engine_editor_mcp"],
            "env": [{"name": "MGE_EDITOR_MCP_PORT", "value": port_str}],
        }
    tools_dir = _tools_repo_dir()
    if tools_dir:
        src_dir = os.path.join(tools_dir, "packages", "editor-mcp", "src")
        return {
            "name": "flyvibing-editor",
            "command": sys.executable,
            "args": ["-m", "engine_editor_mcp"],
            "env": [
                {"name": "MGE_EDITOR_MCP_PORT", "value": port_str},
                {"name": "PYTHONPATH", "value": src_dir},
            ],
        }
    return None
