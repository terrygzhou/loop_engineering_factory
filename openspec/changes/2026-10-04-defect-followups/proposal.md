# Change: defect follow-ups from GloryEV live run + watchdog review

## Why

A live subgraph-mode run (thread `7cb84a21`, project
`output/GloryEV_Digital_Transformation`) plus the EYW-389 watchdog review
surfaced a set of defects. The EYW-389 Docker-daemon-unavailable hard-fail is
already fixed and committed (`5c90bd7`); this change tracks the **remaining**
defects and their resolutions, with explicit "needs decision" flags so the
backlog is honest about what is auto-approvable vs. what needs a human call.

### Confirmed defects (with evidence)

- **D1 — LLM `path/to/file.py` mis-parse → `Errno 36` crash (blocking).**
  `graph/nodes/build_helpers.py:23` `parse_llm_output` regex
  `r"===\s*FILE:\s*(.+?)\s*===\s*\n\s*```(\w+)?\s*\n(.*?)```"` requires a
  backtick fence immediately after the `===` marker. When the model *echoes the
  instruction text* instead of emitting a clean block, the next ``` is
  hundreds of chars away, so group(1) (the "path") swallows the whole echoed
  paragraph (newlines, backticks, commentary). `write_files_to_project`
  (`build_helpers.py:81`) then `os.makedirs`es a 3-level tree with a 200+ char
  leaf → `[Errno 36] File name too long` (POSIX `NAME_MAX=255`). The live run
  hard-failed at `build_status: fail`, `loop_counts.BUILD=1`, never reached
  SHIP, and left a stray `output/GloryEV_Digital_Transformation/path/to/`
  garbage dir.
- **D1b — same write path is a latent security hole.** `write_files_to_project`
  only does a `realpath` prefix escape-check. A captured path with embedded
  newlines / control chars / `..` / `\0` slips through and becomes an
  unpredictable on-disk path.
- **D2 — generated project not feature-complete / not installable.**
  `output/GloryEV_Digital_Transformation/`: 171 `.py` + 68 test files
  generated, but `build/backlog.md` shows **all 15 items still `pending`**,
  **no `build_report.json`** (Decision 1 hard-fail contract violated), and
  **16 of 68 test files error at import** — `ModuleNotFoundError: No module
  named 'gloryev_eventbus'` because `pyproject.toml` declares
  `packages.find where=["src"]` yet the LLM emitted code into `app/`,
  `gloryev/`, `adapters/` (no `src/` layout) and `azure-servicebus` is not
  installed. Root cause is D1 (run halted early) + a latent template gap.
- **D5 — 3 in-container `test_w2_wayforward` `build_mode` failures.**
  In-container `config/config.yaml` has `workflow.auto_approve: true`; the host
  has `false`. With `auto_approve=true`, `review_node` hits the auto-approve
  early-return **before** the `interrupt()`, so `build_mode` is never written
  to `artifacts` → `KeyError: 'build_mode'`. `review.py` + the test file are
  byte-identical in both envs (md5-verified); `5c90bd7` did not touch
  `review.py`. Not a code regression — a test that depends on a global config
  flag.
- **B1 (ops, medium, from EYW-389 watchdog) — long runs post zero output.**
  Legacy `opencode_local` runs can sit ~98 min on a test task, consume ~14.6M
  input tokens, post **zero** thread output, then end `cancelled` with no
  self-reported stop reason. Mitigation: heartbeat/comment cadence +
  stop-reason logging for long runs.
- **B2 (platform, observation) — no log-fetch route after cancel.** After a
  cancelled legacy run, execution-recovery settles to `blocked` with
  `replay=not_authorized`, leaving only `inspect_run`; no agent-readable
  route to fetch the run log/transcript. Board-level; not a confirmed product
  bug, no out-of-tree follow-up.

### Environmental (documented, NOT code bugs — no fix in this repo)

- **E1** — sandbox `asyncio.to_thread` event-loop-wakeup hang affects ~7 test
  files; passes in normal CI.
- **E2** — sandbox socket-bind block affects the 9 socket-dependent
  `test_health.py` tests; passes in CI.
  Both are already handled by the documented gate command
  (`pytest tests/ -q` with the 7 hang files `--ignore`d and the 9 health
  socket tests `--deselect`ed → 355 passed).

## What changes

- **D1 (load-bearing fix):** add `_is_safe_relative_path(path)` to
  `graph/nodes/build_helpers.py` and gate both the `FILE` branch and the
  bare-block inferred-path branch of `parse_llm_output` with it. Reject:
  absolute / `~` / drive-anchored paths, any of `\0 \n \r \t \\`, `..` path
  components, per-component length > 150, and fence artifacts (`===`,
  backtick). A dropped block is logged, not written.
- **D1b:** in `write_files_to_project`, reject a path that fails
  `_is_safe_relative_path` (log to the node's `state["errors"]`) instead of
  silently `continue`ing — last line of defense if a future LLM/regex variant
  slips through.
- **D1-prompt:** replace the echoable placeholders in
  `build_legacy_nodes.py:216` (`=== FILE: path/to/file.py ===`) and
  `:298` (`=== FILE: tests/test_XXX.py ===`) with angle-bracket templates
  (`<relative/path/to/file.py>`) + one line "Output ONLY the file/command
  blocks — do not repeat or explain these instructions." Reduces the frequency
  of the echo that trips D1.
- **D2 (template gap — NEEDS DECISION):** make generated projects
  installable. Options: (a) add a `src/`-layout + `pyproject`/deps consistency
  instruction to the DEFINE/PLAN generation prompts; (b) add a post-BUILD
  "installability" check to VERIFY (compile + `pip install -e .` / import
  probe) that folds into `verify_status`. Chosen by Terry; tracked as a task
  group, not auto-approved.
- **D5 (test hardening — recommended, small):** patch
  `review_module._cfg.workflow.auto_approve = False` (or set
  `state["auto_approve_override"]=False`) in the 3 `test_w2_wayforward`
  `build_mode` tests so they are deterministic regardless of the ambient
  config flag. ~3 lines/test.
- **B1 (ops policy — NEEDS DECISION):** add a heartbeat/comment-cadence rule
  (~30 min) + a mandatory recorded stop-reason before a long run ends, to the
  legacy `opencode_local` runner's config/policy.
- **B2:** board decision only — record here as an open question; no code in
  this repo.

## Non-goals

- No routing change: `route_phase`, `_forward_paths`, and the VERIFY gate
  (Decision 2) are untouched.
- No change to the OpenHands API surface, build_report.json schema, ChromaDB
  collection names, or compose ports.
- No fix for E1/E2 (environmental; CI-gated already).
- D2/B1 are flagged **NEEDS DECISION** — they are larger/cross-cutting and are
  tracked as backlog tasks but are not auto-approved into the D1 fix commit.

## Impact

- Code (D1/D1b/D1-prompt/D5): `graph/nodes/build_helpers.py`,
  `graph/nodes/build_legacy_nodes.py`, `tests/test_w2_wayforward.py`; new
  `tests/test_parse_llm_output.py`.
- Code (D2, if chosen): `graph/nodes/define.py` / `graph/nodes/plan.py`
  prompts or `graph/nodes/verify.py` installability check.
- Policy (B1, if chosen): legacy runner config/policy doc.
- Spec deltas: `build-delegation` (LLM file-block parse is path-safe; prompt
  uses template placeholders), `engineering-conventions` (no in-place mutation
  + LLM-captured paths are sanitized before write), `observability` (long-run
  heartbeat + stop-reason logging for B1).

## Needs decision (backlog flags)

- **D2** — installability approach (a) prompt `src/`-layout vs. (b) VERIFY
  installability gate. **Auto-approve? No.**
- **B1** — heartbeat cadence + stop-reason logging scope. **Auto-approve? No.**
- **B2** — board decision; no repo change.
