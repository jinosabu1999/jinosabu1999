#!/usr/bin/env python3
"""Shared, live GitHub inventory for the profile README.

Every project-facing feature is derived from the account's current public
repositories. Deleted, renamed, private, archived, forked, empty, or broken
projects therefore correct themselves on the next scheduled run.
"""

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

USERNAME = "jinosabu1999"
ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
PROJECTS_FILE = ASSETS / "projects.json"
REPO_CACHE = ASSETS / "repo-cache.json"
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

# Preferred order is only a presentation hint. Missing/renamed/deleted names are
# skipped, and every remaining slot is filled automatically from live projects.
PREFERRED_FEATURED = [
    "Sonora",
    "Lumiere",
    "Snake-Game",
    "Periodic-Table",
    "QR-Code-Generator",
    "Speech-To-Text",
]

EMOJI_BY_REPO = {
    "Sonora": "🎵",
    "Lumiere": "🖼️",
    "Snake-Game": "🐍",
    "Periodic-Table": "🧪",
    "QR-Code-Generator": "🔳",
    "Speech-To-Text": "🎙️",
    "To-Do-List": "✅",
    "Calendar": "📅",
    "Tic-Tac-Toe": "❌",
    "Flappy-Bird-Game": "🐤",
    "Color-Palette-Generator": "🎨",
    "Text-To-Speech": "🔊",
    "Calculator": "🧮",
    "Carroms-Pool": "🎱",
    "About-Me": "🙋",
    "Password-Generator": "🔐",
    "Digital-Clock": "⏰",
    "Countdown-Timer": "⏳",
}
DESCRIPTION_OVERRIDES = {
    "Sonora": "Browser-based audio editor — cut, trim, and edit audio and music.",
    "Lumiere": "Image editor and resizer with a clean, focused interface.",
    "Snake-Game": "The classic snake game with smooth controls and scoring.",
    "Periodic-Table": "Interactive periodic table for exploring the elements.",
    "QR-Code-Generator": "Generate QR codes instantly, right in the browser.",
    "Speech-To-Text": "Speech recognition app powered by the Web Speech API.",
    "To-Do-List": "Add, complete, and manage daily tasks.",
    "Calendar": "A clean, interactive calendar UI.",
    "Tic-Tac-Toe": "The classic two-player game.",
    "Flappy-Bird-Game": "A browser-based Flappy Bird clone.",
    "Color-Palette-Generator": "Generate and explore color palettes.",
    "Text-To-Speech": "Convert written text into spoken audio.",
    "Calculator": "A simple, responsive calculator.",
    "Carroms-Pool": "A browser-based carrom board game.",
    "About-Me": "A personal landing page introducing Jino Sabu.",
    "Password-Generator": "Generate strong, random passwords in the browser.",
    "Digital-Clock": "A live digital clock with a clean, responsive display.",
    "Countdown-Timer": "Set a custom countdown with an alarm, built with HTML, CSS, and JavaScript.",
}
EMOJI_BY_LANGUAGE = {
    "JavaScript": "🟨",
    "TypeScript": "🔷",
    "HTML": "🌐",
    "CSS": "🎨",
    "Python": "🐍",
    "Java": "☕",
    "C++": "⚙️",
    "C#": "🎮",
    "PHP": "🐘",
    "Ruby": "💎",
    "Go": "🐹",
    "Rust": "🦀",
}


def slugify(value):
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "project"


def display_name(repo_name):
    special = {
        "To-Do-List": "To-Do List",
        "QR-Code-Generator": "QR Code Generator",
        "Tic-Tac-Toe": "Tic-Tac-Toe",
        "Carroms-Pool": "Carroms Pool",
        "About-Me": "About Me",
    }
    return special.get(repo_name, repo_name.replace("-", " "))


def http_bytes(url, accept="application/vnd.github+json", timeout=45):
    headers = {"User-Agent": f"{USERNAME}-profile-automation", "Accept": accept}
    if TOKEN and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def github_json(path):
    url = path if path.startswith("https://") else f"https://api.github.com{path}"
    return json.loads(http_bytes(url).decode("utf-8", "replace"))


def fetch_profile():
    return github_json(f"/users/{USERNAME}")


