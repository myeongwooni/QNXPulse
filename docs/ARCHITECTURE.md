# Architecture

QNXPulse is a host-side workbench with four stages that share one data model:

```
                 ┌──────────────────────────────────────────────┐
  project ──────▶│ 1. ANALYSE                                   │
  (C/C++,        │    walk → classify → comment-strip → rules   │
   CMake,        │    → function map → findings                 │
   Make, .build, │                                              │
   .pol)         │ 2. SCORE    findings → 0..100 + grades       │
                 │ 3. GENERATE ImageSpec → buildfile/policy/    │
                 │             toolchain/build script           │
                 │ 4. VALIDATE buildfile/policy/toolchain +     │
                 │             cross-file checks                │
                 └───────────────┬──────────────────────────────┘
                                 ▼
              JSON · Markdown · HTML · dashboard JSON API
```

The same four stages are reachable from the CLI (`scan`, `buildfile`,
`validate`, `migrate`), from the HTTP API behind the dashboard, and from Python
(`from qnxpulse import scan_project`). Nothing in the analysis path touches the
network, writes to the project, or needs a QNX installation.

## Modules

| Module | Responsibility | Depends on |
| --- | --- | --- |
| `qnxpulse/rules.py` | The rule database (43 rules, 5 categories), QNX evidence signals, documentation URLs | — |
| `qnxpulse/scanner.py` | File walking, source preparation, function map, rule application, project checks, scoring | `rules`, `validate` (for buildfile cross-checks) |
| `qnxpulse/buildfile.py` | `ImageSpec` model and renderers for buildfile, security policy, CMake toolchain, build script | — |
| `qnxpulse/validate.py` | `mkifs` buildfile parser and validator, toolchain validator, policy validator, cross-file type check | — |
| `qnxpulse/report.py` | JSON / Markdown / self-contained HTML rendering | `rules` (labels) |
| `qnxpulse/migrate.py` | Annotated copy of a tree (comments only) and an ordered porting plan | `rules` |
| `qnxpulse/server.py` | `ThreadingHTTPServer` with a JSON API and three static assets | all of the above |
| `qnxpulse/cli.py` | Argument parsing, terminal output, exit codes, `doctor` | all of the above |
| `qnxpulse/web/` | Dashboard: `index.html`, `style.css`, `app.js` (no framework, no CDN) | — |

Dependency direction is one-way: `rules` knows nothing, `scanner` knows `rules`,
the presentation layers know `scanner`. `buildfile` and `validate` are
independent of the scanner so they can be used (and tested) on their own.

## Stage 1 — analyse

### 1.1 Walk and classify

`iter_files` skips VCS and build directories (`SKIP_DIRS`), symlinks and files
over 2 MB. `classify_file` maps a path to one of
`c | cpp | cmake | make | build | secpol | shell | python`. Unknown kinds are
ignored, so a repository's README or test fixtures never affect the score.

### 1.2 Prepare three aligned views

`prepare_source` makes a single pass over the file with a small state machine
and produces:

| View | Comments | String literals | Used for |
| --- | --- | --- | --- |
| `raw` | kept | kept | snippets shown to the user |
| `stripped` | blanked | kept | rule matching (path strings must stay visible) |
| `code` | blanked | interiors blanked | braces, loops, function map |

All three keep the original length and newlines, so an offset maps to the same
line and column in the file the user opens. The state machine also records
string spans, which lets a rule ignore a match that happens to sit *inside* a
string (a rule that deliberately matches a quoted path starts its pattern with
`"`, so its match begins on the quote, outside the span).

### 1.3 Know where the match is

`find_functions` finds definitions with a return-type/name/args pattern and
brace-matches each body (a permissive pattern plus a keyword denylist; broken
files simply produce fewer spans). For every match the scanner records the
enclosing function and a **hot-path** flag:

```
hot = function name matches (thread|task|worker|loop|isr|irq|handler|poll|acq|
                             sample|process|tick|control|timer|publish|dispatch|run)
      OR a while/for appears between the function body start and the match
```

This is a heuristic, and it is documented as one: it deliberately over-approximates
("in a loop" is enough) and never needs to parse templates or macros. Rules that
only matter on a hot path (`hot_path_only`) use it; `malloc` in `main()` is not
the same finding as `malloc` in the acquisition thread.

### 1.4 Apply rules

`_apply_rule` evaluates one rule against one file:

