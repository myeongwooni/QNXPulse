# QNXPulse

**A host-side workbench that takes Linux C/C++ and tells you exactly what stops
it from running on QNX 8.0 — then generates the QNX artefacts you need: an
`mkifs` IFS buildfile, a security policy, and a `qcc` CMake toolchain.**

```
  legacy-linux-daemon  ·  6 files, 420 lines
  QNX 8.0 readiness  31/100  grade F (Linux-only, port required)
  penalty 225.1  ·  evidence bonus 2  ·  critical 10, high 18, medium 12
```

Porting to a real-time operating system is not a compiler problem. The code
compiles; what breaks is everything around it: four readiness descriptors that
QNX does not have, a 1 kHz loop that allocates, a mutex that lets a low-priority
thread delay a high-priority one, an image that has to be described in a
buildfile language, and a security policy that decides which process may talk to
which. QNXPulse finds all of that in one scan, scores it, and writes the QNX
side.

* **43 rules**, each written from a QNX SDP 8.0 documentation page
  ([the source table](docs/QNX-REFERENCE.md))
* **0 dependencies** — Python 3.9+ standard library only, `python3 -m qnxpulse`
  from a checkout on Windows, macOS or Linux
* **4 outputs** — JSON, Markdown, self-contained HTML, and a live dashboard
* **QNX artefacts, not advice** — buildfile + security policy + toolchain +
  build script, validated before you spend a boot cycle

---

## Quickstart

```sh
git clone https://github.com/myeongwooni/QNXPulse.git && cd QNXPulse

python3 -m qnxpulse scan examples/legacy-linux-daemon
python3 -m qnxpulse scan examples/legacy-linux-daemon-qnx
python3 -m qnxpulse buildfile examples/legacy-linux-daemon-qnx --out qnx --name acq-daemon
python3 -m qnxpulse validate qnx
python3 -m qnxpulse serve            # dashboard at http://127.0.0.1:8787
```

| Command | What it does |
| --- | --- |
| `scan <dir>` | Static analysis → readiness score, findings, `report.json/.md/.html` |
| `buildfile <dir>` | Generates IFS buildfile, security policy, `qnx800-toolchain.cmake`, `build-image.sh` |
| `validate <path>` | Checks buildfiles, policies and toolchains — including cross-file type checks |
| `migrate <dir>` | Annotated copy of the tree (comments only) + an ordered porting plan |
| `serve` | Local dashboard: scan, compare, generate, validate, codelab |
| `demo` | Runs all of the above over the bundled examples |
| `rules` | Lists the rule database |
| `doctor` | Reports whether this host can build QNX images |

Exit codes are CI-friendly: `qnxpulse scan . --fail-under 80` fails the build
when the readiness score drops.

A `.qnxpulseignore` file at the project root takes one glob per line (`#`
comments allowed) when a tree contains files you deliberately keep out of the
scan — this repository uses it to keep the intentionally unportable Linux
example out of its own score.

---

## The score

```
score = round(100 * 90 / (penalty + 90) + evidence_bonus)   clamped to 0..100
```

* **penalty** — every finding contributes its severity weight (critical 18, high
  10, medium 5, low 2) with diminishing returns for repeats of the same rule.
* **evidence_bonus** — up to +10 for QNX-specific constructs already present
  (`ChannelCreate`, `MsgReceive`, `resmgr_attach`, `slog2_*`, `ionotify`,
  `procmgr_ability`, `PTHREAD_PRIO_INHERIT`, `TimerTimeout`, `ThreadCtl`,
  `CLOCK_MONOTONIC`, `sys/neutrino.h`).
* The rational form keeps the score monotone and bounded, so a project at 30 that
  fixes half its blockers lands at 70 instead of jumping from 0 to 100.

Grades: **A** ≥ 90 (QNX 8.0 ready) · **B** ≥ 80 · **C** ≥ 70 · **D** ≥ 55 ·
**F** below 55.

---

## What it looks for

