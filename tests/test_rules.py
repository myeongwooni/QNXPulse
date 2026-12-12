"""Invariants of the rule database."""

from __future__ import annotations

import re
import unittest

from support import REPO_ROOT  # noqa: F401  (adds the repo to sys.path)

from qnxpulse import rules as R


class RuleDatabaseTests(unittest.TestCase):
    def test_ids_are_unique(self):
        ids = [rule.id for rule in R.ALL_RULES]
        self.assertEqual(len(ids), len(set(ids)))

    def test_id_format(self):
        for rule in R.ALL_RULES:
            self.assertRegex(rule.id, r"^Q[A-Z]{1,3}\d{3}$", rule.id)

    def test_every_rule_has_a_known_category_and_severity(self):
        for rule in R.ALL_RULES:
            self.assertIn(rule.category, R.CATEGORY_LABELS, rule.id)
            self.assertIn(rule.severity, R.SEVERITY_WEIGHTS, rule.id)

    def test_every_rule_has_text_and_patterns(self):
        for rule in R.ALL_RULES:
            self.assertTrue(rule.title.strip(), rule.id)
            self.assertTrue(rule.message.strip(), rule.id)
            self.assertTrue(rule.qnx.strip(), rule.id)
            self.assertTrue(rule.patterns, rule.id)

    def test_patterns_compile(self):
        for rule in R.ALL_RULES:
            for pattern in rule.patterns:
                with self.subTest(rule=rule.id, pattern=pattern):
                    re.compile(pattern)

    def test_documented_rules_cite_qnx(self):
        for rule in R.ALL_RULES:
            for url in rule.docs:
                self.assertTrue(url.startswith("https://"), f"{rule.id}: {url}")
            if rule.lint:
                self.assertTrue(rule.docs, f"{rule.id} needs at least one QNX doc link")

    def test_categories_are_all_used(self):
        used = {rule.category for rule in R.ALL_RULES}
        self.assertEqual(used, set(R.CATEGORY_LABELS))

    def test_severity_weights_are_ordered(self):
        weights = R.SEVERITY_WEIGHTS
        self.assertGreater(weights["critical"], weights["high"])
        self.assertGreater(weights["high"], weights["medium"])
        self.assertGreater(weights["medium"], weights["low"])
        self.assertEqual(weights["info"], 0)

    def test_rule_table_is_serialisable(self):
        table = R.rule_table()
        self.assertEqual(len(table), len(R.ALL_RULES))
        first = table[0]
        for key in ("id", "title", "category", "severity", "message", "qnx", "docs"):
            self.assertIn(key, first)
        self.assertIsInstance(first["docs"], list)

    def test_lint_rules_exclude_informational_noise(self):
        lint_ids = {rule.id for rule in R.lint_rules()}
        self.assertNotIn("QPX119", lint_ids)   # event-library port note
        self.assertNotIn("QOBS402", lint_ids)  # tracing hint
        self.assertIn("QPX101", lint_ids)

    def test_qnx_signals_compile_and_are_unique(self):
        names = [signal.name for signal in R.QNX_SIGNALS]
        self.assertEqual(len(names), len(set(names)))
        for signal in R.QNX_SIGNALS:
            re.compile(signal.pattern)
            self.assertTrue(signal.label.strip())


if __name__ == "__main__":
    unittest.main()
