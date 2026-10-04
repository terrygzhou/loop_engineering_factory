"""Tests for B1 bridge observability: stop reason + heartbeat implementation.

These tests inspect the bridge code path without running the real async
bridge lifecycle, because the sandbox environment has documented
`asyncio.to_thread`/socket/event-loop hangs that make broad async bridge
tests unreliable. The implementation checks remain focused on the B1
contract: stop_reason payload, heartbeat config, and heartbeat helper shape.
"""

from pathlib import Path

from frontend.backend.workflow_bridge import WorkflowBridge


def test_workflow_bridge_has_stop_reason_state(tmp_path):
    bridge = WorkflowBridge()
    assert bridge.stop_reason is None
    assert hasattr(bridge, "_heartbeat_task")
    assert hasattr(bridge, "_heartbeat_stop")


def test_stop_reason_payload_shape(tmp_path):
    bridge = WorkflowBridge()
    payload = bridge._set_stop_reason("user_abort", "test abort")
    assert payload["reason"] == "user_abort"
    assert payload["detail"] == "test abort"
    assert isinstance(payload["ts"], float)
    assert bridge.stop_reason is payload


def test_heartbeat_loop_uses_bounds_interval():
    src = Path("frontend/backend/workflow_bridge.py").read_text()
    assert "bounds.observability.heartbeat_interval_s" in src
    assert "heartbeat" in src
    assert "stop_reason" in src


def test_bounds_have_heartbeat_interval():
    from config.bounds_loader import bounds

    assert bounds.observability.heartbeat_interval_s == 1800


def test_heartbeat_disabled_returns_early(tmp_path):
    bridge = WorkflowBridge()
    bridge.status = "running"
    bridge.current_phase = "BUILD"
    bridge._last_phase = "BUILD"

    import asyncio

    async def run_disabled():
        # Use a local loop because WorkflowBridge may have created stop Event
        # outside a running loop in the sandbox.
        bridge._heartbeat_stop = asyncio.Event()
        await bridge._heartbeat_loop()

    import config.bounds_loader as bl

    original = bl.bounds.observability.heartbeat_interval_s
    bl.bounds.observability.heartbeat_interval_s = 0
    try:
        asyncio.run(run_disabled())
    finally:
        bl.bounds.observability.heartbeat_interval_s = original
    # disabled path returns early and does not mark stop event set
    assert bridge._heartbeat_stop.is_set() is False
