"""LEF MCP adapter — thin, additive, stateless tool surface (Option D).

Exposes LEF workflow execution to MCP clients as two tools:

  * ``lef_run(phase, run_id, payload)``  — start or continue a workflow at
    the named phase. For non-gated phases the run executes to completion
    within the call. For gated phases that pause at an ``interrupt()``,
    the tool returns ``status="paused"`` + ``interrupt_payload`` +
    ``checkpoint_id`` instead of blocking.
  * ``lef_resume(checkpoint_id, answers)`` — re-attach to a paused run via
    ``Command(resume=...)`` against the existing checkpointer.

Design invariants (design.md):
- The MCP layer is **stateless between calls.** All durable state is in
  the LangGraph checkpointer (``AsyncSqliteSaver``); the adapter holds no
  in-memory workflow handle. This is why resume works across the MCP
  boundary.
- The adapter invokes the shared graph runner (``graph.runner.run_workflow``)
  and never re-implements phase logic, ``route_phase``, ``_forward_paths``,
  ``max_loops``, or the phase nodes.
- Every event is tagged ``origin="mcp"`` + ``run_id`` so Paperclip-driven
  runs are auditable alongside CLI/Web-UI runs (T2 / observability spec).
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Optional

from langgraph.types import Command

from graph.runner import (
    HilPause,
    WorkflowEvents,
    build_resume_payload,
    run_workflow,
)
from service.mcp.errors import RunConflictError, UnknownRunError

logger = logging.getLogger(__name__)

# Non-gated phases run to completion within a single lef_run call.
# Gated phases pause at an interrupt() and return a paused payload.
_NON_GATED_PHASES = frozenset(
    {
        "define",
        "plan",
        "build",
        "seed_data",
        "verify",
        "ship",
        "reflect",
    }
)


class _McpEvents(WorkflowEvents):
    """WorkflowEvents sink that tags MCP-origin events (T2).

    Mirrors the in-process metrics / OTel surface used by CLI/Web-UI runs
    so MCP-driven runs are not observability-dark. Events are emitted
    with origin="mcp" + run_id so the existing Prometheus/Phoenix
    pipelines can join them.
    """

    def __init__(self, run_id: str, sink: Optional[Any] = None):
        self.run_id = run_id
        self._sink = sink  # optional external collector (for tests)
        self._last_chunk: Optional[dict] = None
        self.events: list[dict] = []

    def _emit(self, event: str, **ctx) -> None:
        record = {"origin": "mcp", "run_id": self.run_id, "event": event, **ctx}
        self.events.append(record)
        logger.info(json.dumps(record))
        if self._sink is not None:
            if callable(self._sink):
                self._sink(record)
            else:
                # List-style collector (e.g. tests): append in place.
                self._sink.append(record)

    async def on_values(self, chunk: dict, phase: str) -> None:
        self._last_chunk = chunk
        self._emit("phase_values", phase=phase)

    async def on_custom(self, payload: Any) -> None:
        self._emit("custom", payload=repr(payload))

    async def on_interrupt(self, pause: HilPause) -> None:
        self._emit("interrupt", phase=pause.phase, hil_type=pause.hil_type)

    async def on_resumed(self, pause, resume_data, update_data) -> None:
        self._emit("resumed", phase=pause.phase, hil_type=pause.hil_type)

    async def on_complete(self, final_state) -> None:
        self._emit("complete", phase=self._last_chunk.get("phase") if self._last_chunk else None)

    async def on_error(self, error: BaseException) -> None:
        self._emit("error", error=str(error), type=type(error).__name__)

    async def on_stale_nodes(self, pending: list) -> None:
        self._emit("stale_nodes", pending=pending)

    async def on_aborted(self) -> None:
        self._emit("aborted")


class LefMcpAdapter:
    """Stateless MCP tool surface over the shared graph runner.

    Construct with a compiled graph + a checkpointer that is shared
    across calls (so ``lef_resume`` can re-attach to a paused run). The
    default ``MemorySaver`` is adequate for tests / in-process use;
    production wiring (``server.py``) uses the repo's
    ``LazyAsyncSqliteSaver`` so the adapter and the CLI/Web-UI share the
    same durable store.
    """

    def __init__(
        self,
        graph,
        checkpointer,
        *,
        auto_approve: bool = False,
        event_sink: Optional[Callable[[dict], None]] = None,
    ):
        self.graph = graph
        self.checkpointer = checkpointer
        self.auto_approve = auto_approve
        self._event_sink = event_sink

    # ── tool 1: lef_run ─────────────────────────────────────────────

    async def lef_run(
        self,
        phase: str,
        run_id: str,
        payload: Optional[dict] = None,
    ) -> dict:
        """Start or continue a workflow at ``phase``.

        Returns the structured payload the phase node writes to
        ``WorkflowState`` (artifacts, loop_counts, verify_status,
        next_phase, error) plus adapter-level fields:

          * ``status``  — ``"completed"`` (run reached the END of the
            targeted sub-flow) or ``"paused"`` (run paused at an
            ``interrupt()`` and the client should call ``lef_resume``).
          * ``checkpoint_id`` — the ``run_id`` / thread id, for a later
            ``lef_resume``.
          * ``interrupt_payload`` — present only when paused.

        See design.md § Tool surface for the full field list.
        """
        if not run_id:
            raise ValueError("run_id is required (it is the checkpointer thread id)")

        # A forward lef_run on an existing run must target the phase the
        # checkpointer says the run is currently at; a mismatch is a
        # typed conflict, not a silent overwrite.
        existing = await self._peek_state(run_id)
        if existing is not None:
            await self._guard_forward_phase(run_id, phase, existing)

        # For a new run the initial input_state is the caller's payload
        # (which may be empty for DISCOVER auto-scan). For a resume the
        # input_state is None and we let the checkpointer drive the
        # graph from where it left off.
        input_state = dict(payload or {})

        events = _McpEvents(run_id, self._event_sink)
        pause_seen: dict[str, Any] = {"value": None}

        async def input_handler(pause: HilPause) -> Any:
            # The adapter never prompts. For a *gated* phase we record
            # the pause and return None (which the runner treats as
            # "abort this stream"), then re-stream via lef_resume later.
            # For a non-gated phase there is no interrupt, so the
            # handler is never called.
            pause_seen["value"] = pause
            return None

        completed_state: Optional[dict] = None
        paused_payload: Optional[dict] = None

        async for chunk in run_workflow(
            self.graph,
            config={"configurable": {"thread_id": run_id}},
            input_state=input_state or None,
            input_handler=input_handler,
            events=events,
            auto_approve=self.auto_approve,
        ):
            completed_state = chunk

        if pause_seen["value"] is not None:
            # The run reached an HIL gate and we did NOT resume it in this
            # call — the client must call lef_resume(checkpoint_id, answers).
            pause = pause_seen["value"]
            state = pause.state or {}
            paused_payload = _extract_interrupt_payload(pause)
            status = "paused"
            merged = _merge_state(state, completed_state)
            return {
                "status": status,
                "checkpoint_id": run_id,
                "next_phase": merged.get("next_phase"),
                "artifacts": merged.get("artifacts", {}),
                "loop_counts": (merged.get("artifacts") or {}).get("loop_counts", {}),
                "verify_status": (merged.get("artifacts") or {}).get("verify_status"),
                "interrupt_payload": paused_payload,
                "error": merged.get("error"),
                "origin": "mcp",
                "run_id": run_id,
            }

        # Non-gated (or gated-but-resumed-via-runner) completion path.
        merged = _merge_state(completed_state, completed_state)
        return {
            "status": "completed",
            "checkpoint_id": run_id,
            "next_phase": merged.get("next_phase"),
            "artifacts": merged.get("artifacts", {}),
            "loop_counts": (merged.get("artifacts") or {}).get("loop_counts", {}),
            "verify_status": (merged.get("artifacts") or {}).get("verify_status"),
            "interrupt_payload": None,
            "error": merged.get("error"),
            "origin": "mcp",
            "run_id": run_id,
        }

    # ── tool 2: lef_resume ─────────────────────────────────────────

    async def lef_resume(
        self,
        checkpoint_id: str,
        answers: Optional[dict] = None,
    ) -> dict:
        """Re-attach to a paused run via ``Command(resume=...)``.

        The checkpointer must already hold a checkpoint for
        ``checkpoint_id``; otherwise this is a typed ``UnknownRunError``
        (Decision 3 — no sentinel string).
        """
        if not checkpoint_id:
            raise ValueError("checkpoint_id is required")

        existing = await self._peek_state(checkpoint_id)
        if existing is None:
            raise UnknownRunError(
                f"no saved checkpoint for run_id={checkpoint_id!r}"
            )

        events = _McpEvents(checkpoint_id, self._event_sink)
        pause_seen: dict[str, Any] = {"value": None}

        async def input_handler(pause: HilPause) -> Any:
            pause_seen["value"] = pause
            return None

        # Resume: feed the Command(resume=...) built from the answers.
        resume_data, update_data = _resume_payload_from_answers(
            checkpoint_id, answers or {}, self.auto_approve, existing
        )
        current_input = Command(resume=[resume_data], update=update_data)

        completed_state: Optional[dict] = None
        paused_payload: Optional[dict] = None

        async for chunk in run_workflow(
            self.graph,
            config={"configurable": {"thread_id": checkpoint_id}},
            input_state=current_input,
            input_handler=input_handler,
            events=events,
            auto_approve=self.auto_approve,
        ):
            completed_state = chunk

        if pause_seen["value"] is not None:
            pause = pause_seen["value"]
            state = pause.state or {}
            paused_payload = _extract_interrupt_payload(pause)
            merged = _merge_state(state, completed_state)
            return {
                "status": "paused",
                "checkpoint_id": checkpoint_id,
                "next_phase": merged.get("next_phase"),
                "artifacts": merged.get("artifacts", {}),
                "loop_counts": (merged.get("artifacts") or {}).get("loop_counts", {}),
                "verify_status": (merged.get("artifacts") or {}).get("verify_status"),
                "interrupt_payload": paused_payload,
                "error": merged.get("error"),
                "origin": "mcp",
                "run_id": checkpoint_id,
            }

        merged = _merge_state(completed_state, completed_state)
        return {
            "status": "completed",
            "checkpoint_id": checkpoint_id,
            "next_phase": merged.get("next_phase"),
            "artifacts": merged.get("artifacts", {}),
            "loop_counts": (merged.get("artifacts") or {}).get("loop_counts", {}),
            "verify_status": (merged.get("artifacts") or {}).get("verify_status"),
            "interrupt_payload": None,
            "error": merged.get("error"),
            "origin": "mcp",
            "run_id": checkpoint_id,
        }

    # ── internal helpers ───────────────────────────────────────────

    async def _peek_state(self, run_id: str) -> Optional[dict]:
        """Return the checkpointer's view of the run (None if no checkpoint)."""
        try:
            snapshot = await self.graph.aget_state(
                {"configurable": {"thread_id": run_id}}
            )
        except Exception:  # noqa: BLE001 — no checkpoint yet is the common case
            return None
        if snapshot is None:
            return None
        interrupts = list(snapshot.interrupts or ())
        # A fresh thread has no meaningful checkpoint: an empty snapshot
        # (no values, no pending nodes, no interrupts) means the run has
        # not started, so _peek_state must report "no checkpoint" and the
        # forward-phase guard must not fire.
        if not snapshot.values and not snapshot.next and not interrupts:
            return None
        return {
            "values": snapshot.values or {},
            "next": list(snapshot.next or ()),
            "interrupts": interrupts,
            "config": snapshot.config,
        }

    async def _guard_forward_phase(
        self, run_id: str, target_phase: str, existing: dict
    ) -> None:
        """A forward lef_run must target a phase the checkpointer agrees
        with. If the run has already advanced past the target phase, that
        is a typed conflict rather than a silent overwrite.

        Rules (kept deliberately narrow — phase routing itself is the
        graph's job, never the adapter's):
        - a run *paused* at an interrupt (``interrupts`` non-empty) may
          only be re-targeted at the paused node's own phase — resuming is
          lef_resume's job; a forward lef_run there is a conflict.
        - a *completed* run (no pending ``next`` nodes, no interrupts,
          last checkpoint reached END) may not be re-targeted at all.
        - a run mid-flight (pending ``next`` nodes, not paused) may be
          re-targeted freely at a non-gated phase — the checkpointer
          merges the new input_state into the persisted values.
        """
        target_lower = target_phase.lower()
        if target_lower in _NON_GATED_PHASES:
            return  # non-gated re-target is always safe to forward

        # Gated-phase re-target: only legal as the *initial* phase of a
        # fresh run (handled before _guard_forward_phase is reached, since
        # _peek_state returned None). For an existing checkpoint:
        if existing.get("interrupts"):
            raise RunConflictError(
                f"run {run_id!r} is paused at an HIL gate; resume it via "
                f"lef_resume(checkpoint_id, answers) instead of re-targeting"
            )
        if not existing.get("next"):
            raise RunConflictError(
                f"run {run_id!r} is complete; cannot target phase {target_phase!r}"
            )
        raise RunConflictError(
            f"run {run_id!r} already has a checkpoint; gated phase "
            f"{target_phase!r} cannot be re-targeted forward"
        )


