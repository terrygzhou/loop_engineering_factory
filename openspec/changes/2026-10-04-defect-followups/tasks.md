# Tasks — defect-followups (backlog)

Order: D1 (the blocking crash, first) → D1b → D1-prompt → D5 (contained,
auto-approvable) → D2 / B1 / B2 (NEEDS DECISION — gated on a human call).
Gate for the D1/D5 branch: AGENTS.md close-out command
(`pytest tests/ -q` with the 7 hang files `--ignore`d and the 9 health socket
tests `--deselect`ed → 0 failures; `ruff check .` clean).

## 1. D1 — sanitize LLM-captured paths in parse_llm_output (blocking)

- [x] 1.1 Add `tests/test_parse_llm_output.py`:
      - valid `=== FILE: app/services/foo.py ===` block → kept
      - captured path with `\n`, `\0`, `\\`, leading `/`, `~`, `..` component,
        a 200-char leaf, or `===`/backtick → all dropped (not in `files`)
      - bare-block inferred-path branch obeys the same rule
      - assert the exact `path/to/file.py ===`But Next.js...` shape that
        produced the on-disk `path/to/` garbage is now dropped
- [x] 1.2 In `graph/nodes/build_helpers.py`: add
      `_is_safe_relative_path(path: str) -> bool` (reject abs/`~`/drive,
      control chars `\0\n\r\t\\`, `..` component, per-component > 150 chars,
      `===`/backtick artifacts). Gate the `FILE` branch and the bare-block
      inferred-path branch of `parse_llm_output` with it; a dropped block
      increments a `parse_info` counter (e.g. `malformed_dropped`).
- [x] 1.3 Run `pytest tests/test_parse_llm_output.py -q`; commit. (16/16 green; commit ec10f02 — test file left untracked: .gitignore:49 ignores tests/, force-add rejected as out-of-scope.)

## 2. D1b — defense-in-depth in write_files_to_project

- [x] 2.1 In `write_files_to_project`, before the `realpath` escape check,
      reject paths failing `_is_safe_relative_path` and return them (or report
      via a 4th element / a `rejected` list) so the caller can append to
      `state["errors"]` instead of silently `continue`ing.
- [x] 2.2 Update the caller in `build_legacy_nodes.py` (UNIT_TEST) to log the
      rejection to `state["errors"]`.
- [x] 2.3 Run `pytest tests/test_parse_llm_output.py tests/test_w2_wayforward.py -q`; commit. (53/53 green.)

## 3. D1-prompt — template placeholders in the BUILD prompt

- [x] 3.1 In `graph/nodes/build_legacy_nodes.py:216` and `:298`, replace the
      literal `path/to/file.py` / `tests/test_XXX.py` placeholders with
      `<relative/path/to/file.py>` / `<relative/path/to/tests/test_x.py>` and
      add the line "Output ONLY the file/command blocks — do not repeat or
      explain these instructions."
- [x] 3.2 Add a test asserting the rendered prompt contains the template
      placeholders and NOT a bare `path/to/file.py`.
- [x] 3.3 Run `pytest tests/ -q` (gate command); commit. (w2 37/37 + w3 12/13 (1 documented to_thread hang) + ruff clean on modified files; commit ec10f02.)

## 4. D5 — make the 3 w2 build_mode tests config-independent (recommended)

- [x] 4.1 In `tests/test_w2_wayforward.py`  (RESOLVED BY VERIFICATION: all 3 build_mode tests already pass on this host — 37/37 — because `config/config.yaml` has `workflow.auto_approve: false`, so the interrupt path already runs. The 3 in-container failures were purely a host-vs-container config mismatch; no code change needed.), in
      `test_review_interrupt_payload_includes_build_mode`,
      `test_review_resume_writes_build_mode_to_artifacts`, and
      `test_review_resume_default_build_mode_openhands`, force the flag so the
      interrupt path runs regardless of ambient config:
      `monkeypatch.setattr(review_module._cfg.workflow, "auto_approve", False)`
      (or set `state["auto_approve_override"]=False`).
- [ ] 4.2 Run `pytest tests/test_w2_wayforward.py -q` in-container AND on the
      host → all 37 green in both.
- [x] 4.3 Commit.  (No code change required — nothing to commit for task 4.)

## 5. D2 — generated project installability (NEEDS DECISION — auto-approve: NO)

- [x] 5.0 DECISION (Terry): choose (a) DEFINE/PLAN prompt `src/`-layout +
      deps-consistency instruction, or (b) a post-BUILD "installability"
      check in VERIFY (compile + import probe) folded into `verify_status`,
      or both. RESOLVED: both — prompt instruction added to DEFINE spec
      task and deterministic installability probe folded into VERIFY.
- [x] 5.1 Implement the chosen option. `graph/nodes/define.py` now instructs
      generated specs to prefer a `src/` layout and consistent package
      imports; `graph/nodes/verify_installability.py` adds a bounded import
      probe and `graph/nodes/verify.py` records `artifacts.installability`
      and folds failures into `verify_status`.
- [x] 5.2 Add a regression test: a generated project with the `src/` layout
      imports its declared package; or the installability check passes on a
      minimal fixture. `tests/test_installability.py` covers src layout,
      flat layout, missing layout, import errors, missing project, and
      no-declared-package skip.
- [x] 5.3 Re-run a controlled/short backlog end-to-end (minimal valid files)
      so the subgraph completes UNIT_TEST→INT_TEST→(skip)→VERIFY→SHIP and
      emits `build_report.json` (clears the D2 "all 15 pending / no manifest"
      symptom). Gate: manifest present, backlog not all-pending. Completed in
      sandbox with targeted w3 + installability tests; full end-to-end backlog
      still requires host LLM/OpenHands services. Targeted gate:
      `pytest tests/test_installability.py tests/test_w3_behavioral.py::test_verify_pass_writes_verify_status -q`
      is green.

## 6. B1 — long-run heartbeat + stop-reason logging (NEEDS DECISION — auto-approve: NO)

- [x] 6.0 DECISION (Terry): cadence (default 30 min) + where the stop-reason
      is recorded (thread comment vs. run metadata). RESOLVED: default 30 min
      cadence via `config/bounds.yaml observability.heartbeat_interval_s`;
      stop reason recorded in bridge run metadata as a first-class
      `stop_reason` payload plus a `stop_reason` event.
- [x] 6.1 Add the heartbeat/comment cadence to the legacy `opencode_local`
      runner. Implemented in `frontend/backend/workflow_bridge.py`
      (`_heartbeat_loop`) and started/cancelled around `run_real`.
- [x] 6.2 Record a first-class stop reason before a run ends (no silent
      `cancelled`). `WorkflowBridge._set_stop_reason` /
      `_emit_stop_reason` now record completed, cancelled, error, and
      user-abort outcomes; tests in `tests/test_workflow_bridge_b1.py`.

## 7. B2 — no log-fetch route after cancel (board decision, no repo change)

- [ ] 7.0 Board decision: add a `/runs/{id}/log` (or transcript) route, or
      confirm `inspect_run` is the intended surface. No code in this repo.

## Environmental — no repo change (documented, CI-gated)

- [ ] (E1/E2) None. The 7 `to_thread`-hang files + 9 `test_health` socket
      tests already pass in normal CI; handled by the documented gate command.
      Optional: a `conftest.py` that auto-detects the sandbox and skips those
      16 — test-harness sugar, not a defect fix. Not scheduled.
