# arckit-soln-intake (delta)

## ADDED Requirements

### Requirement: SOLN doc-type is registered in the ArcKit loader
The loader (`tools/arckit_loader.py`) SHALL recognise doc-type `SOLN`
with glob `projects/*/ARC-*-SOLN-v*.md` (plus the no-prefix fallback
`ARC-*-SOLN-v*.md`) in `DISCOVER_TYPES` and `_TYPE_GLOBS`. An extractor
`_extract_soln` SHALL parse: PlantUML fenced blocks (raw block text),
Design Rationale bullets, Requirements Traceability table rows
(`id`, `requirement`, `design_element`, `diagram_or_section`, `status`),
the "Unmapped/open items" free-text line (open-items list), Overview
constraints, and External References. A `_validate_parsed` case for
SOLN SHALL mark a record malformed unless it carries ≥1 PlantUML block
AND ≥1 traceability row. On a valid record, `ArcKitContext` SHALL seed
`solution_design` with the extracted dict; on absent or malformed,
`solution_design` SHALL remain the default empty dict (the field type is
`dict[str, Any]`; empty dict is the absent sentinel — no `None`
sentinel, no key in `ArcKitContext`).

#### Scenario: Valid SOLN file
- **WHEN** a context folder holds a valid `ARC-000-SOLN-v1.md` with one
  or more PlantUML blocks and a Requirements Traceability table
- **THEN** the loader parses it, `_validate_parsed("SOLN", ...)` passes,
  and `ctx.solution_design` is a non-empty dict with `plantuml_blocks`
  and `traceability` populated.

#### Scenario: Template placeholder SOLN (no REQ)
- **WHEN** the SOLN file is a template placeholder with zero PlantUML
  blocks
- **THEN** `_validate_parsed` marks the record `malformed`;
  `ctx.solution_design` remains the default empty dict; the audit
  records the error.

### Requirement: DISCOVER carries SOLN forward as an artifact key
When `ctx.solution_design` is non-empty, DISCOVER SHALL write
`artifacts["arckit_solution_design"]` (JSON string). When
`ctx.solution_design` is the default empty dict, the key SHALL be
omitted (no sentinel).

#### Scenario: SOLN present
- **WHEN** DISCOVER auto-population runs and `ctx.solution_design` is
  non-empty
- **THEN** `artifacts["arckit_solution_design"]` is set and is
  deserialisable JSON containing the extracted SOLN fields.

#### Scenario: SOLN absent
- **WHEN** the context folder holds no valid SOLN file
- **THEN** `artifacts` does not contain the key `arckit_solution_design`.

### Requirement: SOLN advisory registration
`tools/arckit_context.py:ARCKIT_ADVISORY_KEYS` SHALL include
`arckit_solution_design`, placed last so the existing six keys
truncate first under the 4000-char cap.
`graph/nodes/openhands_prompt.py` SHALL add
`("arckit_solution_design", "SOLUTION DESIGN")` to the BUILD advisory
section list; PlantUML blocks SHALL be included verbatim in the section
text. PLAN (via `arckit_advisory_block`) and DEFINE (via
`_arckit_advisory_context`) SHALL receive the SOLN section automatically
from the `ARCKIT_ADVISORY_KEYS` registration.

#### Scenario: BUILD prompt with SOLN
- **WHEN** `artifacts["arckit_solution_design"]` is set
- **THEN** the BUILD prompt contains an `ARCKIT SOLUTION DESIGN`
  section with the PlantUML blocks verbatim.

#### Scenario: Byte-identical when SOLN absent
- **WHEN** no advisory ArcKit keys are set
- **THEN** the BUILD prompt contains no `ARCKIT` marker
  (existing baseline test contract holds).

### Requirement: SOLN is not in VALUABLE_ARTIFACT_TYPES
SOLN SHALL be registered in the advisory-key-list only. It SHALL NOT be
added to `VALUABLE_ARTIFACT_TYPES`; its absence SHALL NOT appear in
`discover_artifact_audit.valuable_absent`.

#### Scenario: REQ-only run
- **WHEN** a project has a valid REQ but no SOLN file
- **THEN** `valuable_absent` does not list SOLN.

### Requirement: VERIFY traceability advisory
When `artifacts["arckit_solution_design"]` is present, the VERIFY
LLM-review prompt SHALL carry an advisory listing the union of
(a) traceability rows whose Status ≠ "Mapped" and
(b) items from the free-text "Unmapped/open items" line. The advisory
SHALL NOT change `verify_status` semantics (Decision 2 unchanged).

#### Scenario: Unmapped rows surface in VERIFY
- **WHEN** the SOLN traceability table contains a row with Status
  "Partial"
- **THEN** the VERIFY LLM-review prompt includes that requirement ID
  in the advisory block.

#### Scenario: No SOLN → no advisory
- **WHEN** `artifacts["arckit_solution_design"]` is absent
- **THEN** the VERIFY prompt is byte-identical to the pre-change
  baseline.
