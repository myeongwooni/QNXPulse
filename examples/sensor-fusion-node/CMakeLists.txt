cmake_minimum_required(VERSION 3.16)
project(sensor-fusion-node C)

# QNX SDP 8.0 target project.
#
#   source $QNX_SDP/qnxsdp-env.sh
#   cmake -B build -DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake
#   cmake --build build
if(NOT CMAKE_SYSTEM_NAME STREQUAL "QNX")
    message(FATAL_ERROR "Configure with -DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake")
endif()

set(CMAKE_C_STANDARD 17)
set(CMAKE_C_STANDARD_REQUIRED ON)

add_library(fusion STATIC src/fusion.c)
target_include_directories(fusion PUBLIC include)
target_compile_definitions(fusion PUBLIC _QNX_SOURCE=1)
target_compile_options(fusion PRIVATE -Wall -Wextra -O2)

add_executable(sensor-fusion-node src/node.c)
target_link_libraries(sensor-fusion-node PRIVATE fusion socket slog2 m)
target_compile_options(sensor-fusion-node PRIVATE -Wall -Wextra -O2 -fno-omit-frame-pointer)

add_executable(sensor-probe tools/sensor_probe.c)
target_link_libraries(sensor-probe PRIVATE fusion socket m)

# The image build lives in scripts/build-image.sh (mkifs + secpolcompile).
add_custom_target(image
    COMMAND ${CMAKE_COMMAND} -E echo "run ../scripts/build-image.sh from a qnxsdp-env shell"
    DEPENDS sensor-fusion-node sensor-probe)
