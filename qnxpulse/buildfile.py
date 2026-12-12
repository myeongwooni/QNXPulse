"""QNX 8.0 artefact generators: mkifs buildfile, security policy, toolchain.

The generators are pure functions of a small :class:`ImageSpec`, so the CLI,
the web dashboard and the tests all produce byte-identical files.

Design notes
------------
* The buildfile targets ``mkifs`` from QNX SDP 8.0 and only uses attributes
  documented in the Utilities Reference (see ``docs/QNX-REFERENCE.md``).
* Library entries are written without version numbers (``libc.so``) and rely
  on mkifs' ``+autolink`` behaviour, which resolves the ELF ``SONAME`` on the
  host — this avoids hard-coding a ``libc.so.N`` that changes between SDP
  releases.
* A service is started with ``on -T <type>_t -u <uid>`` so the security policy
  can restrict it, which is the pattern the QNX System Security Guide shows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

GENERATOR_VERSION = "1.0.0"

#: Documented target triples for qcc (QNX SDP 8.0 Utilities Reference, qcc).
QCC_TARGETS = {
    "aarch64le": {
        "c": "gcc_ntoaarch64le",
        "cxx": "gcc_ntoaarch64le_cxx",
        "processor": "aarch64",
        "virtual": "aarch64le",
    },
    "x86_64": {
        "c": "gcc_ntox86_64",
        "cxx": "gcc_ntox86_64_cxx",
        "processor": "x86_64",
        "virtual": "x86_64",
    },
}

#: Startup program per image profile.  The startup binary always comes from a
#: BSP; the names below are the ones the generic/QEMU BSPs ship, and every
#: generated file says so and takes --startup to override.
PROFILES = {
    "qemu-aarch64": {"arch": "aarch64le", "startup": "startup-qemu-aarch64",
                     "note": "QEMU virt machine (mkqnximage --type=qemu --arch=aarch64le)"},
    "qemu-x86_64": {"arch": "x86_64", "startup": "startup-bios",
                    "note": "QEMU/BIOS x86_64 (mkqnximage --type=qemu --arch=x86_64)"},
    "generic-aarch64": {"arch": "aarch64le", "startup": "startup-generic",
                        "note": "generic aarch64 BSP; replace startup with your board's"},
    "generic-x86_64": {"arch": "x86_64", "startup": "startup-bios",
                       "note": "generic x86_64 BSP"},
}

PROCNTO = {"normal": "procnto-smp", "instrumented": "procnto-smp-instr"}


# ---------------------------------------------------------------------------
# Project inference
# ---------------------------------------------------------------------------


@dataclass
class Service:
    """One program started from the IFS."""

    binary: str
    path: str
    type_name: str
    uid: int = 30
    gid: int = 30
    args: str = ""
    attach_paths: list[str] = field(default_factory=list)
    started: bool = True          # started by the startup script (vs just in the image)


@dataclass
class ImageSpec:
    name: str
    arch: str = "aarch64le"
    profile: str = "qemu-aarch64"
    startup: str = ""
    instrumented: bool = False
    with_secpol: bool = True
    with_network: bool = True
    with_logger: bool = True
    shell: bool = True
    services: list[Service] = field(default_factory=list)
    libraries: list[str] = field(default_factory=lambda: ["libc.so", "libm.so"])
    stage_dir: str = "build"
    generated_by: str = f"QNXPulse {GENERATOR_VERSION}"

    def resolved_startup(self) -> str:
        if self.startup:
            return self.startup
        return PROFILES.get(self.profile, PROFILES["qemu-aarch64"])["startup"]

    def qcc(self) -> dict:
        return QCC_TARGETS[self.arch]


def _sanitize_ident(text: str) -> str:
    ident = re.sub(r"[^A-Za-z0-9_]+", "_", text).strip("_").lower()
    if not ident:
        ident = "app"
    if ident[0].isdigit():
        ident = "app_" + ident
    return ident


def infer_binaries(root: Path) -> list[str]:
    """Find executable targets in CMakeLists.txt / Makefile, best effort."""
    binaries: list[str] = []
    cmake = root / "CMakeLists.txt"
    if cmake.is_file():
        text = cmake.read_text(encoding="utf-8", errors="replace")
        binaries.extend(re.findall(r"add_executable\s*\(\s*([A-Za-z0-9_.\-]+)", text))
    makefile = next((root / name for name in ("Makefile", "makefile") if (root / name).is_file()), None)
    if makefile is not None:
        text = makefile.read_text(encoding="utf-8", errors="replace")
        for match in re.finditer(r"^(?:APPS|TARGETS|PROGS|BINARIES)\s*[:+]?=\s*(.+)$", text, re.M):
            binaries.extend(part for part in match.group(1).split() if part)
        if not binaries:
            for match in re.finditer(r"^([A-Za-z0-9_.\-]+)\s*:\s*(?:.*)$", text, re.M):
                candidate = match.group(1)
                if candidate not in {"all", "clean", "install", "uninstall"}:
                    binaries.append(candidate)
    seen: list[str] = []
    for binary in binaries:
        clean = binary.strip()
        if clean and clean not in seen:
            seen.append(clean)
    return seen


def infer_spec(
    root: str | Path,
    *,
    name: str | None = None,
    arch: str = "aarch64le",
    profile: str = "qemu-aarch64",
    startup: str = "",
    instrumented: bool = False,
    with_secpol: bool = True,
    services: Sequence[str] = (),
) -> ImageSpec:
    root_path = Path(root)
    display = (name or root_path.resolve().name)
    project = _sanitize_ident(display)
    binaries = list(services) or infer_binaries(root_path) or [project]

    spec = ImageSpec(
        name=project,
        arch=arch,
        profile=profile,
        startup=startup,
        instrumented=instrumented,
        with_secpol=with_secpol,
        services=[],
    )
    uid = 30
    for index, binary in enumerate(binaries):
        type_name = _sanitize_ident(Path(binary).stem) + "_t"
        spec.services.append(
            Service(
                binary=binary,
                path=f"/proc/boot/{Path(binary).name}",
                type_name=type_name,
                uid=uid + index,
                gid=uid + index,
                attach_paths=[] if index else [f"/dev/{display}"],
                started=(index == 0 or Path(binary).stem == project),
            )
        )
    spec.libraries = ["libc.so", "libm.so"]
    if spec.with_network:
        spec.libraries.append("libsocket.so")
    if spec.with_logger:
        spec.libraries.append("libslog2.so")
    return spec


# ---------------------------------------------------------------------------
# Renderers
# ---------------------------------------------------------------------------


def render_buildfile(spec: ImageSpec, *, timestamp: str | None = None) -> str:
    """Render an IFS buildfile for ``mkifs``."""
    qcc = spec.qcc()
    profile = PROFILES.get(spec.profile, PROFILES["qemu-aarch64"])
    kernel = PROCNTO["instrumented" if spec.instrumented else "normal"]
    lines: list[str] = []
    add = lines.append

    add("# ---------------------------------------------------------------------------")
    add(f"# QNX 8.0 IFS buildfile — {spec.name}")
    add(f"# generated by {spec.generated_by}" + (f" at {timestamp}" if timestamp else ""))
    add(f"# profile : {spec.profile} ({profile['note']})")
    add(f"# arch    : {spec.arch}   kernel: {kernel}")
    add("# build   : mkifs " + f"images/{spec.name}.build {spec.stage_dir}/{spec.name}.ifs")
    add("#")
    add("# The startup program below belongs to a BSP. Confirm the name with:")
    add("#   ls $QNX_TARGET/" + spec.arch + "/boot/sys | grep start")
    add("# and pass --startup <name> to qnxpulse buildfile if your board differs.")
    add("# ---------------------------------------------------------------------------")
    add("")
    add(f"[virtual={qcc['virtual']},raw] {spec.resolved_startup()}")
    add(f"[virtual={qcc['virtual']},elf] {kernel}")
    add("")
    add("[+script] startup-script = {")
    add("    # --- privilege control -------------------------------------------------")
    if spec.with_secpol:
        add("    # The compiled policy (secpolcompile -o secpol.bin policy) lives at")
        add("    # /proc/boot/secpol.bin; pushing it first locks every later service")
        add("    # into the type it is started with.")
        add("    secpolpush")
    else:
        add("    # (security policy disabled: --no-secpol)")
    add("")
    if spec.with_logger:
        add("    # --- logging -----------------------------------------------------------")
        add("    # slogger2 owns the shared-memory ring every slog2 buffer lives in;")
        add("    # it must be up before any service registers a buffer.")
        add("    on -T slogger2_t -U 20:20 slogger2")
        add("")
    if spec.with_network:
        add("    # --- networking --------------------------------------------------------")
        add("    # io-pkt and devnp-* drivers are discontinued in QNX 8.0: io-sock is the")
        add("    # supported stack, mounted at /dev/socket, with devs-* drivers.")
        add("    on -T io_sock_t -u 21:21 io-sock -m phy -m socket")
        add("    waitfor /dev/socket")
        add("")
    add("    # --- services ----------------------------------------------------------")
    for service in spec.services:
        if not service.started:
            continue
        prefix = f"on -T {service.type_name} -u {service.uid}:{service.gid} "
        add(f"    {prefix}{service.path}" + (f" {service.args}" if service.args else ""))
        for path in service.attach_paths:
            add(f"    waitfor {path}")
    if spec.shell:
        add("")
        add("    # console shell, last and lowest priority")
        add("    [+session] ksh -l &")
    add("}")
    add("")
    add("# --- image contents --------------------------------------------------------")
    for service in spec.services:
        add(f"[uid={service.uid} gid={service.gid} perms=0755] "
            f"{Path(service.path).name}={spec.stage_dir}/{service.binary}")
    if spec.with_secpol:
        add("[uid=0 gid=0 perms=0644] secpol.bin")
    if spec.with_logger:
        add("")
        add("# slog2info reads the buffer sets back on the target ('slog2info -w'")
        add("# follows them live); it comes from $QNX_TARGET/<arch>/usr/bin.")
        add("[uid=0 gid=0 perms=0755] slog2info")
    add("")
    add("# Shared objects: no version numbers on purpose — mkifs +autolink resolves")
    add("# the SONAME from the host file and creates the unversioned symlink.")
    add("[+optional] ldqnx-64.so.2")
    for library in spec.libraries:
        add(library)
    add("")
    add("# Executables are stripped of debug info by mkifs; add +raw to keep it.")
    return "\n".join(lines) + "\n"


def render_secpol(spec: ImageSpec) -> str:
    """Render a security policy that matches the generated startup script."""
    lines: list[str] = []
    add = lines.append
    add("# QNX 8.0 security policy — " + spec.name)
    add(f"# generated by {spec.generated_by}")
    add("#")
    add("# compile on the host:  secpolcompile -o secpol.bin secpol/" + spec.name + ".pol")
    add("# push at boot:         secpolpush   (first line of the startup script)")
    add("#")
    add("# Every long-lived service gets its own type; clients get a type of their")
    add("# own so that 'channel connect' can be granted narrowly.")
    add("")
    if spec.with_logger:
        add("type slogger2_t;")
    if spec.with_network:
        add("type io_sock_t;")
    for service in spec.services:
        add(f"type {service.type_name};")
    add("type client_t;")
    add("")
    if spec.with_logger:
        add("# the logger writes into shared memory and is reachable by every service")
        add("allow client_t slogger2_t:channel connect;")
        for service in spec.services:
            add(f"allow {service.type_name} slogger2_t:channel connect;")
        add("")
    if spec.with_network:
        add("allow io_sock_t self:ability {")
        add("    io")
        add("};")
        add("")
    for service in spec.services:
        add(f"# --- {service.binary} ---------------------------------------------------")
        if service.attach_paths:
            add(f"allow_attach {service.type_name} {service.attach_paths[0]};")
            add(f"allow client_t {service.type_name}:channel connect;")
        add(f"allow {service.type_name} self:ability {{")
        add("    priority")
        add("};")
        add("")
    add("# Processes that only talk to the service.")
    add("allow client_t self:ability {")
    add("    priority")
    add("};")
    return "\n".join(lines) + "\n"


def render_toolchain(arch: str = "aarch64le", *, sdp_version: str = "8.0") -> str:
    """Render a standalone CMake toolchain file for qcc/q++."""
    if arch not in QCC_TARGETS:
        raise ValueError(f"unsupported architecture: {arch}")
    target = QCC_TARGETS[arch]
    return f"""# ---------------------------------------------------------------------------
