"""STDIO MCP server exposing deterministic Blender pipeline tools."""

from __future__ import annotations

from typing import Any

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:  # pragma: no cover - mcp<2 compatibility
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[import-not-found,no-redef]

from blender_agent_pipeline.env_check import check_environment
from blender_agent_pipeline.gates import GateViolationError, get_state
from blender_agent_pipeline.gates import approve_stage as _approve_stage
from blender_agent_pipeline.manifest import verify_manifest as _verify_manifest
from blender_agent_pipeline.runner import run_headless_render as _run_headless_render

mcp = MCPServer("blender-agent-pipeline")


@mcp.tool()
def env_check(blender_path: str | None = None) -> dict[str, Any]:
    """Check Blender binary availability and version without mutating state."""
    return check_environment(blender_path=blender_path)


@mcp.tool()
def get_pipeline_state(project_dir: str, create_if_missing: bool = False) -> dict[str, Any]:
    """Read current pipeline stage state, optionally initializing DRAFT if missing."""
    return get_state(project_dir=project_dir, create_if_missing=create_if_missing)


@mcp.tool()
def approve_stage(
    project_dir: str,
    target_stage: str,
    approved_by: str,
    preview_path: str | None = None,
) -> dict[str, Any]:
    """Advance pipeline state by one strict sequential stage."""
    try:
        result = _approve_stage(
            project_dir=project_dir,
            target_stage=target_stage,
            approved_by=approved_by,
            preview_path=preview_path,
        )
    except GateViolationError as exc:
        return {"ok": False, **exc.to_dict()}
    return {"ok": True, **result}


@mcp.tool()
def run_headless_render(
    project_dir: str,
    script_file: str,
    blend_file: str | None = None,
    dry_run: bool = False,
    blender_path: str | None = None,
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Run a gated headless Blender render when stage is MATERIALS_APPROVED."""
    try:
        result = _run_headless_render(
            project_dir=project_dir,
            script_file=script_file,
            blend_file=blend_file,
            dry_run=dry_run,
            blender_path=blender_path,
            output_dir=output_dir,
        )
    except GateViolationError as exc:
        return {"ok": False, **exc.to_dict()}
    return {"ok": result["exit_code"] == 0, **result}


@mcp.tool()
def verify_manifest(manifest_path: str) -> dict[str, Any]:
    """Verify SHA-256 checksums for every file recorded in render_manifest.json."""
    return _verify_manifest(manifest_path=manifest_path)


def main() -> None:
    """Start the STDIO MCP server."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
