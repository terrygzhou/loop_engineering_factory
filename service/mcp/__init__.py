"""LEF MCP adapter (EYW-494 Option D).

Exposes LEF workflow execution to MCP clients via a thin, additive,
stateless adapter over the shared graph runner + AsyncSqliteSaver.
See service/mcp/adapter.py for the tool surface (lef_run / lef_resume)
and service/mcp/server.py for the FastMCP server.

Design (openspec/changes/2026-10-09-dify-loop-factory-migration/design.md):
- two tools, not one-per-phase;
- the adapter never blocks on an HIL interrupt — it returns a
  status="paused" payload + checkpoint_id and the client re-attaches
  via lef_resume;
- all durable state stays in the LangGraph checkpointer; the MCP
  layer is stateless between calls.
"""

from service.mcp.errors import (
    UnknownRunError,
    RunConflictError,
    McpAdapterError,
)
from service.mcp.adapter import LefMcpAdapter

__all__ = [
    "UnknownRunError",
    "RunConflictError",
    "McpAdapterError",
    "LefMcpAdapter",
]
