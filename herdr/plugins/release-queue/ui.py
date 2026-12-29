#!/usr/bin/env python3
"""Release queue TUI (stdlib curses, no dependencies).

Production apps with a pending release: the latest GitHub release is not the tag in production, or a release-please
PR is open. Read-only: it opens pages and copies links, it never merges or deploys.
`ui.py --json` prints the rows instead of drawing them.
"""
import base64
import curses
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import quote, urlencode, urlsplit

OWNER = os.environ.get("RELEASE_QUEUE_OWNER", "WTTJ")
REFRESH = int(os.environ.get("RELEASE_QUEUE_REFRESH", "300"))
ECR_REGION = os.environ.get("RELEASE_QUEUE_ECR_REGION", "eu-west-1")
STALE = 30 * 60   # production data older than this is flagged
CACHE = os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache"))
GITHUB_CACHE = os.path.join(CACHE, "release-queue.json")
# What runs in production, as cockpit last read it from Backstage; the most recent of the two is used.
PROD_FILES = [os.path.join(CACHE, "cockpit", f) for f in ("monitor.json", "deployed-apps.json")]
VERSION_RE = re.compile(r"^v?(\d+(?:\.\d+)*)")
TITLE_RE = re.compile(r"\brelease\s+(.+)$")
GROUPS = (("deploy", "Tag not deployed"), ("blocked", "Tag not deployable"), ("pr", "Release PR open"))
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
# ncurses merges a press and a release that arrive together (a touchpad tap) into a click
LEFT = curses.BUTTON1_PRESSED | curses.BUTTON1_CLICKED | curses.BUTTON1_DOUBLE_CLICKED
I_ROCKET, I_PR, I_WARN, I_OK, I_SYNC, I_FILTER = "\uf135", "\uf407", "\uf071", "\uf00c", "\uf021", "\uf0b0"
I_LINK, I_COPY, I_GLOBE = "\uf0c1", "\uf0c5", "\uf0ac"
# Same look as the review queue (../review-queue/ui.py). SEL is a marker bit put() turns into a dark-grey background
# that keeps the foreground colours; REVIEW_QUEUE_SEL_BG (256-colour index) changes the grey of both lists.
SEL = curses.A_PROTECT
SEL_BG = int(os.environ.get("REVIEW_QUEUE_SEL_BG", "238"))
PANEL_H = 6   # detail panel above the footer: rule, title, link, status, buttons, spacer
HINTS_APP = (("↵ o", "open"), ("d", "deploy"), ("y", "copy"))
HINTS_LIST = (("/", "filter"), ("R", "refresh"), ("w", "reload"), ("?", "legend"), ("q", "quit"))


def seconds_since(iso):
    return (datetime.now(timezone.utc) - datetime.fromisoformat(iso.replace("Z", "+00:00"))).total_seconds()


def short(secs):
    secs = max(0, secs)
    if secs < 3600:
        return f"{int(secs // 60)}m"
    return f"{int(secs // 3600)}h" if secs < 86400 else f"{int(secs // 86400)}d"


def load_prod():
    """(apps, time in epoch seconds) from the most recent cockpit cache; ([], 0) when there is none."""
    best = ([], 0)
    for path in PROD_FILES:
        try:
            with open(path) as f:
                doc = json.load(f)
            if doc.get("env", "production") != "production" or not doc["apps"] or doc["at"] / 1000 <= best[1]:
                continue
            apps = [{"id": a["id"], "name": a.get("name") or a["id"].removesuffix("-production"),
                     "repo": a["repo"].rstrip("/").removesuffix(".git").split("/")[-1], "tag": a.get("tag") or "",
                     "deployed_at": a.get("deployedAt")}
                    for a in doc["apps"] if a.get("repo")]
            best = (apps, doc["at"] / 1000)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return best


def prod_mtimes():
    return tuple(os.stat(p).st_mtime if os.path.exists(p) else 0 for p in PROD_FILES)


