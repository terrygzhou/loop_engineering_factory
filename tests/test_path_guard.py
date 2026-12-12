"""R4: path jail for context_folder / arckit_artifacts.

Covers tools/path_guard.py (containment, traversal, absolute-outside,
LOOP_CONTEXT_ROOTS extras, never-raise semantics) + the app-level
enforcement on POST /api/start + the DISCOVER-layer guard helper
(_jail_discover_paths degrades to empty and audits the rejection).

Test-session escape hatch: pytest's tmp_path lives under the system temp
dir, outside the repo root. Existing DISCOVER tests (test_discover_arckit,
test_discover_docs_prefill) drive discover_node with tmp_path context
folders and are outside this task's write scope; the guard honors
LOOP_CONTEXT_ROOTS (tools/path_guard.py), so the allowed roots are widened
once, here, at collection time (module-level code runs before any test).
Unit tests below isolate themselves via an autouse fixture that clears the
variable. NOTE: running a discover test file WITHOUT collecting this one
leaves the env unwidened — the repo gate command always includes this file.
"""

import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.path_guard import resolve_within_roots, validate_artifact_paths  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent

# ── Session-wide widening (see module docstring) ──
_TMP_ROOT = os.environ.get("LOOP_CONTEXT_ROOTS", "")
os.environ["LOOP_CONTEXT_ROOTS"] = os.pathsep.join(
    p for p in (_TMP_ROOT, tempfile.gettempdir()) if p
)


@pytest.fixture(autouse=True)
def _clean_roots(monkeypatch):
    """Unit tests start from the default roots (repo root only); the session
    widening is restored automatically after each test."""
    monkeypatch.delenv("LOOP_CONTEXT_ROOTS", raising=False)


# ─── resolve_within_roots: containment ─────────────────────────────────


def test_repo_root_itself_allowed():
    assert resolve_within_roots(str(REPO_ROOT)) == REPO_ROOT


def test_nested_paths_allowed():
    for rel in ("tools/path_guard.py", "graph/nodes/discover.py", "tests"):
        assert resolve_within_roots(str(REPO_ROOT / rel)) == (REPO_ROOT / rel).resolve()


def test_relative_path_resolved_against_cwd(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    assert resolve_within_roots("tools/path_guard.py") is not None


# ─── resolve_within_roots: violations (never raise) ────────────────────


def test_traversal_rejected(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    assert resolve_within_roots(str(REPO_ROOT / ".." / ".." / "etc" / "passwd")) is None
    assert resolve_within_roots("../../etc/passwd") is None  # cwd-relative traversal


def test_absolute_outside_rejected():
    assert resolve_within_roots("/etc/passwd") is None
    assert resolve_within_roots(str(Path.home())) is None


def test_empty_and_none_return_none_not_raise():
    assert resolve_within_roots("") is None
    assert resolve_within_roots(None) is None
    assert resolve_within_roots("   ") is None
    # Embedded null byte would raise ValueError inside Path.resolve — the
    # guard must swallow it (Decision 3: violations never raise).
    assert resolve_within_roots("bad\0path") is None


def test_expanduser_inside_root_allowed(monkeypatch):
    monkeypatch.setenv("HOME", str(REPO_ROOT / ".path_guard_home"))
    assert resolve_within_roots("~/context") is not None


def test_expanduser_outside_root_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert resolve_within_roots("~/secrets") is None


# ─── LOOP_CONTEXT_ROOTS extras ─────────────────────────────────────────


def test_loop_context_roots_extra_root_honored(monkeypatch, tmp_path):
    outside = tmp_path / "allowed-ctx"
    outside.mkdir()
    assert resolve_within_roots(str(outside)) is None  # default roots reject it
    monkeypatch.setenv("LOOP_CONTEXT_ROOTS", str(outside))
    assert resolve_within_roots(str(outside)) == outside.resolve()
    assert resolve_within_roots(str(outside / "docs" / "x.md")) is not None


def test_loop_context_roots_os_pathsep_multiple(monkeypatch, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    monkeypatch.setenv("LOOP_CONTEXT_ROOTS", os.pathsep.join([str(a), str(b)]))
    assert resolve_within_roots(str(a)) is not None
    assert resolve_within_roots(str(b)) is not None


def test_explicit_roots_parameter(monkeypatch, tmp_path):
    assert resolve_within_roots(str(tmp_path)) is None
    assert resolve_within_roots(str(tmp_path / "x"), roots=[str(tmp_path)]) is not None


# ─── validate_artifact_paths ───────────────────────────────────────────


def test_validate_splits_allowed_and_rejected():
    good = str(REPO_ROOT / "tools" / "path_guard.py")
    allowed, rejected = validate_artifact_paths(
        [good, "/etc/passwd", "", "  ", "../../etc/shadow"]
    )
    assert allowed == [good]
    assert rejected == ["/etc/passwd", "../../etc/shadow"]


def test_validate_empty_inputs_skipped():
    assert validate_artifact_paths([]) == ([], [])
    assert validate_artifact_paths(["", "  "]) == ([], [])


# ─── DISCOVER-layer guard helper (audit + graceful degrade) ────────────


def test_discover_jail_degrades_and_audits_rejections():
    from tools.audit_logger import AuditLog

    from graph.nodes.discover import _jail_discover_paths

    audit = AuditLog("test-jail", "test")
    folder, files = _jail_discover_paths(
        "/etc/passwd", ["/etc/evil.md", "", str(REPO_ROOT / "tools")], audit
    )
    assert folder == ""  # rejected → degrade to empty, never raise
    assert files == [str(REPO_ROOT / "tools")]  # in-root entry kept; empties skipped
    events = [e for e in audit.get_entries() if e["event"] == "path.rejected"]
    assert len(events) == 2
    assert events[0]["kind"] == "context_folder"
    assert events[0]["path"] == "/etc/passwd"
    assert events[1]["kind"] == "arckit_artifact"
    assert events[1]["path"] == "/etc/evil.md"


# ─── App-level: POST /api/start enforcement ────────────────────────────


@pytest.fixture
def client(monkeypatch):
    """TestClient with the workflow run stubbed (no workflow actually starts)."""
    import frontend.backend.app as app_module

    calls = []

    async def fake_run_real():
        calls.append(True)

    monkeypatch.delenv("LOOP_API_TOKEN", raising=False)
    monkeypatch.setattr(app_module.bridge, "run_real", fake_run_real)
    return TestClient(app_module.app), calls


def test_api_start_traversal_context_folder_rejected(client):
    client, calls = client
    r = client.post(
        "/api/start",
        json={"project_name": "x", "context_folder": str(REPO_ROOT.parent / "evil")},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "error"
    assert "context_folder" in body["message"]
    assert calls == []  # workflow never started


def test_api_start_absolute_outside_artifact_rejected(client):
    client, calls = client
    r = client.post(
        "/api/start",
        json={"project_name": "x", "arckit_artifacts": ["/etc/passwd"]},
    )
    body = r.json()
    assert body["status"] == "error"
    assert "arckit_artifacts" in body["message"]
    assert calls == []


def test_api_start_empty_context_folder_still_starts(client):
    """Empty = skip validation (current semantics preserved)."""
    client, _calls = client
    r = client.post("/api/start", json={"project_name": "x"})
    assert r.json()["status"] == "started"


def test_api_start_allowed_paths_start(client):
    client, _calls = client
    r = client.post(
        "/api/start",
        json={
            "project_name": "x",
            "context_folder": str(REPO_ROOT / "output"),
            "arckit_artifacts": [str(REPO_ROOT / "tools" / "path_guard.py")],
        },
    )
    assert r.json()["status"] == "started"
