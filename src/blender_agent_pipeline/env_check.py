"""Read-only Blender binary discovery and environment verification."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any


def _resolve_candidate(candidate: str) -> str | None:
    path = Path(candidate)
    if path.is_file():
        return str(path.resolve())
    found = shutil.which(candidate)
    if found:
        return str(Path(found).resolve())
    return None


def resolve_blender_binary(blender_path: str | None = None) -> str | None:
    """Resolve the Blender binary from explicit arg, ``BLENDER_BIN``, or ``PATH``."""
    if blender_path:
        return _resolve_candidate(blender_path)

    env_bin = os.environ.get("BLENDER_BIN")
    if env_bin:
        return _resolve_candidate(env_bin)

    found = shutil.which("blender")
    if found:
        return str(Path(found).resolve())
    return None


def check_environment(blender_path: str | None = None) -> dict[str, Any]:
    """Check Blender availability and version without mutating project state."""
    warnings: list[str] = []
    resolved = resolve_blender_binary(blender_path)
    if not resolved:
        warnings.append("Blender executable not found via blender_path, BLENDER_BIN, or PATH.")
        return {
            "ok": False,
            "blender_version": None,
            "resolved_path": None,
            "warnings": warnings,
        }

    try:
        proc = subprocess.run(
            [resolved, "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        warnings.append(f"Failed to execute Blender binary: {exc}")
        return {
            "ok": False,
            "blender_version": None,
            "resolved_path": resolved,
            "warnings": warnings,
        }

    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
        warnings.append(f"Blender --version failed: {detail}")
        return {
            "ok": False,
            "blender_version": None,
            "resolved_path": resolved,
            "warnings": warnings,
        }

    stdout_lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    version_str: str | None = None
    if stdout_lines:
        match = re.search(r"Blender\s+([^\s]+)", stdout_lines[0])
        version_str = match.group(1) if match else stdout_lines[0]
    else:
        warnings.append("Blender --version returned empty output.")

    return {
        "ok": version_str is not None,
        "blender_version": version_str,
        "resolved_path": resolved,
        "warnings": warnings,
    }
