"""R3: config-gated, auditable local BUILD fallback.

workflow.allow_local_build_fallback gates every gateway-failure fallback
to the local BUILD subgraph (which executes allowlisted build commands —
pip/npm/docker/... — inside the orchestrator container):

- flag true (default)  -> current behavior: a gateway failure falls back to
  the local subgraph, with a prominent warning that local commands execute.
- flag false           -> the local subgraph is NOT invoked and no subprocess
  runs; BUILD halts with a typed error (error + next_phase=None — the
  existing BUILD halt pattern, routes to ERROR via edges.route_phase) and an
  audit event records that the fallback was disabled by config.

The explicit build_mode="subgraph" HIL choice is deliberately NOT gated:
it is a human selection, not an automatic fallback.

Conventions follow tests/test_w2_wayforward.py: plain pytest + monkeypatch,
no LLM calls, no real HTTP, no real asyncio.
"""

import subprocess
from types import SimpleNamespace

import httpx
import pytest

from config.loader import config
from graph.nodes import openhands_build as ob


# ── Fakes ────────────────────────────────────────────────────────────


class _RecordingAudit:
    """Stands in for tools.audit_logger.AuditLog; captures node outputs."""

    def __init__(self):
        self.outputs: list[dict] = []

    def log_node_input(self, *a, **kw):
        pass

    def log_node_output(self, phase, outputs):
        self.outputs.append({"phase": phase, **outputs})

    def log_node_transition(self, *a, **kw):
        pass


class _UnreachableGateway:
    """httpx module stand-in: every request raises ConnectError."""

    ConnectError = httpx.ConnectError
    ConnectTimeout = httpx.ConnectTimeout
    HTTPError = httpx.HTTPError
    HTTPStatusError = httpx.HTTPStatusError
    RemoteProtocolError = httpx.RemoteProtocolError

    class Client:
        def __init__(self, *a, **kw):
            pass

        def get(self, *a, **kw):
            raise httpx.ConnectError("refused")

        def post(self, *a, **kw):
            raise httpx.ConnectError("refused")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False


def _gateway_up_then_delegation_down():
    """httpx stand-in: health check succeeds, delegation POST refuses."""

    class _Module:
        ConnectError = httpx.ConnectError
        ConnectTimeout = httpx.ConnectTimeout
        HTTPError = httpx.HTTPError
        HTTPStatusError = httpx.HTTPStatusError
        RemoteProtocolError = httpx.RemoteProtocolError

        class Client:
            def __init__(self, *a, **kw):
                pass

            def get(self, *a, **kw):
                return SimpleNamespace(status_code=200)

            def post(self, *a, **kw):
                raise httpx.ConnectError("refused")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

    return _Module


# ── Fixtures ─────────────────────────────────────────────────────────


@pytest.fixture
def audit(monkeypatch):
    rec = _RecordingAudit()
    monkeypatch.setattr(ob, "AuditLog", lambda *a, **kw: rec)
    return rec


@pytest.fixture
def local_subgraph_calls(monkeypatch):
    """Count invocations of the local BUILD subgraph fallback."""
    calls: list[dict] = []

    def _fake_local_subgraph(state):
        calls.append(state)
        return {
            "phase": "BUILD",
            "artifacts": {"build_status": "pass", "loop_counts": {"BUILD": 0}},
            "next_phase": "SEED_DATA",
            "superApp_mode": "agent",
        }

    monkeypatch.setattr(ob, "_run_local_subgraph", _fake_local_subgraph)
    return calls


@pytest.fixture
def gateway_down(monkeypatch):
    monkeypatch.setattr(ob, "httpx", _UnreachableGateway)


@pytest.fixture
def no_subprocess(monkeypatch):
    """Explode on any subprocess call — proves no local commands executed."""

    def exploding_run(*a, **kw):
        raise AssertionError(
            "subprocess.run must not be called when the fallback is disabled"
        )

    monkeypatch.setattr(subprocess, "run", exploding_run)


# ── Loader: flag absent / true / false ──────────────────────────────


