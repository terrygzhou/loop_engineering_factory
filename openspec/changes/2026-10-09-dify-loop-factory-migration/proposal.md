# Change: Dify workflow incorporation — LEF MCP adapter (Option D) + shared build_report.json contract

Issue: EYW-494 · Refs: [[ADR-009-Single-Tenant-Internal-Only-Dify-Adoption]], [[EYW-465-dify-ce-sandbox-trial-verification-report]],
assessment: `Agentic/platforms/dify/2026-10-09-dify-loop-factory-migration-assessment` (Obsidian vault).

## Why

EYW-494 recommends Option B (Hybrid) with Option D as its entry phase:
Dify CE becomes the low-code "fast path" (Loop Factory Lite for the standard
recipe); LEF (LangGraph) stays the durable runtime (HIL gates,
`AsyncSqliteSaver` checkpointing, VERIFY↔BUILD retry, REFLECT ChromaDB
loop). Option D — exposing LEF phase nodes as MCP tools — is the cheap,
reversible, additive prerequisite that unblocks B, the Paperclip
integration, and any other MCP-capable agent system.

This change implements **Option D in the LEF repo** plus the contract
safeguards the assessment flagged as risks. The Dify-side authoring
(Option B, "Loop Factory Lite") lives in the Dify workspace (out of repo);
this change defines the LEF-side surface it consumes.

## What changes

### 1. LEF MCP adapter (Option D) — new `service/mcp/`

- Thin internal MCP server (network-restricted, API-key auth, mirroring the
  existing nginx/internal-network policy; no public exposure) that exposes
  LEF phase execution as MCP tools.
- **Tool surface — two tools, not seven:**
  - `lef_run(phase, run_id, payload)` — start or continue a workflow at the
    named phase. When the run reaches an HIL `interrupt()`, the tool
    returns `{"status": "paused", "checkpoint_id": <thread_id/run_id>,
    "interrupt_payload": {...}}` instead of blocking.
  - `lef_resume(checkpoint_id, answers)` — resume a paused run via
    `Command(resume=...)` against the existing `AsyncSqliteSaver`.
- **Durable-resume semantics (the flagged design risk, now designed):**
  HIL gates (`discover`, `review`/ARCH_REVIEW) use node-level
  `interrupt()`, which cannot hold across a synchronous MCP call. The
  adapter therefore never blocks on an interrupt: it persists the
  checkpointer thread (`run_id` = checkpoint key), returns the paused
  payload to the MCP client, and re-attaches on `lef_resume`. The
  `AsyncSqliteSaver` remains the single source of truth for durable state;
  the MCP boundary is stateless between calls. Non-gated phases
  (`define`, `plan`, `build`, `verify`, `ship`, `reflect`, `seed_data`)
  run to completion and return the structured payload directly.
- Each tool returns the same structured payload the phase node already
  writes to `WorkflowState` (`artifacts.*`, `loop_counts`,
  `verify_status`, `next_phase`, `error`).
- The adapter is **thin and additive**: it invokes the existing graph
  runner (`graph/runner.py`), never re-implements phase logic, and never
  mutates `route_phase`, `_forward_paths`, `max_loops`, or the phase nodes.

### 2. Shared `build_report.json` JSON Schema (contract duplication guard)

- New `schemas/build_report.json` — a single canonical JSON Schema for the
  BUILD contract (Decision 1: `status`/`test_results`/`files`/`errors`).
- LEF's `_parse_build_report()` (`graph/nodes/openhands_report.py`)
  validates against this schema.
- The Dify "Loop Factory Lite" Code node (out-of-repo, Option B) SHALL
  assemble its final response against the **same schema file** (copied into
  the Dify workspace / referenced in the Dify study notes).
- Rationale: acceptance criterion #2 of EYW-494 requires both paths to
  produce a valid `build_report.json`; two hand-rolled implementations of
  the same shape will drift. One shared schema keeps them in lockstep.

### 3. Observability for externally-driven runs

- MCP-driven runs emit the same OTel/Prometheus events as CLI/Web-UI runs
  (reusing `observability/` + in-process metrics bootstrap, Decision 5 W2):
  phase-start/end, interrupt/resume, BUILD manifest result, VERIFY gate
  outcome — tagged with `run_id` + `origin=mcp` so Paperclip-driven runs
  are auditable in Phoenix :46006 / Prometheus :9091 alongside LEF-native
  runs. Dify-side runs (Option B) are out of scope here; their telemetry
  wiring is a separate task owned with the Dify workspace.

## Non-goals

- **No Option A** — LangGraph durable checkpointing is not replaced by
  Dify execution records.
- **No Dify-side authoring in this repo** — the "Loop Factory Lite"
  workflow, Paperclip trigger, and Dify KB are out-of-repo (Dify
  workspace / Paperclip owner); this change only defines the LEF-side
  contract they consume.
- **No change to HIL gate locations** — `interrupt()` gates stay in
  `graph/nodes/discover.py` and `graph/nodes/review.py`.
- **No REFLECT/ChromaDB change** — Option C (REFLECT → Dify KB / Qdrant)
  stays deferred, gated on the EYW-465 embedding caveat (separate work).
- **No OpenHands change** — BUILD stays the OpenHands Gateway delegation
  (`openhands_build.py`); the MCP adapter just makes it reachable from
  MCP clients.
- **No multi-tenant Dify** — single-tenant, internal-only per ADR-009;
  multi-tenant need is the CEO-escalation trigger, not an engineering task.
- **No "standard recipe" definition** — that one-pager (phases, skipped HIL
  gates, ARCH_REVIEW-lite semantics) is an EA+CEO artifact that gates
  Option B authoring; it does not gate this LEF-side adapter work.

## Impact

- Code (new): `service/mcp/` (MCP server + tool adapters),
  `schemas/build_report.json` (new canonical schema).
- Code (modified): `graph/nodes/openhands_report.py`
  (`_parse_build_report` validates against the shared schema),
  `graph/runner.py` or `service/mcp/` (interrupt→paused-payload mapping,
  resume re-attach), `observability/` (origin-tagged events for MCP runs).
- Tests: new `tests/test_mcp_adapter.py` (tool surface, paused/resume
  round-trip via the real `AsyncSqliteSaver`, payload shape =
  `WorkflowState` artifacts; MCP-fatal → typed error, no sentinel),
  `tests/test_build_report_schema.py` (shared schema validation, both
  producers), observability assertion (MCP run emits origin-tagged events).
- Spec deltas: `mcp-interop` (new capability), `build-delegation`
  (shared schema), `observability` (MCP-origin events), `repo-structure`
  (`service/mcp/` + `schemas/` layout).
- Effort: ~2–3 sprints (the assessment's 1–2 sprint estimate for Option D
  underweights the HIL-over-MCP durable-resume design; this change budgets
  for it explicitly).

## Needs decision

- **None blocking this change** — Option D is additive and reversible.
- CEO sign-off on the overall Option B+D recommendation (EYW-494) gates
  Option B *authoring* (Dify-side), not this LEF adapter. Per the
  assessment's own gate, no Dify-workflow code work starts before that
  sign-off; this branch delivers the LEF-side contract.
