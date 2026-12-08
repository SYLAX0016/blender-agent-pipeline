"""Deterministic staged pipeline and MCP server for headless Blender rendering."""

from blender_agent_pipeline.env_check import check_environment
from blender_agent_pipeline.gates import (
    STAGE_ORDER,
    STATE_FILENAME,
    GateViolationError,
    Stage,
    approve_stage,
    get_state,
    mark_rendered,
    require_stage,
)
from blender_agent_pipeline.manifest import (
    MANIFEST_FILENAME,
    compute_sha256,
    generate_manifest,
    verify_manifest,
)
from blender_agent_pipeline.runner import build_render_command, run_headless_render

__version__ = "0.1.0"

__all__ = [
    "MANIFEST_FILENAME",
    "STAGE_ORDER",
    "STATE_FILENAME",
    "GateViolationError",
    "Stage",
    "__version__",
    "approve_stage",
    "build_render_command",
    "check_environment",
    "compute_sha256",
    "generate_manifest",
    "get_state",
    "mark_rendered",
    "require_stage",
    "run_headless_render",
    "verify_manifest",
]
