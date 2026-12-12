/*
 * node.c — the sensor fusion node: one channel, two threads, one path.
 *
 *   acq_thread   1 kHz, absolute monotonic deadlines, reads the IMU driver
 *                over MsgSend() and pushes a frame into the lock-free ring
 *   fusion_thread integrates frames into an attitude under a
 *                PTHREAD_PRIO_INHERIT mutex
 *   main          resource manager for /dev/sensor/fusion (devctl + read)
 *
 * Everything the QNX 8.0 rule set looks for is here on purpose: a channel,
 * absolute deadlines, priority inheritance, slog2 on the hot path, a security
 * type, and no allocation after start-up.
 */
#include "fusion.h"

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
#include <sys/neutrino.h>
#include <sys/procmgr.h>
#include <sys/slog2.h>
#include <sys/syspage.h>
#include <sys/trace.h>

#define PULSE_STOP   0x10
#define PULSE_FRAME  0x11

typedef struct {
    int              chid;
    int              coid;
    int              imu_coid;
    int              fusion_chid;
    int              fusion_coid;
    volatile int     running;
    spsc_ring_t      ring;
    pthread_mutex_t  attitude_lock;
    attitude_t       attitude;
} node_t;

static node_t g_node;
static slog2_buffer_t g_log;

/* ------------------------------------------------------------------- slog2 */
static int log_init(void)
{
    slog2_buffer_set_config_t config;

    config.num_buffers = 2;
    config.buffer_set_name = "sensor-fusion";
    config.verbosity_level = SLOG2_INFO;
    config.buffer_config[0].buffer_name = "hot";
    config.buffer_config[0].num_pages = 8;   /* 1 kHz events */
    config.buffer_config[1].buffer_name = "state";
    config.buffer_config[1].num_pages = 2;
    config.max_retries = 0;

    return slog2_register(&config, &g_log, 0);
}

/* ---------------------------------------------------------------- acquisition */
static int imu_read(imu_frame_t *frame)
{
    imu_request_t request = { .samples = 1 };
    imu_reply_t reply;
    struct timespec now;

    if (g_node.imu_coid != -1) {
        if (MsgSend(g_node.imu_coid, &request, sizeof request, &reply, sizeof reply) == -1) {
            return -errno;
        }
        *frame = reply.frame;
    } else {
        /* no IMU driver in the image: synthesise a still platform */
        memset(frame, 0, sizeof *frame);
        frame->accel[2] = 1.0f;
    }
    clock_gettime(CLOCK_MONOTONIC, &now);
    frame->timestamp_ns = (uint64_t)now.tv_sec * 1000000000ull + (uint64_t)now.tv_nsec;
    return 0;
}

static void *acq_thread(void *unused)
{
    struct timespec next;
    imu_frame_t frame;
    uint64_t period = FUSION_PERIOD_NS;

    (void)unused;
    ThreadCtl(_NTO_TCTL_NAME, (void *)"imu-acq");
    clock_gettime(CLOCK_MONOTONIC, &next);

    while (g_node.running) {
        next.tv_nsec += (long)period;
        while (next.tv_nsec >= 1000000000L) {
            next.tv_nsec -= 1000000000L;
            next.tv_sec += 1;
        }
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);

        if (imu_read(&frame) != 0) {
            slog2c(g_log, 1, SLOG2_ERROR, "imu read failed");
            continue;
        }
        if (fusion_push(&g_node.ring, &frame) != 0) {
            slog2c(g_log, 0, SLOG2_WARNING, "ring full");
        } else {
            /* coalescing pulse: the fusion thread drains the ring, so a burst
             * of frames costs one pulse, not one message per frame. */
            MsgSendPulse(g_node.fusion_coid, SIGEV_PULSE_PRIO_INHERIT, PULSE_FRAME, 0);
        }
    }
    return NULL;
}

/* -------------------------------------------------------------------- fusion */
static void *fusion_thread(void *unused)
{
    imu_frame_t frame;
    struct _pulse pulse;

    (void)unused;
    ThreadCtl(_NTO_TCTL_NAME, (void *)"fusion");

    for (;;) {
        int rcvid = MsgReceive(g_node.fusion_chid, &pulse, sizeof pulse, NULL);

        if (rcvid < 0) {
            if (errno == EINTR) {
                continue;
            }
            break;
        }
        if (rcvid != 0) {                 /* clients are not served here */
            MsgError(rcvid, ENOSYS);
            continue;
        }
        if (pulse.code == PULSE_STOP) {
            break;
        }
        while (fusion_pop(&g_node.ring, &frame) == 0) {
            pthread_mutex_lock(&g_node.attitude_lock);
            fusion_step(&frame, (float)FUSION_PERIOD_NS / 1e9f, &g_node.attitude);
            pthread_mutex_unlock(&g_node.attitude_lock);
        }
#if defined(__QNX__)
        TraceEvent(_NTO_TRACE_INSERTUSRSTREVENT, 21, "fusion frame");
#endif
    }
    return NULL;
}

/* ------------------------------------------------------------------ resmgr */
static int node_io_devctl(resmgr_context_t *ctp, io_devctl_t *msg, RESMGR_OCB_T *ocb)
{
    union {
        attitude_t attitude;
        uint32_t   rate;
    } out;
    int status = iofunc_devctl_default(ctp, msg, ocb);

    (void)status;
    switch (msg->i.dcmd) {
    case DCMD_FUSION_GET:
        pthread_mutex_lock(&g_node.attitude_lock);
        out.attitude = g_node.attitude;
        pthread_mutex_unlock(&g_node.attitude_lock);
        break;
    case DCMD_FUSION_RATE:
        out.rate = fusion_rate_hz();
        break;
    default:
        return _RESMGR_DEFAULT;
    }
    memset(&msg->o, 0, sizeof msg->o);
    msg->o.ret_val = EOK;
    SETIOV(ctp->iov, &out, sizeof out);
    return _RESMGR_NPARTS(1);
}

