# mcp-interop (NEW capability)

## ADDED Requirements

### Requirement: LEF phase execution is exposed as an internal, stateless MCP server
The repo SHALL provide a thin, additive MCP server under `service/mcp/`
that exposes LEF workflow execution to MCP clients. The server SHALL be
internal-network-only and API-key-gated (mirroring the existing
nginx/:4080/:48011/:48081 posture) and SHALL add no public exposure. The
adapter SHALL invoke the existing graph runner and SHALL NOT re-implement
phase logic, `route_phase`, `_forward_paths`, `max_loops`, or the phase
nodes.

#### Scenario: MCP client drives a non-gated phase
- **WHEN** an MCP client calls `lef_run(phase, run_id, payload)` for a
  non-gated phase (define/plan/build/seed_data/verify/ship/reflect)
- **THEN** the run executes to completion within the call and the tool
  returns `status="completed"` with the same structured payload the phase
  node writes to `WorkflowState` (`artifacts.*`, `loop_counts`,
  `verify_status`, `next_phase`, `error`).

### Requirement: HIL interrupts map to a returnable paused state across the MCP boundary
When a run reaches a node-level `interrupt()`, the MCP tool SHALL NOT
block. It SHALL persist the checkpointer thread (`run_id` = thread id) and
return `status="paused"` with `interrupt_payload` + `checkpoint_id`. A
subsequent `lef_resume(checkpoint_id, answers)` SHALL re-attach via
`Command(resume=...)` against the existing `AsyncSqliteSaver`. The MCP
layer SHALL be stateless between calls; all durable state SHALL remain in
the LangGraph checkpointer.

#### Scenario: Resume works across the MCP call boundary
- **WHEN** `lef_run` on a gated phase (discover/review) pauses at an
  `interrupt()` and returns `checkpoint_id`, and a later call invokes
  `lef_resume(checkpoint_id, answers)`
- **THEN** the workflow resumes from the persisted checkpoint, the
  `AsyncSqliteSaver` round-trips the state, and `loop_counts`/
  `verify_status` are preserved (a VERIFY→BUILD retry straddling the
  boundary still respects `max_loops=2`).

### Requirement: MCP errors are typed, not sentinel strings
MCP adapter failures (unknown `run_id`, conflicting phase, adapter fault)
SHALL raise typed errors (Decision 3) and SHALL NOT return sentinel
strings. An unknown `run_id` SHALL raise `UnknownRunError`; a phase
conflict SHALL raise `RunConflictError`.

#### Scenario: Unknown run id
- **WHEN** `lef_resume` is called with a `checkpoint_id` that has no saved
  checkpoint
- **THEN** the adapter raises `UnknownRunError` (no magic string).
