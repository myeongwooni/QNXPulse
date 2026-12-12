"""Static analysis engine for QNXPulse.

The scanner walks a project, classifies every text file, strips comments while
keeping line numbers stable, then applies the rule database to the source in a
single pass per rule.  Structural context (which function a call sits in, and
whether that function is a loop or a worker thread) comes from a small
brace-matching function map, because "malloc in main()" and "malloc inside the
1 kHz acquisition loop" must not score the same.

Everything here is deterministic: the same tree always produces the same
report, byte for byte (no timestamps unless the caller adds one).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

from . import rules as R

VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# File classification
# ---------------------------------------------------------------------------

C_EXTS = {".c", ".h"}
CXX_EXTS = {".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx", ".ipp"}
CMAKE_NAMES = {"CMakeLists.txt"}
CMAKE_EXTS = {".cmake"}
MAKE_NAMES = {"Makefile", "makefile", "GNUmakefile"}
MAKE_EXTS = {".mk"}
BUILD_EXTS = {".build"}
SECPOL_EXTS = {".pol"}
SHELL_EXTS = {".sh", ".bash"}
PY_EXTS = {".py"}

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", "build", "out",
    ".venv", "venv", "dist", "target", ".idea", ".vscode", ".pytest_cache",
    "qnxpulse.egg-info",
}

MAX_FILE_BYTES = 2_000_000


def classify_file(path: Path) -> str | None:
    """Return a coarse kind for *path*, or None when the file is not analysed."""
    name = path.name
    suffix = path.suffix.lower()
    if name in CMAKE_NAMES:
        return "cmake"
    if suffix in CMAKE_EXTS:
        return "cmake"
    if name in MAKE_NAMES:
        return "make"
    if suffix in MAKE_EXTS:
        return "make"
    if suffix in BUILD_EXTS:
        return "build"
    if suffix in SECPOL_EXTS:
        return "secpol"
    if suffix in C_EXTS:
        return "c"
    if suffix in CXX_EXTS:
        return "cpp"
    if suffix in SHELL_EXTS:
        return "shell"
    if suffix in PY_EXTS:
        return "python"
    return None


KIND_LANGUAGE = {
    "c": "C",
    "cpp": "C++",
    "cmake": "CMake",
    "make": "Make",
    "build": "mkifs buildfile",
    "secpol": "security policy",
    "shell": "Shell",
    "python": "Python",
}


# ---------------------------------------------------------------------------
# Source text preparation
# ---------------------------------------------------------------------------


@dataclass
class SourceText:
    """A file's text in three views that all share offsets and line numbers."""

    raw: str
    stripped: str                 # comments blanked, string literals kept
    code: str                     # comments and string/char interiors blanked
    string_spans: list[tuple[int, int]] = field(default_factory=list)

    def line_of(self, offset: int) -> int:
        return self.stripped.count("\n", 0, offset) + 1

    def column_of(self, offset: int) -> int:
        start = self.stripped.rfind("\n", 0, offset) + 1
        return offset - start + 1

    def line_text(self, line_no: int) -> str:
        lines = self.raw.splitlines()
        if 1 <= line_no <= len(lines):
            return lines[line_no - 1]
        return ""

    def in_string(self, offset: int) -> bool:
        for start, end in self.string_spans:
            if start < offset < end:
                return True
            if start > offset:
                break
        return False


