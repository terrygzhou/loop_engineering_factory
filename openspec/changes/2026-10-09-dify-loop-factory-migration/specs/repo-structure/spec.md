# repo-structure (delta)

## MODIFIED Requirements

### Requirement: Directory layout
The repository SHALL keep the layout defined below; skills SHALL remain
`SKILL.md` files under skills/ and tests under tests/ (neither may be
excluded from the Docker build context). Two paths are added:
`service/mcp/` (LEF MCP adapter, Option D) and `schemas/` (canonical
`build_report.json` JSON Schema shared by LEF and the out-of-repo Dify
producer). All other rows are unchanged.

| Path | Purpose |
|---|---|
| `graph/` | LangGraph workflow: main.py, state.py, edges.py, runner.py, executor.py, checkpointer.py, ui_bridge.py, review_contract.py, achg_scanner.py, nodes/ |
| `graph/nodes/` | discover, define, plan, review, openhands_build, build_subgraph_legacy, build_helpers, seed_data, verify, ship, reflect. Sibling modules (seam split): `review_payload.py`, `define_prompts.py`, `define_confidence.py`, `verify_review.py`, `verify_tooling.py`, `verify_acceptance.py`, `openhands_client.py`, `openhands_report.py`, `openhands_prompt.py`, `openhands_merge.py`, `plan_diagrams.py`, `plan_confidence.py`, `discover_scan.py`, `discover_prefill.py`, `discover_interview.py`, `build_legacy_nodes.py`, `build_legacy_superapp.py`. Each sibling is imported only by its owning node file or by tests that target the moved helper directly; the node file re-exports all moved names so existing test imports keep resolving |
| `frontend/` | backend/ (FastAPI app.py, workflow_bridge.py, abort_manager.py), nginx/, static/ |
| `config/` | loader.py, guardrails.py, bounds_loader.py, config.yaml, guardrails.yaml, bounds.yaml |
| `tools/` | llm.py, loader.py, distiller.py, arckit_loader.py, context_manager.py, audit_logger.py, prompt_logger.py, stream_writer.py |
| `feedback/` | chroma_client.py, aggregator.py, diff_engine.py |
| `service/` | health.py, evaluator.py, otel_instrumentor.py, px_gate.py; `mcp/` = LEF MCP adapter (Option D): internal, API-key-gated MCP server exposing `lef_run` / `lef_resume`; stateless across calls; delegates to the existing graph runner + `AsyncSqliteSaver`. |
| `schemas/` | `build_report.json` — single canonical JSON Schema for the Decision-1 BUILD manifest, shared by LEF's `_parse_build_report()` and (out-of-repo) the Dify "Loop Factory Lite" Code node. |
| `log/` | logging.py (setup_logger + log_event) |
| `skills/` | 35 SKILL.md files |
| `tests/` | 312 tests, flat, conftest at tests/conftest.py |
| `output/` | generated projects land here |

The MCP adapter SHALL be thin and additive: it SHALL NOT mutate
`route_phase`, `_forward_paths`, `max_loops`, the phase nodes, or the
checkpointer.

#### Scenario: Generated project output
- **WHEN** a cycle completes SHIP
- **THEN** the generated project lives under output/<project_name>/

#### Scenario: Docker context guards
- **WHEN** the Docker image is built
- **THEN** .dockerignore excludes caches and build artifacts but never
  `*.md` (skills) or `tests/`

#### Scenario: Adding the adapter does not regress the native suite
- **WHEN** the MCP adapter (`service/mcp/`) and shared schema
  (`schemas/build_report.json`) are added
- **THEN** the existing LEF test suite remains green and unmodified for
  phase logic (the adapter is a new surface, not a rework of existing
  nodes).
