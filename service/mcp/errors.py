"""Typed errors for the LEF MCP adapter (EYW-494 Option D, Decision 3).

The MCP adapter signals adapter-level failures with typed exceptions,
never sentinel strings (Decision 3). These are distinct from the
workflow's own typed errors (e.g. BuildReportMissingError) — they
describe the *adapter boundary*, not a phase node's behavior.
"""


class McpAdapterError(Exception):
    """Base class for LEF MCP adapter errors."""


class UnknownRunError(McpAdapterError):
    """``lef_resume`` (or a forward ``lef_run``) referenced a
    ``checkpoint_id`` / ``run_id`` with no saved checkpoint.

    The adapter is stateless: all durable state lives in the LangGraph
    checkpointer, so an unknown run is a typed boundary error, not a
    magic-string result.
    """


class RunConflictError(McpAdapterError):
    """A ``lef_run`` targeted a phase that conflicts with the persisted
    run's current position (e.g. requesting DEFINE when the thread is
    already past it, or re-targeting a completed run).
    """
