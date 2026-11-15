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
| `loop_orchestrator.dify.json` | The Dify 1.17-importable "Loop Factory Lite" workflow (EYW-494 Option D + EYW-559 fire-and-forget: loop-1 polling + post-loop lef_poll_final + lef_status_code classifier; see "fire-and-forget + terminal-poll contract" below). |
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

## EYW-559: fire-and-forget + terminal-poll contract

Dify's MCP transport enforces a hard ~300 s per-tool-call SSE read limit,
but a full LLM-bound DISCOVER→BUILD pipeline takes far longer than that.
`lef_run` therefore **never blocks on the pipeline**: it validates the
target, streams in an `asyncio` background task, and returns
`status="running"` in milliseconds. The Dify workflow then polls:

1. **loop-1** (loop node, `loop_count=120`) — repeats `lef_poll-1`
   (MCP `lef_poll` tool) + `lef_sleep-1` (Code-node `time.sleep(5)` —
   Dify 1.17 has no delay node) for up to ~10 min.
2. **lef_poll_final-1** — a single `lef_poll` call AFTER the loop.
   This closes the loop's output-stream race (pulling `lef_poll-1.text`
   from the end node after the loop exits raises
   `Stream lef_poll-1.text is already closed` in Dify 1.17).
3. **lef_status_code-1** — parses `lef_poll_final-1.json` (Dify 1.17
   MCP tools surface structured output on the `json` output — an array
   of JSON-string chunks — and leave `text` empty) into
   `lef_result_text` (the terminal payload, or `""` when still running /
   unparseable) + `lef_terminal` (boolean: `completed` / `paused` /
   `failed` only).

End node outputs: `lef_result` = `lef_result_text` (terminal payload
JSON); `lef_terminal` = the classifier's boolean; `build_report_manifest`
= the tolerant Code-node manifest (degrades to `status=partial` for the
running receipt — the documented, intentional semantics of this producer
node).

> **Tradeoff (documented):** for Dify 1.17 MCP tool nodes the loop's
> `text contains completed` break condition is unreachable (the `text`
> output is empty; structured output lands on `json`), so the loop runs
> to its 120-iteration cap every time. Each iteration is one cheap MCP
> poll + a 5 s sleep, so the cap is a ~10-min bounded poll window —
> fast enough per iteration, and the post-loop `lef_poll_final` catches
> the terminal payload either way.
1. **Register the MCP provider** before the tool nodes will bind:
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
