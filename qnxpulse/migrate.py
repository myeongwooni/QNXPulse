"""Turn a scan into an actionable migration.

``annotate_tree`` copies the project and inserts a one-line comment above every
flagged line, so a developer can read the porting work inside their own editor.
Comments only — the annotated tree still compiles, which is what makes this
safe to run on a real repository.
"""

from __future__ import annotations

import difflib
import shutil
from pathlib import Path
from typing import Sequence

from . import rules as R

ANNOTATION_PREFIX = "QNXPULSE"


def _annotation(finding: dict) -> str:
    return (
        f"{ANNOTATION_PREFIX}[{finding['rule']}]: {finding['title']} — "
        f"{finding['qnx'].split('. ')[0]}."
    )


def annotate_source(text: str, findings: Sequence[dict], *, comment: str = "//") -> str:
    """Insert annotation comments above the flagged lines of one file."""
    if not findings:
        return text
    lines = text.splitlines(keepends=True)
    by_line: dict[int, list[dict]] = {}
    for finding in findings:
        by_line.setdefault(int(finding["line"]), []).append(finding)
    out: list[str] = []
    for number, line in enumerate(lines, start=1):
        for finding in by_line.get(number, []):
            indent = line[: len(line) - len(line.lstrip())]
            out.append(f"{indent}{comment} {_annotation(finding)}\n")
        out.append(line)
    return "".join(out)


def annotate_tree(root: str | Path, report: dict, outdir: str | Path) -> dict:
    """Copy *root* to *outdir* and annotate the C/C++ files that have findings."""
    source = Path(root)
    target = Path(outdir)
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(".git", "build", "out"))

    per_file: dict[str, list[dict]] = {}
    for finding in report["findings"]:
        if finding["file"] and finding["file"].endswith((".c", ".h", ".cc", ".cpp", ".cxx", ".hpp")):
            per_file.setdefault(finding["file"], []).append(finding)

    annotated: list[dict] = []
    for rel, findings in sorted(per_file.items()):
        path = target / rel
        if not path.is_file():
            continue
        original = path.read_text(encoding="utf-8", errors="replace")
        updated = annotate_source(original, findings)
        if updated == original:
            continue
        path.write_text(updated, encoding="utf-8")
        diff = "".join(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                updated.splitlines(keepends=True),
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
            )
        )
        annotated.append({"file": rel, "annotations": len(findings), "diff": diff})
    return {"root": str(target), "files": annotated}


def migration_plan(report: dict, *, max_steps_per_category: int = 6) -> str:
    """A Markdown plan ordered by what blocks a QNX 8.0 build first."""
    project = report["project"]
    score = report["score"]
    out: list[str] = []
    add = out.append

    add(f"# Porting plan — {project['name']}")
    add("")
    add(f"Current QNX 8.0 readiness: **{score['total']}/100 (grade {score['grade']})**.")
    add("")
    add("Work through the phases below in order: a phase only becomes reachable once the "
        "previous one builds.")
    add("")

    phases = [
        ("1. Make it compile", ("portability", "build")),
        ("2. Make it deterministic", ("realtime",)),
        ("3. Make it least-privilege", ("security",)),
        ("4. Make it observable", ("observability",)),
    ]
    for title, categories in phases:
        relevant = [f for f in report["findings"] if f["category"] in categories]
        if not relevant:
            continue
        add(f"## {title}")
        add("")
        grouped: dict[str, list[dict]] = {}
        for finding in relevant:
            grouped.setdefault(finding["rule"], []).append(finding)
        ordered = sorted(
            grouped.items(),
            key=lambda item: (
                R.SEVERITY_ORDER.get(item[1][0]["severity"], 9),
                -len(item[1]),
                item[0],
            ),
        )
        for rule_id, items in ordered[: max_steps_per_category * 3]:
            rule = R.RULES_BY_ID.get(rule_id)
            first = items[0]
            locations = ", ".join(f"`{i['file']}:{i['line']}`" for i in items[:4])
            more = f" (+{len(items) - 4} more)" if len(items) > 4 else ""
            add(f"- [ ] **{rule_id} {first['title']}** — {len(items)} site(s): {locations}{more}")
            if rule is not None:
                add(f"      - QNX 8.0: {rule.qnx.split('. ')[0]}.")
        add("")

    add("## Then generate the QNX artefacts")
    add("")
    add("```sh")
    add("python3 -m qnxpulse buildfile . --arch aarch64le --profile qemu-aarch64")
    add("python3 -m qnxpulse validate .")
    add("python3 -m qnxpulse scan . --format md --out out/")
    add("```")
    add("")
    add("The buildfile generator writes the IFS buildfile, the security policy and "
        "`qnx800-toolchain.cmake`; the validator cross-checks the types the startup "
        "script uses against the policy before you spend a boot cycle on it.")
    return "\n".join(out) + "\n"
