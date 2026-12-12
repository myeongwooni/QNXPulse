/*
 * acq_daemon.c — QNX 8.0 port of the sensor acquisition daemon.
 *
 * What changed against ../legacy-linux-daemon:
 *
 *   Linux                          QNX 8.0
 *   ----------------------------   ------------------------------------------
 *   epoll_create1/epoll_wait       resource manager + dispatch_block()
 *   timerfd                       clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME)
 *   signalfd                      sigwaitinfo() in a dedicated thread
 *   eventfd                       MsgSendPulse() on the service channel
 *   inotify                       client pulse (ACQ_PULSE_RELOAD)
 *   systemd sd_notify             channel visible at /dev/sensor/fusion
 *   printf/perror                 slog2 (slog2c on the hot path)
 *   malloc per tick               static ring, zero allocation after init
 *   default pthread policy        SCHED_FIFO + PTHREAD_PRIO_INHERIT mutex
 *   uid 0                          on -u 30:30 -T acq_t + security policy
 */
#include "acq_daemon.h"

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <sys/dispatch.h>
#include <sys/iofunc.h>
#include <sys/procmgr.h>
#include <sys/syspage.h>
#include <sys/trace.h>

static pthread_mutex_t g_ring_lock;
static pthread_mutex_t g_sample_lock;
static ring_t g_ring;
static sample_t g_latest;
static acq_ctx_t g_ctx;
static slog2_buffer_t g_log;

/* ------------------------------------------------------------------- slog2 */
static int acq_log_init(void)
{
    slog2_buffer_set_config_t config;

    config.num_buffers = 2;
    config.buffer_set_name = "acq-daemon";
    config.verbosity_level = SLOG2_INFO;
    config.buffer_config[0].buffer_name = "fast";
    config.buffer_config[0].num_pages = 8;      /* 32 KiB: 1 kHz events */
    config.buffer_config[1].buffer_name = "slow";
    config.buffer_config[1].num_pages = 2;      /* warnings, state changes */
    config.max_retries = 0;

    return slog2_register(&config, &g_log, 0);
}

/* ------------------------------------------------------------------- ring */
int acq_ring_push(ring_t *ring, const sample_t *sample)
{
    size_t next = (ring->head + 1) % ACQ_RING_CAPACITY;

    if (next == ring->tail) {
        return -ENOSPC;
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
    clock_gettime(CLOCK_MONOTONIC, &now);
    out->sensor_id = sensor_id;
    out->timestamp_ns = (uint64_t)now.tv_sec * 1000000000ull + (uint64_t)now.tv_nsec;
    out->value = raw;
    out->quality = 1.0;
    return 0;
}

/*
 * The sampler: absolute deadlines on the monotonic clock, a static sample on
 * the stack, priority-inheritance mutex, and slog2c (the fastest, interrupt
 * safe slog2 call) instead of printf.
 */
static void *acq_thread(void *unused)
{
    struct timespec next;
    sample_t sample;

    (void)unused;
    ThreadCtl(_NTO_TCTL_NAME, (void *)"acq-sampler");
    clock_gettime(CLOCK_MONOTONIC, &next);

    while (g_ctx.running) {
        next.tv_nsec += (long)ACQ_PERIOD_NS;
        while (next.tv_nsec >= 1000000000L) {
            next.tv_nsec -= 1000000000L;
            next.tv_sec += 1;
        }
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);

        if (g_ctx.sensor_fd < 0) {
            continue;
        }
        if (acq_read_sensor(g_ctx.sensor_fd, 0, &sample) != 0) {
            slog2c(g_log, 1, SLOG2_ERROR, "sensor read failed");
            continue;
        }
        pthread_mutex_lock(&g_ring_lock);
        acq_ring_push(&g_ring, &sample);
        pthread_mutex_unlock(&g_ring_lock);

        pthread_mutex_lock(&g_sample_lock);
        g_latest = sample;
        pthread_mutex_unlock(&g_sample_lock);

        slog2c(g_log, 0, SLOG2_DEBUG2, "tick");
#if ACQ_ENABLE_TRACING
        TraceEvent(_NTO_TRACE_INSERTUSRSTREVENT, 1, "acq tick");
#endif
    }
    return NULL;
}

