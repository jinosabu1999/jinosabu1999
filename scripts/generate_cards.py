#!/usr/bin/env python3
"""Generate self-hosted GitHub profile cards (stats, languages, streak, snake).

Zero third-party dependencies. Uses only the Python standard library.
Runs locally or inside GitHub Actions (set GITHUB_TOKEN for higher rate limits).
"""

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

USERNAME = "jinosabu1999"
ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
CACHE = ASSETS / "data.json"
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
TODAY = date.today()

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

JOKES = [
    ("Why do programmers prefer dark mode?", "Because light attracts bugs."),
    ("Why did the developer go broke?", "Because they used up all their cache."),
    ("How many programmers does it take to change a light bulb?", "None — that is a hardware problem."),
    ("Why do Java developers wear glasses?", "Because they do not C#."),
    ("A SQL query walks into a bar and sees two tables.", "It asks: Mind if I JOIN you?"),
    ("Why was the JavaScript developer sad?", "They did not Node how to Express themselves."),
    ("What is a programmer's favorite hangout place?", "The Foo Bar."),
    ("Why did the functions stop calling each other?", "Because they had too many arguments."),
    ("What do you call a programmer from Finland?", "Nerdic."),
    ("Why did the computer show up at work late?", "It had a hard drive."),
    ("What is a programmer's favorite snack?", "Microchips."),
    ("Why do programmers hate nature?", "It has too many bugs and no debugging tools."),
    ("What did the router say to the doctor?", "It hurts when IP."),
    ("Why was the developer unhappy at their job?", "They wanted arrays."),
    ("How do you comfort a JavaScript bug?", "You console it."),
    ("Why did the database administrator leave his wife?", "She had one-to-many relationships."),
    ("What is the object-oriented way to become wealthy?", "Inheritance."),
    ("Why did the web developer walk out of the restaurant?", "The layout was not responsive."),
    ("What do you call 8 hobbits?", "A hobbyte."),
    ("Why did the CSS developer break up?", "There was no commitment — just floats."),
    ("What is a snake's favorite language?", "Python."),
    ("Why did the Git user get promoted?", "They knew how to commit."),
    ("What did the HTML say to the CSS?", "You style me."),
    ("Why do Python programmers prefer snakes?", "Because they hate curly braces."),
]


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


def fetch_repos():
    repos = []
    for page in range(1, 4):
        try:
            batch = json.loads(http_get(
                f"https://api.github.com/users/{USERNAME}/repos"
                f"?per_page=100&page={page}&type=owner&sort=pushed"
            ))
        except Exception as exc:  # noqa: BLE001
            print(f"warn: repos page {page} failed ({exc})", file=sys.stderr)
            break
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
    return repos


def fetch_languages(repos):
    totals = {}
    for repo in repos:
        if repo.get("fork"):
            continue
        try:
            data = json.loads(http_get(repo["languages_url"]))
        except Exception as exc:  # noqa: BLE001
            print(f"warn: languages {repo['name']} failed ({exc})", file=sys.stderr)
            continue
        for lang, size in data.items():
            totals[lang] = totals.get(lang, 0) + size
    return dict(sorted(totals.items(), key=lambda kv: kv[1], reverse=True))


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


