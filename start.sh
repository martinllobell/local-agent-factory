#!/usr/bin/env bash
# Brings the factory up (sealed or online) and attaches to its screen. Run it from a terminal.
# Usage: ./start.sh [sealed|online]
# Settings come from docker/.env (copy docker/.env.example). Optional, host-side only:
#   FACTORY_MODEL_START  a command that starts your model server, run before the factory comes up
#   FACTORY_MODEL_CHECK  a URL that answers when the model server is up (default http://localhost:1234/v1/models)
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")/docker" || exit 1

amber=$'\e[38;5;214m'; red=$'\e[31m'; dim=$'\e[2m'; off=$'\e[0m'
pause_exit() { echo; read -r -p "Press Enter to close" _; exit "${1:-1}"; }
# One value from docker/.env; the environment wins.
setting() {
  local from_env="${!1:-}"
  if [ -n "$from_env" ]; then printf '%s' "$from_env"; return; fi
  [ -f .env ] && sed -n "s/^$1=//p" .env | tail -1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/"
}

want="${1:-}"
case "$want" in ""|sealed|online) ;; *) echo "Usage: $0 [sealed|online]"; exit 2 ;; esac

echo "${amber}Factory${off} ${dim}· local sandbox with Pi and a local model${off}"
echo
if ! docker info >/dev/null 2>&1; then
  echo "${red}Docker doesn't answer.${off} Start it and run this again."
  pause_exit 1
fi

model_start="$(setting FACTORY_MODEL_START)"
if [ -n "$model_start" ]; then
  echo "Starting the model: $model_start"
  bash -c "$model_start" || echo "${red}The model didn't start.${off} The factory opens anyway; a run waits for it."
fi
model_check="$(setting FACTORY_MODEL_CHECK)"
model_check="${model_check:-http://localhost:1234/v1/models}"
if curl -sf -m 3 "$model_check" >/dev/null; then
  echo "Model server: ok"
else
  echo "Model server: ${red}no answer on ${model_check}${off}. The factory opens anyway; a run waits for it."
fi

mkdir -p ../projects secrets && chmod 700 secrets
running="$(docker compose ps --status running -q factory 2>/dev/null)"
current=""
[ -n "$running" ] && current="$(docker compose exec -T factory printenv FACTORY_MODE 2>/dev/null | tr -d '\r')"

if [ -n "$running" ] && { [ -z "$want" ] || [ "$want" = "$current" ]; }; then
  echo "The factory was already running (${current:-sealed}): connecting you."
else
  if [ -n "$running" ]; then
    # shellcheck disable=SC2016  # expanded inside the container, not here
    busy="$(docker compose exec -T factory bash -c 'for f in /state/*/state.json; do jq -r ".phase" "$f"; done' 2>/dev/null \
            | grep -v -E '^(done|stopped|cut|$)' | head -1)"
    if [ -n "$busy" ]; then
      echo "${red}A run is in progress (${busy}).${off} Switching to ${want} restarts the sandbox and cuts it."
      echo "It can be resumed later with factory run."
      read -r -n 1 -p "Switch anyway? [y/N] " ok; echo
      [ "${ok:-n}" = "y" ] || { echo "Keeping ${current}."; want="$current"; }
    fi
  fi
  if [ -z "$want" ]; then
    echo
    echo "Network mode:"
    echo "  [1] sealed: the sandbox only reaches the model and Claude's API (recommended)"
    echo "  [2] online: internet AND your local network (to install dependencies)"
    read -r -t 10 -n 1 -p "Choose (sealed in 10 s): " mode || true
    echo
    want=sealed; [ "${mode:-1}" = "2" ] && want=online
  fi
  files=(-f compose.yml)
  [ "$want" = "online" ] && files+=(-f compose.online.yml)
  echo "Bringing the environment up in ${want} mode…"
  if ! docker compose "${files[@]}" up -d --build --remove-orphans; then
    echo "${red}Couldn't start the container.${off}"
    pause_exit 1
  fi
fi

docker compose exec -it factory /opt/factory/bin/attach

echo
echo "You left the view. The factory keeps working in the background."
read -r -n 1 -p "[Enter] leave it running · [s] shut the factory down: " k
echo
if [ "${k:-}" = "s" ]; then
  docker compose down
  echo "Shut down."
fi
