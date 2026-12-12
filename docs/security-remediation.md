# Security Remediation Record — Loop Factory

Date: 2026-12-12 · Scope: repo-wide security scan + fixes · Status: gates green

This document records the security audit of the loop factory repo: the
vulnerability classes found and fixed, the residual risks remediated in a
second pass, and the operational knobs the fixes introduce.

---

## Phase 1 — vulnerabilities found and fixed

### V1. Path traversal → arbitrary directory deletion (Critical)
`POST /api/skills/remove` passed an unvalidated `name` to
`shutil.rmtree(skills_dir / name)`. Traversal names (`../../victim`) and
absolute paths (pathlib substitutes an absolute right operand wholesale)
deleted directories outside the skills dir, unauthenticated.
`update_skill` had the same hole on its cache-read path.

**Fix:** shared `_validate_skill_name` enforced in register/remove/update
(`tools/skill_manager.py`); the API maps invalid names to 400
(`frontend/backend/app.py`).

### V2. Git argument injection → RCE (High)
`POST /api/skills/update`'s `ref` flowed into `git fetch origin <ref>`; an
option-shaped ref (`--upload-pack=<cmd>`) is parsed as a git argument and
executes `<cmd>`.

**Fix:** `_validate_git_ref` in `tools/skill_manager.py` — refs must start
alphanumeric, contain only git-ref charset, no `..`; rejected before any
subprocess call.

### V3. CORS wildcard + credentials → cross-site API drive-by (High)
`allow_origins=["*"]` with `allow_credentials=True` makes Starlette reflect
*any* requesting Origin (starlette 1.6.0, cors.py:167). Any website the
operator visits could drive the unauthenticated, state-changing API from
their browser (start/abort workflows, remove skills, read status).

**Fix:** explicit localhost origin allowlist in `frontend/backend/app.py`;
override via `LOOP_UI_CORS_ORIGINS` (comma-separated). The bundled UI is
same-origin via nginx, so defaults suffice.

### V4. LLM output → shell RCE in the legacy BUILD fallback (High)
When the OpenHands gateway was unreachable, BUILD fell back to a local
subgraph that executed LLM-emitted `=== COMMAND: ===` blocks with
`shell=True`; LLM-generated UAT `method`/`path` and compose service names
were interpolated into shell strings. A prompt-injected spec could inject
arbitrary shell.

**Fix:**
- `validate_build_command` in `graph/nodes/build_helpers.py` — binary
  allowlist + shell-metacharacter grammar (shared with the VERIFY
  acceptance runner), safe `&&`/`||` chains; enforced at
  `graph/nodes/build_legacy_nodes.py` (rejected commands recorded as
  errors, never executed).
- `_is_safe_uat_target` in `graph/nodes/build_legacy_superapp.py` gates
  both curl branches (HTTP-verb allowlist + safe path charset).
- `resolve_app_service` sanitizes compose service names to shell-safe
  tokens.

Regression tests: `tests/test_security_hardening.py`.

---

## Phase 2 — residual risks remediated (team tasks 1–5)

### R1. Unauthenticated Web API → opt-in bearer-token auth (task-1)
`LOOP_API_TOKEN` unset → API stays open (startup warning printed). Set →
every `/api/*` route requires `Authorization: Bearer <token>` or
`X-API-Key: <token>` (constant-time compare), `/ws/progress` requires
`?token=` (browsers cannot set WS headers). UI reads the token from
localStorage `loop_api_token` or a `?token=` URL param
(`frontend/static/js/app.js`). Token is never logged.
Tests: `tests/test_api_auth.py`.

### R2. Acceptance-check allowlist had curl/docker/git (task-2)
The VERIFY acceptance binary allowlist is now config-driven:
`bounds.verify.acceptance_allowed_binaries` (`config/bounds.yaml`), read
at validation time (`graph/nodes/verify_acceptance.py:_acceptance_binaries`).
Narrowed default (21 binaries) drops network/container/VCS/interpreter
binaries (curl, docker, git, python, node, pip, ...); re-add per
deployment only if needed. The wide legacy set remains importable for
`build_helpers.validate_build_command` (BUILD commands).
Tests: `tests/test_acceptance_allowlist.py`.

### R3. Local BUILD fallback executed commands invisibly (task-3)
`workflow.allow_local_build_fallback` (`config/config.yaml`, default true =
current behavior; `ALLOW_LOCAL_BUILD_FALLBACK` env override). When false,
*all five* gateway-failure fallback sites halt BUILD with a typed error
(`error` + `next_phase=None` → ERROR route) and an audit event instead of
running local commands. When true, a prominent warning + audit event fires.
The explicit `build_mode="subgraph"` HIL choice is deliberately not gated.
Tests: `tests/test_build_fallback_gate.py`.

