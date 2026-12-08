"""Integration tests requiring a real Blender binary via BLENDER_BIN or PATH."""

from __future__ import annotations

from pathlib import Path

import pytest

from blender_agent_pipeline.env_check import resolve_blender_binary
from blender_agent_pipeline.gates import Stage, approve_stage, get_state
from blender_agent_pipeline.manifest import verify_manifest
from blender_agent_pipeline.runner import run_headless_render

pytestmark = pytest.mark.integration

_BLENDER_BIN = resolve_blender_binary()


@pytest.mark.skipif(
    _BLENDER_BIN is None,
    reason="BLENDER_BIN is not set and 'blender' was not found on PATH.",
)
def test_full_staged_headless_blender_render(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script_file = repo_root / "examples" / "minimal_scene" / "build_minimal_scene.py"
    assert script_file.is_file(), f"Missing example script: {script_file}"

    project_dir = tmp_path / "integration_project"
    output_dir = tmp_path / "renders"

    initial = get_state(project_dir, create_if_missing=True)
    assert initial["stage"] == Stage.DRAFT.value

    approve_stage(
        project_dir=project_dir,
        target_stage=Stage.BLOCKOUT_APPROVED,
        approved_by="integration-test",
    )
    approve_stage(
        project_dir=project_dir,
        target_stage=Stage.MATERIALS_APPROVED,
        approved_by="integration-test",
    )

    result = run_headless_render(
        project_dir=project_dir,
        script_file=script_file,
        output_dir=output_dir,
        extra_args=["--output-dir", str(output_dir)],
    )

    assert result["dry_run"] is False
    assert result["exit_code"] == 0, f"Blender stderr: {result.get('stderr')}"
    assert result["manifest_path"] is not None

    rendered_png = output_dir / "minimal_render.png"
    assert rendered_png.is_file()
    assert rendered_png.stat().st_size > 0

    verdict = verify_manifest(result["manifest_path"])
    assert verdict["valid"] is True
    assert verdict["checked_files"] >= 1
    assert verdict["mismatches"] == []
    assert verdict["missing_files"] == []

    assert get_state(project_dir)["stage"] == Stage.RENDERED.value
