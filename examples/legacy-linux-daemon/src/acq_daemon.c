/*
 * acq_daemon.c — Linux sensor acquisition daemon (pre-porting reference).
 *
 * Runs on Linux as-is:
 *   timerfd  -> 1 ms sampling tick
 *   epoll    -> one wait for the tick, signals and the wake pipe
 *   signalfd -> SIGTERM/SIGINT as a readable descriptor
 *   eventfd  -> wake-up from the report thread
 *   inotify  -> hot reload of the sensor configuration
 */
#define _GNU_SOURCE
#include "acq_daemon.h"

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/inotify.h>
#include <sys/prctl.h>
#include <sys/signalfd.h>
#include <sys/sysinfo.h>
#include <sys/timerfd.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#include <systemd/sd-daemon.h>

static pthread_mutex_t g_ring_lock = PTHREAD_MUTEX_INITIALIZER;
static ring_t g_ring;
static acq_ctx_t g_ctx;
static int g_sensor_fds[ACQ_MAX_SENSORS];
static int g_sensor_count;

/* ------------------------------------------------------------------ ring */
int acq_ring_push(ring_t *ring, const sample_t *sample)
{
    size_t next = (ring->head + 1) % ACQ_RING_CAPACITY;
    if (next == ring->tail) {
        return -ENOSPC;                     /* drop rather than grow */
    }
    ring->samples[ring->head] = *sample;
    ring->head = next;
    return 0;
}

int acq_ring_pop(ring_t *ring, sample_t *out)
{
    if (ring->tail == ring->head) {
        return -EAGAIN;
    }
    *out = ring->samples[ring->tail];
    ring->tail = (ring->tail + 1) % ACQ_RING_CAPACITY;
    return 0;
}

/* ------------------------------------------------------------- fusion math */
void acq_fuse(const sample_t *in, size_t count, sample_t *out)
{
    double weighted = 0.0;
    double weight_sum = 0.0;

    for (size_t i = 0; i < count; i++) {
        weighted += in[i].value * in[i].quality;
        weight_sum += in[i].quality;
    }
    *out = in[0];
    out->value = weight_sum > 0.0 ? weighted / weight_sum : in[0].value;
}

/* ------------------------------------------------------------- acquisition */
int acq_read_sensor(int fd, uint32_t sensor_id, sample_t *out)
{
    struct timespec now;
    double raw = 0.0;

    if (read(fd, &raw, sizeof raw) != (ssize_t)sizeof raw) {
        return -errno;
    }
    clock_gettime(CLOCK_REALTIME, &now);
    out->sensor_id = sensor_id;
    out->timestamp_ns = (uint64_t)now.tv_sec * 1000000000ull + (uint64_t)now.tv_nsec;
    out->value = raw;
    out->quality = 1.0;
    return 0;
}

/* The 1 kHz acquisition loop: allocates a sample per tick, logs through stdio,
 * and sleeps for a relative period. */
static void *acq_thread(void *arg)
{
    (void)arg;
    sample_t *sample = NULL;
    char text[32];
    int tick = 0;

    prctl(PR_SET_NAME, "acq-sampler");
    gettimeofday(NULL, NULL);

    while (g_ctx.running) {
        sample = malloc(sizeof *sample);
        if (sample == NULL) {
            break;
        }
        if (g_sensor_count > 0) {
            pthread_mutex_lock(&g_ring_lock);
            acq_read_sensor(g_sensor_fds[0], 0, sample);
            acq_ring_push(&g_ring, sample);
            pthread_mutex_unlock(&g_ring_lock);
        }
        printf("tick %s value=%.3f\n", itoa(tick, text, 10), sample->value);
        free(sample);
        tick++;
        usleep(1000);                       /* relative: drifts under load */
    }
    return NULL;
}