def render_skyline(days, theme):
    """Auto-rotating isometric 3D contribution skyline (pure SMIL, no JS)."""
    t = THEMES[theme]
    levels = {(d["row"], d["col"]): d["level"] for d in days}
    cols = max((d["col"] for d in days), default=51) + 1
    rows = 7
    w, h = 820, 380
    scale, z_scale = 9.0, 7.0
    cx, cy = (cols - 1) / 2, (rows - 1) / 2
    frames = [-28, -14, 0, 14, 28, 14, 0, -14, -28]

    def project(x, y, z, angle):
        x, y = x - cx, y - cy
        a = math.radians(angle)
        xr = x * math.cos(a) - y * math.sin(a)
        yr = x * math.sin(a) + y * math.cos(a)
        return (w / 2 + (xr - yr) * 0.866 * scale,
                h / 2 + (xr + yr) * 0.5 * scale - z + 12)

    def points(seq):
        return " ".join(f"{x:.1f},{y:.1f}" for x, y in seq)

    out = [svg_open(w, h, f"{USERNAME} auto-rotating 3D contribution skyline", theme)]
    out.append(text(24, 36, "3D Contribution Skyline", 17, t["title"], 700))
    out.append(text(24, 55, "Auto-rotating · each block is a day", 11.5,
                    t["muted"], family=MONO))

    cells = sorted(((c, r) for c in range(cols) for r in range(rows)),
                   key=lambda cr: (cr[0] + cr[1], cr[0]))
    for col, row in cells:
        lvl = levels.get((row, col), 0)
        z = lvl * z_scale
        top = t["cells"][min(lvl, 4)]
        faces = []
        if lvl > 0:
            faces.append(("side_x", shade(top, 0.78)))
            faces.append(("side_y", shade(top, 0.58)))
        faces.append(("top", top))
        for kind, color in faces:
            per_frame = []
            for angle in frames:
                if kind == "top":
                    seq = [project(col, row, z, angle),
                           project(col + 1, row, z, angle),
                           project(col + 1, row + 1, z, angle),
                           project(col, row + 1, z, angle)]
                elif kind == "side_x":
                    seq = [project(col + 1, row, z, angle),
                           project(col + 1, row + 1, z, angle),
                           project(col + 1, row + 1, 0, angle),
                           project(col + 1, row, 0, angle)]
                else:
                    seq = [project(col, row + 1, z, angle),
                           project(col + 1, row + 1, z, angle),
                           project(col + 1, row + 1, 0, angle),
                           project(col, row + 1, 0, angle)]
                per_frame.append(points(seq))
            out.append(
                f'  <polygon points="{per_frame[0]}" fill="{color}">'
                f'<animate attributeName="points" dur="14s" repeatCount="indefinite" '
                f'calcMode="linear" values="{";".join(per_frame)}"/></polygon>'
            )
    out.append(text(w - 24, h - 18,
                    "Height = contribution level · auto-rotating 3D · refreshed daily",
                    10, t["muted"], anchor="end"))
    out.append("</svg>")
    return "\n".join(out)


def render_joke(theme):
    t = THEMES[theme]
    w, h = 820, 120
    setup, punchline = JOKES[TODAY.toordinal() % len(JOKES)]
    out = [svg_open(w, h, "Developer joke of the day", theme)]
    out.append(text(24, 34, "Dev Joke of the Day", 15, t["title"], 700))
    out.append(text(w - 24, 34, "new joke daily", 9.5, t["muted"], 400,
                    anchor="end", family=MONO))
    out.append(f'  <line x1="24" y1="48" x2="{w - 24}" y2="48" stroke="{t["border"]}" stroke-width="1"/>')
    out.append(text(24, 76, setup, 13.5, t["text"], 500))
    out.append(text(24, 101, punchline, 12.5, t["accent"], 600))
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


def load_cache():
    if CACHE.exists():
        try:
            return json.loads(CACHE.read_text())
        except Exception:  # noqa: BLE001
            return {}
    return {}


def main():
    ASSETS.mkdir(exist_ok=True)
    cache = load_cache()
    profile, last_year, all_days = fetch_contributions()
    repos = fetch_repos()
    languages = fetch_languages(repos) if repos else {}

    stars = sum(r.get("stargazers_count", 0) for r in repos if not r.get("fork"))
    prs = search_count(f"author:{USERNAME}+type:pr")
    issues = search_count(f"author:{USERNAME}+type:issue")
    commits = search_commits(USERNAME)

    public_repos = profile.get("public_repos")
    if public_repos is None:
        public_repos = len(repos) if repos else cache.get("repos", 0)
    followers = profile.get("followers")
    if followers is None:
        followers = cache.get("followers", 0)
    join_date = profile.get("created_at") or cache.get("profile", {}).get("created_at")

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
        "updated": TODAY.isoformat(),
    }
    if not data["languages"]:
        data["languages"] = {"HTML": 1}
    if not last_year:
        last_year = cache.get("snake_days", [])
    if last_year:
        data["snake_days"] = last_year
    CACHE.write_text(json.dumps(data, indent=2))

    for theme in ("dark", "light"):
        (ASSETS / f"stats-{theme}.svg").write_text(render_stats(data, theme))
        (ASSETS / f"toolbox-{theme}.svg").write_text(render_toolbox(theme))
        (ASSETS / f"streak-{theme}.svg").write_text(render_streak(data["streak"], theme))
        (ASSETS / f"joke-{theme}.svg").write_text(render_joke(theme))
        if last_year:
            (ASSETS / f"snake-{theme}.svg").write_text(render_snake(last_year, theme))
            (ASSETS / f"skyline-{theme}.svg").write_text(render_skyline(last_year, theme))

    print(json.dumps({k: v for k, v in data.items() if k != "languages"}, indent=2))
    print("languages:", data["languages"])
    print("cards written to", ASSETS)


if __name__ == "__main__":
    main()
