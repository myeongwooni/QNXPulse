/*
 * epoll_loop.c — the readiness loop that was split out "for clarity".
 * Shows the same Linux assumptions in a second translation unit.
 */
#define _GNU_SOURCE
#include "acq_daemon.h"

#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/ioctl.h>
#include <unistd.h>

static int read_hwmon_temp(double *celsius)
{
    /* /sys is the Linux hardware interface: hwmon, thermal zones, gpio, … */
    FILE *file = fopen("/sys/class/hwmon/hwmon0/temp1_input", "r");
    long milli = 0;

    if (file == NULL) {
        return -errno;
    }
    if (fscanf(file, "%ld", &milli) != 1) {
        fclose(file);
        return -EIO;
    }
    fclose(file);
    *celsius = (double)milli / 1000.0;
    return 0;
}

int acq_wait_ready(int epoll_fd, int timeout_ms)
{
    struct epoll_event event;
    int ready = epoll_wait(epoll_fd, &event, 1, timeout_ms);

    if (ready < 0) {
        return -errno;
    }
    return ready;
}

int acq_kick(int wake_fd)
{
    uint64_t one = 1;
    return (int)write(wake_fd, &one, sizeof one);
}

void acq_log_temperature(void)
{
    double celsius = 0.0;

    if (read_hwmon_temp(&celsius) == 0) {
        char text[24];
        fprintf(stderr, "board temperature %s C\n", itoa((int)celsius, text, 10));
    }
}
