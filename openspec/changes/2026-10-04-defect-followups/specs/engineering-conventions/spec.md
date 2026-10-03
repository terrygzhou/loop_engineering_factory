# engineering-conventions (delta)

## MODIFIED Requirements

### Requirement: LLM-captured paths are sanitized before write
No LLM-captured path string SHALL reach the filesystem unvalidated. The
single source of truth is `graph/nodes/build_helpers.py:_is_safe_relative_path`.
Both the parse layer (`parse_llm_output`) and the write layer
(`write_files_to_project`) SHALL use it. This is the codebase's standing rule
that LLM free-text is untrusted input: no LLM output is written to disk
without a path-safety check.

#### Scenario: Single validator, two call sites
- **WHEN** a captured path is produced by `parse_llm_output`
- **THEN** it is validated by `_is_safe_relative_path` before being returned
- **AND** `write_files_to_project` re-validates before writing (defense in
  depth)