def fetch_repositories():
    """Return public, non-fork, non-archived, non-empty repositories.

    A successful API response is always authoritative. If GitHub is
    unreachable, reuse the last successful inventory so an outage cannot erase
    or corrupt the README.
    """
    try:
        repos = []
        for page in range(1, 5):
            batch = github_json(
                f"/users/{USERNAME}/repos?per_page=100&page={page}&type=owner&sort=full_name"
            )
            repos.extend(batch)
            if len(batch) < 100:
                break
        filtered = [
            repo for repo in repos
            if not repo.get("private")
            and not repo.get("fork")
            and not repo.get("archived")
            and not repo.get("disabled")
            and repo.get("size", 1) > 0
        ]
        ASSETS.mkdir(exist_ok=True)
        REPO_CACHE.write_text(json.dumps(filtered, indent=2))
        return filtered
    except Exception as exc:  # noqa: BLE001
        if not REPO_CACHE.exists():
            raise
        print(f"warn: GitHub API unavailable ({exc}); using cached inventory", file=sys.stderr)
        return json.loads(REPO_CACHE.read_text())


def load_previous():
    if not PROJECTS_FILE.exists():
        return {}
    try:
        data = json.loads(PROJECTS_FILE.read_text())
        return {str(item.get("id")): item for item in data.get("projects", [])}
    except Exception:  # noqa: BLE001
        return {}


def url_state(url):
    """Return 'ok', 'missing', or 'unknown' for a live project URL."""
    if not url:
        return "missing"
    headers = {"User-Agent": "Mozilla/5.0 (compatible; ProfileAutomation/1.0)"}
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=25) as resp:
                resp.read(256)
                return "ok" if 200 <= resp.status < 400 else "missing"
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 410):
                return "missing"
            if exc.code in (401, 403, 429):
                return "ok"  # reachable; bot protection is not a dead project
            if attempt == 1:
                return "missing"
        except Exception:  # noqa: BLE001
            if attempt == 1:
                return "unknown"
        time.sleep(1)
    return "unknown"


def repo_pages_url(repo):
    homepage = (repo.get("homepage") or "").strip()
    if homepage:
        if homepage.startswith("http://") or homepage.startswith("https://"):
            return homepage
        if "." in homepage:
            return f"https://{homepage}"
    name = urllib.parse.quote(repo["name"])
    return f"https://{USERNAME}.github.io/{name}/"


def project_emoji(repo):
    return EMOJI_BY_REPO.get(repo["name"]) or EMOJI_BY_LANGUAGE.get(repo.get("language")) or "💡"


def project_tech(repo):
    values = []
    language = repo.get("language")
    if language:
        values.append(language)
    for topic in repo.get("topics") or []:
        label = topic.replace("-", " ").replace("_", " ").title()
        if label.lower() not in {v.lower() for v in values}:
            values.append(label)
    return values[:4]


def project_description(repo):
    """Prefer real repo metadata, with polished fallbacks for known apps."""
    description = (repo.get("description") or "").strip()
    override = DESCRIPTION_OVERRIDES.get(repo["name"])
    generic = f"A public {repo.get('language') or 'web'} project by {USERNAME}."
    if override and (len(description) < 25 or description == generic):
        return override
    if description:
        return description
    if override:
        return override
    language = repo.get("language") or "web"
    return f"A public {language} project by {USERNAME}."


def project_score(repo):
    return (
        int(repo.get("stargazers_count", 0)) * 20
        + int(repo.get("forks_count", 0)) * 10
        + (5 if (repo.get("description") or "").strip() else 0)
        + (2 if repo.get("language") else 0)
        + min(len(repo.get("topics") or []), 3)
    )


def collect_projects(check_live=True, repos=None, language_map=None):
    """Build the current project inventory from GitHub's live API."""
    previous = load_previous()
    projects = []
    if repos is None:
        repos = fetch_repositories()
    for repo in repos:
        if repo["name"].lower() == USERNAME.lower():
            continue
        name = repo["name"]
        old = previous.get(str(repo.get("id")), {})
        candidate = bool(repo.get("has_pages"))
        live_url = repo_pages_url(repo) if candidate else None
        state = url_state(live_url) if candidate and check_live else ("ok" if candidate else "missing")
        # Preserve the last known live state only for transient network failures.
        if state == "unknown" and old.get("live") and old.get("live_url") == live_url:
            live = True
        else:
            live = state == "ok"
        description = project_description(repo)
        tech = (language_map or {}).get(str(repo["id"]))
        if not tech:
            tech = [repo["language"]] if repo.get("language") else project_tech(repo)
        projects.append({
            "id": repo["id"],
            "name": name,
            "slug": slugify(name),
            "display": display_name(name),
            "emoji": project_emoji(repo),
            "description": description,
            "language": repo.get("language") or "",
            "tech": tech,
            "stars": int(repo.get("stargazers_count", 0)),
            "forks": int(repo.get("forks_count", 0)),
            "source_url": repo["html_url"],
            "live": live,
            "live_url": live_url if live else None,
            "created_at": repo.get("created_at") or "",
            "pushed_at": repo.get("pushed_at") or "",
            "score": project_score(repo),
            "screenshot": f"project-shots/{slugify(name)}.jpg",
        })
    projects.sort(key=lambda p: (not p["live"], -p["score"], p["name"].lower()))
    return projects