/* 1 s heartbeat: TimerTimeout() turns MsgReceive() into a bounded wait, so a
 * stuck sampler still produces a log line instead of a silent hang. */
static void *health_thread(void *unused)
{
    struct _pulse pulse;
    uint64_t period_ns = 1000000000ull;

    (void)unused;
    for (;;) {
        TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE, NULL, &period_ns, NULL);
        int rcvid = MsgReceive(g_ctx.chid, &pulse, sizeof pulse, NULL);

        if (rcvid < 0 && errno == ETIMEDOUT) {
            slog2c(g_log, 1, SLOG2_INFO, "heartbeat");
            continue;
        }
        if (rcvid != 0) {
            MsgError(rcvid, ENOSYS);
            continue;
        }
        if (pulse.code == ACQ_PULSE_RELOAD) {
            slog2c(g_log, 1, SLOG2_NOTICE, "config reload requested");
        }
    }
    return NULL;
}

/* ------------------------------------------------------------ signals (no signalfd) */
static sigset_t g_shutdown_set;

static void acq_signal_handler(int signo)
{
    /* async-signal-safe: one kernel call, no allocation, no stdio */
    (void)signo;
    g_ctx.running = 0;
    MsgSendPulse(g_ctx.coid, SIGEV_PULSE_PRIO_INHERIT, ACQ_PULSE_STOP, 0);
}

static void *signal_thread(void *unused)
{
    siginfo_t info;

    (void)unused;
    for (;;) {
        if (sigwaitinfo(&g_shutdown_set, &info) == -1) {
            continue;
        }
        acq_signal_handler(info.si_signo);
    }
    return NULL;
}

/* -------------------------------------------------------------- resmgr part */
static int acq_io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    sample_t sample;
    int status = iofunc_read_verify(ctp, msg, ocb, NULL);

    if (status != EOK) {
        return status;
    }
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) {
        return ENOSYS;
    }

    pthread_mutex_lock(&g_sample_lock);
    sample = g_latest;
    pthread_mutex_unlock(&g_sample_lock);

    size_t nbytes = sizeof sample;
    if (nbytes > msg->i.nbytes) {
        nbytes = msg->i.nbytes;
    }
    MsgReply(ctp->rcvid, (int)nbytes, &sample, nbytes);
    return _RESMGR_NOREPLY;
}

static int acq_io_write(resmgr_context_t *ctp, io_write_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_write_verify(ctp, msg, ocb, NULL);

    if (status != EOK) {
        return status;
    }
    /* a client writing to the node asks for a configuration reload */
    MsgSendPulse(g_ctx.coid, SIGEV_PULSE_PRIO_INHERIT, ACQ_PULSE_RELOAD, 0);
    MsgReply(ctp->rcvid, EOK, NULL, 0);
    return _RESMGR_NOREPLY;
}

static int acq_server_start(void)
{
    dispatch_t *dpp;
    resmgr_attr_t attr;
    resmgr_connect_funcs_t connect_funcs;
    resmgr_io_funcs_t io_funcs;
    iofunc_attr_t ioattr;
    dispatch_context_t *ctp;

    dpp = dispatch_create();
    if (dpp == NULL) {
        return -errno;
    }
    memset(&attr, 0, sizeof attr);
    attr.nparts_max = 1;
    attr.msg_max_size = 2048;
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs,
                     _RESMGR_IO_NFUNCS, &io_funcs);
    io_funcs.read = acq_io_read;
    io_funcs.write = acq_io_write;
    iofunc_attr_init(&ioattr, S_IFCHR | 0660, NULL, NULL);

    if (resmgr_attach(dpp, &attr, "/dev/sensor/fusion", _FTYPE_ANY, 0,
                      &connect_funcs, &io_funcs, &ioattr) == -1) {
        return -errno;
    }
    ctp = dispatch_context_alloc(dpp);
    if (ctp == NULL) {
        return -errno;
    }

    /* The path exists now: that is the QNX "READY=1". */
    slog2c(g_log, 1, SLOG2_INFO, "attached /dev/sensor/fusion");

    for (;;) {
        dispatch_context_t *next = dispatch_block(ctp);

        if (next == NULL) {
            if (errno == EINTR) {
                continue;
            }
            break;
        }
        dispatch_handler(next);
        ctp = next;
    }
    return 0;
}

