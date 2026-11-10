#!/usr/bin/env bash
# Fetch the gh token from the local OpenBao instance and re-trigger CI.
set -euo pipefail
exec 200> >(tee /home/terry/projects/loop_engineering_factory/ops/openbao-fetch.log)
trap 'echo "EXIT=$?"' EXIT

export VAULT_ADDR="${VAULT_ADDR:-http://127.0.0.1:8200}"
VAULT_TOKEN="$(cat /home/terry/.vault-token)"
export VAULT_TOKEN

# --- install bao CLI (if the earlier install landed outside the sandbox) ---
BIN="/tmp/openbao-bin/bao"
if [ ! -x "$BIN" ]; then
  mkdir -p /tmp/openbao-bin
  curl -sSL -o /tmp/openbao-bin/openbao.tar.gz \
    "https://github.com/openbao/openbao/releases/download/v2.7.2/openbao_2.7.2_linux_amd64.tar.gz"
  tar -xzf /tmp/openbao-bin/openbao.tar.gz -C /tmp/openbao-bin
fi

echo "=== bao version ==="
"$BIN" version

echo "=== auth token lookup-self ==="
"$BIN" auth token lookup-self 2>&1 || true

echo "=== secrets list (all mounts) ==="
"$BIN" secrets list 2>&1 || true

# --- probe candidate paths for the gh token ---
for p in \
  secret/gh \
  secret/terrygzhou/github \
  secret/github \
  secret/terry \
  secret/loop_engineering_factory \
  secret/loopfactory \
  kv/gh \
  kv/github \
  data/gh \
  data/github; do
  echo "=== probe $p ==="
  "$BIN" secrets get "$p" 2>&1 | head -20
done