def select_featured(projects, limit=6):
    """Keep the curated look while automatically filling gaps."""
    by_name = {p["name"]: p for p in projects}
    selected = []
    for name in PREFERRED_FEATURED:
        project = by_name.get(name)
        if project and project not in selected:
            selected.append(project)
    for project in projects:
        if len(selected) >= limit:
            break
        if project not in selected:
            selected.append(project)
    return selected[:limit]


def select_spotlight(projects, today=None):
    """Rotate monthly through every currently working live project."""
    today = today or datetime.now(timezone.utc).date()
    live = sorted(
        [p for p in projects if p["live"]],
        key=lambda p: (p["created_at"], p["name"].lower()),
    )
    if not live:
        return None
    index = (today.year * 12 + today.month) % len(live)
    return live[index]


def save_inventory(projects, featured, spotlight):
    PROJECTS_FILE.parent.mkdir(exist_ok=True)
    featured_slugs = {p["slug"] for p in featured}
    spotlight_slug = spotlight["slug"] if spotlight else None
    payload = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "spotlight": spotlight_slug,
        "projects": [
            {**project, "featured": project["slug"] in featured_slugs}
            for project in projects
        ],
    }
    PROJECTS_FILE.write_text(json.dumps(payload, indent=2))


def md_text(value):
    value = html.escape(str(value), quote=False).replace("\n", " ").strip()
    return value.replace("|", "\\|")


def render_projects_markdown(projects, featured, spotlight, today=None):
    today = today or datetime.now(timezone.utc).date()
    month = today.strftime("%B %Y")
    lines = []

    if spotlight:
        description = md_text(spotlight["description"])
        tech = " · ".join(md_text(t) for t in spotlight["tech"]) or "Open source"
        lines += [
            '<div align="center">',
            "",
            f"**🌟 Project Spotlight · {month}**",
            "",
            f'<a href="{spotlight["live_url"]}">',
            "  <picture>",
            '    <source media="(prefers-color-scheme: dark)" srcset="./assets/spotlight-dark.svg" />',
            '    <source media="(prefers-color-scheme: light)" srcset="./assets/spotlight-light.svg" />',
            f'    <img src="./assets/spotlight-light.svg" alt="{md_text(spotlight["display"])} — project spotlight" width="96%" />',
            "  </picture>",
            "</a>",
            "",
            f'**{spotlight["emoji"]} {md_text(spotlight["display"])}** — {description}',
            "",
            f"{tech} · [Live demo]({spotlight['live_url']}) · [Source code]({spotlight['source_url']})",
            "",
            "</div>",
            "",
        ]

    def row(project):
        tech = " · ".join(md_text(t) for t in project["tech"][:3]) or "—"
        description = project["description"]
        if len(description) > 108:
            description = description[:105].rsplit(" ", 1)[0].rstrip(".,;:") + "…"
        links = []
        if project["live"]:
            links.append(f'[Live]({project["live_url"]})')
        links.append(f'[Code]({project["source_url"]})')
        return (
            f'| {project["emoji"]} **{md_text(project["display"])}** '
            f'| {md_text(description)} | {tech} | {" · ".join(links)} |'
        )

    lines += [
        "| Project | What it does | Tech | Links |",
        "| :--- | :--- | :--- | :---: |",
    ]
    lines += [row(project) for project in featured]
    remaining = [p for p in projects if p not in featured]
    if remaining:
        lines += [
            "",
            "<details>",
            f"<summary><b>🧩 More projects — {len(remaining)} more builds</b></summary>",
            "<br/>",
            "",
            "| Project | What it does | Tech | Links |",
            "| :--- | :--- | :--- | :---: |",
        ]
        lines += [row(project) for project in remaining]
        lines += ["", "</details>"]
    return "\n".join(lines)
