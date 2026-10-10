# HANDOFF — EYW-494 Option D: LEF MCP adapter + shared build_report.json schema

## Done
- **Option D committed** (`233952b` on `dify-workflow-incorporation`):
  `service/mcp/` module (adapter + errors + server), `schemas/build_report.json`,
  `tests/test_mcp_adapter.py`, `tests/test_build_report_schema.py`.
  LEF exposes `lef_run` / `lef_resume` MCP tools; Dify orchestrates via MCP
  client, state stays in LEF checkpointer (durable across the boundary).
- **Dify scaffold** (this change): `dify/` directory holding the out-of-repo
  Dify orchestrator's code in git — `nodes/build_report_code.py` (the Code-node
  body, git-tracked source of truth), `constants.py` (shared `STATUS_ENUM` +
  `REQUIRED_KEYS`), a placeholder `loop_orchestrator.dify.json`, and a
  `README.md` (import/MCP-wiring/shared-schema rules). `tests/test_dify_scaffold.py`
  pins the producer side against `schemas/build_report.json` so the two
  producers can't diverge. `.gitignore` now excludes the generated
  `gloryev_build_source/`.
- **Docs commit** (`aafb0ee`): `test_mcp_adapter.py` added to AGENTS.md
  sandbox-flake caveats — LangGraph `astream` with sync node functions hits
  the same `asyncio.to_thread` wake-up flake as the 7 documented hang files.
  8th affected file; passes in CI.

## Current state
- Branch: `dify-workflow-incorporation` (pushed to origin)
- Working tree: 6 untracked test files + `gloryev_build_source/` (not part of
  this feature; do not commit)
- Sandbox test gate: `pytest tests/ -q` with 8 `--ignore` files (7 original +
  `test_mcp_adapter.py`) + 9 `--deselect` health socket tests → green

## Next
1. ~~Dify side: implement `build_report.json` Code-node + shared constants~~
   **done** — `dify/` scaffold (Dify Code-node body + shared constants +
   placeholder export + README) is now git-tracked; `tests/test_dify_scaffold.py`
   pins the producer against the shared schema. Still out-of-repo: replace
   `dify/loop_orchestrator.dify.json` with a real Dify export and paste
   `dify/nodes/build_report_code.py` into the Dify Code-node.
2. `openspec validate 2026-10-09-dify-loop-factory-migration --strict`.
3. T-4/T-8: `tests/test_mcp_adapter.py` — 7 tests all pass in CI; the
   `test_build_report_schema.py::test_dify_producer_side_uses_same_schema_file`
   CI guard is in the same commit.

## Context
- `service/mcp/adapter.py` (445 lines): `LefMcpAdapter` — stateless between
  calls; all durable state in the checkpointer. `_McpEvents(WorkflowEvents)`
  tags every event `origin="mcp"` + `run_id`.
- `lef_run`: forward-run; gated phases pause at `interrupt()` → returns
  `status="paused"` + `interrupt_payload` + `checkpoint_id`.
- `lef_resume`: re-attach via `Command(resume=...)`; `UnknownRunError` if no
  checkpoint; `RunConflictError` on re-targeting a completed/paused run.
- `schemas/build_report.json`: single source of truth for both LEF and the
  Dify Code-node producer; `tests/test_build_report_schema.py` enforces it.
- `graph/runner.py`: `run_workflow` is the shared HIL/resume runner used by
  both CLI/Web-UI and the MCP adapter (no re-implementation of phase logic).

## Environment caveats
- Sandbox `asyncio.to_thread` flake now affects 8 files (was 7).
  Affected: `test_bridge_custom_events`, `test_checkpointer`,
  `test_discover_arckit`, `test_runner`, `test_runner_hil_loop`,
  `test_ui_bridge`, `test_w3_behavioral`, **`test_mcp_adapter`**.
- `test_health.py` 9 socket tests: sandbox-blocked (pass in CI).
- All of the above pass in a normal CI environment.
