#!/usr/bin/env bash
# Watchdog for one unattended factory project. No model, no tokens: plain checks every 2 minutes.
# - model service down (only if FACTORY_MODEL_SERVICE is set) -> restart it, at most 3 times
# - day run stuck at a question    -> answer q, then relaunch the same project in night mode
# - run ended but not "done"       -> relaunch in night mode (at most 4 times)
# - run "done"                     -> write DONE and exit
# - agent processes older than the limit -> killed (servers that escaped the factory's reaper)
# - no activity for too long, container gone, too many relaunches -> write ESCALATE and exit
# Usage: scripts/night-watchdog.sh <project>
# Environment:
#   FACTORY_MODEL_SERVICE  systemd user unit of your model server (default: none, not checked)
#   FACTORY_STALL_MIN      minutes without activity that count as stuck (default 45; raise it with FACTORY_TIME_SCALE)
# Status: watchdog.status and watchdog.log in the repository root (gitignored).
set -u
P="${1:?Usage: $0 <project>}"
case "$P" in *[!a-z0-9_-]*) echo "invalid project name: $P"; exit 2 ;; esac
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
LOG="$ROOT/watchdog.log"
STATUS="$ROOT/watchdog.status"
SERVICE="${FACTORY_MODEL_SERVICE:-}"
STALL_MIN="${FACTORY_STALL_MIN:-45}"
PANE="factory:1.3"
MAX_RELAUNCH=4
relaunches=0; model_restarts=0; launched_at=0

log() { echo "$(date '+%F %T') $*" >> "$LOG"; }
finish() { echo "$1" > "$STATUS"; log "$1"; exit 0; }
dc() { (cd "$ROOT/docker" && docker compose exec -T factory "$@") 2>/dev/null; }

echo "RUNNING since $(date '+%F %T')" > "$STATUS"
log "watchdog start for $P"

while true; do
  # 1. model service
  if [ -n "$SERVICE" ] && ! systemctl --user is-active --quiet "$SERVICE"; then
    model_restarts=$((model_restarts + 1))
    [ "$model_restarts" -gt 3 ] && finish "ESCALATE: $SERVICE down, 3 restarts did not hold"
    log "$SERVICE not active, restart #$model_restarts"
    systemctl --user reset-failed "$SERVICE"; systemctl --user start "$SERVICE"
  fi

  # 2. container
  if [ -z "$(cd "$ROOT/docker" && docker compose ps --status running -q factory 2>/dev/null)" ]; then
    finish "ESCALATE: factory container is not running"
  fi

  # 3. leaked agent processes: no agent step lasts this long, so an older one was left behind
  leaked="$(dc sh -c "ps -o pid=,etimes= -u agent 2>/dev/null | awk '\$2 > $((STALL_MIN * 60)) {print \$1}'" | tr '\n' ' ')"
  if [ -n "${leaked// /}" ]; then
    log "killing leaked agent processes: $leaked"
    dc sh -c "kill -9 $leaked"
  fi

  # 4. run state
  st="$(dc python3 -c "
import json; d = json.load(open('/state/$P/state.json'))
print(int(bool(d.get('night'))), int(d.get('question') is not None), d.get('phase', '?'))")"
  read -r night question phase <<< "${st:-0 0 ?}"
  alive="$(dc sh -c "pgrep -f 'factory (run|night) $P' >/dev/null && echo 1 || echo 0")"

  if [ "$alive" = "1" ]; then
    if [ "$night" = "0" ] && [ "$question" = "1" ]; then
      log "day run waiting for an answer: stopping it to relaunch in night mode"
      dc tmux send-keys -t "$PANE" q Enter
    else
      # shellcheck disable=SC2016  # expanded inside the container, not here
      age="$(dc sh -c 'echo $(( $(date +%s) - $(stat -c %Y /state/activity.log) ))')"
      if [ "${age:-0}" -gt $((STALL_MIN * 60)) ]; then
        finish "ESCALATE: run alive but no activity for $((age / 60)) min (phase: $phase)"
      fi
    fi
  else
    [ "$phase" = "done" ] && finish "DONE: run of $P finished"
    # give a fresh launch a minute to write its state
    if [ $(( $(date +%s) - launched_at )) -gt 90 ]; then
      relaunches=$((relaunches + 1))
      [ "$relaunches" -gt "$MAX_RELAUNCH" ] && finish "ESCALATE: run keeps ending (last phase: $phase)"
      log "run not alive (phase: $phase), launching night mode, #$relaunches"
      dc tmux send-keys -t "$PANE" "factory night $P" Enter
      launched_at="$(date +%s)"
    fi
  fi
  sleep 120
done
