#!/bin/sh
# Run the daemon on a Linux host (before the QNX port).
set -eu

cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j"$(nproc)"

sudo chrt -f 50 ./build/acq-daemon
