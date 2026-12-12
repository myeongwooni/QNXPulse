# Submission notes — QNX Global Hackathon

| | |
| --- | --- |
| Event | QNX Global Hackathon — "The power to shape the world" |
| Deadline | **2026-12-15 14:00 EST = 2026-12-16 04:00 KST** |
| Category | **Developer Tooling & Host Tools** |
| Bonus track | **Best Codelab / Tutorial** (codelab URL field) |
| Project | QNXPulse |
| Repository | `work/qnxpulse` (to be pushed as a new public repo) |
| License | MIT, `LICENSE` at the repository root |

## One-line pitch

> QNXPulse reads a Linux C/C++ tree, scores how far it is from running on QNX
> 8.0, and generates the QNX artefacts the port needs — an `mkifs` IFS
> buildfile, a `secpol` security policy and a `qcc` CMake toolchain — then
> validates them before you spend a boot cycle.

## Devpost description (ready to paste)

**What it does**

QNXPulse is a host-based tool for QNX 8.0 (QNX Everywhere). Point it at a Linux
C/C++ project and it produces a QNX 8.0 readiness score (0–100) with findings
that name the file, line and function, explain why the construct breaks on QNX,
and give the QNX 8.0 replacement with the documentation URL it came from. Then
it generates what a port needs to boot: an `mkifs` IFS buildfile, a security
policy compiled with `secpolcompile`, a CMake toolchain file for `qcc`, and a
build script — and validates all three, including the cross-file check that the
types the startup script uses (`on -T sensor_t`) are the types the policy
declares.

**Why it matters**

Porting to an RTOS is not a compiler problem. The code compiles; what breaks is
everything around it: Linux readiness descriptors that QNX does not have, a
1 kHz loop that allocates, a mutex that lets a low-priority thread delay a
high-priority one, an image described in a buildfile language, and a policy that
decides which process may talk to which. That knowledge lives in a documentation
set, and every engineer rediscovers it per project. QNXPulse encodes it as data:
43 rules and three generators, each traceable to a QNX SDP 8.0 page.

**How it works**

1. Walk and classify the tree (C/C++, CMake, Make, `.build`, `.pol`, shell).
2. Prepare three line-aligned views of every file (raw, comments blanked,
   comments *and* literals blanked) so findings point at the real line and a
   comment that mentions `io-pkt` is not reported as io-pkt usage.
3. Build a brace-matched function map to know which function a call sits in and
   whether it is inside a loop, so "`malloc` in `main()`" and "`malloc` in the
   1 kHz acquisition loop" score differently.
4. Apply 43 rules in five categories, plus five project-level checks.
5. Score: `100 * 90 / (penalty + 90) + evidence_bonus`, bounded and monotone,
   with a per-rule and per-category breakdown.
6. Generate the QNX artefacts from a small `ImageSpec` model.
7. Validate buildfile, policy and toolchain, and cross-check types between them.

**Evidence of QNX use (as the rules ask for it, file by file)**

| Evidence | Where |
| --- | --- |
| QNX-only C source: channels, `MsgSend`/`MsgReceive`, `TimerTimeout`, `ionotify`, `resmgr_attach`, `dispatch_*`, `procmgr_ability`, `ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET)`, `PTHREAD_PRIO_INHERIT`, `slog2` | `examples/sensor-fusion-node/src/*.c`, `examples/legacy-linux-daemon-qnx/src/acq_daemon.c` |
| `mkifs` IFS buildfiles (startup + `procnto-smp-instr`, `secpolpush`, `slogger2`, `io-sock`, typed services) | `examples/*/images/*.build`, `qnxpulse/buildfile.py` |
| `secpolcompile` security policies (types, `allow_attach`, `channel connect`, ability blocks) | `examples/*/secpol/*.pol`, `qnxpulse/buildfile.py` |
| `qcc` toolchain (`-V gcc_ntoaarch64le`, `_QNX_SOURCE`, C++17, `CMAKE_FIND_ROOT_PATH`) | `examples/*/cmake/qnx800-toolchain.cmake` |
| QNX 8.0 API/build knowledge encoded as rules and validators | `qnxpulse/rules.py`, `qnxpulse/validate.py`, `docs/QNX-REFERENCE.md` |
| Output that only exists for QNX (mkifs buildfile, policy, qcc toolchain) | `qnxpulse buildfile`, dashboard "Build pipeline" tab |

**Build and run (QNX version, target, toolchain)**

* QNX version: **QNX SDP 8.0** (QNX OS 8.0), kernel `procnto-smp` (examples:
  `procnto-smp-instr` for SAT tracing)
* Target: **QEMU aarch64** (`mkqnximage --type=qemu --arch=aarch64le`), also
  builds for Raspberry Pi 5 with the matching BSP startup program
* Toolchain: **`qcc -V gcc_ntoaarch64le`** (C17, `-D_QNX_SOURCE`), CMake 3.16+
* Host tool itself: Python 3.9+ standard library only

