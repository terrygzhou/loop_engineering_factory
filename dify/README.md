# Dify "Loop Factory Lite" orchestrator

This directory is the **Dify-side scaffold** for EYW-494 Option D: Dify acts
as a thin, stateless orchestrator that drives LEF over MCP and owns the
BUILD-report Code-node. **All durable workflow state stays in LEF's
checkpointer** (`graph/checkpointer.py`, `AsyncSqliteSaver`) — Dify holds no
state of its own.

## What lives here

| File | Purpose |
|------|---------|
| `nodes/build_report_code.py` | The BUILD-report Code-node body (repo variant — imports `dify.constants`). Git-tracked source of truth. |
| `nodes/build_report_code_standalone.py` | The **pasted-into-Dify** variant: self-contained (no repo imports — Dify's Code-node sandbox can't resolve `dify.*`), with constants inlined. This exact text is what Dify hosts; `tests/test_dify_scaffold.py` pins it against the repo constants + `schemas/build_report.json` so it can't drift. |
| `constants.py` | Shared `STATUS_ENUM` + `REQUIRED_KEYS` that the Code-node and `schemas/build_report.json` both consume. Pin points the shared-schema CI guard (`tests/test_dify_scaffold.py`). |
| `loop_orchestrator.dify.json` | Placeholder for the exported Dify workflow. Overwrite with a real export once available (see below). |
| `README.md` | This file. |

## Importing the workflow

1. **Export** — in Dify, open the "Loop Factory Lite" app → export to a
   `.dify.json` file. Replace `loop_orchestrator.dify.json` with that export
   so the orchestrator design is versioned with the contract it consumes.
   (Until then the placeholder documents the shape.)
2. **Import** — in the target Dify instance, *App → Import* and select the
   `.dify.json`.
3. **Configure** the workflow's MCP tool step to point at the LEF MCP server
   (`service/mcp/`, internal-network-only, `LEF_MCP_API_KEY`-gated). The two
   tools the workflow drives:
   - `lef_run(phase, run_id, payload)` — start/continue; gated phases return
     `status="paused"` + `interrupt_payload` + `checkpoint_id`
   - `lef_resume(checkpoint_id, answers)` — re-attach to a paused run;
     `UnknownRunError` if no checkpoint, `RunConflictError` on re-targeting
4. **Import** `loop_orchestrator.dify.json` — it already embeds the
   standalone Code-node body. If Dify truncates/mangles the Code-node on
   import, re-paste from `nodes/build_report_code_standalone.py`.
5. **Register the MCP provider** before the tool nodes will bind:
   Dify Settings → Model Provider → MCP → add a server named `lef-mcp`
   pointing at `http://<lef-mcp-host>:8003` with `LEF_MCP_API_KEY`
   (internal-network-only, fail-closed — see `service/mcp/server.py`).

## Shared-schema rule (no drift)

The `build_report.json` manifest is a **two-producer contract**: LEF's
`_parse_build_report()` (permissive reader) and this Code-node (strict
producer) must agree on the shape defined by `schemas/build_report.json`
(the single source of truth). `tests/test_build_report_schema.py` and
`tests/test_dify_scaffold.py` pin that the schema file, the Code-node
constants, and the LEF reader all load the **same** status enum + required
keys. If you change the status vocabulary or the required-key set, update
`dify/constants.py`, `schemas/build_report.json`, and the LEF reader
together — the CI guard fails otherwise.
