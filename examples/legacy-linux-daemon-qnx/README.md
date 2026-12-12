# acq-daemon — the same service, ported to QNX 8.0

This is the *after* side of the QNXPulse migration example. It is the Linux
daemon from `../legacy-linux-daemon`, rebuilt around QNX 8.0 primitives, with
the same job: sample a sensor at 1 kHz, fuse it, publish it at
`/dev/sensor/fusion`.

| Concern | Linux (before) | QNX 8.0 (after) |
| --- | --- | --- |
| Readiness | `epoll_create1` + `epoll_wait` | `dispatch_create` / `dispatch_block` |
| 1 ms tick | `timerfd_create` | `clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME)` |
| Shutdown | `signalfd` | `sigwaitinfo()` thread + `MsgSendPulse()` |
| Wake-up | `eventfd` | pulse on the service channel |
| Config change | `inotify` | client writes to the node → `ACQ_PULSE_RELOAD` |
| Readiness signal | `sd_notify(READY=1)` | the path `/dev/sensor/fusion` exists |
| Logging | `printf` / `perror` | `slog2` (`slog2c` on the hot path) |
| Per-tick memory | `malloc`/`free` | static ring; zero allocation after init |
| Locking | default mutex | `PTHREAD_PRIO_INHERIT` |
| Scheduling | `nice()` + `pthread_setschedparam` | `SCHED_FIFO` attr + `procmgr_ability` |
| Privileges | runs as root | `on -u 30:30 -T acq_t` + security policy |

`qnxpulse scan` scores this tree **100/100**: no portability blockers, no
allocation or `printf` on the hot path, priority inheritance in place, and a
policy that matches the types the startup script uses.

## Build

```sh
source $QNX_SDP/qnxsdp-env.sh

cmake -B build -DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake
cmake --build build

secpolcompile -o secpol.bin secpol/acq-daemon.pol
mkifs -v images/acq-daemon.build build/acq-daemon.ifs
```

QNX version: **SDP 8.0** · target: **QEMU aarch64** (`mkqnximage --type=qemu --arch=aarch64le`)
· toolchain: **qcc -V gcc_ntoaarch64le**.

## Run

```sh
mkdir -p qnx-vm && cd qnx-vm
mkqnximage --type=qemu --arch=aarch64le --build
mkqnximage --run
```

Replace the generated image with the one this directory produces
(`build/acq-daemon.ifs`), or add the binary and the buildfile entries to the
image `mkqnximage` writes under `output/build/`.

On the target:

```sh
# the service is started by the startup script; check it is alive
pidin ar | grep acq-daemon
cat /dev/sensor/fusion | od -An -t f8   # one fused sample
slog2info -w | grep acq                 # live logs
```

## Files

```
CMakeLists.txt                 QNX-only build (fails fast without the toolchain)
cmake/qnx800-toolchain.cmake   qcc/q++ with -V gcc_ntoaarch64le, C++17, _QNX_SOURCE
images/acq-daemon.build        mkifs IFS: procnto-smp, secpolpush, io-sock, the service
secpol/acq-daemon.pol          types, allow_attach, channel connect, priority ability
src/acq_daemon.c               channel + pulses + resmgr + slog2 + PI mutex
include/acq_daemon.h           types shared by the ported code
```
