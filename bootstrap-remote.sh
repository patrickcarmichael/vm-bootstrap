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
# The token and every VAR=value go to the VM over ssh stdin, never in ssh's argv.
# On the VM, `moshi-hook pair` takes the token only as --token, so it is in that
# process's argv for the few seconds pairing runs.
# Without `op` or the item, bootstrap still runs and leaves moshi-hook unpaired.
set -euo pipefail

host=${1:-}
[[ -n $host && $host != -* ]] || { sed -n '2,15p' "$0"; exit 2; }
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
# Single-quote a value for any POSIX sh on the far side.
sq() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }
# Every value (token and VAR=value args) goes over ssh stdin as a sourced env file,
# so none of them is in the remote command line or either machine's argv.
{
  printf 'MOSHI_TOKEN=%s\n' "$(sq "$token")"
  printf 'BOOTSTRAP_URL=%s\n' "$(sq "$url")"
  for kv in "$@"; do printf '%s=%s\n' "${kv%%=*}" "$(sq "${kv#*=}")"; done
} | ssh "$host" 'set -a; . /dev/stdin; set +a
f=$(mktemp) || exit 1
if command -v curl >/dev/null 2>&1; then curl -fsSL "'"$url"'" -o "$f"
elif command -v wget >/dev/null 2>&1; then wget -qO "$f" "'"$url"'"
else echo "bootstrap-remote: need curl or wget on the host" >&2; false; fi &&
bash "$f" </dev/null; rc=$?; rm -f "$f"; exit $rc'
