#!/usr/bin/env python3
"""Generate self-hosted GitHub profile cards (stats, languages, streak, snake).

Zero third-party dependencies. Uses only the Python standard library.
Runs locally or inside GitHub Actions (set GITHUB_TOKEN for higher rate limits).
"""

import base64
import html
import json
import math
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

from profile_data import (
    collect_projects,
    fetch_repositories,
    render_projects_markdown,
    save_inventory,
    select_featured,
    select_spotlight,
)

USERNAME = "jinosabu1999"
ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
CACHE = ASSETS / "data.json"
README = ROOT / "Readme.md"
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
TODAY = date.today()
PROJECT_START = "<!--START_SECTION:projects-->"
PROJECT_END = "<!--END_SECTION:projects-->"
SHOTS = ASSETS / "project-shots"

FONT = "'Segoe UI', Ubuntu, 'Helvetica Neue', Arial, sans-serif"
MONO = "'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace"

THEMES = {
    "dark": {
        "bg": "#0d1117", "border": "#30363d", "title": "#e6edf3", "text": "#e6edf3",
        "muted": "#7d8590", "accent": "#58a6ff", "green": "#39d353", "purple": "#bc8cff",
        "orange": "#ffa657", "pink": "#f778ba", "track": "#21262d",
        "cells": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"],
        "snake": "#58a6ff", "snake_head": "#79c0ff",
    },
    "light": {
        "bg": "#ffffff", "border": "#d0d7de", "title": "#1f2328", "text": "#1f2328",
        "muted": "#59636e", "accent": "#0969da", "green": "#1a7f37", "purple": "#8250df",
        "orange": "#bc4c00", "pink": "#bf3989", "track": "#eaeef2",
        "cells": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"],
        "snake": "#0969da", "snake_head": "#218bff",
    },
}

LANG_COLORS = {
    "HTML": "#e34c26", "CSS": "#563d7c", "JavaScript": "#f1e05a",
    "TypeScript": "#3178c6", "Python": "#3572A5", "Java": "#b07219",
    "C": "#555555", "C++": "#f34b7d", "C#": "#178600", "Shell": "#89e051",
    "SCSS": "#c6538c", "Sass": "#a53b70", "Less": "#1d365d", "Vue": "#41b883",
    "Svelte": "#ff3e00", "Astro": "#ff5a03", "PHP": "#4F5D95", "Ruby": "#701516",
    "Go": "#00ADD8", "Rust": "#dea584", "Dart": "#00B4AB", "Kotlin": "#A97BFF",
    "Swift": "#F05138", "Markdown": "#083fa1", "Dockerfile": "#384d54",
    "Makefile": "#427819", "Jupyter Notebook": "#DA5B0B", "EJS": "#a91e50",
}


def http_get(url, accept="application/vnd.github+json"):
    headers = {"User-Agent": f"{USERNAME}-profile-cards", "Accept": accept}
    if TOKEN and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=45) as resp:
        return resp.read().decode("utf-8", "replace")


def esc(value):
    return html.escape(str(value), quote=True)


def shade(hex_color, factor):
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "#%02x%02x%02x" % tuple(
        max(0, min(255, int(c * factor))) for c in (r, g, b)
    )


def fmt(n):
    return f"{int(n):,}"


def parse_contribution_days(page):
    """Return list of dicts: row, col, date, level, count."""
    cells = {}
    for tag in re.findall(r"<td\b[^>]*>", page):
        if "ContributionCalendar-day" not in tag:
            continue
        mid = re.search(r'id="contribution-day-component-(\d+)-(\d+)"', tag)
        mdate = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', tag)
        mlevel = re.search(r'data-level="(\d)"', tag)
        if not (mid and mdate and mlevel):
            continue
        row, col = int(mid.group(1)), int(mid.group(2))
        cells[f"{row}-{col}"] = {
            "row": row, "col": col, "date": mdate.group(1),
            "level": int(mlevel.group(1)), "count": 0,
        }
    for mid, label in re.findall(
        r'<tool-tip\b[^>]*?for="contribution-day-component-(\d+-\d+)"[^>]*>([^<]*)<', page
    ):
        if mid not in cells:
            continue
        m = re.match(r"\s*(\d+)\s+contributions?\b", label)
        cells[mid]["count"] = int(m.group(1)) if m else 0
    return sorted(cells.values(), key=lambda c: (c["date"], c["row"]))


