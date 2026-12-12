/*
 * sensor_probe.c — a small client for /dev/sensor/fusion.
 *
 * Shows the QNX 8.0 readiness idiom: ionotify() arms the resource manager,
 * MsgRegisterEvent() binds the event to the file descriptor, and the process
 * then blocks until a new attitude is available — the same role epoll plays on
 * Linux, but expressed with QNX messaging (select/poll/ionotify all ride on the
 * same IO_NOTIFY message).
 */
#include "fusion.h"

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include <sys/neutrino.h>

int main(int argc, char **argv)
{
    const char *path = argc > 1 ? argv[1] : "/dev/sensor/fusion";
    struct sigevent event;
    attitude_t attitude;
    uint32_t rate = 0;
    int fd;

    fd = open(path, O_RDONLY);
    if (fd == -1) {
        fprintf(stderr, "open %s: %s\n", path, strerror(errno));
        return 1;
    }

    if (devctl(fd, DCMD_FUSION_RATE, &rate, sizeof rate, NULL) == EOK) {
        printf("node rate: %u Hz\n", rate);
    }

    SIGEV_SIGNAL_INIT(&event, SIGUSR1);
    if (ionotify(fd, _NOTIFY_ACTION_POLLARM, _NOTIFY_COND_INPUT, &event) == -1) {
        fprintf(stderr, "ionotify: %s\n", strerror(errno));
    } else if (MsgRegisterEvent(&event, fd) == -1) {
        fprintf(stderr, "MsgRegisterEvent: %s\n", strerror(errno));
    }

    for (int i = 0; i < 5; i++) {
        sigset_t set;
        int signo;

        /* wait for the readiness event, then read one snapshot */
        sigemptyset(&set);
        sigaddset(&set, SIGUSR1);
        sigwait(&set, &signo);

        if (read(fd, &attitude, sizeof attitude) == (ssize_t)sizeof attitude) {
            printf("roll %8.3f  pitch %8.3f  yaw %8.3f  frames %u\n",
                   (double)attitude.roll, (double)attitude.pitch,
                   (double)attitude.yaw, attitude.frames);
        }
        ionotify(fd, _NOTIFY_ACTION_POLLARM, _NOTIFY_COND_INPUT, &event);
    }

    close(fd);
    return 0;
}
