"""QNXPulse command line interface.

    python3 -m qnxpulse scan      <project>    # static analysis + readiness score
    python3 -m qnxpulse buildfile <project>    # generate IFS buildfile / policy / toolchain
    python3 -m qnxpulse validate  <path>       # check buildfiles, policies, toolchains
    python3 -m qnxpulse migrate   <project>    # annotated copy + porting plan
    python3 -m qnxpulse serve                  # local web dashboard
    python3 -m qnxpulse demo                   # scan the bundled examples end to end
    python3 -m qnxpulse rules                  # list the rule database
    python3 -m qnxpulse doctor                 # host environment check

Only the Python standard library is used, so the tool runs from a checkout with
``python3 -m qnxpulse`` on Windows, macOS and Linux.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import textwrap
from pathlib import Path

from . import buildfile as B
from . import migrate as M
from . import report as REP
from . import rules as R
from . import scanner as SC
from . import validate as V

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent

# ---------------------------------------------------------------------------
# Terminal helpers
# ---------------------------------------------------------------------------

_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _COLOR else text


def green(text: str) -> str:
    return _c(text, "32")


def yellow(text: str) -> str:
    return _c(text, "33")


def red(text: str) -> str:
    return _c(text, "31")


def cyan(text: str) -> str:
    return _c(text, "36")


def bold(text: str) -> str:
    return _c(text, "1")


SEVERITY_PAINT = {
    "critical": red,
    "high": red,
    "medium": yellow,
    "low": cyan,
    "info": lambda t: t,
}


def _print_findings(report: dict, limit: int = 12, stream=None) -> None:
    stream = stream or sys.stdout
    findings = report["findings"]
    if not findings:
        print(green("  no findings — this tree is QNX 8.0 clean"), file=stream)
        return
    print(f"  {'SEVERITY':<9} {'RULE':<8} {'WHERE':<34} WHAT", file=stream)
    for finding in findings[:limit]:
        paint = SEVERITY_PAINT.get(finding["severity"], lambda t: t)
        where = f"{finding['file']}:{finding['line']}" if finding["file"] else "(project)"
        if len(where) > 33:
            where = "…" + where[-32:]
        severity = f"{finding['severity']:<9}"
        print(f"  {paint(severity)} {finding['rule']:<8} {where:<34} {finding['title'][:60]}",
              file=stream)
    if len(findings) > limit:
        print(f"  … {len(findings) - limit} more (see the full report)", file=stream)


def _summary(report: dict, stream=None) -> None:
    stream = stream or sys.stdout
    score = report["score"]
    project = report["project"]
    paint = green if score["total"] >= 80 else yellow if score["total"] >= 55 else red
    print(file=stream)
    print(bold(f"  {project['name']}") + f"  ·  {project['files_scanned']} files, "
          f"{project['lines_scanned']} lines", file=stream)
    print(f"  QNX 8.0 readiness  {paint(bold(str(score['total'])))}/100  "
          f"grade {score['grade']} ({score['label']})", file=stream)
    print(f"  penalty {score['penalty']}  ·  evidence bonus {score['bonus']}  ·  "
          f"critical {report['summary'].get('critical', 0)}, high {report['summary'].get('high', 0)}, "
          f"medium {report['summary'].get('medium', 0)}", file=stream)
    print(file=stream)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_scan(args: argparse.Namespace) -> int:
    try:
        report = SC.scan_project(args.project, include_build_validation=not args.no_build_validation)
    except FileNotFoundError as error:
        print(red(f"  {error}"), file=sys.stderr)
        return 2
    machine = args.format != "text"
    human = sys.stderr if machine else sys.stdout
    _summary(report, human)
    _print_findings(report, limit=args.limit, stream=human)

    if args.out:
        paths = REP.write_reports(report, args.out)
        print(file=human)
        for path in paths:
            print(f"  wrote {cyan(path)}", file=human)
    if args.format == "json":
        sys.stdout.write(REP.to_json(report))
    elif args.format == "md":
        sys.stdout.write(REP.render_markdown(report))
    elif args.format == "html":
        sys.stdout.write(REP.render_html(report))

    if args.fail_under is not None and report["score"]["total"] < args.fail_under:
        print(red(f"  score {report['score']['total']} is below --fail-under {args.fail_under}"),
              file=sys.stderr)
        return 1
    return 0


def cmd_buildfile(args: argparse.Namespace) -> int:
    root = Path(args.project)
    if not root.is_dir():
        print(red(f"  not a directory: {root}"))
        return 2
    spec = B.infer_spec(
        root,
        name=args.name,
        arch=args.arch,
        profile=args.profile,
        startup=args.startup,
        instrumented=args.instrument,
        with_secpol=not args.no_secpol,
        services=args.service or (),
    )
    if args.stdout:
        sys.stdout.write(B.render_buildfile(spec))
        if not args.no_secpol:
            sys.stdout.write("\n# ---- secpol/" + spec.name + ".pol ----\n")
            sys.stdout.write(B.render_secpol(spec))
        return 0

    written = B.write_bundle(root, args.out, spec)
    print(bold(f"  generated QNX 8.0 artefacts for {spec.name}") + f"  ({spec.arch}, {spec.profile})")
    for rel in written:
        print(f"    {cyan(str(Path(args.out) / rel))}")
    print()
    print(f"  kernel   {B.PROCNTO['instrumented' if spec.instrumented else 'normal']}")
    print(f"  startup  {spec.resolved_startup()}  (BSP-provided — use --startup to override)")
    print(f"  services {', '.join(s.path + ' as ' + s.type_name for s in spec.services)}")
    print()
    buildfile = B.render_buildfile(spec)
    policy = B.render_secpol(spec) if not args.no_secpol else None
    result = V.validate_buildfile_text(buildfile, path="images/" + spec.name + ".build", policy_text=policy)
    for issue in result["issues"]:
        paint = {"error": red, "warning": yellow, "info": cyan}.get(issue["level"], str)
        print(f"  {paint(issue['level']):<16} line {issue['line']:<4} {issue['message']}")
    if result["ok"]:
        print(green("  buildfile validates: PASS"))
    return 0 if result["ok"] else 1


def cmd_validate(args: argparse.Namespace) -> int:
    if args.policy:
        result = V.validate_file(args.path, policy_path=args.policy)
        results = [result]
    elif Path(args.path).is_dir():
        bundle = V.validate_project(args.path)
        results = bundle["results"]
    else:
        results = [V.validate_file(args.path)]

    total_errors = 0
    stream = sys.stderr if args.json else sys.stdout
    for result in results:
        status = green("PASS") if result["ok"] else red("FAIL")
        print(f"\n  {bold(result['path'])} — {status}  "
              f"({result['counts']['error']} errors, {result['counts']['warning']} warnings)",
              file=stream)
        for issue in result["issues"]:
            paint = {"error": red, "warning": yellow, "info": cyan}.get(issue["level"], str)
            line = f"line {issue['line']}" if issue["line"] else "      "
            print(f"    {paint(issue['level']):<16} {line:<9} {issue['code']}  {issue['message']}",
                  file=stream)
            if issue["hint"]:
                for wrapped in textwrap.wrap(issue["hint"], 96):
                    print(f"        {wrapped}", file=stream)
        total_errors += result["counts"]["error"]

    if args.json:
        sys.stdout.write(json.dumps(results, indent=2, ensure_ascii=False) + "\n")
    return 0 if total_errors == 0 else 1


def cmd_migrate(args: argparse.Namespace) -> int:
    report = SC.scan_project(args.project)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    plan_path = out / "PORTING-PLAN.md"
    plan_path.write_text(M.migration_plan(report), encoding="utf-8")
    print(bold(f"  porting plan written to {plan_path}"))
    if not args.plan_only:
        annotated = M.annotate_tree(args.project, report, out / "annotated")
        print(f"  annotated copy: {cyan(annotated['root'])}  "
              f"({len(annotated['files'])} file(s) annotated)")
        for item in annotated["files"]:
            print(f"    {item['file']}  +{item['annotations']} annotation(s)")
        diff_path = out / "annotations.diff"
        diff_path.write_text("\n".join(item["diff"] for item in annotated["files"]), encoding="utf-8")
        print(f"  unified diff:    {cyan(str(diff_path))}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from . import server as S

    extra = list(args.project or [])
    S.serve(REPO_ROOT, host=args.host, port=args.port, extra_projects=extra)
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    examples = REPO_ROOT / "examples"
    names = ["sensor-fusion-node", "legacy-linux-daemon", "legacy-linux-daemon-qnx"]
    print(bold("  QNXPulse demo — generating the artefacts a judge can inspect"))
    print()
    for name in names:
        root = examples / name
        if not root.is_dir():
            print(yellow(f"  missing example {root}"))
            continue
        report = SC.scan_project(root)
        _summary(report)
        written = REP.write_reports(report, out)
        print(f"  reports: {cyan(written[0])} (+ .md, .html)")
        if name != "sensor-fusion-node":
            spec = B.infer_spec(root, name=name.replace("-", "_"))
            bundle = B.write_bundle(root, out / "build" / name, spec)
            print(f"  artefacts: {len(bundle)} file(s) under {cyan(str(out / 'build' / name))}")
        else:
            spec = B.infer_spec(root, name="sensor_fusion_node")
            bundle = B.write_bundle(root, out / "build" / name, spec)
            for rel in bundle:
                print(f"    {rel}")
        validation = V.validate_project(out / "build" / name)
        print(f"  validation: {'PASS' if validation['ok'] else 'FAIL'} "
              f"({validation['counts']['error']} errors, {validation['counts']['warning']} warnings)")
        print()
    before = SC.scan_project(examples / "legacy-linux-daemon")["score"]["total"]
    after = SC.scan_project(examples / "legacy-linux-daemon-qnx")["score"]["total"]
    print(bold(f"  before {before} → after {after}  (Δ +{after - before})"))
    print(f"  artefacts in {cyan(str(out))}")
    return 0


def cmd_rules(args: argparse.Namespace) -> int:
    if args.json:
        sys.stdout.write(json.dumps(R.rule_table(), indent=2, ensure_ascii=False) + "\n")
        return 0
    current = None
    for rule in R.ALL_RULES:
        if args.category and rule.category != args.category:
            continue
        if rule.category != current:
            current = rule.category
            print()
            print(bold(f"  {R.CATEGORY_LABELS.get(current, current)}"))
        paint = SEVERITY_PAINT.get(rule.severity, lambda t: t)
        print(f"    {rule.id:<8} {paint(f'{rule.severity:<9}')} {rule.title}")
    print()
    print(f"  {len(R.ALL_RULES)} rules total")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    print(bold("  QNXPulse host check"))
    print()
    print(f"  python           {sys.version.split()[0]}  ({sys.executable})")
    print(f"  platform         {sys.platform}")
    qnx_target = os.environ.get("QNX_TARGET")
    qnx_host = os.environ.get("QNX_HOST")
    qcc = shutil.which("qcc")
    mkifs = shutil.which("mkifs")
    for label, value, hint in (
        ("QNX_TARGET", qnx_target, "source $QNX_SDP/qnxsdp-env.sh"),
        ("QNX_HOST", qnx_host, "source $QNX_SDP/qnxsdp-env.sh"),
        ("qcc", qcc, "install QNX SDP 8.0 (free via QNX Everywhere)"),
        ("mkifs", mkifs, "install QNX SDP 8.0"),
    ):
        mark = green("ok") if value else yellow("missing")
        print(f"  {label:<16} {mark:<22} {value or hint}")
    print()
    if qcc and mkifs:
        print(green("  host can build QNX 8.0 images; run 'python3 -m qnxpulse buildfile <project>'"))
    else:
        print("  analysis, buildfile generation and validation work without an SDP;")
        print("  only mkifs/secpolcompile need QNX SDP 8.0 (free for non-commercial use):")
        print("  https://qnx.software/en/developers/get-started/qnx-everywhere")
    print()
    print(f"  rule database    {len(R.ALL_RULES)} rules, "
          f"{len(R.CATEGORY_LABELS)} categories")
    print(f"  examples         {REPO_ROOT / 'examples'}")
    return 0


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qnxpulse",
        description="QNXPulse — audit, port and image Linux code for QNX SDP 8.0.",
        epilog="Docs: README.md · codelab/README.md · docs/ARCHITECTURE.md",
    )
    parser.add_argument("--version", action="version", version=f"QNXPulse {SC.VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="static analysis and QNX 8.0 readiness score")
    scan.add_argument("project", help="project directory")
    scan.add_argument("--format", choices=["text", "json", "md", "html"], default="text")
    scan.add_argument("--out", help="write report.json/.md/.html into this directory")
    scan.add_argument("--limit", type=int, default=12, help="findings to print (default 12)")
    scan.add_argument("--fail-under", type=int, default=None, help="exit 1 below this score")
    scan.add_argument("--no-build-validation", action="store_true")
    scan.set_defaults(func=cmd_scan)

    build = sub.add_parser("buildfile", help="generate IFS buildfile, policy and toolchain")
    build.add_argument("project", help="project directory")
    build.add_argument("--arch", choices=sorted(B.QCC_TARGETS), default="aarch64le")
    build.add_argument("--profile", choices=sorted(B.PROFILES), default="qemu-aarch64")
    build.add_argument("--startup", default="", help="BSP startup program name")
    build.add_argument("--name", default=None, help="image name (default: directory name)")
    build.add_argument("--service", action="append", help="binary to place in the image (repeatable)")
    build.add_argument("--instrument", action="store_true", help="use procnto-smp-instr")
    build.add_argument("--no-secpol", action="store_true", help="skip the security policy")
    build.add_argument("--out", default="qnx", help="output directory (default: qnx)")
    build.add_argument("--stdout", action="store_true", help="print instead of writing files")
    build.set_defaults(func=cmd_buildfile)

    val = sub.add_parser("validate", help="validate .build / .cmake / .pol files")
    val.add_argument("path", help="file or directory")
    val.add_argument("--policy", help="security policy to cross-check against")
    val.add_argument("--json", action="store_true")
    val.set_defaults(func=cmd_validate)

    mig = sub.add_parser("migrate", help="annotated copy plus a porting plan")
    mig.add_argument("project", help="project directory")
    mig.add_argument("--out", default="qnx-migration", help="output directory")
    mig.add_argument("--plan-only", action="store_true")
    mig.set_defaults(func=cmd_migrate)

    serve = sub.add_parser("serve", help="local web dashboard")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8787)
    serve.add_argument("--project", action="append", help="extra project directory to expose")
    serve.set_defaults(func=cmd_serve)

    demo = sub.add_parser("demo", help="scan the bundled examples end to end")
    demo.add_argument("--out", default="out/demo")
    demo.set_defaults(func=cmd_demo)

    rules = sub.add_parser("rules", help="list the rule database")
    rules.add_argument("--category", choices=sorted(R.CATEGORY_LABELS))
    rules.add_argument("--json", action="store_true")
    rules.set_defaults(func=cmd_rules)

    doctor = sub.add_parser("doctor", help="check the host for QNX tooling")
    doctor.set_defaults(func=cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
