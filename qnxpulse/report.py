"""Report rendering: JSON, Markdown and a self-contained HTML document.

The HTML report has no external assets and no JavaScript requirement: every
finding is a ``<details>`` element, so it opens fine from a file:// URL, in
GitHub Pages, or as an attachment.
"""

from __future__ import annotations

import html
import json

SEVERITY_BADGE = {
    "critical": "CRIT",
    "high": "HIGH",
    "medium": "MED",
    "low": "LOW",
    "info": "INFO",
}

SEVERITY_COLOR = {
    "critical": "#ff4d6d",
    "high": "#ff8f4d",
    "medium": "#ffd166",
    "low": "#7cc7ff",
    "info": "#9aa7b8",
}


def to_json(report: dict, indent: int = 2) -> str:
    return json.dumps(report, indent=indent, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _md_escape(text: str) -> str:
    return text.replace("|", "\\|")


def render_markdown(report: dict, *, limit: int | None = None) -> str:
    score = report["score"]
    project = report["project"]
    out: list[str] = []
    add = out.append

    add(f"# QNXPulse report — {project['name']}")
    add("")
    add(f"Target: **{report['target']}** · QNXPulse {report['version']} · "
        f"{project['files_scanned']} files / {project['lines_scanned']} lines")
    add("")
    add("## QNX 8.0 readiness")
    add("")
    add(f"### {score['total']} / 100 — grade {score['grade']} ({score['label']})")
    add("")
    add(f"`{score['formula']}`  → base {score['base']} + evidence bonus {score['bonus']} "
        f"(penalty {score['penalty']})")
    add("")
    add("| Severity | Findings |")
    add("| --- | ---: |")
    for level in ("critical", "high", "medium", "low", "info"):
        add(f"| {level} | {report['summary'].get(level, 0)} |")
    add("")
    add("| Category | Score | Findings |")
    add("| --- | ---: | ---: |")
    from .rules import CATEGORY_LABELS

    for key, label in CATEGORY_LABELS.items():
        add(f"| {label} | {score['by_category'].get(key, 100)} | {report['by_category'].get(key, 0)} |")
    add("")

    findings = report["findings"]
    if limit is not None:
        findings = findings[:limit]

    if findings:
        add("## Findings")
        add("")
        add("| # | Severity | Rule | File:line | What |")
        add("| ---: | --- | --- | --- | --- |")
        for index, finding in enumerate(findings, start=1):
            location = f"`{finding['file']}:{finding['line']}`" if finding["file"] else "project"
            add(
                f"| {index} | {finding['severity']} | `{finding['rule']}` "
                f"{_md_escape(finding['title'])} | {location} | "
                f"{_md_escape(finding['message'].split('. ')[0])}. |"
            )
        add("")

        add("## What to change")
        add("")
        for index, finding in enumerate(findings, start=1):
            add(f"### {index}. `{finding['rule']}` — {finding['title']}")
            add("")
            if finding["file"]:
                add(f"**Where:** `{finding['file']}:{finding['line']}` "
                    f"(in `{finding['context']}`)" if finding["context"] else
                    f"**Where:** `{finding['file']}:{finding['line']}`")
                if finding["snippet"]:
                    add("")
                    add("```c")
                    add(finding["snippet"])
                    add("```")
            add("")
            add(f"**Why:** {finding['message']}")
            add("")
            add(f"**QNX 8.0:** {finding['qnx']}")
            if finding["fix"]:
                add("")
                add("```c")
                add(finding["fix"])
                add("```")
            if finding["docs"]:
                add("")
                add("Docs: " + " · ".join(f"<{url}>" for url in finding["docs"]))
            add("")

    signals = report.get("signals", [])
    if signals:
        add("## QNX 8.0 evidence already in the tree")
        add("")
        for signal in signals:
            add(f"- **{signal['label']}** — {signal['hits']} hit(s)")
        add("")

    if report.get("build_validation"):
        add("## Buildfile validation")
        add("")
        for item in report["build_validation"]:
            status = "PASS" if item["ok"] else "FAIL"
            add(f"- `{item['path']}` — **{status}**, {len(item['issues'])} issue(s)")
            for issue in item["issues"][:10]:
                add(f"  - [{issue['level']}] line {issue['line']}: {issue['message']}")
        add("")

    if score.get("deductions"):
        add("## Score breakdown")
        add("")
        add("| Rule | Severity | Occurrences | Points |")
        add("| --- | --- | ---: | ---: |")
        for deduction in score["deductions"]:
            add(f"| `{deduction['rule']}` | {deduction['severity']} | "
                f"{deduction['occurrences']} | {deduction['points']} |")
        add("")

    add("---")
    add("")
    add("Generated by QNXPulse. Rules and the QNX 8.0 sources behind them are listed in "
        "`docs/QNX-REFERENCE.md`.")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------


def _gauge(score: int) -> str:
    """Inline SVG arc gauge (no JS, no fonts)."""
    import math

    radius = 74
    circumference = math.pi * radius  # half circle
    filled = circumference * (score / 100.0)
    color = "#3ddc97" if score >= 80 else "#ffd166" if score >= 55 else "#ff6b6b"
    return f"""
<svg viewBox="0 0 200 116" role="img" aria-label="readiness {score} out of 100">
  <path d="M 22 104 A 78 78 0 0 1 178 104" fill="none" stroke="#20303f" stroke-width="16" stroke-linecap="round"/>
  <path d="M 22 104 A 78 78 0 0 1 178 104" fill="none" stroke="{color}" stroke-width="16"
        stroke-linecap="round" stroke-dasharray="{filled:.1f} {circumference:.1f}"/>
  <text x="100" y="92" text-anchor="middle" font-size="44" font-weight="700" fill="#eaf2f8">{score}</text>
  <text x="100" y="112" text-anchor="middle" font-size="12" fill="#8fa3b8">out of 100</text>
</svg>"""


def render_html(report: dict) -> str:
    project = report["project"]
    score = report["score"]
    from .rules import CATEGORY_LABELS

    def badge(severity: str) -> str:
        return (
            f'<span class="badge" style="background:{SEVERITY_COLOR.get(severity, "#888")}22;'
            f'color:{SEVERITY_COLOR.get(severity, "#888")};border-color:{SEVERITY_COLOR.get(severity, "#888")}55">'
            f'{SEVERITY_BADGE.get(severity, severity.upper())}</span>'
        )

    findings_html = []
    for finding in report["findings"]:
        location = (
            f'<code>{html.escape(finding["file"])}:{finding["line"]}</code>'
            if finding["file"] else "<span class=dim>project-wide</span>"
        )
        docs = " ".join(
            f'<a href="{html.escape(url)}" target="_blank" rel="noopener">{html.escape(_short_url(url))}</a>'
            for url in finding["docs"]
        )
        snippet = (
            f'<pre class="code"><code>{html.escape(finding["snippet"])}</code></pre>'
            if finding["snippet"] else ""
        )
        fix = (
            f'<div class="fix"><div class="fix-label">QNX 8.0 pattern</div>'
            f'<pre class="code"><code>{html.escape(finding["fix"])}</code></pre></div>'
            if finding["fix"] else ""
        )
        findings_html.append(f"""
<details class="finding" data-severity="{finding['severity']}" data-category="{finding['category']}">
  <summary>
    {badge(finding['severity'])}
    <span class="rule">{finding['rule']}</span>
    <span class="title">{html.escape(finding['title'])}</span>
    <span class="loc">{location}</span>
  </summary>
  <div class="body">
    <p class="msg">{html.escape(finding['message'])}</p>
    {snippet}
    <div class="qnx"><div class="fix-label">In QNX 8.0</div><p>{html.escape(finding['qnx'])}</p></div>
    {fix}
    <div class="docs">{docs}</div>
  </div>
</details>""")

    category_rows = "".join(
        f"<tr><td>{html.escape(label)}</td>"
        f"<td class='num'>{score['by_category'].get(key, 100)}</td>"
        f"<td class='num'>{report['by_category'].get(key, 0)}</td></tr>"
        for key, label in CATEGORY_LABELS.items()
    )

    signals_html = "".join(
        f"<li><span class='sig'>{html.escape(signal['label'])}</span>"
        f"<span class='dim'>{signal['hits']} hit(s)</span></li>"
        for signal in report.get("signals", [])
    )

    build_html = ""
    for item in report.get("build_validation", []):
        rows = "".join(
            f"<tr class='{issue['level']}'><td>{issue['level']}</td><td>{issue['line']}</td>"
            f"<td><code>{issue['code']}</code></td><td>{html.escape(issue['message'])}</td></tr>"
            for issue in item["issues"]
        )
        status = "pass" if item["ok"] else "fail"
        build_html += f"""
<section class="card">
  <h3>{html.escape(item['path'])} <span class="pill {status}">{'PASS' if item['ok'] else 'FAIL'}</span></h3>
  <table class="issues"><thead><tr><th>Level</th><th>Line</th><th>Code</th><th>Message</th></tr></thead>
  <tbody>{rows or '<tr><td colspan=4>no issues</td></tr>'}</tbody></table>
</section>"""

    score_rows = "".join(
        f"<tr><td><code>{d['rule']}</code></td><td>{d['severity']}</td>"
        f"<td class='num'>{d['occurrences']}</td><td class='num'>{d['points']}</td></tr>"
        for d in score.get("deductions", [])
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>QNXPulse report — {html.escape(project['name'])}</title>
<style>
  :root {{
    color-scheme: dark;
    --bg:#0b1218; --panel:#111c25; --panel2:#16232e; --line:#22323f;
    --text:#eaf2f8; --dim:#8fa3b8; --accent:#3ddc97;
  }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:linear-gradient(180deg,#0b1218,#0d1720 60%,#0b1218);
         color:var(--text); font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,"Noto Sans KR",sans-serif; }}
  .wrap {{ max-width:1040px; margin:0 auto; padding:40px 22px 80px; }}
  header {{ display:flex; align-items:center; gap:18px; flex-wrap:wrap; margin-bottom:28px; }}
  .logo {{ width:44px;height:44px;border-radius:12px;background:linear-gradient(135deg,#3ddc97,#1f7a8c);
           display:grid;place-items:center;font-weight:800;color:#04141a;font-size:18px; }}
  h1 {{ font-size:22px; margin:0; letter-spacing:-.01em; }}
  .sub {{ color:var(--dim); font-size:13px; }}
  .grid {{ display:grid; grid-template-columns:300px 1fr; gap:20px; align-items:start; }}
  @media (max-width:760px) {{ .grid {{ grid-template-columns:1fr; }} }}
  .card {{ background:var(--panel); border:1px solid var(--line); border-radius:16px; padding:18px 20px; }}
  .score {{ text-align:center; }}
  .grade {{ font-size:13px; color:var(--dim); margin-top:-6px; }}
  .grade b {{ color:var(--accent); font-size:15px; }}
  table {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
  th, td {{ text-align:left; padding:7px 8px; border-bottom:1px solid var(--line); }}
  th {{ color:var(--dim); font-weight:600; font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
  td.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
  .badge {{ font-size:10.5px; font-weight:700; padding:2px 7px; border-radius:999px; border:1px solid; letter-spacing:.04em; }}
  .finding {{ border:1px solid var(--line); border-radius:12px; margin:9px 0; background:var(--panel); }}
  .finding summary {{ display:flex; gap:10px; align-items:center; padding:11px 14px; cursor:pointer; list-style:none; }}
  .finding summary::-webkit-details-marker {{ display:none; }}
  .finding .rule {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; color:var(--dim); }}
  .finding .title {{ flex:1; font-weight:600; }}
  .finding .loc code {{ font-size:12px; color:#9fd3ff; }}
  .body {{ padding:4px 16px 16px; border-top:1px solid var(--line); }}
  .msg {{ color:#c8d7e4; }}
  pre.code {{ background:#0a141b; border:1px solid var(--line); border-radius:10px; padding:11px 13px;
              overflow:auto; font-size:12.5px; line-height:1.5; }}
  pre.code code {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; color:#d8e6f2; }}
  .fix-label {{ font-size:11px; text-transform:uppercase; letter-spacing:.06em; color:var(--accent); margin:10px 0 6px; }}
  .docs a {{ color:#8ecbff; font-size:12px; margin-right:12px; word-break:break-all; }}
  .pill {{ font-size:10.5px; padding:2px 8px; border-radius:999px; }}
  .pill.pass {{ background:#3ddc9722; color:#3ddc97; }}
  .pill.fail {{ background:#ff6b6b22; color:#ff6b6b; }}
  .dim {{ color:var(--dim); font-size:12.5px; }}
  ul.signals {{ list-style:none; padding:0; margin:8px 0 0; }}
  ul.signals li {{ display:flex; justify-content:space-between; padding:6px 0; border-bottom:1px solid var(--line); }}
  .sig {{ font-size:13px; }}
  .metro {{ display:flex; gap:8px; flex-wrap:wrap; margin-top:10px; }}
  .metro div {{ background:var(--panel2); border:1px solid var(--line); border-radius:10px; padding:8px 12px; font-size:12px; }}
  .metro b {{ display:block; font-size:17px; }}
  footer {{ margin-top:34px; color:var(--dim); font-size:12px; }}
  h2 {{ font-size:16px; margin:30px 0 10px; }}
  h3 {{ font-size:14px; margin:0 0 10px; }}
  table.issues td:first-child {{ text-transform:uppercase; font-size:11px; letter-spacing:.05em; }}
  tr.error td:first-child {{ color:#ff6b6b; }}
  tr.warning td:first-child {{ color:#ffd166; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="logo">QP</div>
    <div>
      <h1>{html.escape(project['name'])} — QNX 8.0 readiness</h1>
      <div class="sub">{html.escape(report['target'])} · {project['files_scanned']} files ·
        {project['lines_scanned']} lines · QNXPulse {report['version']}</div>
    </div>
  </header>

  <div class="grid">
    <div class="card score">
      {_gauge(score['total'])}
      <div class="grade">grade <b>{score['grade']}</b> — {html.escape(score['label'])}</div>
      <div class="metro">
        <div><b>{report['summary'].get('critical', 0)}</b>critical</div>
        <div><b>{report['summary'].get('high', 0)}</b>high</div>
        <div><b>{report['summary'].get('medium', 0)}</b>medium</div>
      </div>
      <p class="dim" style="margin:12px 0 0;text-align:left">{html.escape(score['formula'])}<br>
        base {score['base']} + evidence bonus {score['bonus']}</p>
    </div>
    <div>
      <section class="card">
        <h3>Score by category</h3>
        <table><thead><tr><th>Category</th><th class="num">Score</th><th class="num">Findings</th></tr></thead>
        <tbody>{category_rows}</tbody></table>
      </section>
      <section class="card" style="margin-top:14px">
        <h3>QNX 8.0 evidence already in the tree</h3>
        <ul class="signals">{signals_html or '<li class="dim">none detected</li>'}</ul>
      </section>
    </div>
  </div>

  <h2>Findings ({len(report['findings'])})</h2>
  {''.join(findings_html) or '<p class="dim">No findings — this tree is already QNX 8.0 clean.</p>'}

  {('<h2>Buildfile validation</h2>' + build_html) if build_html else ''}

  <h2>Score breakdown</h2>
  <section class="card">
    <table><thead><tr><th>Rule</th><th>Severity</th><th class="num">Occurrences</th><th class="num">Points</th></tr></thead>
    <tbody>{score_rows or '<tr><td colspan=4 class=dim>no deductions</td></tr>'}</tbody></table>
  </section>

  <footer>Generated by QNXPulse {report['version']}. Rule sources: docs/QNX-REFERENCE.md
    (QNX SDP 8.0 documentation, accessed 2026-12-12).</footer>
</div>
</body>
</html>
"""


def _short_url(url: str) -> str:
    text = url.replace("https://", "").replace("http://", "")
    if len(text) > 62:
        text = text[:59] + "…"
    return text


def write_reports(report: dict, outdir: str, stem: str | None = None) -> list[str]:
    """Write report.json, report.md and report.html into *outdir*."""
    from pathlib import Path

    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    name = stem or report["project"]["name"]
    paths = []
    for suffix, content in (
        (".json", to_json(report)),
        (".md", render_markdown(report)),
        (".html", render_html(report)),
    ):
        path = out / f"{name}{suffix}"
        path.write_text(content, encoding="utf-8")
        paths.append(str(path))
    return paths
