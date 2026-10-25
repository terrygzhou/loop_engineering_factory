# Tasks — arckit-soln-artefact-intake (EYW-703)

Branch: `dify-workflow-incorporation`. Issue: EYW-703.

Order: T0 (loader: type + extractor + validation + seed) → T1 (DISCOVER
carry-forward + advisory registration) → T2 (Phase-2 VERIFY advisory) →
T3 (tests + gate). Gate: AGENTS.md close-out command (`pytest tests/ -q`
with the 7 `to_thread`-hang files `--ignore`d and the 9 health socket
tests `--deselect`ed → 0 failures; `ruff check .` clean on modified
files).

## 0. T0 — SOLN loader intake

- [ ] 0.1 Add `"SOLN"` to `DISCOVER_TYPES` (L36) and `_TYPE_GLOBS`
      (L455) in `tools/arckit_loader.py`: glob
      `projects/*/ARC-*-SOLN-v*.md` + no-prefix fallback
      `ARC-*-SOLN-v*.md`.
- [ ] 0.2 Implement `_extract_soln(record) -> dict`: parse PlantUML
      fenced blocks (raw block text), Design Rationale bullets,
      Requirements Traceability table (rows: `id`, `requirement`,
      `design_element`, `diagram_or_section`, `status`),
      "Unmapped/open items" free-text line → `open_items` list,
      Overview constraints, External References.
- [ ] 0.3 Add `"SOLN": _extract_soln` to `_EXTRACTORS` (L1387).
- [ ] 0.4 Add `_validate_parsed` case for SOLN: valid iff
      `len(plantuml_blocks) >= 1` AND `len(traceability) >= 1`;
      otherwise record `.status = "malformed"` + `.error` set.
- [ ] 0.5 Seed `ArcKitContext.solution_design` (dict or None) in
      `load_arckit_artifacts` (L1649). No change to
      `VALUABLE_ARTIFACT_TYPES` (advisory-key-list only).
- [ ] 0.6 Confirm `_build_audit` does not list SOLN in
      `valuable_absent` (it won't — SOLN not in
      `VALUABLE_ARTIFACT_TYPES`; no code change needed, but add an
      assertion to the test suite).

## 1. T1 — DISCOVER carry-forward + advisory registration

- [ ] 1.1 In `graph/nodes/discover.py` auto-populate path (L401-441),
      carry forward `artifacts["arckit_solution_design"]`
      (JSON string of `ctx.solution_design`) when non-empty; key
      omitted when `ctx.solution_design is None`.
- [ ] 1.2 Add `"arckit_solution_design"` to
      `tools/arckit_context.py:ARCKIT_ADVISORY_KEYS` (L15), placed
      last (after `arckit_data_model`) so the existing six keys
      truncate first under the 4000-char cap.
- [ ] 1.3 In `graph/nodes/openhands_prompt.py`, add
      `("arckit_solution_design", "SOLUTION DESIGN")` to the BUILD
      advisory section list (L48-68 region); PlantUML blocks included
      verbatim in the section text.

## 2. T2 — Phase-2 VERIFY traceability advisory

- [ ] 2.1 In `graph/nodes/verify.py` / `verify_review.py`, when
      `artifacts["arckit_solution_design"]` is set, append an
      advisory block to the LLM-review prompt: union of
      (a) traceability rows with Status ≠ "Mapped" and
      (b) `open_items` from the "Unmapped/open items" line. Each
      item keyed to the requirement ID where available.
- [ ] 2.2 Confirm the advisory does NOT affect `verify_status`
      semantics (Decision 2 unchanged): `verify_status` is still
      driven by `test_errors` + acceptance tests only.

## 3. T3 — Tests

- [ ] 3.1 Add `tests/test_arckit_soln_intake.py`:
  - valid SOLN → `ctx.solution_design` populated; audit clean.
  - template placeholder (0 PlantUML blocks) → `malformed`;
    `ctx.solution_design is None`.
  - carry-forward: SOLN present → `artifacts["arckit_solution_design"]`
    set; SOLN absent → key not in `artifacts`.
  - BUILD prompt: SOLN set → "ARCKIT SOLUTION DESIGN" marker present
    with PlantUML verbatim; SOLN absent → "ARCKIT" marker absent
    (byte-identical baseline).
  - `valuable_absent` does not list SOLN on a REQ-only run.
  - VERIFY advisory: SOLN set + Status "Partial" row → advisory lists
    the requirement ID; SOLN absent → prompt byte-identical to
    pre-change baseline.
- [ ] 3.2 `ruff check .` clean on modified files.
- [ ] 3.3 `openspec validate 2026-10-25-arckit-soln-artefact-intake
      --strict` passes.

## Out of scope in this repo (tracked on EYW-703, not here)

- [ ] DIAG companion type ingestion (Phase 2 follow-on; same seam,
      one more glob + extractor).
- [ ] PlantUML → PNG rendering alongside `convert_diagrams.py`.
- [ ] SOLN → `diagram_pngs` integration.
