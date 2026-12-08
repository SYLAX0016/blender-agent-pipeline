"""Deterministic render manifest generation and SHA-256 verification."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MANIFEST_FILENAME = "render_manifest.json"
_CHUNK_SIZE = 65536


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def compute_sha256(file_path: str | Path) -> str:
    """Compute the lowercase SHA-256 hex digest of a file."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File not found for SHA-256 computation: {path}")

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def generate_manifest(
    output_dir: str | Path,
    files: Iterable[str | Path],
    metadata: dict[str, Any] | None = None,
    manifest_path: str | Path | None = None,
) -> Path:
    """Generate a SHA-256 render manifest JSON for files inside ``output_dir``."""
    out_root = Path(output_dir).resolve()
    target_manifest = (
        Path(manifest_path).resolve()
        if manifest_path is not None
        else out_root / MANIFEST_FILENAME
    )
    target_manifest.parent.mkdir(parents=True, exist_ok=True)

    entries: list[dict[str, Any]] = []
    for item in files:
        candidate = Path(item)
        if not candidate.is_absolute():
            candidate = out_root / candidate
        resolved_file = candidate.resolve()
        try:
            rel_path = resolved_file.relative_to(out_root).as_posix()
        except ValueError as exc:
            raise ValueError(
                f"Manifest file {resolved_file} must reside inside output_dir {out_root}"
            ) from exc

        entries.append(
            {
                "path": rel_path,
                "sha256": compute_sha256(resolved_file),
                "size_bytes": resolved_file.stat().st_size,
            }
        )

    payload: dict[str, Any] = {
        "version": "1.0",
        "created_at": _utc_now_iso(),
        "metadata": metadata if metadata is not None else {},
        "files": entries,
    }
    target_manifest.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return target_manifest


def verify_manifest(manifest_path: str | Path) -> dict[str, Any]:
    """Verify every file recorded in ``manifest_path`` against its SHA-256 digest."""
    mpath = Path(manifest_path).resolve()
    if not mpath.is_file():
        raise FileNotFoundError(f"Manifest file not found: {mpath}")

    data = json.loads(mpath.read_text(encoding="utf-8"))
    base_dir = mpath.parent
    entries = data.get("files", [])

    mismatches: list[dict[str, str]] = []
    missing_files: list[str] = []

    for entry in entries:
        rel_path = str(entry["path"])
        expected_sha256 = str(entry["sha256"])
        target_file = (base_dir / rel_path).resolve()
        try:
            target_file.relative_to(base_dir)
        except ValueError:
            missing_files.append(rel_path)
            continue

        if not target_file.is_file():
            missing_files.append(rel_path)
            continue

        actual_sha256 = compute_sha256(target_file)
        if actual_sha256 != expected_sha256:
            mismatches.append(
                {
                    "path": rel_path,
                    "expected_sha256": expected_sha256,
                    "actual_sha256": actual_sha256,
                }
            )

    return {
        "valid": len(mismatches) == 0 and len(missing_files) == 0,
        "checked_files": len(entries),
        "mismatches": mismatches,
        "missing_files": missing_files,
    }