# QNX SDP {sdp_version} toolchain file — generated by QNXPulse {GENERATOR_VERSION}
#
#   source $QNX_SDP/qnxsdp-env.sh          # exports QNX_TARGET / QNX_HOST / PATH
#   cmake -B build -DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake
#   cmake --build build
#
# qcc resolves the compiler configuration from -V <target>; the targets below
# are the ones listed in the QNX SDP {sdp_version} Utilities Reference:
#   gcc_ntoaarch64le / gcc_ntoaarch64le_cxx / gcc_ntox86_64 / gcc_ntox86_64_cxx
# ---------------------------------------------------------------------------

set(CMAKE_SYSTEM_NAME QNX)
set(CMAKE_SYSTEM_VERSION {sdp_version})
set(CMAKE_SYSTEM_PROCESSOR {target['processor']})
set(QNX_ARCH {arch})

if(NOT DEFINED ENV{{QNX_TARGET}})
    message(FATAL_ERROR "QNX_TARGET is not set. Run 'source $QNX_SDP/qnxsdp-env.sh' first.")
endif()
if(NOT DEFINED ENV{{QNX_HOST}})
    message(FATAL_ERROR "QNX_HOST is not set. Run 'source $QNX_SDP/qnxsdp-env.sh' first.")
endif()

