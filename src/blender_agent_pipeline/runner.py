"""Headless Blender command builder and gated render runner."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from blender_agent_pipeline.env_check import resolve_blender_binary
from blender_agent_pipeline.gates import Stage, mark_rendered, require_stage
from blender_agent_pipeline.manifest import MANIFEST_FILENAME, generate_manifest


def build_render_command(
    blender_bin: str,
    blend_file: str | Path | None,
    script_file: str | Path,
    extra_args: list[str] | None = None,
) -> list[str]:
    """Construct a deterministic headless Blender CLI command."""
    cmd: list[str] = [str(blender_bin), "--background"]
    if blend_file is not None:
        cmd.append(str(blend_file))
    cmd.extend(["--python-exit-code", "1", "--python", str(script_file)])
    if extra_args:
        cmd.append("--")
        cmd.extend(str(arg) for arg in extra_args)
    return cmd


def run_headless_render(
    project_dir: str | Path,
    script_file: str | Path,
    blend_file: str | Path | None = None,
    dry_run: bool = False,
    blender_path: str | None = None,
    output_dir: str | Path | None = None,
    extra_args: list[str] | None = None,
) -> dict[str, Any]:
    """Execute a headless Blender render after verifying ``MATERIALS_APPROVED`` gate."""
    if not dry_run:
        require_stage(project_dir, Stage.MATERIALS_APPROVED)

    resolved_bin = resolve_blender_binary(blender_path)
    if dry_run:
        cmd = build_render_command(
            blender_bin=resolved_bin or blender_path or "blender",
            blend_file=blend_file,
            script_file=script_file,
            extra_args=extra_args,
        )
        return {
            "command": cmd,
            "exit_code": 0,
            "manifest_path": None,
            "dry_run": True,
        }

    if not resolved_bin:
        if blender_path:
            resolved_bin = blender_path
        else:
            raise FileNotFoundError(
                "Blender executable not found. Set BLENDER_BIN or pass blender_path."
            )

    resolved_output_dir = (
        Path(output_dir) if output_dir is not None else Path(project_dir) / "renders"
    )
    resolved_output_dir.mkdir(parents=True, exist_ok=True)

    cmd = build_render_command(
        blender_bin=resolved_bin,
        blend_file=blend_file,
        script_file=script_file,
        extra_args=extra_args,
    )

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)

    manifest_path_str: str | None = None
    if proc.returncode == 0:
        output_files = sorted(
            path
            for path in resolved_output_dir.rglob("*")
            if path.is_file() and path.name != MANIFEST_FILENAME
        )
        manifest_file = generate_manifest(
            output_dir=resolved_output_dir,
            files=output_files,
            metadata={
                "script_file": Path(script_file).name,
                "blend_file": Path(blend_file).name if blend_file is not None else None,
            },
        )
        mark_rendered(
            project_dir=project_dir,
            approved_by="runner",
            manifest_path=manifest_file,
        )
        manifest_path_str = str(manifest_file)

    return {
        "command": cmd,
        "exit_code": proc.returncode,
        "manifest_path": manifest_path_str,
        "dry_run": False,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }
