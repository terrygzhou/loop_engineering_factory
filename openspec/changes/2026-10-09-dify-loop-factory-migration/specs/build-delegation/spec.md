# build-delegation (delta)

## ADDED Requirements

### Requirement: build_report.json has a single canonical JSON Schema
The BUILD manifest contract (Decision 1: `status`, `test_results`,
`files`, `errors`) SHALL be defined once in `schemas/build_report.json`.
LEF's `_parse_build_report()` (`graph/nodes/openhands_report.py`) SHALL
validate the agent-written manifest against this schema. The Dify-side
"Loop Factory Lite" Code node (Option B, out-of-repo) SHALL produce its
final `build_report.json`-shaped response against the same schema, so the
two producers stay in lockstep. A CI check SHALL assert the schema file
is the shared source of truth.

#### Scenario: Both LEF and Dify produce a valid manifest
- **WHEN** a run completes BUILD either through LEF's OpenHands delegation
  or the Dify "Loop Factory Lite" path
- **THEN** the produced `build_report.json` validates against
  `schemas/build_report.json`, and a missing/invalid manifest is still a
  hard fail (`BuildReportMissingError`, Decision 1) on the LEF path.