/* ------------------------------------------------------------ descriptor setup */
int acq_open_epoll(acq_ctx_t *ctx)
{
    struct epoll_event event;

    ctx->epoll_fd = epoll_create1(EPOLL_CLOEXEC);
    if (ctx->epoll_fd < 0) {
        return -errno;
    }
    ctx->timer_fd = timerfd_create(CLOCK_MONOTONIC, TFD_NONBLOCK | TFD_CLOEXEC);
    event.events = EPOLLIN;
    event.data.fd = ctx->timer_fd;
    epoll_ctl(ctx->epoll_fd, EPOLL_CTL_ADD, ctx->timer_fd, &event);

    ctx->wake_fd = eventfd(0, EFD_NONBLOCK | EFD_CLOEXEC);
    event.data.fd = ctx->wake_fd;
    epoll_ctl(ctx->epoll_fd, EPOLL_CTL_ADD, ctx->wake_fd, &event);

    {
        sigset_t mask;
        sigemptyset(&mask);
        sigaddset(&mask, SIGTERM);
        sigaddset(&mask, SIGINT);
        sigprocmask(SIG_BLOCK, &mask, NULL);
        ctx->signal_fd = signalfd(-1, &mask, SFD_NONBLOCK | SFD_CLOEXEC);
        event.data.fd = ctx->signal_fd;
        epoll_ctl(ctx->epoll_fd, EPOLL_CTL_ADD, ctx->signal_fd, &event);
    }
    return 0;
}

int acq_watch_config(const char *path)
{
    int fd = inotify_init();
    int wd = inotify_add_watch(fd, path, IN_MODIFY | IN_CLOSE_WRITE);

    if (wd < 0) {
        close(fd);
        return -errno;
    }
    return fd;
}

/* ------------------------------------------------------------- host queries */
int acq_read_cpu_count(void)
{
    return get_nprocs();
}

void acq_notify_ready(void)
{
    sd_notify(0, "READY=1");
}

void acq_set_realtime_priority(void)
{
    struct sched_param param = { .sched_priority = 40 };
    nice(-10);
    pthread_setschedparam(pthread_self(), SCHED_FIFO, &param);
}

/* ------------------------------------------------------------------- main */
int main(void)
{
    struct sched_param param = { .sched_priority = 40 };
    pthread_t thread;
    char proc_buf[64];

    printf("acq-daemon starting on %d cpus\n", acq_read_cpu_count());

    /* Linux-only status poke: how many context switches have we had? */
    FILE *stat = fopen("/proc/self/status", "r");
    if (stat != NULL) {
        if (fgets(proc_buf, sizeof proc_buf, stat) == NULL) {
            proc_buf[0] = '\0';
        }
        fclose(stat);
    }

    g_ctx.running = 1;
    if (acq_open_epoll(&g_ctx) != 0) {
        perror("epoll setup");
        return 1;
    }
    g_ctx.config_watch_fd = acq_watch_config("/etc/acq-daemon.conf");

    if (pthread_create(&thread, NULL, acq_thread, NULL) != 0) {
        return 1;
    }
    param.sched_priority = 50;
    pthread_setschedparam(thread, SCHED_FIFO, &param);

    acq_notify_ready();

    for (;;) {
        struct epoll_event events[4];
        int ready = epoll_wait(g_ctx.epoll_fd, events, 4, -1);

        if (ready < 0) {
            if (errno == EINTR) {
                continue;
            }
            break;
        }
        for (int i = 0; i < ready; i++) {
            if (events[i].data.fd == g_ctx.signal_fd) {
                struct signalfd_siginfo info;
                if (read(g_ctx.signal_fd, &info, sizeof info) == (ssize_t)sizeof info) {
                    g_ctx.running = 0;
                }
            } else if (events[i].data.fd == g_ctx.timer_fd) {
                uint64_t expirations = 0;
                if (read(g_ctx.timer_fd, &expirations, sizeof expirations) != (ssize_t)sizeof expirations) {
                    break;
                }
            }
        }
        if (!g_ctx.running) {
            break;
        }
    }

    pthread_join(thread, NULL);
    return 0;
}
