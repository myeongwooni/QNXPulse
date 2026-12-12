"""Scanner behaviour: source preparation, structure, rules, scoring."""

from __future__ import annotations

import unittest

from support import LEGACY, PORTED, SENSOR, finding, rules_hit

from qnxpulse import scanner as SC


class SourcePreparationTests(unittest.TestCase):
    def test_lengths_and_lines_are_preserved(self):
        text = 'int a; // comment\nchar *s = "/* not a comment */";\nint b;\n'
        source = SC.prepare_source(text)
        self.assertEqual(len(source.stripped), len(text))
        self.assertEqual(len(source.code), len(text))
        self.assertEqual(source.stripped.count("\n"), text.count("\n"))

    def test_line_comments_are_blanked(self):
        source = SC.prepare_source("x = 1; // prctl(0)\n")
        self.assertNotIn("prctl", source.stripped)
        self.assertEqual(source.line_of(source.stripped.index("x")), 1)

    def test_block_comments_keep_newlines(self):
        text = "a\n/* one\ntwo */\nb\n"
        source = SC.prepare_source(text)
        self.assertNotIn("one", source.stripped)
        self.assertEqual(source.line_of(text.index("b")), 4)

    def test_string_literals_survive_in_stripped_but_not_in_code(self):
        text = 'const char *p = "/sys/class/hwmon";\n'
        source = SC.prepare_source(text)
        self.assertIn("/sys/class/hwmon", source.stripped)
        self.assertNotIn("hwmon", source.code)

    def test_in_string_detects_matches_inside_literals(self):
        text = 'puts("call epoll_create1 now");\n'
        source = SC.prepare_source(text)
        offset = source.stripped.index("epoll_create1")
        self.assertTrue(source.in_string(offset))

    def test_column_of_is_one_based(self):
        source = SC.prepare_source("    foo();\n")
        self.assertEqual(source.column_of(source.stripped.index("foo")), 5)

    def test_line_text_returns_the_raw_line(self):
        source = SC.prepare_source("one\ntwo // x\nthree\n")
        self.assertEqual(source.line_text(2), "two // x")


class FunctionMapTests(unittest.TestCase):
    CODE = """
static void *acq_thread(void *arg)
{
    while (1) {
        malloc(4);
    }
    return NULL;
}

int main(void)
{
    malloc(8);
    return 0;
}
"""

    def test_finds_functions(self):
        names = {span.name for span in SC.find_functions(SC.prepare_source(self.CODE).code)}
        self.assertEqual(names, {"acq_thread", "main"})

    def test_enclosing_function(self):
        source = SC.prepare_source(self.CODE)
        spans = SC.find_functions(source.code)
        offset = source.code.index("malloc(4)")
        self.assertEqual(SC.enclosing_function(spans, offset).name, "acq_thread")

    def test_inside_loop(self):
        source = SC.prepare_source(self.CODE)
        spans = SC.find_functions(source.code)
        inside = SC.enclosing_function(spans, source.code.index("malloc(4)"))
        outside = SC.enclosing_function(spans, source.code.index("malloc(8)"))
        self.assertTrue(SC.inside_loop(source.code, inside, source.code.index("malloc(4)")))
        self.assertFalse(SC.inside_loop(source.code, outside, source.code.index("malloc(8)")))

    def test_keywords_are_not_functions(self):
        code = "int f(void) { if (x) { while (y) { } } return 0; }\n"
        names = [span.name for span in SC.find_functions(SC.prepare_source(code).code)]
        self.assertEqual(names, ["f"])

    def test_hot_name_matching(self):
        self.assertTrue(SC.HOT_NAME_RE.search("acq_thread"))
        self.assertTrue(SC.HOT_NAME_RE.search("poll_loop"))
        self.assertFalse(SC.HOT_NAME_RE.search("report_gen"))


class LegacyScanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = SC.scan_project(LEGACY)

    def test_linux_interfaces_are_found(self):
        hit = rules_hit(self.report)
        for rule in ("QPX101", "QPX102", "QPX103", "QPX104", "QPX105", "QPX106", "QPX109", "QPX111"):
            self.assertIn(rule, hit)

    def test_real_time_problems_are_found(self):
        hit = rules_hit(self.report)
        for rule in ("QRT201", "QRT202", "QRT203", "QRT204", "QRT205"):
            self.assertIn(rule, hit)

    def test_build_problems_are_found(self):
        hit = rules_hit(self.report)
        for rule in ("QB201", "QB202", "QB203"):
            self.assertIn(rule, hit)

    def test_score_is_low(self):
        self.assertLess(self.report["score"]["total"], 40)
        self.assertEqual(self.report["score"]["grade"], "F")

    def test_project_checks_fire(self):
        hit = rules_hit(self.report)
        self.assertIn("QPR501", hit)   # no buildfile
        self.assertIn("QPR504", hit)   # no QNX toolchain

    def test_findings_point_at_real_lines(self):
        for item in self.report["findings"][:40]:
            if not item["file"] or item["context"] == "project":
                continue
            path = LEGACY / item["file"]
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            self.assertGreaterEqual(item["line"], 1)
            self.assertLessEqual(item["line"], len(lines))
            self.assertTrue(item["snippet"])

    def test_summary_matches_findings(self):
        counted = sum(self.report["summary"].values())
        self.assertEqual(counted, len(self.report["findings"]))

    def test_report_is_deterministic(self):
        again = SC.scan_project(LEGACY)
        self.assertEqual(again, self.report)

    def test_scan_does_not_modify_the_project(self):
        marker = sorted(p.name for p in LEGACY.rglob("*"))
        SC.scan_project(LEGACY)
        self.assertEqual(marker, sorted(p.name for p in LEGACY.rglob("*")))


class IgnoreFileTests(unittest.TestCase):
    def test_repository_ignore_file_keeps_self_scan_clean(self):
        from support import REPO_ROOT
        report = SC.scan_project(REPO_ROOT)
        self.assertIn("examples/legacy-linux-daemon/", report["project"]["ignored"])
        self.assertEqual(report["score"]["total"], 100)

    def test_custom_ignore_file(self):
        import tempfile
        from pathlib import Path as _Path
        with tempfile.TemporaryDirectory() as tmp:
            root = _Path(tmp)
            (root / "keep.c").write_text("int main(void){return 0;}\n")
            (root / "skip").mkdir()
            (root / "skip" / "bad.c").write_text("#include <sys/epoll.h>\nvoid f(void){epoll_create1(0);}\n")
            (root / ".qnxpulseignore").write_text("# demo\nskip/\n")
            report = SC.scan_project(root)
            self.assertEqual([f["file"] for f in report["findings"] if f["context"] != "project"], [])
            self.assertEqual(report["project"]["files_scanned"], 1)

    def test_comment_only_ignore_file(self):
        import tempfile
        from pathlib import Path as _Path
        with tempfile.TemporaryDirectory() as tmp:
            root = _Path(tmp)
            (root / ".qnxpulseignore").write_text("# nothing\n\n")
            self.assertEqual(SC.load_ignore_patterns(root), [])


class PortedScanTests(unittest.TestCase):
    def test_ported_project_is_clean(self):
        report = SC.scan_project(PORTED)
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["score"]["total"], 100)
        self.assertEqual(report["score"]["grade"], "A")

    def test_ported_project_shows_qnx_evidence(self):
        report = SC.scan_project(PORTED)
        names = {signal["name"] for signal in report["signals"]}
        for name in ("channel", "msgreceive", "resmgr", "slog2", "prio-inherit", "secpol-policy", "monotonic"):
            self.assertIn(name, names)

    def test_build_validation_is_embedded(self):
        report = SC.scan_project(PORTED)
        self.assertTrue(report["build_validation"])
        self.assertTrue(all(item["ok"] for item in report["build_validation"]))

    def test_sensor_node_is_clean_and_instrumented(self):
        report = SC.scan_project(SENSOR)
        self.assertEqual(report["findings"], [])
        self.assertIn("procnto-smp-instr", (SENSOR / "images" / "sensor-fusion-node.build").read_text())

    def test_score_gap_between_before_and_after(self):
        before = SC.scan_project(LEGACY)["score"]["total"]
        after = SC.scan_project(PORTED)["score"]["total"]
        self.assertGreaterEqual(after - before, 50)


