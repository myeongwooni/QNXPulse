# ---------------------------------------------------------------------------
# QNX SDP 8.0 toolchain file — sensor-fusion-node
#
#   source $QNX_SDP/qnxsdp-env.sh          # exports QNX_TARGET / QNX_HOST / PATH
#   cmake -B build -DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake
#   cmake --build build
#
# qcc selects the compiler configuration with -V; the QNX SDP 8.0 reference
# lists gcc_ntoaarch64le / gcc_ntoaarch64le_cxx and gcc_ntox86_64.
# ---------------------------------------------------------------------------

set(CMAKE_SYSTEM_NAME QNX)
set(CMAKE_SYSTEM_VERSION 8.0)
set(CMAKE_SYSTEM_PROCESSOR aarch64)
set(QNX_ARCH aarch64le)

if(NOT DEFINED ENV{QNX_TARGET})
    message(FATAL_ERROR "QNX_TARGET is not set. Run 'source $QNX_SDP/qnxsdp-env.sh' first.")
endif()
if(NOT DEFINED ENV{QNX_HOST})
    message(FATAL_ERROR "QNX_HOST is not set. Run 'source $QNX_SDP/qnxsdp-env.sh' first.")
endif()

set(QNX_TARGET $ENV{QNX_TARGET})
set(QNX_HOST   $ENV{QNX_HOST})

find_program(QCC_EXECUTABLE qcc HINTS $ENV{QNX_HOST}/usr/bin REQUIRED)
find_program(QPP_EXECUTABLE q++ HINTS $ENV{QNX_HOST}/usr/bin REQUIRED)
set(CMAKE_C_COMPILER   ${QCC_EXECUTABLE})
set(CMAKE_CXX_COMPILER ${QPP_EXECUTABLE})
set(CMAKE_ASM_COMPILER ${QCC_EXECUTABLE})

set(QNX_QCC_TARGET     gcc_ntoaarch64le)
set(QNX_QCC_TARGET_CXX gcc_ntoaarch64le_cxx)

set(CMAKE_C_FLAGS_INIT   "-Vgcc_ntoaarch64le -D_QNX_SOURCE")
set(CMAKE_CXX_FLAGS_INIT "-Vgcc_ntoaarch64le_cxx -D_QNX_SOURCE")

set(CMAKE_CXX_STANDARD 17 CACHE STRING "")
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

set(CMAKE_FIND_ROOT_PATH ${QNX_TARGET})
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)

set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
