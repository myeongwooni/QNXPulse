# QNX 8.0 reference — the facts QNXPulse is built on

Every rule, generator decision and validator message in QNXPulse comes from a
QNX SDP 8.0 documentation page. This file is the audit trail: **fact → where it
is used → source**. Pages were read on **2026-12-12** from the official QNX 8.0
documentation set (`https://www.qnx.com/developers/docs/8.0/`) and the official
QNX open-source repositories.

If a fact changes in a later SDP, the fix is a one-line edit in `rules.py`,
`buildfile.py` or `validate.py` — not a rewrite.

---

## 1. Compiler and toolchain (`qcc`, `q++`)

| Fact | Used in | Source |
| --- | --- | --- |
| `qcc`/`q++` select the target with `-V`; documented targets are `gcc_ntoaarch64le`, `gcc_ntoaarch64le_cxx`, `gcc_ntoaarch64le_gpp`, `gcc_ntox86_64` (default), `gcc_ntox86_64_cxx`, `gcc_ntox86_64_gpp` | `buildfile.render_toolchain`, rule `QB205`, validator `TC006` | [qcc](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/q/qcc.html) |
| `-pthread` produces the warning *"Ignoring '-pthread' as it is unnecessary for QNX"* | rule `QB201`, validator `TC008` | [qcc](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/q/qcc.html) |
| A strict `-std=` hides POSIX declarations; `-D_QNX_SOURCE` restores them | rule `QB204`, validator `TC011`, generated toolchain | [qcc](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/q/qcc.html) |
| QNX SDP 8.0 supports C++17 and C++20 with libc++; **C++11 and C++14 support is discontinued** | rule `QB203`, validator `TC009` | [Migrating: C and C++ applications](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/c_apps.html) |
| `itoa()`, `ltoa()`, `lltoa()`, `ultoa()`, `ulltoa()`, `utoa()` were removed from `stdlib.h` | rule `QPX111` | [Migrating: C and C++ applications](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/c_apps.html) |
| `_smalloc()`, `_scalloc()`, `_srealloc()`, `_sfree()` were removed from libc | rule `QPX112` | [Migrating: C and C++ applications](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/c_apps.html) |
| `inotify_*` moved from libc to `libfsnotify.so` (not to be confused with `ionotify()`) | rule `QPX102` | [Migrating: C and C++ applications](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/c_apps.html) |

