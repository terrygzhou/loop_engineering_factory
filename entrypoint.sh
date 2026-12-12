#!/bin/bash
# ─── Loop Engineering unified entrypoint ─────────────────────
# Starts: nginx (static UI :4080 host → :80 container), uvicorn (FastAPI :48011 host → :8011), health server (:48081 host → :8081)

set -e

# Ensure output directory is accessible by shared containers (UID 1000)
# Use group-writable permissions instead of world-writable (chmod 777)
umask 0002
APP_UID=1000
APP_GID=1000
mkdir -p /app/output
chown -R ${APP_UID}:${APP_GID} /app/output 2>/dev/null || true
chmod -R g+rw /app/output 2>/dev/null || true

# ── Secret hygiene check (R5) — runs BEFORE any service starts ──
# Advisory only: the OpenHands gateway secret must not run unset or at the
# example default "changeme". Warn loudly to stderr but do NOT fail the
# container — this is a local dev tool and a hard fail would break existing
# deployments. Set STRICT_SECRETS=1 to turn the same condition into a hard
# stop. The if-statement form is deliberately set -e safe: condition lists
# are exempt from errexit, so a failing test never aborts the script.
if [ -z "${OH_SECRET_KEY:-}" ] || [ "${OH_SECRET_KEY:-}" = "changeme" ]; then
    echo "[Entrypoint] WARNING: OH_SECRET_KEY is unset or equals the example default 'changeme'." >&2
    echo "[Entrypoint] WARNING: the OpenHands gateway secret is weak/unset — set a strong value before any non-local use." >&2
    if [ "${STRICT_SECRETS:-}" = "1" ]; then
        echo "[Entrypoint] STRICT_SECRETS=1 — refusing to start with a weak/unset OH_SECRET_KEY." >&2
        exit 1
    fi
fi

export PYTHONPATH="/app:${PYTHONPATH:-}"

# ── Health server (port 8081) — background process ───────────
# Runs as a separate Python process so it stays alive and responds to healthchecks.
python3 /app/service/health.py &
echo "[Entrypoint] Health server started on :8081 (published as :48081)"

# ── Nginx (static frontend, port 80) ─────────────────────────
# Run as daemon so uvicorn stays in foreground (PID 1)
nginx -g 'daemon on;'
echo "[Entrypoint] Nginx started on :80"

# ── Uvicorn (FastAPI backend, port 8011) — foreground ─────────
exec uvicorn frontend.backend.app:app --host 0.0.0.0 --port 8011
