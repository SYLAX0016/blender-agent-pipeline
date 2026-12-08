# Staged 3D Workflow Skill

Use this workflow whenever an AI agent orchestrates headless Blender builds and renders through `blender-agent-pipeline`.

## Purpose

Never invoke an expensive headless render directly from an unverified draft. All scene generation and rendering must progress sequentially through four enforced gates:

1. `DRAFT`
2. `BLOCKOUT_APPROVED`
3. `MATERIALS_APPROVED`
4. `RENDERED`

Attempting to skip a stage or invoke `run_headless_render` before `MATERIALS_APPROVED` is physically blocked by `gates.py` and returns a structured `ERR_GATE_NOT_APPROVED` error.

## MCP Tools

The MCP server (`blender-agent-pipeline-mcp`) exposes five deterministic tools:

| Tool | Purpose |
| :--- | :--- |
| `env_check(blender_path=None)` | Verify Blender binary availability (`BLENDER_BIN`, explicit path, or `PATH`) and report its version. |
| `get_pipeline_state(project_dir, create_if_missing=False)` | Read `pipeline_state.json`, returning `stage`, `history`, `next_allowed_stage`, and `state_path`. |
| `approve_stage(project_dir, target_stage, approved_by, preview_path=None)` | Advance the project by exactly one sequential stage, optionally recording the SHA-256 of a preview artifact. |
| `run_headless_render(project_dir, script_file, blend_file=None, dry_run=False, blender_path=None, output_dir=None)` | Execute `blender --background --python-exit-code 1 --python ...`, generate `render_manifest.json`, and transition to `RENDERED`. Blocked unless at `MATERIALS_APPROVED` (except `dry_run=True`). |
| `verify_manifest(manifest_path)` | Recompute SHA-256 digests for all files listed in `render_manifest.json` and report `valid`, `checked_files`, `mismatches`, and `missing_files`. |

## Step-by-Step Agent Protocol

1. **Check the environment**: Call `env_check` before planning any render execution. If `ok` is `false`, ask the user to install Blender or set `BLENDER_BIN`.
2. **Inspect project state**: Call `get_pipeline_state(project_dir, create_if_missing=True)` to initialize or read `pipeline_state.json`.
3. **Blockout gate (`DRAFT` -> `BLOCKOUT_APPROVED`)**: Build geometry/camera layout, produce a preview if applicable, and request human/reviewer sign-off. Call `approve_stage(project_dir, "BLOCKOUT_APPROVED", approved_by="human", preview_path=...)`.
4. **Materials & lighting gate (`BLOCKOUT_APPROVED` -> `MATERIALS_APPROVED`)**: Finalize shaders, lighting, and render settings. Call `approve_stage(project_dir, "MATERIALS_APPROVED", approved_by="human", preview_path=...)`.
5. **Headless render (`MATERIALS_APPROVED` -> `RENDERED`)**: Call `run_headless_render(project_dir, script_file, ...)`.
   - If you receive `{"ok": false, "error": {"code": "ERR_GATE_NOT_APPROVED", ...}}`, stop immediately and complete the missing `required_stage` approval. Never bypass or manually edit `pipeline_state.json`.
6. **Verify output integrity**: Call `verify_manifest(manifest_path)` using the `manifest_path` returned by `run_headless_render`, and confirm `valid == true` before reporting completion.
