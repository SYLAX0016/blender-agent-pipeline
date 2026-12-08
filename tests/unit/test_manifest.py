"""Unit tests for deterministic render manifest generation and SHA-256 verification."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from blender_agent_pipeline.manifest import (
    MANIFEST_FILENAME,
    compute_sha256,
    generate_manifest,
    verify_manifest,
)


def test_compute_sha256_matches_hashlib_and_errors_on_missing(tmp_path: Path) -> None:
    target = tmp_path / "sample.bin"
    content = b"deterministic-blender-output"
    target.write_bytes(content)

    assert compute_sha256(target) == hashlib.sha256(content).hexdigest()

    with pytest.raises(FileNotFoundError):
        compute_sha256(tmp_path / "does_not_exist.bin")


def test_generate_and_verify_manifest_valid(tmp_path: Path) -> None:
    out_dir = tmp_path / "renders"
    nested_dir = out_dir / "passes"
    nested_dir.mkdir(parents=True)

    img_main = out_dir / "beauty.png"
    img_depth = nested_dir / "depth.exr"
    img_main.write_bytes(b"png-bytes-001")
    img_depth.write_bytes(b"exr-bytes-002")

    manifest_path = generate_manifest(
        output_dir=out_dir,
        files=[img_main, Path("passes/depth.exr")],
        metadata={"script_file": "scene.py"},
    )

    assert manifest_path == (out_dir / MANIFEST_FILENAME).resolve()
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert payload["version"] == "1.0"
    assert payload["created_at"].endswith("Z")
    assert payload["metadata"] == {"script_file": "scene.py"}
    assert [entry["path"] for entry in payload["files"]] == ["beauty.png", "passes/depth.exr"]
    assert payload["files"][0]["size_bytes"] == len(b"png-bytes-001")

    verdict = verify_manifest(manifest_path)
    assert verdict == {
        "valid": True,
        "checked_files": 2,
        "mismatches": [],
        "missing_files": [],
    }


def test_generate_manifest_rejects_file_outside_output_dir(tmp_path: Path) -> None:
    out_dir = tmp_path / "renders"
    out_dir.mkdir()
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"outside")

    with pytest.raises(ValueError):
        generate_manifest(output_dir=out_dir, files=[outside])


def test_verify_manifest_detects_corruption_and_missing_files(tmp_path: Path) -> None:
    out_dir = tmp_path / "renders"
    out_dir.mkdir()
    file_a = out_dir / "frame_001.png"
    file_b = out_dir / "frame_002.png"
    file_a.write_bytes(b"original-a")
    file_b.write_bytes(b"original-b")

    manifest_path = generate_manifest(output_dir=out_dir, files=[file_a, file_b])

    # Corrupt file_a and remove file_b
    file_a.write_bytes(b"tampered-a")
    file_b.unlink()

    verdict = verify_manifest(manifest_path)
    assert verdict["valid"] is False
    assert verdict["checked_files"] == 2
    assert len(verdict["mismatches"]) == 1
    assert verdict["mismatches"][0]["path"] == "frame_001.png"
    assert verdict["mismatches"][0]["expected_sha256"] == hashlib.sha256(b"original-a").hexdigest()
    assert verdict["mismatches"][0]["actual_sha256"] == hashlib.sha256(b"tampered-a").hexdigest()
    assert verdict["missing_files"] == ["frame_002.png"]


def test_verify_manifest_handles_missing_and_malformed_manifest(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        verify_manifest(tmp_path / "missing_manifest.json")

    bad_manifest = tmp_path / "bad_manifest.json"
    bad_manifest.write_text("{not-valid-json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        verify_manifest(bad_manifest)


def test_verify_manifest_rejects_path_traversal_entry(tmp_path: Path) -> None:
    out_dir = tmp_path / "renders"
    out_dir.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_bytes(b"secret")

    manifest_path = out_dir / MANIFEST_FILENAME
    manifest_path.write_text(
        json.dumps(
            {
                "version": "1.0",
                "files": [
                    {
                        "path": "../secret.txt",
                        "sha256": hashlib.sha256(b"secret").hexdigest(),
                        "size_bytes": 6,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    verdict = verify_manifest(manifest_path)
    assert verdict["valid"] is False
    assert verdict["missing_files"] == ["../secret.txt"]
