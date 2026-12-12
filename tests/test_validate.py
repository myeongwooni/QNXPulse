"""Validator behaviour, including the cases it exists for."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support import PORTED, SENSOR

from qnxpulse import buildfile as B
from qnxpulse import validate as V

GOOD_BUILD = """\
[virtual=aarch64le,raw] startup-qemu-aarch64
[virtual=aarch64le,elf] procnto-smp

[+script] startup-script = {
    secpolpush
    on -T slogger2_t -U 20:20 slogger2
    on -T app_t -u 30:30 /proc/boot/app
    waitfor /dev/app
    [+session] ksh -l &
}

[uid=30 gid=30 perms=0755] app=build/app
[uid=0 gid=0 perms=0644] secpol.bin
[+optional] ldqnx-64.so.2
libc.so
"""

GOOD_POLICY = """\
type slogger2_t;
type app_t;

allow app_t slogger2_t:channel connect;
allow_attach app_t /dev/app;
allow app_t self:ability {
    priority
};
"""


def codes(result):
    return [issue["code"] for issue in result["issues"]]


def issues(result, code):
    return [issue for issue in result["issues"] if issue["code"] == code]


class BuildfileParserTests(unittest.TestCase):
    def test_parses_entries_and_inline_block(self):
        parsed = V.parse_buildfile(GOOD_BUILD)
        self.assertEqual(parsed.errors, [])
        self.assertEqual(len(parsed.inline_blocks), 1)
        self.assertIn("secpolpush", "\n".join(parsed.script_lines))
        kernels = [e.filespec for e in parsed.entries if e.filespec.startswith("procnto")]
        self.assertEqual(kernels, ["procnto-smp"])

    def test_sticky_attributes_apply_to_next_entries(self):
        text = "[uid=30 gid=30]\napp=build/app\nlibc.so\n"
        parsed = V.parse_buildfile(text)
        self.assertEqual(parsed.entries[0].attributes["uid"], "30")
        self.assertEqual(parsed.entries[1].attributes["uid"], "30")

    def test_inline_block_keeps_shell_braces(self):
        text = ("[+script] startup-script = {\n"
                "    if [ -x /proc/boot/app ]; then echo ${PATH}; fi\n"
                "}\n"
                "[uid=0 gid=0 perms=0755] app\n")
        parsed = V.parse_buildfile(text)
        self.assertEqual(len(parsed.inline_blocks), 1)
        # one entry for the inline script plus one for the program it installs
        self.assertEqual(len(parsed.entries), 2)
        self.assertEqual(parsed.entries[1].filespec, "app")

    def test_unclosed_attribute_list(self):
        result = V.validate_buildfile_text("[uid=30 app\nlibc.so\n")
        self.assertIn("BF001", codes(result))

    def test_unclosed_inline_block(self):
        result = V.validate_buildfile_text("[+script] s = {\n echo hi\n")
        self.assertIn("BF002", codes(result))

    def test_empty_buildfile(self):
        result = V.validate_buildfile_text("# nothing here\n")
        self.assertIn("BF003", codes(result))


class BuildfileValidationTests(unittest.TestCase):
    def test_good_buildfile_passes(self):
        result = V.validate_buildfile_text(GOOD_BUILD, policy_text=GOOD_POLICY)
        self.assertTrue(result["ok"], result["issues"])
        self.assertEqual(result["stats"]["kernel"], "procnto-smp")
        self.assertEqual(result["stats"]["startup"], "startup-qemu-aarch64")

    def test_unknown_attribute(self):
        result = V.validate_buildfile_text(GOOD_BUILD.replace("[+optional]", "[+madeup]"))
        self.assertIn("BF010", codes(result))
        self.assertFalse(result["ok"])

    def test_boolean_attribute_with_value(self):
        result = V.validate_buildfile_text(GOOD_BUILD.replace("[+optional]", "[optional=yes]"))
        self.assertIn("BF011", codes(result))

    def test_value_attribute_without_value(self):
        result = V.validate_buildfile_text(GOOD_BUILD.replace("perms=0755", "perms"))
        self.assertIn("BF012", codes(result))

    def test_duplicate_target(self):
        text = GOOD_BUILD + "libc.so\n"
        result = V.validate_buildfile_text(text)
        self.assertIn("BF013", codes(result))

    def test_dupignore_silences_duplicate(self):
        text = GOOD_BUILD + "[+dupignore] libc.so\n"
        result = V.validate_buildfile_text(text)
        self.assertNotIn("BF013", codes(result))

    def test_unknown_kernel(self):
        result = V.validate_buildfile_text(GOOD_BUILD.replace("procnto-smp", "procnto-v9"))
        self.assertIn("BF014", codes(result))

    def test_unknown_cpu(self):
        result = V.validate_buildfile_text(GOOD_BUILD.replace("aarch64le,raw", "riscv64,raw"))
        self.assertIn("BF015", codes(result))

    def test_virtual_without_mode(self):
        result = V.validate_buildfile_text(GOOD_BUILD.replace("aarch64le,raw", "aarch64le"))
        self.assertIn("BF016", codes(result))

    def test_world_writable_perms(self):
        result = V.validate_buildfile_text(GOOD_BUILD.replace("perms=0755", "perms=0777"))
        self.assertIn("BF018", codes(result))

    def test_no_startup(self):
        text = GOOD_BUILD.replace("[virtual=aarch64le,raw] startup-qemu-aarch64\n", "")
        self.assertIn("BF021", codes(V.validate_buildfile_text(text)))

    def test_no_kernel(self):
        text = GOOD_BUILD.replace("[virtual=aarch64le,elf] procnto-smp\n", "")
        self.assertIn("BF022", codes(V.validate_buildfile_text(text)))

    def test_secpolpush_without_secpol_bin(self):
        text = GOOD_BUILD.replace("[uid=0 gid=0 perms=0644] secpol.bin\n", "")
        result = V.validate_buildfile_text(text)
        self.assertIn("BF032", codes(result))

    def test_secpol_bin_without_push(self):
        text = GOOD_BUILD.replace("    secpolpush\n", "")
        self.assertIn("BF033", codes(V.validate_buildfile_text(text)))

    def test_untyped_service_with_policy(self):
        text = GOOD_BUILD.replace("on -T app_t -u 30:30 /proc/boot/app",
                                  "on -u 30:30 /proc/boot/app")
        self.assertIn("BF035", codes(V.validate_buildfile_text(text)))

    def test_type_used_but_not_declared(self):
        policy = GOOD_POLICY.replace("type app_t;", "")
        result = V.validate_buildfile_text(GOOD_BUILD, policy_text=policy)
        missing = issues(result, "BF036")
        self.assertTrue(missing)
        self.assertIn("app_t", missing[0]["message"])
        self.assertFalse(result["ok"])

    def test_declared_type_unused_is_info(self):
        policy = GOOD_POLICY + "type unused_t;\n"
        result = V.validate_buildfile_text(GOOD_BUILD, policy_text=policy)
        self.assertIn("BF037", codes(result))

    def test_discontinued_io_pkt_detected(self):
        text = GOOD_BUILD.replace("io-sock", "io-pkt") if "io-sock" in GOOD_BUILD else \
            GOOD_BUILD.replace("libc.so", "io-pkt-v6-hc\nlibc.so")
        self.assertIn("BF031", codes(V.validate_buildfile_text(text)))

    def test_discontinued_string_in_comment_is_ignored(self):
        text = GOOD_BUILD.replace("# --- image contents", "# io-pkt and devnp-* are gone")
        self.assertNotIn("BF031", codes(V.validate_buildfile_text(text)))

    def test_devnp_driver_detected(self):
        text = GOOD_BUILD + "devnp-e1000.so\n"
        self.assertIn("BF031", codes(V.validate_buildfile_text(text)))

    def test_ld_library_path_warning(self):
        text = GOOD_BUILD.replace("    secpolpush", "    export LD_LIBRARY_PATH=/opt/lib\n    secpolpush")
        self.assertIn("BF034", codes(V.validate_buildfile_text(text)))

    def test_repository_buildfiles_pass(self):
        for build in (PORTED / "images" / "acq-daemon.build",
                      SENSOR / "images" / "sensor-fusion-node.build"):
            policy = next((build.parent.parent / "secpol").glob("*.pol"))
            result = V.validate_buildfile_text(
                build.read_text(), path=str(build), policy_text=policy.read_text())
            self.assertTrue(result["ok"], (build, result["issues"]))


class ToolchainValidationTests(unittest.TestCase):
    def test_good_toolchain(self):
        result = V.validate_toolchain_text(B.render_toolchain())
        self.assertTrue(result["ok"], result["issues"])

    def test_missing_system_name(self):
        text = B.render_toolchain().replace("set(CMAKE_SYSTEM_NAME QNX)", "")
        self.assertIn("TC001", codes(V.validate_toolchain_text(text)))

    def test_host_compiler(self):
        text = B.render_toolchain().replace("set(CMAKE_C_COMPILER   ${QCC_EXECUTABLE})",
                                            "set(CMAKE_C_COMPILER /usr/bin/gcc)")
        self.assertIn("TC004", codes(V.validate_toolchain_text(text)))

    def test_bad_target(self):
        text = B.render_toolchain().replace("gcc_ntoaarch64le_cxx", "gcc_ntox86_64le")
        self.assertIn("TC006", codes(V.validate_toolchain_text(text)))

    def test_pthread_flag(self):
        text = B.render_toolchain() + '\nset(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -pthread")\n'
        self.assertIn("TC008", codes(V.validate_toolchain_text(text)))

    def test_cxx11(self):
        text = B.render_toolchain().replace("CMAKE_CXX_STANDARD 17", "CMAKE_CXX_STANDARD 11")
        self.assertIn("TC009", codes(V.validate_toolchain_text(text)))

    def test_helper_library(self):
        text = B.render_toolchain() + '\nset(CMAKE_EXE_LINKER_FLAGS "-lrt -lpthread")\n'
        self.assertIn("TC010", codes(V.validate_toolchain_text(text)))
        text = B.render_toolchain() + "\ntarget_link_libraries(app rt pthread)\n"
        self.assertIn("TC010", codes(V.validate_toolchain_text(text)))

    def test_missing_qnx_source(self):
        text = B.render_toolchain().replace(" -D_QNX_SOURCE", "")
        self.assertIn("TC011", codes(V.validate_toolchain_text(text)))

    def test_missing_find_root_path(self):
        text = B.render_toolchain().replace("set(CMAKE_FIND_ROOT_PATH ${QNX_TARGET})", "")
        self.assertIn("TC012", codes(V.validate_toolchain_text(text)))


class SecpolValidationTests(unittest.TestCase):
    def test_good_policy(self):
        result = V.validate_secpol_text(GOOD_POLICY)
        self.assertTrue(result["ok"], result["issues"])

    def test_missing_semicolon(self):
        result = V.validate_secpol_text("type app_t\n")
        self.assertIn("SP002", codes(result))

    def test_unbalanced_brace(self):
        result = V.validate_secpol_text("allow app_t self:ability {\n    priority\n")
        self.assertIn("SP008", codes(result))

    def test_closing_brace_without_open(self):
        result = V.validate_secpol_text("}\n")
        self.assertIn("SP001", codes(result))

    def test_duplicate_type(self):
        result = V.validate_secpol_text("type a_t;\ntype a_t;\n")
        self.assertIn("SP003", codes(result))

    def test_reserved_default(self):
        result = V.validate_secpol_text("type default;\n")
        self.assertIn("SP004", codes(result))

    def test_non_absolute_attach(self):
        result = V.validate_secpol_text("type a_t;\nallow_attach a_t dev/app;\n")
        self.assertIn("SP006", codes(result))

    def test_unknown_ability_is_info(self):
        result = V.validate_secpol_text(
            "type a_t;\nallow a_t self:ability {\n    teleport\n};\n")
        self.assertIn("SP007", codes(result))
        self.assertTrue(result["ok"])   # info does not fail the policy

    def test_no_types(self):
        self.assertIn("SP009", codes(V.validate_secpol_text("allow a_t self:ability { priority };\n")))


class ProjectValidationTests(unittest.TestCase):
    def test_repository_examples_pass(self):
        result = V.validate_project(SENSOR)
        self.assertTrue(result["ok"], result["results"])
        self.assertEqual(result["files"], 3)

    def test_unknown_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notes.txt"
            path.write_text("hello")
            result = V.validate_file(path)
            self.assertIn("VF001", codes(result))

    def test_directory_without_artefacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = V.validate_project(tmp)
            self.assertFalse(result["ok"])
            self.assertEqual(result["files"], 0)


if __name__ == "__main__":
    unittest.main()
