cmake_minimum_required(VERSION 3.16)
project(acq-daemon C)

# QNX SDP 8.0 cross build.
#
#   source $QNX_SDP/qnxsdp-env.sh
#   cmake -B build -DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake
#   cmake --build build
#   ../scripts/build-image.sh          # mkifs -> build/acq-daemon.ifs
if(NOT CMAKE_SYSTEM_NAME STREQUAL "QNX")
    message(FATAL_ERROR "Configure with -DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake")
endif()

set(CMAKE_C_STANDARD 17)
set(CMAKE_C_STANDARD_REQUIRED ON)

add_executable(acq-daemon src/acq_daemon.c)

target_include_directories(acq-daemon PRIVATE include)
target_compile_definitions(acq-daemon PRIVATE _QNX_SOURCE=1)
target_compile_options(acq-daemon PRIVATE -Wall -Wextra -O2)

# socket = io-sock's libsocket.so, slog2 = libslog2.so. Threads, timers and
# dlopen() are part of libc on QNX, so there is no -lpthread/-lrt/-ldl here.
target_link_libraries(acq-daemon PRIVATE socket slog2 m)
