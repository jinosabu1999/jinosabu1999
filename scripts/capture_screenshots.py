#!/usr/bin/env python3
"""Capture current project screenshots with a real headless browser.

Screenshots are cached for seven days and refreshed immediately when a repo is
pushed, renamed, moved, or its live URL changes. Removed projects lose their
images automatically. If capture fails, the generated SVG uses a designed
fallback instead of a broken image.
"""

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from profile_data import (
    ASSETS,
    USERNAME,
    collect_projects,
    select_featured,
    select_spotlight,
)

SHOTS = ASSETS / "project-shots"
MANIFEST = SHOTS / "manifest.json"
MAX_SHOTS = 30
MAX_AGE_SECONDS = 7 * 24 * 3600


def load_manifest():
    if not MANIFEST.exists():
        return {}
    try:
        return json.loads(MANIFEST.read_text()).get("shots", {})
    except Exception:  # noqa: BLE001
        return {}


def capture_one(browser, url, destination):
    context = browser.new_context(
        viewport={"width": 1280, "height": 800},
        device_scale_factor=1,
        color_scheme="light",
        reduced_motion="reduce",
    )
    page = context.new_page()
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2500)
        temporary = destination.with_name(f".tmp-{destination.name}")
        page.screenshot(path=str(temporary), type="jpeg", quality=82, full_page=False)
        if temporary.stat().st_size < 1000:
            temporary.unlink(missing_ok=True)
            raise RuntimeError("screenshot was unexpectedly empty")
        os.replace(temporary, destination)
    finally:
        context.close()


def main():
    projects = collect_projects(check_live=True)
    live = [p for p in projects if p["live"]]
    SHOTS.mkdir(parents=True, exist_ok=True)
    old_shots = load_manifest()
    by_id = {str(meta.get("id")): (slug, meta) for slug, meta in old_shots.items()}

    # Capture the spotlight/featured projects first, then every other live app.
    featured = select_featured(projects)
    spotlight = select_spotlight(projects)
    priority = [p["slug"] for p in ([spotlight] if spotlight else []) + featured]
    live.sort(key=lambda p: (priority.index(p["slug"]) if p["slug"] in priority else 999))
    live = live[:MAX_SHOTS]
    targets = {p["slug"]: p for p in live}

    # Rename an existing image when a repository is renamed (GitHub repo id is stable).
    for slug, project in targets.items():
        match = by_id.get(str(project["id"]))
        if not match:
            continue
        old_slug, old_meta = match
        old_file = SHOTS / f"{old_slug}.jpg"
        new_file = SHOTS / f"{slug}.jpg"
        if old_slug != slug:
            if old_file.exists():
                os.replace(old_file, new_file)
            old_shots.pop(old_slug, None)
            old_shots[slug] = old_meta

    now = datetime.now(timezone.utc)
    queue = []
    for slug, project in targets.items():
        destination = SHOTS / f"{slug}.jpg"
        meta = old_shots.get(slug, {})
        fresh = destination.exists() and destination.stat().st_size > 1000
        try:
            captured = datetime.fromisoformat(meta.get("captured", ""))
            fresh = fresh and (now - captured).total_seconds() < MAX_AGE_SECONDS
        except ValueError:
            fresh = False
        fresh = fresh and meta.get("url") == project["live_url"]
        fresh = fresh and meta.get("pushed_at") == project["pushed_at"]
        if not fresh:
            queue.append(project)

    print(f"{len(targets)} live projects; {len(queue)} screenshots need refreshing")
    succeeded = set()
    if queue:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print("Playwright is not installed; keeping fallback artwork.", file=sys.stderr)
            return 1
        with sync_playwright() as runner:
            browser = runner.chromium.launch()
            for project in queue:
                destination = SHOTS / f"{project['slug']}.jpg"
                try:
                    capture_one(browser, project["live_url"], destination)
                    succeeded.add(slug)
                    print("captured", project["name"])
                except Exception as exc:  # noqa: BLE001 - keep other captures healthy
                    print(f"warn: {project['name']} capture failed: {exc}", file=sys.stderr)
            browser.close()

    shots = {}
    for slug, project in targets.items():
        destination = SHOTS / f"{slug}.jpg"
        if not destination.exists():
            continue
        previous = old_shots.get(slug, {})
        if slug in succeeded:
            captured_at = now.isoformat(timespec="seconds")
            url = project["live_url"]
            pushed_at = project["pushed_at"]
        else:
            # Keep old metadata so a failed refresh is retried on the next run.
            captured_at = previous.get("captured", "")
            url = previous.get("url", project["live_url"])
            pushed_at = previous.get("pushed_at", project["pushed_at"])
        shots[slug] = {
            "id": project["id"],
            "url": url,
            "pushed_at": pushed_at,
            "captured": captured_at or now.isoformat(timespec="seconds"),
        }

    # Remove images for deleted/private/archived repos or disabled/broken Pages.
    valid_files = {f"{slug}.jpg" for slug in shots}
    for path in SHOTS.iterdir():
        if path.name == "manifest.json":
            continue
        if path.name.startswith(".tmp-") or path.name not in valid_files:
            path.unlink(missing_ok=True)
    MANIFEST.write_text(json.dumps({"generated": now.isoformat(timespec="seconds"), "shots": shots}, indent=2))
    print(f"screenshot cache healthy: {len(shots)} current images")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())