def prepare_source(text: str) -> SourceText:
    """Blank out comments (and use a second pass for literals).

    Both views keep the original length and newlines so every offset maps to
    the same line/column as the file on disk.
    """
    n = len(text)
    stripped = list(text)
    code = list(text)
    string_spans: list[tuple[int, int]] = []

    i = 0
    state = "normal"
    span_start = 0
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if state == "normal":
            if ch == "/" and nxt == "/":
                state = "line_comment"
                stripped[i] = stripped[i + 1] = " "
                i += 2
                continue
            if ch == "/" and nxt == "*":
                state = "block_comment"
                stripped[i] = stripped[i + 1] = " "
                i += 2
                continue
            if ch == '"':
                state = "string"
                span_start = i
                i += 1
                continue
            if ch == "'":
                state = "char"
                span_start = i
                i += 1
                continue
            i += 1
            continue
        if state == "line_comment":
            if ch == "\n":
                state = "normal"
                i += 1
                continue
            stripped[i] = " "
            code[i] = " "
            i += 1
            continue
        if state == "block_comment":
            if ch == "*" and nxt == "/":
                stripped[i] = stripped[i + 1] = " "
                code[i] = code[i + 1] = " "
                state = "normal"
                i += 2
                continue
            if ch != "\n":
                stripped[i] = " "
                code[i] = " "
            i += 1
            continue
        # string or char literal
        if ch == "\\":
            if ch != "\n":
                code[i] = " "
            if i + 1 < n and text[i + 1] != "\n":
                code[i + 1] = " "
            i += 2
            continue
        if (state == "string" and ch == '"') or (state == "char" and ch == "'"):
            state = "normal"
            string_spans.append((span_start, i))
            i += 1
            continue
        if ch != "\n":
            code[i] = " "
        i += 1

    if state in ("string", "char"):
        string_spans.append((span_start, n))
    return SourceText(text, "".join(stripped), "".join(code), string_spans)


# ---------------------------------------------------------------------------
# Structural map: functions, and whether a spot sits in a loop
# ---------------------------------------------------------------------------

C_KEYWORDS = {
    "if", "for", "while", "switch", "else", "do", "return", "sizeof", "case",
    "catch", "try", "typedef", "struct", "union", "enum", "static_assert",
    "decltype", "alignof", "new", "delete",
}

FUNC_DEF_RE = re.compile(
    r"(?m)^[ \t]*(?P<ret>(?:[A-Za-z_]\w*[ \t\*&:<>,]+)+)"
    r"(?P<name>[A-Za-z_]\w*)\s*\((?P<args>[^;{}]*)\)\s*\{"
)

HOT_NAME_RE = re.compile(
    r"(thread|task|worker|loop|isr|irq|handler|poll|acq|acquire|sample|"
    r"process|tick|control|ctrl|timer|sensor|publish|dispatch|run)",
    re.IGNORECASE,
)

LOOP_RE = re.compile(r"\b(?:while|for)\s*\(")

#: File kinds where '#' starts a comment line (so a rule must not match there).
HASH_COMMENT_KINDS = {"build", "secpol", "shell", "make", "python"}

SIGNAL_REG_RE = re.compile(
    r"\bsignal\s*\(\s*[A-Za-z0-9_]+\s*,\s*([A-Za-z_]\w*)\s*\)"
    r"|\bsa_handler\s*=\s*([A-Za-z_]\w*)"
)


def strip_hash_comments(text: str) -> str:
    """Blank out '#' comment lines while keeping line numbers stable."""
    out = []
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("#"):
            out.append("\n" if line.endswith("\n") else "")
        else:
            out.append(line)
    return "".join(out)


def signal_handler_names(code: str) -> set[str]:
    names: set[str] = set()
    for match in SIGNAL_REG_RE.finditer(code):
        names.add(match.group(1) or match.group(2))
    return {name for name in names if name and name not in {"SIG_IGN", "SIG_DFL", "NULL"}}


@dataclass
class FunctionSpan:
    name: str
    start: int
    body_start: int
    end: int


def find_functions(code: str) -> list[FunctionSpan]:
    """Find function definitions and their brace-matched extent."""
    spans: list[FunctionSpan] = []
    for match in FUNC_DEF_RE.finditer(code):
        name = match.group("name")
        if name in C_KEYWORDS:
            continue
        body_start = match.end() - 1  # the '{'
        depth = 0
        end = -1
        for index in range(body_start, len(code)):
            char = code[index]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    end = index
                    break
        if end == -1:
            continue
        spans.append(FunctionSpan(name, match.start(), body_start, end))
    return spans


