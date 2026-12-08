# blender-agent-pipeline

Deterministic, gate-enforced headless Blender rendering pipeline and STDIO MCP server for AI coding agents.

![blender-agent-pipeline staged workflow demo](assets/demo.gif)

---

## Why This Exists

Prompts alone cannot reliably govern expensive, long-running 3D tool pipelines. When an AI agent is free to invoke a headless renderer on the first turn, it routinely burns compute on unapproved geometry, skips material/lighting checks, or produces unverified output files with no audit trail.

`blender-agent-pipeline` replaces prompt-only conventions with **code-enforced sequential gates** (`gates.py`) and **SHA-256 output manifests** (`manifest.py`). The render runner physically refuses to execute Blender unless the project state has progressed step-by-step through `DRAFT` -> `BLOCKOUT_APPROVED` -> `MATERIALS_APPROVED`, returning a structured `ERR_GATE_NOT_APPROVED` error otherwise.

---

## Pipeline State Machine

```mermaid
stateDiagram-v2
    [*] --> DRAFT
    DRAFT --> BLOCKOUT_APPROVED : approve_stage (human / cli)
    BLOCKOUT_APPROVED --> MATERIALS_APPROVED : approve_stage (human / cli)
    MATERIALS_APPROVED --> RENDERED : run_headless_render (runner)
    RENDERED --> [*]
```

- **No stage skipping**: Transitioning directly from `DRAFT` to `MATERIALS_APPROVED` or `RENDERED` raises `GateViolationError` (`ERR_GATE_NOT_APPROVED`).
- **Dry-run inspection**: `run_headless_render(..., dry_run=True)` returns the exact Blender CLI command without mutating state or executing Blender.
- **Tamper-evident outputs**: Every successful render generates `render_manifest.json` with per-file SHA-256 digests and byte sizes.

---

## MCP Tools

The STDIO MCP server (`blender-agent-pipeline-mcp`) exposes five tools:

| Tool | Signature | Purpose |
| :--- | :--- | :--- |
| `env_check` | `env_check(blender_path=None)` | Locate Blender (`blender_path`, `BLENDER_BIN`, or `PATH`) and report version. |
| `get_pipeline_state` | `get_pipeline_state(project_dir, create_if_missing=False)` | Read `pipeline_state.json` (`stage`, `history`, `next_allowed_stage`). |
| `approve_stage` | `approve_stage(project_dir, target_stage, approved_by, preview_path=None)` | Advance one sequential gate and record optional preview SHA-256. |
| `run_headless_render` | `run_headless_render(project_dir, script_file, blend_file=None, dry_run=False, blender_path=None, output_dir=None)` | Execute headless Blender if `MATERIALS_APPROVED`, write `render_manifest.json`, and transition to `RENDERED`. |
| `verify_manifest` | `verify_manifest(manifest_path)` | Recompute SHA-256 digests against `render_manifest.json` and report mismatches/missing files. |

---

## Installation & Quickstart

Requires Python 3.11+ and (for real renders) Blender 4.x or 5.x.

```bash
python -m venv .venv
# Activate your virtual environment, then install:
pip install -e ".[dev]"
```

### CLI Quickstart

```bash
# 1. Verify Blender availability
blender-agent-pipeline env-check

# 2. Initialize a project at DRAFT
blender-agent-pipeline state --project-dir ./my_scene --create-if-missing

# 3. Preview the render command safely (dry-run)
blender-agent-pipeline render \
  --project-dir ./my_scene \
  --script-file examples/minimal_scene/build_minimal_scene.py \
  --dry-run

# 4. Approve gates sequentially
blender-agent-pipeline approve --project-dir ./my_scene --stage BLOCKOUT_APPROVED --by human
blender-agent-pipeline approve --project-dir ./my_scene --stage MATERIALS_APPROVED --by human

# 5. Execute gated headless render (--extra-args forwards --output-dir to the bpy script)
blender-agent-pipeline render \
  --project-dir ./my_scene \
  --script-file examples/minimal_scene/build_minimal_scene.py \
  --output-dir ./my_scene/renders \
  --extra-args --output-dir ./my_scene/renders

# 6. Verify render output integrity
blender-agent-pipeline verify-manifest --manifest-path ./my_scene/renders/render_manifest.json
```

### MCP STDIO Configuration

Add the server to your MCP client configuration:

```json
{
  "mcpServers": {
    "blender-agent-pipeline": {
      "command": "blender-agent-pipeline-mcp",
      "args": [],
      "env": {
        "BLENDER_BIN": "/path/to/blender"
      }
    }
  }
}
```

Or invoke via CLI subcommand: `blender-agent-pipeline mcp-serve`.

### Reproducible Demo

Run `python assets/record_demo.py` to execute the full staged workflow in a temporary workspace (and regenerate `assets/demo.gif` if Pillow is installed in your environment).

---

## Testing

Tests are split into two tiers so CI stays fast and deterministic without requiring a GPU or Blender installation:

- **Unit tests (`tests/unit`)**: 100% CPU-only, run in GitHub Actions CI with subprocesses mocked. No Blender binary required.
  ```bash
  ruff check .
  pytest tests/unit -v
  ```
- **Integration tests (`tests/integration`)**: Marked with `@pytest.mark.integration` and auto-skipped unless `BLENDER_BIN` is set or `blender` is on `PATH`. Executes a real headless Blender render of `examples/minimal_scene/build_minimal_scene.py` and verifies `render_manifest.json`.
  ```bash
  BLENDER_BIN=/path/to/blender pytest tests/integration -v
  ```

---

## Roadmap

- **`v0.2.0`**: Cold/Hot GPU Colab packager for offloading heavy Cycles renders while preserving local gate approvals and SHA-256 manifest verification.

---

## License

This project is licensed under the MIT License — see [LICENSE](LICENSE) for details.
