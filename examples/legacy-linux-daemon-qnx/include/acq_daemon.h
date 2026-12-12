/*
 * acq_daemon.h — QNX 8.0 port of the acquisition daemon.
 *
 * The Linux version's epoll/timerfd/signalfd/eventfd set is replaced by one
 * QNX channel: the sampler blocks in MsgReceive() and the kernel arms the
 * timeout with TimerTimeout(), so readiness, timing and IPC are one object
 * instead of four descriptors.
 */
#ifndef ACQ_DAEMON_H
#define ACQ_DAEMON_H

#include <stdint.h>
#include <stddef.h>
#include <sys/neutrino.h>
#include <sys/slog2.h>

#define ACQ_RING_CAPACITY   1024
#define ACQ_PERIOD_NS       1000000ull      /* 1 ms, expressed as nanoseconds */
#define ACQ_MAX_SENSORS     8

#define ACQ_PULSE_TICK      0x01
#define ACQ_PULSE_STOP      0x02
#define ACQ_PULSE_RELOAD    0x03

#define ACQ_ENABLE_TRACING  1               /* keep TraceEvent hooks for the SAT */

typedef struct {
    uint32_t sensor_id;
    uint64_t timestamp_ns;
    double value;
    double quality;
} sample_t;

typedef struct {
    sample_t samples[ACQ_RING_CAPACITY];
    size_t head;
    size_t tail;
} ring_t;

typedef struct {
    int chid;
    int coid;
    int sensor_fd;
    volatile int running;
} acq_ctx_t;

int  acq_ring_push(ring_t *ring, const sample_t *sample);
int  acq_ring_pop(ring_t *ring, sample_t *out);
void acq_fuse(const sample_t *in, size_t count, sample_t *out);
int  acq_read_sensor(int fd, uint32_t sensor_id, sample_t *out);
int  acq_watch_config(const char *path);
int  acq_read_cpu_count(void);
void acq_notify_ready(void);

#endif /* ACQ_DAEMON_H */
