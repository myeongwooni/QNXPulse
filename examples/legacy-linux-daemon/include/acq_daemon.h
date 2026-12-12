/*
 * acq_daemon.h — Linux sensor acquisition daemon (pre-porting reference).
 *
 * This is the "before" side of the QNXPulse migration example. It is written
 * the way a Linux service normally is, not as a strawman: epoll for readiness,
 * timerfd for the sampling period, signalfd for shutdown, systemd for service
 * notification. Every construct the QNX 8.0 rule set flags is here on purpose.
 */
#ifndef ACQ_DAEMON_H
#define ACQ_DAEMON_H

#include <stdint.h>
#include <stddef.h>

#define ACQ_RING_CAPACITY   1024
#define ACQ_PERIOD_NS       1000000LL   /* 1 ms */
#define ACQ_MAX_SENSORS     8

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
    int epoll_fd;
    int timer_fd;
    int signal_fd;
    int wake_fd;
    int config_watch_fd;
    volatile int running;
} acq_ctx_t;

int  acq_ring_push(ring_t *ring, const sample_t *sample);
int  acq_ring_pop(ring_t *ring, sample_t *out);
void acq_fuse(const sample_t *in, size_t count, sample_t *out);
int  acq_read_sensor(int fd, uint32_t sensor_id, sample_t *out);
int  acq_open_epoll(acq_ctx_t *ctx);
int  acq_watch_config(const char *path);
void acq_notify_ready(void);
int  acq_read_cpu_count(void);
void acq_set_realtime_priority(void);

#endif /* ACQ_DAEMON_H */
