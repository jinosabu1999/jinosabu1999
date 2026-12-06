#!/usr/bin/env python3
"""Regression tests for the profile's self-healing project automation."""

import unittest
import xml.etree.ElementTree as ET
from datetime import date

from generate_cards import build_achievements, render_achievements, render_spotlight
from profile_data import (
    project_description,
    render_projects_markdown,
    select_featured,
    select_spotlight,
)


def project(number, name, live=True):
    return {
        "id": number,
        "name": name,
        "slug": name.lower().replace("_", "-"),
        "display": name.replace("-", " "),
        "emoji": "💡",
        "description": f"{name} description",
        "language": "HTML",
        "tech": ["HTML"],
        "stars": 0,
        "forks": 0,
        "source_url": f"https://github.com/jinosabu1999/{name}",
        "live": live,
        "live_url": f"https://jinosabu1999.github.io/{name}/" if live else None,
        "created_at": f"2024-01-{number:02d}T00:00:00Z",
        "pushed_at": "2026-01-01T00:00:00Z",
        "score": 0,
        "screenshot": f"project-shots/{name.lower()}.jpg",
    }


class ProfileAutomationTests(unittest.TestCase):
    def test_featured_slots_fill_when_curated_repos_disappear(self):
        projects = [project(i, f"New-App-{i}") for i in range(1, 9)]
        featured = select_featured(projects)
        self.assertEqual(len(featured), 6)
        self.assertEqual({p["name"] for p in featured}, {f"New-App-{i}" for i in range(1, 7)})

    def test_deleted_or_renamed_repo_leaves_no_old_project_link(self):
        projects = [project(1, "Renamed-App")]
        featured = select_featured(projects)
        markdown = render_projects_markdown(projects, featured, projects[0])
        self.assertIn("Renamed-App", markdown)
        self.assertNotIn("Old-Name", markdown)
        self.assertNotIn("](None)", markdown)

    def test_spotlight_uses_only_working_live_projects(self):
        code_only = project(1, "Code-Only", live=False)
        live = project(2, "Live-App", live=True)
        self.assertIsNone(select_spotlight([code_only]))
        self.assertEqual(select_spotlight([code_only, live])["name"], "Live-App")

    def test_spotlight_rotates_between_months(self):
        projects = [project(1, "First-App"), project(2, "Second-App")]
        january = select_spotlight(projects, date(2026, 1, 15))
        february = select_spotlight(projects, date(2026, 2, 15))
        self.assertNotEqual(january["name"], february["name"])

    def test_metadata_is_automatic_with_polished_fallbacks(self):
        repo = {"name": "To-Do-List", "description": "", "language": "HTML"}
        self.assertIn("daily tasks", project_description(repo))
        repo["description"] = "A completely new purpose for this repository, with details."
        self.assertEqual(project_description(repo), repo["description"])
        repo["name"] = "Brand-New-Repo"
        repo["description"] = ""
        self.assertEqual(project_description(repo), "A public HTML project by jinosabu1999.")

    def test_cards_are_valid_svg_and_never_render_none(self):
        data = {"stars": 21, "prs": 5, "followers": 2, "languages": {"HTML": 1}}
        achievements = build_achievements(data, project_count=18, live_count=15)
        sample = project(1, "Sample-App")
        for theme in ("dark", "light"):
            for svg in (render_achievements(achievements, theme),
                        render_spotlight(sample, theme, date(2026, 12, 6))):
                root = ET.fromstring(svg)
                self.assertEqual(root.tag.rsplit("}", 1)[-1], "svg")
                self.assertNotIn("(None)", svg)
                self.assertNotIn(">None<", svg)


if __name__ == "__main__":
    unittest.main(verbosity=2)