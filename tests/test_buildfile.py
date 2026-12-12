"""Generator behaviour: buildfile, policy, toolchain, bundle."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support import PORTED, SENSOR

from qnxpulse import buildfile as B
from qnxpulse import validate as V


class InferenceTests(unittest.TestCase):
    def test_binaries_from_cmake(self):
        self.assertEqual(B.infer_binaries(SENSOR), ["sensor-fusion-node", "sensor-probe"])

    def test_binaries_from_makefile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Makefile").write_text("APPS = alpha beta\nall:\n\tqcc -o alpha alpha.c\n")
            self.assertEqual(B.infer_binaries(root), ["alpha", "beta"])

    def test_spec_defaults(self):
        spec = B.infer_spec(SENSOR)
        self.assertEqual(spec.name, "sensor_fusion_node")
        self.assertEqual(spec.arch, "aarch64le")
        self.assertEqual(spec.resolved_startup(), "startup-qemu-aarch64")
        self.assertEqual(spec.services[0].path, "/proc/boot/sensor-fusion-node")
        self.assertEqual(spec.services[0].attach_paths, ["/dev/sensor-fusion-node"])
        self.assertTrue(spec.services[0].started)
        self.assertFalse(spec.services[1].started)

    def test_name_is_sanitised(self):
        spec = B.infer_spec(PORTED, name="Acq Daemon!")
        self.assertEqual(spec.name, "acq_daemon")

    def test_identifier_starting_with_digit(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = B.infer_spec(Path(tmp), name="2fast")
            self.assertEqual(spec.name, "app_2fast")

    def test_services_override(self):
        spec = B.infer_spec(SENSOR, services=["custom-node"])
        self.assertEqual([s.binary for s in spec.services], ["custom-node"])

    def test_x86_profile(self):
        spec = B.infer_spec(SENSOR, arch="x86_64", profile="qemu-x86_64")
        self.assertEqual(spec.resolved_startup(), "startup-bios")


class BuildfileRenderTests(unittest.TestCase):
    def setUp(self):
        self.spec = B.infer_spec(SENSOR, name="sensor-fusion-node")
        self.text = B.render_buildfile(self.spec)

    def test_header_names_target_and_kernel(self):
        self.assertIn("QNX 8.0 IFS buildfile", self.text)
        self.assertIn("[virtual=aarch64le,raw] startup-qemu-aarch64", self.text)
        self.assertIn("[virtual=aarch64le,elf] procnto-smp", self.text)

    def test_startup_order(self):
        body = self.text
        self.assertLess(body.index("secpolpush"), body.index("slogger2"))
        self.assertLess(body.index("slogger2"), body.index("io-sock"))
        self.assertLess(body.index("io-sock"), body.index("sensor-fusion-node"))

    def test_services_use_types_and_uids(self):
        self.assertIn("on -T sensor_fusion_node_t -u 30:30 /proc/boot/sensor-fusion-node", self.text)
        self.assertIn("waitfor /dev/sensor-fusion-node", self.text)

    def test_unstarted_binary_is_in_the_image_but_not_started(self):
        self.assertIn("sensor-probe=build/sensor-probe", self.text)
        self.assertNotIn("on -T sensor_probe_t", self.text)

    def test_libraries_have_no_version_numbers(self):
        for line in self.text.splitlines():
            if line.startswith("lib") and line.endswith(".so"):
                self.assertNotRegex(line, r"\.so\.\d")
        self.assertIn("libsocket.so", self.text)

    def test_secpol_bin_and_loader_present(self):
        self.assertIn("[uid=0 gid=0 perms=0644] secpol.bin", self.text)
        self.assertIn("[+optional] ldqnx-64.so.2", self.text)

    def test_instrumented_kernel(self):
        spec = B.infer_spec(SENSOR, instrumented=True)
        self.assertIn("procnto-smp-instr", B.render_buildfile(spec))

    def test_no_secpol_variant(self):
        spec = B.infer_spec(SENSOR, with_secpol=False)
        text = B.render_buildfile(spec)
        self.assertNotIn("secpolpush", text)
        self.assertNotIn("secpol.bin", text)

    def test_network_can_be_disabled(self):
        spec = B.infer_spec(SENSOR)
        spec.with_network = False
        spec.libraries = ["libc.so"]
        text = B.render_buildfile(spec)
        self.assertNotIn("io-sock", text)

    def test_custom_startup(self):
        spec = B.infer_spec(SENSOR, startup="startup-rpi5")
        self.assertIn("startup-rpi5", B.render_buildfile(spec))

    def test_deterministic(self):
        self.assertEqual(B.render_buildfile(self.spec), B.render_buildfile(self.spec))

    def test_timestamp_is_optional(self):
        stamped = B.render_buildfile(self.spec, timestamp="2026-12-12T00:00:00Z")
        self.assertIn("2026-12-12T00:00:00Z", stamped)

    def test_rendered_buildfile_validates(self):
        policy = B.render_secpol(self.spec)
        result = V.validate_buildfile_text(self.text, policy_text=policy)
        self.assertTrue(result["ok"], result["issues"])
        self.assertEqual(result["counts"]["error"], 0)


class SecpolRenderTests(unittest.TestCase):
    def setUp(self):
        self.spec = B.infer_spec(SENSOR, name="sensor-fusion-node")
        self.policy = B.render_secpol(self.spec)

    def test_types_declared(self):
        for name in ("slogger2_t", "io_sock_t", "sensor_fusion_node_t", "client_t"):
            self.assertIn(f"type {name};", self.policy)

    def test_attach_and_connect(self):
        self.assertIn("allow_attach sensor_fusion_node_t /dev/sensor-fusion-node;", self.policy)
        self.assertIn("allow client_t sensor_fusion_node_t:channel connect;", self.policy)

    def test_priority_ability(self):
        self.assertIn("priority", self.policy)
        self.assertIn("self:ability", self.policy)

    def test_every_started_type_is_declared(self):
        buildfile = B.render_buildfile(self.spec)
        result = V.validate_buildfile_text(buildfile, policy_text=self.policy)
        self.assertFalse([i for i in result["issues"] if i["code"] == "BF036"])

    def test_policy_validates(self):
        result = V.validate_secpol_text(self.policy)
        self.assertTrue(result["ok"], result["issues"])

    def test_no_secpol_means_no_policy(self):
        spec = B.infer_spec(SENSOR, with_secpol=False)
        self.assertNotIn("secpol", B.render_secpol(spec).split("\n")[0].lower())


class ToolchainRenderTests(unittest.TestCase):
    def test_aarch64(self):
        text = B.render_toolchain("aarch64le")
        self.assertIn("set(CMAKE_SYSTEM_NAME QNX)", text)
        self.assertIn("set(CMAKE_SYSTEM_VERSION 8.0)", text)
        self.assertIn("gcc_ntoaarch64le", text)
        self.assertIn("gcc_ntoaarch64le_cxx", text)
        self.assertIn("_QNX_SOURCE", text)
        self.assertIn("CMAKE_CXX_STANDARD 17", text)
        self.assertIn("CMAKE_FIND_ROOT_PATH", text)

    def test_x86_64(self):
        text = B.render_toolchain("x86_64")
        self.assertIn("gcc_ntox86_64", text)
        self.assertIn("set(CMAKE_SYSTEM_PROCESSOR x86_64)", text)

    def test_bad_arch(self):
        with self.assertRaises(ValueError):
            B.render_toolchain("mips")

    def test_toolchain_validates(self):
        for arch in ("aarch64le", "x86_64"):
            result = V.validate_toolchain_text(B.render_toolchain(arch))
            self.assertTrue(result["ok"], (arch, result["issues"]))


class BundleTests(unittest.TestCase):
    def test_write_bundle(self):
        spec = B.infer_spec(SENSOR, name="sensor-fusion-node")
        with tempfile.TemporaryDirectory() as tmp:
            written = B.write_bundle(SENSOR, tmp, spec)
            self.assertEqual(
                sorted(written),
                ["cmake/qnx800-toolchain.cmake", "images/sensor_fusion_node.build",
                 "scripts/build-image.sh", "secpol/sensor_fusion_node.pol"],
            )
            for rel in written:
                self.assertTrue((Path(tmp) / rel).is_file(), rel)
            script = Path(tmp) / "scripts" / "build-image.sh"
            self.assertTrue(script.stat().st_mode & 0o111)
            self.assertIn("mkifs", script.read_text())

    def test_bundle_validates(self):
        spec = B.infer_spec(PORTED, name="acq-daemon")
        with tempfile.TemporaryDirectory() as tmp:
            B.write_bundle(PORTED, tmp, spec)
            result = V.validate_project(tmp)
            self.assertTrue(result["ok"], result["results"])
            self.assertEqual(result["counts"]["error"], 0)

    def test_build_script_mentions_policy(self):
        spec = B.infer_spec(SENSOR, name="sensor-fusion-node")
        script = B.render_build_script(spec)
        self.assertIn("secpolcompile", script)
        self.assertIn("mkifs", script)
        self.assertIn("QNX_TARGET", script)


if __name__ == "__main__":
    unittest.main()
