# HANDOFF — SOLN intake: full wiring verified + open_items type fix

## Context
Branch `dify-workflow-incorporation`. Issue EYW-703: ArcKit SOLN artefact
intake. All T0/T1/T2 code was already in place (prior session); this span
verified the wiring end-to-end, fixed one spec/impl mismatch, and closed out
the test gate.

## Done (this session)
- Verified SOLN wiring: loader (extractor, validation, W3 handoff) →
  `ArcKitContext.solution_design` → DISCOVER carry-forward → BUILD prompt
  → VERIFY advisory.
- **Fixed `open_items` type mismatch** (design.md spec says `list[str]`,
  loader returned a single string → `_soln_traceability_advisory`
  character-by-character iteration bug):
  - `tools/arckit_loader.py` `_open_items()` now returns `list[str]`
    (comma-split).
  - `tests/test_arckit_build_context.py` assertion updated to whole-item.
- Added 3 VERIFY-advisory tests to `TestSolnExtractor`
  (unmapped + open-items listing, all-mapped → empty, Partial row → ID).
- Ticked T0/T1/T2/T3.1/T3.2 in
  `openspec/changes/2026-10-25-arckit-soln-artefact-intake/tasks.md`.
  T3.3 (`openspec validate --strict`) still unchecked: CLI unavailable.

## Test gate
- `pytest tests/test_arckit_build_context.py -q` → **20 passed**.
- `pytest tests/ -q` (with sandbox ignores/deselects) → **716 passed**.
  2 sandbox-environment failures (`/app/build` read-only fs, HIL runner)
  are unrelated to SOLN; they pass in normal CI.
- `ruff check` on modified files → clean.

## Pushed
All SOLN work committed + pushed to `origin/dify-workflow-incorporation`:
- `3ba9391` feat: SOLN intake T0–T2 (loader, carry-forward, BUILD, VERIFY)
- `9796e52` docs: tick T0–T3.2 in tasks.md
- `95be5cb` fix: spec/design absent-case contract (`dict` default, not `None`)

## Remaining (T3.3)
- `openspec validate 2026-10-25-arckit-soln-artefact-intake --strict`
  — CLI unavailable in agent env; run in CI or locally.
