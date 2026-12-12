"""CLI end to end, including exit codes."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from support import LEGACY, PORTED, REPO_ROOT, SENSOR

from qnxpulse import cli


def run(*argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as exit_signal:      # argparse --version / errors
            code = exit_signal.code
    return code, out.getvalue(), err.getvalue()


class ScanCommandTests(unittest.TestCase):
    def test_scan_text(self):
        code, out, _ = run("scan", str(LEGACY))
        self.assertEqual(code, 0)
        self.assertIn("QNX 8.0 readiness", out)
        self.assertIn("QPX101", out)

    def test_scan_json(self):
        code, out, _ = run("scan", str(SENSOR), "--format", "json")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["score"]["total"], 100)

    def test_scan_markdown(self):
        code, out, _ = run("scan", str(LEGACY), "--format", "md", "--limit", "2")
        self.assertEqual(code, 0)
        self.assertIn("# QNXPulse report", out)

    def test_scan_html(self):
        code, out, _ = run("scan", str(SENSOR), "--format", "html")
        self.assertEqual(code, 0)
        self.assertIn("<!doctype html>", out.lower())

    def test_scan_out_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run("scan", str(SENSOR), "--out", tmp)
            self.assertEqual(code, 0)
            self.assertTrue((Path(tmp) / "sensor-fusion-node.json").is_file())
            self.assertIn("wrote", out)

    def test_fail_under(self):
        code, _, _ = run("scan", str(LEGACY), "--fail-under", "80")
        self.assertEqual(code, 1)
        code, _, _ = run("scan", str(SENSOR), "--fail-under", "80")
        self.assertEqual(code, 0)

    def test_missing_project(self):
        code, _, err = run("scan", "/definitely/not/here")
        self.assertEqual(code, 2)

    def test_limit(self):
        code, out, _ = run("scan", str(LEGACY), "--limit", "3")
        self.assertEqual(code, 0)
        self.assertIn("more (see the full report)", out)


class BuildfileCommandTests(unittest.TestCase):
    def test_generate(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run("buildfile", str(SENSOR), "--out", tmp, "--name", "fusion")
            self.assertEqual(code, 0)
            self.assertIn("buildfile validates: PASS", out)
            self.assertTrue((Path(tmp) / "images" / "fusion.build").is_file())
            self.assertTrue((Path(tmp) / "secpol" / "fusion.pol").is_file())
            self.assertTrue((Path(tmp) / "cmake" / "qnx800-toolchain.cmake").is_file())

    def test_stdout_mode(self):
        code, out, _ = run("buildfile", str(SENSOR), "--stdout", "--name", "fusion")
        self.assertEqual(code, 0)
        self.assertIn("[virtual=aarch64le,raw]", out)
        self.assertIn("type", out)

    def test_instrumented_and_no_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run("buildfile", str(SENSOR), "--out", tmp, "--instrument", "--no-secpol")
            self.assertEqual(code, 0)
            text = (Path(tmp) / "images" / "sensor_fusion_node.build").read_text()
            self.assertIn("procnto-smp-instr", text)
            self.assertNotIn("secpolpush", text)

    def test_bad_directory(self):
        code, _, _ = run("buildfile", "/definitely/not/here")
        self.assertEqual(code, 2)


class ValidateCommandTests(unittest.TestCase):
    def test_valid_project(self):
        code, out, _ = run("validate", str(SENSOR))
        self.assertEqual(code, 0)
        self.assertIn("PASS", out)

    def test_broken_buildfile(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.build"
            path.write_text("[virtual=aarch64le,raw] startup-x\n[madeup=1] libc.so\n")
            code, out, _ = run("validate", str(path))
            self.assertEqual(code, 1)
            self.assertIn("BF010", out)

    def test_json_output(self):
        code, out, _ = run("validate", str(SENSOR), "--json")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertTrue(payload[0]["ok"])


class MigrateCommandTests(unittest.TestCase):
    def test_plan_and_annotations(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run("migrate", str(LEGACY), "--out", tmp)
            self.assertEqual(code, 0)
            self.assertTrue((Path(tmp) / "PORTING-PLAN.md").is_file())
            self.assertTrue((Path(tmp) / "annotations.diff").is_file())
            self.assertTrue((Path(tmp) / "annotated" / "src" / "acq_daemon.c").is_file())

    def test_plan_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _, _ = run("migrate", str(LEGACY), "--out", tmp, "--plan-only")
            self.assertEqual(code, 0)
            self.assertFalse((Path(tmp) / "annotated").exists())


class MiscCommandTests(unittest.TestCase):
    def test_rules(self):
        code, out, _ = run("rules")
        self.assertEqual(code, 0)
        self.assertIn("Linux → QNX portability", out)
        self.assertIn("rules total", out)

    def test_rules_json(self):
        code, out, _ = run("rules", "--json")
        self.assertEqual(code, 0)
        self.assertIsInstance(json.loads(out), list)

    def test_rules_category_filter(self):
        code, out, _ = run("rules", "--category", "security")
        self.assertEqual(code, 0)
        self.assertNotIn("QPX101", out)

    def test_doctor(self):
        code, out, _ = run("doctor")
        self.assertEqual(code, 0)
        self.assertIn("rule database", out)

    def test_version_flag(self):
        code, out, _ = run("--version")
        self.assertEqual(code, 0)

    def test_requires_a_command(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                cli.build_parser().parse_args([])
        self.assertEqual(caught.exception.code, 2)

    def test_demo_into_temp_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run("demo", "--out", tmp)
            self.assertEqual(code, 0)
            self.assertIn("before", out)
            self.assertTrue((Path(tmp) / "sensor-fusion-node.json").is_file())
            self.assertTrue((Path(tmp) / "build" / "sensor-fusion-node").is_dir())


if __name__ == "__main__":
    unittest.main()
