"""CPU-only unit tests for command building and gated headless render execution."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from blender_agent_pipeline import runner
from blender_agent_pipeline.gates import GateViolationError, Stage, approve_stage, get_state
from blender_agent_pipeline.manifest import verify_manifest


def test_build_render_command_variants() -> None:
    cmd_no_blend = runner.build_render_command(
        blender_bin="blender",
        blend_file=None,
        script_file="build.py",
    )
    assert cmd_no_blend == [
        "blender",
        "--background",
        "--python-exit-code",
        "1",
        "--python",
        "build.py",
    ]

    cmd_full = runner.build_render_command(
        blender_bin="/usr/bin/blender",
        blend_file="scene.blend",
        script_file="build.py",
        extra_args=["--output-dir", "renders"],
    )
    assert cmd_full == [
        "/usr/bin/blender",
        "--background",
        "scene.blend",
        "--python-exit-code",
        "1",
        "--python",
        "build.py",
        "--",
        "--output-dir",
        "renders",
    ]


def test_dry_run_skips_gate_subprocess_and_state_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_dir = tmp_path / "dry_project"
    script_file = tmp_path / "build.py"
    script_file.write_text("print('hi')\n", encoding="utf-8")

    monkeypatch.setattr(runner, "resolve_blender_binary", lambda _path=None: None)

    def _fail_subprocess(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("subprocess.run must not be called in dry_run mode")

    monkeypatch.setattr(runner.subprocess, "run", _fail_subprocess)

    result = runner.run_headless_render(
        project_dir=project_dir,
        script_file=script_file,
        dry_run=True,
        extra_args=["--output-dir", str(tmp_path / "out")],
    )

    assert result["dry_run"] is True
    assert result["exit_code"] == 0
    assert result["manifest_path"] is None
    assert result["command"][0] == "blender"
    assert "--" in result["command"]
    assert not project_dir.exists()


@pytest.mark.parametrize("initial_approvals", [[], [Stage.BLOCKOUT_APPROVED]])
def test_run_headless_render_blocked_without_materials_approval(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    initial_approvals: list[Stage],
) -> None:
    project_dir = tmp_path / "gated_project"
    script_file = tmp_path / "build.py"
    script_file.write_text("print('render')\n", encoding="utf-8")

    for stage in initial_approvals:
        approve_stage(project_dir, stage, approved_by="human")

    def _fail_subprocess(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("subprocess.run must not execute when gate blocks render")

    monkeypatch.setattr(runner.subprocess, "run", _fail_subprocess)

    with pytest.raises(GateViolationError) as exc_info:
        runner.run_headless_render(project_dir=project_dir, script_file=script_file)

    assert exc_info.value.code == "ERR_GATE_NOT_APPROVED"
    assert exc_info.value.required_stage == Stage.MATERIALS_APPROVED.value


def test_run_headless_render_raises_when_blender_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_dir = tmp_path / "no_blender"
    script_file = tmp_path / "build.py"
    script_file.write_text("print('render')\n", encoding="utf-8")

    approve_stage(project_dir, Stage.BLOCKOUT_APPROVED, approved_by="human")
    approve_stage(project_dir, Stage.MATERIALS_APPROVED, approved_by="human")
    monkeypatch.setattr(runner, "resolve_blender_binary", lambda _path=None: None)

    with pytest.raises(FileNotFoundError):
        runner.run_headless_render(project_dir=project_dir, script_file=script_file)


def test_run_headless_render_success_generates_manifest_and_marks_rendered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_dir = tmp_path / "approved_project"
    output_dir = tmp_path / "custom_renders"
    script_file = tmp_path / "build.py"
    script_file.write_text("print('render')\n", encoding="utf-8")

    approve_stage(project_dir, Stage.BLOCKOUT_APPROVED, approved_by="human")
    approve_stage(project_dir, Stage.MATERIALS_APPROVED, approved_by="human")
    monkeypatch.setattr(runner, "resolve_blender_binary", lambda _path=None: "/fake/blender")

    captured_cmd: list[str] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        captured_cmd.extend(cmd)
        (output_dir / "render_001.png").write_bytes(b"rendered-png-data")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="Render OK\n", stderr="")

    monkeypatch.setattr(runner.subprocess, "run", _fake_run)

    result = runner.run_headless_render(
        project_dir=project_dir,
        script_file=script_file,
        output_dir=output_dir,
        extra_args=["--output-dir", str(output_dir)],
    )

    assert captured_cmd[:5] == [
        "/fake/blender",
        "--background",
        "--python-exit-code",
        "1",
        "--python",
    ]
    assert result["exit_code"] == 0
    assert result["dry_run"] is False
    assert result["stdout"] == "Render OK\n"
    assert result["manifest_path"] is not None

    verdict = verify_manifest(result["manifest_path"])
    assert verdict["valid"] is True
    assert verdict["checked_files"] == 1
    assert get_state(project_dir)["stage"] == Stage.RENDERED.value


def test_run_headless_render_failure_keeps_stage_and_skips_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_dir = tmp_path / "failing_project"
    script_file = tmp_path / "build.py"
    script_file.write_text("raise RuntimeError('boom')\n", encoding="utf-8")

    approve_stage(project_dir, Stage.BLOCKOUT_APPROVED, approved_by="human")
    approve_stage(project_dir, Stage.MATERIALS_APPROVED, approved_by="human")
    monkeypatch.setattr(runner, "resolve_blender_binary", lambda _path=None: "/fake/blender")

    def _fake_fail(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="Script error")

    monkeypatch.setattr(runner.subprocess, "run", _fake_fail)

    result = runner.run_headless_render(project_dir=project_dir, script_file=script_file)
    assert result["exit_code"] == 1
    assert result["manifest_path"] is None
    assert result["stderr"] == "Script error"
    assert get_state(project_dir)["stage"] == Stage.MATERIALS_APPROVED.value
