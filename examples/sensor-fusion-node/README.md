# sensor-fusion-node — QNX 8.0 real-time target project

A 1 kHz IMU fusion node written for QNX SDP 8.0, and the reference input for
QNXPulse: the tool scans this tree, reports **100/100** and generates the same
buildfile, policy and toolchain file you see committed here.

```
3 threads   acq (SCHED_FIFO 42) → lock-free SPSC ring → fusion (38) → resmgr
1 channel   /dev/sensor/fusion  (devctl + read)
0 allocs    every buffer is static; the ring is fixed at 256 frames
```

## Why QNX (and not Linux) for this node

The acquisition loop must produce a sample every **1.000 ms** with bounded
jitter. On QNX the wait is a kernel timer against an absolute monotonic
deadline, the hand-off to the fusion thread is a pulse (one kernel call, no
descriptor wake-up), and priority inheritance bounds the time the high-priority
sampler can be delayed by the low-priority publisher. On Linux the same design
needs `timerfd` + `epoll` + `eventfd`, and the priority ceiling is still best
effort under CFS.

## Build

```sh
source $QNX_SDP/qnxsdp-env.sh
cmake -B build -DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake
cmake --build build

secpolcompile -o secpol.bin secpol/sensor-fusion-node.pol
mkifs -v images/sensor-fusion-node.build build/sensor-fusion-node.ifs
```

* QNX version: **SDP 8.0** (QNX OS 8.0), `procnto-smp-instr`
* Target: **QEMU aarch64** (`mkqnximage --type=qemu --arch=aarch64le`), also
  builds for Raspberry Pi 5 with the matching BSP startup
* Toolchain: **qcc -V gcc_ntoaarch64le** (C17, `_QNX_SOURCE`)

## Run

```sh
mkdir -p qnx-vm && cd qnx-vm
mkqnximage --type=qemu --arch=aarch64le --build --run
```

Then, on the target console:

```sh
pidin ar | grep sensor-fusion      # 3 threads, priorities 42 / 38
sensor-probe                       # ionotify() + 5 attitude samples
slog2info -w | grep fusion         # live slog2 stream
```

Because the kernel is the instrumented one, the same run can be captured with
the System Analysis Toolkit (`tracelogger`, then `QNX_IDE`/`momentics` on the
host) and the `TraceEvent()` markers show up on the timeline next to kernel
events.

## Files

```
CMakeLists.txt                    fusion library + node + probe
cmake/qnx800-toolchain.cmake      qcc/q++, -V gcc_ntoaarch64le, C++17, _QNX_SOURCE
images/sensor-fusion-node.build   procnto-smp-instr, secpolpush, io-sock, service
secpol/sensor-fusion-node.pol     types, allow_attach, channel connect, priority
src/fusion.c                      lock-free ring + complementary filter
src/node.c                        channel/pulse threads + resource manager
tools/sensor_probe.c              ionotify() client
```
