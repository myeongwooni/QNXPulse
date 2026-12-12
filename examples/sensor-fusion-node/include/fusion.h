/*
 * fusion.h — sensor fusion node (QNX 8.0 target project).
 *
 * The node is deliberately small but real: a single-producer/single-consumer
 * ring carries IMU frames from the acquisition thread to the fusion thread
 * without a lock, and the fused attitude is published as a resource-manager
 * node at /dev/sensor/fusion so any process on the system can read it.
 */
#ifndef FUSION_H
#define FUSION_H

#include <stdint.h>
#include <stddef.h>

#include <devctl.h>
#include <sys/dcmd_misc.h>

#define FUSION_RING_SIZE   256          /* power of two */
#define FUSION_PERIOD_NS   1000000ull   /* 1 kHz */

typedef struct {
    float    accel[3];
    float    gyro[3];
    uint64_t timestamp_ns;
} imu_frame_t;

typedef struct {
    float    roll;
    float    pitch;
    float    yaw;
    float    confidence;
    uint64_t timestamp_ns;
    uint32_t frames;
} attitude_t;

typedef struct {
    imu_frame_t      frames[FUSION_RING_SIZE];
    volatile uint32_t head;
    volatile uint32_t tail;
    uint64_t         dropped;
} spsc_ring_t;

/* Device-control commands the node answers (client side uses the same header). */
#define DCMD_FUSION_GET    __DIOTF(_DCMD_MISC, 0x0f01, attitude_t)
#define DCMD_FUSION_RATE   __DIOTF(_DCMD_MISC, 0x0f02, uint32_t)

/* Minimal message protocol of the IMU publisher this node consumes. */
typedef struct {
    uint32_t samples;
} imu_request_t;

typedef struct {
    imu_frame_t frame;
} imu_reply_t;

void fusion_init(spsc_ring_t *ring);
int  fusion_push(spsc_ring_t *ring, const imu_frame_t *frame);
int  fusion_pop(spsc_ring_t *ring, imu_frame_t *frame);
void fusion_step(const imu_frame_t *frame, float dt_seconds, attitude_t *out);
uint32_t fusion_rate_hz(void);

#endif /* FUSION_H */
