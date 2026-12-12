"""The bundled examples must stay internally consistent.

These are shipped as build inputs for QNX projects, so the test suite checks the
things a broken example would get wrong: unbalanced C, a buildfile that names a
binary the project does not build, a startup type the policy never declares, or
a README that forgot which QNX version, target and toolchain it is for.
"""

from __future__ import annotations

import re
import unittest

from support import EXAMPLES, LEGACY, PORTED, SENSOR

from qnxpulse import scanner as SC

EXAMPLES_BY_NAME = {
    "legacy-linux-daemon": LEGACY,
    "legacy-linux-daemon-qnx": PORTED,
    "sensor-fusion-node": SENSOR,
}

QNX_EXAMPLES = (PORTED, SENSOR)


def c_sources(root):
    return [path for path in root.rglob("*") if path.suffix in {".c", ".h", ".cpp"}]


class SourceShapeTests(unittest.TestCase):
    def test_delimiters_are_balanced(self):
        for root in EXAMPLES_BY_NAME.values():
            for path in c_sources(root):
                with self.subTest(path=str(path)):
                    code = SC.prepare_source(path.read_text(encoding="utf-8")).code
                    for opener, closer in (("{", "}"), ("(", ")"), ("[", "]")):
                        self.assertEqual(code.count(opener), code.count(closer), path.name)

    def test_every_c_file_has_a_header_guard_or_is_a_source(self):
        for path in c_sources(SENSOR) + c_sources(PORTED):
            text = path.read_text()
            if path.suffix == ".h":
                self.assertIn("#ifndef", text, path.name)
                self.assertIn("#endif", text, path.name)

    def test_no_tabs_or_trailing_whitespace_in_c(self):
        for root in EXAMPLES_BY_NAME.values():
            for path in c_sources(root):
                text = path.read_text()
                self.assertNotIn("\t", text, path.name)
                self.assertFalse(
                    [line for line in text.splitlines() if line.rstrip() != line and line.strip()],
                    f"trailing whitespace in {path.name}",
                )


class QnxProjectTests(unittest.TestCase):
    def test_required_build_inputs_exist(self):
        for root in QNX_EXAMPLES:
            with self.subTest(root=root.name):
                self.assertTrue((root / "CMakeLists.txt").is_file())
                self.assertTrue((root / "cmake" / "qnx800-toolchain.cmake").is_file())
                self.assertTrue(list((root / "images").glob("*.build")))
                self.assertTrue(list((root / "secpol").glob("*.pol")))
                self.assertTrue((root / "README.md").is_file())

    def test_buildfile_names_the_binaries_the_project_builds(self):
        for root in QNX_EXAMPLES:
            with self.subTest(root=root.name):
                cmake = (root / "CMakeLists.txt").read_text()
                binaries = set(re.findall(r"add_executable\s*\(\s*([A-Za-z0-9_.\-]+)", cmake))
                buildfile = next((root / "images").glob("*.build")).read_text()
                for binary in binaries:
                    self.assertIn(binary, buildfile)

    def test_startup_types_are_declared_in_the_policy(self):
        for root in QNX_EXAMPLES:
            with self.subTest(root=root.name):
                buildfile = next((root / "images").glob("*.build")).read_text()
                policy = next((root / "secpol").glob("*.pol")).read_text()
                declared = set(re.findall(r"(?m)^\s*type\s+([A-Za-z_]\w*)\s*;", policy))
                used = set(re.findall(r"-T\s+([A-Za-z_]\w*)", buildfile))
                self.assertTrue(used)
                self.assertEqual(used - declared, set(), f"{root.name}: undeclared types")

    def test_policy_attaches_a_path_for_the_service(self):
        for root in QNX_EXAMPLES:
            policy = next((root / "secpol").glob("*.pol")).read_text()
            self.assertIn("allow_attach", policy)
            self.assertIn("channel connect", policy)

    def test_readme_states_version_target_and_toolchain(self):
        for root in QNX_EXAMPLES:
            with self.subTest(root=root.name):
                readme = (root / "README.md").read_text()
                self.assertIn("8.0", readme)
                self.assertIn("QEMU", readme)
                self.assertIn("gcc_ntoaarch64le", readme)

    def test_toolchain_file_targets_aarch64(self):
        for root in QNX_EXAMPLES:
            text = (root / "cmake" / "qnx800-toolchain.cmake").read_text()
            self.assertIn("CMAKE_SYSTEM_NAME QNX", text)
            self.assertIn("gcc_ntoaarch64le", text)
            self.assertIn("_QNX_SOURCE", text)


class ScoreContractTests(unittest.TestCase):
    """The numbers quoted in examples/README.md and the codelab."""

    def test_before_and_after(self):
        before = SC.scan_project(LEGACY)["score"]
        after = SC.scan_project(PORTED)["score"]
        self.assertEqual(before["total"], 31)
        self.assertEqual(before["grade"], "F")
        self.assertEqual(after["total"], 100)
        self.assertEqual(after["grade"], "A")

    def test_sensor_node(self):
        self.assertEqual(SC.scan_project(SENSOR)["score"]["total"], 100)

    def test_examples_readme_documents_the_numbers(self):
        text = (EXAMPLES / "README.md").read_text()
        self.assertIn("31/100", text)
        self.assertIn("100/100", text)

    def test_no_example_contains_secrets(self):
        pattern = re.compile(r"(api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]+", re.I)
        for root in EXAMPLES_BY_NAME.values():
            for path in root.rglob("*"):
                if path.is_file() and path.suffix in {".c", ".h", ".cpp", ".build", ".pol", ".txt", ".cmake", ".md", ".sh"}:
                    self.assertIsNone(pattern.search(path.read_text(encoding="utf-8", errors="replace")),
                                      str(path))


if __name__ == "__main__":
    unittest.main()
