# engineering-conventions (delta)

## ADDED Requirements

### Requirement: A workflow run does not mutate the tracked config as a side-effect
Running the workflow SHALL NOT persist the per-run `project_name` into the
tracked `config/config.yaml` as an unrequested side-effect. The
`reset_paths`/`update_project_name` persist (`_save_yaml`) SHALL be in-memory
only by default, or gated behind an explicit opt-in env
(`LOF_PERSIST_PROJECT_NAME=1`), so the repo working tree is clean after a run
and a fresh run's test baseline is not dirtied by the previous run's project
name. This keeps "clean working tree before a run" achievable and aligns
with the no-in-place-mutation convention.

#### Scenario: A run completes and the repo stays clean
- **WHEN** a workflow run executes with a fresh `project_name` and the
  opt-in env is not set
- **THEN** `config/config.yaml` is not rewritten (no `project_name` diff) and
  `git status` shows no unstaged change to that file as a side-effect of the
  run.

#### Scenario: Explicit persist is opt-in
- **WHEN** `LOF_PERSIST_PROJECT_NAME=1` is set
- **THEN** the `project_name` is persisted to `config/config.yaml` (existing
  behavior) and the stdout confirmation is emitted.

### Requirement: LLM context helpers are None-tolerant
`estimate_tokens` and `prune_context` SHALL return a value for a `None`
input (0 tokens / skip) rather than raising, so a stray `None` context cannot
crash prompt assembly. This complements the per-node None-coercion in
`build-delegation`.

#### Scenario: None context is tolerated
- **WHEN** `prepare_context_for_llm` is called with a `None` value in its
  `contexts` dict
- **THEN** it does not raise `TypeError`/`AttributeError`; the value is
  treated as empty.