```
path exclusions → file-level exclusions → required context →
signal-handler set → per-pattern matches → string check → comment check →
function scope → hot-path policy → dedupe by line
```

Things worth calling out:

* **Hash comments.** In `.build`, `.pol`, shell and Makefiles, `#` starts a
  comment. A comment that *mentions* `io-pkt` is not io-pkt usage, so matches on
  those lines are skipped (`HASH_COMMENT_KINDS`).
* **Signal-handler scoping.** `QRT209` only fires inside a function actually
  registered with `signal()`/`sigaction()`, not anywhere in a file that happens
  to handle signals.
* **Path exclusions.** Diagnostic tools (`tools/`, `tests/`, `*_probe.c`) are not
  real-time loops, so the hot-path rules do not apply there.
* **One finding per line per rule.** A line with three `epoll_ctl` calls is one
  finding with three occurrences in the score, not three rows in the UI.

### 1.5 Project checks

Five checks need the whole tree: no IFS buildfile, resource manager without a
policy, threads without `PROCMGR_AID_PRIORITY`, CMake without a QNX toolchain,
and leftover io-pkt/Qnet. They read a comment-filtered view of every file so the
same "comment mentions a discontinued stack" problem cannot come back.

### 1.6 Evidence signals

`QNX_SIGNALS` counts QNX-specific constructs already present. They are reported
(so a user can see what the port has achieved) and they add the evidence bonus.

## Stage 2 — score

```
penalty(rule)  = weight(severity) * (1 + 0.3 * (min(occurrences, 4) - 1))
penalty        = Σ penalty(rule)               (rules with lint=True only)
base           = 100 * 90 / (penalty + 90)
bonus          = min(10, 2 * number_of_signal_kinds)
score          = clamp(round(base + bonus), 0, 100)
```

Weights: critical 18, high 10, medium 5, low 2, info 0.

Why this shape:

* **Bounded and monotone.** A rational function never goes negative, never
  saturates at 0 (which would hide progress between two bad projects), and gives
  diminishing returns for repeated offences without ignoring them.
* **Transparent.** The report carries `base`, `penalty`, `bonus`, per-rule points
  and per-category scores, so a user can argue with the number.
* **Comparable.** The bundled examples score 31 (Linux) and 100 (ported), and the
  dashboard's comparison view shows the +69.

Worked example (the bundled Linux daemon):

```
critical ×2 rules (epoll, prctl)        14 + 14 * 1.75 ≈ 38.5
high ×0 rules… (inotify, signalfd, …)   …
penalty 225.1 → base = 100 * 90 / 315.1 ≈ 28.6
bonus +2 (CLOCK_MONOTONIC only)      → 31
```

## Stage 3 — generate

`ImageSpec` is the whole model:

```python
ImageSpec(name, arch, profile, startup, instrumented, with_secpol,
          with_network, with_logger, shell, services[Service], libraries, stage_dir)
Service(binary, path, type_name, uid, gid, args, attach_paths, started)
```

`infer_spec` fills it from the project: image name from the directory (or
`--name`), executables from `add_executable()`/`APPS`, one type per executable,
the first executable started as a service with `/dev/<project>` as its attach
path, other executables included in the image but not started.

Generation decisions and their reasons:

| Decision | Reason |
| --- | --- |
| `secpolpush` first in the startup script | every later `on -T` is then locked into its type |
| `slogger2` before services | `slog2_register()` fails with `ENOENT` if the logger is not up |
| `io-sock -m phy -m socket` + `waitfor /dev/socket` | io-pkt is discontinued in 8.0; io-sock mounts at `/dev/socket` |
| Library entries without version numbers | `+autolink` resolves the SONAME from the host, so the file survives an SDP update |
| `[+optional] ldqnx-64.so.2` | the 64-bit dynamic loader path documented by QNX; optional so a missing entry is a warning, not a build failure |
| Startup program marked as BSP-owned | a wrong `startup-*` is a silent failure; the file says how to check and how to override |
| `procnto-smp` default, `procnto-smp-instr` with `--instrument` | the instrumented kernel costs performance; it is opt-in for SAT traces |
| Toolchain sets `_QNX_SOURCE` and C++17 | a strict `-std=` hides POSIX declarations, and C++11/14 is discontinued in 8.0 |

## Stage 4 — validate

`parse_buildfile` models mkifs' real grammar: attribute lists, sticky attributes
(a line with only `[...]` applies to following entries), `target=host`,
`target={ inline }`, and inline blocks that may contain anything (including
braces in shell, which are tracked by depth).