def tag_job(commit):
    """{"name", "state": ok | failed | waiting, "url"}: the CI job that puts a release's tag on its image or bundle,
    which runs after the git tag exists. It decides for apps with no image in ECR (CDN) or when AWS does not answer.
    The commit's overall status does not say it: a vulnerability scan often fails on a release that deploys fine."""
    rollup = (commit or {}).get("statusCheckRollup") or {}
    jobs = {}
    for c in (rollup.get("contexts") or {}).get("nodes") or []:
        name = (c.get("context") or c.get("name") or "").removeprefix("ci/circleci: ")
        jobs[name] = (c.get("state") or c.get("conclusion") or "PENDING", c.get("targetUrl") or c.get("detailsUrl"))
    # docker_tag also runs on main, before the release: it only counts where create_release makes the release itself.
    names = ["docker_tag_release", "tag_release"] + ["docker_tag"] * ("create_release" in jobs)
    name = next((n for n in names if n in jobs), None)
    if not name:
        return {"name": "tag job", "state": "waiting", "url": None}
    result, url = jobs[name]
    state = "ok" if result == "SUCCESS" else "waiting" if result in ("PENDING", "EXPECTED") else "failed"
    return {"name": name, "state": state, "url": url}


def fetch_github(repos):
    """({repo: {"latest", "releases", "prs"}}, warning) for every repo, in one GraphQL query."""
    repos = sorted(set(repos), key=str.lower)
    parts = [f"""r{i}: repository(owner: {json.dumps(OWNER)}, name: {json.dumps(r)}) {{
      latestRelease {{ tagName publishedAt url tagCommit {{ statusCheckRollup {{ contexts(first: 100) {{ nodes {{
        ... on StatusContext {{ context state targetUrl }} ... on CheckRun {{ name conclusion detailsUrl }} }} }} }} }} }}
      releases(first: 30, orderBy: {{field: CREATED_AT, direction: DESC}}) {{ nodes {{ tagName isDraft isPrerelease }} }}
      pullRequests(states: OPEN, labels: ["autorelease: pending"], first: 10,
                   orderBy: {{field: UPDATED_AT, direction: DESC}}) {{ nodes {{ number title url createdAt }} }}
    }}""" for i, r in enumerate(repos)]
    run = subprocess.run(["gh", "api", "graphql", "-f", "query={" + "\n".join(parts) + "}"],
                         capture_output=True, text=True, timeout=90)
    try:   # one unreadable repo makes gh fail, but the answer still holds the others
        data = json.loads(run.stdout)["data"]
    except (ValueError, KeyError):
        data = None
    if not data:
        raise RuntimeError((run.stderr.strip() or "no answer from GitHub").splitlines()[0])
    found, missing = {}, []
    for i, r in enumerate(repos):
        node = data.get(f"r{i}")
        if not node:
            missing.append(r)
            continue
        latest = node["latestRelease"]
        if latest:
            latest["job"] = tag_job(latest.pop("tagCommit", None))
        found[r.lower()] = {"latest": latest, "prs": node["pullRequests"]["nodes"],
                            "releases": [n["tagName"] for n in node["releases"]["nodes"]
                                         if not n["isDraft"] and not n["isPrerelease"]]}
    return found, f"not readable on GitHub: {', '.join(missing)}" if missing else None


_in_ecr = set()   # (app, tag) already seen in ECR: not asked again


def in_ecr(app, tag):
    """True / False when the app's ECR repository has / lacks the tag, None when it has no repository there."""
    if (app, tag) in _in_ecr:
        return True
    run = subprocess.run(["aws", "ecr", "describe-images", "--region", ECR_REGION, "--repository-name", app,
                          "--image-ids", f"imageTag={tag}", "--output", "json"], capture_output=True, text=True,
                         timeout=30, env={**os.environ, "AWS_PAGER": ""})
    if run.returncode == 0:
        _in_ecr.add((app, tag))
        return True
    if "ImageNotFoundException" in run.stderr:
        return False
    if "RepositoryNotFoundException" in run.stderr:
        return None
    raise RuntimeError((run.stderr.strip() or "aws failed").splitlines()[-1])