def fetch_contributions():
    """Fetch last-12-months grid + every year since joining for all-time stats."""
    days = {}
    last_year = parse_contribution_days(
        http_get(f"https://github.com/users/{USERNAME}/contributions")
    )
    for d in last_year:
        days[d["date"]] = d
    join_year = 2021
    try:
        profile = json.loads(http_get(f"https://api.github.com/users/{USERNAME}"))
        join_year = int(profile.get("created_at", "2021")[:4])
    except Exception as exc:  # noqa: BLE001 - best effort
        print(f"warn: profile fetch failed ({exc}); using {join_year}", file=sys.stderr)
        profile = {}
    for year in range(join_year, TODAY.year + 1):
        try:
            page = http_get(
                f"https://github.com/users/{USERNAME}/contributions"
                f"?from={year}-01-01&to={year}-12-31"
            )
            for d in parse_contribution_days(page):
                if d["date"] <= TODAY.isoformat():
                    days[d["date"]] = d
        except Exception as exc:  # noqa: BLE001 - best effort
            print(f"warn: contributions {year} failed ({exc})", file=sys.stderr)
    return profile, last_year, sorted(days.values(), key=lambda c: c["date"])


def fetch_languages(repos):
    totals, per_repo = {}, {}
    attempts = failures = 0
    for repo in repos:
        if repo.get("fork"):
            continue
        attempts += 1
        try:
            data = json.loads(http_get(repo["languages_url"]))
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"warn: languages {repo['name']} failed ({exc})", file=sys.stderr)
            continue
        ranked = sorted(data.items(), key=lambda kv: kv[1], reverse=True)
        per_repo[str(repo["id"])] = [lang for lang, _size in ranked[:4]]
        for lang, size in data.items():
            totals[lang] = totals.get(lang, 0) + size
    return dict(sorted(totals.items(), key=lambda kv: kv[1], reverse=True)), per_repo, attempts, failures


def search_count(query, accept="application/vnd.github+json"):
    try:
        data = json.loads(http_get(
            f"https://api.github.com/search/issues?q={query}&per_page=1", accept
        ))
        return int(data.get("total_count", 0))
    except Exception as exc:  # noqa: BLE001
        print(f"warn: search {query} failed ({exc})", file=sys.stderr)
        return None


def search_commits(username):
    try:
        data = json.loads(http_get(
            f"https://api.github.com/search/commits?q=author:{username}&per_page=1"
        ))
        return int(data.get("total_count", 0))
    except Exception as exc:  # noqa: BLE001
        print(f"warn: commit search failed ({exc})", file=sys.stderr)
        return None


def compute_streaks(days, join_date=None):
    counts = {d["date"]: d["count"] for d in days if d["date"] <= TODAY.isoformat()}
    if not counts:
        return {"current": 0, "current_range": "—", "longest": 0,
                "longest_range": "—", "total": 0, "total_range": "—"}

    def active(day):
        return counts.get(day.isoformat(), 0) > 0

    # Current streak (allow today to be empty without breaking the streak)
    cursor = TODAY if active(TODAY) else TODAY - timedelta(days=1)
    if not active(cursor):
        current, start, end = 0, None, None
    else:
        end = cursor
        while active(cursor - timedelta(days=1)):
            cursor -= timedelta(days=1)
        start = cursor
        current = (end - start).days + 1

    # Longest streak across all fetched days
    all_dates = sorted(date.fromisoformat(d) for d in counts)
    longest = run = 0
    run_start = longest_start = longest_end = None
    for day in all_dates:
        if counts[day.isoformat()] > 0:
            if counts.get((day - timedelta(days=1)).isoformat(), 0) > 0:
                run += 1
            else:
                run = 1
                run_start = day
            if run > longest:
                longest = run
                longest_start, longest_end = run_start, day
        else:
            run = 0

    def rng(a, b):
        if not a or not b:
            return "—"
        if a == b:
            return a.strftime("%b %d, %Y")
        if a.year == b.year:
            return f"{a.strftime('%b %d')} – {b.strftime('%b %d, %Y')}"
        return f"{a.strftime('%b %d, %Y')} – {b.strftime('%b %d, %Y')}"

    total = sum(counts.values())
    active_dates = [date.fromisoformat(d) for d, c in counts.items() if c > 0]
    first = join_date or (min(active_dates) if active_dates else TODAY)
    return {
        "current": current,
        "current_range": rng(start, end) if current else "No active streak",
        "longest": longest,
        "longest_range": rng(longest_start, longest_end),
        "total": total,
        "total_range": rng(first, TODAY),
    }


# ----------------------------- SVG helpers -----------------------------