def _extract_interrupt_payload(pause: HilPause) -> Optional[dict]:
    """Pull the interrupt payload out of a HilPause, if present.

    The runner stores interrupts as a list of ``__interrupt__`` entries
    (each with a ``.value``). We normalise to a dict so the MCP client
    gets a JSON-serialisable payload.
    """
    interrupts = pause.interrupts or []
    if not interrupts:
        return None
    first = interrupts[0]
    value = getattr(first, "value", first)
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        return {"type": value}
    return {"raw": str(value)}


def _resume_payload_from_answers(
    checkpoint_id: str,
    answers: dict,
    auto_approve: bool,
    existing: Optional[dict],
) -> tuple[dict, Optional[dict]]:
    """Build (resume_data, update_data) for a lef_resume call.

    Delegates to the shared ``build_resume_payload`` so DISCOVER /
    ARCH_REVIEW resume semantics match the CLI/Web-UI exactly. The
    caller's ``answers`` dict is forwarded as the user input; the
    runner's phase/hil_type are read from the existing checkpoint.
    """
    values = (existing or {}).get("values") or {}
    phase = values.get("phase") or values.get("next_phase") or ""
    # Best-effort hil_type from the checkpoint's pending interrupts.
    interrupts = (existing or {}).get("interrupts") or []
    hil_type: Optional[str] = None
    if interrupts:
        first = interrupts[0]
        v = getattr(first, "value", first)
        if isinstance(v, dict):
            hil_type = v.get("type")
    return build_resume_payload(
        phase=phase,
        hil_type=hil_type,
        user_input=answers,
        auto_approve=auto_approve,
        state=values,
    )


def _merge_state(
    checkpoint_state: Optional[dict], stream_state: Optional[dict]
) -> dict:
    """Merge the checkpointer's values with the last streamed chunk.

    The streamed chunk is the freshest view; the checkpoint is the
    durable floor. We prefer the stream, falling back to the
    checkpoint for any key the stream did not write.
    """
    out: dict[str, Any] = {}
    if checkpoint_state:
        out.update(checkpoint_state.get("values") or {})
    if stream_state:
        out.update({k: v for k, v in stream_state.items() if k != "__interrupt__"})
    return out
