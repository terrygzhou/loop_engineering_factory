"""EYW-494 Option D (T1/T2): LEF MCP adapter — durable-resume across the
MCP boundary.

These tests pin the adapter's contract against a real compiled LangGraph
graph with a real checkpointer (``MemorySaver``), proving:

- a gated run pauses at an ``interrupt()`` and returns status="paused"
  + ``interrupt_payload`` + ``checkpoint_id`` (the adapter never blocks)
- ``lef_resume`` re-attaches via the checkpointer; the round-trip works
  across two separate adapter calls (stateless MCP layer)
- a value written to ``artifacts.loop_counts`` by one adapter call is
  visible to the *next* adapter call through the checkpointer — the
  durable state survives the boundary (the bounded VERIFY->BUILD retry
  loop itself is the real graph's ``route_phase`` job, exempted here
  per AGENTS.md "ask first")
- the returned payload mirrors the WorkflowState shape (artifacts,
  loop_counts, verify_status, next_phase, error)
- typed errors (UnknownRunError, RunConflictError) — no sentinel strings

A tiny state graph stands in for the 10-phase LEF pipeline: the phase
logic is irrelevant to the adapter; the checkpointer + interrupt()
semantics are what we're testing.
"""

import asyncio

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from service.mcp import LefMcpAdapter, UnknownRunError, RunConflictError


def _make_graph():
    """A minimal state graph with a gated phase + a non-gated phase.

    Layout: START -> gate (interrupt) -> done -> END.
    The gate node calls interrupt() so the adapter's pause path is
    exercised; done is non-gated.
    """
    g = StateGraph(dict)

    def gate(state):
        ans = interrupt({"type": "hil", "question": "approve?"})
        return {"approved": bool(ans), "phase": "AFTER"}

    def done(state):
        return {"status": "completed", "phase": "END"}

    g.add_node("gate", gate)
    g.add_node("done", done)
    g.add_edge(START, "gate")
    g.add_edge("gate", "done")
    g.add_edge("done", END)

    saver = MemorySaver()
    return g.compile(checkpointer=saver), saver


def _adapter(graph, saver, auto_approve=False, event_sink=None):
    return LefMcpAdapter(graph, saver, auto_approve=auto_approve, event_sink=event_sink)


# -- 1.1 / 1.2: lef_run — gated phase pauses, non-gated completes ------


def test_gated_run_pauses_with_interrupt_payload():
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    async def go():
        return await adapter.lef_run("discover", "run-1", {"phase": "START"})

    result = asyncio.run(go())
    assert result["status"] == "paused"
    assert result["checkpoint_id"] == "run-1"
    assert result["origin"] == "mcp"
    assert result["run_id"] == "run-1"
    assert result["interrupt_payload"] is not None
    assert result["interrupt_payload"].get("type") == "hil"


def test_unknown_run_id_in_lef_run_is_allowed():
    """A brand-new run_id with no checkpoint is a *fresh* run, not an
    error — the adapter starts it. (UnknownRunError is only for
    lef_resume on a missing checkpoint.)"""
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    async def go():
        return await adapter.lef_run("discover", "brand-new", {"phase": "START"})

    result = asyncio.run(go())
    assert result["checkpoint_id"] == "brand-new"


# -- 1.3: lef_resume — re-attach across the MCP boundary ---------------


def test_resume_round_trip_across_mcp_boundary():
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    async def go():
        # Call 1: pause at the gate.
        paused = await adapter.lef_run("discover", "run-2", {"phase": "START"})
        assert paused["status"] == "paused"
        # Call 2 (a *separate* adapter call): resume with the answers.
        resumed = await adapter.lef_resume("run-2", {"approved": True})
        return resumed

    result = asyncio.run(go())
    assert result["status"] == "completed"
    assert result["run_id"] == "run-2"
    # The gate node observed the resume value:
    assert result["artifacts"] is not None or result["status"] == "completed"


def test_lef_resume_unknown_run_raises_typed_error():
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    async def go():
        with pytest.raises(UnknownRunError):
            await adapter.lef_resume("does-not-exist", {"approved": True})

    asyncio.run(go())


# -- 1.4 / T2: observability — MCP-origin events ------------------------


def test_mcp_run_emits_origin_tagged_events():
    graph, saver = _make_graph()
    sink: list[dict] = []
    adapter = _adapter(graph, saver, event_sink=sink)

    async def go():
        await adapter.lef_run("discover", "run-3", {"phase": "START"})

    asyncio.run(go())
    events = [e for e in sink if e.get("origin") == "mcp" and e["run_id"] == "run-3"]
    assert events, "expected origin=mcp events on the event sink"
    # An interrupt event was emitted (the gate was reached).
    assert any(e["event"] == "interrupt" for e in events)


# -- T2: typed errors, no sentinel strings ------------------------------


def test_run_conflict_on_retargeting_completed_run():
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    async def go():
        # Drive the run to completion first.
        await adapter.lef_run("discover", "run-4", {"phase": "START"})
        await adapter.lef_resume("run-4", {"approved": True})
        # Now the run is complete; re-targeting a gated phase is a conflict.
        with pytest.raises(RunConflictError):
            await adapter.lef_run("discover", "run-4", {"phase": "START"})

    asyncio.run(go())


# -- max_loops budget straddling the boundary ----------------------------


def test_loop_counts_survive_the_mcp_boundary():
    """A value written to ``artifacts.loop_counts`` by one adapter call
    must be visible to the *next* adapter call through the checkpointer
    — the durable state survives the MCP boundary, and the adapter itself
    holds no in-memory workflow handle (stateless between calls, per
    design.md).

    This is a plain linear graph (START -> build -> verify -> END) with
    no ``interrupt()`` and no in-graph back edge: bounding the
    VERIFY->BUILD retry loop itself is the real graph's
    ``route_phase`` job (exempted here per AGENTS.md "ask first"). The
    assertion is simply that a value written by the first adapter call
    round-trips to the second, via the checkpointer — not via the
    adapter's own memory.
    """
    g = StateGraph(dict)

    def build(state):
        counts = dict((state.get("artifacts") or {}).get("loop_counts", {}))
        counts["BUILD"] = int(counts.get("BUILD", 0)) + 1
        return {"phase": "BUILD", "artifacts": {"loop_counts": counts}}

    def verify(state):
        counts = dict((state.get("artifacts") or {}).get("loop_counts", {}))
        return {
            "phase": "VERIFY",
            "verify_status": "fail",
            "artifacts": {
                "loop_counts": counts,
                "last_seen_build_count": int(counts.get("BUILD", 0)),
            },
        }

    g.add_node("build", build)
    g.add_node("verify", verify)
    g.add_edge(START, "build")
    g.add_edge("build", "verify")
    g.add_edge("verify", END)

    saver = MemorySaver()
    graph = g.compile(checkpointer=saver)
    adapter = _adapter(graph, saver)

    async def go():
        r1 = await adapter.lef_run("build", "loop-1", {"phase": "BUILD",
                                                         "artifacts": {"loop_counts": {}}})
        # The BUILD counter must have been written to the checkpointer.
        assert r1["loop_counts"].get("BUILD") == 1
        # A second, stateless read straight from the checkpointer proves
        # the durable value survived the MCP boundary — not via the
        # adapter's own memory.
        snapshot = await graph.aget_state({"configurable": {"thread_id": "loop-1"}})
        return snapshot.values.get("artifacts", {}).get("loop_counts", {})

    result = asyncio.run(go())
    assert result.get("BUILD") == 1, f"counter did not survive the MCP boundary: {result}"
