# release-queue

A herdr plugin: the production apps with a pending release, in the pinned `releases` space.

- **Tag not deployed**: the latest GitHub release is not the tag in production.
- **Tag not deployable**: same, but no image has that tag in ECR, usually because the CI job that sets it failed or is
  still running. No `deploy` here, and `↵` opens the failed job.
- **Release PR open**: a release-please PR (label `autorelease: pending`) is open.

An app with a tag and a PR is listed once, under its tag, with its PR. The list is read-only: it never merges or
deploys. Repos with no production app (libraries, docker images) are not listed, and an app deployed from a branch is
only checked for a release PR, since it has no tag to compare.

## Where the data comes from

- Production tags: the caches cockpit fills from Backstage, `monitor.json` or `deployed-apps.json` in
  `~/.cache/cockpit`, whichever is newer. Cockpit only refreshes them while a Claude session runs, so the title bar
  shows their age and a warning appears after 30 minutes. A change is picked up within a second.
- Releases and PRs: one GitHub query through `gh`, every 5 minutes (`RELEASE_QUEUE_REFRESH`, in seconds).
- Images: `aws ecr describe-images`, only for apps with an undeployed release, with the shell's AWS credentials (region
  `RELEASE_QUEUE_ECR_REGION`, `eu-west-1` by default). The CI job (`docker_tag_release`, `tag_release`, or `docker_tag`
  where CI creates the release) decides instead for CDN apps, which have no image, and when AWS does not answer: a
  warning then suggests `aws sso login`.
- Backstage's address: `RELEASE_QUEUE_BACKSTAGE`, else the host of the `backstage` MCP server in `~/.claude.json`.

## Keys

| Key | Action |
|---|---|
| `prefix+shift+v` | focus the releases space, starting the list if needed (herdr key) |
| `↵` / `o` | open the release (tag not deployed) or the release PR |
| `d` | tag not deployed: open Backstage's Ship board with the production deploy filled in, to confirm there |
| `y` | copy the link `↵` opens |
| `j` / `k`, `↑` / `↓`, `g` / `G` | move |
| `/` | filter (`↵` keeps it, `Esc` clears it) |
| `R` (or `ctrl+r`) | refresh from GitHub |
| `?` | show / hide the legend |
| `w` | reload the list (picks up code changes) |
| `q` | quit |

Mouse: click selects, double-click or right-click opens, the wheel moves, the buttons and the link under "This app" are clickable.

The look is the review queue's (`../review-queue/ui.py`): change both together.

`python3 ui.py --json` prints the list, to check it outside herdr.
