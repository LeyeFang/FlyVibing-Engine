"""Workspace system preamble & starter paradigm registry for built-in ACP agent.

Pure string builders (zero ImGui, zero threads, zero external dependencies).
"""

from __future__ import annotations

STARTER_IDS: tuple[str, ...] = ("ssvep", "mi", "cue_window", "diagnose")

_STATIC_WORKSPACE_PREAMBLE = """[FlyVibing Neuro-Engineering Workspace]
Use the FlyVibing NodeEditor CLI via terminal for scene/node-graph work:
  python -m flyvibing_node_editor.cli <subcommand> [args]

Core rules:
1. Progressive disclosure: run `rules` to list sections, then `rules "<Section>"` for only what you need (never `--all`). Use `pins <NodeType>` for exact pin contracts and `groups` for neuro-paradigm group templates. Do not inspect flyvibing_node_editor or engine source files--`rules`, `pins`, and `groups` are self-contained.
2. Strict scene safety: NEVER edit `.scene` JSON directly with file-edit tools or ad-hoc scripts. Always mutate the target `.scene` path IN PLACE (never copy to a new `.scene` filename) via CLI, running a dry-run first before adding `--write`.
3. Patch ops quick syntax (`patch --scene S --patch ops.json [--write] [--expect-hash SHA]` or `apply-ops`; `rules "Patch Ops Reference"` for full details):
   - `{"op":"add_node","type":"<Type>","alias":"name","pos":[x,y],"props":{...}}` (set `"mode":"pin"` on `VarSet`/`TimeTrigger` when driven by data wires)
   - `{"op":"set_props","node":"@alias","props":{...}}`
   - `{"op":"link"|"unlink","from":["@a","Pin"],"to":["@b","Pin"]}` (groups use `["@g","entry"|"done"]`)
   - `{"op":"add_group","group_type":"cue_window|mi_select|hide_group|...","alias":"g","params":{...}}`
   - Single-edge shorthand: `link`/`unlink --scene S --from @a.Pin --to @b.Pin [--write]`
   - Spec paradigm builder: `build --spec spec.json --out graph.json` then `apply --scene S --graph graph.json`
4. Targeted verification:
   - Static graph edits (`set_props`/`link`/`unlink`): verify with `find` or `query` (skip `simulate` unless timing or runtime behavior is requested).
   - Timing/frequency/paradigm tasks (SSVEP, fixation `cue_window`, MI/Oddball trials): verify with `flow --json` and `simulate --seconds T --fps FPS`, then report measured values concisely."""


def build_workspace_preamble(
    *,
    cwd: str = "",
    scene_path: str = "",
    mcp_attached: bool = False,
) -> str:
    """Build a compact (~360-token) FlyVibing Neuro-Engineering workspace bootstrap preamble."""
    parts: list[str] = [_STATIC_WORKSPACE_PREAMBLE]
    ctx_lines: list[str] = []
    if str(cwd or "").strip():
        ctx_lines.append(f"Workspace: {str(cwd).strip()}")
    if str(scene_path or "").strip():
        ctx_lines.append(f"Active scene: {str(scene_path).strip()}")
    if mcp_attached:
        ctx_lines.append(
            "Live Editor MCP (flyvibing-editor) is attached: use `engine_help` / `engine_call` "
            "for live Editor/PIE inspection & validation alongside CLI commands."
        )
    if ctx_lines:
        parts.append("\n".join(ctx_lines))
    return "\n\n".join(parts)


def compose_first_turn_prompt(
    user_text: str,
    *,
    cwd: str = "",
    scene_path: str = "",
    mcp_attached: bool = False,
) -> str:
    """Prepend workspace bootstrap preamble before the user's first message in a session."""
    body = str(user_text or "").strip()
    preamble = build_workspace_preamble(
        cwd=cwd,
        scene_path=scene_path,
        mcp_attached=mcp_attached,
    )
    if not body:
        return preamble
    return f"{preamble}\n\n---\n\n{body}"
