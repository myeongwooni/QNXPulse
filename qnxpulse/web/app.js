/* QNXPulse dashboard — vanilla JS, no dependencies. */
'use strict';

const SEVERITY_COLORS = {
  critical: '#ff4d6d', high: '#ff8f4d', medium: '#ffd166', low: '#7cc7ff', info: '#9aa7b8',
};
const SEVERITY_LABELS = {
  critical: 'CRIT', high: 'HIGH', medium: 'MED', low: 'LOW', info: 'INFO',
};
const CATEGORY_LABELS = {
  portability: 'Linux → QNX portability',
  realtime: 'Real-time behaviour',
  security: 'Security & privilege',
  build: 'Build system & toolchain',
  observability: 'Observability',
};

const state = {
  projects: window.PROJECTS || [],
  report: null,
  rules: null,
  build: null,
  artifact: 'buildfile',
  filters: { severity: '', category: '', text: '' },
  ruleFilter: { category: '', text: '' },
  demoTimer: null,
};

/* ------------------------------------------------------------------ utils */
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

async function api(path) {
  const response = await fetch(path, { headers: { Accept: 'application/json' } });
  const payload = await response.json().catch(() => ({ ok: false, message: 'invalid JSON' }));
  if (!payload.ok) throw new Error(payload.message || 'request failed');
  return payload;
}

function badge(severity) {
  const color = SEVERITY_COLORS[severity] || '#888';
  return `<span class="badge" style="background:${color}22;color:${color};border-color:${color}55">`
    + `${SEVERITY_LABELS[severity] || severity.toUpperCase()}</span>`;
}

function gauge(score, size = 200) {
  const radius = 74;
  const circumference = Math.PI * radius;
  const filled = circumference * (Math.max(0, Math.min(100, score)) / 100);
  const color = score >= 80 ? '#3ddc97' : score >= 55 ? '#ffd166' : '#ff6b6b';
  return `<svg viewBox="0 0 200 120" width="${size}" role="img" aria-label="readiness ${score} out of 100">
    <path d="M 22 104 A 78 78 0 0 1 178 104" fill="none" stroke="#20303f" stroke-width="15" stroke-linecap="round"/>
    <path d="M 22 104 A 78 78 0 0 1 178 104" fill="none" stroke="${color}" stroke-width="15"
      stroke-linecap="round" stroke-dasharray="${filled.toFixed(1)} ${circumference.toFixed(1)}"/>
    <text x="100" y="90" text-anchor="middle" font-size="42" font-weight="700" fill="#e9f1f8">${score}</text>
    <text x="100" y="110" text-anchor="middle" font-size="11" fill="#8ea3b8">out of 100</text>
  </svg>`;
}

