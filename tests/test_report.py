"""Report rendering: JSON, Markdown, HTML."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from support import LEGACY, PORTED

from qnxpulse import report as REP
from qnxpulse import scanner as SC


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = SC.scan_project(LEGACY)
        cls.clean = SC.scan_project(PORTED)

    def test_json_round_trip(self):
        text = REP.to_json(self.report)
        self.assertEqual(json.loads(text)["score"], self.report["score"])

    def test_markdown_has_the_sections(self):
        text = REP.render_markdown(self.report)
        for heading in ("# QNXPulse report", "## QNX 8.0 readiness", "## Findings",
                        "## What to change", "## Score breakdown"):
            self.assertIn(heading, text)
        self.assertIn("QPX101", text)
        self.assertIn("https://", text)

    def test_markdown_limit(self):
        text = REP.render_markdown(self.report, limit=3)
        self.assertEqual(text.count("### 1."), 1)
        self.assertNotIn("### 4.", text)

    def test_clean_markdown(self):
        text = REP.render_markdown(self.clean)
        self.assertIn("100 / 100", text)
        self.assertNotIn("## Findings", text)

    def test_html_is_self_contained(self):
        html = REP.render_html(self.report)
        self.assertIn("<!doctype html>", html.lower())
        self.assertNotIn("<script src=", html)
        self.assertNotIn("http://", html.split("<footer>")[0].replace("https://", ""))
        self.assertIn("readiness", html)
        self.assertIn("QPX101", html)

    def test_html_gauge_reflects_score(self):
        html = REP.render_html(self.report)
        self.assertIn(f">{self.report['score']['total']}</text>", html)

    def test_html_escapes_finding_text(self):
        report = json.loads(json.dumps(self.report))
        report["findings"][0]["message"] = "<script>alert(1)</script>"
        report["findings"][0]["snippet"] = "a < b && c > d"
        html = REP.render_html(report)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("a &lt; b &amp;&amp; c &gt; d", html)

    def test_html_has_build_validation_section(self):
        html = REP.render_html(self.clean)
        self.assertIn("Buildfile validation", html)

    def test_write_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = REP.write_reports(self.report, tmp)
            self.assertEqual(len(paths), 3)
            for path in map(Path, paths):
                self.assertTrue(path.is_file())
                self.assertGreater(path.stat().st_size, 100)
            self.assertTrue((Path(tmp) / "legacy-linux-daemon.html").is_file())

    def test_write_reports_custom_stem(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = REP.write_reports(self.report, tmp, stem="custom")
            self.assertTrue(any(path.endswith("custom.md") for path in paths))


if __name__ == "__main__":
    unittest.main()
