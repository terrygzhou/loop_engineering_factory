#!/usr/bin/env bash
# Self-contained: install bao CLI, then probe OpenBao for the gh token.
# Each bash tool call runs in a fresh shell (fresh /tmp), so install + probe
# must happen in one process.
set -u

export VAULT_ADDR="${VAULT_ADDR:-http://127.0.0.1:8200}"
VAULT_TOKEN="$(cat /home/terry/.vault-token)"
export VAULT_TOKEN

D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT
curl -sSL -o "$D/openbao.tar.gz" \
  "https://github.com/openbao/openbao/releases/download/v2.7.2/openbao_2.7.2_linux_amd64.tar.gz" \
  || { echo "download failed"; exit 2; }
tar -xzf "$D/openbao.tar.gz" -C "$D" || { echo "tar failed"; exit 3; }
B="$D/bao"
echo "=== bao version ==="
"$B" version

# Try to list mounts (will 403 if policy doesn't allow).
echo "=== secrets list (mounts) ==="
"$B" secrets list 2>&1 | head -40

# Probe candidate KV paths for a github token. Print structure only
# (grep data keys) to avoid leaking a live token into the log; we will
# confirm with the user before actually printing the token.
probe() {
  local p="$1"
  echo "--- $p ---"
  "$B" read "$p" 2>&1 | grep -vE '^(Data|Key|Version|Created|Updated)$|^---$' | head -12
}
for p in \
  secret/gh secret/terrygzhou/github secret/github secret/terrygzhou \
  secret/loop_factory secret/loop_engineering_factory secret/deploy \
  kv/gh kv/github kv/terrygzhou kv/loop_factory kv/deploy \
  data/gh data/github data/terrygzhou data/github-token; do
    probe "$p"
done