```sh
# the host tool (no QNX install required)
python3 -m qnxpulse scan examples/legacy-linux-daemon          # 31/100
python3 -m qnxpulse scan examples/sensor-fusion-node           # 100/100
python3 -m qnxpulse buildfile examples/legacy-linux-daemon-qnx --out qnx --name acq-daemon
python3 -m qnxpulse validate qnx
python3 -m qnxpulse serve                                      # dashboard

# the QNX side (needs QNX SDP 8.0)
source $QNX_SDP/qnxsdp-env.sh
cd examples/legacy-linux-daemon-qnx
cmake -B build -DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake
cmake --build build
secpolcompile -o secpol.bin secpol/acq-daemon.pol
mkifs -v images/acq-daemon.build build/acq-daemon.ifs
mkdir -p qnx-vm && cd qnx-vm && mkqnximage --type=qemu --arch=aarch64le --build --run
```

**Built with**

Python 3 (standard library only), QNX SDP 8.0 (`mkifs`, `secpolcompile`, `qcc`,
`procnto`, `io-sock`, `slog2`), CMake, vanilla HTML/CSS/JS.

## Three-minute path for a judge

1. `python3 -m qnxpulse scan examples/legacy-linux-daemon` → 31/100, 44 findings.
2. `python3 -m qnxpulse scan examples/legacy-linux-daemon-qnx` → 100/100.
3. `python3 -m qnxpulse serve` → Overview shows the gauge and the evidence;
   **Migration** tab shows 31 → 100 (+69) and the porting plan; **Build
   pipeline** tab generates and validates the buildfile, policy and toolchain.
4. Open `qnx/images/*.build` and `qnx/secpol/*.pol` — the QNX artefacts.
5. `codelab/README.md` is the tutorial for the bonus track.

## Judging criteria mapping

| Criterion | How this project answers it |
| --- | --- |
| **Technological implementation** | 43 rules from documented SDP 8.0 facts; line-aligned source views; brace-matched function map for hot-path context; three generators whose output passes a validator; 209 automated tests; deterministic output; no third-party dependencies |
| **Design** | One pipeline behind four surfaces (CLI, JSON/MD/HTML reports, dashboard). A score with a breakdown a user can argue with. Every finding carries why / QNX replacement / paste-ready code / doc URL |
| **Potential impact** | Every team bringing Linux software to QNX 8.0 does this work by hand: read the migration guide, find the epoll/inotify/`-lrt`/C++11 traps, write a buildfile and a policy, then debug the boot. QNXPulse turns that into a scan plus a generated, validated artefact set |
| **Innovation & AI creativity** | Treats QNX 8.0 knowledge as a rule database with sources, and pairs static analysis with *generation* — the tool does not stop at "this is wrong", it writes the QNX side and checks it against itself |
| **Best Codelab / Tutorial** | `codelab/README.md`: 9 steps, 30–40 minutes, real command output at every step, checkpoints, a troubleshooting table, and both ends of the port in the repository to compare against |

## Verified vs. not verified (kept honest)

| Claim | Status |
| --- | --- |
| The host tool runs on Python 3.12 with no packages | **Verified** (209 tests, CLI and HTTP API exercised in this repository) |
| Scanner results for the bundled examples (31 / 100 / 100) | **Verified** (reproducible; outputs in `out/demo/`) |
| Generated buildfile/policy/toolchain pass the validator | **Verified** (validated in tests and by `qnxpulse validate`) |
| Rules cite real QNX SDP 8.0 documentation | **Verified** — each URL was read on 2026-12-12 (see `docs/QNX-REFERENCE.md`) |
| The example QNX projects compile with `qcc` and boot under QEMU | **Not verified here** — no QNX SDP is installed on the machine that built this repository. The READMEs give the exact commands; this is the one step a judge with an SDP can reproduce |
| `startup-qemu-aarch64` / `startup-bios` names | Generated as **overridable defaults**, not facts — the correct name comes from the installed BSP (`--startup`) |

## Checklist before submitting

- [ ] New **public** GitHub repository, MIT license visible in the About section
- [ ] `README.md` (English) and `README.ko.md` (Korean) at the root
- [ ] Demonstration video, **under 3 minutes**, on YouTube and public, showing
      the scan → findings → generated buildfile/policy → validation, and the
      before/after comparison (no third-party music)
- [ ] Category selected: **Developer Tooling & Host Tools**
- [ ] Codelab URL filled in (recommended: the GitHub URL of `codelab/README.md`,
      or a GitHub Pages rendering of it)
- [ ] Description includes the QNX evidence list and the build/run instructions
      above (QNX version, target, toolchain)
- [ ] Do not commit `out/`, `qnx/` generated directories, or `__pycache__`

## Suggested video beats (≈2:40)

| Time | Shot |
| --- | --- |
| 0:00–0:20 | Terminal: `qnxpulse scan examples/legacy-linux-daemon` → 31/100, findings scrolling |
| 0:20–0:50 | Dashboard Overview: gauge, category bars, expand one finding (epoll → ionotify, doc link) |
| 0:50–1:15 | Migration tab: 31 → 100, the resolved-rule list, the porting plan |
| 1:15–1:50 | Build pipeline tab: generate, switch between buildfile / policy / toolchain, point at `secpolpush`, `io-sock`, `-V gcc_ntoaarch64le`, validation PASS |
| 1:50–2:15 | Break the buildfile (remove `secpol.bin`) → validate shows `BF032`; fix → PASS |
| 2:15–2:35 | The ported source: `examples/sensor-fusion-node/src/node.c` — channel, pulses, absolute deadlines, `PTHREAD_PRIO_INHERIT`, `slog2` |
| 2:35–2:40 | Codelab tab and repository tree |
