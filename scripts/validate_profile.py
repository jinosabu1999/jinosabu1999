#!/usr/bin/env python3
"""Fail-fast safety checks for the generated GitHub profile.

Runs without network access. The scheduled cards workflow runs this before it
commits, and validate.yml runs it on every push/pull request and weekly.
"""

import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "Readme.md"
ASSETS = ROOT / "assets"
PROJECTS = ASSETS / "projects.json"
USERNAME = "jinosabu1999"

errors = []
checks = 0


def check(condition, message):
    global checks
    checks += 1
    if not condition:
        errors.append(message)


def local_targets(markdown):
    targets = set()
    patterns = [
        r'(?:src|href|srcset)="([^"]+)"',
        r'\]\(([^)\s]+)(?:\s+"[^"]*")?\)',
    ]
    for pattern in patterns:
        for value in re.findall(pattern, markdown):
            value = unquote(value.strip()).replace("&amp;", "&")
            if value.startswith(("http://", "https://", "mailto:", "tel:", "#", "data:")):
                continue
            if value.startswith("//"):
                continue
            targets.add(value.split("#")[0].split("?")[0])
    targets.discard("")
    return targets


def main():
    markdown = README.read_text()

    for marker in ("<!--START_SECTION:activity-->", "<!--END_SECTION:activity-->",
                   "<!--START_SECTION:projects-->", "<!--END_SECTION:projects-->"):
        check(markdown.count(marker) == 1, f"expected exactly one {marker}")
    check(markdown.find("<!--START_SECTION:projects-->") < markdown.find("<!--END_SECTION:projects-->"),
          "project markers are out of order")
    check(markdown.find("<!--START_SECTION:activity-->") < markdown.find("<!--END_SECTION:activity-->"),
          "activity markers are out of order")

    required_sections = [
        "## 👋 About Me",
        "## 🧰 Tech Stack",
        "## 🚀 Featured Projects",
        "## 📊 GitHub Analytics",
        "## 🐍 Contribution Snake",
        "## ⚡ Recent Activity",
        "## 🤝 Let's Connect",
        "## 💜 Support My Work",
    ]
    for section in required_sections:
        check(section in markdown, f"missing README section: {section}")

    check("](None)" not in markdown and 'src="None"' not in markdown and 'href="None"' not in markdown,
          "README contains a literal None link")
    check(not re.search(r"skyline|joke", markdown, re.IGNORECASE),
          "README still references a removed skyline/joke feature")
    check(markdown.count("<details>") == markdown.count("</details>"),
          "unbalanced <details> blocks")
    check(markdown.count("<picture>") == markdown.count("</picture>"),
          "unbalanced <picture> blocks")

    required_assets = ["header.svg", "footer.svg"]
    for name in ("stats", "toolbox", "streak", "snake", "achievements", "spotlight"):
        required_assets += [f"{name}-dark.svg", f"{name}-light.svg"]
    for name in required_assets:
        path = ASSETS / name
        check(path.exists() and path.stat().st_size > 100, f"missing or empty asset: assets/{name}")

    for obsolete in ("skyline-dark.svg", "skyline-light.svg", "joke-dark.svg", "joke-light.svg"):
        check(not (ASSETS / obsolete).exists(), f"obsolete asset still present: {obsolete}")

    for target in sorted(local_targets(markdown)):
        path = (ROOT / target.lstrip("/")).resolve()
        try:
            path.relative_to(ROOT.resolve())
        except ValueError:
            errors.append(f"local reference escapes repository: {target}")
            continue
        check(path.exists(), f"broken local reference: {target}")

    svg_count = 0
    for path in sorted(ASSETS.rglob("*.svg")):
        svg_count += 1
        try:
            root = ET.parse(path).getroot()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"invalid SVG {path.relative_to(ROOT)}: {exc}")
            continue
        for element in root.iter():
            tag = element.tag.rsplit("}", 1)[-1].lower()
            check(tag != "script", f"script tag in {path.relative_to(ROOT)}")
            for attr, value in element.attrib.items():
                check(not attr.lower().startswith("on"),
                      f"event handler in {path.relative_to(ROOT)}: {attr}")
                check("javascript:" not in value.lower(),
                      f"javascript URL in {path.relative_to(ROOT)}")

    current_shots = set()
    if PROJECTS.exists():
        try:
            inventory = json.loads(PROJECTS.read_text())
            current_shots = {
                Path(project["screenshot"]).name
                for project in inventory.get("projects", [])
                if project.get("live")
            }
        except Exception:  # noqa: BLE001 - projects.json is validated below
            pass
    for path in (ASSETS / "project-shots").glob("*.jpg"):
        check(path.stat().st_size > 1000 and path.read_bytes()[:2] == b"\xff\xd8",
              f"invalid screenshot: {path.relative_to(ROOT)}")
        check(path.name in current_shots,
              f"stale screenshot for a removed/non-live project: {path.relative_to(ROOT)}")

    if not PROJECTS.exists():
        errors.append("missing assets/projects.json")
    else:
        try:
            data = json.loads(PROJECTS.read_text())
            projects = data.get("projects", [])
            check(bool(projects), "project inventory is empty")
            ids = [str(p.get("id")) for p in projects]
            slugs = [p.get("slug") for p in projects]
            check(len(ids) == len(set(ids)), "duplicate repository ids in projects.json")
            check(len(slugs) == len(set(slugs)), "duplicate project slugs in projects.json")
            by_slug = {p["slug"]: p for p in projects}
            source_urls = {p["source_url"] for p in projects}
            for project in projects:
                check(project["source_url"].startswith(f"https://github.com/{USERNAME}/"),
                      f"unexpected source URL for {project['name']}")
                if project.get("live"):
                    check(str(project.get("live_url", "")).startswith("https://"),
                          f"live project has no HTTPS URL: {project['name']}")
                if project.get("featured"):
                    check(project["slug"] in by_slug, f"featured project missing: {project['name']}")
            spotlight = data.get("spotlight")
            if spotlight:
                check(spotlight in by_slug and by_slug[spotlight]["live"],
                      "spotlight does not point to a current live project")

            start = markdown.find("<!--START_SECTION:projects-->")
            end = markdown.find("<!--END_SECTION:projects-->")
            block = markdown[start:end]
            for url in source_urls:
                check(url in block, f"project missing from generated README block: {url}")
            for url in re.findall(rf"https://github\.com/{USERNAME}/[A-Za-z0-9_.-]+", block):
                check(url in source_urls, f"stale/unknown project link in README: {url}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"cannot validate projects.json: {exc}")

    if errors:
        print(f"Profile safety checks FAILED ({len(errors)} problem(s)):")
        for error in errors:
            print(" -", error)
        return 1
    print(f"Profile safety checks passed: {checks} checks, {svg_count} SVGs, "
          f"{len(local_targets(markdown))} local references.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())