def enclosing_function(spans: Sequence[FunctionSpan], offset: int) -> FunctionSpan | None:
    for span in spans:
        if span.start <= offset <= span.end:
            return span
    return None


def inside_loop(code: str, func: FunctionSpan, offset: int) -> bool:
    """Approximate 'is this statement inside a loop of the enclosing function'."""
    window = code[func.body_start:offset]
    if not LOOP_RE.search(window):
        return False
    # A loop keyword that appeared after the last 'return' is still a loop for
    # our purposes; this is deliberately conservative (no false negatives on
    # the common "for (;;) { ... }" shape).
    return True


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------


@dataclass
class Finding:
    rule_id: str
    title: str
    category: str
    severity: str
    message: str
    qnx: str
    fix: str
    docs: list[str]
    file: str
    line: int
    column: int
    snippet: str
    context: str
    tags: list[str]

    @property
    def sort_key(self):
        return (R.SEVERITY_ORDER.get(self.severity, 9), self.file, self.line, self.rule_id)

    def to_dict(self) -> dict:
        return {
            "rule": self.rule_id,
            "title": self.title,
            "category": self.category,
            "category_label": R.CATEGORY_LABELS.get(self.category, self.category),
            "severity": self.severity,
            "message": self.message,
            "qnx": self.qnx,
            "fix": self.fix,
            "docs": self.docs,
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "snippet": self.snippet,
            "context": self.context,
            "tags": self.tags,
        }


@dataclass
class FileReport:
    path: str
    kind: str
    language: str
    lines: int
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "language": self.language,
            "lines": self.lines,
            "findings": len(self.findings),
        }


IGNORE_FILE = ".qnxpulseignore"


def load_ignore_patterns(root: Path) -> list[str]:
    """Read ``.qnxpulseignore`` (one glob per line, ``#`` comments)."""
    path = root / IGNORE_FILE
    if not path.is_file():
        return []
    patterns = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        entry = line.split("#", 1)[0].strip()
        if entry:
            patterns.append(entry)
    return patterns


def _ignored(rel: str, patterns: Sequence[str]) -> bool:
    import fnmatch

    for pattern in patterns:
        cleaned = pattern.rstrip("/")
        if fnmatch.fnmatch(rel, cleaned) or fnmatch.fnmatch(rel, cleaned + "/*"):
            return True
        if rel == cleaned or rel.startswith(cleaned + "/"):
            return True
    return False