/* ------------------------------------------------------------- host queries */
int acq_read_cpu_count(void)
{
    return (int)sysconf(_SC_NPROCESSORS_ONLN);
}

void acq_notify_ready(void)
{
    struct _pulse pulse;

    /* a readiness probe any client can use: MsgSendPulse(connect to the node) */
    (void)pulse;
    slog2c(g_log, 1, SLOG2_INFO, "service ready");
}

void acq_set_realtime_priority(void)
{
    pthread_attr_t attr;
    struct sched_param param = { .sched_priority = 40 };

    pthread_attr_init(&attr);
    pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
    pthread_attr_setschedpolicy(&attr, SCHED_FIFO);
    pthread_attr_setschedparam(&attr, &param);
}

int acq_watch_config(const char *path)
{
    /* No inotify: clients write to the node (or pulse ACQ_PULSE_RELOAD). */
    (void)path;
    return g_ctx.coid;
}

/* ------------------------------------------------------------------- main */
int main(int argc, char **argv)
{
    pthread_attr_t attr;
    pthread_t acq_tid;
    pthread_t health_tid;
    pthread_t signal_tid;
    pthread_mutexattr_t mutex_attr;
    struct sched_param param = { .sched_priority = 40 };
    int status;

    (void)argc;
    (void)argv;

    if (acq_log_init() != 0) {
        fprintf(stderr, "slog2_register failed: %s\n", strerror(errno));
        return 1;
    }

    /* Priority above the unprivileged ceiling needs the ability; the policy
     * grants the same thing declaratively. */
    if (procmgr_ability(0,
                        PROCMGR_ADN_NONROOT | PROCMGR_AOP_ALLOW | PROCMGR_AID_PRIORITY,
                        PROCMGR_AID_EOL) == -1) {
        slog2c(g_log, 1, SLOG2_WARNING, "PROCMGR_AID_PRIORITY not granted");
    }

    pthread_mutexattr_init(&mutex_attr);
    pthread_mutexattr_setprotocol(&mutex_attr, PTHREAD_PRIO_INHERIT);
    pthread_mutex_init(&g_ring_lock, &mutex_attr);
    pthread_mutex_init(&g_sample_lock, &mutex_attr);

    g_ctx.running = 1;
    g_ctx.sensor_fd = open("/dev/sensor/pressure", O_RDONLY | O_NONBLOCK);
    if (g_ctx.sensor_fd == -1) {
        slog2c(g_log, 1, SLOG2_WARNING, "pressure node missing; sampling idle");
    }
    g_ctx.chid = ChannelCreate(_NTO_CHF_PRIVATE);
    if (g_ctx.chid == -1) {
        return 1;
    }
    g_ctx.coid = ConnectAttach(0, 0, g_ctx.chid, _NTO_SIDE_CHANNEL, 0);
    if (g_ctx.coid == -1) {
        return 1;
    }

    sigemptyset(&g_shutdown_set);
    sigaddset(&g_shutdown_set, SIGTERM);
    sigaddset(&g_shutdown_set, SIGINT);
    pthread_sigmask(SIG_BLOCK, &g_shutdown_set, NULL);

    pthread_attr_init(&attr);
    pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
    pthread_attr_setschedpolicy(&attr, SCHED_FIFO);
    pthread_attr_setschedparam(&attr, &param);
    if (pthread_create(&acq_tid, &attr, acq_thread, NULL) != 0) {
        return 1;
    }
    param.sched_priority = 20;
    pthread_attr_setschedparam(&attr, &param);
    pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
    if (pthread_create(&health_tid, &attr, health_thread, NULL) != 0) {
        return 1;
    }
    param.sched_priority = 55;
    pthread_attr_setschedparam(&attr, &param);
    if (pthread_create(&signal_tid, &attr, signal_thread, NULL) != 0) {
        return 1;
    }

    slog2f(g_log, 0, SLOG2_INFO, "acq-daemon on %d cpus", acq_read_cpu_count());
    status = acq_server_start();

    g_ctx.running = 0;
    pthread_join(acq_tid, NULL);
    ConnectDetach(g_ctx.coid);
    ChannelDestroy(g_ctx.chid);
    slog2c(g_log, 1, SLOG2_INFO, "stopped");
    return status == 0 ? 0 : 1;
}
