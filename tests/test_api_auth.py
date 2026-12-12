"""R1: opt-in bearer-token auth for the Web API (/api/* + /ws/progress).

LOOP_API_TOKEN unset → endpoints stay open (existing behavior, plus a
startup warning). Set → every /api/* route and the WebSocket require the
token (HTTP: ``Authorization: Bearer`` or ``X-API-Key`` header; WS: a
``?token=`` query param), else 401.

The dependency reads os.environ at request time, so monkeypatch.setenv is
sufficient — no dependency-state recreation needed.
"""

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse

import frontend.backend.app as app_module

TOKEN = "test-token-123"


@pytest.fixture
def client(monkeypatch):
    """TestClient with the skill listing stubbed (no filesystem touched)."""
    monkeypatch.setattr(
        "tools.skill_manager.list_skills",
        lambda: [
            {
                "name": "alpha",
                "version": "1.0.0",
                "path": "/x/skills/alpha/SKILL.md",
                "description": "alpha",
                "triggers": [],
                "category": "",
                "active_in_graph": True,
            }
        ],
    )
    return TestClient(app_module.app)


# ─── Token unset → open (existing behavior) ────────────────────────


def test_open_when_token_unset(client, monkeypatch):
    monkeypatch.delenv("LOOP_API_TOKEN", raising=False)
    assert client.get("/api/status").status_code == 200
    assert client.get("/api/skills").status_code == 200


def test_ws_open_when_token_unset(client, monkeypatch):
    monkeypatch.delenv("LOOP_API_TOKEN", raising=False)
    with client.websocket_connect("/ws/progress"):
        pass


# ─── Token set → enforcement ───────────────────────────────────────


def test_missing_token_gets_401(client, monkeypatch):
    monkeypatch.setenv("LOOP_API_TOKEN", TOKEN)
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/skills").status_code == 401
    assert client.post("/api/abort").status_code == 401


def test_invalid_token_gets_401(client, monkeypatch):
    monkeypatch.setenv("LOOP_API_TOKEN", TOKEN)
    r = client.get("/api/status", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401
    r = client.get("/api/skills", headers={"X-API-Key": "wrong"})
    assert r.status_code == 401
    # Malformed Authorization scheme is not accepted either.
    r = client.get("/api/status", headers={"Authorization": TOKEN})
    assert r.status_code == 401


def test_valid_bearer_token_gets_200(client, monkeypatch):
    monkeypatch.setenv("LOOP_API_TOKEN", TOKEN)
    r = client.get("/api/status", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200
    r = client.get("/api/skills", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200


def test_valid_x_api_key_gets_200(client, monkeypatch):
    monkeypatch.setenv("LOOP_API_TOKEN", TOKEN)
    r = client.get("/api/status", headers={"X-API-Key": TOKEN})
    assert r.status_code == 200
    r = client.get("/api/skills", headers={"X-API-Key": TOKEN})
    assert r.status_code == 200


def test_token_unset_again_reopens(client, monkeypatch):
    """Env is read per-request: unsetting the token restores open access."""
    monkeypatch.setenv("LOOP_API_TOKEN", TOKEN)
    assert client.get("/api/status").status_code == 401
    monkeypatch.delenv("LOOP_API_TOKEN")
    assert client.get("/api/status").status_code == 200


# ─── WebSocket enforcement ─────────────────────────────────────────


def test_ws_missing_token_denied_401(client, monkeypatch):
    monkeypatch.setenv("LOOP_API_TOKEN", TOKEN)
    with pytest.raises(WebSocketDenialResponse) as exc_info:
        with client.websocket_connect("/ws/progress"):
            pass
    assert exc_info.value.status_code == 401


def test_ws_wrong_query_token_denied_401(client, monkeypatch):
    monkeypatch.setenv("LOOP_API_TOKEN", TOKEN)
    with pytest.raises(WebSocketDenialResponse) as exc_info:
        with client.websocket_connect("/ws/progress?token=wrong"):
            pass
    assert exc_info.value.status_code == 401


def test_ws_valid_query_token_connects(client, monkeypatch):
    monkeypatch.setenv("LOOP_API_TOKEN", TOKEN)
    with client.websocket_connect(f"/ws/progress?token={TOKEN}"):
        pass