def _fresh_config(tmp_path, yaml_text):
    """Evaluate config/loader.py against a crafted config.yaml.

    Execs the loader source with ``__file__`` pointing into a tmp dir so the
    module resolves its settings from the crafted ``config.yaml`` there —
    no module reload, no mutation of the source-tree config.
    """
    from pathlib import Path

    import config.loader as loader_mod

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "config.yaml").write_text(yaml_text)
    source = Path(loader_mod.__file__).read_text()
    ns = {
        "__file__": str(cfg_dir / "loader.py"),
        "__name__": "config.loader_under_test",
    }
    exec(compile(source, loader_mod.__file__, "exec"), ns)
    return ns["config"]


def test_loader_flag_absent_defaults_true(tmp_path):
    """A deployment whose config.yaml lacks the key keeps current behavior:
    the loader default for allow_local_build_fallback is True."""
    fresh = _fresh_config(tmp_path, "workflow:\n  auto_approve: false\n")
    assert fresh.workflow.allow_local_build_fallback is True


def test_loader_flag_false_parsed(tmp_path):
    """workflow.allow_local_build_fallback: false disables the fallback."""
    fresh = _fresh_config(
        tmp_path, "workflow:\n  allow_local_build_fallback: false\n"
    )
    assert fresh.workflow.allow_local_build_fallback is False


def test_shipped_config_allows_fallback():
    """config/config.yaml ships allow_local_build_fallback: true (default)."""
    assert config.workflow.allow_local_build_fallback is True


# ── Flag absent at the node level: current behavior ─────────────────


def test_flag_absent_keeps_current_behavior(
    monkeypatch, tmp_path, gateway_down, audit, local_subgraph_calls
):
    """A loader that never declares the key (getattr default True) keeps
    current behavior: the gateway-failure fallback still runs."""

    class _WorkflowWithoutFlag:
        pass

    fake_config = SimpleNamespace(
        workflow=_WorkflowWithoutFlag(),
        services=SimpleNamespace(
            openhands=SimpleNamespace(
                url="http://gateway:8000", secret_key="k", timeout=60
            )
        ),
    )
    monkeypatch.setattr(ob, "config", fake_config)

    state = {"project_path": str(tmp_path), "cycle_id": "1", "artifacts": {}}
    out = ob.openhands_build_wrapper(state)

    assert len(local_subgraph_calls) == 1  # fallback still invoked
    assert out["artifacts"]["build_status"] == "pass"
    assert out["next_phase"] == "SEED_DATA"
    assert not out.get("error")


# ── Flag true (default): fallback still invoked ─────────────────────


def test_flag_true_fallback_still_invoked(
    monkeypatch, tmp_path, gateway_down, audit, local_subgraph_calls
):
    monkeypatch.setattr(config.workflow, "allow_local_build_fallback", True)

    state = {"project_path": str(tmp_path), "cycle_id": "1", "artifacts": {}}
    out = ob.openhands_build_wrapper(state)

    assert len(local_subgraph_calls) == 1  # fallback still invoked
    assert out["artifacts"]["build_status"] == "pass"
    assert out["next_phase"] == "SEED_DATA"
    assert not out.get("error")
    # Prominent audit event: the fallback route is recorded.
    routes = [o.get("route") for o in audit.outputs]
    assert "local-subgraph-fallback" in routes


# ── Flag false: fallback blocked everywhere ─────────────────────────


def test_flag_false_blocks_fallback_on_health_check_failure(
    monkeypatch, tmp_path, gateway_down, audit, local_subgraph_calls, no_subprocess
):
    monkeypatch.setattr(config.workflow, "allow_local_build_fallback", False)

    state = {"project_path": str(tmp_path), "cycle_id": "1", "artifacts": {}}
    out = ob.openhands_build_wrapper(state)

    # Fallback NOT invoked; no_subprocess fixture proves no local commands.
    assert local_subgraph_calls == []
    # Typed halt per the existing BUILD halt pattern: error + next_phase=None.
    assert out["phase"] == "BUILD"
    assert out["error"]
    assert "allow_local_build_fallback" in out["error"]
    assert out["next_phase"] is None
    assert out["artifacts"]["build_status"] == "fail"
    # Audit event: the fallback was disabled by config.
    disabled = [
        o
        for o in audit.outputs
        if o.get("route") == "local-subgraph-fallback-disabled"
    ]
    assert disabled, f"no disabled-fallback audit event in {audit.outputs}"
    assert disabled[0]["status"] == "fail"
    assert disabled[0]["error"] == out["error"]