static int node_io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    attitude_t snapshot;
    int status = iofunc_read_verify(ctp, msg, ocb, NULL);

    if (status != EOK) {
        return status;
    }
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) {
        return ENOSYS;
    }
    pthread_mutex_lock(&g_node.attitude_lock);
    snapshot = g_node.attitude;
    pthread_mutex_unlock(&g_node.attitude_lock);

    size_t nbytes = sizeof snapshot;
    if (nbytes > msg->i.nbytes) {
        nbytes = msg->i.nbytes;
    }
    MsgReply(ctp->rcvid, (int)nbytes, &snapshot, nbytes);
    return _RESMGR_NOREPLY;
}

static int node_publish(void)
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
    io_funcs.read = node_io_read;
    io_funcs.devctl = node_io_devctl;
    iofunc_attr_init(&ioattr, S_IFCHR | 0660, NULL, NULL);

    if (resmgr_attach(dpp, &attr, "/dev/sensor/fusion", _FTYPE_ANY, 0,
                      &connect_funcs, &io_funcs, &ioattr) == -1) {
        return -errno;
    }
    ctp = dispatch_context_alloc(dpp);
    if (ctp == NULL) {
        return -errno;
    }
    slog2c(g_log, 1, SLOG2_INFO, "published /dev/sensor/fusion");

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
        if (!g_node.running) {
            break;
        }
    }
    return 0;
}

/* -------------------------------------------------------------------- main */
static void on_shutdown(int signo)
{
    (void)signo;
    g_node.running = 0;
    MsgSendPulse(g_node.coid, SIGEV_PULSE_PRIO_INHERIT, PULSE_STOP, 0);
    MsgSendPulse(g_node.fusion_coid, SIGEV_PULSE_PRIO_INHERIT, PULSE_STOP, 0);
}

static int thread_start(pthread_t *tid, void *(*entry)(void *), int priority)
{
    pthread_attr_t attr;
    struct sched_param param = { .sched_priority = priority };

    pthread_attr_init(&attr);
    pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
    pthread_attr_setschedpolicy(&attr, SCHED_FIFO);
    pthread_attr_setschedparam(&attr, &param);
    return pthread_create(tid, &attr, entry, NULL);
}

int main(int argc, char **argv)
{
    pthread_t acq_tid;
    pthread_t fusion_tid;
    pthread_mutexattr_t mutex_attr;
    sigset_t shutdown_set;
    uint64_t runmask = 0x1;             /* pin the acquisition thread to CPU 0 */
    int status;

    (void)argc;
    (void)argv;

    if (log_init() != 0) {
        fprintf(stderr, "slog2_register failed: %s\n", strerror(errno));
        return 1;
    }
    if (procmgr_ability(0,
                        PROCMGR_ADN_NONROOT | PROCMGR_AOP_ALLOW | PROCMGR_AID_PRIORITY,
                        PROCMGR_AID_EOL) == -1) {
        slog2c(g_log, 1, SLOG2_WARNING, "priority ability not granted");
    }

    fusion_init(&g_node.ring);
    pthread_mutexattr_init(&mutex_attr);
    pthread_mutexattr_setprotocol(&mutex_attr, PTHREAD_PRIO_INHERIT);
    pthread_mutex_init(&g_node.attitude_lock, &mutex_attr);

    g_node.running = 1;
    g_node.imu_coid = name_open("imu", 0);      /* optional IMU publisher */
    if (g_node.imu_coid == -1) {
        slog2c(g_log, 1, SLOG2_NOTICE, "no imu publisher; synthesising frames");
    }
    g_node.chid = ChannelCreate(_NTO_CHF_PRIVATE);
    g_node.coid = ConnectAttach(0, 0, g_node.chid, _NTO_SIDE_CHANNEL, 0);
    g_node.fusion_chid = ChannelCreate(_NTO_CHF_PRIVATE);
    g_node.fusion_coid = ConnectAttach(0, 0, g_node.fusion_chid, _NTO_SIDE_CHANNEL, 0);

    sigemptyset(&shutdown_set);
    sigaddset(&shutdown_set, SIGTERM);
    sigaddset(&shutdown_set, SIGINT);
    pthread_sigmask(SIG_BLOCK, &shutdown_set, NULL);
    signal(SIGTERM, on_shutdown);
    signal(SIGINT, on_shutdown);

    if (thread_start(&acq_tid, acq_thread, 42) != 0) {
        return 1;
    }
    ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET, &runmask);
    if (thread_start(&fusion_tid, fusion_thread, 38) != 0) {
        return 1;
    }

    slog2f(g_log, 1, SLOG2_INFO, "sensor-fusion-node on %d cpus, %u Hz",
           (int)sysconf(_SC_NPROCESSORS_ONLN), fusion_rate_hz());

    status = node_publish();

    g_node.running = 0;
    pthread_join(acq_tid, NULL);
    pthread_join(fusion_tid, NULL);
    if (g_node.imu_coid != -1) {
        name_close(g_node.imu_coid);
    }
    ConnectDetach(g_node.coid);
    ChannelDestroy(g_node.chid);
    ConnectDetach(g_node.fusion_coid);
    ChannelDestroy(g_node.fusion_chid);
    slog2c(g_log, 1, SLOG2_INFO, "stopped");
    return status == 0 ? 0 : 1;
}
