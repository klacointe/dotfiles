#!/usr/bin/env bash
# Startup hook: re-run retitle.sh every POLL_SECONDS (default 2) so a tab is renamed as soon as
# you start a program in it (herdr does not emit a hook event for that).
#
# Lifecycle (herdr startup hooks are one-shot, so this is deliberately self-limiting):
#   - single instance: a lock file makes extra copies exit immediately
#   - tolerates a slow herdr restart: stops only after GRACE_SECONDS (default 120) without a working herdr
#     server, or on TERM/INT/HUP
#   - never leaves a child behind: the sleep is waited on and killed in the trap
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
herdr_bin="${HERDR_BIN_PATH:-herdr}"
state="${HERDR_PLUGIN_STATE_DIR:-$HOME/.cache/herdr-tab-titles}"
interval="${POLL_SECONDS:-2}"
grace="${GRACE_SECONDS:-120}"
mkdir -p "$state"

exec 8>"$state/poll.lock"
flock -n 8 || exit 0          # already polling
echo $$ >"$state/poll.pid"

sleeper=""
cleanup() {
  [ -n "$sleeper" ] && kill "$sleeper" 2>/dev/null
  rm -f "$state/poll.pid"
  exit 0
}
trap cleanup TERM INT HUP EXIT

down_since=""
while true; do
  if "$herdr_bin" workspace list >/dev/null 2>&1; then
    down_since=""
    bash "$here/retitle.sh" >/dev/null 2>&1
  else
    [ -z "$down_since" ] && down_since=$SECONDS
    [ $((SECONDS - down_since)) -ge "$grace" ] && break   # server is gone: stop
  fi
  sleep "$interval" &
  sleeper=$!
  wait "$sleeper"
  sleeper=""
done
