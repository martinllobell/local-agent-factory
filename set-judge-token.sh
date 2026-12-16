#!/usr/bin/env bash
# Saves the Claude token the factory's judge uses, then checks that Claude answers through the factory.
# Run it in your own terminal: it asks for the token without showing it. Needs Claude Code on the host
# (for `claude setup-token`) and the factory's container running.
set -euo pipefail
here="$(dirname "$(readlink -f "$0")")"
f="$here/docker/secrets/claude-token"
mkdir -p "$(dirname "$f")" && chmod 700 "$(dirname "$f")"
echo "Step 1: claude setup-token. It opens a browser login and prints a long-lived token."
echo "        Copy that token when it appears."
echo
claude setup-token
echo
read -rsp "Step 2: paste the token here (it won't show) and press Enter: " t
echo
case "$t" in
  sk-ant-*) ;;
  *) echo "That doesn't look like a Claude token. Nothing saved."; exit 1 ;;
esac
( umask 077 && printf '%s' "$t" > "$f" )
unset t
echo "Saved in $f (readable only by your user; agents in the sandbox can't read it)."
echo
echo "Step 3: checking that Claude answers from inside the factory…"
cd "$here/docker" && docker compose exec -T factory factory judge
