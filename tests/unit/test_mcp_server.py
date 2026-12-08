"""CPU-only unit tests for the STDIO MCP server and its five exposed tools."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

import pytest

from blender_agent_pipeline import env_check as env_check_mod
from blender_agent_pipeline import mcp_server, runner
from blender_agent_pipeline.gates import Stage, get_state
from blender_agent_pipeline.manifest import generate_manifest


def test_mcp_server_exposes_exact_five_tools() -> None:
    tools = asyncio.run(mcp_server.mcp.list_tools())
    names = {tool.name for tool in tools}
    assert names == {
        "env_check",
        "get_pipeline_state",
        "approve_stage",
        "run_headless_render",
        "verify_manifest",
    }
    assert len(tools) == 5


def test_mcp_env_check_found_and_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_bin = tmp_path / "blender"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    monkeypatch.setattr(
        env_check_mod.subprocess,
        "run",
        lambda cmd, **_kw: subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout="Blender 5.3.0\n",
            stderr="",
        ),
    )

    found = mcp_server.env_check(blender_path=str(fake_bin))
    assert found["ok"] is True
    assert found["blender_version"] == "5.3.0"
    assert found["resolved_path"] == str(fake_bin.resolve())

    monkeypatch.delenv("BLENDER_BIN", raising=False)
    monkeypatch.setattr(env_check_mod.shutil, "which", lambda _name: None)
    missing = mcp_server.env_check()
    assert missing["ok"] is False
    assert missing["resolved_path"] is None
    assert missing["warnings"]


def test_mcp_get_pipeline_state_and_approve_stage(tmp_path: Path) -> None:
    project_dir = tmp_path / "mcp_project"

    initial = mcp_server.get_pipeline_state(str(project_dir), create_if_missing=False)
    assert initial["stage"] == "DRAFT"
    assert not project_dir.exists()

    created = mcp_server.get_pipeline_state(str(project_dir), create_if_missing=True)
    assert created["stage"] == "DRAFT"
    assert (project_dir / "pipeline_state.json").is_file()

    # Skipping BLOCKOUT_APPROVED must return structured GateViolationError JSON
    blocked = mcp_server.approve_stage(
        project_dir=str(project_dir),
        target_stage="MATERIALS_APPROVED",
        approved_by="agent",
    )
    assert blocked["ok"] is False
    assert blocked["error"]["code"] == "ERR_GATE_NOT_APPROVED"
    assert blocked["error"]["current_stage"] == "DRAFT"
    assert blocked["error"]["required_stage"] == "BLOCKOUT_APPROVED"

    approved = mcp_server.approve_stage(
        project_dir=str(project_dir),
        target_stage="BLOCKOUT_APPROVED",
        approved_by="human",
    )
    assert approved["ok"] is True
    assert approved["previous_stage"] == "DRAFT"
    assert approved["current_stage"] == "BLOCKOUT_APPROVED"


@pytest.mark.parametrize("prep_blockout", [False, True])
def test_mcp_run_headless_render_blocked_without_materials_approved(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    prep_blockout: bool,
) -> None:
    project_dir = tmp_path / "blocked_render"
    script_file = tmp_path / "scene.py"
    script_file.write_text("print('scene')\n", encoding="utf-8")

    if prep_blockout:
        mcp_server.approve_stage(str(project_dir), "BLOCKOUT_APPROVED", "human")
        expected_current = "BLOCKOUT_APPROVED"
    else:
        expected_current = "DRAFT"

    def _fail_subprocess(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("Blender subprocess must not run when gate is not approved")

    monkeypatch.setattr(runner.subprocess, "run", _fail_subprocess)

    res = mcp_server.run_headless_render(
        project_dir=str(project_dir),
        script_file=str(script_file),
    )
    assert res["ok"] is False
    assert res["error"]["code"] == "ERR_GATE_NOT_APPROVED"
    assert res["error"]["current_stage"] == expected_current
    assert res["error"]["required_stage"] == "MATERIALS_APPROVED"


def test_mcp_run_headless_render_dry_run_and_mocked_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_dir = tmp_path / "render_project"
    output_dir = tmp_path / "renders"
    script_file = tmp_path / "scene.py"
    script_file.write_text("print('render')\n", encoding="utf-8")

    monkeypatch.setattr(runner, "resolve_blender_binary", lambda _path=None: None)
    dry_res = mcp_server.run_headless_render(
        project_dir=str(project_dir),
        script_file=str(script_file),
        dry_run=True,
    )
    assert dry_res["ok"] is True
    assert dry_res["dry_run"] is True
    assert dry_res["exit_code"] == 0

    # Approve both gates before real (mocked) render
    assert mcp_server.approve_stage(str(project_dir), "BLOCKOUT_APPROVED", "human")["ok"]
    assert mcp_server.approve_stage(str(project_dir), "MATERIALS_APPROVED", "human")["ok"]

    monkeypatch.setattr(runner, "resolve_blender_binary", lambda _path=None: "/fake/blender")

    def _fake_render(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        (output_dir / "beauty.png").write_bytes(b"fake-render-image")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="Done", stderr="")

    monkeypatch.setattr(runner.subprocess, "run", _fake_render)

    res = mcp_server.run_headless_render(
        project_dir=str(project_dir),
        script_file=str(script_file),
        output_dir=str(output_dir),
    )
    assert res["ok"] is True
    assert res["exit_code"] == 0
    assert res["dry_run"] is False
    assert res["manifest_path"] is not None
    assert get_state(project_dir)["stage"] == Stage.RENDERED.value

    verdict = mcp_server.verify_manifest(res["manifest_path"])
    assert verdict["valid"] is True
    assert verdict["checked_files"] == 1


def test_mcp_verify_manifest_detects_corruption(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    render_file = out_dir / "frame.png"
    render_file.write_bytes(b"valid-bytes")
    manifest_path = generate_manifest(out_dir, [render_file])

    assert mcp_server.verify_manifest(str(manifest_path))["valid"] is True
    render_file.write_bytes(b"corrupted-bytes")
    verdict = mcp_server.verify_manifest(str(manifest_path))
    assert verdict["valid"] is False
    assert len(verdict["mismatches"]) == 1


def test_mcp_protocol_call_tool_roundtrip(tmp_path: Path) -> None:
    project_dir = tmp_path / "protocol_project"
    script_file = tmp_path / "scene.py"
    script_file.write_text("print('hi')\n", encoding="utf-8")

    call_result = asyncio.run(
        mcp_server.mcp.call_tool(
            "run_headless_render",
            {"project_dir": str(project_dir), "script_file": str(script_file)},
        )
    )
    payload = call_result.structured_content
    if payload is None:
        payload = json.loads(call_result.content[0].text)

    assert payload["ok"] is False
    assert payload["error"]["code"] == "ERR_GATE_NOT_APPROVED"
    assert payload["error"]["current_stage"] == "DRAFT"
    assert payload["error"]["required_stage"] == "MATERIALS_APPROVED"


def test_mcp_main_runs_stdio(monkeypatch: pytest.MonkeyPatch) -> None:
    called_with: list[str] = []
    monkeypatch.setattr(mcp_server.mcp, "run", lambda transport="stdio": called_with.append(transport))

    mcp_server.main()
    assert called_with == ["stdio"]
