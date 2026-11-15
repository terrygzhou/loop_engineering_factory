# Design — LEF MCP adapter: durable-resume across the MCP boundary

## Context

LangGraph HIL gates (`discover`, `review`/ARCH_REVIEW) use node-level
`interrupt()` from `langgraph.types`. A paused run's state is persisted by
`AsyncSqliteSaver` under a thread id; resuming is `Command(resume=value)`
on the same thread. An MCP tool call is a request/response exchange — it
cannot hold an open interrupt for an unbounded human-approval wait. So the
adapter must map "run paused at a gate" to a *returnable* result and
"resume" to a *separate* call.

## Tool surface

Two tools, not one-per-phase:

```
lef_run(phase: str, run_id: str, payload: object) ->
    { "status": "completed"|"paused",
      "checkpoint_id": <run_id/thread_id>,
      "next_phase": str|null,
      "artifacts": {...},          # WorkflowState.artifacts subset
      "loop_counts": {...},
      "verify_status": str|null,
      "interrupt_payload": {...}   # only when status == "paused"
    }

lef_resume(checkpoint_id: str, answers: object) ->
    { "status": "completed"|"paused",
      "checkpoint_id": <run_id/thread_id>,
      ... same fields as lef_run ... }
```

- `run_id` is client-chosen (e.g. Paperclip issue id) and equals the
  `AsyncSqliteSaver` thread id — it is the durable-state key.
- **Non-gated phases** (`define`, `plan`, `build`, `seed_data`, `verify`,
  `ship`, `reflect`): run to completion within the call; return
  `status="completed"` + the structured payload.
- **Gated phases** (`discover`, `review`): if the run pauses at an
  `interrupt()`, return `status="paused"` + `interrupt_payload` +
  `checkpoint_id`; the client later calls `lef_resume` with its answers.
- **VERIFY retry budget** is unaffected: `loop_counts` lives in
  `artifacts` and round-trips through the checkpointer, so a
  VERIFY→BUILD loop that straddles `lef_run`/`lef_resume` calls still
  respects `max_loops=2`.

## State model

- The MCP layer is **stateless between calls.** All durable state is in
  `AsyncSqliteSaver` (existing `graph/checkpointer.py`); the adapter
  never keeps an in-memory workflow handle. This is why resume works
  "across the MCP call boundary": re-attach by thread id +
  `Command(resume=...)`.
- A `run_id` with no saved checkpoint → typed `UnknownRunError` (no
  sentinel string, Decision 3).
- Idempotency: calling `lef_run` with an existing `run_id` that is
  already at a *later* phase resumes forward; a conflicting phase is a
  typed `RunConflictError`.

## Contract duplication (build_report.json)

- `schemas/build_report.json` is the single source of truth for the
  BUILD manifest (Decision 1). LEF's `_parse_build_report()` and the
  Dify Code node (Option B, out-of-repo) both validate/produce against
  it. A CI check asserts the two producers agree (a Dify-side copy of the
  schema is diffed in the Dify study notes, not in this repo — this repo
  owns the canonical file).

## Observability

- MCP-driven runs tag every event with `origin="mcp"` + `run_id`, reusing
  the existing OTel exporter + in-process metrics (Decision 5 W2).
  Phoenix :46006 and Prometheus :9091 already receive CLI/Web-UI runs;
  MCP runs join the same streams, so Paperclip-driven runs are not
  observability-dark.

## Security / network

- MCP server is internal-network-only, API-key-gated — same posture as
  nginx :4080/:48011/:48081. No public exposure. (Matches ADR-009
  internal-only guardrail.)

## Risks & mitigations

| Risk | Mitigation |
|---|---|
| Durable-resume mis-mapped across MCP boundary | Two-tool surface + stateless adapter + real `AsyncSqliteSaver` round-trip test (T1) |
| `build_report.json` drift between LEF and Dify producers | Single shared schema file + CI diff check |
| MCP run invisible to ops | `origin=mcp` + `run_id` event tagging into existing OTel/Prom |
| Accidental lock-in to Dify | Adapter is additive; LEF remains the single source of truth; Dify is a consumer, not owner of state |
