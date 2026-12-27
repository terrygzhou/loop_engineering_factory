"""EYWA-409: security remediation — API token, project-name safety, git flags."""

import pytest
from fastapi.testclient import TestClient

import frontend.backend.app as app_module
from graph.nodes.discover import _safe_project_name
from tools.skill_manager import SkillUpdateError, _git_clone_or_pull


@pytest.fixture
def client(monkeypatch):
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


def test_token_unset_keeps_local_dev_behaviour(client, monkeypatch):
    monkeypatch.delenv("LOOP_API_TOKEN", raising=False)
    assert client.get("/api/skills").status_code == 200


def test_token_set_requires_header(client, monkeypatch):
    monkeypatch.setenv("LOOP_API_TOKEN", "s3cret")
    assert client.get("/api/skills").status_code == 401
    assert client.get("/api/skills", headers={"X-API-Token": "wrong"}).status_code == 401
    assert client.get("/api/skills", headers={"X-API-Token": "s3cret"}).status_code == 200


def test_cors_defaults_are_localhost_only(monkeypatch):
    monkeypatch.delenv("LOOP_CORS_ORIGINS", raising=False)
    origins = app_module._cors_origins()
    assert "http://127.0.0.1:4080" in origins
    assert "*" not in origins


def test_cors_env_override(monkeypatch):
    monkeypatch.setenv("LOOP_CORS_ORIGINS", "http://example.test:9000")
    assert app_module._cors_origins() == ["http://example.test:9000"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../evil", "-evil"),
        ("a/b", "a-b"),
        ("a\\b", "a-b"),
        ("..", "Untitled"),
        ("", "Untitled"),
        ("My Project", "My Project"),
        ("loop_test-1", "loop_test-1"),
    ],
)
def test_safe_project_name(raw, expected):
    assert _safe_project_name(raw) == expected


def test_git_clone_rejects_leading_dash_ref(tmp_path):
    with pytest.raises(SkillUpdateError):
        _git_clone_or_pull("https://example.test/x.git", "--upload-pack=evil", tmp_path / "d")


def test_git_clone_rejects_leading_dash_repo(tmp_path):
    with pytest.raises(SkillUpdateError):
        _git_clone_or_pull("-v", "main", tmp_path / "d")
