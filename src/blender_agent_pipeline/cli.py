"""JSON-emitting CLI for the deterministic Blender agent pipeline."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from blender_agent_pipeline.env_check import check_environment
from blender_agent_pipeline.gates import GateViolationError, approve_stage, get_state
from blender_agent_pipeline.manifest import verify_manifest
from blender_agent_pipeline.runner import run_headless_render


def _emit_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, indent=2))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="blender-agent-pipeline",
        description="Deterministic staged pipeline for headless Blender rendering.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    env_parser = subparsers.add_parser("env-check", help="Check Blender binary availability.")
    env_parser.add_argument("--blender-path", default=None, help="Explicit Blender executable path.")

    state_parser = subparsers.add_parser("state", help="Read current pipeline stage state.")
    state_parser.add_argument("--project-dir", default=".", help="Project directory path.")
    state_parser.add_argument(
        "--create-if-missing",
        action="store_true",
        help="Initialize pipeline_state.json at DRAFT if missing.",
    )

    approve_parser = subparsers.add_parser("approve", help="Approve the next sequential stage.")
    approve_parser.add_argument("--project-dir", default=".", help="Project directory path.")
    approve_parser.add_argument("--stage", required=True, help="Target stage to approve.")
    approve_parser.add_argument(
        "--approved-by",
        "--by",
        dest="approved_by",
        required=True,
        help="Actor approving the stage (e.g., human, cli).",
    )
    approve_parser.add_argument(
        "--preview-path",
        "--preview",
        dest="preview_path",
        default=None,
        help="Optional preview artifact path to hash in approval history.",
    )

    render_parser = subparsers.add_parser("render", help="Run gated headless Blender render.")
    render_parser.add_argument("--project-dir", default=".", help="Project directory path.")
    render_parser.add_argument("--script-file", required=True, help="Blender Python script path.")
    render_parser.add_argument("--blend-file", default=None, help="Optional .blend scene file.")
    render_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned command without executing Blender or mutating state.",
    )
    render_parser.add_argument("--blender-path", default=None, help="Explicit Blender binary path.")
    render_parser.add_argument("--output-dir", default=None, help="Render output directory.")
    render_parser.add_argument(
        "--extra-args",
        nargs=argparse.REMAINDER,
        default=None,
        help="Extra arguments forwarded to the Blender script after '--'.",
    )

    verify_parser = subparsers.add_parser(
        "verify-manifest",
        help="Verify render outputs against a render_manifest.json file.",
    )
    verify_parser.add_argument(
        "--manifest-path",
        required=True,
        help="Path to render_manifest.json.",
    )

    subparsers.add_parser("mcp-serve", help="Start the STDIO MCP server.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning process exit code."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.command == "env-check":
            result = check_environment(blender_path=args.blender_path)
            _emit_json(result)
            return 0 if result["ok"] else 1

        if args.command == "state":
            result = get_state(
                project_dir=args.project_dir,
                create_if_missing=args.create_if_missing,
            )
            _emit_json(result)
            return 0

        if args.command == "approve":
            result = approve_stage(
                project_dir=args.project_dir,
                target_stage=args.stage,
                approved_by=args.approved_by,
                preview_path=args.preview_path,
            )
            _emit_json(result)
            return 0

        if args.command == "render":
            extra = list(args.extra_args) if args.extra_args else None
            if extra and extra[0] == "--":
                extra = extra[1:] or None
            result = run_headless_render(
                project_dir=args.project_dir,
                script_file=args.script_file,
                blend_file=args.blend_file,
                dry_run=args.dry_run,
                blender_path=args.blender_path,
                output_dir=args.output_dir,
                extra_args=extra,
            )
            _emit_json(result)
            return 0 if result["exit_code"] == 0 else int(result["exit_code"])

        if args.command == "verify-manifest":
            result = verify_manifest(manifest_path=args.manifest_path)
            _emit_json(result)
            return 0 if result["valid"] else 1

        if args.command == "mcp-serve":
            from blender_agent_pipeline.mcp_server import main as mcp_main

            mcp_main()
            return 0

    except GateViolationError as exc:
        _emit_json(exc.to_dict())
        return 1
    except (FileNotFoundError, ValueError, OSError, json.JSONDecodeError) as exc:
        _emit_json({"error": {"code": "ERR_PIPELINE", "message": str(exc)}})
        return 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
