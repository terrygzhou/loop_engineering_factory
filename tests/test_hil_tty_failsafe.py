"""P2.5 TTY fail-safe in WorkflowRunner._hil_cli (graph/executor.py, ~L485).

When auto_approve is off and ``sys.stdin.isatty()`` is False, ``_hil_cli``
must not block a threadpool worker forever on ``input()``: it logs a
warning and falls through to the auto-approve-style generated defaults
(``_hil_auto_approve``) instead of routing through
``loop.run_in_executor(None, self._hil_cli_sync, ...)``.

When a TTY *is* present, the fail-safe must NOT trigger: ``_hil_cli_sync``
is invoked via ``run_in_executor``.
"""
import asyncio
from unittest.mock import patch

import graph.executor as ex


def _make_runner() -> ex.WorkflowRunner:
    """WorkflowRunner without going through __init__ (no graph/checkpointer)."""
    runner = ex.WorkflowRunner.__new__(ex.WorkflowRunner)
    runner.auto_approve = False
    # _hil_cli consults force_interactive before the TTY fail-safe — the
    # constructor normally sets it; stub it for the __new__ path.
    runner.force_interactive = False
    return runner


def test_hil_cli_no_tty_falls_back_to_auto_approve():
    """auto_approve=False + stdin not a TTY → _hil_cli returns
    _hil_auto_approve's result (headless/CI fail-safe), not the CLI-input path."""
    runner = _make_runner()
    state = {"phase": "VERIFY", "artifacts": {}}

    async def main():
        return await runner._hil_cli("VERIFY", state, hil_type=None)

    with patch.object(ex.sys.stdin, "isatty", return_value=False):
        result = asyncio.run(main())

    expected = runner._hil_auto_approve("VERIFY", state, hil_type=None)
    assert result == expected
    assert result == {"human_approval_required": False, "approved": True}


def test_hil_cli_with_tty_routes_to_cli_sync():
    """auto_approve=False + stdin IS a TTY → the fail-safe branch is skipped
    and _hil_cli_sync is dispatched via run_in_executor."""
    runner = _make_runner()
    state = {"phase": "VERIFY", "artifacts": {}}
    sentinel = {"approved": True, "_via": "cli_sync"}

    async def main():
        with patch.object(
            runner, "_hil_cli_sync", return_value=sentinel
        ) as sync_spy:
            result = await runner._hil_cli("VERIFY", state, hil_type=None)
        assert sync_spy.called
        assert result is sentinel
        return result

    with patch.object(ex.sys.stdin, "isatty", return_value=True):
        result = asyncio.run(main())

    assert result is sentinel
