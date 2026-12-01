#include <stdint.h>
#include <stdio.h>
#include <string.h>

/** Fixture version of the public NVML utilization structure. */
typedef struct {
    unsigned int gpu;
    unsigned int memory;
} Utilization;

/** Fixture version of the public NVML memory structure. */
typedef struct {
    unsigned long long total;
    unsigned long long free;
    unsigned long long used;
} Memory;

/** Reports successful initialization. */
int nvmlInit_v2(void)
{
    return 0;
}

/** Reports successful shutdown. */
int nvmlShutdown(void)
{
    return 0;
}

/** Reports one available fixture device. */
int nvmlDeviceGetCount_v2(unsigned int *count)
{
    *count = 1;
    return 0;
}

/** Supplies a non-null opaque fixture handle for index zero. */
int nvmlDeviceGetHandleByIndex_v2(unsigned int index, void **device)
{
    if (index != 0) {
        return 2;
    }
    *device = (void *)(uintptr_t)1;
    return 0;
}

/** Supplies a stable device identity. */
int nvmlDeviceGetUUID(void *device, char *buffer, unsigned int size)
{
    if (device == NULL) {
        return 2;
    }
    snprintf(buffer, size, "GPU-fixture");
    return 0;
}

/** Supplies a name containing a record delimiter to test sanitization. */
int nvmlDeviceGetName(void *device, char *buffer, unsigned int size)
{
    if (device == NULL) {
        return 2;
    }
    snprintf(buffer, size, "Fixture\tGPU");
    return 0;
}

/** Supplies a valid utilization pair. */
int nvmlDeviceGetUtilizationRates(void *device, Utilization *utilization)
{
    if (device == NULL) {
        return 2;
    }
    utilization->gpu = 37;
    utilization->memory = 18;
    return 0;
}

/** Supplies valid memory accounting in bytes. */
int nvmlDeviceGetMemoryInfo(void *device, Memory *memory)
{
    if (device == NULL) {
        return 2;
    }
    memory->total = 8192;
    memory->used = 4096;
    memory->free = 4096;
    return 0;
}

/** Supplies a measured power value in milliwatts. */
int nvmlDeviceGetPowerUsage(void *device, unsigned int *power)
{
    if (device == NULL) {
        return 2;
    }
    *power = 25000;
    return 0;
}

/** Supplies a valid zero video-encoder observation. */
int nvmlDeviceGetEncoderUtilization(void *device, unsigned int *value,
                                    unsigned int *period_us)
{
    if (device == NULL) {
        return 2;
    }
    *value = 0;
    *period_us = 1000000;
    return 0;
}

/** Reports an unavailable decoder metric rather than returning a synthetic zero. */
int nvmlDeviceGetDecoderUtilization(void *device, unsigned int *value,
                                    unsigned int *period_us)
{
    (void)device;
    (void)value;
    (void)period_us;
    return 3;
}

/** Fixture layout matching the stable NVML process utilization sample ABI. */
typedef struct {
    unsigned int pid;
    unsigned long long timestamp;
    unsigned int sm;
    unsigned int memory;
    unsigned int encoder;
    unsigned int decoder;
} ProcessUtilization;

/** Returns valid, stale and invalid optional samples for bounds and serialization tests. */
int nvmlDeviceGetProcessUtilization(void *device, ProcessUtilization *samples,
                                    unsigned int *count, unsigned long long since)
{
    if (device == NULL || count == NULL) {
        return 2;
    }
    if (samples == NULL || *count < 3) {
        *count = 3;
        return 7;
    }
    samples[0] = (ProcessUtilization){42, since + 5, 23, 0, 101, 16};
    samples[1] = (ProcessUtilization){42, since, 99, 0, 0, 0};
    samples[2] = (ProcessUtilization){0, since + 5, 99, 0, 0, 0};
    *count = 3;
    return 0;
}

/** NVML v3 memory query fixture layout. */
typedef struct {
    unsigned int pid;
    unsigned long long memory;
    unsigned int gpu_instance;
    unsigned int compute_instance;
} ProcessMemory;

/** Returns one shared allocation and one unavailable memory observation. */
int nvmlDeviceGetComputeRunningProcesses_v3(void *device, unsigned int *count,
                                            ProcessMemory *records)
{
    if (!device || !count) {
        return 2;
    }
    if (!records || *count < 2) {
        *count = 2;
        return 7;
    }
    records[0] = (ProcessMemory){42, 4096, 0, 0};
    records[1] = (ProcessMemory){43, ~0ULL, 0, 0};
    *count = 2;
    return 0;
}

/** Exposes the same allocation on the graphics list to exercise deduplication consumers. */
int nvmlDeviceGetGraphicsRunningProcesses_v3(void *device, unsigned int *count,
                                             ProcessMemory *records)
{
    return nvmlDeviceGetComputeRunningProcesses_v3(device, count, records);
}

/** Supplies a v3 PCI record with an eight-digit domain and nonzero function. */
int nvmlDeviceGetPciInfo_v3(void *device, void *output)
{
    struct {
        char legacy[16];
        unsigned int domain, bus, slot, device_id, subsystem_id;
        char bus_id[32];
    } info = {0};
    if (device == NULL) {
        return 2;
    }
    info.bus = 3;
    info.slot = 2;
    snprintf(info.bus_id, sizeof(info.bus_id), "00000000:03:02.1");
    memcpy(output, &info, sizeof(info));
    return 0;
}
