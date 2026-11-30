#!/usr/bin/env bash
# Startup hook: run report.sh every INTERVAL seconds (values expire after 20s, so they vanish if this dies).
#
# Lifecycle (herdr startup hooks are one-shot, so this is deliberately self-limiting):
#   - single instance: a lock file makes extra copies exit immediately
#   - tolerates a slow herdr restart: it only stops after GRACE_SECONDS (default 120) without a
#     working herdr server, not after a few failed checks
#   - never leaves a child behind: the sleep is waited on and killed in the trap
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
herdr_bin="${HERDR_BIN_PATH:-herdr}"
state="${HERDR_PLUGIN_STATE_DIR:-$HOME/.cache/herdr-agent-meta}"
interval="${INTERVAL:-5}"
grace="${GRACE_SECONDS:-120}"
mkdir -p "$state"

exec 8>"$state/loop.lock"
flock -n 8 || exit 0          # already looping
echo $$ >"$state/loop.pid"

sleeper=""
cleanup() {
  [ -n "$sleeper" ] && kill "$sleeper" 2>/dev/null
  rm -f "$state/loop.pid"
  exit 0
}
trap cleanup TERM INT HUP EXIT

down_since=""
while true; do
  if "$herdr_bin" workspace list >/dev/null 2>&1; then
    down_since=""
    bash "$here/report.sh" >/dev/null 2>&1
  else
    [ -z "$down_since" ] && down_since=$SECONDS
    [ $((SECONDS - down_since)) -ge "$grace" ] && break   # server is gone: stop
  fi
  sleep "$interval" &
  sleeper=$!
  wait "$sleeper"
  sleeper=""
done
