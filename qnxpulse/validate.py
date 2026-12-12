"""Validators for QNX 8.0 build artefacts.

Three independent checks live here:

``validate_buildfile_text``
    Parses an ``mkifs`` buildfile the way mkifs documents it (attribute lines,
    per-file and sticky attributes, inline ``{ }`` files) and reports anything
    mkifs would reject, plus the QNX 8.0 discontinuations that mkifs cannot
    know about (io-pkt, devnp-*, Qnet, ...).

``validate_toolchain_text``
    Checks a CMake toolchain file for the qcc target triple, C++ standard,
    ``_QNX_SOURCE`` and the libraries that were folded into libc.

``validate_secpol_text``
    Structural check of a security policy (types, ``;`` termination, balanced
    braces) plus the cross-file check that every ``on -T type_t`` used by the
    startup script exists in the policy.

Every issue carries a stable code so the dashboard, the CLI and the tests can
agree on what was found.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

# Attributes documented for mkifs in the QNX SDP 8.0 Utilities Reference.
MKIFS_ATTRIBUTES = {
    "autolink", "autoso", "big_pages", "bigendian", "cd", "chain", "cksum",
    "compress", "dperms", "drop", "dupignore", "filter", "followlink", "gid",
    "ifs_csa", "image", "include", "keeplinked", "keepsection", "linker",
    "module", "mount", "mtime", "optional", "page_align", "pagesizes", "perms",
    "phys_align", "physical", "prefix", "ram", "raw", "script", "search",
    "sha256", "sha512", "type", "uid", "virtual",
}

BOOLEAN_ATTRIBUTES = {
    "autolink", "big_pages", "bigendian", "compress", "dupignore", "followlink",
    "include", "keeplinked", "optional", "page_align", "raw", "script",
}

KNOWN_CPUS = {"aarch64le", "x86_64", "armle-v7", "x86", "aarch64be"}

KNOWN_PROCNTO = {
    "procnto", "procnto-smp", "procnto-instr", "procnto-smp-instr",
}

DISCONTINUED_PATTERNS = [
    (re.compile(r"\bio-pkt\b"), "io-pkt was replaced by io-sock in QNX 8.0",
     "Start io-sock instead: 'on -T io_sock_t -u 21:21 io-sock -m phy -m socket'."),
    (re.compile(r"\bdevnp-[A-Za-z0-9_\-]+"), "devnp-* drivers are discontinued in QNX 8.0",
     "Use the matching devs-* driver (io-sock)."),
    (re.compile(r"\bqnet\b|\bmount\s+-T\s+io-net\b"), "Qnet is discontinued (it shipped in the io-pkt package)",
     "Use io-sock sockets, or QNX messaging between nodes."),
    (re.compile(r"\b(?:telnetd|ftpd|dhclient|autoipd|rtsold|inetd|tftpd|ftpput|ftpget)\b"),
     "This networking utility is listed as discontinued in QNX SDP 8.0",
     "Remove it from the image; configure the interface with io-sock tools instead."),
]

KNOWN_ABILITIES = {
    "mem_phys", "interrupt", "io", "setuid", "setgid", "settypeid",
    "able_create", "channel_connect", "priority",
}


@dataclass
class Issue:
    level: str          # error | warning | info
    code: str
    message: str
    line: int = 0
    hint: str = ""

    def to_dict(self) -> dict:
        return {
            "level": self.level,
            "code": self.code,
            "message": self.message,
            "line": self.line,
            "hint": self.hint,
        }


@dataclass
class ParsedEntry:
    line: int
    attributes: dict[str, str | bool]
    filespec: str
    inline: str | None = None


@dataclass
class ParsedBuildfile:
    entries: list[ParsedEntry] = field(default_factory=list)
    inline_blocks: list[tuple[int, list[str]]] = field(default_factory=list)
    sticky_attrs: dict[str, str | bool] = field(default_factory=dict)
    errors: list[Issue] = field(default_factory=list)

    @property
    def script_lines(self) -> list[str]:
        out: list[str] = []
        for _, lines in self.inline_blocks:
            out.extend(lines)
        return out


def _split_attributes(text: str) -> list[str]:
    """Split an attribute string on whitespace, honouring quotes."""
    tokens: list[str] = []
    current: list[str] = []
    quote = False
    for char in text:
        if char == '"':
            quote = not quote
            current.append(char)
            continue
        if char.isspace() and not quote:
            if current:
                tokens.append("".join(current))
                current = []
            continue
        current.append(char)
    if current:
        tokens.append("".join(current))
    return tokens


def _parse_attribute_token(token: str) -> tuple[str, str | bool]:
    token = token.strip()
    conditional = token.startswith("?")
    if conditional:
        token = token[1:]
    if token.startswith("+") or token.startswith("-"):
        return token[1:], token[0] == "+"
    if "=" in token:
        name, value = token.split("=", 1)
        return name, value
    return token, True


def parse_buildfile(text: str) -> ParsedBuildfile:
    """Parse a buildfile into entries, inline blocks and sticky attributes."""
    parsed = ParsedBuildfile()
    lines = text.splitlines()
    sticky: dict[str, str | bool] = {}
    index = 0
    while index < len(lines):
        raw = lines[index]
        line_no = index + 1
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue

        attributes: dict[str, str | bool] = {}
        rest = stripped
        if stripped.startswith("["):
            close = stripped.find("]")
            if close == -1:
                parsed.errors.append(
                    Issue("error", "BF001", "attribute list is not closed with ']'", line_no,
                          "Every attribute list must be [name] or [name=value].")
                )
                index += 1
                continue
            attr_text = stripped[1:close]
            rest = stripped[close + 1:].strip()
            for token in _split_attributes(attr_text):
                name, value = _parse_attribute_token(token)
                attributes[name] = value

        if not rest:
            # An attribute on its own line applies to every following entry.
            sticky.update(attributes)
            index += 1
            continue

        merged = {**sticky, **attributes}
        inline: str | None = None
        if rest.endswith("{"):
            # Inline file: everything up to the matching '}' line.
            block: list[str] = []
            depth = 1
            cursor = index + 1
            while cursor < len(lines):
                line_text = lines[cursor]
                if line_text.strip() == "}":
                    depth -= 1
                    if depth == 0:
                        break
                block.append(line_text)
                cursor += 1
            if cursor >= len(lines):
                parsed.errors.append(
                    Issue("error", "BF002", "inline file opened with '{' is never closed", line_no,
                          "Add a line containing only '}'.")
                )
                inline = "\n".join(block)
            else:
                inline = "\n".join(block)
                parsed.inline_blocks.append((line_no, block))
                index = cursor
            filespec = rest[:-1].strip()
        else:
            filespec = rest

        parsed.entries.append(ParsedEntry(line_no, merged, filespec, inline))
        index += 1
    return parsed


def _expand_filespec(filespec: str) -> tuple[str, str]:
    """Return (target, host) for 'target=host' or (filespec, filespec)."""
    if "=" in filespec:
        target, host = filespec.split("=", 1)
        return target.strip(), host.strip()
    return filespec.strip(), filespec.strip()


def _script_text(parsed: ParsedBuildfile) -> str:
    return "\n".join(parsed.script_lines)


TYPE_USE_RE = re.compile(r"(?<![\w-])on\s+(?P<args>[^\n]*?)\s+(?P<path>/[^\s]*)")


def validate_buildfile_text(
    text: str,
    *,
    path: str = "<buildfile>",
    policy_text: str | None = None,
) -> dict:
    issues: list[Issue] = []
    parsed = parse_buildfile(text)
    issues.extend(parsed.errors)

    if not parsed.entries:
        issues.append(Issue("error", "BF003", "buildfile has no file entries", 1,
                            "An IFS buildfile needs at least a startup program and a kernel."))
        return _result(path, issues, parsed)

    # --- attribute and entry level checks --------------------------------
    seen_targets: dict[str, int] = {}
    has_startup = False
    kernel_count = 0
    has_secpol_bin = False
    procnto_entry: ParsedEntry | None = None
    first_boot = True

    for entry in parsed.entries:
        for name, value in entry.attributes.items():
            if name not in MKIFS_ATTRIBUTES:
                issues.append(Issue(
                    "error", "BF010", f"unknown mkifs attribute '{name}'", entry.line,
                    "See the mkifs attribute list in the QNX SDP 8.0 Utilities Reference.",
                ))
                continue
            if name in BOOLEAN_ATTRIBUTES and isinstance(value, str):
                issues.append(Issue(
                    "warning", "BF011", f"attribute '{name}' is boolean but got a value", entry.line,
                    f"Write [+{name}] or [-{name}].",
                ))
            if name not in BOOLEAN_ATTRIBUTES and value is True and name not in {"compress", "script"}:
                issues.append(Issue(
                    "warning", "BF012", f"attribute '{name}' expects '=value'", entry.line,
                    f"Write [{name}=...].",
                ))

        if entry.inline is not None and entry.attributes.get("script"):
            # the [+script] startup-script entry is the script, not a boot file
            continue

        target, host = _expand_filespec(entry.filespec)
        if not target:
            continue

        if target in seen_targets and "dupignore" not in entry.attributes:
            issues.append(Issue(
                "warning", "BF013",
                f"target '{target}' appears twice (first on line {seen_targets[target]})",
                entry.line, "Remove the duplicate or add [+dupignore].",
            ))
        seen_targets.setdefault(target, entry.line)

        base = target.rsplit("/", 1)[-1]
        if base == "secpol.bin":
            has_secpol_bin = True
        if base.startswith("startup-"):
            has_startup = True
        if base.startswith("procnto"):
            kernel_count += 1
            procnto_entry = entry
            if base not in KNOWN_PROCNTO:
                issues.append(Issue(
                    "error", "BF014", f"'{base}' is not a QNX 8.0 kernel name", entry.line,
                    "Use procnto-smp, procnto-smp-instr, procnto or procnto-instr.",
                ))
        if first_boot and "virtual" in entry.attributes:
            first_boot = False
            virtual = entry.attributes["virtual"]
            if isinstance(virtual, str):
                parts = [p for p in virtual.split(",")]
                cpu = parts[0].strip()
                if cpu not in KNOWN_CPUS:
                    issues.append(Issue(
                        "warning", "BF015", f"unknown CPU name '{cpu}' in [virtual=...]", entry.line,
                        "The documented names are aarch64le, x86_64, armle-v7 and x86.",
                    ))
                if len(parts) < 2:
                    issues.append(Issue(
                        "warning", "BF016", "[virtual=...] should name a bootfile mode (raw/elf)", entry.line,
                        "e.g. [virtual=aarch64le,raw] startup-...",
                    ))

        # Executable permissions -----------------------------------------
        if "perms" in entry.attributes and isinstance(entry.attributes["perms"], str):
            perms = entry.attributes["perms"]
            if not re.fullmatch(r"[0-7]{3,4}", perms):
                issues.append(Issue(
                    "warning", "BF017", f"'perms={perms}' is not an octal mode", entry.line,
                    "e.g. perms=0755",
                ))
            elif perms.endswith("777") or perms in {"0777", "777"}:
                issues.append(Issue(
                    "warning", "BF018", "world-writable file in the image", entry.line,
                    "QNX 8.0 images are inspectable; use 0755 for programs, 0644 for data.",
                ))

        if host.startswith("/") and not host.startswith("/proc"):
            issues.append(Issue(
                "info", "BF019", f"absolute host path '{host}'", entry.line,
                "Absolute host paths break on another machine; prefer a search-path entry.",
            ))
        if "\\" in host:
            issues.append(Issue(
                "warning", "BF020", "backslash in a path", entry.line,
                "mkifs documents forward slashes even on Windows.",
            ))

    if not has_startup:
        issues.append(Issue(
            "warning", "BF021", "no startup-* program in the image", 1,
            "The first boot entry is normally [virtual=<cpu>,raw] startup-<board>.",
        ))
    if kernel_count == 0:
        issues.append(Issue(
            "error", "BF022", "no procnto kernel in the image", 1,
            "Add [virtual=<cpu>,elf] procnto-smp (or procnto-smp-instr for SAT traces).",
        ))

    # --- startup script checks -------------------------------------------
    script = _script_text(parsed)
    script_line_of = _script_line_index(parsed)
    if not script.strip():
        issues.append(Issue(
            "warning", "BF030", "no [+script] startup-script block", 1,
            "Services are started from the startup script; without one the image boots to nothing.",
        ))

    for pattern, message, hint in DISCONTINUED_PATTERNS:
        for number, raw_line in enumerate(text.splitlines(), start=1):
            body = raw_line.split("#", 1)[0]
            if not body.strip():
                continue
            if pattern.search(body):
                issues.append(Issue("error", "BF031", message, number, hint))

    if "secpolpush" in script and not has_secpol_bin:
        issues.append(Issue(
            "error", "BF032",
            "the startup script calls secpolpush but the image has no secpol.bin",
            script_line_of.get("secpolpush", 1),
            "Compile the policy with 'secpolcompile -o secpol.bin policy' and add "
            "'[uid=0 gid=0 perms=0644] secpol.bin' to the image.",
        ))
    if has_secpol_bin and "secpolpush" not in script:
        issues.append(Issue(
            "warning", "BF033",
            "secpol.bin is in the image but nothing pushes it",
            1, "Add 'secpolpush' as the first command of the startup script.",
        ))

    if "LD_LIBRARY_PATH" in script:
        issues.append(Issue(
            "warning", "BF034", "LD_LIBRARY_PATH used in the startup script",
            script_line_of.get("LD_LIBRARY_PATH", 1),
            "The IFS is already mounted at /proc/boot; put the libraries there instead.",
        ))

    on_lines = [line for line in parsed.script_lines if re.search(r"(?<![\w-])on\s", line)]
    if has_secpol_bin:
        untyped = [line for line in on_lines if " -T " not in line and not line.strip().startswith("#")]
        for line in untyped[:5]:
            issues.append(Issue(
                "warning", "BF035",
                "service started without a security type ('on' without -T)",
                _line_in_text(script, line),
                "With a policy in effect every long-lived service should start as 'on -T <type>_t'.",
            ))

    # --- cross-file: types used vs types declared -------------------------
    if policy_text is not None:
        declared = set(re.findall(r"(?m)^\s*type\s+([A-Za-z_]\w*)\s*;", policy_text))
        used = set()
        for line in parsed.script_lines:
            for match in re.finditer(r"-T\s+([A-Za-z_]\w*)", line):
                used.add(match.group(1))
        for type_name in sorted(used - declared):
            if type_name in {"default"}:
                continue
            issues.append(Issue(
                "error", "BF036",
                f"startup script uses type '{type_name}' but the policy never declares it",
                _line_in_text(script, next((l for l in parsed.script_lines if type_name in l), "")),
                f"Add 'type {type_name};' and the rules that go with it to the policy.",
            ))
        for type_name in sorted(declared - used):
            issues.append(Issue(
                "info", "BF037", f"policy declares '{type_name}' but no service uses it", 0,
                "Either start a service with -T or drop the type.",
            ))

    return _result(path, issues, parsed)


def _script_line_index(parsed: ParsedBuildfile) -> dict[str, int]:
    index: dict[str, int] = {}
    for start, lines in parsed.inline_blocks:
        for offset, line in enumerate(lines):
            for token in re.findall(r"[A-Za-z_][\w./-]*", line):
                index.setdefault(token, start + offset)
    return index


def _line_in_text(text: str, needle: str) -> int:
    if not needle:
        return 0
    position = text.find(needle)
    if position < 0:
        return 0
    return text.count("\n", 0, position) + 1


# ---------------------------------------------------------------------------
# Toolchain validator
# ---------------------------------------------------------------------------

VALID_QCC_TARGETS = {
    "gcc_ntoaarch64le", "gcc_ntoaarch64le_cxx", "gcc_ntoaarch64le_gpp",
    "gcc_ntox86_64", "gcc_ntox86_64_cxx", "gcc_ntox86_64_gpp",
}


def validate_toolchain_text(text: str, *, path: str = "<toolchain.cmake>") -> dict:
    issues: list[Issue] = []

    def add(level: str, code: str, message: str, hint: str = "") -> None:
        issues.append(Issue(level, code, message, _find_line(text, message.split("'")[0]), hint))

    if not re.search(r"set\s*\(\s*CMAKE_SYSTEM_NAME\s+QNX", text):
        issues.append(Issue("error", "TC001", "CMAKE_SYSTEM_NAME is not set to QNX", 0,
                            "set(CMAKE_SYSTEM_NAME QNX) selects CMake's QNX platform module."))
    version = re.search(r"set\s*\(\s*CMAKE_SYSTEM_VERSION\s+([\d.]+)", text)
    if version and not version.group(1).startswith("8.0"):
        issues.append(Issue("warning", "TC002",
                            f"CMAKE_SYSTEM_VERSION is {version.group(1)}, not 8.0", 0,
                            "The hackathon target is QNX SDP 8.0."))

    for compiler in ("CMAKE_C_COMPILER", "CMAKE_CXX_COMPILER"):
        match = re.search(rf"set\s*\(\s*{compiler}\s+([^\s)]+)", text)
        if not match:
            issues.append(Issue("warning", "TC003", f"{compiler} is not set", 0,
                                "Cross-compilation needs qcc/q++ (or ${QCC_EXECUTABLE})."))
            continue
        value = match.group(1).strip('"')
        if re.search(r"(^|/)(gcc|g\+\+|clang|clang\+\+)$", value):
            issues.append(Issue("error", "TC004",
                                f"{compiler} points at the host compiler ('{value}')", 0,
                                "QNX builds use qcc/q++ with -V <target>."))
        if compiler == "CMAKE_CXX_COMPILER" and value.endswith("qcc"):
            issues.append(Issue("info", "TC005",
                                "C++ uses qcc; q++ is the documented C++ driver", 0,
                                "set(CMAKE_CXX_COMPILER q++)"))

    targets = re.findall(r"-V\s*([A-Za-z0-9_,./]+)", text)
    for target in targets:
        name = target.split(",")[-1]
        if name.startswith("gcc_nto") and name not in VALID_QCC_TARGETS:
            issues.append(Issue("error", "TC006",
                                f"unknown qcc target '{name}'", 0,
                                "QNX 8.0 targets: gcc_ntoaarch64le, gcc_ntox86_64 (and _cxx/_gpp)."))
    if not re.search(r"gcc_nto", text):
        issues.append(Issue("warning", "TC007", "no -V gcc_nto<arch> target anywhere", 0,
                            "Without -V, qcc builds for its default target."))

    if re.search(r"(?<![\w-])-pthread\b", text):
        issues.append(Issue("warning", "TC008",
                            "-pthread is ignored by qcc (\"unnecessary for QNX\")", 0,
                            "Remove it; threads are part of libc."))
    if re.search(r"-std\s*=\s*(?:gnu\+\+|c\+\+)(?:11|14)\b", text) or re.search(
        r"CMAKE_CXX_STANDARD\s+1[14]\b", text
    ):
        issues.append(Issue("error", "TC009",
                            "C++11/14 is not supported by QNX 8.0", 0,
                            "Use CMAKE_CXX_STANDARD 17 (or 20)."))
    if re.search(r"-l\s*(?:rt|pthread|dl)\b|-lrt|-lpthread|-ldl", text) or re.search(
        r"target_link_libraries\s*\([^)]*\b(?:rt|pthread|dl)\b", text
    ):
        issues.append(Issue("error", "TC010",
                            "links a Linux helper library (-lrt/-lpthread/-ldl)", 0,
                            "Those symbols live in libc on QNX."))
    if re.search(r"-std\s*=", text) and "_QNX_SOURCE" not in text:
        issues.append(Issue("warning", "TC011",
                            "a strict -std= is used without -D_QNX_SOURCE", 0,
                            "POSIX declarations are hidden by -std= unless _QNX_SOURCE is defined."))
    if not re.search(r"(?m)^\s*set\s*\(\s*CMAKE_FIND_ROOT_PATH\s+[^)\s]", text):
        issues.append(Issue("warning", "TC012",
                            "CMAKE_FIND_ROOT_PATH is not set", 0,
                            "Point it at ${QNX_TARGET} so find_package() cannot pick host libraries."))
    return _result(path, issues, None)


# ---------------------------------------------------------------------------
# Security policy validator
# ---------------------------------------------------------------------------

ABILITY_RE = re.compile(r"^\s*(?:nonroot|unlock)\s*$")


def validate_secpol_text(text: str, *, path: str = "<policy>") -> dict:
    issues: list[Issue] = []
    types: dict[str, int] = {}
    depth = 0

    for index, raw in enumerate(text.splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        depth_before = depth
        depth += line.count("{") - line.count("}")
        if depth < 0:
            issues.append(Issue("error", "SP001", "unbalanced '}'", index,
                                "Check the braces of the ability block above."))
            depth = 0
        # Only top-level statements are ';' terminated; the entries inside an
        # ability block are whitespace separated (see the security policy docs).
        if (depth_before == 0 and not line.endswith(";")
                and not line.endswith("{") and "}" not in line):
            issues.append(Issue("error", "SP002", "statement is not terminated with ';'", index,
                                "Every security policy statement ends with ';'."))
        type_match = re.match(r"^type\s+([A-Za-z_]\w*)\s*;", line)
        if type_match:
            name = type_match.group(1)
            if name in types:
                issues.append(Issue("warning", "SP003",
                                    f"type '{name}' declared twice (first on line {types[name]})",
                                    index, "Remove the duplicate declaration."))
            types[name] = index
            if name == "default":
                issues.append(Issue("warning", "SP004",
                                    "'default' is reserved and strongly discouraged as a type", index,
                                    "Give the process its own type and start it with on -T."))
            elif not name.endswith("_t"):
                issues.append(Issue("info", "SP005",
                                    f"type '{name}' does not follow the <name>_t convention", index,
                                    "Consistent names make the policy easier to audit."))
        attach = re.match(r"^allow_attach\s+([A-Za-z_]\w*)\s+(\S+?)\s*;", line)
        if attach and not attach.group(2).startswith("/"):
            issues.append(Issue("error", "SP006",
                                f"allow_attach path '{attach.group(2)}' is not absolute", index,
                                "Paths in allow_attach start with '/'."))
        if depth_before == 0:
            continue
        for ability in re.findall(r"^([a-z][a-z0-9_/]*)\s*(?::[^;\n]*)?$", line):
            if ability in {"nonroot", "unlock"}:
                continue
            if ability in KNOWN_ABILITIES:
                continue
            if "/" in ability:      # custom ability names are allowed and namespaced
                continue
            issues.append(Issue("info", "SP007",
                                f"ability '{ability}' is not in QNXPulse's list", index,
                                "Verify it against the Abilities Reference of the System Security Guide."))
    if depth != 0:
        issues.append(Issue("error", "SP008", "a '{' block is never closed", 0, "Balance the braces."))
    if not types:
        issues.append(Issue("warning", "SP009", "policy declares no types", 0,
                            "A policy without types restricts nothing."))
    return _result(path, issues, None)


# ---------------------------------------------------------------------------


def _find_line(text: str, needle: str) -> int:
    if not needle:
        return 0
    position = text.find(needle)
    if position < 0:
        return 0
    return text.count("\n", 0, position) + 1


def _result(path: str, issues: list[Issue], parsed: ParsedBuildfile | None) -> dict:
    order = {"error": 0, "warning": 1, "info": 2}
    issues = sorted(issues, key=lambda i: (order.get(i.level, 9), i.line, i.code))
    counts = {"error": 0, "warning": 0, "info": 0}
    for issue in issues:
        counts[issue.level] = counts.get(issue.level, 0) + 1
    result = {
        "path": path,
        "ok": counts["error"] == 0,
        "counts": counts,
        "issues": [issue.to_dict() for issue in issues],
    }
    if parsed is not None:
        result["stats"] = {
            "entries": len(parsed.entries),
            "inline_blocks": len(parsed.inline_blocks),
            "kernel": next(
                (e.filespec.rsplit("/", 1)[-1] for e in parsed.entries
                 if e.filespec.rsplit("/", 1)[-1].startswith("procnto")),
                None,
            ),
            "startup": next(
                (e.filespec.split()[0].rsplit("/", 1)[-1] for e in parsed.entries
                 if e.filespec.split()[0].rsplit("/", 1)[-1].startswith("startup-")),
                None,
            ),
        }
    return result


def validate_file(path: str | Path, *, policy_path: str | Path | None = None) -> dict:
    """Validate a file by name: .build, .cmake, .pol."""
    file_path = Path(path)
    text = file_path.read_text(encoding="utf-8", errors="replace")
    suffix = file_path.suffix.lower()
    if suffix == ".build":
        policy_text = None
        if policy_path:
            policy_text = Path(policy_path).read_text(encoding="utf-8", errors="replace")
        return validate_buildfile_text(text, path=str(file_path), policy_text=policy_text)
    if suffix in {".cmake"} or file_path.name.endswith("toolchain.cmake"):
        return validate_toolchain_text(text, path=str(file_path))
    if suffix == ".pol":
        return validate_secpol_text(text, path=str(file_path))
    return {
        "path": str(file_path),
        "ok": False,
        "counts": {"error": 1, "warning": 0, "info": 0},
        "issues": [Issue("error", "VF001", f"cannot validate '{file_path.name}': unknown type", 0,
                         "QNXPulse validates .build, .cmake/.pol files.").to_dict()],
    }


def validate_project(path: str | Path) -> dict:
    """Validate every buildfile, toolchain and policy under *path*."""
    root = Path(path)
    targets: list[Path] = []
    if root.is_file():
        targets = [root]
    else:
        for pattern in ("**/*.build", "**/*.cmake", "**/*.pol"):
            targets.extend(sorted(root.glob(pattern)))
    seen: set[Path] = set()
    results = []
    for target in targets:
        resolved = target.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        policy = next(iter(sorted(target.parent.parent.glob("**/*.pol"))), None) if target.suffix == ".build" else None
        results.append(validate_file(target, policy_path=policy))
    ok = all(item["ok"] for item in results) if results else False
    return {
        "path": str(root),
        "ok": ok,
        "files": len(results),
        "results": results,
        "counts": {
            level: sum(item["counts"].get(level, 0) for item in results)
            for level in ("error", "warning", "info")
        },
    }
