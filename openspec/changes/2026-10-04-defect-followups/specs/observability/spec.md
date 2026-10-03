# observability (delta)

## ADDED Requirements

### Requirement: Long runs emit a heartbeat and record a stop reason
Long-running legacy `opencode_local` runs SHALL post a heartbeat/comment at a
fixed cadence (target ~30 min) and SHALL record a first-class stop reason
before a run ends, so a ~98-min zero-output run that ends `cancelled` cannot
leave the thread with no explanation of *why* it stopped.

#### Scenario: Long run posts cadence + stop reason
- **WHEN** a run exceeds the heartbeat cadence without output
- **THEN** a heartbeat comment is posted and, on run end, a recorded
  stop-reason is attached to the terminal state

> Scope flag (B1): ops-policy change to the legacy runner; needs a decision on
> cadence + where the stop-reason is recorded. Tracked, not auto-approved.