| Category | Rules | Examples of what fails on QNX 8.0 |
| --- | ---: | --- |
| Linux → QNX portability | 21 | `epoll_*`, `inotify_*` (moved to `libfsnotify.so`), `eventfd`, `signalfd`, `timerfd`, `prctl`, `clone`/`fork`, `io_uring`, `/proc`+`/sys` paths, glibc-only helpers, `itoa` (removed), io-pkt/`devnp-*` (discontinued) |
| Real-time behaviour | 10 | `malloc`/`free` in the loop, mutex without `PTHREAD_PRIO_INHERIT`, relative sleep, default scheduling policy, `printf` logging, wall-clock intervals, busy-wait, unbounded blocking I/O, non-async-signal-safe handlers |
| Security & privilege | 3 | running as root, raw `mmap_device_memory` without a `mem_phys` ability, `getenv`-driven privileged decisions |
| Build system & toolchain | 8 | `-pthread`, `-lrt`/`-lpthread`/`-ldl`, C++11/14 (discontinued), missing `_QNX_SOURCE`, host compiler, missing `CMAKE_SYSTEM_NAME QNX`, Linux pkg-config/rpath |
| Observability | 2 | `syslog` instead of slog2, no `TraceEvent` hook for the instrumented kernel |

Plus five project-level checks that a single file cannot answer (no buildfile,
resource manager without a policy, threads without `PROCMGR_AID_PRIORITY`, no
QNX toolchain, legacy networking left over).

Every finding carries: the `file:line` and enclosing function, the code snippet,
**why** it breaks, **what QNX 8.0 uses instead**, a code pattern you can paste,
and the documentation URL the rule was written from.

### How the analysis works

1. **Line-stable comment stripping.** Two views of each file — comments blanked
   (string literals kept) and comments *and* literals blanked — share offsets, so
   a finding's line/column always match the file you open.
2. **Brace-matched function map.** A finding knows its enclosing function and
   whether it sits in a loop, because "`malloc` in `main()`" and "`malloc` in the
   1 kHz acquisition loop" are not the same finding.
3. **File-kind awareness.** `#` is a comment in a buildfile or a `.pol`, not in
   C — so a comment that *mentions* io-pkt is not reported as io-pkt usage.
4. **Cross-file checks.** The validator compares the types your startup script
   starts (`on -T sensor_t`) with the types your policy declares.

---

## Generated artefacts

`qnxpulse buildfile` infers the executables from `CMakeLists.txt`/`Makefile`
and writes:

```
qnx/images/acq_daemon.build          mkifs IFS: startup + procnto, secpolpush,
                                     slogger2, io-sock, services as types, libs
qnx/secpol/acq_daemon.pol            type per service, allow_attach, channel
                                     connect, ability blocks
qnx/cmake/qnx800-toolchain.cmake     qcc/q++ with -V gcc_ntoaarch64le, C++17,
                                     _QNX_SOURCE, CMAKE_FIND_ROOT_PATH
qnx/scripts/build-image.sh           secpolcompile + mkifs in one step
```

The buildfile uses documented `mkifs` attributes only, keeps library entries
version-free (`libc.so` + `+autolink` resolves the SONAME), and marks the
BSP-owned startup program so nobody ships a silently wrong `startup-*`:

```text
[virtual=aarch64le,raw] startup-qemu-aarch64
[virtual=aarch64le,elf] procnto-smp

[+script] startup-script = {
    secpolpush
    on -T slogger2_t -U 20:20 slogger2
    on -T io_sock_t -u 21:21 io-sock -m phy -m socket
    waitfor /dev/socket
    on -T acq_daemon_t -u 30:30 /proc/boot/acq-daemon
    waitfor /dev/acq-daemon
    [+session] ksh -l &
}
```

`qnxpulse validate` then checks what `mkifs` cannot: unknown/ill-typed
attributes, unbalanced inline scripts, `secpolpush` without `secpol.bin`,
services started without a type, types used but never declared, `allow_attach`
paths that are not absolute, QNX 8.0 discontinuations, and the toolchain
mistakes (`-lrt`, C++11, missing `_QNX_SOURCE`, no `-V` target).

---

## Dashboard

```sh
python3 -m qnxpulse serve --port 8787
# http://127.0.0.1:8787/          normal mode
# http://127.0.0.1:8787/?demo=1   demo mode: scans, generates, compares
```

| Overview | Build pipeline |
| --- | --- |
| ![overview](docs/screenshot-overview.png) | ![build](docs/screenshot-build.png) |

| Migration (31 → 100) | Static HTML report |
| --- | --- |
| ![compare](docs/screenshot-compare.png) | ![report](docs/report-screenshot.png) |

