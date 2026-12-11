#!/usr/bin/env bash
# bootstrap-remote.sh -- run bootstrap.sh on a new VPS from your Mac, with the Moshi
# pairing token read from 1Password on this machine (never typed, never in this repo).
#
#   ./bootstrap-remote.sh root@host [VAR=value ...]
#   ./bootstrap-remote.sh root@host HOSTNAME_NEW=my-vm TS_AUTHKEY=...
#
# MOSHI_TOKEN_REF  1Password reference (default: op://exe-fleet/Moshi pairing token/credential)
# MOSHI_TOKEN      used as-is if already set; 1Password is skipped
# BOOTSTRAP_REF    branch or tag of bootstrap.sh to run (default: main)
#
# The token goes to the VM over ssh stdin, so it is not in either machine's argv.
# Without `op` or the item, bootstrap still runs and leaves moshi-hook unpaired.
set -euo pipefail

host=${1:-}
[[ -n $host && $host != -* ]] || { sed -n '2,13p' "$0"; exit 2; }
shift
for kv in "$@"; do
  [[ $kv =~ ^[A-Z][A-Z0-9_]*= ]] || { echo "bootstrap-remote: expected VAR=value, got: $kv" >&2; exit 2; }
done

ref=${MOSHI_TOKEN_REF:-op://exe-fleet/Moshi pairing token/credential}
token=${MOSHI_TOKEN:-}
if [[ -z $token ]]; then
  if command -v op >/dev/null 2>&1; then
    token=$(op read "$ref" 2>/dev/null) || token=""
    [[ -n $token ]] || echo "bootstrap-remote: no Moshi token at $ref; moshi-hook will be left unpaired" >&2
  else
    echo "bootstrap-remote: 1Password CLI (op) not found; moshi-hook will be left unpaired" >&2
  fi
fi

url="https://raw.githubusercontent.com/patrickcarmichael/vm-bootstrap/${BOOTSTRAP_REF:-main}/bootstrap.sh"
envs=""
(( $# )) && envs=$(printf '%q ' "$@")
# Remote side: first stdin line is the token; the script itself is downloaded to a temp file.
remote="IFS= read -r MOSHI_TOKEN || true; export MOSHI_TOKEN
f=\$(mktemp) && curl -fsSL $(printf '%q' "$url") -o \"\$f\" && env $envs bash \"\$f\" </dev/null; rc=\$?; rm -f \"\$f\"; exit \$rc"
printf '%s\n' "$token" | ssh "$host" "$remote"
