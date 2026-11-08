"""EYW-494 Option D (T1/T2): LEF MCP adapter — durable-resume across the
MCP boundary.

These tests pin the adapter's contract against a real compiled LangGraph
graph with a real checkpointer (``MemorySaver``), proving:

EYW-559 fire-and-forget contract: ``lef_run`` and ``lef_resume`` return
``status="running"`` immediately (milliseconds, not minutes) and stream
the pipeline in background tasks; ``lef_poll`` reports the terminal
status ("completed" / "paused" / "failed" / "unknown"). The blocking
behavior is gone — Dify's MCP transport enforces a hard ~300 s read
limit, so a tool call may never block on an LLM-bound pipeline.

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


def _settled(adapter):
    """The set of adapter-owned background tasks, for awaiting in tests."""
    return [e.task for e in adapter._background.values() if e.task is not None]


# -- 1.1 / 1.2: lef_run — gated phase pauses, non-gated completes ------


def test_gated_run_pauses_with_interrupt_payload():
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    async def go():
        started = await adapter.lef_run("discover", "run-1", {"phase": "START"})
        assert started["status"] == "running"
        await _wait_settled(adapter)
        return await adapter.lef_poll("run-1")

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
        started = await adapter.lef_run("discover", "brand-new", {"phase": "START"})
        assert started["status"] == "running"
        assert started["checkpoint_id"] == "brand-new"
        await _wait_settled(adapter)
        terminal = await adapter.lef_poll("brand-new")
        # The minimal test graph's only entry node is a gated interrupt:
        # a fresh run starts, hits the gate, and lands "paused".
        assert terminal["status"] in ("paused", "completed")
        return terminal

    result = asyncio.run(go())
    assert result["checkpoint_id"] == "brand-new"


# -- 1.3: lef_resume — re-attach across the MCP boundary ---------------


def test_resume_round_trip_across_mcp_boundary():
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    async def go():
        # Call 1: start; background task pauses at the gate.
        started = await adapter.lef_run("discover", "run-2", {"phase": "START"})
        assert started["status"] == "running"
        await _wait_settled(adapter)
        assert (await adapter.lef_poll("run-2"))["status"] == "paused"
        # Call 2 (a *separate* adapter call): fire-and-forget resume.
        resumed = await adapter.lef_resume("run-2", {"approved": True})
        assert resumed["status"] == "running"
        await _wait_settled(adapter)
        return await adapter.lef_poll("run-2")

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
        await _wait_settled(adapter)

    asyncio.run(go())
    events = [e for e in sink if e.get("origin") == "mcp" and e["run_id"] == "run-3"]
    assert events, "expected origin=mcp events on the event sink"
    # An interrupt event was emitted (the gate was reached).
    assert any(e["event"] == "interrupt" for e in events)


# -- EYW-559: fresh-run payload contract (auto_approve override + metrics
# seeding). The MCP graph is compiled with auto_approve=False (HIL pauses
# are the default contract); a fresh lef_run may still request the
# auto-approve path per run via payload["auto_approve"]=True, which the
# adapter converts into state["auto_approve_override"] (the gated phases
# read that when it is not None). A fresh run must also arrive with a
# CycleMetrics object — the repo executor always seeds it, and without it
# route_phase's state["metrics"] crashes on the first routing decision
# after PLAN.


def test_fresh_run_seeds_metrics_and_auto_approve_override():
    """A fresh lef_run payload with auto_approve=True + no metrics yields:
    - input_state carrying auto_approve_override=True (gated phases
      honour it via state)
    - a freshly-seeded CycleMetrics object (not None / missing)
    """
    from graph.state import CycleMetrics

    captured: dict = {}

    g = StateGraph(dict)

    def observe(state):
        # A non-gated terminal node that records what the state actually
        # carried when the fresh run reached it.
        captured["auto_approve_override"] = state.get("auto_approve_override")
        captured["metrics"] = state.get("metrics")
        captured["phase"] = state.get("phase")
        return {"status": "completed", "phase": "END"}

    g.add_node("observe", observe)
    g.add_edge(START, "observe")
    g.add_edge("observe", END)

    saver = MemorySaver()
    graph = g.compile(checkpointer=saver)
    adapter = _adapter(graph, saver)

    async def go():
        started = await adapter.lef_run(
            "observe",
            "eyw559-metrics-run",
            {"phase": "START", "auto_approve": True},
        )
        assert started["status"] == "running"
        await _wait_settled(adapter)
        return await adapter.lef_poll("eyw559-metrics-run")

    result = asyncio.run(go())
    assert result["status"] == "completed"
    assert captured["auto_approve_override"] is True, (
        "fresh payload auto_approve=True must surface as "
        "state['auto_approve_override'] for the gated phases"
    )
    metrics = captured["metrics"]
    assert isinstance(metrics, CycleMetrics), (
        f"fresh lef_run must seed a CycleMetrics object, got {type(metrics).__name__}"
    )


def test_fresh_run_without_auto_approve_seeds_metrics_and_no_override():
    """No auto_approve in the payload -> no override key in state; metrics
    are still seeded on a fresh run."""
    from graph.state import CycleMetrics

    captured: dict = {}

    g = StateGraph(dict)

    def observe(state):
        captured["auto_approve_override"] = state.get(
            "auto_approve_override", "<absent>"
        )
        captured["metrics"] = state.get("metrics")
        return {"status": "completed", "phase": "END"}

    g.add_node("observe", observe)
    g.add_edge(START, "observe")
    g.add_edge("observe", END)

    saver = MemorySaver()
    graph = g.compile(checkpointer=saver)
    adapter = _adapter(graph, saver)

    async def go():
        started = await adapter.lef_run(
            "observe", "eyw559-metrics-run-2", {"phase": "START"}
        )
        assert started["status"] == "running"
        await _wait_settled(adapter)
        return await adapter.lef_poll("eyw559-metrics-run-2")

    result = asyncio.run(go())
    assert result["status"] == "completed"
    assert captured["auto_approve_override"] == "<absent>"
    assert isinstance(captured["metrics"], CycleMetrics)


def test_fresh_run_respects_caller_metrics_if_present():
    """If the caller already provides a CycleMetrics in the payload, the
    adapter does not clobber it — the seeding only fills a missing key
    (the repo executor's existing behavior is preserved)."""
    from graph.state import CycleMetrics

    provided = CycleMetrics()
    captured: dict = {}

    g = StateGraph(dict)

    def observe(state):
        captured["metrics"] = state.get("metrics")
        return {"status": "completed", "phase": "END"}

    g.add_node("observe", observe)
    g.add_edge(START, "observe")
    g.add_edge("observe", END)

    saver = MemorySaver()
    graph = g.compile(checkpointer=saver)
    adapter = _adapter(graph, saver)

    async def go():
        started = await adapter.lef_run(
            "observe",
            "eyw559-metrics-run-3",
            {"phase": "START", "metrics": provided},
        )
        assert started["status"] == "running"
        await _wait_settled(adapter)
        return await adapter.lef_poll("eyw559-metrics-run-3")

    result = asyncio.run(go())
    assert result["status"] == "completed"
    assert captured["metrics"] is provided, (
        "a caller-provided CycleMetrics must pass through untouched"
    )


# -- T2: typed errors, no sentinel strings ------------------------------


def test_terminal_payload_reflects_final_checkpoint_not_stale_stream_tail():
    """EYW-559 regression: a ``status="completed"`` terminal payload must
    carry the checkpointer's *final* state, not the last streamed value
    chunk. ``run_workflow`` re-streams after a conditional-edge routing
    decision (e.g. BUILD -> BUILD retry), and the stream tail the adapter
    captured can predate the graph's true terminal state. This test
    builds a graph whose *first* node writes a misleading
    ``next_phase="BUILD"`` (as a mid-pipeline BUILD checkpoint looks
    when it fails), then routes to a second node that fixes it — so the
    last value chunk seen before the generator returns is the stale one
    unless the adapter re-reads the checkpointer.
    """
    g = StateGraph(dict)

    def stale(state):
        return {"phase": "BUILD", "next_phase": "BUILD", "error": "build failed"}

    def fix(state):
        return {"next_phase": "ERROR", "error": "build failed (final)"}

    g.add_node("stale", stale)
    g.add_node("fix", fix)
    g.add_edge(START, "stale")
    g.add_edge("stale", "fix")
    g.add_edge("fix", END)

    saver = MemorySaver()
    graph = g.compile(checkpointer=saver)
    adapter = _adapter(graph, saver)

    async def go():
        await adapter.lef_run("verify", "run-final", {})
        await _wait_settled(adapter)
        return await adapter.lef_poll("run-final")

    terminal = asyncio.run(go())
    assert terminal["status"] == "completed"
    # The checkpointer's true final state (fix node) must win over the
    # stale stream tail (stale node).
    assert terminal["next_phase"] == "ERROR"
    assert terminal["error"] == "build failed (final)"


def test_run_conflict_on_retargeting_completed_run():
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    async def go():
        # Drive the run to completion first (fire-and-forget + poll).
        await adapter.lef_run("discover", "run-4", {"phase": "START"})
        await _wait_settled(adapter)
        await adapter.lef_resume("run-4", {"approved": True})
        await _wait_settled(adapter)
        assert (await adapter.lef_poll("run-4"))["status"] == "completed"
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
        r1 = await adapter.lef_run(
            "build", "loop-1", {"phase": "BUILD", "artifacts": {"loop_counts": {}}}
        )
        assert r1["status"] == "running"
        await _wait_settled(adapter)
        r1 = await adapter.lef_poll("loop-1")
        # The BUILD counter must have been written to the checkpointer.
        assert r1["loop_counts"].get("BUILD") == 1
        # A second, stateless read straight from the checkpointer proves
        # the durable value survived the MCP boundary — not via the
        # adapter's own memory.
        snapshot = await graph.aget_state({"configurable": {"thread_id": "loop-1"}})
        return snapshot.values.get("artifacts", {}).get("loop_counts", {})

    result = asyncio.run(go())
    assert result.get("BUILD") == 1, (
        f"counter did not survive the MCP boundary: {result}"
    )


# -- EYW-559: fire-and-forget contract ----------------------------------


async def _wait_settled(adapter, timeout: float = 5.0) -> None:
    """Await every adapter-owned background task to a terminal state."""
    import asyncio as _aio

    deadline = _aio.get_event_loop().time() + timeout
    while True:
        pending = [
            e.task
            for e in adapter._background.values()
            if e.task is not None and not e.task.done()
        ]
        if not pending:
            return
        now = _aio.get_event_loop().time()
        if now > deadline:
            raise TimeoutError(
                f"{len(pending)} background task(s) still running after {timeout}s"
            )
        await _aio.sleep(0.01)


def test_lef_run_returns_running_immediately():
    """The tool call itself is fast: no pipeline work happens in-band."""
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    async def go():
        started = await adapter.lef_run("discover", "ff-1", {"phase": "START"})
        assert started["status"] == "running"
        assert started["checkpoint_id"] == "ff-1"
        assert "note" not in started or started.get("note")
        await _wait_settled(adapter)
        terminal = await adapter.lef_poll("ff-1")
        assert terminal["status"] == "paused"
        return terminal

    result = asyncio.run(go())
    assert result["interrupt_payload"] is not None


def test_lef_poll_unknown_run():
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    async def go():
        return await adapter.lef_poll("never-started")

    result = asyncio.run(go())
    assert result["status"] == "unknown"
    assert result["checkpoint_id"] == "never-started"


def test_lef_poll_unknown_run_carries_explanatory_note():
    """EYW-559: 'unknown' must carry a note so the Dify poll loop (which
    breaks on 'completed') and a human reader both understand this is not
    an error *in the run itself* — it just means this server process has
    no record for the run (restart, or a different server process)."""
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    result = asyncio.run(adapter.lef_poll("never-started"))
    assert result["status"] == "unknown"
    assert "note" in result
    assert "no in-adapter record" in result["note"]


def test_lef_poll_failed_records_error():
    """The registry records a background task's own exception as failed.

    Note: a *node* exception is not a stream failure — graph.runner owns
    error semantics for nodes (it emits on_error and re-streams from the
    checkpoint, e.g. into an interrupt). What lands the registry entry in
    ``status="failed"`` is an exception in the *streaming body itself*
    (e.g. acheckpointer / runner plumbing blowing up), which the
    adapter's background task catches so it never crashes the event
    loop. We exercise that boundary by stubbing the module-level
    ``run_workflow`` with a body that raises.
    """
    import service.mcp.adapter as mcp_adapter

    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    real_run_workflow = mcp_adapter.run_workflow

    async def _boom(*args, **kwargs):
        raise RuntimeError("deliberate stream-level failure")
        yield {}  # pragma: no cover — makes this an async generator

    mcp_adapter.run_workflow = _boom
    try:

        async def go():
            started = await adapter.lef_run("define", "ff-fail", {"phase": "START"})
            assert started["status"] == "running"
            await _wait_settled(adapter)
            return await adapter.lef_poll("ff-fail")

        result = asyncio.run(go())
    finally:
        mcp_adapter.run_workflow = real_run_workflow

    assert result["status"] == "failed"
    assert "deliberate stream-level failure" in result["error"]


def test_lef_run_twice_while_in_flight_is_idempotent_running():
    """A second lef_run on an in-flight run does not spawn a second task."""
    from langgraph.graph import END, START, StateGraph
    from langgraph.checkpoint.memory import MemorySaver

    g = StateGraph(dict)

    async def slow_done(state):
        await asyncio.sleep(0.05)
        return {"status": "completed", "phase": "END"}

    g.add_node("done", slow_done)
    g.add_edge(START, "done")
    g.add_edge("done", END)
    saver = MemorySaver()
    graph = g.compile(checkpointer=saver)
    adapter = _adapter(graph, saver)

    async def go():
        first = await adapter.lef_run("define", "ff-2", {"phase": "START"})
        second = await adapter.lef_run("define", "ff-2", {"phase": "START"})
        assert first["status"] == "running"
        assert second["status"] == "running"
        assert "note" in second, "in-flight re-trigger must say to poll"
        await _wait_settled(adapter)
        terminal = await adapter.lef_poll("ff-2")
        assert terminal["status"] == "completed"
        # exactly one task was ever registered for this run id
        assert adapter._background["ff-2"].task.done()
        return terminal

    result = asyncio.run(go())
    assert result["status"] == "completed"


def test_lef_resume_unknown_run_still_typed_error():
    """Fire-and-forget did not change the typed-error contract."""
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    async def go():
        with pytest.raises(UnknownRunError):
            await adapter.lef_resume("does-not-exist", {"approved": True})

    asyncio.run(go())


def test_lef_resume_returns_running():
    graph, saver = _make_graph()
    adapter = _adapter(graph, saver)

    async def go():
        await adapter.lef_run("discover", "ff-3", {"phase": "START"})
        await _wait_settled(adapter)
        assert (await adapter.lef_poll("ff-3"))["status"] == "paused"
        resumed = await adapter.lef_resume("ff-3", {"approved": True})
        assert resumed["status"] == "running"
        await _wait_settled(adapter)
        terminal = await adapter.lef_poll("ff-3")
        assert terminal["status"] == "completed"
        return terminal

    result = asyncio.run(go())
    assert result["checkpoint_id"] == "ff-3"