def check_images(apps, github):
    """Set github[repo]["ecr"][app] for each app with an undeployed release; returns a warning, or None."""
    todo = []
    for app in apps:
        gh = github.get(app["repo"].lower()) or {}
        tag = (gh.get("latest") or {}).get("tagName") or ""
        if not_deployed(app["tag"], tag):
            todo.append((gh.setdefault("ecr", {}), app["name"], tag))
    error = None
    with ThreadPoolExecutor(8) as pool:
        for (found, name, _), answer in [(t, pool.submit(in_ecr, t[1], t[2])) for t in todo]:
            try:
                found[name] = answer.result()
            except (OSError, RuntimeError, subprocess.SubprocessError) as e:
                error = f"ECR not checked, relying on CI (aws sso login?): {str(e)[:70]}"
    return error


def fetch(apps):
    """(github data completed with ECR's answers, warning)."""
    github, warning = fetch_github([a["repo"] for a in apps])
    return github, check_images(apps, github) or warning


def not_deployed(tag, latest):
    """True when `latest` should replace `tag` in production. An app deployed from a branch has no version to compare;
    a production tag above the latest release (a data race during a deploy) is not pending either."""
    deployed, released = VERSION_RE.match(tag), VERSION_RE.match(latest)
    if not deployed or not released or tag == latest:
        return False
    old, new = ([int(n) for n in m.group(1).split(".")] for m in (deployed, released))
    return new >= old


def pending(apps, github):
    """Rows of the list: one per app with an undeployed release or an open release PR."""
    rows = []
    for app in apps:
        gh = github.get(app["repo"].lower())
        if not gh:
            continue
        latest = gh["latest"] or {}
        tag = latest.get("tagName") or ""
        deploy = not_deployed(app["tag"], tag)
        job = latest.get("job") or {"name": "tag job", "state": "waiting", "url": None}
        ecr = gh.get("ecr", {}).get(app["name"])
        ready = job["state"] == "ok" if ecr is None else ecr
        if not deploy and not gh["prs"]:
            continue
        behind = gh["releases"].index(app["tag"]) if deploy and app["tag"] in gh["releases"] else None
        rows.append({**app, "group": "pr" if not deploy else "deploy" if ready else "blocked",
                     "latest": tag, "job": job, "ecr": ecr, "release_url": latest.get("url"),
                     "behind": behind, "since": latest.get("publishedAt") if deploy else gh["prs"][0]["createdAt"],
                     "prs": gh["prs"]})
    return sorted(rows, key=lambda r: ([g for g, _ in GROUPS].index(r["group"]), r["name"]))


def job_text(row):
    """Why a blocked release cannot be deployed."""
    state = {"failed": "failed", "ok": "passed"}.get(row["job"]["state"], "not finished")
    return ("not in ECR, " if row["ecr"] is False else "") + f"{row['job']['name']} {state}"


def pr_version(pr):
    m = TITLE_RE.search(pr["title"])
    return m.group(1) if m else pr["title"]


def job_failed(row):
    return row["group"] == "blocked" and row["job"]["state"] == "failed" and bool(row["job"]["url"])


def primary_url(row):
    """What open and copy act on: the release to deploy, the failed job of a blocked one, else the release PR."""
    if row["group"] == "pr":
        return row["prs"][0]["url"]
    return row["job"]["url"] if job_failed(row) else row["release_url"]


