# Proposal — ArcKit Solution-Design (SOLN) Artefact Intake

Branch: `dify-workflow-incorporation`. Issue: EYW-703.

## Problem

The BUILD agent prompt is where spec quality lands. Today it carries six
advisory ARCKIT sections (product backlog, strategy waves, data model,
integration standards, security controls, NFR constraints) but **no
diagram or solution-design content from ArcKit** — only locally-generated
Mermaid `artifacts.diagrams`. The `arckit-solution-design` plugin (doc-type
`SOLN`, `ARC-{id}-SOLN-v*.md`) emits six PlantUML views (Use Case,
Sequence, Component, Deployment, Class, Object) plus Design Rationale,
Requirements Traceability (BR/FR/NFR/INT/DR → design element table),
Overview constraints, and External References. None of this reaches the
BUILD prompt.

SOLN is a *downstream* pre-digested summary — its generator declares REQ
mandatory as a prerequisite. It digests REQ/DATA/PRIN; it does not
introduce new source content. The intake gap: architect-approved component
boundaries, sequence views, and a traceability matrix never inform the
build.

## Solution

Register SOLN as an advisory doc-type in the LEF ArcKit ingestion seam,
mirroring the W3 `arckit-build-context` pattern (key omitted when absent,
never sentinels):

1. **Loader** (`tools/arckit_loader.py`): add `"SOLN"` to
   `DISCOVER_TYPES` / `_TYPE_GLOBS` (`projects/*/ARC-*-SOLN-v*.md` +
   fallback `ARC-*-SOLN-v*.md`); add `_extract_soln` (parse six PlantUML
   fenced blocks, Design Rationale bullets, Requirements Traceability
   table, Overview constraints); add `_validate_parsed` case (schema-valid
   iff ≥1 PlantUML block AND a traceability section present; otherwise
   audit `malformed`); seed `ArcKitContext.solution_design`.
2. **DISCOVER carry-forward** (`graph/nodes/discover.py`): when
   `ctx.solution_design` is non-empty, write
   `artifacts["arckit_solution_design"]` (JSON string), same pattern as
   `arckit_data_model`.
3. **Advisory registration** (two seams, both capped at
   `arckit_advisory_max_chars` = 4000):
   - `tools/arckit_context.py:ARCKIT_ADVISORY_KEYS` — add
     `arckit_solution_design` (reaches PLAN advisory block via
     `arckit_advisory_block` and DEFINE via
     `define_prompts._arckit_advisory_context`).
   - `graph/nodes/openhands_prompt.py` — add
     `("arckit_solution_design", "SOLUTION DESIGN")` to the BUILD section
     list; PlantUML blocks included verbatim in the section text.
4. **Phase-2 VERIFY advisory** (traceability-matrix key): when
   `artifacts["arckit_solution_design"]` is present, the VERIFY node
   appends an advisory block to the LLM review prompt listing
   requirements with Status ≠ "Mapped" and items from the free-text
   "Unmapped/open items" line. Both signal sources (per-row Status column
   AND the free-text line) must be checked; the union is the advisory
   content. MarsEV `ARC-000-SOLN-v2.0.md` is the reference example.

### Decision: SOLN NOT in `VALUABLE_ARTIFACT_TYPES`

SOLN is a *recommended* downstream artefact — REQ is a mandatory
prerequisite of the *generator command*, not of the project. A REQ-only
project may legitimately have no SOLN. An unconditional `valuable_absent`
entry would flag "valuable but absent" on every REQ-only run — advisory
noise. SOLN is therefore registered in the **advisory-key-list only**;
its absence is never surfaced as a missing build input. Alternative
considered: conditioning the `valuable_absent` entry on REQ presence in
the same project — rejected as complexity for a recommended artefact.

### Byte-identical guarantee

Non-ArcKit runs (no SOLN file) set none of the new keys, so all prompts
remain byte-identical to pre-change behaviour. When SOLN is absent from
the context folder, `arckit_solution_design` is simply not written, and
the BUILD/PLAN/DEFINE advisory sections omit it — the existing
"key omitted when absent" contract is preserved.

## Non-Goals

- SOLN PlantUML diagrams are **not** piped into LEF's Mermaid/PNG diagram
  pipeline (`plan_diagrams.py` / `diagram_pngs`). They remain advisory
  text in the prompt. Optional follow-up: a PlantUML render-to-PNG step
  alongside `convert_diagrams.py`.
- SOLN is a pre-digested summary (digests REQ/DATA/PRIN), not a new source
  of requirements. REQ remains the requirements source of truth.
- DIAG companion type ingestion — deferred to Phase 2 (follow-on ticket).
- No changes to `VALUABLE_ARTIFACT_TYPES` (advisory-key-list only, see
  decision above).
- No changes to SEED_DATA, VERIFY gate semantics (Decision 2), or the
  OpenHands gateway contract.

## Impact

| Area | Change |
|---|---|
| `tools/arckit_loader.py` | +1 type in `DISCOVER_TYPES` + `_TYPE_GLOBS`, +1 extractor in `_EXTRACTORS`, +1 `_validate_parsed` case, `ArcKitContext.solution_design` seed |
| `graph/nodes/discover.py` | +1 carry-forward line in the auto-populate path (L401-441) |
| `tools/arckit_context.py` | +1 key in `ARCKIT_ADVISORY_KEYS` |
| `graph/nodes/openhands_prompt.py` | +1 section tuple in the BUILD advisory section list |
| `graph/nodes/verify.py` / `graph/nodes/verify_review.py` | +1 advisory block in the LLM review prompt when SOLN traceability is present (Phase 2) |
| Tests | New test file `tests/test_arckit_soln_intake.py`: parse, validation, carry-forward, prompt byte-identity, VERIFY advisory |
| Config | No new config keys; uses existing `arckit_advisory_max_chars` (4000) cap |

## Success Criteria

- A context folder with a valid `ARC-000-SOLN-v1.md` → DISCOVER writes
  `artifacts["arckit_solution_design"]`; BUILD prompt contains a
  "SOLUTION DESIGN" advisory section with PlantUML blocks verbatim.
- Same folder without SOLN → prompts are byte-identical to pre-change
  baseline (existing test contract holds).
- SOLN with zero PlantUML blocks → audit records `malformed`; no
  carry-forward.
- VERIFY: when SOLN traceability table has Status ≠ Mapped rows, the LLM
  review prompt carries an advisory listing those requirement IDs.
- `openspec validate 2026-10-25-arckit-soln-artefact-intake --strict`
  passes.