The inotify package detail (`com.qnx.qnx800.target.fs.notify`, service
`fsevmgr`, poll/select support from package internal version
`0.0.2.03077T202512121520L`, i.e. SDP 8.0.5 / back-ported to 8.0.3) comes from
QNX staff answers in the public issue *"Inotify broken in SDPs up to 8.0.4"*
([eclipse-score/qnx_sdp#12](https://github.com/eclipse-score/qnx_sdp/issues/12))
and the SDP 8.0.5 release notes ("Added support for ionotify() in the fsevmgr
client interface").

---

## 2. Image building (`mkifs`, `mkqnximage`)

| Fact | Used in | Source |
| --- | --- | --- |
| Buildfile lines are `[attributes] file_specification`; a line with only attributes applies to every following file; `[uid=5 gid=5] file` must be one bracket pair | `validate.parse_buildfile` | [mkifs](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkifs.html) |
| Documented attributes: `+|-autolink`, `autoso`, `+|-big_pages`, `bigendian`, `cd`, `chain`, `cksum`, `compress`, `dperms`, `drop`, `+|-dupignore`, `filter`, `gid`, `image`, `+|-include`, `+|-keeplinked`, `keepsection`, `linker`, `module`, `mount`, `mtime`, `+|-optional`, `+|-page_align`, `pagesizes`, `perms`, `phys_align`, `physical`, `prefix`, `ram`, `+|-raw`, `+|-script`, `search`, `sha256`, `sha512`, `type`, `uid`, `virtual` | attribute whitelist in `validate.py` | [mkifs](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkifs.html) |
| `target = { … }` is an inline file; `target = host_path` copies from the host; `path` alone is searched in the mkifs search path | `parse_buildfile`, generated startup script | [mkifs](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkifs.html) |
| `+autolink` (default on) makes mkifs resolve a shared object's `SONAME` and create the unversioned symlink, so `libc.so` in a buildfile is correct without knowing `libc.so.N` | generated buildfile, `BF` checks | [mkifs](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkifs.html) |
| `[virtual=[cpu,]bootfile [args]]` names the boot image: a startup program plus the kernel | generated buildfile head, `BF015`/`BF016` | [mkifs](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkifs.html) |
| Buildfiles live in `${BSP_ROOT_DIR}/images/<board>.build`; a BSP supplies the startup binary | startup-name comment, `--startup` flag | [OS Image Buildfiles](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.building/topic/buildfiles/buildfile.html) |
| `mkqnximage --type=vmware|vbox|qemu|qvm --arch=x86_64|aarch64le`; QEMU + AArch64 is supported with an Ubuntu host; `--build`, `--run`, `--getip` | README, example run instructions, `PROFILES` | [mkqnximage](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkqnximage.html) |
| The QNX quickstart uses `qcc -o hello hello.c`, `mkqnximage --type=vmware`, `--run`, `--getip` | codelab step 7 | [Quickstart](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.quickstart/topic/your_program.html) |

---

## 3. Kernel, priorities and scheduling

| Fact | Used in | Source |
| --- | --- | --- |
| Priorities are 0–255: idle 0, unprivileged 1…(priority−1), privileged 1–255; `procnto -P priority` sets the boundary, default **64** | rule `QRT204`, project check `QPR503` | [procnto](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/p/procnto.html) |
| `procnto -C tick_frequency[,clock_IST_priority]`; the clock IST runs at 254 unless told otherwise | rule text, architecture notes | [procnto](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/p/procnto.html) |
| Instrumented kernels (`procnto-instr`, `procnto-smp-instr`) are what the System Analysis Toolkit traces | `--instrument`, example buildfile | [procnto](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/p/procnto.html), [SAT](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.sat/topic/about.html) |
| The dynamic loader for 64-bit targets lives at `/proc/boot/ldqnx-64.so.2` | generated buildfile (`[+optional] ldqnx-64.so.2`) | [Security policies](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.security.system/topic/manual/secpol_language.html) |

---

## 4. Security policy and privilege

| Fact | Used in | Source |
| --- | --- | --- |
| Policy language: statements end with `;`, `#` comments, `type name;`, `allow_attach type /path;`, `allow a b:channel connect;`, `allow t self:ability { … };` | `validate_secpol_text`, generated policy | [Security policy language](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.security.system/topic/manual/secpol_language.html) |
| Entries inside an ability block are whitespace-separated, not `;`-terminated | `SP002` scope rule | [Security policy language](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.security.system/topic/manual/secpol_language.html) |
| `default` is reserved and strongly discouraged as a process type | `SP004` | [Security policy language](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.security.system/topic/manual/secpol_language.html) |
| `allow_attach <type> <path> [channel_type];` — paths may use `*` and `...`, and a file-type prefix such as `mount:` | `allow_attach` checks, `SP006` | [Security policy language](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.security.system/topic/manual/secpol_language.html) |
| Workflow: `secpolgenerate` → edit → `secpolcompile -o secpol.bin policy` → `secpolpush`; the compiled policy is expected at `/proc/boot/secpol.bin` | generated buildfile and script, `BF032`/`BF033` | [Implementing security policies](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.security.system/topic/manual/using_security_policies.html) |
| Services are started with a type and a uid: `on -T slogger2_t -U 20:20 slogger2`, `on -u 21:21 -T pipe_t pipe` | generated startup script, `BF035`, cross-file type check `BF036` | [Implementing security policies](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.security.system/topic/manual/using_security_policies.html) |
| `procmgr_ability(pid, ability, …)` where each ability ORs `PROCMGR_AID_*`, `PROCMGR_AOP_*`, `PROCMGR_ADN_*`, terminated by `PROCMGR_AID_EOL` | rules `QPX106`, `QRT204`, `QSEC301`, example source | [procmgr_ability](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/p/procmgr_ability.html) |
| `ThreadCtl(_NTO_TCTL_IO_LEVEL, …)` is the current I/O privilege call (`_NTO_TCTL_IO` is legacy); `_NTO_TCTL_RUNMASK*` sets CPU affinity; `_NTO_TCTL_NAME` names a thread | rules `QPX106`, `QPX115`, examples | [ThreadCtl](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/threadctl.html) |

---

## 5. IPC, readiness and timing

| Fact | Used in | Source |
| --- | --- | --- |
| `ionotify()` "corresponds to the Linux `epoll()` function and BSD's `kqueue()`" | rule `QPX101` text | [ionotify()](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/i/ionotify.html) |
| `ionotify()`, `select()` and `poll()` are all built on the same `IO_NOTIFY` message, so a server supporting one generally supports all | rule `QPX101` | [ionotify()](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/i/ionotify.html) |
| Priority inheritance is a POSIX protocol QNX implements: `pthread_mutexattr_setprotocol(&attr, PTHREAD_PRIO_INHERIT)` (`PTHREAD_PRIO_PROTECT` above the unprivileged ceiling needs `PROCMGR_AID_PRIORITY`) | rule `QRT202`, examples | [pthread_mutexattr_setprotocol()](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/p/pthread_mutexattr_setprotocol.html) |
| `mkqnximage` and `on`/`slm` are the documented ways to start services with types | generated startup script | [mkqnximage](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkqnximage.html) |

---

## 6. Logging (`slog2`)

| Fact | Used in | Source |
| --- | --- | --- |
| `slog2_register()` needs `-l slog2`; a buffer set has up to `SLOG2_MAX_BUFFERS` buffers sized in 4 KB pages; verbosity levels `SLOG2_SHUTDOWN` … `SLOG2_DEBUG2` | rule `QRT205`, examples | [slog2_register()](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/s/slog2_register.html) |
| `slog2c()` is the fastest call and is interrupt-safe; `slog2fa()` is very fast formatted and interrupt-safe; `slog2f()` is the slowest and cannot be used with interrupts off | rule `QRT205` | [slog2_register()](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/s/slog2_register.html) |
| `slogger2` owns the shared RAM region; buffers are shared-memory files under `/dev/shmem/slogger2/` | generated startup script ordering, architecture notes | [slogger2](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/s/slogger2.html) |

---

## 7. Networking (io-sock)

| Fact | Used in | Source |
| --- | --- | --- |
| The io-pkt networking stack was replaced by io-sock in QNX 8.0; `devnp-*` drivers are discontinued in favour of `devs-*`; Qnet, telnet, ftp, dhclient, autoipd are listed as discontinued | rule `QPX116`, project check `QPR505`, validator `BF031` | [Migrating: BSPs](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/bsps.html), [Discontinuation notice](https://qdn.qnx.com/developers/docs/relnotes8.0/com.qnx.doc.discontinuation_notice/topic/networking.html) |
| There is no static `libsocket.a` for io-sock — link `libsocket.so` | rule `QPX117` | [Migrating io-pkt → io-sock](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/migrate_app.html) |
| io-sock's UNIX-domain sockets come from FreeBSD: `LOCAL_CREDS`/`SCM_CREDS` differ, `accept()` returns `EINTR` (was `ECONNABORTED`), `connect()` returns `EINTR` (was `EISCONN`) | rule `QPX118` | [Migrating io-pkt → io-sock](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/migrate_app.html) |
| `io-sock` is mounted at `/dev/socket` and configured with io-sock tools | generated startup script, examples | [io-sock guide](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.io_sock/topic/about.html) |

---

## 8. Official QNX ports (`qnx-ports`)

The open-source ports the QNXPulse rules point at are the ones listed by the
official [`qnx-ports/build-files`](https://github.com/qnx-ports/build-files)
repository. Relevant to porting decisions:

| Port | Why it matters |
| --- | --- |
| `epoll` | Lets Linux epoll source build unchanged on QNX (`QPX101` alternative) |
| `libevent`, `libev`, `libuv`, `asio` | Event-loop libraries that are maintained as ports (`QPX119`) |
| `openssl 3.5.4/3.6.0`, `curl`, `libwebsockets`, `mosquitto`, `libzmq` | Typical daemon dependencies already ported |
| `googleTest`, `catch2`, `criterion`-style test frameworks (`gtest`, `catch2`) | Test suites can run on target |
| `opencv`, `onnxruntime`, `pytorch`, `numpy`, `pandas` | Sensor/ML payloads |

Each port has its own `ports/<name>/README.md` with build and test
instructions, and the repository publishes an Open-Source Dashboard with the
build/test status per port.

---

## 9. What is *not* verified here

QNXPulse is a host tool; it does not compile C code. Two claims are therefore
kept honest:

* The example projects are written against these documented APIs but were **not
  compiled in this repository** — no QNX SDP is installed on the machine that
  built them. `docs/SUBMISSION.md` records this explicitly, and the READMEs give
  the exact `qcc`/`mkifs` commands to reproduce the build.
* Binary names that belong to a BSP (`startup-qemu-aarch64`, `startup-bios`) are
  generated as **explicitly overridable defaults** (`--startup`), never as
  facts, because the correct name depends on the BSP you install.
