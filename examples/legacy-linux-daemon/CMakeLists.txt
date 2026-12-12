cmake_minimum_required(VERSION 3.16)
project(acq-daemon C CXX)

# A typical Linux sensor-acquisition daemon, written the way most of them are:
# epoll + timerfd + signalfd in one loop, systemd notification, /proc and /sys
# pokes, and priorities borrowed from the Linux scheduler.
set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 14)

find_package(Threads REQUIRED)

add_compile_options(-Wall -Wextra -O2 -pthread)

add_executable(acq-daemon
    src/acq_daemon.c
    src/epoll_loop.c
)

target_include_directories(acq-daemon PRIVATE include)
target_link_libraries(acq-daemon PRIVATE
    rt
    pthread
    dl
)

# small C++ helper that renders the nightly report
add_executable(report-gen tools/report_gen.cpp)
target_compile_features(report-gen PRIVATE cxx_std_14)

install(TARGETS acq-daemon DESTINATION /usr/local/bin)
install(FILES packaging/acq-daemon.service DESTINATION /etc/systemd/system)