def backstage_url():
    """Backstage's origin: RELEASE_QUEUE_BACKSTAGE, else the host of the backstage MCP server Claude Code uses (an
    internal name, so it is not written in this repo). None when neither is set."""
    if os.environ.get("RELEASE_QUEUE_BACKSTAGE"):
        return os.environ["RELEASE_QUEUE_BACKSTAGE"].rstrip("/")
    try:
        with open(os.path.expanduser("~/.claude.json")) as f:
            url = urlsplit(json.load(f)["mcpServers"]["backstage"]["url"])
        return f"{url.scheme}://{url.netloc}"
    except (OSError, ValueError, KeyError, TypeError):
        return None


BACKSTAGE = backstage_url()


def deploy_url(row):
    """Ship board page with its production deploy dialog filled in for the pending tag; nothing is deployed until it is
    confirmed there. None when there is no tag to deploy."""
    if row["group"] != "deploy" or not BACKSTAGE:
        return None
    return f"{BACKSTAGE}/ship/production?" + urlencode({"deploy": row["id"], "tag": row["latest"]}, quote_via=quote)


def report_caption(rows):
    """Counts under the space's name: the $rel_deploy and $rel_pr tokens of the sidebar rows in config.toml.
    They expire if this UI stops refreshing."""
    herdr, ws = os.environ.get("HERDR_BIN_PATH", "herdr"), os.environ.get("HERDR_WORKSPACE_ID")
    if not ws:
        return
    deploy = sum(1 for r in rows if r["group"] == "deploy")
    prs = sum(1 for r in rows if r["prs"])
    cmd = [herdr, "workspace", "report-metadata", ws, "--source", "user:release-queue", "--ttl-ms", str(REFRESH * 2000)]
    for name, value in (("rel_deploy", f"{I_ROCKET} {deploy} to deploy" if deploy else None),
                        ("rel_pr", f"{I_PR} {prs} release PR{'s' * (prs > 1)}" if prs else None)):
        cmd += ["--token", f"{name}={value}"] if value else ["--clear-token", name]
    try:
        subprocess.run(cmd, capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass   # a missing caption must never break the list


class State:
    def __init__(self):
        self.apps, self.prod_at = [], 0
        self.github, self.rows = {}, []
        self.loading, self.updated, self.error = False, None, None
        self.mtimes = None
        self.filter, self.typing = "", False
        self.sel, self.top = None, 0
        self.msg, self.msg_at, self.msg_ok = "", 0.0, True
        self.legend = True
        try:
            with open(GITHUB_CACHE) as f:
                self.github = json.load(f)
        except (OSError, ValueError):
            pass
        self.reload_prod()

    def reload_prod(self):
        """Read cockpit's cache again when it changed, so a deployed app leaves the list without waiting for GitHub."""
        mtimes = prod_mtimes()
        if mtimes == self.mtimes:
            return
        self.mtimes = mtimes
        apps, at = load_prod()
        if apps:   # else keep the last good list
            self.apps, self.prod_at = apps, at
        self.compute()

    def compute(self):
        self.rows = pending(self.apps, self.github)
        threading.Thread(target=report_caption, args=(self.rows,), daemon=True).start()

    def refresh(self):
        if self.loading or not self.apps:
            return
        self.loading = True
        threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self):
        try:
            self.github, self.error = fetch(self.apps)
            self.updated = datetime.now()
            self.compute()
            with open(GITHUB_CACHE, "w") as f:
                json.dump(self.github, f)
        except Exception as e:   # keep showing the previous list
            self.error = f"GitHub failed, showing the last list: {str(e)[:80]}"
        finally:
            self.loading = False

    def visible(self):
        q = self.filter.lower()
        return [r for r in self.rows if q in f'{r["name"]} {r["repo"]} {r["latest"]}'.lower()]

    def flash(self, text, ok=True):
        self.msg, self.msg_at, self.msg_ok = text, time.time(), ok