def svg_open(width, height, title, theme):
    t = THEMES[theme]
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" fill="none" role="img" aria-labelledby="title">
  <title id="title">{esc(title)}</title>
  <defs>
    <linearGradient id="topbar" x1="0" y1="0" x2="{width}" y2="0" gradientUnits="userSpaceOnUse">
      <stop stop-color="{t['accent']}"/>
      <stop offset="0.5" stop-color="{t['purple']}"/>
      <stop offset="1" stop-color="{t['pink']}"/>
    </linearGradient>
    <clipPath id="cardClip"><rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12"/></clipPath>
  </defs>
  <g clip-path="url(#cardClip)">
    <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" fill="{t['bg']}" stroke="{t['border']}"/>
    <rect x="0.5" y="0.5" width="{width - 1}" height="3" fill="url(#topbar)"/>
  </g>'''


def text(x, y, content, size, fill, weight=400, anchor="start", family=FONT, extra=""):
    return (f'  <text x="{x}" y="{y}" font-family="{family}" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}" {extra}>'
            f'{esc(content)}</text>')


def icon(name, x, y, color, size=16):
    s = size / 16
    paths = {
        "star": '<path d="M8 .8l2.1 4.3 4.7.7-3.4 3.3.8 4.7L8 11.6l-4.2 2.2.8-4.7L1.2 5.8l4.7-.7L8 .8z" fill="{c}"/>',
        "commit": '<circle cx="8" cy="8" r="3.2" stroke="{c}" stroke-width="1.6"/><path d="M8 0v3M8 13v3" stroke="{c}" stroke-width="1.6" stroke-linecap="round"/>',
        "pr": '<circle cx="4" cy="3.5" r="2" stroke="{c}" stroke-width="1.5"/><circle cx="4" cy="12.5" r="2" stroke="{c}" stroke-width="1.5"/><circle cx="12" cy="12.5" r="2" stroke="{c}" stroke-width="1.5"/><path d="M4 5.5v5M12 5.5v5M12 5.5a4 4 0 0 1 -4 -4" stroke="{c}" stroke-width="1.5" stroke-linecap="round"/>',
        "issue": '<circle cx="8" cy="8" r="6.2" stroke="{c}" stroke-width="1.5"/><circle cx="8" cy="8" r="1.6" fill="{c}"/>',
        "repo": '<path d="M 3 1.5 h 8 a 2 2 0 0 1 2 2 v 11 l -5 -2.6 L 3 14.5 v -13 z" stroke="{c}" stroke-width="1.5" stroke-linejoin="round"/><path d="M 3 11.5 a 2 2 0 0 1 2 -2 h 7" stroke="{c}" stroke-width="1.5" stroke-linecap="round"/>',
        "users": '<circle cx="6" cy="5" r="2.6" stroke="{c}" stroke-width="1.5"/><path d="M1.5 14a4.5 4.5 0 0 1 9 0" stroke="{c}" stroke-width="1.5" stroke-linecap="round"/><circle cx="11.5" cy="5.6" r="2" stroke="{c}" stroke-width="1.4"/><path d="M 11 9.8 a 3.6 3.6 0 0 1 3.4 3.7" stroke="{c}" stroke-width="1.4" stroke-linecap="round"/>',
        "flame": '<path d="M 8 1 c 0.7 2 -1 3 -1 4.8 c 0 1 0.7 1.7 1.5 1.7 c 0.9 0 1.5 -0.8 1.5 -1.7 c 1.4 1 2.5 2.7 2.5 4.4 A 4.5 4.5 0 0 1 8 15 a 4.5 4.5 0 0 1 -4.5 -4.8 C 3.5 7.7 5.7 5.4 8 1 z" stroke="{c}" stroke-width="1.4" stroke-linejoin="round"/>',
        "calendar": '<rect x="1.8" y="3" width="12.4" height="11" rx="2" stroke="{c}" stroke-width="1.4"/><path d="M1.8 6.5h12.4M5 1.5v3M11 1.5v3" stroke="{c}" stroke-width="1.4" stroke-linecap="round"/>',
        "rocket": '<path d="M8 1c3.2 1.4 4.8 4.1 4.5 7.4l-3 3H6.5l-3-3C3.2 5.1 4.8 2.4 8 1z" stroke="{c}" stroke-width="1.4" stroke-linejoin="round"/><circle cx="8" cy="6.3" r="1.5" stroke="{c}" stroke-width="1.3"/><path d="M5.5 11.5L4 15l3.4-1.7M10.5 11.5L12 15l-3.4-1.7" stroke="{c}" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>',
        "code": '<path d="M5.5 4L1.5 8l4 4M10.5 4l4 4-4 4M9 2l-2 12" stroke="{c}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>',
        "trophy": '<path d="M4.5 2h7v3.2a3.5 3.5 0 0 1 -7 0V2zM4.5 3.5H2.5v1A3.5 3.5 0 0 0 6 8M11.5 3.5h2v1A3.5 3.5 0 0 1 10 8M8 8.7V12M5 14h6M6 12h4v2" stroke="{c}" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>',
        "lock": '<rect x="3" y="7" width="10" height="7" rx="1.8" stroke="{c}" stroke-width="1.4"/><path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2" stroke="{c}" stroke-width="1.4" stroke-linecap="round"/>',
    }
    body = paths[name].format(c=color)
    return f'  <g transform="translate({x} {y}) scale({s:.3f})">{body}</g>'


def render_stats(data, theme):
    t = THEMES[theme]
    w, h = 460, 200
    out = [svg_open(w, h, f"{USERNAME} GitHub stats", theme)]
    out.append(text(24, 36, "GitHub Stats", 17, t["title"], 700))
    out.append(text(24, 55, f"@{USERNAME}", 11.5, t["muted"], 400, family=MONO))
    metrics = [
        ("star", "Total Stars", data["stars"], t["orange"]),
        ("commit", "Total Commits", data["commits"], t["accent"]),
        ("pr", "Pull Requests", data["prs"], t["purple"]),
        ("issue", "Issues", data["issues"], t["green"]),
        ("repo", "Public Repos", data["repos"], t["pink"]),
        ("users", "Followers", data["followers"], t["accent"]),
    ]
    positions = [(24, 92), (244, 92), (24, 130), (244, 130), (24, 168), (244, 168)]
    for (name, label, value, color), (x, y) in zip(metrics, positions):
        out.append(icon(name, x, y - 14, color))
        out.append(text(x + 26, y, fmt(value), 17, t["text"], 700))
        out.append(text(x + 26, y + 15, label, 10.5, t["muted"], 400))
    out.append("</svg>")
    return "\n".join(out)


def render_toolbox(theme):
    t = THEMES[theme]
    w, h = 340, 200
    out = [svg_open(w, h, f"{USERNAME} toolbox", theme)]
    out.append(text(24, 36, "Toolbox", 17, t["title"], 700))
    out.append(text(24, 55, "Technologies I work with", 11.5, t["muted"]))
    rows = [
        ("Frontend", ["HTML5", "CSS3", "JavaScript"]),
        ("Tools", ["Git", "GitHub", "VS Code"]),
        ("Creative", ["Premiere Pro", "Canva"]),
        ("Exploring", ["PWAs", "Design Systems"]),
    ]
    y = 84
    for label, pills in rows:
        out.append(text(24, y + 4, label, 10.5, t["muted"], 600))
        x = 94
        for pill in pills:
            pw = len(pill) * 6.1 + 18
            out.append(
                f'  <rect x="{x}" y="{y - 10}" width="{pw:.1f}" height="21" rx="10.5" '
                f'fill="{t["track"]}" stroke="{t["border"]}"/>'
            )
            out.append(text(x + pw / 2, y + 4, pill, 10.5, t["text"], 600, anchor="middle"))
            x += pw + 7
        y += 28
    out.append("</svg>")
    return "\n".join(out)


def render_streak(streak, theme):
    t = THEMES[theme]
    w, h = 820, 150
    out = [svg_open(w, h, f"{USERNAME} contribution streak", theme)]
    blocks = [
        (w / 6, "calendar", fmt(streak["total"]), "Total Contributions", streak["total_range"], t["accent"]),
        (w / 2, "flame", f"{streak['current']} day" + ("" if streak["current"] == 1 else "s"),
         "Current Streak", streak["current_range"], t["orange"]),
        (w * 5 / 6, "star", f"{streak['longest']} day" + ("" if streak["longest"] == 1 else "s"),
         "Longest Streak", streak["longest_range"], t["purple"]),
    ]
    for x in (w / 3, 2 * w / 3):
        out.append(f'  <line x1="{x}" y1="26" x2="{x}" y2="{h - 22}" stroke="{t["border"]}" stroke-width="1"/>')
    for cx, ic, value, label, sub, color in blocks:
        out.append(icon(ic, cx - 9, 30, color, 18))
        out.append(text(cx, 78, value, 27, t["title"], 700, anchor="middle"))
        out.append(text(cx, 102, label, 12, color, 600, anchor="middle"))
        out.append(text(cx, 124, sub, 10.5, t["muted"], 400, anchor="middle"))
    out.append("</svg>")
    return "\n".join(out)


def render_snake(last_year, theme):
    t = THEMES[theme]
    cell, pitch = 11, 15
    cols = max((d["col"] for d in last_year), default=51) + 1
    rows = 7
    grid_w = cols * pitch - (pitch - cell)
    grid_h = rows * pitch - (pitch - cell)
    w = 820
    left = (w - grid_w) // 2
    top = 34
    h = top + grid_h + 34
    out = [svg_open(w, h, f"{USERNAME} contribution snake", theme)]

    by_pos = {(d["row"], d["col"]): d for d in last_year}
    active = sorted(
        [d for d in last_year if d["level"] > 0 and d["date"] <= TODAY.isoformat()],
        key=lambda d: d["date"],
    )
    snake_cells = set()
    if len(active) >= 2:
        snake_cells = {(d["row"], d["col"]) for d in active}
    # Month labels from the first available day in each week column
    last_month = None
    for col in range(cols):
        day = by_pos.get((0, col)) or by_pos.get((1, col))
        if not day:
            continue
        dt = date.fromisoformat(day["date"])
        if dt.month != last_month:
            out.append(text(left + col * pitch, 20, dt.strftime("%b"), 9.5, t["muted"]))
            last_month = dt.month

    # Cells (active cells are drawn later as animated copies so they can be "eaten")
    for d in last_year:
        if (d["row"], d["col"]) in snake_cells:
            continue
        x = left + d["col"] * pitch
        y = top + d["row"] * pitch
        fill = t["cells"][min(d["level"], 4)]
        out.append(
            f'  <rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" '
            f'fill="{fill}" data-date="{d["date"]}" data-level="{d["level"]}"/>'
        )

    if len(active) >= 2:
        points = [(left + d["col"] * pitch + cell / 2, top + d["row"] * pitch + cell / 2)
                  for d in active]
        # Collapse duplicate points
        clean = [points[0]]
        for p in points[1:]:
            if p != clean[-1]:
                clean.append(p)
        points = clean
        if len(points) >= 2:
            dists = [0.0]
            for a, b in zip(points, points[1:]):
                dists.append(dists[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
            total = dists[-1] or 1.0
            dur = max(26.0, total / 55.0)
            path = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in points)
            arrival = {}
            for d, dist in zip(active, dists):
                arrival[(d["row"], d["col"])] = 0.02 + 0.88 * (dist / total)
            # Fade eaten cells in sync with the snake
            for d in active:
                f = arrival[(d["row"], d["col"])]
                f2 = min(f + 0.003, 0.94)
                x = left + d["col"] * pitch
                y = top + d["row"] * pitch
                fill = t["cells"][min(d["level"], 4)]
                out.append(
                    f'  <rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" fill="{fill}">'
                    f'<animate attributeName="opacity" values="1;1;0;0;1" '
                    f'keyTimes="0;{f:.4f};{f2:.4f};0.96;1" dur="{dur:.2f}s" '
                    f'repeatCount="indefinite"/></rect>'
                )
            motion = (f'<animateMotion path="{path}" dur="{dur:.2f}s" calcMode="paced" '
                      f'repeatCount="indefinite"')
            for idx, (radius, opacity, delay) in enumerate(
                [(5.4, 1.0, 0), (4.6, 0.85, -0.16), (3.9, 0.68, -0.32),
                 (3.2, 0.5, -0.48), (2.6, 0.35, -0.64)]
            ):
                color = t["snake_head"] if idx == 0 else t["snake"]
                begin = f' begin="{delay}s"' if delay else ""
                out.append(
                    f'  <circle r="{radius}" fill="{color}" opacity="{opacity}">'
                    f'{motion}{begin}/></circle>'
                )
    # Legend
    ly = top + grid_h + 20
    out.append(text(w - 158, ly + 3, "Less", 9.5, t["muted"]))
    for i in range(5):
        out.append(f'  <rect x="{w - 132 + i * 15}" y="{ly - 7}" width="11" height="11" '
                   f'rx="2.5" fill="{t["cells"][i]}"/>')
    out.append(text(w - 48, ly + 3, "More", 9.5, t["muted"]))
    out.append("</svg>")
    return "\n".join(out)



def wrap_text(value, width, max_lines):
    """Word-wrap SVG text with a graceful ellipsis."""
    words = str(value).split()
    lines, current = [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
        current = word
        if len(lines) == max_lines:
            break
    if current and len(lines) < max_lines:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
    if len(lines) == max_lines:
        used = " ".join(lines)
        if len(used) < len(str(value).strip()):
            lines[-1] = lines[-1].rstrip(". ") + "…"
    return lines


def build_achievements(data, project_count, live_count):
    specs = [
        ("Project Builder", "repo", project_count, [10, 25, 50], "repos", "pink"),
        ("Live Shipper", "rocket", live_count, [5, 10, 20], "live apps", "green"),
        ("Star Collector", "star", data["stars"], [10, 50, 100], "stars", "orange"),
        ("Code Explorer", "code", len(data["languages"]), [5, 8, 12], "languages", "accent"),
        ("Pull Request Pro", "pr", data["prs"], [1, 10, 50], "PRs", "purple"),
        ("Community", "users", data["followers"], [5, 25, 100], "followers", "accent"),
    ]
    achievements = []
    for title, icon_name, value, tiers, unit, color in specs:
        value = int(value or 0)
        target = next((tier for tier in tiers if value < tier), None)
        achievements.append({
            "title": title,
            "icon": icon_name,
            "value": value,
            "unit": unit,
            "target": target,
            "unlocked": value >= tiers[0],
            "color": color,
            "progress": 1.0 if target is None else min(value / target, 1.0),
        })
    return achievements


def render_achievements(achievements, theme):
    t = THEMES[theme]
    w, h = 900, 260
    unlocked = sum(1 for item in achievements if item["unlocked"])
    out = [svg_open(w, h, f"{USERNAME} achievements and milestones", theme)]
    out.append(text(24, 36, "Achievements & Milestones", 17, t["title"], 700))
    out.append(text(24, 55, "Milestones unlocked automatically from public GitHub activity", 11.5, t["muted"]))
    pill = f"{unlocked} / {len(achievements)} unlocked"
    out.append(
        f'  <rect x="{w - 154}" y="23" width="130" height="27" rx="13.5" '
        f'fill="{t["track"]}" stroke="{t["border"]}"/>'
    )
    out.append(text(w - 89, 41, pill, 11, t["green"] if unlocked else t["muted"], 600, anchor="middle"))
    tile_w, tile_h = 272, 84
    for index, item in enumerate(achievements):
        col, row = index % 3, index // 3
        x, y = 24 + col * 288, 72 + row * 94
        color = t[item["color"]] if item["unlocked"] else t["muted"]
        out.append(
            f'  <rect x="{x}" y="{y}" width="{tile_w}" height="{tile_h}" rx="10" '
            f'fill="{t["track"]}" stroke="{color if item["unlocked"] else t["border"]}" '
            f'stroke-opacity="{1 if item["unlocked"] else 0.7}"/>'
        )
        out.append(
            f'  <rect x="{x + 12}" y="{y + 12}" width="32" height="32" rx="9" '
            f'fill="{color}" fill-opacity="{0.14 if item["unlocked"] else 0.07}"/>'
        )
        out.append(icon(item["icon"], x + 19, y + 19, color, 18))
        out.append(text(x + 54, y + 25, item["title"], 12, t["title"] if item["unlocked"] else t["muted"], 650))
        status_x = x + tile_w - 22
        if item["unlocked"]:
            out.append(
                f'  <circle cx="{status_x}" cy="{y + 20}" r="8" fill="{t["green"]}" fill-opacity="0.16"/>'
            )
            out.append(
                f'  <path d="M{status_x - 4} {y + 20}l2.6 2.6 4.8-5" stroke="{t["green"]}" '
                f'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
            )
        else:
            out.append(icon("lock", status_x - 7, y + 13, t["muted"], 14))
        out.append(text(x + 16, y + 53, fmt(item["value"]), 18, t["title"] if item["unlocked"] else t["muted"], 700))
        detail = (
            f'{item["value"]} / {item["target"]} {item["unit"]}'
            if item["target"] is not None else f'{item["value"]} {item["unit"]} · top tier'
        )
        out.append(text(x + 16, y + 70, detail, 10.5, t["muted"]))
        bar_y = y + tile_h - 3
        out.append(
            f'  <rect x="{x + 10}" y="{bar_y}" width="{tile_w - 20}" height="2" rx="1" fill="{t["border"]}"/>'
        )
        if item["progress"] > 0:
            out.append(
                f'  <rect x="{x + 10}" y="{bar_y}" width="{(tile_w - 20) * item["progress"]:.1f}" '
                f'height="2" rx="1" fill="{color}"/>'
            )
    out.append("</svg>")
    return "\n".join(out)


def project_initials(name):
    words = [word for word in re.split(r"[^A-Za-z0-9]+", name) if word]
    return "".join(word[0] for word in words[:2]).upper() or "APP"


def render_spotlight(project, theme, today=None):
    t = THEMES[theme]
    today = today or TODAY
    w, h = 1200, 480
    out = [svg_open(w, h, f"{project['display']} project spotlight", theme)]
    out.append(text(26, 40, "Project Spotlight", 17, t["title"], 700))
    out.append(text(w - 26, 40, today.strftime("%B %Y"), 12, t["muted"], 500, anchor="end"))

    sx, sy, sw, sh = 26, 72, 600, 370
    out.append(
        f'  <defs><clipPath id="shotClip"><rect x="{sx}" y="{sy}" width="{sw}" height="{sh}" rx="14"/></clipPath></defs>'
    )
    shot = SHOTS / f"{project['slug']}.jpg"
    if shot.exists() and shot.stat().st_size > 1000:
        encoded = base64.b64encode(shot.read_bytes()).decode("ascii")
        out.append(
            f'  <g clip-path="url(#shotClip)"><rect x="{sx}" y="{sy}" width="{sw}" height="{sh}" fill="{t["track"]}"/>'
            f'<image x="{sx}" y="{sy}" width="{sw}" height="{sh}" preserveAspectRatio="xMidYMid slice" '
            f'href="data:image/jpeg;base64,{encoded}"/></g>'
        )
    else:
        out.append(
            f'  <g clip-path="url(#shotClip)"><rect x="{sx}" y="{sy}" width="{sw}" height="{sh}" fill="{t["track"]}"/>'
            f'<circle cx="{sx + 100}" cy="{sy + 70}" r="150" fill="{t["accent"]}" fill-opacity="0.10"/>'
            f'<circle cx="{sx + 500}" cy="{sy + 300}" r="180" fill="{t["purple"]}" fill-opacity="0.10"/>'
            f'<path d="M{sx} {sy + 300}L{sx + 170} {sy + 160}L{sx + 285} {sy + 265}L{sx + 410} {sy + 120}L{sx + 600} {sy + 280}V{sy + sh}H{sx}Z" '
            f'fill="{t["accent"]}" fill-opacity="0.10"/></g>'
        )
        out.append(text(sx + sw / 2, sy + 190, project_initials(project["display"]), 72, t["title"], 750, anchor="middle"))
        out.append(text(sx + sw / 2, sy + 228, "LIVE PROJECT", 12, t["muted"], 600, anchor="middle"))
    out.append(
        f'  <rect x="{sx}" y="{sy}" width="{sw}" height="{sh}" rx="14" stroke="{t["border"]}"/>'
    )

    rx = 666
    out.append(
        f'  <rect x="{rx}" y="82" width="132" height="25" rx="12.5" fill="{t["accent"]}" fill-opacity="0.13"/>'
    )
    out.append(text(rx + 66, 99, "MONTHLY PICK", 10, t["accent"], 700, anchor="middle"))
    name_lines = wrap_text(project["display"], 22, 2)
    y = 145
    for line in name_lines:
        out.append(text(rx, y, line, 30, t["title"], 750))
        y += 36
    y += 10
    for line in wrap_text(project["description"], 48, 3):
        out.append(text(rx, y, line, 14.5, t["muted"]))
        y += 23
    y += 12
    x = rx
    for tech in project["tech"][:3]:
        width = max(54, len(tech) * 7.2 + 20)
        if x + width > w - 26:
            break
        out.append(
            f'  <rect x="{x}" y="{y - 15}" width="{width:.1f}" height="25" rx="12.5" '
            f'fill="{t["track"]}" stroke="{t["border"]}"/>'
        )
        out.append(text(x + width / 2, y + 2, tech, 10.5, t["text"], 600, anchor="middle"))
        x += width + 8
    out.append(icon("star", rx, 364, t["orange"], 16))
    out.append(text(rx + 24, 377, fmt(project["stars"]), 13, t["text"], 700))
    out.append(icon("repo", rx + 94, 364, t["purple"], 16))
    out.append(text(rx + 122, 377, project["language"] or "Open source", 12, t["muted"]))
    out.append(f'  <circle cx="{rx + 5}" cy="414" r="5" fill="{t["green"]}"/>')
    out.append(text(rx + 19, 419, "Live demo available", 13, t["green"], 650))
    out.append(text(w - 26, 419, f"github.com/{USERNAME}/{project['name']}", 11, t["muted"], 400, anchor="end", family=MONO))
    out.append("</svg>")
    return "\n".join(out)


def update_readme_projects(projects, featured, spotlight):
    text_now = README.read_text()
    pattern = re.compile(re.escape(PROJECT_START) + r"(.*?)" + re.escape(PROJECT_END), re.DOTALL)
    if not pattern.search(text_now):
        raise SystemExit("project markers not found in Readme.md")
    block = (
        PROJECT_START
        + "\n<!-- Generated automatically from live GitHub repositories. Do not edit this block. -->\n"
        + render_projects_markdown(projects, featured, spotlight, TODAY)
        + "\n"
        + PROJECT_END
    )
    README.write_text(pattern.sub(lambda _match: block, text_now))


def cleanup_stale_files(projects):
    for obsolete in ("skyline-dark.svg", "skyline-light.svg", "joke-dark.svg", "joke-light.svg"):
        (ASSETS / obsolete).unlink(missing_ok=True)
    valid = {Path(p["screenshot"]).name for p in projects}
    if SHOTS.exists():
        for path in SHOTS.glob("*.jpg"):
            if path.name not in valid:
                path.unlink(missing_ok=True)


def load_cache():
    if CACHE.exists():
        try:
            return json.loads(CACHE.read_text())
        except Exception:  # noqa: BLE001
            return {}
    return {}


def main():
    ASSETS.mkdir(exist_ok=True)
    SHOTS.mkdir(exist_ok=True)
    cache = load_cache()
    profile, last_year, all_days = fetch_contributions()
    repos = fetch_repositories()
    if not repos:
        raise SystemExit("Repository inventory is empty; refusing to erase the profile.")
    languages, language_map, language_attempts, language_failures = fetch_languages(repos)
    # A partial API outage must not replace a previously healthy language profile.
    if cache.get("languages") and language_failures > max(2, language_attempts // 3):
        print("warn: keeping cached languages after partial API failure", file=sys.stderr)
        languages = cache["languages"]

    stars = sum(r.get("stargazers_count", 0) for r in repos if not r.get("fork"))
    prs = search_count(f"author:{USERNAME}+type:pr")
    issues = search_count(f"author:{USERNAME}+type:issue")
    commits = search_commits(USERNAME)

    public_repos = profile.get("public_repos")
    if public_repos is None:
        public_repos = cache.get("repos", len(repos))
    followers = profile.get("followers")
    if followers is None:
        followers = cache.get("followers", 0)
    join_date = profile.get("created_at") or cache.get("profile", {}).get("created_at")

    projects = collect_projects(check_live=True, repos=repos, language_map=language_map)
    featured = select_featured(projects)
    spotlight = select_spotlight(projects, TODAY)
    live_count = sum(1 for project in projects if project["live"])
    save_inventory(projects, featured, spotlight)
    cleanup_stale_files(projects)

    data = {
        "stars": stars if repos else cache.get("stars", 0),
        "repos": public_repos,
        "followers": followers,
        "commits": commits if commits is not None else cache.get("commits", 0),
        "prs": prs if prs is not None else cache.get("prs", 0),
        "issues": issues if issues is not None else cache.get("issues", 0),
        "languages": languages or cache.get("languages", {}),
        "streak": compute_streaks(
            all_days,
            date.fromisoformat(join_date[:10]) if join_date else None,
        ),
        "profile": {
            "public_repos": public_repos,
            "followers": followers,
            "created_at": join_date,
        },
        "projects": len(projects),
        "live_apps": live_count,
        "updated": TODAY.isoformat(),
    }
    if not data["languages"]:
        data["languages"] = {"HTML": 1}
    achievements = build_achievements(data, len(projects), live_count)
    data["achievements"] = {
        "unlocked": sum(1 for item in achievements if item["unlocked"]),
        "total": len(achievements),
    }
    if not last_year:
        last_year = cache.get("snake_days", [])
    if last_year:
        data["snake_days"] = last_year
    CACHE.write_text(json.dumps(data, indent=2))

    for theme in ("dark", "light"):
        (ASSETS / f"stats-{theme}.svg").write_text(render_stats(data, theme))
        (ASSETS / f"toolbox-{theme}.svg").write_text(render_toolbox(theme))
        (ASSETS / f"streak-{theme}.svg").write_text(render_streak(data["streak"], theme))
        (ASSETS / f"achievements-{theme}.svg").write_text(render_achievements(achievements, theme))
        if spotlight:
            (ASSETS / f"spotlight-{theme}.svg").write_text(render_spotlight(spotlight, theme, TODAY))
        if last_year:
            (ASSETS / f"snake-{theme}.svg").write_text(render_snake(last_year, theme))

    update_readme_projects(projects, featured, spotlight)
    print(json.dumps({k: v for k, v in data.items() if k != "languages"}, indent=2))
    print("languages:", data["languages"])
    print("spotlight:", spotlight["name"] if spotlight else "none")
    print("projects:", len(projects), "live:", live_count)
    print("cards written to", ASSETS)


if __name__ == "__main__":
    main()
