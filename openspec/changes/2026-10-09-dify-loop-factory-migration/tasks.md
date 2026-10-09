# Tasks — dify-loop-factory-migration (Option D: LEF MCP adapter + shared build_report.json contract)

Branch: `dify-workflow-incorporation`. Issue: EYW-494.

Order: T0 (shared schema first, unblocks the contract) → T1 (MCP adapter
core + durable-resume) → T2 (typed errors + observability) → T3 (CI contract
check). Gate: AGENTS.md close-out command (`pytest tests/ -q` with the 7
`to_thread`-hang files `--ignore`d and the 9 health socket tests
`--deselect`ed → 0 failures; `ruff check .` clean on modified files).

## 0. T0 — canonical build_report.json schema (contract duplication guard)

- [ ] 0.1 Author `schemas/build_report.json` (Decision-1 manifest:
      `status` in {pass,fail,partial}, `test_results`, `files[]`,
      `errors[]`).
- [ ] 0.2 Refactor `graph/nodes/openhands_report.py:_parse_build_report()`
      to validate the agent-written manifest against
      `schemas/build_report.json` (keep `BuildReportMissingError` hard-fail
      on missing/invalid — Decision 1 unchanged).
- [ ] 0.3 Add `tests/test_build_report_schema.py`: a valid manifest
      validates; a malformed one raises the existing typed error.

## 1. T1 — LEF MCP adapter with durable-resume (Option D core)

- [ ] 1.1 Scaffold `service/mcp/` (server + tool adapters),
      internal-network-only, API-key-gated; thin wrapper over the existing
      graph runner + `AsyncSqliteSaver`. No re-implementation of phase
      logic.
- [ ] 1.2 Implement `lef_run(phase, run_id, payload)`:
      - non-gated phases run to completion → `status="completed"` +
        `WorkflowState` payload (`artifacts.*`, `loop_counts`,
        `verify_status`, `next_phase`, `error`).
      - gated phases that pause at `interrupt()` → return
        `status="paused"` + `interrupt_payload` + `checkpoint_id`
        (= `run_id`); the adapter does NOT block on the interrupt.
- [ ] 1.3 Implement `lef_resume(checkpoint_id, answers)`: re-attach via
      `Command(resume=...)` against the `AsyncSqliteSaver`; MCP layer is
      stateless between calls.
- [ ] 1.4 Add `tests/test_mcp_adapter.py`: a gated run pauses and resumes
      across two separate calls via the real `AsyncSqliteSaver`; a
      VERIFY→BUILD retry straddling `lef_run`/`lef_resume` still respects
      `max_loops=2`; payloads match the `WorkflowState` shape.

## 2. T2 — typed errors + observability for MCP runs

- [ ] 2.1 Typed adapter errors (Decision 3): `UnknownRunError` (no saved
      checkpoint for `checkpoint_id`), `RunConflictError` (phase conflict
      for an existing `run_id`). No sentinel strings.
- [ ] 2.2 Tag MCP-run events with `origin="mcp"` + `run_id` (reuse
      in-process metrics / OTel, Decision 5 W2): phase start/end,
      interrupt/resume, BUILD manifest result, VERIFY outcome.
- [ ] 2.3 Add an observability assertion: an MCP-driven run emits
      `origin="mcp"` events visible alongside native runs.

## 3. T3 — CI contract check (both build_report producers agree)

- [ ] 3.1 CI check asserting `schemas/build_report.json` is the single
      shared source of truth for the BUILD manifest (LEF producer + the
      out-of-repo Dify Code node copy referenced in the Dify study notes).

## Out of scope in this repo (tracked on the EYW-494 assessment, not here)

- [ ] (B) Dify "Loop Factory Lite" workflow authoring — Dify workspace,
      after CEO sign-off; consumes `lef_run`/`lef_resume` + the shared
      schema.
- [ ] (C) REFLECT → Dify KB / Qdrant — deferred, gated on the EYW-465
      embedding caveat.
- [ ] Paperclip "run standard recipe" trigger — Paperclip owner.
- [ ] "Standard recipe" one-pager definition — EA Lead + CEO artifact.