Issue codes are stable so tests and the dashboard can rely on them:

| Code | Meaning |
| --- | --- |
| `BF001`–`BF003` | structural: unclosed attribute list, unclosed inline file, empty buildfile |
| `BF010`–`BF020` | attribute and entry level: unknown attribute, boolean/value mismatch, duplicate target, unknown kernel, `[virtual=]` problems, bad `perms`, host paths, backslashes |
| `BF021`–`BF022` | no startup program / no kernel |
| `BF030`–`BF035` | startup script: missing script, QNX 8.0 discontinuations, `secpolpush` without `secpol.bin`, unused policy, `LD_LIBRARY_PATH`, untyped `on` |
| `BF036`–`BF037` | cross-file: a type used by `on -T` but not declared; a declared type nobody uses |
| `TC001`–`TC012` | toolchain: system name, compiler, `-V` target, `-pthread`, C++ standard, helper libraries, `_QNX_SOURCE`, `CMAKE_FIND_ROOT_PATH` |
| `SP001`–`SP009` | policy: unbalanced braces, missing `;`, duplicate/reserved types, non-absolute `allow_attach`, unknown ability (info) |

The cross-file check (`BF036`) is the part that saves boot cycles: the startup
script's `on -T sensor_t` and the policy's `type sensor_t;` must agree, and
nothing in `mkifs` or `secpolcompile` compares them for you.

## Dashboard and HTTP API

`server.py` builds a `ProjectRegistry` at start-up from the repository root,
`examples/*` and any `--project` directories. Requests name a project **id**
(`"."`, `"examples/sensor-fusion-node"`), never a path, so the API cannot be
walked outside the registry (`/api/scan?project=../../etc` → 404). The API is
read-only: every non-GET returns 405. Scan results are cached per project for
the life of a server; `?refresh=1` rescans.

| Route | Result |
| --- | --- |
| `GET /` | dashboard (`?demo=1` runs the demo sequence) |
| `GET /api/meta` | version, rule count, project list |
| `GET /api/scan?project=` | full report |
| `GET /api/buildfile?project=&arch=&profile=&secpol=&instrument=&name=` | generated artefacts + validation |
| `GET /api/validate?project=` | validation of every `.build`/`.cmake`/`.pol` in the project |
| `GET /api/compare?before=&after=` | two scores, the delta, resolved rules |
| `GET /api/rules` | rule table |
| `GET /api/codelab` | codelab markdown |
| `GET /api/report?project=` | rendered HTML report |

The UI is ~450 lines of vanilla JavaScript: a tiny Markdown renderer, a gauge
built from an SVG arc, filter chips, and tab routing. It loads no fonts, no
frameworks and no third-party scripts.

## Determinism and tests

* No timestamps in reports unless the caller passes one to `render_buildfile`.
* All dictionaries that reach output are sorted (findings by severity/file/line,
  deductions by points, files by path, projects by name).
* The test suite (see `tests/`) asserts that two scans of the same tree are
  byte-identical, that the same `ImageSpec` renders the same bytes, that every
  rule id is unique and documented, and that the HTTP API behaves (including the
  traversal and read-only cases).

## Extending

**A new rule** — append a `Rule` to the right list in `rules.py`. The scanner
picks it up; `rules` command, dashboard, scoring and report need no change.
Fields: `id`, `title`, `category`, `severity`, `message`, `qnx`, `fix`,
`patterns` (regex), `docs`, optional `extensions`, `hot_path_only`,
`signal_handler_only`, `requires_context`, `excludes`, `exclude_paths`,
`lint`.

**A new image profile** — add an entry to `PROFILES` in `buildfile.py` with
`arch`, `startup` and a note. It appears in `--profile` and in the dashboard
dropdown (add it to `index.html`).

**A new validator** — return the same `{"path", "ok", "counts", "issues"}`
shape from `validate.py` and add a route or CLI case.

## Limitations

* Rule matching is regex-based over comment-stripped text, not a C parser. It
  will miss code generated by macros and may flag a call that is dead code. The
  report always shows the line so the judgement stays with the developer.
* The hot-path heuristic is structural, not data-flow: it cannot tell a 1 kHz
  loop from a 1 Hz one.
* The generators know the generic/QEMU BSP startup names; other boards need
  `--startup`.
* Nothing here compiles C. `validate` checks what a buildfile, a policy and a
  toolchain file can be checked for statically; `mkifs`/`secpolcompile` remain
  the authority.
