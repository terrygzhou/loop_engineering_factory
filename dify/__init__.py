"""Dify-side scaffold for the "Loop Factory Lite" orchestrator (EYW-494 D).

This package holds the *code* of the out-of-repo Dify workflow that drives
LEF over MCP and owns the BUILD-report Code-node. The exported
``loop_orchestrator.dify.json`` is a versioned placeholder until a live
Dify instance exports the real orchestrator; the Code-node body
(``nodes/build_report_code.py``) is the git-tracked source of truth that is
pasted into Dify's Code-node at build time.

All durable workflow state stays in LEF's checkpointer — Dify is a thin,
stateless orchestrator. See ``dify/README.md``.
"""

from dify import constants, nodes  # noqa: F401
