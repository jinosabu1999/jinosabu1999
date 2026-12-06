#!/usr/bin/env python3
"""Update the README recent-activity section from public GitHub events.

Zero third-party dependencies. Runs locally or in GitHub Actions.
"""

import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

USERNAME = "jinosabu1999"
ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "Readme.md"
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
START = "<!--START_SECTION:activity-->"
END = "<!--END_SECTION:activity-->"
MAX_LINES = 5


def fetch_events():
    url = f"https://api.github.com/users/{USERNAME}/events/public?per_page=100"
    headers = {"User-Agent": f"{USERNAME}-activity", "Accept": "application/vnd.github+json"}
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=45) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


_repo_cache = {}


def repo_exists(repo):
    """Skip events that point to deleted or renamed repositories."""
    if repo in _repo_cache:
        return _repo_cache[repo]
    headers = {"User-Agent": f"{USERNAME}-activity", "Accept": "application/vnd.github+json"}
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            ok = resp.status == 200
    except Exception:
        ok = False
    _repo_cache[repo] = ok
    return ok


def link(url, fallback):
    """Never emit a literal '(None)' link."""
    return url if url else fallback


def ago(iso_date):
    then = datetime.fromisoformat(iso_date.replace("Z", "+00:00"))
    seconds = int((datetime.now(timezone.utc) - then).total_seconds())
    if seconds < 3600:
        return f"{max(1, seconds // 60)}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    if seconds < 604800:
        return f"{seconds // 86400}d ago"
    return then.strftime("%b %d, %Y")


def describe(event):
    kind = event["type"]
    repo = event["repo"]["name"]
    repo_url = f"https://github.com/{repo}"
    payload = event.get("payload", {})

    if kind == "WatchEvent":
        return ("star", repo), f"⭐ Starred [{repo}]({repo_url})"
    if kind == "PushEvent":
        count = payload.get("size") or len(payload.get("commits", []))
        branch = (payload.get("ref") or "").split("/")[-1]
        where = f" (`{branch}`)" if branch else ""
        if count:
            label = f"🚀 Pushed {count} commit{'s' if count != 1 else ''} to [{repo}]({repo_url}){where}"
        else:
            label = f"🚀 Pushed updates to [{repo}]({repo_url}){where}"
        return ("push", repo), label
    if kind == "CreateEvent":
        ref_type = payload.get("ref_type", "repository")
        ref = payload.get("ref")
        if ref_type == "repository":
            return ("create", repo), f"📦 Created repository [{repo}]({repo_url})"
        return ("create", repo, ref), f"📦 Created {ref_type} `{ref}` in [{repo}]({repo_url})"
    if kind == "PullRequestEvent":
        pr = payload.get("pull_request", {})
        action = "merged" if pr.get("merged") else payload.get("action", "opened")
        number = pr.get("number")
        pr_url = link(pr.get("html_url"), f"{repo_url}/pull/{number}" if number else repo_url)
        return ("pr", repo, number), (
            f"🔀 {action.capitalize()} PR [#{number}]({pr_url}) in [{repo}]({repo_url})"
        )
    if kind == "IssuesEvent":
        issue = payload.get("issue", {})
        number = issue.get("number")
        issue_url = link(issue.get("html_url"), f"{repo_url}/issues/{number}" if number else repo_url)
        return ("issue", repo, number), (
            f"🐛 {payload.get('action', 'opened').capitalize()} issue "
            f"[#{number}]({issue_url}) in [{repo}]({repo_url})"
        )
    if kind == "IssueCommentEvent":
        issue = payload.get("issue", {})
        number = issue.get("number")
        issue_url = link(issue.get("html_url"), f"{repo_url}/issues/{number}" if number else repo_url)
        return ("comment", repo, number), (
            f"💬 Commented on [#{number}]({issue_url}) in [{repo}]({repo_url})"
        )
    if kind == "ForkEvent":
        fork = payload.get("forkee", {})
        fork_url = link(fork.get("html_url"), repo_url)
        return ("fork", repo), f"🍴 Forked [{repo}]({repo_url}) to [{fork.get('full_name')}]({fork_url})"
    if kind == "ReleaseEvent":
        release = payload.get("release", {})
        release_url = link(release.get("html_url"), repo_url)
        return ("release", repo, release.get("tag_name")), (
            f"🏷️ Released [{release.get('tag_name')}]({release_url}) in [{repo}]({repo_url})"
        )
    return None, None


def build_lines(events):
    lines, seen = [], set()
    events = sorted(events, key=lambda e: e.get("created_at", ""), reverse=True)
    for event in events:
        key, label = describe(event)
        if not label or key in seen:
            continue
        if not repo_exists(event["repo"]["name"]):
            continue
        seen.add(key)
        lines.append(f"- {label} · {ago(event['created_at'])}")
        if len(lines) >= MAX_LINES:
            break
    return lines or ["- 🔭 No recent public activity — check back soon!"]


def main():
    events = fetch_events()
    lines = build_lines(events)
    text = README.read_text()
    pattern = re.compile(re.escape(START) + r"(.*?)" + re.escape(END), re.DOTALL)
    if not pattern.search(text):
        raise SystemExit("activity markers not found in Readme.md")
    block = START + "\n" + "\n".join(lines) + "\n" + END
    updated = pattern.sub(block, text)
    if updated == text:
        print("Activity is already up to date.")
        return
    README.write_text(updated)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