The dashboard is the same engine behind a small JSON API: project selector,
severity/category filters, expandable findings with QNX patterns, one-click
artefact generation with inline validation, a before/after comparison that shows
the +69 point port, and the codelab rendered in place. No framework, no CDN, no
build step — it works offline.

---

## Examples in this repository

| Project | Readiness | What it is |
| --- | ---: | --- |
| [`examples/sensor-fusion-node`](examples/sensor-fusion-node) | **100** | 1 kHz IMU fusion node for QNX 8.0: channel + pulses, absolute deadlines, lock-free ring, resource manager at `/dev/sensor/fusion`, security policy, instrumented kernel |
| [`examples/legacy-linux-daemon`](examples/legacy-linux-daemon) | **31** | The same service written the Linux way: epoll, timerfd, signalfd, eventfd, inotify, systemd, `printf`, `malloc` per tick |
| [`examples/legacy-linux-daemon-qnx`](examples/legacy-linux-daemon-qnx) | **100** | The Linux daemon after the port, with the mapping table in its README |

Both QNX projects are real build inputs: `CMakeLists.txt` + `qnx800-toolchain.cmake`
+ `.build` + `.pol`, documented with the QNX version (SDP 8.0), the target
(QEMU aarch64 / Raspberry Pi 5) and the toolchain (`qcc -V gcc_ntoaarch64le`).

---

## QNX 8.0 evidence in this repository

The hackathon asks for a demonstrable QNX connection. This repository contains:

* **QNX-only source** — `sys/neutrino.h` channels, `MsgSend`/`MsgReceive`,
  `TimerTimeout`, `ionotify`, `resmgr_attach`, `dispatch_*`, `procmgr_ability`,
  `ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET)`, `PTHREAD_PRIO_INHERIT`, `slog2`.
* **QNX build artefacts** — `mkifs` IFS buildfiles, `secpolcompile` policies,
  `qcc` CMake toolchain files (`-V gcc_ntoaarch64le`, `_QNX_SOURCE`).
* **QNX 8.0 knowledge encoded as data** — 43 rules that cite the exact SDP 8.0
  page they came from, including the changes that break Linux code: `inotify_*`
  moved to `libfsnotify.so`, `itoa`/`_smalloc` removed, C++11/14 discontinued,
  io-pkt/`devnp-*`/Qnet discontinued, `procnto -P` priority boundary, `secpol.bin`
  at `/proc/boot`, `secpolcompile`/`secpolpush`, `mkqnximage --type=qemu`.
* **Output that is only useful for QNX** — the buildfile, the policy and the
  toolchain file are inputs to `mkifs`/`secpolcompile`/`qcc` and nothing else.

---

## Requirements

* Python 3.9+ (developed and tested on 3.12). No third-party packages.
* To build the generated image: QNX SDP 8.0 — free for non-commercial use via
  [QNX Everywhere](https://qnx.software/en/developers/get-started/qnx-everywhere).
* To run it: QEMU (`mkqnximage --type=qemu --arch=aarch64le`) or a Raspberry Pi 5.

`python3 -m qnxpulse doctor` tells you which of those your host has.

---

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The suite covers the analyser (comment/string handling, function context, rule
matching, scoring monotonicity, determinism), the generators (buildfile,
policy, toolchain, naming, determinism), the validators (positive and negative
cases, cross-file checks), all three report formats, the HTTP API (including
path-traversal and read-only checks) and the CLI end to end.

---

## Documentation

| Document | Contents |
| --- | --- |
| [codelab/README.md](codelab/README.md) | Step-by-step tutorial: port a Linux sensor node to QNX 8.0 and build the image |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Pipeline, modules, data model, scoring, extension guide |
| [docs/QNX-REFERENCE.md](docs/QNX-REFERENCE.md) | Every QNX 8.0 fact used, with its documentation URL |
| [docs/SUBMISSION.md](docs/SUBMISSION.md) | Hackathon submission details, judging-criteria mapping, reproduction steps |

## License

MIT — see [LICENSE](LICENSE).

QNX, QNX OS and QNX SDP are trademarks of BlackBerry Limited. This project is an
independent developer tool and is not affiliated with or endorsed by BlackBerry
or QNX.
