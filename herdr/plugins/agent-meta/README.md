# agent-meta

A herdr plugin that reports `$project`, `$branch` and `$ticket` on every agent pane, for the agent rows of the
sidebar (`[ui.sidebar.agents.rows_by_agent]` in `herdr/config.toml`).

## Why it exists

The sidebar can only show what is reported on a pane. Cockpit's combined `$work` row didn't give the project, branch
and Linear issue on separate lines, so `report.sh` computes them from the pane's git checkout:

| Token | Value |
|---|---|
| `$project` | git repo name |
| `$branch` | current branch |
| `$ticket` | Linear key found in the branch name (`feat/pla-4293-x` -> `PLA-4293`) |

Values are reported with a 20s expiry, so they disappear when nothing refreshes them.

## How it works

- `loop.sh` is a startup hook. It runs `report.sh` every 5s. It takes a lock (single instance) and stops only
  after 120s without a working herdr server, so a slow restart doesn't kill it.
- `report.sh` also runs on `pane.agent_detected`, so a new agent gets its rows at once.

## Install

`make symlinks` links it with the other local plugins (`herdr plugin link ~/dotfiles/herdr/plugins/agent-meta`).
After changing `herdr-plugin.toml`, run that link command again.
