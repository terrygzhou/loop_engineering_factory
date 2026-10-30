"""
Tests for the configurable OpenHands step budget (_create_conversation).

The agent-server stops a conversation at `max_iterations`; the old hardcoded
50 cut BUILD off before build_report.json was written, so LF treated the run
as empty and fell back to the subgraph. The limit now comes from
config.services.openhands.max_iterations (env OH_MAX_ITERATIONS).

Conventions follow tests/test_openhands_poll_terminal.py: plain pytest +
monkeypatch, no network.
"""

from types import SimpleNamespace

from config.loader import config
from graph.nodes import openhands_client as oc


class FakeClient:
    """Records the JSON payload of .post() and returns a conversation id."""

    def __init__(self):
        self.payload = None

    def post(self, url, json=None, **kwargs):
        self.payload = json
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"id": "conv-x"},
        )


def test_max_iterations_defaults_to_config(monkeypatch):
    monkeypatch.setattr(config.services.openhands, "max_iterations", 150)
    client = FakeClient()
    assert oc._create_conversation(client, "prompt", "/w", "key") == "conv-x"
    assert client.payload["max_iterations"] == 150


def test_explicit_max_iterations_wins(monkeypatch):
    monkeypatch.setattr(config.services.openhands, "max_iterations", 150)
    client = FakeClient()
    oc._create_conversation(client, "prompt", "/w", "key", max_iterations=7)
    assert client.payload["max_iterations"] == 7