### R4. Arbitrary context_folder / arckit_artifacts reads (task-4)
New `tools/path_guard.py` (`resolve_within_roots`,
`validate_artifact_paths`): realpath containment against the repo root +
`LOOP_CONTEXT_ROOTS` (os.pathsep-separated extras); violations return
None/empty, never raise. Enforced at `/api/start` (error shape like the
already-running guard) and as defense-in-depth at all three DISCOVER
consumption points in `graph/nodes/discover.py` (rejected values degrade
to empty/skipped with `path.rejected` audit events).
Tests: `tests/test_path_guard.py`.

### R5. Infra exposure + secret hygiene (task-5)
- Phoenix `:46006` and lef-mcp `:8003` re-bound to `127.0.0.1`
  (`docker-compose.yml`); audit confirmed zero non-loopback host binds
  remain. Container-to-container traffic over the compose network
  (`http://lef-mcp:8003`) is unaffected — **if an external Dify stack was
  configured with `172.17.0.1:8003`, re-point it at the service DNS name
  or `127.0.0.1`.**
- `entrypoint.sh` warns on stderr when `OH_SECRET_KEY` is unset or equals
  the example default `changeme`; `STRICT_SECRETS=1` turns it into a hard
  stop. Advisory by default so existing deployments don't break.
- New `scripts/check_secrets.sh` (PASS/WARN audit: OH_SECRET_KEY,
  LEF_MCP_API_KEY, `.env` permissions, committed keys under `certs/`;
  `STRICT=1` fails on warnings). Note: `scripts/` is gitignored — the file
  was force-added to the index following the `uat_pipeline.sh` precedent.
- promtail's read-only Docker socket mount kept (required for container
  log discovery); residual Docker-API-read risk documented in compose.

---

## Operational knobs introduced

| Knob | Default | Effect |
|------|---------|--------|
| `LOOP_API_TOKEN` | unset (open + warning) | bearer/X-API-Key auth on `/api/*`, `?token=` on WS |
| `LOOP_UI_CORS_ORIGINS` | localhost origins | CORS allowlist replacement |
| `LOOP_CONTEXT_ROOTS` | empty | extra allowed roots for context_folder/arckit paths |
| `ALLOW_LOCAL_BUILD_FALLBACK` / `workflow.allow_local_build_fallback` | true | false = gateway failure halts BUILD, no local commands |
| `bounds.verify.acceptance_allowed_binaries` | narrowed 21 | VERIFY acceptance-check binary allowlist |
| `STRICT_SECRETS=1` | off | entrypoint refuses weak/unset OH_SECRET_KEY |
| `STRICT=1` (check_secrets.sh) | off | hygiene script exits 1 on any warning |

## Gate results (2026-12-12)

- `pytest tests/ -q --ignore=tests/test_w3_behavioral.py --ignore=tests/test_mcp_adapter.py`
  → **840 passed, 0 failures** (baseline pre-remediation: 792; +48 new
  security tests). The two ignored files are the AGENTS.md-documented
  sandbox hang files.
- `ruff check .` → clean. (`frontend/static/js/app.js` verified with
  `node --check`; ruff is Python-only.)
- `bash -n entrypoint.sh scripts/check_secrets.sh` → OK; compose parses
  (`yaml.safe_load`).

## Known residual risks (accepted, documented)

1. **No auth by default** — `LOOP_API_TOKEN` is opt-in; unset keeps the
   API open on loopback. Enable for any multi-user host.
2. **Allowlisted binaries with payload args** — even the narrowed
   acceptance set (e.g. `cat`, `grep`, `npm`) can read/exfiltrate local
   files or fetch from a registry; injection is blocked, data access is
   bounded but not eliminated. The legacy BUILD allowlist (wide set) still
   includes pip/npm/docker/git for build commands.
3. **Prompt injection into the OpenHands agent** — the agent runs with
   `NeverConfirm` + terminal tools by design; guards bound what *our* code
   executes, not what the agent does inside its sandbox.
4. **promtail Docker socket (ro)** — container enumeration + log read
   access if promtail is compromised; single-host dev-box acceptance.
5. **`test_path_guard.py` widens `LOOP_CONTEXT_ROOTS` at collection time**
   so tmp_path-based discover tests keep passing; running those test files
   *standalone* (without collecting test_path_guard.py) would fail —
   every official gate command includes the file.