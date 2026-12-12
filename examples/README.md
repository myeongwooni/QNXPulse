# Examples

Three trees, one story. QNXPulse scores the first two and the third is the
input for the codelab.

| Directory | `qnxpulse scan` | Role |
| --- | ---: | --- |
| `legacy-linux-daemon/` | 31/100 (F) | A working Linux acquisition daemon: epoll + timerfd + signalfd + eventfd + inotify, systemd notification, `printf` and `malloc` in the 1 kHz loop, `-lrt`/`-lpthread`, C++14 helper |
| `legacy-linux-daemon-qnx/` | 100/100 (A) | The same service after the port: one channel, pulses, absolute deadlines, priority inheritance, slog2, static ring, typed service, security policy |
| `sensor-fusion-node/` | 100/100 (A) | A standalone QNX 8.0 target project: 1 kHz IMU fusion, lock-free SPSC ring, resource manager at `/dev/sensor/fusion`, `ionotify()` client, instrumented kernel, security policy |

Run them all:

```sh
python3 -m qnxpulse demo            # scans all three, writes reports and artefacts to out/demo
python3 -m qnxpulse serve           # or explore them in the dashboard
```

Each QNX project contains the four build inputs a port needs to produce:

```
CMakeLists.txt                    targets, C standard, _QNX_SOURCE, link line
cmake/qnx800-toolchain.cmake      qcc/q++ with -V gcc_ntoaarch64le, C++17, find-root path
images/*.build                    mkifs IFS: startup, procnto, secpolpush, slogger2, io-sock, services
secpol/*.pol                      security types, allow_attach, channel connect, abilities
```

`qnxpulse validate examples/` checks all of them, including the cross-file check
between the startup script's `on -T` types and the policy's `type` declarations.

## What the "before" project demonstrates

| Rule | Construct | QNX 8.0 reality |
| --- | --- | --- |
| `QPX101` | `epoll_create1` / `epoll_wait` | no epoll in libc; `select`/`ionotify`, or the qnx-ports epoll |
| `QPX102` | `inotify_init` / `inotify_add_watch` | moved to `libfsnotify.so` + `fsevmgr` package |
| `QPX103`–`QPX105` | `eventfd`, `signalfd`, `timerfd` | channels/pulses, `sigwaitinfo()`, POSIX timers/`TimerTimeout()` |
| `QPX106` | `prctl(PR_SET_NAME)` | `ThreadCtl(_NTO_TCTL_NAME)`, abilities, security policy |
| `QPX109` | `/proc/self/status`, `/sys/class/hwmon/...` | no sysfs; `devctl()` on a device node, `pidin`, syspage |
| `QPX111` | `itoa()` | removed from QNX 8.0 libc — `snprintf()` |
| `QRT201` | `malloc`/`free` per tick | fixed ring allocated at start-up |
| `QRT202` | mutex between threads | `PTHREAD_PRIO_INHERIT` |
| `QRT203` | `usleep(1000)` | absolute `clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME)` |
| `QRT204` | default pthread policy | `SCHED_FIFO` + `PTHREAD_EXPLICIT_SCHED` |
| `QRT205` | `printf` in the loop | `slog2c()` (+ `-l slog2`, `slogger2` in the image) |
| `QB201`–`QB203` | `-pthread`, `-lrt`, C++14 | dropped / folded into libc / C++17 only |
