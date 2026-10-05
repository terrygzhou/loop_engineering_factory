# Change: BUILD subgraph LLM-None degradation + side-effect cleanup

## Why

An interactive CLI test (GloryEV ArcKit project, `force_interactive=True`)
proved the HIL interrupt/resume path works, but the full pipeline then crashed
in the **local BUILD subgraph** with a hard `TypeError`. The root cause is a
Decision-3 violation: `invoke_skill()` returns `None` on LLM-fatal (documented
in `llm-invocation` spec), but the BUILD subgraph is NOT in the "active-path
nodes degrade on `None`" list, so it concatenates the `None` result into
prompt strings and crashes.

### Confirmed defects (with evidence)

- **N1 — LLM `None` → `TypeError` crash in BUILD subgraph (blocking).**
  Run log, BUILD retry (loop_counts.BUILD=1):
  ```
  llm.error: LLM call failed after 3 attempt(s): LLM invoke exceeded 180.0s
  stream.error: unsupported operand type(s) for +: 'NoneType' and 'str'
  error: TypeError: unsupported operand type(s) for +: 'NoneType' and 'str'
  ```
  `graph/nodes/build_legacy_nodes.py:285` does `item_code = result` where
  `result` is `None` (the "Implement backlog item #1" call timed out at 180 s →
  `invoke_skill` returned `None`). Then `:305`
  `test_code = _invoke_skill(tdd_skill["content"], tdd_task, item_code, llm=None)`
  passes that `None` as the `context` argument → `prepare_context_for_llm`
  (`tools/context_manager.py:114`) → `estimate_tokens(None)` →
  `prune_context` joins `None` into the context string → `None + "..."`
  → `TypeError`. The exception is caught by `runner.py`'s catch-all
  ("never crash the adapter") and surfaced as `result["error"]`, so the run
  ends `phase: BUILD, next: BUILD, verify_status: None` — BUILD never
  completes and the run never reaches SHIP.

- **N2 — sibling LLM-result sites in the same subgraph are None-unsafe (latent).**
  Same root cause, not yet triggered because the crash at N1 happens first:
  - `:725` `clean_script = seed_script.strip()` — `seed_script` is
    `invoke_skill`'s return (`:722`); a fatal seed call → `AttributeError`
    on `None.strip()`.
  - `:1083` `state["security_review"] = result[:5000]` — `result` from the
    security-audit call (`:1080`); `None[:5000]` → `TypeError`.
  - `:1130` `state["code_review"] = result[:max_review_chars]` — same for the
    pre-commit-review call (`:1126`).
  - `:289` `state["all_generated_code"] = ... + [result]` — appends `None`
    into the accumulation list, which later `"\n".join(...)` (`:233`) would
    crash on.
  - `:120` `plan = _invoke_skill(...)` is already guarded by `if plan:` →
    falls back to a string; this is the model the fix should extend to the
    others.

- **N3 — every run mutates `config/config.yaml` (side-effect, non-blocking).**
  `config/loader.py` `update_project_name`/`reset_paths` calls
  `_save_yaml(str(_config_path), _config)`, persisting
  `project_name: Probe → <current project>` into the **tracked**
  `config/config.yaml`. After a GloryEV run, `git status` is dirty on
  `config/config.yaml` even though no intentional config change was made. This
  pollutes the next run's test baseline and makes "clean working tree before
  a run" impossible. The mutation also prints
  `✓ config.yaml updated: project_name=...` to stdout mid-workflow.

### Not in scope for this change (documented, not defects)

- **Gateway unreachable → local subgraph fallback.** `openhands-server` only
  resolves inside Docker; on a host run the health check fails
  (`[Errno -2] Name or service not known`) and BUILD *correctly* falls back to
  the local LangGraph subgraph (Decision 1). The log line is informative; no
  code change needed — it's expected host-mode behavior.
- **E1/E2 environmental test flake** (sandbox `to_thread` hang + socket-bind
  block) — already CI-gated; no repo change.

## What changes

- **N1 (load-bearing fix):** coerce LLM-`None` to `""` in the BUILD subgraph
  before it is used as a string. The cleanest single-point fix is at
  `build_legacy_nodes.py` where each `invoke_skill` result is assigned:
  `item_code = result or ""`, `plan = ... or ""`, `test_code = ... or ""`,
  `seed_script = ... or ""`, `security_review`/`code_review` = `result or ""`.
  This matches the Decision-3 "None → coerce to ''" pattern already used by
  define/plan/ship/reflect/discover (`tests/test_llm_failure_robustness.py`).
  Add a `state["errors"]` entry + a warning event so the degradation is
  observable (Decision 3: no silent magic string; but `""` here is the
  documented coercion, not a sentinel).
- **N2:** the same coercion covers all four sibling sites above. Also make
  `estimate_tokens` / `prune_context` / `prepare_context_for_llm`
  None-tolerant as defense-in-depth: `estimate_tokens(None) → 0`
  (it already returns 0 on falsy, but `None` reaches the `re.findall`/`len`
  path before the guard on some branches) and `prune_context` should skip or
  coerce `None` context values instead of joining them.
- **N3 (side-effect cleanup):** do **not** persist the per-run `project_name`
  mutation to the tracked `config/config.yaml`. Options:
  (a) keep `reset_paths` as in-memory only (drop the `_save_yaml` call for
  `project_name`); or (b) gate the persist behind an explicit
  `LOF_PERSIST_PROJECT_NAME=1` env. Default = in-memory only, so a run never
  dirties the repo. **Auto-approve? No** — changes a documented behavior.

## Non-goals

- No change to `route_phase`, `_forward_paths`, the VERIFY gate (Decision 2),
  or the OpenHands API / `build_report.json` schema.
- No change to `invoke_skill`'s `None`-on-fatal contract (that is correct and
  is the whole point of Decision 3); the fix is on the *caller* side.
- No fix for E1/E2.

## Impact

- Code: `graph/nodes/build_legacy_nodes.py` (None-coercion at the 5 result
  sites), `tools/context_manager.py` (None-tolerance in
  `estimate_tokens`/`prune_context`), `config/loader.py` (N3 side-effect).
- Tests: new `tests/test_build_none_degradation.py` (LLM-fatal → BUILD
  completes without `TypeError`; each of N1/N2 sites degrades to `""` + a
  `state["errors"]` entry). Extend `tests/test_llm_failure_robustness.py`
  with a BUILD-subgraph case.
- Spec deltas: `build-delegation` (BUILD subgraph degrades on LLM-`None`
  without crashing), `engineering-conventions` (no tracked-config mutation as
  a side-effect of a run; `prepare_context_for_llm` is None-tolerant).

## Needs decision (backlog flags)

- **N3** — in-memory-only vs. env-gated persist. **Auto-approve? No.**
