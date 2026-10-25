# Design — ArcKit SOLN artefact intake (EYW-703)

## Context

The LEF ArcKit ingestion seam (W3 `arckit-build-context` pattern) already
ingests 14 doc-types: Tier-1 ADMP/REQ/STKE/OAAL/PRIN, Tier-2
OAPR/OASTR/TRANS/BPCM/GAPA, advisory DATA/TECH/OASEC/OAA-ADM-lite. The
seam is deliberately small: add type code + glob + extractor + validation
case + `ArcKitContext` seed + DISCOVER carry-forward + advisory
registration. SOLN is the next type to register.

The `arckit-solution-design` plugin (`/home/terry/projects/arc-kit`)
emits `ARC-{id}-SOLN-v*.md` files: six PlantUML diagram views (Use Case,
Sequence, Component, Deployment, Class, Object — PlantUML only; Mermaid
explicitly rejected by the plugin), Overview (problem/scope/constraints),
Design Rationale (decisions + alternatives + ADR cross-refs),
Requirements Traceability (BR/FR/NFR/INT/DR → design element table),
Summary, and External References. REQ is a mandatory prerequisite of the
generator command, so SOLN is a downstream pre-digested summary that
already digests REQ/DATA/PRIN.

## Extractor shape

`_extract_soln(record) -> dict` parses the SOLN markdown:

| Field | Source | Shape |
|---|---|---|
| `plantuml_blocks` | all fenced ```` ```plantuml ```` blocks, in order | `list[str]` (raw block text incl. `@startuml`/`@enduml`) |
| `diagram_views` | first line of each block after `@startuml` (view label) | `list[str]` (up to 6: UseCase, Sequence, Component, Deployment, Class, Object) |
| `design_rationale` | bullets under "Design Rationale" heading | `list[str]` |
| `traceability` | table under "Requirements Traceability": columns `Requirement ID`, `Requirement`, `Design Element`, `Diagram / Section`, `Status` | `list[dict]` (keys: `id`, `requirement`, `design_element`, `diagram_or_section`, `status`) |
| `open_items` | free-text line under "Unmapped/open items" (one bullet or comma-separated list) | `list[str]` |
| `overview_constraints` | bullets under "Overview" / "Constraints" | `list[str]` |
| `external_references` | links under "External References" | `list[str]` |

All fields are optional in the parsed dict (empty list when the section
is absent); validation (below) decides whether the record is
schema-valid.

## Validation case

`_validate_parsed("SOLN", parsed, record, filename_doc_id)`:
- schema-valid iff `len(plantuml_blocks) >= 1` **AND**
  `len(traceability) >= 1` (traceability section present with ≥1 row).
- Otherwise → record `.status = "malformed"`, `.error` set,
  `ctx.solution_design` not seeded (same behaviour as other
  malformed-type records).
- No REQ-presence check: if the project lacks REQ, the SOLN file is
  likely a template placeholder → zero PlantUML blocks / zero trace
  rows → `malformed`. Correct behaviour, no extra guard needed.

## `ArcKitContext` seed

`solution_design: dict` (default `{}`) — the extracted parsed dict
(same JSON-string shape as `data_model`, `integration_standards`,
`security_controls`, `nfr_constraints` in `ArcKitContext`).
Remains the default empty dict when the type is absent or malformed
(no `None` sentinel; the absent case is an empty dict, not a key
omission — the field is always present on the dataclass).

## DISCOVER carry-forward

In `graph/nodes/discover.py` auto-populate path (L401-441 region):
when `ctx.solution_design` is non-empty, write
`artifacts["arckit_solution_design"] = json.dumps(ctx.solution_design)`.
Key omitted when `ctx.solution_design` is the default empty dict
(never a sentinel).

## Advisory registration (two seams)

### 1. `tools/arckit_context.py:ARCKIT_ADVISORY_KEYS`

Add `"arckit_solution_design"` to the tuple. This single addition
propagates to:
- `arckit_advisory_block(artifacts)` → PLAN advisory section.
- `define_prompts._arckit_advisory_context` → DEFINE spec +
  api-design parallel prompts.

Both are capped at `config/bounds.yaml:arckit_advisory_max_chars`
(4000). The SOLN section (PlantUML blocks verbatim + rationale +
traceability) can exceed the cap on a fully-populated SOLN; key
ordering in `ARCKIT_ADVISORY_KEYS` determines truncation priority —
place `arckit_solution_design` last so the existing six keys
(truncate first) preserve their content.

### 2. `graph/nodes/openhands_prompt.py` BUILD section list

Add `("arckit_solution_design", "SOLUTION DESIGN")` to the section
tuples that generate the `\nARCKIT SOLUTION DESIGN (advisory context -
conform where it does not contradict the spec)` block. PlantUML blocks
are included verbatim — OpenHands can render/inspect them; no
PlantUML-to-PNG conversion in this phase.

## Phase-2 VERIFY advisory

When `artifacts["arckit_solution_design"]` is present, the VERIFY node
(`graph/nodes/verify.py` / `verify_review.py`) appends an advisory block
to the LLM review prompt:

```
SOLN TRACEABILITY ADVISORY — requirements not fully mapped to design:
- <req id>: <status>  (per-row Status ≠ Mapped)
- <open item text>    (from "Unmapped/open items" free-text line)
```

Two signal sources, both required:
1. **Per-row `Status` column**: any row with Status ≠ "Mapped"
   (e.g. "Partial", "Open", empty).
2. **Free-text "Unmapped/open items" line**: items outside the table
   (no row at all); the extractor parses them into `open_items`.

Advisory output = union of both, keyed to the requirement ID where
available. MarsEV `projects/MarsEV/ARC-000-SOLN-v2.0.md`
(`Requirements Traceability` table ~line 252, ~40 rows, Status =
"Mapped") is the reference example.

The advisory is LLM-review-text only — it does not change
`verify_status` semantics (Decision 2 unchanged). It is advisory noise
for the LLM to consider, not a machine gate.

## Byte-identical guarantee

- No SOLN file → `ctx.solution_design` remains the default empty
  dict → `artifacts["arckit_solution_design"]` not written →
  advisory keys absent → all prompts byte-identical to pre-change
  baseline.
- Existing test contract (`openhands_prompt.py` L74 baseline test:
  "ARCKIT" marker absent when no advisory keys are set) holds.

## Risks & mitigations

| Risk | Mitigation |
|---|---|
| SOLN PlantUML blocks exceed the 4000-char advisory cap, truncating earlier keys | Key ordering: place `arckit_solution_design` last in `ARCKIT_ADVISORY_KEYS` so existing keys truncate first; SOLN section is truncated last |
| SOLN template placeholder (no REQ) passes as valid | Validation requires ≥1 PlantUML block AND ≥1 traceability row; template placeholders yield zero of both → `malformed`, no carry-forward |
| VERIFY advisory adds prompt size on every run | Advisory only emitted when `arckit_solution_design` is set; non-ArcKit runs unaffected |
| DIAG companion type not ingested | Deferred to Phase 2 follow-on; same seam, one more glob + extractor |

## Out of scope

- PlantUML → PNG rendering (follow-up alongside `convert_diagrams.py`).
- DIAG artefact ingestion (Phase 2).
- Any change to `VALUABLE_ARTIFACT_TYPES` (SOLN is advisory-key-list
  only; absence never flagged — see proposal decision).
- Changes to SEED_DATA, VERIFY gate semantics, or OpenHands gateway
  contract.
