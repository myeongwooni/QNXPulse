# Codelab: port a Linux real-time sensor node to QNX 8.0 with QNXPulse

**What you will do** — take a working Linux acquisition daemon (epoll, timerfd,
signalfd, eventfd, inotify, systemd, `printf`, `malloc` in the 1 kHz loop), find
every reason it cannot become a QNX 8.0 service, port it, and build a bootable
IFS image with a security policy. QNXPulse does the analysis, the buildfile
generation and the validation; you make the engineering decisions it points at.

**Time** — 30–40 minutes (the QNX SDP build step at the end is the long part;
everything before it runs without an SDP installed).

**You need**

| For | Requirement |
| --- | --- |
| Every step except 8 | Python 3.9+ (3.12 recommended), no packages |
| Step 8 (image build) | QNX SDP 8.0 — free for non-commercial use through [QNX Everywhere](https://qnx.software/en/developers/get-started/qnx-everywhere) |
| Step 8 (run) | QEMU (`mkqnximage --type=qemu --arch=aarch64le`) |

> The repository ships both ends of the port, so you can compare your work with
> `examples/legacy-linux-daemon-qnx/` at any point.

---

## Step 1 — Run QNXPulse (2 min)

QNXPulse is a plain Python package with no dependencies. From the repository
root:

```sh
python3 -m qnxpulse --version
python3 -m qnxpulse doctor
```

```
QNXPulse 1.0.0
```

`doctor` prints what your host can do. Without an SDP you will see:

```
  QNX_TARGET       missing               source $QNX_SDP/qnxsdp-env.sh
  QNX_HOST         missing               source $QNX_SDP/qnxsdp-env.sh
  qcc              missing               install QNX SDP 8.0 (free via QNX Everywhere)
  mkifs            missing               install QNX SDP 8.0
```

That is fine: analysis, buildfile generation and validation all work without an
SDP. Only `mkifs` and `secpolcompile` (step 8) need it.

✅ **Checkpoint** — `python3 -m qnxpulse rules` lists 43 rules in 5 categories.

---

## Step 2 — Scan the Linux daemon (3 min)

```sh
python3 -m qnxpulse scan examples/legacy-linux-daemon
```

```
  legacy-linux-daemon  ·  6 files, 420 lines
  QNX 8.0 readiness  31/100  grade F (Linux-only, port required)
  penalty 225.1  ·  evidence bonus 2  ·  critical 10, high 18, medium 12

  SEVERITY  RULE     WHERE                              WHAT
  critical  QPX101   src/acq_daemon.c:21                epoll is not part of the QNX 8.0 C library
  critical  QPX106   src/acq_daemon.c:24                prctl() is a Linux process-control call
  high      QPX102   src/acq_daemon.c:23                inotify_* moved out of libc into libfsnotify.so on QNX 8.0
  high      QPX104   src/acq_daemon.c:25                signalfd is Linux-only; use sigwaitinfo() on QNX
  high      QPX105   src/acq_daemon.c:27                timerfd is Linux-only; use POSIX timers or TimerTimeout()
  high      QRT201   src/acq_daemon.c:106               Heap allocation on a real-time path
  high      QRT202   src/acq_daemon.c:111               Mutex without priority inheritance
  ...
```

Read one finding in full:

```sh
python3 -m qnxpulse scan examples/legacy-linux-daemon --format md --out out/legacy
sed -n '/1. `QPX101`/,/^### 2/p' out/legacy/legacy-linux-daemon.md
```

Each finding carries four things: **where** (`file:line` and the enclosing
function), **why** (what breaks on QNX), **what QNX 8.0 uses instead**, and the
**documentation URL** the rule was written from.

Two findings deserve a closer look because they are the ones a naive port
misses:

* **`QRT202` — mutex without priority inheritance.** The daemon locks a ring
  buffer from a 1 kHz thread and from a report thread at a lower priority. On
  Linux that is a latency bug; on QNX it is the classic priority-inversion case
  the kernel can actually fix, but only if you ask:
  `pthread_mutexattr_setprotocol(&attr, PTHREAD_PRIO_INHERIT)`.
* **`QPX102` — inotify moved to `libfsnotify.so`.** QNX 8.0 kept the API but
  moved it out of libc and into a separate package
  (`com.qnx.qnx800.target.fs.notify`, service `fsevmgr`). A Linux `#include
  <sys/inotify.h>` therefore does not even link without the extra library, and
  `poll()` on the fd needs a recent `fsevmgr`.

✅ **Checkpoint** — the score is 31/100 with 44 findings, 10 of them critical.

---

## Step 3 — Get a porting plan instead of a pile of findings (2 min)

```sh
python3 -m qnxpulse migrate examples/legacy-linux-daemon --out out/migration
```

```
  porting plan written to out/migration/PORTING-PLAN.md
  annotated copy: out/migration/annotated  (2 file(s) annotated)
    src/acq_daemon.c  +33 annotation(s)
    src/epoll_loop.c  +5 annotation(s)
  unified diff:    out/migration/annotations.diff
```

Open `out/migration/annotated/src/acq_daemon.c`. Every flagged line now has a
comment above it — the copy still compiles, because `migrate` only inserts
comments:

```c
    // QNXPULSE[QRT201]: Heap allocation on a real-time path — Use a bounded pool or
    sample = malloc(sizeof *sample);
```

`PORTING-PLAN.md` orders the work the only way it can be done: make it compile,
make it build, make it deterministic, make it least-privilege, make it
observable.

✅ **Checkpoint** — the plan lists 25 unchecked items, grouped into the phases it
finds (compile → deterministic → observable; a security phase appears when the tree
has security findings).

---

## Step 4 — Do the port, one concern at a time (10 min)

Work in `examples/legacy-linux-daemon/` (or on your own project). After each
edit, re-run `python3 -m qnxpulse scan .` and watch the score move. The
reference solution is in `examples/legacy-linux-daemon-qnx/` when you want to
compare.

### 4a. Replace epoll + timerfd + signalfd + eventfd with one channel

Linux needs four descriptors to wait for a timer, a signal, a wake-up and I/O.
QNX needs one channel and one kernel call:

```c
/* before */
ctx->epoll_fd = epoll_create1(EPOLL_CLOEXEC);
ctx->timer_fd = timerfd_create(CLOCK_MONOTONIC, TFD_CLOEXEC);
epoll_wait(ctx->epoll_fd, events, 4, -1);

/* after */
int chid = ChannelCreate(_NTO_CHF_PRIVATE);
int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
MsgSendPulse(coid, SIGEV_PULSE_PRIO_INHERIT, PULSE_TICK, 0);
```

The acquisition loop becomes a resource manager: `dispatch_create()`,
`resmgr_attach()` and `dispatch_block()` in `main`, and the sampling thread
blocks on `MsgReceive()` with a bounded timeout from `TimerTimeout()`.

### 4b. Make the period absolute

```c
/* before: relative, drifts by the work time every tick */
usleep(1000);

/* after: absolute deadline on the monotonic clock */
struct timespec next;
clock_gettime(CLOCK_MONOTONIC, &next);
for (;;) {
    next.tv_nsec += 1000000L;
    while (next.tv_nsec >= 1000000000L) { next.tv_nsec -= 1000000000L; next.tv_sec++; }
    clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);
    acquire();
}
```

### 4c. Stop allocating in the loop

Move the `malloc`/`free` pair out of the thread and use a fixed ring (the
example uses 1024 statically allocated samples). `QRT201` disappears and the
worst-case execution time of the loop becomes constant.

### 4d. Ask for priority inheritance

```c
pthread_mutexattr_t attr;
pthread_mutexattr_init(&attr);
pthread_mutexattr_setprotocol(&attr, PTHREAD_PRIO_INHERIT);
pthread_mutex_init(&ring_lock, &attr);
```

### 4e. Log through slog2, not stdout

```c
/* before */ printf("tick %s value=%.3f\n", itoa(tick, text, 10), value);

/* after  */ slog2c(g_log, 0, SLOG2_DEBUG2, "tick");
```

`slog2c()` is the fastest call and is interrupt safe; `slog2fa()` is the fast
formatted variant; `slog2f()` is the slowest and must not be used with
interrupts disabled. `slog2_register()` needs `-l slog2`.

### 4f. Drop the root assumption and the Linux-only queries

`prctl()`, `get_nprocs()`, `itoa()`, `/proc/self/status`, `/sys/class/hwmon/...`
and `sd_notify()` all have to go. In their place: `ThreadCtl(_NTO_TCTL_NAME,
...)` for the thread name, `sysconf(_SC_NPROCESSORS_ONLN)` for the CPU count,
`snprintf()` for formatting, `devctl()` on a device node for hardware, and a
`on -T acq_t -u 30:30` start line instead of a systemd unit.

✅ **Checkpoint** — `python3 -m qnxpulse scan examples/legacy-linux-daemon-qnx`
reports **100/100, grade A**.

---

## Step 5 — Generate the QNX 8.0 artefacts (3 min)

```sh
python3 -m qnxpulse buildfile examples/legacy-linux-daemon-qnx --out qnx \
    --arch aarch64le --profile qemu-aarch64 --name acq-daemon
```

```
  generated QNX 8.0 artefacts for acq_daemon  (aarch64le, qemu-aarch64)
    qnx/images/acq_daemon.build
    qnx/cmake/qnx800-toolchain.cmake
    qnx/scripts/build-image.sh
    qnx/secpol/acq_daemon.pol

  kernel   procnto-smp
  startup  startup-qemu-aarch64  (BSP-provided — use --startup to override)
  services /proc/boot/acq-daemon as acq_daemon_t

  buildfile validates: PASS
```

Open `qnx/images/*.build` and notice what the generator decided, and why:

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

* `secpolpush` comes first, so every later `on -T` is locked into its type.
* `slogger2` is up before any service registers a buffer.
* `io-sock` replaces `io-pkt` (discontinued in QNX 8.0), and `devnp-*` drivers
  became `devs-*`.
* Library entries have no version numbers: `mkifs` resolves the `SONAME` from
  the host file with `+autolink`.

Two knobs you will actually use:

```sh
# instrumented kernel, for System Analysis Toolkit timelines
python3 -m qnxpulse buildfile . --instrument

# a different board's startup program (always BSP-provided)
python3 -m qnxpulse buildfile . --startup startup-rpi5
```

✅ **Checkpoint** — four files exist under `qnx/`, and `validate` says PASS.

---

## Step 6 — Validate before you boot (2 min)

A boot cycle is expensive; a validation run is not.

```sh
python3 -m qnxpulse validate qnx
```

```
  qnx/images/acq_daemon.build — PASS  (0 errors, 0 warnings)
    info                       BF037  policy declares 'client_t' but no service uses it
  qnx/cmake/qnx800-toolchain.cmake — PASS  (0 errors, 0 warnings)
  qnx/secpol/acq_daemon.pol — PASS  (0 errors, 0 warnings)
```

Break something on purpose and watch it get caught:

```sh
sed -i 's/^secpol.bin$/# secpol.bin/' qnx/images/acq_daemon.build
python3 -m qnxpulse validate qnx/images/acq_daemon.build
```

```
  qnx/images/acq_daemon.build — FAIL  (1 errors, 0 warnings)
    error                      BF032  the startup script calls secpolpush but the image has no secpol.bin
```

The validator reads the buildfile the way `mkifs` documents it (attribute lines,
sticky attributes, inline `{ }` files), then adds three checks `mkifs` cannot
make:

1. **QNX 8.0 removals** — `io-pkt`, `devnp-*`, Qnet, telnet/ftp/dhclient;
2. **cross-file policy check** — every `on -T x_t` must be declared in the
   security policy (`type x_t;`), and every `allow_attach` path must be absolute;
3. **toolchain checks** — `-V gcc_ntoaarch64le`, C++17, `_QNX_SOURCE`, and no
   `-lrt`/`-lpthread`/`-ldl` or `-pthread`.

✅ **Checkpoint** — you can make validation fail and fix it again.

---

## Step 7 — Build and run on QNX 8.0 (10 min, needs SDP)

```sh
source $QNX_SDP/qnxsdp-env.sh

cmake -B build -DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake
cmake --build build

secpolcompile -o secpol.bin secpol/acq-daemon.pol
mkifs -v images/acq-daemon.build build/acq-daemon.ifs
```

`qnx800-toolchain.cmake` is the part people get wrong by hand:

```cmake
set(CMAKE_SYSTEM_NAME QNX)
set(CMAKE_SYSTEM_VERSION 8.0)
set(CMAKE_C_COMPILER qcc)
set(CMAKE_C_FLAGS_INIT "-Vgcc_ntoaarch64le -D_QNX_SOURCE")
set(CMAKE_FIND_ROOT_PATH ${QNX_TARGET})
```

* `-V gcc_ntoaarch64le` (or `gcc_ntox86_64`) is how `qcc` picks the target —
  the binary name never changes.
* `-D_QNX_SOURCE` keeps POSIX declarations visible under a strict `-std=`.
* `CMAKE_FIND_ROOT_PATH` stops `find_package()` from picking up host libraries.

Run it:

```sh
mkdir -p qnx-vm && cd qnx-vm
mkqnximage --type=qemu --arch=aarch64le --build --run
```

✅ **Checkpoint** — `build/acq-daemon.ifs` exists and the VM boots to a
`#` prompt with your service running.

---

## Step 8 — Verify on the target (3 min)

```sh
pidin ar | grep acq-daemon     # threads and priorities
cat /dev/sensor/fusion | od -An -t f8
slog2info -w | grep acq        # live slog2 stream
```

`pidin` shows the sampler at priority 40 and the publisher below it; that gap is
what priority inheritance protects. `slog2info` reads the buffer set the service
registered, including messages written before you attached.

✅ **Checkpoint** — the service answers on `/dev/sensor/fusion` and its logs
appear live.

---

## Step 9 — Extend the tool (optional, 5 min)

Rules are data, not code. Add one to `qnxpulse/rules.py`:

```python
Rule(
    id="QPX999",
    title="pthread_setname_np() is not the QNX way to name a thread",
    category="portability",
    severity="low",
    message="Thread names on QNX are set with the kernel call ThreadCtl(_NTO_TCTL_NAME, …).",
    qnx="ThreadCtl(_NTO_TCTL_NAME, (void *)\"my-thread\");",
    fix='ThreadCtl(_NTO_TCTL_NAME, (void *)"acq");',
    patterns=[r"\\bpthread_setname_np\\s*\\("],
    docs=[DOC_THREADCTL],
    tags=["threads"],
)
```

Nothing else changes: the scanner picks it up, the dashboard lists it, the score
accounts for it. Run `python3 -m unittest discover -s tests` to confirm the rule
database invariants still hold.

---

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `CMAKE_SYSTEM_NAME` is empty / host `gcc` is used | toolchain file not passed | `-DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake` |
| `undefined reference to slog2c` | missing `-l slog2` | `target_link_libraries(app slog2)` |
| `qcc: ignoring '-pthread'` | Linux habit | drop `-pthread`; threads are in libc |
| `undefined reference to itoa` | removed in QNX 8.0 libc | `snprintf()` |
| `mkifs: cannot find startup-…` | BSP startup name differs | `python3 -m qnxpulse buildfile . --startup <name>` |
| boots, then "unable to push security policy" | `secpol.bin` missing from the image | add `[uid=0 gid=0 perms=0644] secpol.bin` |
| service dies with `EPERM` on priority | priority above the unprivileged ceiling | `allow app_t self:ability { priority; };` |
| `slog2_register` fails with `ENOENT` | `slogger2` not running | start `on -T slogger2_t -U 20:20 slogger2` first |
| `inotify_init` links but never fires | `fsevmgr` too old for poll/select | update to SDP 8.0.5 (or fsevmgr ≥ 0.0.2.03077), or use `ionotify()` |

## What you learned

1. A Linux service is not "almost portable" to QNX: four readiness descriptors
   collapse into one channel, and the timing discipline changes from relative to
   absolute.
2. The QNX 8.0 differences that break builds are few and documented —
   `inotify` → `libfsnotify.so`, `itoa` removed, C++11/14 dropped, io-pkt gone,
   `-lrt`/`-lpthread`/`-ldl` folded into libc. QNXPulse encodes exactly those.
3. Privilege is declared, not assumed: a type in the policy plus
   `on -T type -u uid` replaces "run as root".
4. Validation beats boot cycles.

## Where to go next

* `docs/QNX-REFERENCE.md` — every QNX 8.0 fact the rules use, with its source URL.
* `docs/ARCHITECTURE.md` — how the scanner, scorer, generator and validator fit.
* `python3 -m qnxpulse serve` — the same pipeline as a dashboard, with a
  before/after comparison and one-click artefact generation.
