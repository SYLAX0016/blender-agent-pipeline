"""Reproducible demo runner for blender-agent-pipeline.

Runs the real staged gate workflow (blocked render -> sequential approvals ->
headless render -> SHA-256 manifest verification) in a temporary workspace and
optionally renders an animated terminal GIF to ``assets/demo.gif`` when Pillow
(``PIL``) is available.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from blender_agent_pipeline.env_check import check_environment
from blender_agent_pipeline.gates import GateViolationError, approve_stage, get_state
from blender_agent_pipeline.manifest import verify_manifest
from blender_agent_pipeline.runner import run_headless_render


def run_demo() -> list[tuple[str, list[str]]]:
    """Execute the end-to-end staged pipeline and capture terminal frames."""
    repo_root = Path(__file__).resolve().parent.parent
    script_file = repo_root / "examples" / "minimal_scene" / "build_minimal_scene.py"
    frames: list[tuple[str, list[str]]] = []

    with tempfile.TemporaryDirectory(prefix="blender_pipeline_demo_") as tmp_dir:
        project_dir = Path(tmp_dir) / "project"
        output_dir = project_dir / "renders"

        # 1. Initialize project at DRAFT
        state = get_state(project_dir, create_if_missing=True)
        frames.append(
            (
                "$ blender-agent-pipeline state --create-if-missing",
                [
                    f"stage: {state['stage']}",
                    f"next_allowed_stage: {state['next_allowed_stage']}",
                ],
            )
        )

        # 2. Attempt render while still at DRAFT -> blocked by gate
        try:
            run_headless_render(
                project_dir=project_dir,
                script_file=script_file,
                output_dir=output_dir,
                extra_args=["--output-dir", str(output_dir)],
            )
        except GateViolationError as exc:
            err = exc.to_dict()["error"]
            frames.append(
                (
                    "$ blender-agent-pipeline render --script-file build_minimal_scene.py",
                    [
                        f"BLOCKED [{err['code']}]",
                        f"current_stage: {err['current_stage']}",
                        f"required_stage: {err['required_stage']}",
                    ],
                )
            )

        # 3. Sequential approvals
        step1 = approve_stage(project_dir, "BLOCKOUT_APPROVED", approved_by="human")
        step2 = approve_stage(project_dir, "MATERIALS_APPROVED", approved_by="human")
        frames.append(
            (
                "$ blender-agent-pipeline approve --stage BLOCKOUT_APPROVED --by human",
                [
                    f"{step1['previous_stage']} -> {step1['current_stage']}",
                    f"approved_by: {step1['approved_by']}",
                ],
            )
        )
        frames.append(
            (
                "$ blender-agent-pipeline approve --stage MATERIALS_APPROVED --by human",
                [
                    f"{step2['previous_stage']} -> {step2['current_stage']}",
                    f"approved_by: {step2['approved_by']}",
                ],
            )
        )

        # 4. Headless render (real Blender if available, else dry-run)
        env = check_environment()
        if env["ok"]:
            render_res = run_headless_render(
                project_dir=project_dir,
                script_file=script_file,
                output_dir=output_dir,
                extra_args=["--output-dir", str(output_dir)],
            )
            manifest_path = render_res["manifest_path"]
            frames.append(
                (
                    "$ blender-agent-pipeline render --script-file build_minimal_scene.py",
                    [
                        f"blender_version: {env['blender_version']}",
                        f"exit_code: {render_res['exit_code']}",
                        f"manifest: {Path(manifest_path).name if manifest_path else 'none'}",
                    ],
                )
            )
            if manifest_path:
                verdict = verify_manifest(manifest_path)
                manifest_data = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
                first_file = manifest_data["files"][0] if manifest_data["files"] else {}
                digest_preview = str(first_file.get("sha256", ""))[:16]
                frames.append(
                    (
                        "$ blender-agent-pipeline verify-manifest --manifest-path render_manifest.json",
                        [
                            f"valid: {verdict['valid']}",
                            f"checked_files: {verdict['checked_files']}",
                            f"file: {first_file.get('path', 'n/a')} (sha256: {digest_preview}...)",
                        ],
                    )
                )
        else:
            dry_res = run_headless_render(
                project_dir=project_dir,
                script_file=script_file,
                dry_run=True,
                extra_args=["--output-dir", str(output_dir)],
            )
            frames.append(
                (
                    "$ blender-agent-pipeline render --dry-run",
                    [
                        "Blender binary not found; executed dry-run.",
                        f"exit_code: {dry_res['exit_code']}",
                    ],
                )
            )

    return frames


def render_gif(frames: list[tuple[str, list[str]]], gif_path: Path) -> bool:
    """Render captured terminal frames to an animated GIF using Pillow if installed."""
    try:
        from PIL import Image, ImageDraw, ImageFont  # type: ignore[import-not-found]
    except ImportError:
        return False

    width, height = 820, 380
    bg = (22, 24, 30)
    header_bg = (34, 38, 48)
    prompt_fg = (120, 210, 160)
    text_fg = (228, 232, 240)
    warn_fg = (245, 130, 120)
    muted_fg = (140, 150, 170)

    font = ImageFont.load_default()
    images: list[Image.Image] = []
    history: list[tuple[str, tuple[int, int, int]]] = []

    for command, lines in frames:
        history.append((command, prompt_fg))
        for line in lines:
            color = warn_fg if "BLOCKED" in line or "ERR_" in line else text_fg
            history.append((f"  {line}", color))
        history.append(("", text_fg))

        img = Image.new("RGB", (width, height), bg)
        draw = ImageDraw.Draw(img)
        draw.rectangle([0, 0, width, 34], fill=header_bg)
        draw.text((16, 10), "blender-agent-pipeline - staged workflow demo", fill=muted_fg, font=font)

        y = 50
        for line_text, color in history[-17:]:
            draw.text((20, y), line_text[:98], fill=color, font=font)
            y += 18

        images.append(img)

    gif_path.parent.mkdir(parents=True, exist_ok=True)
    durations = [1400] * (len(images) - 1) + [2600]
    images[0].save(
        gif_path,
        save_all=True,
        append_images=images[1:],
        duration=durations,
        loop=0,
    )
    return True


def main() -> int:
    frames = run_demo()
    for command, lines in frames:
        print(command)
        for line in lines:
            print(f"  {line}")
        print()

    gif_path = Path(__file__).resolve().parent / "demo.gif"
    if render_gif(frames, gif_path):
        print(f"Generated {gif_path.name}")
    else:
        print(
            "Pillow (PIL) is not installed in this environment; skipped demo.gif generation. "
            "Install Pillow in an external Python environment to render assets/demo.gif."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
