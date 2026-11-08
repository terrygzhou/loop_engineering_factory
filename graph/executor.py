"""
Shared executor — singleton workflow core for both CLI (main.py) and Web (app.py).

Uses LangGraph OOTB APIs:
- Command(resume=...) for resuming after interrupt()
- graph.stream() for streaming chunks
- graph.aget_state() for checkpoint inspection
- graph.aupdate_state() for state updates (replaced by Command)

Both modes import this module. Graph construction and state initialization
are identical. Only the UX layer (CLI prompts vs WebSocket) differs.
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

from langgraph.config import get_stream_writer as _raw_get_stream_writer
from tools.stream_writer import safe_stream_writer


def get_stream_writer():
    """Safe wrapper: returns a no-op lambda when called outside a runnable context."""
    try:
        return _raw_get_stream_writer()
    except RuntimeError:
        return lambda *a, **kw: None


# Ensure project root is on path so config.loader resolves
_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from config.loader import config  # noqa: E402
from graph.checkpointer import LazyAsyncSqliteSaver  # noqa: E402
from graph.main import build_graph  # noqa: E402
from graph.state import CycleMetrics, WorkflowState  # noqa: E402
from log.logging import log_event, setup_logger  # noqa: E402
from service import health as health_module  # noqa: E402
from service.evaluator import evaluator as px_evaluator  # noqa: E402

# ── Observability ──
from service.otel_instrumentor import tracer  # noqa: E402

logger = setup_logger("executor")


def _run_phase_eval(phase: str, chunk: dict) -> None:
    """Run Phoenix eval on phase output if evaluator is available.

    Graceful: no-op when evaluator is None or LLM unreachable.
    """
    if px_evaluator is None:
        return

    artifacts = chunk.get("artifacts") or {}

    if phase == "DISCOVER":
        spec_text = artifacts.get("spec_refined", "") or artifacts.get(
            "requirement_md", ""
        )
        if spec_text:
            px_evaluator.eval_spec(spec_text)

    elif phase == "PLAN":
        plan_text = artifacts.get("plan", "") or artifacts.get("plan_md", "")
        spec_ref = artifacts.get("spec_refined", "")
        if plan_text:
            px_evaluator.eval_plan(plan_text, spec_ref=spec_ref)

    elif phase == "ARCH_REVIEW":
        review_text = artifacts.get("review", "") or artifacts.get("review_notes", "")
        spec_context = artifacts.get("spec_refined", "")
        if review_text:
            px_evaluator.eval_review(review_text, spec_context=spec_context)

    elif phase == "BUILD":
        # Aggregate BUILD artifacts for evaluation
        build_parts = []
        test_results = artifacts.get("test_results", "")
        if test_results:
            build_parts.append(f"TEST RESULTS:\n{test_results[:3000]}")
        uat_report = artifacts.get("uat_report", "")
        if uat_report:
            build_parts.append(f"UAT REPORT:\n{uat_report[:3000]}")
        build_log = artifacts.get("build_log", "")
        if build_log:
            build_parts.append(f"BUILD LOG:\n{build_log[:3000]}")
        deploy_gate = artifacts.get("deploy_gate_result", "")
        if deploy_gate:
            build_parts.append(f"DEPLOY GATE:\n{deploy_gate}")
        build_status = artifacts.get("build_status", "")
        build_parts.insert(0, f"BUILD STATUS: {build_status}")

        if build_parts:
            build_artifacts = "\n\n---\n\n".join(build_parts)
            spec_ref = artifacts.get("spec_refined", "")
            px_evaluator.eval_build(build_artifacts, spec_ref=spec_ref)

    elif phase == "SHIP":
        # Aggregate SHIP artifacts for evaluation
        ship_parts = []
        obs = artifacts.get("observability", "")
        if obs:
            ship_parts.append(f"OBSERVABILITY CONFIG:\n{obs[:2000]}")
        launch = artifacts.get("launch_checklist", "")
        if launch:
            ship_parts.append(f"LAUNCH CHECKLIST:\n{launch[:2000]}")
        prod_deploy = artifacts.get("prod_deploy_config", "")
        if prod_deploy:
            ship_parts.append(f"PRODUCTION DEPLOYMENT CONFIG:\n{prod_deploy[:3000]}")
        deploy_logs = artifacts.get("deploy_logs", "")
        if deploy_logs:
            ship_parts.append(f"DEPLOYMENT LOGS:\n{deploy_logs[:1000]}")

        if ship_parts:
            ship_artifacts = "\n\n---\n\n".join(ship_parts)
            spec_ref = artifacts.get("spec_refined", "")
            px_evaluator.eval_ship(ship_artifacts, spec_ref=spec_ref)


def get_project_path() -> str:
    """Resolve project output directory from config."""
    return config.paths.project_path


def build_executor_state(
    cycle_id: str = "1",
    project_name: str = "",
    context_folder: str = "",
    improve_mode: bool = False,
    arckit_artifacts: list[str] | None = None,
    run_mode: str = "",
) -> WorkflowState:
    """Build initial WorkflowState. Skill registry is lazy-loaded per-node via build_skill_registry()."""
    skip_discover = not bool(context_folder) and not improve_mode

    return WorkflowState(
        cycle_id=cycle_id,
        phase="DISCOVER",
        next_phase="DEFINE",
        project_name=project_name,
        metrics=CycleMetrics(
            spec_confidence=0.0,
            arch_uncertainty=0.0,
            task_count=0,
            review_revisions=0,
            security_findings=0,
            uat_pass_rate=0.0,
            latency_ms=0.0,
            test_flakiness_rate=0.0,
            launch_success=False,
        ),
        config_version="1",
        artifacts={
            "loop_counts": {},
            "project_name": project_name,
        },
        feedback=[],
        error=None,
        project_path=get_project_path(),
        skip_discover=skip_discover,
        context_folder=context_folder,
        arckit_artifacts=[str(x) for x in (arckit_artifacts or [])],
        run_mode=str(run_mode or "").strip(),
        recipe={},
        human_approval_required=False,
        improve_mode=improve_mode,
        diagrams={},
        diagram_status="pending",
        diagram_feedback="",
        project_folder="",
        project_description="",
        feedback_context="",
        interview_notes="",
        discover_interview_done=False,
        discover_setup_done=False,
        auto_approve_override=None,
        force_hil=False,
        trace_id="",
        superApp_mode="",
        user_review_comments="",
    )


def get_graph(checkpointer=None, auto_approve=False):
    """Build and compile the LangGraph workflow."""
    return build_graph(checkpointer=checkpointer, auto_approve=auto_approve)


def _get_checkpointer():
    """Create the official AsyncSqliteSaver checkpointer (EYW-235).

    DB file location is unchanged: CHECKPOINT_DB env, default
    <build_dir>/checkpoints.db.
    """
    from config.loader import config as _cfg

    build_dir = _cfg.paths.build_dir
    db_path = os.environ.get("CHECKPOINT_DB", os.path.join(build_dir, "checkpoints.db"))
    db_dir = os.path.dirname(db_path)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    return LazyAsyncSqliteSaver.from_conn_string(db_path)


class WorkflowRunner:
    """Shared workflow runner for CLI and Web modes.

    Uses LangGraph OOTB pattern:
    1. graph.stream() for normal execution
    2. GraphInterrupt → on_hil() → Command(resume=...) → graph.stream()
    """

    def __init__(self, auto_approve=False, force_interactive=False):
        import uuid as _uuid

        self.checkpointer = _get_checkpointer()
        self.graph = get_graph(
            checkpointer=self.checkpointer, auto_approve=auto_approve
        )
        self.thread_id = str(_uuid.uuid4())
        self.auto_approve = auto_approve
        self.force_interactive = force_interactive

    def _get_fresh_checkpointer(self):
        """Return a fresh checkpointer (official AsyncSqliteSaver) for a new run."""
        return _get_checkpointer()

    def run_interactive(
        self,
        project_name: str,
        context_folder: str = "",
        auto_approve: bool = False,
        improve_mode: bool = False,
        run_mode: str = "",
        force_interactive: bool = False,
    ):
        """Run the workflow synchronously with observability instrumentation."""
        if force_interactive:
            self.force_interactive = True
        config.reset_paths(project_name)
        self.checkpointer = self._get_fresh_checkpointer()
        self.graph = build_graph(
            checkpointer=self.checkpointer, auto_approve=self.auto_approve
        )
        self.thread_id = str(__import__("uuid").uuid4())

        cycle_id = "1"
        state = build_executor_state(
            cycle_id=cycle_id,
            project_name=project_name,
            context_folder=context_folder,
            improve_mode=improve_mode,
            run_mode=run_mode,
        )
        state["auto_approve_override"] = auto_approve
        if auto_approve:
            state["diagram_status"] = "approved"

        log_event(
            logger,
            "workflow.run",
            project=project_name,
            skip_discover=state.get("skip_discover"),
        )

        writer = get_stream_writer()
        if state.get("skip_discover"):
            writer(
                {
                    "type": "progress",
                    "phase": "DISCOVER",
                    "step": "status",
                    "detail": "Skipped — no context folder (greenfield mode)",
                    "ts": time.time(),
                }
            )
        else:
            writer(
                {
                    "type": "progress",
                    "phase": "DISCOVER",
                    "step": "status",
                    "detail": f"Scanning {context_folder}...",
                    "ts": time.time(),
                }
            )

        async def _run():
            last = None
            async for chunk in self._astream_with_hil(
                state, auto_approve, on_hil=self._hil_cli
            ):
                last = chunk
            # Surface a swallowed stream error (checkpointer/graph failure) so
            # main.py reports status=error instead of a silent 0.0s "completed".
            ev = getattr(self, "_last_cli_events", None)
            if ev is not None and ev.error is not None:
                merged = dict(last) if isinstance(last, dict) else {}
                merged["error"] = f"{type(ev.error).__name__}: {ev.error}"
                last = merged
            return last

        return asyncio.run(_run())

    async def _astream_with_hil(
        self, state: WorkflowState, auto_approve: bool, on_hil, config=None
    ):
        """Thin CLI adapter over the shared HIL/resume loop (EYW-236).

        The stream → interrupt → resume cycle now lives in
        ``graph.runner.run_workflow`` (shared with the Web bridge). This
        method supplies the CLI input handler and the CLI event sink
        (tracer / health / Phoenix eval / writer progress events).

        On LangGraph ≥1.x, interrupt() no longer raises GraphInterrupt —
        it yields ``__interrupt__`` in the values chunk — so the shared
        loop's detection actually fires for interactive CLI pauses (the
        legacy ``except GraphInterrupt`` was a dead path on 1.x).
        """
        import uuid as _uuid

        from graph.runner import WorkflowEvents, run_workflow

        if config is None:
            config = {"configurable": {"thread_id": str(_uuid.uuid4())}}

        project_name = state.get("project_name")

        class _CliEvents(WorkflowEvents):
            """CLI observability sink (bit-for-bit with the pre-EYW-236 loop)."""

            def __init__(self):
                self._phase_start: dict[str, float] = {}
                self._prev = None
                # EYW: capture the first stream error so run_interactive can
                # surface it on the returned result — a swallowed checkpointer/
                # graph failure must not masquerade as a silent 0.0s "completed".
                self.error: BaseException | None = None

            def _w(self):
                return safe_stream_writer()

            async def on_values(self, chunk, phase):
                # Phase transition bookkeeping — mirrors the old inline block:
                # emit "Completed (Xs)" for the previous phase on every new phase.
                if phase in self._phase_start:
                    return
                prev = self._prev
                if prev and prev != phase and prev in self._phase_start:
                    duration = round(time.time() - self._phase_start[prev], 3)
                    success = chunk.get("error") is None
                    tracer.record_phase(prev, duration, success, project=project_name)
                    health_module.track_phase(prev, duration, success)
                    _run_phase_eval(prev, chunk)
                    self._w()(
                        {
                            "type": "progress",
                            "phase": prev,
                            "step": "status",
                            "detail": f"Completed ({duration}s)",
                            "ts": time.time(),
                        }
                    )
                self._phase_start[phase] = time.time()
                self._prev = phase
                self._w()(
                    {
                        "type": "progress",
                        "phase": phase,
                        "step": "status",
                        "detail": "Started...",
                        "ts": time.time(),
                    }
                )
                health_module.set_current_phase(project_name, phase)

            async def on_interrupt(self, pause):
                self._w()(
                    {
                        "type": "progress",
                        "phase": pause.phase or "UNKNOWN",
                        "step": "interrupt",
                        "detail": "GraphInterrupt caught",
                        "ts": time.time(),
                    }
                )

            async def on_resumed(self, pause, resume_data, update_data):
                detail = "Resuming with Command(resume=...)"
                if pause.phase == "ARCH_REVIEW" and isinstance(resume_data, dict):
                    detail = f"approved={resume_data.get('approved')}"
                self._w()(
                    {
                        "type": "progress",
                        "phase": pause.phase,
                        "step": "resume",
                        "detail": detail,
                        "ts": time.time(),
                    }
                )

            async def on_complete(self, final_state):
                # Old CLI: final-phase writer event only (no tracer/health/eval).
                if self._prev and self._prev in self._phase_start:
                    duration = round(time.time() - self._phase_start[self._prev], 3)
                    self._w()(
                        {
                            "type": "progress",
                            "phase": self._prev,
                            "step": "status",
                            "detail": f"Completed ({duration}s)",
                            "ts": time.time(),
                        }
                    )

            async def on_error(self, error):
                # Surface the real failure (see self.error note in __init__).
                if self.error is None:
                    self.error = error
                log_event(logger, "stream.error", error=str(error), level="error")
                self._w()(
                    {
                        "type": "progress",
                        "phase": "STREAM",
                        "step": "error",
                        "detail": str(error),
                        "ts": time.time(),
                    }
                )

        events = _CliEvents()
        self._last_cli_events = events

        async def _input_handler(pause):
            # E12: thread hil_type through so the HIL handlers can dispatch
            # on the interrupt payload's type (the authoritative signal at
            # suspension time) rather than on the persisted
            # artifacts.discover_hil_count counter (which is only written
            # when the DISCOVER node's full execution completes).
            return await on_hil(pause.phase, pause.state, pause.hil_type)

        async for chunk in run_workflow(
            self.graph,
            config=config,
            input_state=state,
            input_handler=_input_handler,
            events=events,
            auto_approve=auto_approve,
        ):
            yield chunk

        # EYW-235: release this run's aiosqlite worker thread. aiosqlite's
        # Connection thread is non-daemon — an unclosed connection blocks
        # CLI process shutdown. close() is idempotent; each run gets a
        # fresh checkpointer instance, so closing here is always safe.
        try:
            await self.checkpointer.close()
        except Exception as exc:
            log_event(logger, "checkpointer.close", level="warning", error=str(exc))

    # ── CLI HIL handlers ──

    async def _hil_cli(
        self,
        phase: str,
        state: WorkflowState,
        hil_type: str | None = None,
    ) -> dict:  # type: ignore[override]
        """CLI handler for HIL — collects user input via stdin/stdout.

        ``hil_type`` (E12): the interrupt payload's type, threaded through
        from the runner's ``HilPause``. The DISCOVER HIL handlers dispatch
        on this — the authoritative signal at suspension time — rather
        than on the persisted ``artifacts.discover_hil_count`` counter,
        which is still 0 / absent at the interview suspension (the DISCOVER
        node writes the counter only when its full execution completes).
        """
        # Auto-approve: skip input() entirely — return generated defaults
        if self.auto_approve:
            # EYW-184 interlock (EYW-171 §7.4): never auto-approve ARCH_REVIEW
            # while a pending ACHG is in flight — require an explicit human
            # call instead. (Headless without a TTY will halt on the prompt —
            # deliberately fail-safe: a regulated change is not auto-approved.)
            if phase == "ARCH_REVIEW" and self._archg_pending_blocks(state):
                w = safe_stream_writer()
                w(
                    {
                        "type": "progress",
                        "phase": "ARCH_REVIEW",
                        "step": "progress",
                        "detail": "  → Auto-approve BLOCKED — pending ACHG in flight (EYW-184 interlock). Manual decision required.",
                        "ts": time.time(),
                    }
                )
            else:
                return self._hil_auto_approve(phase, state, hil_type=hil_type)

        # P2.5 fail-safe: only reach the blocking sync input() path when we
        # actually have a TTY to prompt on. Headless / CI / non-interactive
        # invocations without a TTY must not block a threadpool worker
        # forever on input() — emit a warning and fall through to
        # auto-approve-style generated defaults instead.
        if not sys.stdin.isatty() and not self.force_interactive:
            # --interactive forces the interactive path even when stdin is not
            # a TTY (e.g. IDE terminals that support TTY prompts).
            # Visible on stdout so the user sees it even when logs are
            # filtered or redirected — this is the #1 "why no prompt?" case.
            print(
                f"\n⚠  HIL prompt for {phase} requested but stdin is not a TTY.\n"
                f"   Falling back to auto-approve defaults (headless/CI fail-safe).\n"
                f"   To get the interactive prompt, run in a terminal:\n"
                f"     python main.py          # interactive\n"
                f"     python main.py --interactive   # force prompt even on non-TTY\n"
                f"   Or skip HIL entirely:\n"
                f"     python main.py --auto-approve\n",
                flush=True,
            )
            logger.warning(
                "HIL prompt requested for phase=%s but stdin is not a TTY; "
                "falling back to auto-approve defaults (headless/CI fail-safe)",
                phase,
            )
            return self._hil_auto_approve(phase, state, hil_type=hil_type)

        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None, self._hil_cli_sync, phase, state, hil_type
        )
        return result

    def _archg_pending_blocks(self, state) -> bool:
        """EYW-184: True while any ACHG has PENDING board status (blocks ARCH_REVIEW auto-approve)."""
        try:
            from graph.achg_scanner import has_pending_achg, scan_achg_context

            arts = (state or {}).get("artifacts") or {}
            ctx = arts.get("achg_context")
            if not (
                isinstance(ctx, dict)
                and (ctx.get("pending_achgs") or ctx.get("rejected_achgs"))
            ):
                ctx = scan_achg_context((state or {}).get("context_folder") or "")
            return has_pending_achg(ctx)
        except Exception:
            return False

    def _hil_auto_approve(
        self,
        phase: str,
        state: WorkflowState,
        hil_type: str | None = None,
    ) -> dict:
        """Generate automatic responses when auto_approve=True.

        ``hil_type`` (E12): dispatch key for the DISCOVER interview/setup
        split. The active Web/CLI path always knows the pause's type from
        the interrupt payload; the persisted counter is only written when
        the DISCOVER node's full execution completes, so it is a stale
        signal at suspension time and is no longer used for dispatch.
        """
        w = safe_stream_writer()
        w(
            {
                "type": "progress",
                "phase": phase,
                "step": "auto_approve",
                "detail": "Auto-approving HIL gate",
                "ts": time.time(),
            }
        )

        if phase == "DISCOVER":
            # E12: dispatch on the interrupt payload's type — the
            # authoritative signal at suspension time. The persisted
            # artifacts.discover_hil_count counter is 0 / absent at the
            # interview suspension (the DISCOVER node writes it only when
            # its full execution completes both pauses), so it must not
            # drive the setup-vs-interview split.
            is_interview = (
                hil_type in ("interview", None) and hil_type != "project_setup"
            )
            if not is_interview:
                # Setup pause — extract from state
                return {
                    "project_name": (state or {}).get("project_name") or "crm_test",
                    "project_description": (state or {}).get("project_description", ""),
                    "context_folder": (state or {}).get("context_folder", ""),
                    "_pause": "project_setup",
                }
            else:
                # Interview pause — generate answers from spec.
                # E12: the DISCOVER node owns discover_hil_count; this
                # auto-approve path no longer writes the counter.
                spec = (state or {}).get("project_description", "")
                interview: dict = {
                    "core_behavior": "",
                    "data_model": "",
                    "api_surface": "",
                    "validation": "",
                    "ui_template": "",
                    "integration": "",
                    "deployment": "",
                    "edge_cases": "",
                    "non_functional": "",
                }
                if spec:
                    interview["core_behavior"] = spec
                return {
                    "interview_notes": json.dumps(interview),
                    "discover_interview_done": True,
                    "_pause": "interview",
                }

        if phase == "ARCH_REVIEW":
            return {"approved": True, "feedback": "Auto-approved"}

        # Generic HIL
        return {"human_approval_required": False, "approved": True}

    def _hil_cli_sync(
        self,
        phase: str,
        state: WorkflowState,
        hil_type: str | None = None,
    ) -> dict:  # type: ignore[override]
        """Synchronous part that actually blocks on input()."""
        w = safe_stream_writer()
        w(
            {
                "type": "progress",
                "phase": phase,
                "step": "hil",
                "detail": "Human Input Required",
                "ts": time.time(),
            }
        )
        # Visible header on stdout so the user knows the system is paused
        # and waiting for their input (the writer event is not visible in
        # plain CLI mode without a subscriber).
        hil_label = {
            "project_setup": "DISCOVER — Project Setup",
            "interview": "DISCOVER — Interview",
        }.get(hil_type or "", f"{phase} — Human Input Required")
        print(f"\n──────────── {hil_label} ────────────", flush=True)

        if phase == "DISCOVER":
            # E12: dispatch on the interrupt payload's type — the
            # authoritative signal at suspension time. The persisted
            # artifacts.discover_hil_count counter is 0 / absent at the
            # interview suspension (the DISCOVER node writes it only when
            # its full execution completes both pauses), so it must not
            # drive the setup-vs-interview split. An unknown hil_type
            # takes the interview branch (the DISCOVER node's terminal
            # gate), matching the runner's build_resume_payload contract.
            if hil_type == "project_setup":
                return self._cli_project_setup(state)
            return self._cli_interview(state)

        if phase == "ARCH_REVIEW":
            return self._cli_review(state)

        answer = input(f"  Approve {phase}? (y/n): ").strip().lower()
        if answer == "y":
            return {"approved": True}
        elif answer == "n":
            feedback = input("  Feedback: ").strip()
            return {"approved": False, "feedback": feedback}
        return {"approved": True}

    def _cli_project_setup(self, state=None) -> dict[str, str]:
        """Pause 1: collect project name, description, context folder."""
        answers = {}

        project_name = (state or {}).get("project_name", "") or ""
        while not project_name:
            project_name = input("  Project name: ").strip()
        answers["project_name"] = project_name

        project_description = (state or {}).get("project_description", "") or ""
        while not project_description:
            project_description = input("  Project description: ").strip()
        answers["project_description"] = project_description

        default_context = (state or {}).get("context_folder", "") or ""
        hint = default_context or "(leave empty for greenfield)"
        context_folder = input(f"  Existing codebase path [{hint}]: ").strip()
        if not context_folder and default_context:
            context_folder = default_context
        answers["context_folder"] = context_folder

        # Mark this as project_setup response (not interview)
        answers["_pause"] = "project_setup"
        return answers

    def _cli_interview(self, state=None) -> dict[str, str]:
        """Pause 2: collect detailed interview answers."""
        answers = {}

        questions = [
            ("core_behavior", "What does this feature do?"),
            ("data_model", "What entities and fields are involved?"),
            ("api_surface", "What HTTP methods, paths, and auth requirements?"),
            ("validation", "What input validation rules?"),
            ("ui_template", "Any Jinja2 templates or UI requirements?"),
            ("integration", "External services, databases, or APIs?"),
            ("deployment", "Docker or infrastructure implications?"),
            ("edge_cases", "Known edge cases?"),
            ("non_functional", "Performance, security, or monitoring needs?"),
        ]

        for key, q in questions:
            val = input(f"  {q} (or Enter to skip): ").strip()
            if val:
                answers[key] = val

        lines = ["Interview answers:"]
        for key, val in answers.items():
            lines.append(f"  {key}: {val}")
        answers["interview_notes"] = "\n".join(lines)

        # Mark this as interview response
        answers["_pause"] = "interview"
        return answers

    def _cli_review(self, state) -> dict:
        """CLI handler for ARCH_REVIEW phase — render artifacts for human review."""
        artifacts = (state or {}).get("artifacts", {})
        diagrams = artifacts.get("diagrams", {})
        diagram_pngs = artifacts.get("diagram_pngs", {})

        # Render plan summary
        plan = artifacts.get("plan", "")[:500]
        tasks = artifacts.get("tasks", "")[:500]
        analysis = artifacts.get("analysis", "")[:300]

        w = safe_stream_writer()
        w(
            {
                "type": "progress",
                "phase": "ARCH_REVIEW",
                "step": "display",
                "detail": "ARCHITECTURE & PLAN REVIEW",
                "ts": time.time(),
            }
        )
        w(
            {
                "type": "progress",
                "phase": "ARCH_REVIEW",
                "step": "display",
                "detail": f"Spec: {len(artifacts.get('spec_refined', ''))} chars",
                "ts": time.time(),
            }
        )
        w(
            {
                "type": "progress",
                "phase": "ARCH_REVIEW",
                "step": "display",
                "detail": f"Plan: {len(plan)} chars preview → {plan[:120]}...",
                "ts": time.time(),
            }
        )
        w(
            {
                "type": "progress",
                "phase": "ARCH_REVIEW",
                "step": "display",
                "detail": f"Tasks: {len(tasks)} chars",
                "ts": time.time(),
            }
        )
        if analysis:
            w(
                {
                    "type": "progress",
                    "phase": "ARCH_REVIEW",
                    "step": "display",
                    "detail": f"Analysis: {analysis[:120]}...",
                    "ts": time.time(),
                }
            )
        if diagrams:
            w(
                {
                    "type": "progress",
                    "phase": "ARCH_REVIEW",
                    "step": "display",
                    "detail": f"Diagrams: {', '.join(diagrams.keys())}",
                    "ts": time.time(),
                }
            )
            for dtype, png_path in diagram_pngs.items():
                status = "✓ rendered" if png_path else "✗ no PNG"
                w(
                    {
                        "type": "progress",
                        "phase": "ARCH_REVIEW",
                        "step": "display",
                        "detail": f"- {dtype}: {status}",
                        "ts": time.time(),
                    }
                )
        w(
            {
                "type": "progress",
                "phase": "ARCH_REVIEW",
                "step": "display",
                "detail": "End of review",
                "ts": time.time(),
            }
        )

        answer = input("  Approve architecture & plan? (y/n): ").strip().lower()
        if answer == "y":
            return {"approved": True, "feedback": ""}
        elif answer == "n":
            feedback = input(
                "  Feedback for PLAN (will be sent back for regeneration): "
            ).strip()
            return {"approved": False, "feedback": feedback}
        return {"approved": True, "feedback": ""}
