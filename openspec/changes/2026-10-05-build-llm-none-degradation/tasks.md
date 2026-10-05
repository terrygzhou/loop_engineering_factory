# Tasks — build-llm-none-degradation (backlog)

Order: N1 (the blocking crash, first) → N2 (same root, sibling sites +
defense-in-depth in context_manager) → N3 (side-effect cleanup, NEEDS
DECISION). Gate for the N1/N2 branch: AGENTS.md close-out command
(`pytest tests/ -q` with the 7 `to_thread`-hang files `--ignore`d and the 9
health socket tests `--deselect`ed → 0 failures; `ruff check .` clean on
modified files).

## 1. N1 — coerce LLM-`None` to `""` at the BUILD implement/test sites (blocking)

- [x] 1.1 Add `tests/test_build_none_degradation.py`:
      - monkeypatch `_invoke_skill`/the resolved `invoke_skill` to return
        `None` for the implement call; assert `implement_node` sets
        `state["current_code"] = ""`, appends an entry to `state["errors"]`,
        and returns without raising.
      - assert the downstream test-generation call receives `""` (not `None`)
        as the prior-code context and does not raise.
      - assert no `TypeError`/`AttributeError` escapes the node when the LLM
        call is fatal.
- [x] 1.2 In `graph/nodes/build_legacy_nodes.py:285` coerce
      `item_code = result or ""` (or `if result is None: item_code = ""`);
      add a `state["errors"].append(...)` + a `writer` warning event so the
      degradation is observable (Decision 3 — `""` is the documented coercion,
      not a sentinel string).
- [x] 1.3 Run `pytest tests/test_build_none_degradation.py -q`; commit.

## 2. N2 — remaining None-unsafe BUILD subgraph sites + defense-in-depth

- [x] 2.1 In `build_legacy_nodes.py`, coerce the remaining result sites to
      `""` before use:
        - `:289` `all_generated_code` append — append `item_code` (already
          `""` from N1), never a raw `None`.
        - `:305` `test_code = _invoke_skill(...)` → `test_code = ... or ""`.
        - `:722` seed `seed_script` → `seed_script = ... or ""` before
          `:725` `clean_script = seed_script.strip()`.
        - `:1080`/`:1126` security / code-review `result` → `result or ""`
          before `:1083` `result[:5000]` and `:1130` `result[:max_review_chars]`.
        - `:120` `plan` already falls back via `if plan:` — leave as-is
          (model for the others).
- [x] 2.2 In `tools/context_manager.py`, make `estimate_tokens`/`prune_context`
      None-tolerant: treat a `None` (or falsy) context value as `""` / skip
      it instead of joining it into the context string. Guard so a `None` in
      `contexts` cannot reach `len`/`re.findall`/`"\n".join`.
- [x] 2.3 Extend `tests/test_build_none_degradation.py` to cover each N2 site
      (seed `.strip()`, review `[:n]` slice, `all_generated_code` join,
      `prepare_context_for_llm` with a `None` value).
- [x] 2.4 Run `pytest tests/test_build_none_degradation.py
      tests/test_llm_failure_robustness.py -q`; commit.

## 3. N3 — stop persisting per-run `project_name` to tracked config (NEEDS DECISION — auto-approve: NO)

- [x] 3.0 DECISION (Terry): **option (b)** — gate persist behind
      `LOF_PERSIST_PROJECT_NAME=1` (default in-memory, opt-in persist).
- [x] 3.1 Implement the chosen option in `config/loader.py`.
- [x] 3.2 Add/adjust a test asserting a run does not dirty
      `config/config.yaml` (in-memory default) and that the opt-in env, when
      set, still persists. See `tests/test_config_loader.py`:
      `test_set_project_name_default_in_memory_only` +
      `test_set_project_name_opt_in_persists`.
- [ ] 3.3 Re-run the full interactive GloryEV test; assert `git status` is
      clean on `config/config.yaml` after the run (aside from intentional
      edits).

## Environmental — no repo change (documented, CI-gated)

- [ ] (E1/E2) None. The 7 `to_thread`-hang files + 9 `test_health` socket
      tests pass in normal CI; handled by the documented gate command.
- [ ] Gateway-unreachable local-subgraph fallback is expected host-mode
      behavior (Decision 1); no change.
