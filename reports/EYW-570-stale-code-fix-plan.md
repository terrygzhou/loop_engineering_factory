# EYW-570 — Stale code review & fix plan

Date: 2026-10-12 (AEST) · Author: agent session · Branch: `dify-workflow-incorporation`

## Scope
Code review of `loop_engineering_factory` source (excluding `tests/`, `dify/`,
`.venv/`, `output/`, `gloryev_build_source/`) to identify stale, dead, or
unused code. This review is a static analysis pass — no runtime testing was
performed in this step.

---

## Findings

### F1 — `build_legacy_nodes.py`: redundant local `subprocess` imports (lines 538, 671, 802)
The module already imports `subprocess` at line 16 (top-level). Three local
re-imports shadow it:
- line 538: `import subprocess as sp`
- line 671: `import subprocess as _sp`
- line 802: `import subprocess as _sp`

These are harmless (Python caches modules so the re-import is a no-op lookup),
but they are dead code that confuses readers into thinking the top-level import
is somehow scoped. **Fix:** remove the three local import statements; the
top-level `subprocess` is already in scope.

### F2 — `build_legacy_nodes.py`: unused `import ast` (line 13)
`ast` is imported at top-level but only used once at line 773
(`ast.parse(clean_script)`). This is a **valid use** — NOT stale.
~~Remove~~ → **No action needed.**

### F3 — `build_legacy_nodes.py`: unused `import json` (line 14)
`json` is imported at top-level and used at lines 757 and 1009/1034.
**No action needed.**

### F4 — `build_legacy_nodes.py`: unused `import re` (line 15)
`re` is used at lines 581–582 (`re.findall`). **No action needed.**

### F5 — `build_legacy_nodes.py`: unused `import time` (line 17)
`time.time()` is used extensively throughout the file. **No action needed.**

### F6 — `review.py`: unused re-export `scan_achg_context` (line 27)
`scan_achg_context` is imported with `# noqa: F401` as a re-export shim for
existing test monkeypatch targets. This is intentional and documented.
**No action needed.**

### F7 — `build_subgraph_legacy.py`: unused re-export shims (lines 47–62)
All the re-exported names from `build_legacy_nodes` and `build_legacy_superapp`
are marked `# noqa: F401` — they are intentional monkeypatch targets.
**No action needed.**

### F8 — `service/evaluator.py`: unused `phoenix.trace_eval` import (line 32)
The import `import phoenix.trace_eval as _px_eval  # type: ignore  # noqa: F401`
is a guarded, conditional import inside a `try/except` block. It is only
executed when Phoenix is actually installed. **No action needed.**

### F9 — `graph/nodes/openhands_build.py`: unused `import time` (line 15)
`time` is imported with a `# noqa: F401` comment explaining it is a
monkeypatch target for `ob.time.sleep` in tests. **No action needed.**

### F10 — `graph/nodes/build_helpers.py`: `parse_llm_output` called twice in `implement_node`
In `build_legacy_nodes.py` `implement_node` (around line 294), the code calls
`parse_llm_output(item_code)[0]` to check if any files were parsed, then again
on line 318 (in the `writer` call) to get the count. This is a **minor
efficiency issue**, not a bug — `parse_llm_output` is pure (no side effects).
However, calling it twice for the same input is wasteful. **Fix:** store the
result in a local variable.

### F11 — `build_helpers.py: docker_daemon_available()` — redundant `import os` and `import subprocess` inside the function
Lines 193–194 of `build_helpers.py` re-import `os` and `subprocess` inside
`docker_daemon_available()`. Both are already imported at module level (lines 6–7).
These are harmless but dead code. **Fix:** remove the two local import lines.

### F12 — `build_helpers.py: parse_tasks_to_backlog()` — `desc.strip()` called on already-stripped string
In `parse_tasks_to_backlog` (around line 295), the code does:
```python
desc = re.sub(r"^-\s*\[\s*\]\s*", "", stripped)
desc = re.sub(r"^\d+\.\s*", "", desc)
items.append({"id": task_num, "description": desc.strip(), ...})
```
`desc` was derived from `stripped` (already `.strip()`ed), and the `re.sub`
calls only remove leading whitespace. The final `desc.strip()` is a no-op
in most cases but not always (trailing spaces could remain from the
original line). This is **defensive, not stale** — keep it.

### F13 — `build_helpers.py: parse_tasks_to_backlog()` — new `spec_text` parameter: `ln[:100]` truncation
The new robustness fix (commit `9c7703d`) truncates each spec line to 100
chars. This is intentional and documented. **No action needed.**

### F14 — `discover_scan.py: _parse_pyproject_toml_fallback()` — `in_project` variable not used after assignment
In `_parse_pyproject_toml_fallback` (commit `05c0f89`), the variable `in_project`
is set but only used in one `if` check at the end of the loop. The logic is
correct but the variable name and flow are slightly confusing. Not stale.
**No action needed.**

### F15 — `discover_scan.py: _parse_pyproject_toml_fallback()` — multi-line array parsing edge case
The fallback parser handles single-line arrays (`[...]`) and multi-line
(`]` on its own line). It does NOT handle inline comments within the
array. This is a **known limitation**, not stale code. The real `toml`
package is preferred when available. **No action needed.**

### F16 — `openhands_merge.py: merge_openhands_result()` — `len(parsed.get("generated_code", []))` 
Commit `05c0f89` changed `parsed.get("generated_code")` to
`parsed.get("generated_code", [])` to avoid a `TypeError` when the key is
absent. This is a **correct fix**. **No action needed.**

### F17 — `runner.py: _parse_hil_resume()` — `build_mode` forwarding logic
Commit `05c0f89` added `build_mode` forwarding in the `ARCH_REVIEW` HIL
resume path. The logic is correct: it only forwards when the value is
`"openhands"` or `"subgraph"`. **No action needed.**

---

## Fixes to execute

| # | File | Change | Risk |
|---|------|--------|------|
| 1 | `graph/nodes/build_legacy_nodes.py` | Remove 3 redundant local `import subprocess` lines (538, 671, 802) | Low |
| 2 | `graph/nodes/build_helpers.py` | Remove redundant `import os` and `import subprocess` inside `docker_daemon_available()` | Low |
| 3 | `graph/nodes/build_legacy_nodes.py` | Cache `parse_llm_output(item_code)` result in `implement_node` to avoid double call | Low |

## Out of scope
- `noqa: F401` re-export shims (intentional, documented)
- `from __future__ import annotations` imports (valid forward-ref enabler)
- `phoenix.trace_eval` conditional import (guarded, correct)
- All `time`, `json`, `re`, `ast`, `Path`, `TypedDict` imports in
  `build_legacy_nodes.py` (all have valid uses)

## Acceptance
- [ ] `ruff check graph/nodes/build_legacy_nodes.py graph/nodes/build_helpers.py` clean
- [ ] `python3 -m pytest tests/test_build_subgraph_d1.py tests/test_build_subgraph_d2.py tests/test_build_subgraph_d3.py tests/test_build_subgraph_d5.py -q` green
- [ ] `python3 -m pytest tests/test_w2_wayforward.py -q` green
