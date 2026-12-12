/*
 * fusion.c — lock-free ring and the attitude integrator.
 *
 * No allocation, no locks, no floating-point surprises: this file runs in both
 * the acquisition thread and the fusion thread, so it must be deterministic.
 */
#include "fusion.h"

#include <string.h>

void fusion_init(spsc_ring_t *ring)
{
    memset(ring, 0, sizeof *ring);
}

int fusion_push(spsc_ring_t *ring, const imu_frame_t *frame)
{
    uint32_t head = __atomic_load_n(&ring->head, __ATOMIC_RELAXED);
    uint32_t next = (head + 1u) & (FUSION_RING_SIZE - 1u);

    if (next == __atomic_load_n(&ring->tail, __ATOMIC_ACQUIRE)) {
        ring->dropped++;
        return -1;                          /* full: drop the newest frame */
    }
    ring->frames[head] = *frame;
    __atomic_store_n(&ring->head, next, __ATOMIC_RELEASE);
    return 0;
}

int fusion_pop(spsc_ring_t *ring, imu_frame_t *frame)
{
    uint32_t tail = __atomic_load_n(&ring->tail, __ATOMIC_RELAXED);

    if (tail == __atomic_load_n(&ring->head, __ATOMIC_ACQUIRE)) {
        return -1;                          /* empty */
    }
    *frame = ring->frames[tail];
    __atomic_store_n(&ring->tail, (tail + 1u) & (FUSION_RING_SIZE - 1u), __ATOMIC_RELEASE);
    return 0;
}

/*
 * Complementary filter: gyro integration for the fast part, accelerometer for
 * the slow correction. 0.98 is the usual blend at 1 kHz.
 */
void fusion_step(const imu_frame_t *frame, float dt_seconds, attitude_t *out)
{
    const float alpha = 0.98f;
    float accel_roll;
    float accel_pitch;

    accel_roll = frame->accel[1] != 0.0f || frame->accel[2] != 0.0f
        ? (float)((180.0 / 3.14159265358979) *
                  __builtin_atan2((double)frame->accel[1], (double)frame->accel[2]))
        : 0.0f;
    accel_pitch = (float)((180.0 / 3.14159265358979) *
                          __builtin_atan2((double)-frame->accel[0],
                                          (double)__builtin_sqrt(
                                              (double)(frame->accel[1] * frame->accel[1]) +
                                              (double)(frame->accel[2] * frame->accel[2]))));

    out->roll = alpha * (out->roll + frame->gyro[0] * dt_seconds) + (1.0f - alpha) * accel_roll;
    out->pitch = alpha * (out->pitch + frame->gyro[1] * dt_seconds) + (1.0f - alpha) * accel_pitch;
    out->yaw += frame->gyro[2] * dt_seconds;
    out->timestamp_ns = frame->timestamp_ns;
    out->frames++;
    out->confidence = out->confidence + 0.02f < 1.0f ? out->confidence + 0.02f : 1.0f;
}

uint32_t fusion_rate_hz(void)
{
    return (uint32_t)(1000000000ull / FUSION_PERIOD_NS);
}
