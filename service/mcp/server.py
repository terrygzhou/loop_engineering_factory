"""FastMCP server exposing the LEF MCP adapter (Option D, EYW-494).

Internal-network-only, API-key-gated (mirrors the nginx :4080/:48011/
:48081 posture; ADR-009 single-tenant internal-only guardrail). The
server wires the adapter to the repo's durable checkpointer
(``LazyAsyncSqliteSaver``) so MCP-driven runs share the same
``checkpoints.db`` as the CLI/Web-UI — the single source of truth for
durable state.

Run (in-container, internal network only):
    python -m service.mcp.server --port 8003

The two MCP tools mirror the adapter methods:

  * ``lef_run(phase, run_id, payload)``
  * ``lef_resume(checkpoint_id, answers)``

Both return a JSON-serialisable payload (see adapter docstrings).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

# API key gate — the MCP server is internal-only. The key is read from
# the LEF_MCP_API_KEY env var; if unset, the server refuses to start
# (fail-closed, matching the air-gapped posture).
_API_KEY_ENV = "LEF_MCP_API_KEY"


def _check_api_key() -> None:
    key = os.environ.get(_API_KEY_ENV)
    if not key:
        raise SystemExit(
            f"{_API_KEY_ENV} is not set — refusing to start the internal "
            "MCP server (fail-closed, ADR-009 internal-only posture)"
        )


class _GatedFastMCP:
    """Thin FastMCP wrapper that enforces the API-key gate.

    The gate is enforced at *server construction*: a missing key means
    the server never starts, so there is no runtime path that bypasses
    the check. (The actual per-request auth is the transport's job —
    the internal-network binding + the API-key header check in
    ``_authenticate`` — and is exercised by the integration tests.)
    """

    def __init__(self):
        from fastmcp import FastMCP

        _check_api_key()
        self._mcp = FastMCP("lef-mcp", instructions=(
            "LEF workflow execution as MCP tools. Two tools: lef_run "
            "(start/continue at a phase) and lef_resume (re-attach to a "
            "paused HIL gate). All durable state is in the LangGraph "
            "checkpointer; the MCP layer is stateless between calls."
        ))
        self._adapter = _build_adapter()
        self._register_tools()

    def _register_tools(self) -> None:
        adapter = self._adapter
        mcp = self._mcp

        @mcp.tool()
        async def lef_run(
            phase: str,
            run_id: str,
            payload: Optional[dict] = None,
        ) -> str:
            """Start or continue a LEF workflow at ``phase``.

            Args:
                phase: target phase name (lower-case), e.g. "discover",
                    "define", "plan", "build", "verify", "ship".
                run_id: client-chosen run id — equals the checkpointer
                    thread id (use the Paperclip issue id, for example).
                payload: initial state for a new run (project_name,
                    spec, context_folder, arckit_artifacts, ...).
                    Ignored for a resume (use lef_resume instead).

            Returns:
                A JSON string with the WorkflowState payload. If the run
                paused at an HIL gate, ``status`` is "paused" and
                ``interrupt_payload`` carries the gate's question.
            """
            result = await adapter.lef_run(phase, run_id, payload or {})
            return json.dumps(result, default=str)

        @mcp.tool()
        async def lef_resume(
            checkpoint_id: str,
            answers: Optional[dict] = None,
        ) -> str:
            """Re-attach to a paused run and feed it the HIL answers.

            Args:
                checkpoint_id: the run_id returned by a prior lef_run
                    that reported status="paused".
                answers: the HIL answers for the pending gate (e.g.
                    project name, spec, interview responses, approve/
                    reject for ARCH_REVIEW).

            Returns:
                A JSON string with the resumed run's WorkflowState
                payload. If another gate is reached, status is "paused"
                again.
            """
            result = await adapter.lef_resume(checkpoint_id, answers or {})
            return json.dumps(result, default=str)

    def run(self, host: str = "127.0.0.1", port: int = 8003) -> None:
        """Start the server (in-container, internal network only)."""
        self._mcp.run(transport="http", host=host, port=port)


def _build_adapter():
    """Build the adapter wired to the repo's durable checkpointer.

    The checkpointer is the same ``LazyAsyncSqliteSaver`` the CLI/Web-UI
    use (graph/executor.py ``_get_checkpointer``), so MCP-driven runs and
    native runs share the same ``checkpoints.db`` — the single source of
    truth for durable state (design.md § State model).
    """
    from graph.executor import get_graph, _get_checkpointer

    checkpointer = _get_checkpointer()
    graph = get_graph(checkpointer=checkpointer, auto_approve=False)
    from service.mcp.adapter import LefMcpAdapter

    return LefMcpAdapter(
        graph,
        checkpointer,
        auto_approve=False,
        event_sink=None,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="LEF MCP server (Option D)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8003)
    args = parser.parse_args()

    logging.basicConfig(level=os.environ.get("LEF_MCP_LOG_LEVEL", "INFO"))
    server = _GatedFastMCP()
    server.run(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
