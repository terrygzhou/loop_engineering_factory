# EYWA-409 — Security review, remediation plan, and execution record

Status: plan reviewed and executed in this run (2026-12-27). Scope: the
Loop Factory orchestrator itself (FastAPI UI, LangGraph nodes, tools,
Docker/compose, CI). Generated projects are the OpenHands agent's job;
their security is covered by VERIFY/acceptance gates, not here.

## 1. Review findings

| # | Sev | Finding | Evidence |
|---|-----|---------|----------|
| F1 | High | No auth on the API: anyone reaching :4080/:48011 can start/abort runs, submit HIL input, register/remove/update/sync skills. | `frontend/backend/app.py` — no token/header check; `docker-compose.yml` binds loop ports to `127.0.0.1`, which is the only real guard. |
| F2 | Med | CORS `allow_origins=["*"]` + `allow_credentials=True`. | `app.py` middleware. With credentials, `*` is broad on any remote host. |
| F3 | Med | `project_name` joined straight into the workspace path in DISCOVER — `../` escapes the workspace. | `graph/nodes/discover.py` `project_folder = os.path.join(workspace, project_name)`. |
| F4 | Med | Shell interpolation in legacy BUILD: `docker compose … {_svc}` and `curl … {_health_url}` with `shell=True`. Service name comes from the generated compose YAML. | `graph/nodes/build_legacy_nodes.py`, `graph/nodes/build_helpers.py:run_command`. |
| F5 | Med | SuperApp UAT: `curl … {method} {base_url}{path}` with `shell=True`, method/path from LLM cases. | `graph/nodes/build_legacy_superapp.py:_run_command_safe`. |
| F6 | Low | `git clone --branch {ref} {repo}` / `fetch … {ref}` / `reset --hard origin/{ref}` — a ref starting with `-` (user-supplied via `/api/skills/update`) is parsed as a flag. | `tools/skill_manager.py:_git_clone_or_pull`. |
| F7 | Low | Phoenix published on all interfaces (`46006:6006`); MCP server on all interfaces (`8003:8003`). | `docker-compose.yml`. |
| F8 | Low | No security headers in nginx. | `frontend/nginx/nginx.conf`. |
| F9 | Info | `run_command(cmd)` from `parse_llm_output` runs LLM-emitted build commands via `shell=True` — intentional (they are the build steps), bounded by container + auth (F1). | `build_legacy_nodes.py` pre-build loop. |
| F10 | OK | Good already: VERIFY acceptance checks are argv-form, allowlisted, shell-metachar rejected (`verify_acceptance.py`); `write_files_to_project` resolves realpaths and rejects `..`/symlink escapes; OpenHands file writes go through `_parse_build_report`/`openhands_merge` guards; ports for loop/openhands/chroma are `127.0.0.1`-bound or internal-only. | — |

Out of scope / deferred: non-root container user (nginx needs root for :80;
do it via a dedicated `USER` drop in entrypoint after nginx starts, or move
nginx to :8080), TLS termination (reverse proxy in front), per-user auth
(session/JWT — single-user local tool today).

## 2. Plan (prioritised)

1. **P0 — API token.** `LOOP_API_TOKEN` env; when set, all `/api/*` and
   `/ws/*` require `X-API-Token` (constant-time compare). When unset, keep
   current local-dev behaviour + a startup warning. CORS restricted to
   `LOOP_CORS_ORIGINS` (default: localhost :4080/:48011).
2. **P0 — Path safety.** Sanitize `project_name` in DISCOVER before the
   workspace join (no `/`, `\`, leading/trailing dots).
3. **P0 — Shell quoting.** `shlex.quote` the interpolated `_svc` /
   `_health_url` in legacy BUILD; quote + method-allowlist in superApp UAT.
4. **P1 — Git flags.** Reject leading-`-` refs/repos; add `--` before the
   repo path in `git clone`.
5. **P1 — Bindings + headers.** Phoenix/MCP on `127.0.0.1`; nginx
   `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`.
6. **Verify.** New `tests/test_security_eywa409.py` (token on/off, CORS
   default, project-name sanitizer, git guards, superApp quoting); run the
   full suite with the documented sandbox ignores; `ruff check .`.

## 3. Plan self-review

- *Breaking?* Token is opt-in (unset = today's behaviour), so existing
  tests/CLI unaffected. Sanitizer only touches separators/dots.
  Quoting preserves command semantics for normal names/URLs.
- *Security claims check:* F1 is "only when set" — the real fix is to set
  it in deploy; document it, don't pretend localhost binding is auth.
  F9 stays `shell=True` by design — the gate is isolation + auth, noted
  honestly rather than hidden.
- *Coverage:* every finding maps to a change or an explicit deferral
  above; no finding silently dropped.

## 4. Execution record

Implemented: P0 (token/CORS, path sanitize, shell quoting), P1 (git
guards, bindings, nginx headers), tests. See git log on
`agent/qa-engineer/eywa-409` and the final issue comment for test counts.
Deferred (next issues if wanted): non-root user, TLS, per-user auth.
