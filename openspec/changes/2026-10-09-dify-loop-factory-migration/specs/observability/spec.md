# observability (delta)

## ADDED Requirements

### Requirement: Externally-driven (MCP) runs are observable alongside native runs
MCP-driven workflow runs SHALL emit the same OTel/Prometheus events as
CLI/Web-UI runs (reusing the in-process metrics bootstrap, Decision 5 W2),
tagged with `origin="mcp"` and the `run_id`. Phase start/end,
interrupt/resume, BUILD manifest result, and VERIFY gate outcome SHALL all
be present. MCP-driven runs SHALL therefore be auditable in Phoenix :46006
and Prometheus :9091 alongside LEF-native runs (not observability-dark).

#### Scenario: Paperclip-driven run is auditable
- **WHEN** a workflow run is triggered via the LEF MCP adapter
  (`origin="mcp"`) and completes a phase
- **THEN** the run's phase events are emitted with `origin="mcp"` +
  `run_id` and are visible in the existing Phoenix/Prometheus pipelines.