/* minimal markdown → html (headings, fences, lists, tables, quotes, inline) */
function markdown(text) {
  const raw = String(text || '').split('\n');
  const lines = [];
  // merge consecutive blockquote lines into one quote
  for (const line of raw) {
    const previous = lines[lines.length - 1];
    if (/^>\s?/.test(line) && previous !== undefined && /^>\s?/.test(previous)) {
      lines[lines.length - 1] = previous.replace(/\s*$/, ' ') + line.replace(/^>\s?/, '');
    } else {
      lines.push(line);
    }
  }
  const out = [];
  let inFence = false, fenceLang = '', code = [], listType = null, tableRows = [], para = [];

  const closeList = () => { if (listType) { out.push(`</${listType}>`); listType = null; } };
  const closePara = () => { if (para.length) { out.push(`<p>${inline(para.join(' '))}</p>`); para = []; } };
  const closeTable = () => {
    if (tableRows.length) {
      const head = tableRows[0];
      const body = tableRows.slice(2);
      out.push('<table><thead><tr>' + head.map((c) => `<th>${inline(c)}</th>`).join('') + '</tr></thead><tbody>'
        + body.map((row) => '<tr>' + row.map((c) => `<td>${inline(c)}</td>`).join('') + '</tr>').join('')
        + '</tbody></table>');
      tableRows = [];
    }
  };

  function inline(value) {
    let text2 = esc(value);
    text2 = text2.replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`);
    text2 = text2.replace(/\*\*([\s\S]+?)\*\*/g, '<strong>$1</strong>');
    text2 = text2.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    text2 = text2.replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');
    return text2;
  }

  for (const line of lines) {
    if (line.trim().startsWith('```')) {
      if (inFence) { out.push(`<pre><code>${esc(code.join('\n'))}</code></pre>`); code = []; inFence = false; }
      else { closePara(); closeList(); closeTable(); inFence = true; fenceLang = line.trim().slice(3); }
      continue;
    }
    if (inFence) { code.push(line); continue; }
    if (/^\s*\|.*\|\s*$/.test(line)) { closePara(); closeList(); tableRows.push(line.trim().slice(1, -1).split('|').map((c) => c.trim())); continue; }
    closeTable();
    if (!line.trim()) { closePara(); closeList(); continue; }
    let match;
    if ((match = line.match(/^(#{1,4})\s+(.*)$/))) {
      closePara(); closeList();
      const level = match[1].length;
      out.push(`<h${level}>${inline(match[2])}</h${level}>`);
    } else if (/^\s*[-*]\s+\[[ x]\]\s+/.test(line)) {
      if (listType !== 'ul') { closePara(); closeList(); out.push('<ul>'); listType = 'ul'; }
      const done = /\[x\]/.test(line);
      out.push(`<li>${done ? '☑' : '☐'} ${inline(line.replace(/^\s*[-*]\s+\[[ x]\]\s+/, ''))}</li>`);
    } else if ((match = line.match(/^\s*[-*]\s+(.*)$/))) {
      if (listType !== 'ul') { closeList(); out.push('<ul>'); listType = 'ul'; }
      out.push(`<li>${inline(match[1])}</li>`);
    } else if ((match = line.match(/^\s*\d+\.\s+(.*)$/))) {
      if (listType !== 'ol') { closeList(); out.push('<ol>'); listType = 'ol'; }
      out.push(`<li>${inline(match[1])}</li>`);
    } else if ((match = line.match(/^>\s?(.*)$/))) {
      closePara(); closeList(); out.push(`<blockquote>${inline(match[1])}</blockquote>`);
    } else if (/^\s*---+\s*$/.test(line)) {
      closePara(); closeList(); out.push('<hr>');
    } else {
      closeList(); para.push(line.trim());
    }
  }
  if (inFence) out.push(`<pre><code>${esc(code.join('\n'))}</code></pre>`);
  closePara(); closeList(); closeTable();
  return out.join('\n');
}

/* ------------------------------------------------------------------ tabs */
function showTab(name) {
  $$('#tabs button').forEach((b) => b.classList.toggle('active', b.dataset.tab === name));
  $$('.tab').forEach((s) => { s.hidden = s.id !== `tab-${name}`; });
  if (name === 'codelab') loadCodelab();
  if (name === 'rules') loadRules();
}

/* ------------------------------------------------------------------ scan */
async function scanProject(projectId, { silent = false } = {}) {
  const body = $('#tab-overview');
  if (!silent) body.classList.add('loading');
  try {
    const payload = await api(`/api/scan?project=${encodeURIComponent(projectId)}`);
    state.report = payload.report;
    renderReport(payload.report);
  } catch (error) {
    $('#projectMeta').textContent = `Scan failed: ${error.message}`;
  } finally {
    body.classList.remove('loading');
  }
}

function renderReport(report) {
  const { score, project, summary, signals } = report;
  $('#gauge').innerHTML = gauge(score.total);
  $('#grade').innerHTML = `grade <b>${esc(score.grade)}</b> — ${esc(score.label)}`;
  $('#projectTitle').textContent = project.name;
  $('#projectMeta').textContent = `${report.target} · ${project.files_scanned} files · `
    + `${project.lines_scanned} lines · ${(report.files || []).filter((f) => f.findings).length} files with findings`;
  $('#severityRow').innerHTML = ['critical', 'high', 'medium', 'low']
    .map((level) => `<span style="color:${SEVERITY_COLORS[level]}">${summary[level] || 0} ${level}</span>`)
    .join('');

  const kinds = Object.entries(project.languages || {});
  $('#statRow').innerHTML = [
    `<div><b>${report.findings.length}</b>findings</div>`,
    `<div><b>${score.bonus}</b>evidence bonus</div>`,
    `<div><b>${project.has_buildfile ? 'yes' : 'no'}</b>IFS buildfile</div>`,
    `<div><b>${project.has_secpol ? 'yes' : 'no'}</b>security policy</div>`,
    `<div><b>${kinds.length}</b>languages</div>`,
  ].join('');

  $('#categoryBars').innerHTML = Object.entries(CATEGORY_LABELS).map(([key, label]) => {
    const value = score.by_category[key] ?? 100;
    return `<div class="bar"><span>${esc(label)}</span>
      <span class="track"><span class="fill" style="width:${value}%"></span></span>
      <span class="val">${value}</span></div>`;
  }).join('');

  $('#signals').innerHTML = signals.length
    ? signals.map((s) => `<li><span>${esc(s.label)}</span><span class="dim">${s.hits} hit(s)</span></li>`).join('')
    : '<li class="dim">No QNX-specific API detected yet.</li>';

  $('#topFindings').innerHTML = report.findings.slice(0, 5).map(findingCard).join('')
    || '<p class="dim">No findings — already QNX 8.0 clean.</p>';
  renderFindings();
  $('#envNote').textContent = report.project.root || '';
}

function findingCard(finding) {
  const location = finding.file
    ? `<span class="loc"><code>${esc(finding.file)}:${finding.line}</code></span>`
    : '<span class="loc dim">project</span>';
  const snippet = finding.snippet
    ? `<pre class="code"><code>${esc(finding.snippet)}</code></pre>` : '';
  const fix = finding.fix
    ? `<div class="qnx"><div class="fix-label">QNX 8.0 pattern</div><pre class="code"><code>${esc(finding.fix)}</code></pre></div>` : '';
  const docs = (finding.docs || []).map((url) =>
    `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(url.replace(/^https?:\/\//, ''))}</a>`).join('');
  return `<details class="finding">
    <summary>${badge(finding.severity)}<span class="rule">${esc(finding.rule)}</span>
      <span class="title">${esc(finding.title)}</span>${location}</summary>
    <div class="body">
      <p>${esc(finding.message)}</p>
      ${snippet}
      <div class="qnx"><div class="fix-label">In QNX 8.0</div><p>${esc(finding.qnx)}</p></div>
      ${fix}
      <div class="docs">${docs}</div>
    </div>
  </details>`;
}

/* --------------------------------------------------------------- findings */
function renderFindings() {
  if (!state.report) return;
  const { severity, category, text } = state.filters;
  const needle = text.trim().toLowerCase();
  const items = state.report.findings.filter((f) => {
    if (severity && f.severity !== severity) return false;
    if (category && f.category !== category) return false;
    if (needle) {
      const haystack = `${f.rule} ${f.title} ${f.file} ${f.message}`.toLowerCase();
      if (!haystack.includes(needle)) return false;
    }
    return true;
  });
  $('#findingsList').innerHTML = items.map(findingCard).join('');
  $('#findingsEmpty').hidden = items.length > 0;

  const severities = ['critical', 'high', 'medium', 'low', 'info'];
  $('#severityChips').innerHTML = severities.map((level) => {
    const count = state.report.summary[level] || 0;
    return `<button class="chip ${severity === level ? 'on' : ''}" data-severity="${level}">
      ${level} ${count}</button>`;
  }).join('') + `<button class="chip ${severity ? '' : 'on'}" data-severity="">all severities</button>`;

  $('#categoryChips').innerHTML = Object.entries(CATEGORY_LABELS).map(([key, label]) => {
    const count = state.report.by_category[key] || 0;
    return `<button class="chip ${category === key ? 'on' : ''}" data-category="${key}">${esc(label.split(' ')[0].toLowerCase())} ${count}</button>`;
  }).join('') + `<button class="chip ${category ? '' : 'on'}" data-category="">all categories</button>`;
}

/* ------------------------------------------------------------------ build */
async function generateBuildfile() {
  const project = $('#project').value;
  const params = new URLSearchParams({
    project,
    arch: $('#arch').value,
    profile: $('#profile').value,
    secpol: $('#secpol').checked ? '1' : '0',
    instrument: $('#instrument').checked ? '1' : '0',
  });
  $('#generate').textContent = 'Generating…';
  try {
    const payload = await api(`/api/buildfile?${params}`);
    state.build = payload;
    renderArtifacts();
  } catch (error) {
    $('#buildMeta').textContent = `Failed: ${error.message}`;
  } finally {
    $('#generate').textContent = 'Generate';
  }
}

function renderArtifacts() {
  const build = state.build;
  if (!build) return;
  $('#buildMeta').textContent = `${build.spec.name} · ${build.spec.arch} · profile ${build.spec.profile} · `
    + `startup ${build.spec.startup} · ${build.spec.services.length} service(s)`;
  $('#artifactCard').hidden = false;
  const content = build.files[state.artifact] || '// not generated for this configuration';
  $('#artifactBody').innerHTML = `<code>${esc(content)}</code>`;
  $$('#artifactTabs button').forEach((b) => b.classList.toggle('active', b.dataset.artifact === state.artifact));

  const buildfile = build.validation.buildfile;
  $('#validationCols').hidden = false;
  $('#valBuildfile').innerHTML = renderIssues(buildfile);
  const others = [build.validation.toolchain, build.validation.secpol].filter(Boolean);
  $('#valOther').innerHTML = others.map((item) =>
    `<div class="dim" style="margin-bottom:6px">${esc(item.path)}</div>${renderIssues(item)}`).join('');
}

function renderIssues(result) {
  if (!result) return '<p class="dim">not checked</p>';
  const rows = result.issues.map((issue) => `<tr class="${esc(issue.level)}">
      <td style="width:70px">${esc(issue.level)}</td>
      <td style="width:44px" class="dim">${issue.line || ''}</td>
      <td><code>${esc(issue.code)}</code> ${esc(issue.message)}</td></tr>`).join('');
  const status = result.ok ? '<span style="color:var(--accent)">PASS</span>'
    : '<span style="color:var(--crit)">FAIL</span>';
  return `<p class="dim">${status} · ${result.counts.error} error(s), ${result.counts.warning} warning(s)</p>
    <table class="md">${rows || '<tr><td class="dim">no issues</td></tr>'}</table>`;
}

/* --------------------------------------------------------------- compare */
async function runCompare() {
  const before = $('#compareBefore').value;
  const after = $('#compareAfter').value;
  try {
    const [compare, beforeReport] = await Promise.all([
      api(`/api/compare?before=${encodeURIComponent(before)}&after=${encodeURIComponent(after)}`),
      api(`/api/scan?project=${encodeURIComponent(before)}`),
    ]);
    renderCompare(compare, beforeReport.report);
  } catch (error) {
    $('#compareDetail').innerHTML = `<p class="dim">Failed: ${esc(error.message)}</p>`;
  }
}

function renderCompare(compare, beforeReport) {
  const side = (data, title, sign) => {
    const score = data.score.total;
    return `<div class="side">
      <h4>${esc(title)}</h4>
      <div class="num ${sign > 0 ? 'up' : sign < 0 ? 'down' : ''}">${score}</div>
      <div class="dim">grade ${esc(data.score.grade)} · ${data.findings} finding(s)</div>
      <div class="dim" style="margin-top:6px">critical ${data.summary.critical || 0} · high ${data.summary.high || 0}</div>
    </div>`;
  };
  $('#compareDetail').innerHTML = `<div class="compare">
      ${side(compare.before, 'Before — ' + compare.before.id, 0)}
      ${side(compare.after, 'After — ' + compare.after.id, compare.delta)}
    </div>
    <p class="dim" style="margin-top:12px">Δ <b style="color:var(--accent)">+${compare.delta}</b> points ·
      ${compare.rules_fixed.length} rule(s) fully resolved</p>
    <div class="fixed-list">${compare.rules_fixed.map((r) => `<div><code>${esc(r)}</code></div>`).join('')}</div>`;

  $('#compareCard').hidden = false;
  $('#compareDelta').textContent = `Δ +${compare.delta} points · ${compare.rules_fixed.length} rule(s) resolved`;

  const plan = portingPlan(beforeReport);
  $('#planBody').classList.remove('md', 'dim');
  $('#planBody').innerHTML = markdown(plan);
}

function portingPlan(report) {
  const groups = {};
  report.findings.forEach((f) => { (groups[f.category] = groups[f.category] || []).push(f); });
  const lines = [`# Porting plan — ${report.project.name}`, '',
    `Readiness **${report.score.total}/100** (grade ${report.score.grade}). Work through the phases in order.`, ''];
  const order = [['portability', '1. Make it compile'], ['build', '2. Make it build for qcc'],
    ['realtime', '3. Make it deterministic'], ['security', '4. Make it least-privilege'],
    ['observability', '5. Make it observable']];
  order.forEach(([category, title]) => {
    const items = groups[category];
    if (!items) return;
    lines.push(`## ${title}`, '');
    const byRule = {};
    items.forEach((f) => { (byRule[f.rule] = byRule[f.rule] || []).push(f); });
    Object.entries(byRule).forEach(([rule, list]) => {
      const first = list[0];
      const where = list.slice(0, 3).map((f) => `\`${f.file}:${f.line}\``).join(', ');
      lines.push(`- [ ] **${rule} ${first.title}** — ${list.length} site(s): ${where}`);
    });
    lines.push('');
  });
  lines.push('## Then', '', '```sh', 'python3 -m qnxpulse buildfile . --arch aarch64le --profile qemu-aarch64',
    'python3 -m qnxpulse validate .', '```');
  return lines.join('\n');
}

/* ----------------------------------------------------------------- rules */
async function loadRules() {
  if (!state.rules) {
    const payload = await api('/api/rules');
    state.rules = payload.rules;
  }
  renderRules();
}

function renderRules() {
  const { category, text } = state.ruleFilter;
  const needle = text.trim().toLowerCase();
  const rules = state.rules.filter((rule) => {
    if (category && rule.category !== category) return false;
    if (!needle) return true;
    return `${rule.id} ${rule.title} ${rule.message}`.toLowerCase().includes(needle);
  });
  $('#rulesList').innerHTML = rules.map((rule) => `<details class="finding compact">
      <summary>${badge(rule.severity)}<span class="rule">${esc(rule.id)}</span>
        <span class="title">${esc(rule.title)}</span>
        <span class="loc dim">${esc(rule.category_label)}</span></summary>
      <div class="body">
        <p>${esc(rule.message)}</p>
        <div class="qnx"><div class="fix-label">In QNX 8.0</div><p>${esc(rule.qnx)}</p></div>
        ${rule.fix ? `<pre class="code"><code>${esc(rule.fix)}</code></pre>` : ''}
        <div class="docs">${(rule.docs || []).map((u) => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(u.replace(/^https?:\/\//, ''))}</a>`).join('')}</div>
      </div></details>`).join('');
  const categories = [['', 'all'], ...Object.entries(CATEGORY_LABELS)];
  $('#ruleChips').innerHTML = categories.map(([key, label]) =>
    `<button class="chip ${category === key ? 'on' : ''}" data-rule-category="${key}">${esc(label)}</button>`).join('');
}

/* --------------------------------------------------------------- codelab */
async function loadCodelab() {
  if ($('#codelabBody').dataset.loaded) return;
  try {
    const payload = await api('/api/codelab');
    $('#codelabBody').innerHTML = markdown(payload.markdown);
    $('#codelabBody').dataset.loaded = '1';
  } catch (error) {
    $('#codelabBody').innerHTML = `<p class="dim">Codelab unavailable: ${esc(error.message)}</p>`;
  }
}

/* -------------------------------------------------------------------- ui */
function fillProjectSelects() {
  const options = state.projects.map((p) =>
    `<option value="${esc(p.id)}">${esc(p.label)}${p.id === '.' ? ' (this repo)' : ''}</option>`).join('');
  ['#project', '#compareBefore', '#compareAfter'].forEach((selector) => { $(selector).innerHTML = options; });
  const legacy = state.projects.find((p) => p.id.includes('legacy-linux-daemon') && !p.id.includes('-qnx'));
  const ported = state.projects.find((p) => p.id.includes('legacy-linux-daemon-qnx'));
  if (legacy) { $('#project').value = legacy.id; $('#compareBefore').value = legacy.id; }
  if (ported) { $('#compareAfter').value = ported.id; }
}

function bind() {
  $('#tabs').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-tab]');
    if (button) showTab(button.dataset.tab);
  });
  document.body.addEventListener('click', (event) => {
    const goto = event.target.closest('[data-goto]');
    if (goto) showTab(goto.dataset.goto);
    const sev = event.target.closest('#severityChips [data-severity]');
    if (sev) { state.filters.severity = sev.dataset.severity; renderFindings(); }
    const cat = event.target.closest('#categoryChips [data-category]');
    if (cat) { state.filters.category = cat.dataset.category; renderFindings(); }
    const ruleCat = event.target.closest('#ruleChips [data-rule-category]');
    if (ruleCat) { state.ruleFilter.category = ruleCat.dataset.ruleCategory; renderRules(); }
    const artifact = event.target.closest('#artifactTabs [data-artifact]');
    if (artifact) { state.artifact = artifact.dataset.artifact; renderArtifacts(); }
  });
  $('#search').addEventListener('input', (event) => { state.filters.text = event.target.value; renderFindings(); });
  $('#ruleSearch').addEventListener('input', (event) => { state.ruleFilter.text = event.target.value; renderRules(); });
  $('#project').addEventListener('change', () => scanProject($('#project').value));
  $('#rescan').addEventListener('click', () => scanProject($('#project').value));
  $('#actionScan').addEventListener('click', () => scanProject($('#project').value));
  $('#actionBuild').addEventListener('click', () => { showTab('build'); generateBuildfile(); });
  $('#actionCompare').addEventListener('click', () => { showTab('migrate'); runCompare(); });
  $('#actionReport').addEventListener('click', () => {
    window.open(`/api/report?project=${encodeURIComponent($('#project').value)}`, '_blank');
  });
  $('#generate').addEventListener('click', generateBuildfile);
  $('#runCompare').addEventListener('click', runCompare);
  $('#copyArtifact').addEventListener('click', async () => {
    const text = state.build?.files?.[state.artifact] || '';
    try { await navigator.clipboard.writeText(text); $('#copyArtifact').textContent = 'Copied'; }
    catch { $('#copyArtifact').textContent = 'Copy failed'; }
    setTimeout(() => { $('#copyArtifact').textContent = 'Copy'; }, 1400);
  });
  $('#downloadArtifact').addEventListener('click', () => {
    const names = { buildfile: 'image.build', secpol: 'security.pol', toolchain: 'qnx800-toolchain.cmake', script: 'build-image.sh' };
    const text = state.build?.files?.[state.artifact] || '';
    const blob = new Blob([text], { type: 'text/plain' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = names[state.artifact] || 'artifact.txt';
    link.click();
    URL.revokeObjectURL(link.href);
  });
  $('#arch').addEventListener('change', () => {
    const arch = $('#arch').value;
    const map = { aarch64le: 'qemu-aarch64', x86_64: 'qemu-x86_64' };
    $('#profile').value = map[arch];
  });
}

async function init() {
  fillProjectSelects();
  bind();
  await scanProject($('#project').value, { silent: true });
  if (window.DEMO) {
    // demo mode: prepare both the generated artefacts and the before/after
    // comparison, then land on the screen that tells the whole story.
    await generateBuildfile();
    await runCompare();
    showTab('migrate');
  }
}

document.addEventListener('DOMContentLoaded', init);