class ScoringTests(unittest.TestCase):
    def _signal(self, name="channel", hits=1):
        return {"name": name, "label": name, "pattern": "", "hits": hits, "docs": ""}

    def _finding(self, rule_id):
        rule = SC.R.RULES_BY_ID[rule_id]
        return {"rule": rule_id, "title": rule.title, "severity": rule.severity,
                "category": rule.category, "file": "a.c", "line": 1}

    def test_clean_project_scores_100(self):
        score = SC.score_report([], [])
        self.assertEqual(score["total"], 100)
        self.assertEqual(score["grade"], "A")

    def test_bonus_is_capped(self):
        score = SC.score_report([], [self._signal(f"s{i}") for i in range(20)])
        self.assertEqual(score["bonus"], SC.R.SIGNAL_BONUS_CAP)
        self.assertEqual(score["total"], 100)

    def test_more_findings_lower_the_score(self):
        one = SC.score_report([self._finding("QPX101")], [])["total"]
        two = SC.score_report([self._finding("QPX101"), self._finding("QRT201")], [])["total"]
        self.assertGreater(one, two)

    def test_critical_hurts_more_than_low(self):
        critical = SC.score_report([self._finding("QPX101")], [])["total"]
        low = SC.score_report([self._finding("QB201")], [])["total"]
        self.assertLess(critical, low)

    def test_repeats_have_diminishing_returns(self):
        once = SC.score_report([self._finding("QPX101")], [])["penalty"]
        four = SC.score_report([self._finding("QPX101")] * 4, [])["penalty"]
        ten = SC.score_report([self._finding("QPX101")] * 10, [])["penalty"]
        self.assertLess(once, four)
        self.assertEqual(four, ten)   # capped at 4 occurrences

    def test_score_never_negative(self):
        findings = [self._finding(rule_id) for rule_id in SC.R.RULES_BY_ID] * 5
        score = SC.score_report(findings, [])
        self.assertGreaterEqual(score["total"], 0)

    def test_by_category_reports_every_category(self):
        score = SC.score_report([self._finding("QPX101")], [])
        self.assertEqual(set(score["by_category"]), set(SC.R.CATEGORY_LABELS))

    def test_non_lint_rules_do_not_deduct(self):
        score = SC.score_report([self._finding("QPX119")], [])
        self.assertEqual(score["penalty"], 0)
        self.assertEqual(score["total"], 100)

    def test_grade_boundaries(self):
        self.assertEqual(SC.score_report([], [])["grade"], "A")
        score = SC.score_report([self._finding("QRT201"), self._finding("QRT202"),
                                 self._finding("QRT203"), self._finding("QB201")], [])
        self.assertIn(score["grade"], {"B", "C"})


class ClassificationTests(unittest.TestCase):
    def test_kinds(self):
        from pathlib import Path
        cases = {
            "a.c": "c", "b.h": "c", "c.cpp": "cpp", "d.hpp": "cpp",
            "CMakeLists.txt": "cmake", "x.cmake": "cmake",
            "Makefile": "make", "y.mk": "make",
            "z.build": "build", "p.pol": "secpol", "r.sh": "shell",
            "s.txt": None, "t.md": None,
        }
        for name, expected in cases.items():
            self.assertEqual(SC.classify_file(Path(name)), expected, name)

    def test_unknown_project_raises(self):
        with self.assertRaises(FileNotFoundError):
            SC.scan_project("/nonexistent/qnxpulse")


if __name__ == "__main__":
    unittest.main()
