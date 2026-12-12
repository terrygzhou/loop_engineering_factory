# HANDOFF — Security remediation: scan, fixes, residual-risk hardening

## Context
Repo-wide security scan (2026-12-12). Phase 1 fixed 4 vulnerability
classes; Phase 2 remediated 5 residual risks via a 6-task team board
(all completed; see `docs/security-remediation.md` for the full record).
Work is UNCOMMITTED in the working tree on top of `4656310`.

## Phase 1 fixes (vulnerabilities)
- **V1** skill-API path traversal → arbitrary rmtree: name validation in
  `tools/skill_manager.py` (register/remove/update) + 400 mapping.
- **V2** git argument injection (`ref` → `--upload-pack=<cmd>` RCE):
  `_validate_git_ref` before any subprocess call.
- **V3** CORS `*` + credentials (Starlette reflects any Origin): explicit
  localhost allowlist in `frontend/backend/app.py` (`LOOP_UI_CORS_ORIGINS`).
- **V4** LLM→shell RCE in legacy BUILD fallback: `validate_build_command`
  (allowlist + metachar grammar), UAT method/path validation, compose
  service-name sanitization. Tests: `tests/test_security_hardening.py`.

## Phase 2 remediations (residual risks, tasks 1–5)
- **R1** opt-in bearer auth: `LOOP_API_TOKEN` on all `/api/*` + WS
  `?token=`; UI support in `frontend/static/js/app.js`.
- **R2** acceptance allowlist now config-driven + narrowed
  (`bounds.verify.acceptance_allowed_binaries`, 21 binaries).
- **R3** `workflow.allow_local_build_fallback` gates all 5 local-BUILD
  fallback sites (default true = current behavior; audit events both ways).
- **R4** `tools/path_guard.py` jails context_folder/arckit_artifacts to
  repo root + `LOOP_CONTEXT_ROOTS`; enforced at `/api/start` + DISCOVER.
- **R5** Phoenix/lef-mcp binds → 127.0.0.1; entrypoint secret warning
  (`STRICT_SECRETS=1` = hard stop); `scripts/check_secrets.sh`
  (force-added to index — `scripts/` is gitignored, uat_pipeline precedent).

## Test gate
- `pytest tests/ -q --ignore=tests/test_w3_behavioral.py --ignore=tests/test_mcp_adapter.py`
  → **840 passed, 0 failures** (pre-remediation baseline: 792).
- `ruff check .` → clean. `bash -n` on both shell scripts → OK.
- Caveat: `tests/test_path_guard.py` widens LOOP_CONTEXT_ROOTS at
  collection time — discover test files fail standalone without it.

## Reviewer should check
1. Full `git diff` — 15 modified + 7 new files, all within declared scopes.
2. `docs/security-remediation.md` — knobs table + accepted residual risks.
3. External Dify configs pointing at `172.17.0.1:8003` must re-point
   (compose bind is now loopback; compose-network DNS unaffected).
4. Decide whether to commit; nothing is committed yet.