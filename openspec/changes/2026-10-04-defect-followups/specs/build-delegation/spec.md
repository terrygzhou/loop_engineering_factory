# build-delegation (delta)

## MODIFIED Requirements

### Requirement: LLM file-block parsing is path-safe
`parse_llm_output` SHALL sanitize every LLM-captured file path before it is
written to disk. A captured path is safe only if it is a non-absolute,
non-`~`, non-drive-anchored relative path with no control characters
(`\0`, `\n`, `\r`, `\t`, `\`), no `..` component, no per-component length
> 150 chars, and no fence artifacts (`===`, backtick). Any path that fails
this check SHALL be dropped (logged, not written) so a malformed LLM output
(e.g. the model echoing the `=== FILE: ... ===` instruction) can never reach
`os.makedirs`/`open` and trigger `[Errno 36] File name too long` or an
unpredictable on-disk path.

#### Scenario: Malformed echoed marker is dropped
- **WHEN** the LLM echoes the instruction text so the captured "path" contains
  newlines / backticks / `===` / a 200+ char component
- **THEN** `parse_llm_output` drops that block (no file appended) and records
  a parse-info marker
- **AND** no `os.makedirs`/`open` is attempted for it

#### Scenario: A valid relative path is kept
- **WHEN** the LLM emits `=== FILE: app/services/foo.py ===` with a fenced body
- **THEN** `("app/services/foo.py", <body>)` is appended to `files`

## ADDED Requirements

### Requirement: Write path rejects unsafe captured paths
`write_files_to_project` SHALL, in addition to the existing `realpath`
prefix escape-check, reject any path that fails the `_is_safe_relative_path`
check and record the rejection (instead of silently `continue`ing) so the
call site can surface it in `state["errors"]`. This is defense-in-depth for
the parse layer.

#### Scenario: Unsafe path rejected at write
- **WHEN** a path containing `..`, a control char, or a >150-char component
  reaches `write_files_to_project`
- **THEN** it is not written and the rejection is reported to the caller

### Requirement: BUILD prompt uses template file placeholders
The `implement_node` / test-generation prompts SHALL use angle-bracket
template placeholders (`<relative/path/to/file.py>`) instead of literal
`path/to/file.py` / `tests/test_XXX.py`, plus an explicit instruction to
output ONLY the file/command blocks without repeating or explaining the
instructions. This reduces the frequency of the echo that trips the parse
layer.

#### Scenario: Prompt placeholders are templates
- **WHEN** the BUILD implement prompt is rendered
- **THEN** it contains `<relative/path/to/file.py>`-style placeholders and the
  "output only the blocks" instruction, not a literal `path/to/file.py`
