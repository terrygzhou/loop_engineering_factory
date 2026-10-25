# Tasks — arckit-soln-artefact-intake (EYW-703)

Branch: `dify-workflow-incorporation`. Issue: EYW-703.

Order: T0 (loader: type + extractor + validation + seed) → T1 (DISCOVER
carry-forward + advisory registration) → T2 (Phase-2 VERIFY advisory) →
T3 (tests + gate). Gate: AGENTS.md close-out command (`pytest tests/ -q`
with the 7 `to_thread`-hang files `--ignore`d and the 9 health socket
tests `--deselect`ed → 0 failures; `ruff check .` clean on modified
files).

## 0. T0 — SOLN loader intake

- [x] 0.1 Add `"SOLN"` to `DISCOVER_TYPES` (L36) and `_TYPE_GLOBS`
      (L455) in `tools/arckit_loader.py`: glob
      `projects/*/ARC-*-SOLN-v*.md` + no-prefix fallback
      `ARC-*-SOLN-v*.md`.
- [x] 0.2 Implement `_extract_soln(record) -> dict`: parse PlantUML
      fenced blocks (raw block text), Design Rationale bullets,
      Requirements Traceability table (rows: `id`, `requirement`,
      `design_element`, `diagram_or_section`, `status`),
      "Unmapped/open items" free-text line → `open_items` list,
      Overview constraints, External References.
- [x] 0.3 Add `"SOLN": _extract_soln` to `_EXTRACTORS` (L1387).
- [x] 0.4 Add `_validate_parsed` case for SOLN: valid iff
      `len(plantuml_blocks) >= 1` AND `len(traceability) >= 1`;
      otherwise record `.status = "malformed"` + `.error` set.
- [x] 0.5 Seed `ArcKitContext.solution_design` (dict or None) in
      `load_arckit_artifacts` (L1649). No change to
      `VALUABLE_ARTIFACT_TYPES` (advisory-key-list only).
- [x] 0.6 Confirm `_build_audit` does not list SOLN in
      `valuable_absent` (it won't — SOLN not in
      `VALUABLE_ARTIFACT_TYPES`; no code change needed, but add an
      assertion to the test suite).

## 1. T1 — DISCOVER carry-forward + advisory registration

- [x] 1.1 In `graph/nodes/discover.py` auto-populate path (L401-441),
      carry forward `artifacts["arckit_solution_design"]`
      (JSON string of `ctx.solution_design`) when non-empty; key
      omitted when `ctx.solution_design is None`.
- [x] 1.2 Add `"arckit_solution_design"` to
      `tools/arckit_context.py:ARCKIT_ADVISORY_KEYS` (L15), placed
      last (after `arckit_data_model`) so the existing six keys
      truncate first under the 4000-char cap.
- [x] 1.3 In `graph/nodes/openhands_prompt.py`, add
      `("arckit_solution_design", "SOLUTION DESIGN")` to the BUILD
      advisory section list (L48-68 region); PlantUML blocks included
      verbatim in the section text.

## 2. T2 — Phase-2 VERIFY traceability advisory

- [x] 2.1 In `graph/nodes/verify.py` / `verify_review.py`, when
      `artifacts["arckit_solution_design"]` is set, append an
      advisory block to the LLM-review prompt: union of
      (a) traceability rows with Status ≠ "Mapped" and
      (b) `open_items` from the "Unmapped/open items" line. Each
      item keyed to the requirement ID where available.
- [x] 2.2 Confirm the advisory does NOT affect `verify_status`
      semantics (Decision 2 unchanged): `verify_status` is still
      driven by `test_errors` + acceptance tests only.

## 3. T3 — Tests

- [x] 3.1 Add `tests/test_arckit_build_context.py::TestSolnExtractor`:
  - valid SOLN → `ctx.solution_design` populated (2 PlantUML blocks,
    DR-1/DR-2 rationale, TR-1 traceability, PCI open item, 2 overview
    constraints, ext-1 reference).
  - SOLN absent (`PARTIAL_TREE`) → `ctx.solution_design == {}`;
    no SOLN record in `ctx.records`.
  - `open_items` is `list[str]` (comma-separated line split); open item
    asserted as whole-item string.
  - VERIFY advisory (`_soln_traceability_advisory`): fixture SOLN →
    lists TR-1/TR-2 (no Status column → unmapped) + 1 open item;
    all-Mapped + no open items → `""`; `Partial` status row → listed
    with its requirement ID.
  - Carry-forward + BUILD prompt: covered by `test_discover_arckit.py`
    and `test_w3_build_context.py` (key present → "ARCKIT SOLUTION
    DESIGN" marker; key absent → byte-identical baseline).
  - `valuable_absent` does not list SOLN on a REQ-only run: asserted in
    `TestSolnExtractor.test_soln_absent_leaves_unset` (SOLN not in
    `VALUABLE_ARTIFACT_TYPES`; no SOLN record when absent).
- [x] 3.2 `ruff check .` clean on modified files.
- [ ] 3.3 `openspec validate 2026-10-25-arckit-soln-artefact-intake
      --strict` passes.

## Out of scope in this repo (tracked on EYW-703, not here)

- [ ] DIAG companion type ingestion (Phase 2 follow-on; same seam,
      one more glob + extractor).
- [ ] PlantUML → PNG rendering alongside `convert_diagrams.py`.
- [ ] SOLN → `diagram_pngs` integration.
