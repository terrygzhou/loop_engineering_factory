"""Async invoke_skill wraps user context with prompt-injection delimiters.

Mirrors the sync-path behavior in tools/llm.py:invoke_skill: the compressed
context (or task fallback) is wrapped exactly once with
<<USER_INPUT_START>> / <<USER_INPUT_END>> by _sanitize_user_input.

Covers the inconsistency fixed by adding _sanitize_user_input to the async
path (invoke_skill_async), which is used by the parallel LLM calls in
DEFINE (graph/nodes/define.py) and PLAN (graph/nodes/plan.py).
"""

import asyncio

from tools.llm import (
    _USER_INPUT_MARKER_END,
    _USER_INPUT_MARKER_START,
    invoke_skill_async,
)


def _fake_llm():
    """Minimal llm stub: record the user prompt and echo a fixed response."""

    class _FakeResponse:
        def __init__(self, content):
            self.content = content

    class _FakeLLM:
        def __init__(self):
            self.user_prompt = None

        def invoke(self, messages):
            self.user_prompt = messages[-1].content
            return _FakeResponse("ok")

    return _FakeLLM()


def _run(coro):
    """Run the coroutine to completion (invoke_skill_async goes through
    asyncio.to_thread internally)."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def test_invoke_skill_async_wraps_compressed_context_exactly_once():
    llm = _fake_llm()
    out = _run(
        invoke_skill_async(
            "skill body",
            "my task",
            context="user supplied data",
            llm=llm,
        )
    )
    assert out == "ok"
    prompt = llm.user_prompt
    # Wrapped exactly once — no double-wrap
    assert prompt.count(_USER_INPUT_MARKER_START) == 1
    assert prompt.count(_USER_INPUT_MARKER_END) == 1
    assert prompt.startswith(_USER_INPUT_MARKER_START + "\n")
    assert prompt.endswith("\n" + _USER_INPUT_MARKER_END)
    assert "user supplied data" in prompt


def test_invoke_skill_async_wraps_task_fallback_exactly_once():
    llm = _fake_llm()
    out = _run(invoke_skill_async("skill body", "my task", llm=llm))
    assert out == "ok"
    prompt = llm.user_prompt
    assert prompt.count(_USER_INPUT_MARKER_START) == 1
    assert prompt.count(_USER_INPUT_MARKER_END) == 1
    assert prompt.startswith(_USER_INPUT_MARKER_START + "\n")
    assert "Task: my task" in prompt
    assert prompt.endswith("\n" + _USER_INPUT_MARKER_END)
