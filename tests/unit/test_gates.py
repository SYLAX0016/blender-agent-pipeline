"""Unit tests for sequential pipeline stage gates."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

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


def test_get_state_read_only_when_missing(tmp_path: Path) -> None:
    project_dir = tmp_path / "missing_project"
    state = get_state(project_dir, create_if_missing=False)

    assert state["stage"] == Stage.DRAFT.value
    assert state["history"] == []
    assert state["next_allowed_stage"] == Stage.BLOCKOUT_APPROVED.value
    assert not project_dir.exists()
    assert not (project_dir / STATE_FILENAME).exists()


def test_get_state_create_if_missing(tmp_path: Path) -> None:
    project_dir = tmp_path / "new_project"
    state = get_state(project_dir, create_if_missing=True)
    state_file = project_dir / STATE_FILENAME

    assert state_file.is_file()
    raw = json.loads(state_file.read_text(encoding="utf-8"))
    assert raw["stage"] == "DRAFT"
    assert raw["history"] == []
    assert raw["updated_at"].endswith("Z")
    assert state["state_path"] == str(state_file)


def test_valid_sequential_transitions_and_preview_hash(tmp_path: Path) -> None:
    project_dir = tmp_path / "scene"
    preview = tmp_path / "blockout_preview.png"
    preview.write_bytes(b"fake-png-bytes")

    step1 = approve_stage(
        project_dir=project_dir,
        target_stage=Stage.BLOCKOUT_APPROVED,
        approved_by="human",
        preview_path=preview,
    )
    assert step1["previous_stage"] == "DRAFT"
    assert step1["current_stage"] == "BLOCKOUT_APPROVED"
    assert step1["approved_by"] == "human"
    assert step1["approved_at"].endswith("Z")
    assert isinstance(step1["preview_sha256"], str)
    assert len(step1["preview_sha256"]) == 64

    step2 = approve_stage(
        project_dir=project_dir,
        target_stage="MATERIALS_APPROVED",
        approved_by="reviewer",
    )
    assert step2["previous_stage"] == "BLOCKOUT_APPROVED"
    assert step2["current_stage"] == "MATERIALS_APPROVED"
    assert step2["preview_sha256"] is None

    manifest_stub = tmp_path / "render_manifest.json"
    manifest_stub.write_text("{}", encoding="utf-8")
    step3 = mark_rendered(project_dir=project_dir, manifest_path=manifest_stub)
    assert step3["previous_stage"] == "MATERIALS_APPROVED"
    assert step3["current_stage"] == "RENDERED"
    assert step3["approved_by"] == "runner"

    final_state = get_state(project_dir)
    assert final_state["stage"] == "RENDERED"
    assert final_state["next_allowed_stage"] is None
    assert len(final_state["history"]) == 3


def test_skip_stage_raises_gate_violation(tmp_path: Path) -> None:
    project_dir = tmp_path / "skip_project"

    with pytest.raises(GateViolationError) as exc_info:
        approve_stage(project_dir, Stage.MATERIALS_APPROVED, approved_by="human")

    err = exc_info.value
    assert err.code == "ERR_GATE_NOT_APPROVED"
    assert err.current_stage == "DRAFT"
    assert err.required_stage == "BLOCKOUT_APPROVED"
    assert err.target_stage == "MATERIALS_APPROVED"

    payload = err.to_dict()
    assert payload["error"]["code"] == "ERR_GATE_NOT_APPROVED"
    assert payload["error"]["current_stage"] == "DRAFT"
    assert payload["error"]["required_stage"] == "BLOCKOUT_APPROVED"
    assert payload["error"]["target_stage"] == "MATERIALS_APPROVED"


def test_skip_to_rendered_and_backwards_transitions_rejected(tmp_path: Path) -> None:
    project_dir = tmp_path / "backwards_project"

    with pytest.raises(GateViolationError) as skip_exc:
        approve_stage(project_dir, Stage.RENDERED, approved_by="human")
    assert skip_exc.value.required_stage == "MATERIALS_APPROVED"

    approve_stage(project_dir, Stage.BLOCKOUT_APPROVED, approved_by="human")

    with pytest.raises(GateViolationError):
        approve_stage(project_dir, Stage.BLOCKOUT_APPROVED, approved_by="human")

    with pytest.raises(GateViolationError):
        approve_stage(project_dir, Stage.DRAFT, approved_by="human")


def test_unknown_stage_and_empty_actor_rejected(tmp_path: Path) -> None:
    project_dir = tmp_path / "invalid_inputs"

    with pytest.raises(ValueError):
        approve_stage(project_dir, Stage.BLOCKOUT_APPROVED, approved_by="   ")

    with pytest.raises(GateViolationError) as exc_info:
        approve_stage(project_dir, "FINAL_FINAL", approved_by="human")

    assert exc_info.value.code == "ERR_GATE_NOT_APPROVED"
    assert exc_info.value.target_stage == "FINAL_FINAL"


def test_require_stage_enforces_exact_stage(tmp_path: Path) -> None:
    project_dir = tmp_path / "require_project"

    with pytest.raises(GateViolationError) as exc_info:
        require_stage(project_dir, Stage.MATERIALS_APPROVED)
    assert exc_info.value.current_stage == "DRAFT"
    assert exc_info.value.required_stage == "MATERIALS_APPROVED"

    approve_stage(project_dir, Stage.BLOCKOUT_APPROVED, approved_by="human")
    approve_stage(project_dir, Stage.MATERIALS_APPROVED, approved_by="human")

    state = require_stage(project_dir, Stage.MATERIALS_APPROVED)
    assert state["stage"] == "MATERIALS_APPROVED"
    assert STAGE_ORDER[-1] == Stage.RENDERED
