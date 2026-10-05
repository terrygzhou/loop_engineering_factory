"""
BUILD subgraph LLM-`None` degradation (Decision 3, defect N1/N2)
================================================================

`invoke_skill` returns `None` on fatal LLM failure (Decision 3:
None-on-fatal, no sentinel strings). The local BUILD subgraph is NOT in the
"active-path nodes degrade on None" list, so when a BUILD LLM call fails
(e.g. the "Implement backlog item #N" call times out at 180 s), the raw
`None` result is concatenated into prompt strings / `.strip()` / `[:n]`
slices → `TypeError`/`AttributeError` that kills the whole run at
`phase: BUILD` (GloryEV live run, 2026-10-05).

These tests pin the contract: with BUILD LLM calls returning None,
`implement_node` and the seed/review sub-nodes complete without raising,
coerce the result to `""`, and record an entry in `state["errors"]`.
"""

from __future__ import annotations


import pytest


def _base_build_state(**overrides) -> dict:
    """Minimal BuildSubState dict for BUILD sub-node tests."""
    state = {
        "sub_phase": "IMPLEMENT",
        "project_path": "/tmp/test-build",
        "docker_proj": "/tmp/test-build",
        "spec_text": "spec text",
        "tasks_text": "tasks text",
        "skills": {},
        "backlog": [
            {"id": "B1", "description": "Implement feature", "status": "in-progress"}
        ],
        "backlog_idx": 0,
        "impl_plan": "",
        "current_code": "",
        "test_code": "",
        "test_result": "",
        "test_output": "",
        "retry_count": 0,
        "int_test_result": "",
        "int_test_output": "",
        "seed_result": "",
        "seed_output": "",
        "uat_result": "",
        "uat_output": "",
        "uat_pass_rate": 0.5,
        "all_generated_code": [],
        "errors": [],
        "build_status": "pending",
        "parent_artifacts": {},
        "superApp_mode": "agent",
        "superApp_agent_report": {},
        "security_review": "",
        "code_review": "",
    }
    state.update(overrides)
    return state


# ── N1 — implement_node degrades on LLM-None ────────────────────


def test_implement_node_survives_llm_none(monkeypatch):
    """Implementation + test-gen LLM calls returning None must not crash."""
    import graph.nodes.build_legacy_nodes as bln

    monkeypatch.setattr(bln, "safe_stream_writer", lambda: lambda x: None)

    state = _base_build_state(
        sub_phase="IMPLEMENT",
        backlog_idx=0,
        retry_count=0,
        skills={
            "incremental-implementation": {"content": "impl skill"},
            "test-driven-development": {"content": "tdd skill"},
        },
    )

    # Both the implement call AND the downstream test-gen call return None.
    monkeypatch.setattr(bln, "_invoke_skill", lambda *a, **k: None)

    # Must not raise; current_code/test_code coerce to "", not None.
    out = bln.implement_node(state)

    assert out["current_code"] == ""
    assert out["test_code"] == ""
    # all_generated_code must hold "", never None.
    assert out["all_generated_code"] == [""]
    # A degradation error was recorded (Decision 3: observable, not silent).
    assert any("No code generated" in e or "None" in e for e in out["errors"])


def test_implement_node_no_typeerror_when_prior_code_none(monkeypatch):
    """Regression: the test-gen call receives a str context, never None."""
    import graph.nodes.build_legacy_nodes as bln

    monkeypatch.setattr(bln, "safe_stream_writer", lambda: lambda x: None)

    state = _base_build_state(
        sub_phase="IMPLEMENT",
        backlog_idx=0,
        retry_count=0,
        skills={
            "incremental-implementation": {"content": "impl skill"},
            "test-driven-development": {"content": "tdd skill"},
        },
    )

    captured = {}

    def fake_invoke_skill(skill, task, context, llm=None):
        captured["context"] = context
        return None

    monkeypatch.setattr(bln, "_invoke_skill", fake_invoke_skill)

    # No TypeError must escape; the test-gen context must be "" (str), not None.
    out = bln.implement_node(state)
    assert captured["context"] == ""


# ── N2 — sibling sites (seed / review) degrade on None ─────────


def test_seed_node_survives_llm_none(monkeypatch):
    """seed_node with a fatal LLM call must not crash on None.strip()."""
    import graph.nodes.build_legacy_nodes as bln

    monkeypatch.setattr(bln, "safe_stream_writer", lambda: lambda x: None)

    state = _base_build_state(sub_phase="SEED", skills={})
    # Seed skill present but the LLM call returns None.
    state["skills"] = {"seed-data-generator": {"content": "seed skill"}}
    monkeypatch.setattr(bln, "_invoke_skill", lambda *a, **k: None)

    # Must not raise AttributeError on None.strip().
    out = bln.seed_node(state)
    assert isinstance(out.get("seed_result"), str)


def test_security_review_node_survives_llm_none(monkeypatch):
    """security_review with a fatal LLM call must not crash on None[:5000]."""
    import graph.nodes.build_legacy_nodes as bln

    monkeypatch.setattr(bln, "safe_stream_writer", lambda: lambda x: None)

    state = _base_build_state(
        sub_phase="DEPLOY_GATE",
        project_path="/tmp/test-build",
        skills={"security-and-hardening": {"content": "sec skill"}},
    )
    monkeypatch.setattr(bln, "_invoke_skill", lambda *a, **k: None)

    out = bln.security_review_node(state)
    assert out["security_review"] == ""


def test_code_review_node_survives_llm_none(monkeypatch):
    """code_review with a fatal LLM call must not crash on None[:n]."""
    import graph.nodes.build_legacy_nodes as bln

    monkeypatch.setattr(bln, "safe_stream_writer", lambda: lambda x: None)

    state = _base_build_state(
        sub_phase="DEPLOY_GATE",
        project_path="/tmp/test-build",
        skills={"pre-commit-review": {"content": "review skill"}},
    )
    monkeypatch.setattr(bln, "_invoke_skill", lambda *a, **k: None)

    out = bln.code_review_node(state)
    assert out["code_review"] == ""


# ── N2 — context_manager None-tolerance (defense-in-depth) ──────


def test_prepare_context_for_llm_none_tolerant():
    """A None value in the contexts dict must not crash prompt assembly."""
    from tools.context_manager import prepare_context_for_llm

    # estimate_tokens / prune_context must tolerate None without raising.
    out = prepare_context_for_llm({"a": "hello", "b": None}, max_tokens=4000)
    assert isinstance(out["context"], str)
    assert out["total_tokens"] >= 0


def test_estimate_tokens_none_returns_zero():
    from tools.context_manager import estimate_tokens

    assert estimate_tokens(None) == 0