def test_flag_false_blocks_fallback_on_delegation_connection_error(
    monkeypatch, tmp_path, audit, local_subgraph_calls, no_subprocess
):
    """Health check passes but the delegation POST refuses -> gate blocks."""
    monkeypatch.setattr(ob, "httpx", _gateway_up_then_delegation_down())
    monkeypatch.setattr(ob, "_build_prompt", lambda state: "build it")
    monkeypatch.setattr(config.workflow, "allow_local_build_fallback", False)

    state = {"project_path": str(tmp_path), "cycle_id": "1", "artifacts": {}}
    out = ob.openhands_build_wrapper(state)

    assert local_subgraph_calls == []
    assert out["error"]
    assert out["next_phase"] is None
    assert out["artifacts"]["build_status"] == "fail"
    assert "local-subgraph-fallback-disabled" in [
        o.get("route") for o in audit.outputs
    ]


def test_flag_false_blocks_fallback_inside_delegate(monkeypatch, tmp_path, no_subprocess):
    """Conversation creation fails while the gate is disabled -> halt, no
    local subgraph, no subprocess (direct _delegate_to_openhands call)."""
    monkeypatch.setattr(ob, "_build_prompt", lambda state: "build it")
    monkeypatch.setattr(
        ob, "_create_conversation", lambda client, prompt, pp, key: None
    )

    calls: list = []
    monkeypatch.setattr(ob, "_run_local_subgraph", lambda s: calls.append(s))

    class FakeHttpxClient:
        def __enter__(self):
            return object()

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(ob.httpx, "Client", lambda **kw: FakeHttpxClient())
    monkeypatch.setattr(config.workflow, "allow_local_build_fallback", False)

    oh_cfg = SimpleNamespace(url="http://gateway:8000", secret_key="k", timeout=60)
    state = {"project_path": str(tmp_path), "artifacts": {}}
    out = ob._delegate_to_openhands(state, oh_cfg)

    assert calls == []  # fallback NOT invoked
    assert out["error"]
    assert "allow_local_build_fallback" in out["error"]
    assert out["next_phase"] is None


# ── Halt update routes the cycle to ERROR ───────────────────────────


def test_disabled_fallback_halt_routes_to_error():
    """The disabled-fallback halt update (error + next_phase=None) routes
    the cycle to ERROR via edges.route_phase — never SHIPs."""
    from graph.edges import route_phase
    from graph.state import CycleMetrics

    state = {
        "phase": "BUILD",
        "metrics": CycleMetrics(),
        "error": (
            "OpenHands gateway unavailable and the local BUILD fallback is "
            "disabled by config (workflow.allow_local_build_fallback=false)"
        ),
        "next_phase": None,
        "artifacts": {},
    }
    assert route_phase(state) == "ERROR"


# ── Explicit build_mode="subgraph" is NOT gated (human choice) ──────


def test_forced_subgraph_mode_not_gated(
    monkeypatch, tmp_path, audit, local_subgraph_calls
):
    """build_mode='subgraph' is a deliberate HIL choice, not an automatic
    fallback — the flag does not block it."""
    monkeypatch.setattr(config.workflow, "allow_local_build_fallback", False)

    state = {
        "project_path": str(tmp_path),
        "cycle_id": "1",
        "artifacts": {"build_mode": "subgraph"},
    }
    out = ob.openhands_build_wrapper(state)

    assert len(local_subgraph_calls) == 1
    assert out["artifacts"]["build_status"] == "pass"