set(QNX_TARGET $ENV{{QNX_TARGET}})
set(QNX_HOST   $ENV{{QNX_HOST}})

# qcc/q++ are wrappers: the target is selected with -V, not by the binary name.
find_program(QCC_EXECUTABLE qcc HINTS $ENV{{QNX_HOST}}/usr/bin REQUIRED)
find_program(QPP_EXECUTABLE q++ HINTS $ENV{{QNX_HOST}}/usr/bin REQUIRED)
set(CMAKE_C_COMPILER   ${{QCC_EXECUTABLE}})
set(CMAKE_CXX_COMPILER ${{QPP_EXECUTABLE}})
set(CMAKE_ASM_COMPILER ${{QCC_EXECUTABLE}})

set(QNX_QCC_TARGET   {target['c']})
set(QNX_QCC_TARGET_CXX {target['cxx']})

# Flags every configure/build step inherits.  -D_QNX_SOURCE keeps the POSIX
# declarations visible even when a strict -std= is used (documented in qcc(1)).
set(CMAKE_C_FLAGS_INIT   "-V{target['c']} -D_QNX_SOURCE")
set(CMAKE_CXX_FLAGS_INIT "-V{target['cxx']} -D_QNX_SOURCE")

# C++17 is the floor on QNX 8.0 (C++11/14 support was discontinued).
set(CMAKE_CXX_STANDARD 17 CACHE STRING "")
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