def iter_files(root: Path, patterns: Sequence[str] = ()) -> Iterable[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if patterns and _ignored(path.relative_to(root).as_posix(), patterns):
                continue
            if path.is_symlink():
                continue
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            yield path


def _snippet(line_text: str, limit: int = 160) -> str:
    text = line_text.strip()
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text


def _ext_matches(rule: R.Rule, kind: str, name: str) -> bool:
    if not rule.extensions:
        return kind in {"c", "cpp", "cmake", "make", "build", "secpol", "shell"}
    for ext in rule.extensions:
        if ext == name:
            return True
        if ext.startswith(".") and name.lower().endswith(ext.lower()):
            if ext == ".txt" and kind != "cmake":
                continue
            if ext == ".mk" and kind != "make":
                continue
            return True
        if ext == ".cmake" and kind == "cmake":
            return True
        if ext == "Makefile" and kind == "make":
            return True
    return False


def _apply_rule(
    rule: R.Rule,
    rel_path: str,
    kind: str,
    source: SourceText,
    functions: Sequence[FunctionSpan],
) -> list[Finding]:
    findings: list[Finding] = []
    seen_lines: set[int] = set()

    if rule.exclude_paths and any(re.search(pattern, rel_path) for pattern in rule.exclude_paths):
        return findings
    if rule.excludes and any(re.search(pattern, source.stripped) for pattern in rule.excludes):
        return findings
    if rule.requires_context and not any(
        re.search(pattern, source.stripped) for pattern in rule.requires_context
    ):
        return findings

    handlers = signal_handler_names(source.stripped) if rule.signal_handler_only else set()
    if rule.signal_handler_only and not handlers:
        return findings

    for pattern in rule.patterns:
        try:
            regex = re.compile(pattern)
        except re.error:  # a bad rule must never stop the scan
            continue
        for match in regex.finditer(source.stripped):
            offset = match.start()
            if source.in_string(offset) and '"' not in pattern:
                continue
            line = source.line_of(offset)
            if line in seen_lines:
                continue
            if kind in HASH_COMMENT_KINDS and source.line_text(line).lstrip().startswith("#"):
                continue
            func = enclosing_function(functions, offset)
            if rule.signal_handler_only and (func is None or func.name not in handlers):
                continue
            is_hot = bool(func and (HOT_NAME_RE.search(func.name) or inside_loop(source.code, func, offset)))
            if rule.hot_path_only and not is_hot:
                continue
            seen_lines.add(line)
            findings.append(
                Finding(
                    rule_id=rule.id,
                    title=rule.title,
                    category=rule.category,
                    severity=rule.severity,
                    message=rule.message,
                    qnx=rule.qnx,
                    fix=rule.fix,
                    docs=list(rule.docs),
                    file=rel_path,
                    line=line,
                    column=source.column_of(offset),
                    snippet=_snippet(source.line_text(line)),
                    context=f"{func.name}()" if func else "file scope",
                    tags=list(rule.tags),
                )
            )
    return findings


# ---------------------------------------------------------------------------
# Project-level checks (things a single file cannot answer)
# ---------------------------------------------------------------------------

PROJECT_CHECKS_META = {
    "QPR501": ("No IFS buildfile in the project", "build", "medium"),
    "QPR502": ("Resource manager without a security policy", "security", "high"),
    "QPR503": ("Threads but no priority-ability or policy", "realtime", "low"),
    "QPR504": ("No cross-compilation path for QNX 8.0", "build", "medium"),
    "QPR505": ("Legacy QNX networking detected in the project", "portability", "high"),
}


def project_checks(
    findings: list[Finding],
    sources: dict[str, SourceText],
    kinds: dict[str, str],
    rel_paths: list[str],
) -> list[dict]:
    """Checks that need the whole project, returned as finding dicts."""
    checks: list[dict] = []
    kinds_set = set(kinds.values())

    def view(rel: str) -> str:
        # Project checks look at code only: comments and string literals are
        # blanked, so a message that *mentions* io-pkt is not io-pkt usage.
        text = sources[rel].code
        return strip_hash_comments(text) if kinds.get(rel) in HASH_COMMENT_KINDS else text

    joined = "\n".join(view(rel) for rel in sorted(sources))

    has_build = "build" in kinds_set or "secpol" in kinds_set
    if not has_build and any(k in kinds_set for k in ("c", "cpp", "cmake", "make")):
        checks.append(
            _project_finding(
                "QPR501",
                file=rel_paths[0] if rel_paths else "",
                message=(
                    "There is no mkifs .build file (and no security policy) in the tree, so the "
                    "project cannot produce a QNX 8.0 bootable IFS image yet."
                ),
                qnx=(
                    "Generate one with 'qnxpulse buildfile <dir>': it writes an IFS buildfile "
                    "with procnto, io-sock, the slog2 logger and a startup script, plus the "
                    "matching qnx800-toolchain.cmake."
                ),
                fix="qnxpulse buildfile . --arch aarch64le --profile qemu-aarch64",
                docs=[R.DOC_MKIFS, R.DOC_MKQNXIMAGE],
            )
        )

    if ("secpol" not in kinds_set) and re.search(r"\bresmgr_attach\s*\(|\bname_attach\s*\(", joined):
        checks.append(
            _project_finding(
                "QPR502",
                file=_first_match_file(sources, r"\bresmgr_attach\s*\(|\bname_attach\s*\(", kinds),
                message=(
                    "The project publishes a resource-manager path but ships no security policy "
                    "type, so any process that can reach the path can send it messages."
                ),
                qnx=(
                    "Declare a type per service, allow_attach for its path and an explicit "
                    "channel connect rule for clients; start the service with 'on -T type_t -u uid'."
                ),
                fix="qnxpulse buildfile . --with-secpol   # writes secpol/sensor.pol",
                docs=[R.DOC_SECPOL_LANG, R.DOC_SECPOL_USE],
            )
        )

    if re.search(r"\bpthread_create\s*\(", joined) and not re.search(
        r"PROCMGR_AID_PRIORITY|procmgr_ability|allow\s+\w+\s+self:ability", joined
    ):
        checks.append(
            _project_finding(
                "QPR503",
                file=_first_match_file(sources, r"\bpthread_create\s*\(", kinds),
                message=(
                    "The project creates threads but never mentions PROCMGR_AID_PRIORITY or a "
                    "policy ability block, so any priority above the unprivileged ceiling "
                    "(procnto -P, 64 by default) will be refused at run time."
                ),
                qnx=(
                    "Keep control threads at priority <= 63, or grant the ability explicitly: "
                    "procmgr_ability(0, PROCMGR_ADN_NONROOT | PROCMGR_AOP_ALLOW | "
                    "PROCMGR_AID_PRIORITY, PROCMGR_AID_EOL) and "
                    "'allow app_t self:ability { priority; };' in the policy."
                ),
                fix="allow sensor_t self:ability {\n    priority;\n};",
                docs=[R.DOC_PROCMGR_ABILITY, R.DOC_PROCNTO],
            )
        )

    if "cmake" in kinds_set and not re.search(r"CMAKE_SYSTEM_NAME\s+QNX|qnx800-toolchain|gcc_nto", joined):
        checks.append(
            _project_finding(
                "QPR504",
                file=_first_match_file(sources, r"project\s*\(", kinds),
                message=(
                    "CMake is used but no QNX toolchain is referenced, so 'cmake -B build' "
                    "produces host objects instead of QNX 8.0 objects."
                ),
                qnx=(
                    "Configure with a toolchain file that sets CMAKE_SYSTEM_NAME QNX, qcc/q++ and "
                    "the -V target (gcc_ntoaarch64le or gcc_ntox86_64). QNXPulse generates it."
                ),
                fix="cmake -B build -DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake",
                docs=[R.DOC_QCC],
            )
        )

    if re.search(r"\bio-pkt\b|\bdevnp-|\bqnet\b", joined):
        checks.append(
            _project_finding(
                "QPR505",
                file=_first_match_file(sources, r"\bio-pkt\b|\bdevnp-|\bqnet\b", kinds),
                message=(
                    "References to io-pkt, devnp-* drivers or Qnet remain; all three are "
                    "discontinued in QNX SDP 8.0."
                ),
                qnx=(
                    "Move to io-sock: devs-* drivers, 'io-sock -m phy -m socket', mount at "
                    "/dev/socket, link libsocket.so."
                ),
                fix="io-sock -m phy -m socket ... & waitfor /dev/socket",
                docs=[R.DOC_MIGRATION_BSP, R.DOC_IOSOCK_MIGRATION],
            )
        )
    return checks


def _first_match_file(sources: dict[str, SourceText], pattern: str, kinds: dict[str, str] | None = None) -> str:
    regex = re.compile(pattern)
    kinds = kinds or {}
    for path in sorted(sources):
        text = sources[path].code
        if kinds.get(path) in HASH_COMMENT_KINDS:
            text = strip_hash_comments(text)
        if regex.search(text):
            return path
    return ""


def _project_finding(
    check_id: str,
    file: str,
    message: str,
    qnx: str,
    fix: str,
    docs: Sequence[str],
) -> dict:
    title, category, severity = PROJECT_CHECKS_META[check_id]
    return {
        "rule": check_id,
        "title": title,
        "category": category,
        "category_label": R.CATEGORY_LABELS.get(category, category),
        "severity": severity,
        "message": message,
        "qnx": qnx,
        "fix": fix,
        "docs": list(docs),
        "file": file,
        "line": 1,
        "column": 1,
        "snippet": "",
        "context": "project",
        "tags": ["project"],
    }


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


def score_report(findings: Sequence[dict], signals: Sequence[dict]) -> dict:
    """Turn findings into a 0-100 readiness score with a transparent breakdown.

    score = 100 * 90 / (penalty + 90)  + signal bonus (capped), clamped to 100.

    The rational form keeps the score monotone and bounded: a clean project is
    100, a single medium issue is still ~95, and a Linux-only daemon with a
    dozen blockers lands around 30 instead of collapsing to 0 (which would hide
    progress between two bad projects).
    """
    per_rule: dict[str, dict] = {}
    for finding in findings:
        rule = R.RULES_BY_ID.get(finding["rule"])
        if rule is None or not rule.lint:
            continue
        entry = per_rule.setdefault(
            finding["rule"],
            {
                "rule": finding["rule"],
                "title": finding["title"],
                "severity": finding["severity"],
                "category": finding["category"],
                "weight": rule.weight,
                "occurrences": 0,
            },
        )
        entry["occurrences"] += 1

    deductions = []
    penalty = 0.0
    for entry in per_rule.values():
        occurrence_factor = 1.0 + 0.3 * (min(entry["occurrences"], 4) - 1)
        points = entry["weight"] * occurrence_factor
        penalty += points
        deductions.append({**entry, "points": round(points, 1)})
    deductions.sort(key=lambda d: (-d["points"], d["rule"]))

    bonus_entries = []
    bonus = 0
    for signal in signals:
        if signal["hits"] <= 0:
            continue
        earned = min(signal["hits"], 1) * R.SIGNAL_BONUS_PER_HIT
        bonus += earned
        bonus_entries.append({"signal": signal["name"], "label": signal["label"], "points": earned})
    bonus = min(bonus, R.SIGNAL_BONUS_CAP)

    base = 100.0 * 90.0 / (penalty + 90.0) if penalty else 100.0
    total = max(0, min(100, round(base + bonus)))

    by_category: dict[str, float] = {}
    for category in R.CATEGORY_LABELS:
        cat_penalty = sum(d["points"] for d in deductions if d["category"] == category)
        by_category[category] = round(100.0 * 90.0 / (cat_penalty + 90.0), 1) if cat_penalty else 100.0

    if total >= 90:
        grade, label = "A", "QNX 8.0 ready"
    elif total >= 80:
        grade, label = "B", "portable with small fixes"
    elif total >= 70:
        grade, label = "C", "needs porting work"
    elif total >= 55:
        grade, label = "D", "significant porting work"
    else:
        grade, label = "F", "Linux-only, port required"

    return {
        "total": total,
        "grade": grade,
        "label": label,
        "base": round(base, 1),
        "penalty": round(penalty, 1),
        "bonus": bonus,
        "formula": "score = round(100 * 90 / (penalty + 90) + bonus), clamped to 0..100",
        "by_category": by_category,
        "deductions": deductions,
        "bonus_entries": bonus_entries,
    }


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def scan_project(root: str | Path, include_build_validation: bool = True) -> dict:
    """Scan *root* and return a serialisable report dictionary."""
    root_path = Path(root).resolve()
    if not root_path.exists():
        raise FileNotFoundError(f"project directory not found: {root}")

    file_reports: list[FileReport] = []
    findings: list[Finding] = []
    sources: dict[str, SourceText] = {}
    kinds: dict[str, str] = {}
    rel_paths: list[str] = []
    total_lines = 0
    ignore_patterns = load_ignore_patterns(root_path)

    for path in iter_files(root_path, ignore_patterns):
        kind = classify_file(path)
        if kind is None:
            continue
        rel = path.relative_to(root_path).as_posix()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        total_lines += lines
        source = prepare_source(text)
        sources[rel] = source
        kinds[rel] = kind
        rel_paths.append(rel)
        functions = find_functions(source.code) if kind in {"c", "cpp"} else []

        file_findings: list[Finding] = []
        for rule in R.ALL_RULES:
            if not _ext_matches(rule, kind, path.name):
                continue
            file_findings.extend(_apply_rule(rule, rel, kind, source, functions))
        file_findings.sort(key=lambda f: f.sort_key)
        findings.extend(file_findings)
        file_reports.append(
            FileReport(
                path=rel,
                kind=kind,
                language=KIND_LANGUAGE.get(kind, kind),
                lines=lines,
                findings=file_findings,
            )
        )

    findings.sort(key=lambda f: f.sort_key)

    project_findings = project_checks(findings, sources, kinds, rel_paths)
    all_dicts = [f.to_dict() for f in findings] + project_findings
    all_dicts.sort(
        key=lambda f: (R.SEVERITY_ORDER.get(f["severity"], 9), f["file"], f["line"], f["rule"])
    )

    # Positive QNX signals -------------------------------------------------
    signal_hits = []
    joined = "\n".join(src.stripped for src in sources.values())
    for signal in R.QNX_SIGNALS:
        hits = len(re.findall(signal.pattern, joined))
        signal_hits.append(
            {
                "name": signal.name,
                "label": signal.label,
                "pattern": signal.pattern,
                "hits": hits,
                "docs": signal.docs,
            }
        )

    score = score_report(all_dicts, signal_hits)

    summary = {level: 0 for level in R.SEVERITY_ORDER}
    for finding in all_dicts:
        summary[finding["severity"]] = summary.get(finding["severity"], 0) + 1

    by_category: dict[str, int] = {key: 0 for key in R.CATEGORY_LABELS}
    for finding in all_dicts:
        by_category[finding["category"]] = by_category.get(finding["category"], 0) + 1

    languages: dict[str, int] = {}
    for report in file_reports:
        languages[report.language] = languages.get(report.language, 0) + 1

    build_validation = []
    if include_build_validation:
        from . import validate as V  # local import keeps the scanner dependency-free

        for rel in rel_paths:
            if kinds[rel] != "build":
                continue
            policy_rel = next((p for p in rel_paths if kinds[p] == "secpol"), None)
            policy_text = sources[policy_rel].raw if policy_rel else None
            result = V.validate_buildfile_text(sources[rel].raw, path=rel, policy_text=policy_text)
            build_validation.append({"path": rel, "issues": result["issues"], "ok": result["ok"]})

    files_sorted = sorted(file_reports, key=lambda r: r.path)
    return {
        "tool": "qnxpulse",
        "version": VERSION,
        "target": "QNX SDP 8.0 (QNX OS 8.0)",
        "project": {
            "name": root_path.name,
            "root": str(root_path),
            "files_scanned": len(files_sorted),
            "lines_scanned": total_lines,
            "kinds": kinds,
            "languages": languages,
            "ignored": ignore_patterns,
            "has_buildfile": "build" in set(kinds.values()),
            "has_secpol": "secpol" in set(kinds.values()),
        },
        "score": score,
        "summary": summary,
        "by_category": by_category,
        "signals": [s for s in signal_hits if s["hits"] > 0],
        "findings": all_dicts,
        "files": [report.to_dict() for report in files_sorted],
        "build_validation": build_validation,
    }
