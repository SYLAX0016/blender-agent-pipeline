"""Staged approval gates and persistent pipeline state."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any

from blender_agent_pipeline.manifest import compute_sha256

STATE_FILENAME = "pipeline_state.json"


class Stage(str, Enum):
    """Sequential pipeline stages enforced before expensive renders."""

    DRAFT = "DRAFT"
    BLOCKOUT_APPROVED = "BLOCKOUT_APPROVED"
    MATERIALS_APPROVED = "MATERIALS_APPROVED"
    RENDERED = "RENDERED"


STAGE_ORDER: list[Stage] = [
    Stage.DRAFT,
    Stage.BLOCKOUT_APPROVED,
    Stage.MATERIALS_APPROVED,
    Stage.RENDERED,
]


class GateViolationError(Exception):
    """Raised when an operation violates sequential pipeline stage gates."""

    code: str = "ERR_GATE_NOT_APPROVED"

    def __init__(
        self,
        message: str,
        current_stage: str,
        required_stage: str | None = None,
        target_stage: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = "ERR_GATE_NOT_APPROVED"
        self.message = message
        self.current_stage = current_stage
        self.required_stage = required_stage
        self.target_stage = target_stage

    def to_dict(self) -> dict[str, Any]:
        """Serialize the gate violation into a structured error dictionary."""
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "current_stage": self.current_stage,
                "required_stage": self.required_stage,
                "target_stage": self.target_stage,
            }
        }


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _next_stage_for(stage: Stage) -> str | None:
    idx = STAGE_ORDER.index(stage)
    if idx + 1 < len(STAGE_ORDER):
        return STAGE_ORDER[idx + 1].value
    return None


def _parse_stage(
    value: Stage | str,
    current_stage: str,
    required_stage: str | None,
    target_stage: str | None = None,
) -> Stage:
    if isinstance(value, Stage):
        return value
    try:
        return Stage(str(value))
    except ValueError as exc:
        raise GateViolationError(
            message=f"Unknown pipeline stage: {value!r}",
            current_stage=current_stage,
            required_stage=required_stage,
            target_stage=target_stage if target_stage is not None else str(value),
        ) from exc


def get_state(project_dir: str | Path, create_if_missing: bool = False) -> dict[str, Any]:
    """Read current pipeline state without mutating disk unless ``create_if_missing=True``."""
    project_path = Path(project_dir)
    state_path = project_path / STATE_FILENAME

    if state_path.is_file():
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        stage = Stage(raw["stage"])
        history = list(raw.get("history", []))
    else:
        stage = Stage.DRAFT
        history = []
        if create_if_missing:
            project_path.mkdir(parents=True, exist_ok=True)
            initial_payload = {
                "stage": stage.value,
                "history": history,
                "updated_at": _utc_now_iso(),
            }
            state_path.write_text(json.dumps(initial_payload, indent=2) + "\n", encoding="utf-8")

    return {
        "stage": stage.value,
        "history": history,
        "next_allowed_stage": _next_stage_for(stage),
        "state_path": str(state_path),
    }


def approve_stage(
    project_dir: str | Path,
    target_stage: Stage | str,
    approved_by: str,
    preview_path: str | Path | None = None,
) -> dict[str, Any]:
    """Advance pipeline state by one strict sequential step and persist it."""
    if not approved_by or not approved_by.strip():
        raise ValueError("approved_by must be a non-empty string")

    state = get_state(project_dir, create_if_missing=False)
    current = Stage(state["stage"])
    next_allowed = state["next_allowed_stage"]

    target = _parse_stage(
        target_stage,
        current_stage=current.value,
        required_stage=next_allowed,
        target_stage=str(target_stage.value if isinstance(target_stage, Stage) else target_stage),
    )

    if next_allowed is None or target.value != next_allowed:
        current_idx = STAGE_ORDER.index(current)
        target_idx = STAGE_ORDER.index(target)
        req_stage = STAGE_ORDER[target_idx - 1].value if target_idx > current_idx else next_allowed
        raise GateViolationError(
            message=(
                f"Cannot transition from {current.value} to {target.value}; "
                f"next allowed stage is {next_allowed}."
            ),
            current_stage=current.value,
            required_stage=req_stage,
            target_stage=target.value,
        )

    preview_sha256 = compute_sha256(preview_path) if preview_path is not None else None
    approved_at = _utc_now_iso()

    history = list(state["history"])
    history.append(
        {
            "from_stage": current.value,
            "to_stage": target.value,
            "approved_by": approved_by,
            "approved_at": approved_at,
            "preview_sha256": preview_sha256,
        }
    )

    project_path = Path(project_dir)
    project_path.mkdir(parents=True, exist_ok=True)
    state_path = project_path / STATE_FILENAME
    payload = {
        "stage": target.value,
        "history": history,
        "updated_at": approved_at,
    }
    state_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    return {
        "previous_stage": current.value,
        "current_stage": target.value,
        "approved_at": approved_at,
        "approved_by": approved_by,
        "preview_sha256": preview_sha256,
    }


def require_stage(project_dir: str | Path, required_stage: Stage | str) -> dict[str, Any]:
    """Ensure the project is currently at ``required_stage`` or raise ``GateViolationError``."""
    state = get_state(project_dir, create_if_missing=False)
    required = _parse_stage(
        required_stage,
        current_stage=state["stage"],
        required_stage=str(
            required_stage.value if isinstance(required_stage, Stage) else required_stage
        ),
        target_stage=None,
    )

    if state["stage"] != required.value:
        raise GateViolationError(
            message=(
                f"Gate check failed: stage {required.value} is required, "
                f"but current stage is {state['stage']}."
            ),
            current_stage=state["stage"],
            required_stage=required.value,
            target_stage=None,
        )

    return state


def mark_rendered(
    project_dir: str | Path,
    approved_by: str = "runner",
    manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    """Transition a ``MATERIALS_APPROVED`` project to ``RENDERED``."""
    require_stage(project_dir, Stage.MATERIALS_APPROVED)
    return approve_stage(
        project_dir=project_dir,
        target_stage=Stage.RENDERED,
        approved_by=approved_by,
        preview_path=manifest_path,
    )