set(CMAKE_FIND_ROOT_PATH ${{QNX_TARGET}})
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)

# Try-compiles cannot link a QNX executable on the host.
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
"""


def render_build_script(spec: ImageSpec) -> str:
    """A small shell script that wires qnxsdp-env.sh, mkifs and secpolcompile."""
    return f"""#!/bin/sh
# Build the {spec.name} IFS image for QNX 8.0 (generated by {spec.generated_by}).
set -eu

: "${{QNX_TARGET:?source $QNX_SDP/qnxsdp-env.sh before running this script}}"

cd "$(dirname "$0")/.."

if [ -f secpol/{spec.name}.pol ]; then
    echo "== compile security policy"
    secpolcompile -o {spec.stage_dir}/secpol.bin secpol/{spec.name}.pol
    cp {spec.stage_dir}/secpol.bin secpol.bin
fi

echo "== build image with mkifs"
mkifs -v images/{spec.name}.build {spec.stage_dir}/{spec.name}.ifs

echo "== image written to {spec.stage_dir}/{spec.name}.ifs"
echo "   run it with:  mkqnximage --type=qemu --arch={spec.arch} --run"
"""


# ---------------------------------------------------------------------------
# Bundle writer
# ---------------------------------------------------------------------------


def write_bundle(
    root: str | Path,
    outdir: str | Path,
    spec: ImageSpec,
    *,
    timestamp: str | None = None,
) -> list[str]:
    """Write buildfile, policy, toolchain and helper script into *outdir*.

    Returns the paths that were written (relative to *outdir*).
    """
    out = Path(outdir)
    (out / "images").mkdir(parents=True, exist_ok=True)
    (out / "secpol").mkdir(parents=True, exist_ok=True)
    (out / "cmake").mkdir(parents=True, exist_ok=True)
    (out / "scripts").mkdir(parents=True, exist_ok=True)

    written: list[str] = []
    pairs = [
        (out / "images" / f"{spec.name}.build", render_buildfile(spec, timestamp=timestamp)),
        (out / "cmake" / "qnx800-toolchain.cmake", render_toolchain(spec.arch)),
        (out / "scripts" / "build-image.sh", render_build_script(spec)),
    ]
    if spec.with_secpol:
        pairs.append((out / "secpol" / f"{spec.name}.pol", render_secpol(spec)))

    for path, content in pairs:
        path.write_text(content, encoding="utf-8")
        if path.suffix == ".sh":
            path.chmod(0o755)
        written.append(str(path.relative_to(out)))
    return written
