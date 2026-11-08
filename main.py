"""
Loop Engineering CLI entry point.

Delegates to the shared executor so CLI and Web UI run identical workflow logic.
Usage:
    python main.py                      # interactive mode (asks for project name + spec)
    python main.py --project NAME       # auto-approve with given project name
    python main.py --project NAME --spec "text"  # with inline spec
    python main.py --project NAME --context /path  # scan existing codebase
"""

import argparse
import os
import sys
import time

from config.loader import config
from graph.executor import WorkflowRunner
from service.otel_instrumentor import tracer
from service.evaluator import init_evaluator
from service import health as health_module
from log.logging import setup_logger, log_event

# Set env before logger init
os.environ.setdefault("LOG_LEVEL", "INFO")
logger = setup_logger("main")


def parse_args():
    parser = argparse.ArgumentParser(description="Loop Engineering CLI")
    parser.add_argument("--project", type=str, default="", help="Project name")
    parser.add_argument("--spec", type=str, default="", help="Initial spec/idea text")
    parser.add_argument(
        "--context",
        type=str,
        default="",
        help="Path to existing codebase for discovery",
    )
    parser.add_argument(
        "--auto-approve", action="store_true", help="Skip all HIL gates"
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Force interactive HIL prompts even when stdin is not a TTY (IDE terminals, piped shells)",
    )
    parser.add_argument(
        "--improve",
        action="store_true",
        help="Improve a previously deployed product (read live.json, skip interview)",
    )
    parser.add_argument(
        "--mode",
        type=str,
        default="",
        help="Run mode / recipe to opt into (e.g. brownfield-migration); empty = greenfield default",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    # ── Start observability ──
    tracer.configure()
    init_evaluator(
        llm_base_url=config.services.llm.base_url,
        llm_model=config.services.llm.model,
        tracer_instance=tracer,
        api_key=config.services.llm.api_key,
    )
    try:
        health_module.start_health_server()
    except OSError as e:
        if e.errno == 98:  # Address already in use — entrypoint already started it
            logger.info("Health server already running (skipping)")
        elif e.errno == 1:  # EPERM — sandbox blocks socket bind; non-fatal
            logger.info(
                "Health server unavailable (socket blocked); continuing without it"
            )
        else:
            raise
    logger.info("CLI starting")

    # CLI arguments only — DISCOVER node collects all human input via GraphInterrupt.
    # Do NOT use input() before the workflow: it silently blocks on non-TTY and
    # bypasses the interview-me skill that the DISCOVER phase requires.
    name = args.project
    spec = args.spec
    context = args.context

    # If no --project given, pass empty string — DISCOVER will interrupt for human input
    if not name:
        logger.info(
            "No --project provided — DISCOVER will ask for project name via interview"
        )
        name = ""

    # Propagate --auto-approve to env (but DISCOVER ignores it — always HIL)
    if args.auto_approve:
        os.environ["AUTO_APPROVE"] = "true"

    # ── Trace workflow lifecycle ──
    tracer.start_workflow(project_name=name, spec_text=spec)
    health_module.track_workflow_start(name)
    start = time.time()

    log_event(
        logger,
        "workflow.started",
        project=name,
        spec=spec[:100],
        context=context or "",
        improve=args.improve,
    )
    mode = "IMPROVE" if args.improve else "NEW"
    print(f"\n=== Loop Engineering — {mode} [{name}] ===")

    runner = WorkflowRunner(
        auto_approve=args.auto_approve, force_interactive=args.interactive
    )
    result = runner.run_interactive(
        project_name=name,
        context_folder=context,
        auto_approve=args.auto_approve,
        improve_mode=args.improve,
        run_mode=args.mode,
        force_interactive=args.interactive,
    )

    duration = round(time.time() - start, 1)
    if result.get("error"):
        health_module.track_workflow_error(name)
    else:
        health_module.track_workflow_end(name, duration)

    print(f"\n=== Cycle {result.get('cycle_id', '?')} complete ({duration}s) ===")
    print(f"Phase: {result.get('phase')}")
    print(f"Project: {result.get('artifacts', {}).get('project_name', 'unknown')}")
    if result.get("error"):
        print(f"Error: {result['error']}")
    print(f"Feedback entries: {len(result.get('feedback', []))}")

    # ── Close trace ──
    status = "error" if result.get("error") else "completed"
    tracer.end_workflow(status=status, error=result.get("error"))
    log_event(
        logger, "workflow.finished", project=name, duration_s=duration, status=status
    )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n⚠ Interrupted by user")
        sys.exit(1)
    except Exception as e:
        logger.exception("Workflow failed")
        print(f"\n✗ Workflow failed: {e}")
        import traceback

        traceback.print_exc()
        sys.exit(2)