def main(stdscr):
    curses.curs_set(0)
    curses.use_default_colors()
    curses.mousemask(curses.ALL_MOUSE_EVENTS)
    curses.mouseinterval(0)
    sel_ok = curses.COLORS >= 256
    if sel_ok:   # pair 10 = default foreground on grey; 11..14 = the four colours on grey
        curses.init_pair(10, -1, SEL_BG)
    for i, c in enumerate((curses.COLOR_CYAN, curses.COLOR_YELLOW, curses.COLOR_GREEN, curses.COLOR_RED), start=1):
        curses.init_pair(i, c, -1)
        if sel_ok:
            curses.init_pair(10 + i, c, SEL_BG)
    CYAN, YEL, GREEN, RED = (curses.color_pair(i) for i in range(1, 5))
    DIM, BOLD = curses.A_DIM, curses.A_BOLD
    ICONS = {"deploy": (I_ROCKET, YEL), "blocked": (I_WARN, RED), "pr": (I_PR, CYAN)}
    st = State()
    st.refresh()
    next_refresh = time.time() + REFRESH
    last_click = (None, 0.0)

    def put(y, x, text, attr=0):
        h, w = stdscr.getmaxyx()
        if attr & SEL:
            attr &= ~SEL
            if sel_ok:
                attr = (attr & ~curses.A_COLOR) | curses.color_pair(10 + curses.pair_number(attr))
            else:
                attr |= curses.A_REVERSE
        if 0 <= y < h and 0 <= x < w:
            try:
                stdscr.addnstr(y, x, text, w - x, attr)
            except curses.error:
                pass   # the bottom-right cell

    def open_app(r):
        webbrowser.open(primary_url(r))
        st.flash(f"opened in browser: {r['name']} " + ("release PR" if r["group"] == "pr" else r["job"]["name"] if job_failed(r) else "release"))

    def deploy_prod(r):
        url = deploy_url(r)
        if url:
            webbrowser.open(url)
        st.flash(f"confirm in Backstage: {r['name']} {r['latest']} to production" if url
                 else "no tag to deploy: merge the release PR first" if r["group"] == "pr"
                 else f"{r['latest']} is not deployable: {job_text(r)}" if r["group"] == "blocked" else "Backstage URL unknown",
                 ok=bool(url))

    def copy_link(r):
        url = primary_url(r).encode()
        try:
            subprocess.run(["xclip", "-selection", "clipboard"], input=url, timeout=3, check=True)
        except (OSError, subprocess.SubprocessError):   # no xclip: ask the terminal to set the clipboard (OSC 52)
            os.write(1, b"\x1b]52;c;" + base64.b64encode(url) + b"\x07")
        st.flash(f"link copied: {r['name']}")

    def age_attr(iso):
        secs = seconds_since(iso)
        return GREEN if secs < 3600 else DIM if secs < 3 * 86400 else YEL if secs < 7 * 86400 else RED

    def draw_legend(width):
        """Coloured legend, grouped by meaning; trailing groups are dropped when the pane is narrow."""
        def label(text):
            return (f" {text} ", BOLD | SEL)
        groups = [[label("age"), ("  ", 0), ("< 1h", GREEN), ("   ", 0), ("< 3d", DIM), ("   ", 0), ("< 7d", YEL),
                   ("   ", 0), ("older", RED)],
                  [label("versions"), ("  ", 0), ("production", DIM), ("  →  ", DIM), ("pending", BOLD)]]
        x = 1
        for n, group in enumerate(groups):
            seg = ([("  │  ", DIM)] if n else []) + group
            if x + sum(len(t) for t, _ in seg) > width - 2:
                break
            for text, attr in seg:
                put(1, x, text, attr)
                x += len(text)

    while True:
        st.reload_prod()
        if time.time() >= next_refresh or (not st.updated and not st.loading and not st.error):
            st.refresh()
            next_refresh = time.time() + REFRESH
        h, w = stdscr.getmaxyx()
        rows = st.visible()
        ids = [r["id"] for r in rows]
        if st.sel not in ids:
            st.sel = ids[0] if ids else None
        cur = ids.index(st.sel) if ids else 0
        row = rows[cur] if rows else None
        panel_h = PANEL_H if row and h >= 22 else 0

        # Lines of the list: a (kind, title) header per group, then its apps as indexes into `rows`.
        lines = []
        for kind, title in GROUPS:
            group = [i for i, r in enumerate(rows) if r["group"] == kind]
            if group:
                lines += [(kind, f"{title} ({len(group)})")] + group
        body = max(1, h - 3 - panel_h)
        if rows:
            at = lines.index(cur)
            st.top = min(st.top, at - 1 if isinstance(lines[at - 1], tuple) else at)
            st.top = max(st.top, at - body + 1)
        st.top = max(0, min(st.top, len(lines) - body))

        stdscr.erase()
        hot = []   # buttons drawn this frame: (y, x0, x1, what a click does)
        spin = SPIN[int(time.time() * 8) % len(SPIN)]
        age = time.time() - st.prod_at

        # title bar: icon block + name on the left, counts and refresh state on the right
        put(0, 0, " " * w, SEL)
        put(0, 1, f" {I_ROCKET} ", CYAN | BOLD | curses.A_REVERSE)
        put(0, 5, "  releases  ", BOLD | curses.A_REVERSE)
        wide = w >= 100
        sep = ("  │  ", DIM)
        ndeploy, nprs = sum(1 for r in st.rows if r["group"] == "deploy"), sum(1 for r in st.rows if r["prs"])
        segs = [(f"{I_ROCKET}  ", YEL | BOLD), (f"{ndeploy}" + (" to deploy" if wide else ""), BOLD), sep,
                (f"{I_PR}  ", CYAN | BOLD), (f"{nprs}" + (" release PRs" if wide else ""), BOLD), sep]
        nblocked = sum(1 for r in st.rows if r["group"] == "blocked")
        if nblocked:
            segs[3:3] = [(f"{I_WARN}  ", RED | BOLD), (f"{nblocked}" + (" not deployable" if wide else ""), BOLD), sep]
        if st.prod_at and wide:
            segs += [(f"production {short(age)} ago", YEL if age > STALE else DIM), sep]
        segs.append((f"{spin} refreshing " if st.loading else f"{I_SYNC}  {st.updated:%H:%M} " if st.updated else "cached ", DIM))
        x = max(18, w - sum(len(t) for t, _ in segs) - 1)
        for text, attr in segs:
            put(0, x, text, attr | SEL)
            x += len(text)

        if st.filter or st.typing:
            put(1, 1, f"{I_FILTER} {st.filter}{'▏' if st.typing else ''}", YEL | BOLD)
        elif st.error:
            put(1, 1, f"{I_WARN} {st.error}", RED)
        elif not st.apps:
            put(1, 1, f"{I_WARN} no production data: cockpit's monitor has not read Backstage yet", RED)
        elif age > STALE:
            put(1, 1, f"{I_WARN} production data is {short(age)} old: cockpit refreshes it while a Claude session runs", YEL)
        elif st.legend:
            draw_legend(w)
        else:
            put(1, 1, "? legend", DIM)

        nw = max([len(r["name"]) for r in rows] or [0])
        vw = max([len(r["tag"]) for r in rows] or [0])
        for n, line in enumerate(lines[st.top: st.top + body]):
            y = 2 + n
            if isinstance(line, tuple):
                icon, col = ICONS[line[0]]
                label = f" {icon}  {line[1]} "
                put(y, 1, label, BOLD | col)
                put(y, 1 + len(label), "─" * max(0, w - len(label) - 3), DIM)
                continue
            r = rows[line]
            rev = SEL if line == cur else 0
            if rev:
                put(y, 0, " " * w, rev)
            tagged = r["group"] != "pr"   # a release exists: deployable or blocked
            put(y, 1, "▶" if rev else " ", GREEN | rev)
            put(y, 3, ICONS[r["group"]][0], ICONS[r["group"]][1] | rev)
            pr = r["prs"][0] if r["prs"] else None
            cells = [(r["name"].ljust(nw), CYAN | BOLD), (short(seconds_since(r["since"])).rjust(3), age_attr(r["since"])),
                     (r["tag"].ljust(vw), DIM), ("→", DIM)]
            if tagged:
                cells.append((r["latest"], BOLD))
                if r["group"] == "blocked":
                    cells.append((f"[{job_text(r)}]", (RED if r["job"]["state"] == "failed" else YEL) | BOLD))
                if (r["behind"] or 0) > 1:
                    cells.append((f"[{r['behind']} releases behind]", YEL | BOLD))
                if pr:
                    cells.append((f"[next: {pr_version(pr)} #{pr['number']}]", CYAN | BOLD))
            else:
                cells += [(pr_version(pr), BOLD), (f"#{pr['number']}", DIM)]
            if len(r["prs"]) > 1:
                cells.append((f"[{len(r['prs'])} release PRs]", YEL | BOLD))
            x = 6
            for text, attr in cells:
                put(y, x, text, attr | rev)
                x += len(text) + 2
        if len(lines) > body:   # scrollbar
            thumb_h = max(1, body * body // len(lines))
            thumb_y = int((body - thumb_h) * st.top / max(1, len(lines) - body))
            for n in range(body):
                put(2 + n, w - 1, "█" if thumb_y <= n < thumb_y + thumb_h else "│", DIM)
        if not rows:
            msg = (f"{spin}  loading…" if st.loading else "no match" if st.filter
                   else "" if st.error or not st.apps else f"{I_OK}  no pending release")
            put(max(3, h // 2), max(2, (w - len(msg)) // 2), msg, DIM)

        if panel_h:
            py = h - 1 - panel_h
            tagged, pr = row["group"] != "pr", row["prs"][0] if row["prs"] else None
            put(py, 0, "─" * w, DIM)
            put(py, 2, " This app ", DIM | BOLD)
            put(py + 1, 2, f"{ICONS[row['group']][0]}  ", ICONS[row["group"]][1])
            put(py + 1, 5, pr["title"] if not tagged else f"{row['name']}: {row['latest']} is not deployable, {job_text(row)}"
                if row["group"] == "blocked" else f"{row['name']}: deploy {row['latest']} to production", BOLD)
            put(py + 2, 2, f"{I_LINK}  ", DIM)
            put(py + 2, 5, primary_url(row), CYAN | curses.A_UNDERLINE)
            meta = [(row["repo"], CYAN), (f"production {row['tag']}", YEL)]
            if row["deployed_at"]:
                meta.append((f"deployed {short(seconds_since(row['deployed_at']))} ago", DIM))
            if tagged:
                meta.append((f"released {short(seconds_since(row['since']))} ago", DIM))
            if pr:
                meta.append((f"release PR #{pr['number']} open for {short(seconds_since(pr['createdAt']))}", GREEN))
            x = 2
            for text, attr in meta:
                put(py + 3, x, text, attr)
                x += len(text) + 3
            x = 2
            green, grey = [GREEN | curses.A_REVERSE | BOLD] * 2, [SEL, YEL | BOLD | SEL]   # text, key (bold yellow on grey)
            actions = [(I_GLOBE, "open", "o", open_app, *green)]
            if deploy_url(row):
                actions.append((I_ROCKET, "deploy", "d", deploy_prod, *grey))
            actions.append((I_COPY, "copy", "y", copy_link, *grey))
            for icon, label, key, act, battr, kattr in actions:
                text, key = f" {icon}  {label} ", f" {key} "
                put(py + 4, x, text, battr)
                put(py + 4, x + len(text), key, kattr)
                hot.append((py + 4, x, x + len(text) + len(key), act))
                x += len(text) + len(key) + 2

        # footer: keys of the list (and of the app when its panel is hidden); a message wins for a few seconds
        put(h - 1, 0, " " * w, SEL)
        if st.msg and time.time() - st.msg_at < 4:
            put(h - 1, 1, f" {I_OK if st.msg_ok else I_WARN} {st.msg} ", (GREEN if st.msg_ok else RED) | SEL | BOLD)
        else:
            x = 1
            for key, label in (HINTS_APP if row and not panel_h else ()) + HINTS_LIST:
                put(h - 1, x, f" {key} ", BOLD | SEL)
                put(h - 1, x + len(key) + 2, f"{label} ", SEL | DIM)
                x += len(key) + len(label) + 4
            status = [(I_ROCKET, YEL), (" to deploy   ", 0), (I_WARN, RED), (" not deployable   ", 0), (I_PR, CYAN), (" release PR ", 0)]
            sx = w - sum(len(t) for t, _ in status) - 1
            if sx > x + 2:
                for text, attr in status:
                    put(h - 1, sx, text, attr | SEL)
                    sx += len(text)
        stdscr.refresh()

        stdscr.timeout(120 if st.loading else 1000)
        ch = stdscr.getch()
        if ch == -1:
            continue
        if st.typing:
            if ch in (10, 13):
                st.typing = False
            elif ch == 27:
                st.typing, st.filter = False, ""
            elif ch in (curses.KEY_BACKSPACE, 127, 8):
                st.filter = st.filter[:-1]
            elif 32 <= ch < 127:
                st.filter += chr(ch)
            continue

        def move(delta):
            if rows:
                st.sel = ids[max(0, min(len(ids) - 1, cur + delta))]

        if ch == curses.KEY_MOUSE:
            try:
                _, mx, my, _, state = curses.getmouse()
            except curses.error:
                continue
            act = next((a for (y, x0, x1, a) in hot if y == my and x0 <= mx < x1), None)
            if panel_h and my == h - 1 - panel_h + 2:
                act = open_app   # the link line
            if state & LEFT and act:
                act(row)
            elif state & curses.BUTTON4_PRESSED:
                move(-1)
            elif state & getattr(curses, "BUTTON5_PRESSED", 0):
                move(1)
            elif state & (LEFT | curses.BUTTON3_PRESSED) and 2 <= my < 2 + body:
                i = st.top + my - 2
                if i < len(lines) and not isinstance(lines[i], tuple):
                    app = rows[lines[i]]
                    st.sel = app["id"]
                    double = last_click[0] == app["id"] and time.time() - last_click[1] < 0.6
                    last_click = (app["id"], time.time())
                    if double or state & curses.BUTTON3_PRESSED:
                        open_app(app)
                        last_click = (None, 0.0)
        elif ch == ord("q"):
            return
        elif ch in (curses.KEY_DOWN, ord("j")):
            move(1)
        elif ch in (curses.KEY_UP, ord("k")):
            move(-1)
        elif ch in (curses.KEY_HOME, ord("g")):
            move(-len(ids))
        elif ch in (curses.KEY_END, ord("G")):
            move(len(ids))
        elif ch in (10, 13, ord("o")) and row:
            open_app(row)
        elif ch == ord("d") and row:
            deploy_prod(row)
        elif ch == ord("y") and row:
            copy_link(row)
        elif ch == ord("?"):
            st.legend = not st.legend
        elif ch == ord("/"):
            st.typing = True
        elif ch == 27:
            st.filter = ""
        elif ch in (ord("R"), 18):   # R or ctrl+r
            st.refresh()
            next_refresh = time.time() + REFRESH
        elif ch == ord("w"):   # restart in place: picks up code changes
            curses.endwin()
            os.execv(sys.executable, [sys.executable, os.path.realpath(__file__)])


if __name__ == "__main__":
    if "--json" in sys.argv:
        prod, _ = load_prod()
        print(json.dumps(pending(prod, fetch(prod)[0]), indent=2))
    else:
        os.environ.setdefault("ESCDELAY", "25")
        curses.wrapper(main)
