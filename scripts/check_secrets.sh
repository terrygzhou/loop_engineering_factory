#!/bin/sh
# ─── check_secrets.sh — secret hygiene check (R5) ───────────────
# Standalone audit of this repo's secret configuration. Prints one
# PASS/WARN line per check:
#   1. OH_SECRET_KEY set and not the example default "changeme"
#   2. LEF_MCP_API_KEY set
#   3. .env exists and is not world-readable
#   4. certs/ has no committed private keys (git ls-files certs)
#
# Exit semantics: 0 on warn-only; exit 1 only when STRICT=1 is set
# in the environment AND at least one WARN was found.
#
# If .env exists it is sourced (with export) first, mirroring how
# docker compose interpolates ${VARS} from .env — so the checks
# reflect the project's configured secrets, not just the caller's
# shell environment.

WARN_COUNT=0

pass() {
    echo "PASS: $1"
}

warn() {
    echo "WARN: $1"
    WARN_COUNT=$((WARN_COUNT + 1))
}

# ── Load .env if present (compose-style KEY=VALUE lines) ────────
if [ -f .env ]; then
    set -a
    # shellcheck disable=SC1091
    . ./.env
    set +a
fi

# ── 1. OH_SECRET_KEY: set and not the example default ───────────
if [ -z "${OH_SECRET_KEY:-}" ]; then
    warn "OH_SECRET_KEY is unset"
elif [ "$OH_SECRET_KEY" = "changeme" ]; then
    warn "OH_SECRET_KEY equals the example default 'changeme'"
else
    pass "OH_SECRET_KEY is set and not the example default"
fi

# ── 2. LEF_MCP_API_KEY: set ─────────────────────────────────────
if [ -z "${LEF_MCP_API_KEY:-}" ]; then
    warn "LEF_MCP_API_KEY is unset"
else
    pass "LEF_MCP_API_KEY is set"
fi

# ── 3. .env not world-readable ──────────────────────────────────
if [ ! -f .env ]; then
    pass ".env does not exist (nothing to expose)"
else
    # ls -l mode string, e.g. "-rw-rw-r--": chars 2-4 user, 5-7 group,
    # 8-10 other. Keep the 9-char permission string, then isolate the
    # last 3 chars (other's rwx) and test for the read bit.
    perm=$(ls -ld .env | cut -c2-10)
    other=${perm#??????}
    case $other in
        r*) warn ".env is world-readable (mode $perm)" ;;
        *)  pass ".env is not world-readable (mode $perm)" ;;
    esac
fi

# ── 4. certs/ has no committed private keys ─────────────────────
if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    pass "not inside a git work tree — skipping certs/ scan"
elif [ ! -d certs ]; then
    pass "certs/ does not exist — nothing to scan"
else
    # Any tracked file under certs/ containing a PEM private-key header?
    # (certs/ filenames are simple paths; word-splitting here is safe)
    # shellcheck disable=SC2046
    key_hits=""
    for f in $(git ls-files certs 2>/dev/null); do
        if [ -f "$f" ] && grep -q "PRIVATE KEY" "$f" 2>/dev/null; then
            key_hits="$key_hits $f"
        fi
    done
    if [ -n "$key_hits" ]; then
        warn "private key material committed under certs/:$key_hits"
    else
        pass "no committed private keys under certs/"
    fi
fi

# ── Verdict ─────────────────────────────────────────────────────
if [ "$WARN_COUNT" -gt 0 ]; then
    echo "SUMMARY: $WARN_COUNT warning(s)"
    if [ "${STRICT:-}" = "1" ]; then
        echo "STRICT=1 — failing on $WARN_COUNT warning(s)" >&2
        exit 1
    fi
    exit 0
fi
echo "SUMMARY: all checks passed"
exit 0
