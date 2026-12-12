"""Migration helpers: annotation and plan."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support import LEGACY, REPO_ROOT  # noqa: F401

from qnxpulse import migrate as M
from qnxpulse import scanner as SC


class AnnotationTests(unittest.TestCase):
    def test_annotation_is_inserted_above_the_line(self):
        text = "int main(void)\n{\n    malloc(4);\n}\n"
        findings = [{"rule": "QRT201", "title": "Heap allocation", "line": 3,
                     "qnx": "Use a pool. Done."}]
        out = M.annotate_source(text, findings)
        lines = out.splitlines()
        self.assertIn("QNXPULSE[QRT201]", lines[2])
        self.assertEqual(lines[3], "    malloc(4);")

    def test_annotation_keeps_indentation(self):
        text = "void f(void)\n{\n\tfree(p);\n}\n"
        findings = [{"rule": "QRT201", "title": "t", "line": 3, "qnx": "x."}]
        out = M.annotate_source(text, findings)
        self.assertTrue(out.splitlines()[2].startswith("\t// QNXPULSE"))

    def test_no_findings_means_no_change(self):
        text = "int x;\n"
        self.assertEqual(M.annotate_source(text, []), text)

    def test_multiple_findings_on_one_line(self):
        text = "a\nmalloc(1);\n"
        findings = [
            {"rule": "QRT201", "title": "t1", "line": 2, "qnx": "x."},
            {"rule": "QRT205", "title": "t2", "line": 2, "qnx": "y."},
        ]
        out = M.annotate_source(text, findings)
        self.assertEqual(out.count("QNXPULSE["), 2)

    def test_annotate_tree(self):
        report = SC.scan_project(LEGACY)
        with tempfile.TemporaryDirectory() as tmp:
            result = M.annotate_tree(LEGACY, report, Path(tmp) / "copy")
            self.assertTrue(result["files"])
            for item in result["files"]:
                self.assertIn("QNXPULSE[", (Path(tmp) / "copy" / item["file"]).read_text())
                self.assertIn("@@", item["diff"])
            # the original must be untouched
            original = (LEGACY / "src" / "acq_daemon.c").read_text()
            self.assertNotIn("QNXPULSE[", original)

    def test_annotated_copy_still_has_the_code(self):
        report = SC.scan_project(LEGACY)
        with tempfile.TemporaryDirectory() as tmp:
            M.annotate_tree(LEGACY, report, Path(tmp) / "copy")
            annotated = (Path(tmp) / "copy" / "src" / "acq_daemon.c").read_text()
            self.assertIn("epoll_create1", annotated)
            self.assertIn("malloc(sizeof *sample)", annotated)


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = SC.scan_project(LEGACY)
        cls.plan = M.migration_plan(cls.report)

    def test_phases_are_ordered(self):
        order = ["## 1. Make it compile", "## 2. Make it deterministic",
                 "## 3. Make it least-privilege", "## 4. Make it observable"]
        positions = [self.plan.index(heading) for heading in order if heading in self.plan]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("## 1. Make it compile", self.plan)

    def test_plan_lists_rule_ids_and_sites(self):
        self.assertIn("QPX101", self.plan)
        self.assertIn("src/acq_daemon.c:", self.plan)
        self.assertIn("- [ ]", self.plan)

    def test_plan_ends_with_commands(self):
        self.assertIn("python3 -m qnxpulse buildfile", self.plan)
        self.assertIn("python3 -m qnxpulse validate", self.plan)

    def test_clean_project_has_no_phases(self):
        clean = SC.scan_project(REPO_ROOT / "examples" / "sensor-fusion-node")
        plan = M.migration_plan(clean)
        self.assertNotIn("## 1. Make it compile", plan)
        self.assertIn("Then generate the QNX artefacts", plan)


if __name__ == "__main__":
    unittest.main()
