#include "nvml-native.h"

#include <dlfcn.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/** Opaque NVML device handle; only the stable public C ABI is used. */
typedef struct nvmlDevice_st *Device;
/** Stable NVML utilization structure (percentages). */
typedef struct {
    unsigned int gpu;
    unsigned int memory;
} Utilization;
/** Stable NVML v1 memory structure (bytes). */
typedef struct {
    unsigned long long total;
    unsigned long long free;
    unsigned long long used;
} Memory;

/** Maximum number of devices queried in one observation. */
#define MAX_DEVICES 64U
/** Maximum size of each serialized record, including identification. */
#define RECORD_SIZE 1024U

/** Replaces record delimiters in a vendor-supplied identifier or name. */
static void sanitize(char *text)
{
    for (; *text != '\0'; ++text) {
        if (*text == '\t' || *text == '\n' || *text == '\r') {
            *text = ' ';
        }
    }
}

/** Queries a single unsigned property; -1 is reserved for unavailable. */
static long query_unsigned(void *library, const char *symbol, Device device)
{
    int (*query)(Device, unsigned int *) = dlsym(library, symbol);
    unsigned int value = 0;
    if (query == NULL || query(device, &value) != 0 || value == UINT_MAX) {
        return -1;
    }
    return (long)value;
}

/** Queries a property with an NVML enum selector. */
static long query_selected(void *library, const char *symbol, Device device,
                           unsigned int selector)
{
    int (*query)(Device, unsigned int, unsigned int *) = dlsym(library, symbol);
    unsigned int value = 0;
    if (query == NULL || query(device, selector, &value) != 0 || value == UINT_MAX) {
        return -1;
    }
    return (long)value;
}

/** Queries video-engine utilization, ignoring the driver's sample interval. */
static long query_video(void *library, const char *symbol, Device device)
{
    int (*query)(Device, unsigned int *, unsigned int *) = dlsym(library, symbol);
    unsigned int value = 0;
    unsigned int period_us = 0;
    if (query == NULL || query(device, &value, &period_us) != 0 || value > 100) {
        return -1;
    }
    return (long)value;
}

/** Public NVML v3 PCI structure, including both bus identifier representations. */
typedef struct {
    char legacy[16];
    unsigned int domain;
    unsigned int bus;
    unsigned int device;
    unsigned int device_id;
    unsigned int subsystem_id;
    char bus_id[32];
} PciInfo;

/** Converts the vendor PCI tuple to the Linux canonical domain:bus:device.function form. */
static void query_pci(void *library, Device device, char *output, size_t size)
{
    int (*query)(Device, PciInfo *) = dlsym(library, "nvmlDeviceGetPciInfo_v3");
    PciInfo info = {0};
    unsigned int domain, bus, slot, function;
    int consumed = 0;
    if (query == NULL || query(device, &info) != 0) {
        return;
    }
    info.bus_id[sizeof(info.bus_id) - 1] = '\0';
    if (sscanf(info.bus_id, "%x:%x:%x.%x%n", &domain, &bus, &slot, &function,
               &consumed) != 4 || info.bus_id[consumed] != '\0' || domain > 0xffff ||
        bus > 0xff || slot > 31 || function > 7 || domain != info.domain ||
        bus != info.bus || slot != info.device) {
        return;
    }
    snprintf(output, size, "%04x:%02x:%02x.%x", domain, bus, slot, function);
}

/** Serializes one stable NVIDIA device record; returns zero if identity is unavailable. */
static int write_device(void *library, Device device, char *output, size_t size)
{
    int (*get_uuid)(Device, char *, unsigned int) = dlsym(library, "nvmlDeviceGetUUID");
    int (*get_name)(Device, char *, unsigned int) = dlsym(library, "nvmlDeviceGetName");
    int (*get_util)(Device, Utilization *) = dlsym(library, "nvmlDeviceGetUtilizationRates");
    int (*get_memory)(Device, Memory *) = dlsym(library, "nvmlDeviceGetMemoryInfo");
    char uuid[128] = {0};
    char name[128] = "NVIDIA GPU";
    Utilization utilization = {0};
    Memory memory = {0};
    if (get_uuid == NULL || get_uuid(device, uuid, sizeof(uuid)) != 0 || uuid[0] == '\0') {
        return 0;
    }
    if (get_name != NULL && get_name(device, name, sizeof(name)) != 0) {
        strcpy(name, "NVIDIA GPU");
    }
    uuid[sizeof(uuid) - 1] = '\0';
    name[sizeof(name) - 1] = '\0';
    sanitize(uuid);
    sanitize(name);
    int valid_util = get_util != NULL && get_util(device, &utilization) == 0;
    int valid_memory = get_memory != NULL && get_memory(device, &memory) == 0 &&
        memory.used <= memory.total && memory.total <= 9223372036854775807ULL;
    char pci[16] = "-";
    query_pci(library, device, pci, sizeof(pci));
    return snprintf(output, size,
        "%s\t%s\t%ld\t%ld\t%lld\t%lld\t%ld\t%ld\t%ld\t%ld\t%ld\t%ld\t%ld\t%ld\t%ld\t%ld\t%s\n",
        uuid, name,
        valid_util && utilization.gpu <= 100 ? (long)utilization.gpu : -1L,
        valid_util && utilization.memory <= 100 ? (long)utilization.memory : -1L,
        valid_memory ? (long long)memory.used : -1LL,
        valid_memory ? (long long)memory.total : -1LL,
        query_selected(library, "nvmlDeviceGetTemperature", device, 0),
        query_unsigned(library, "nvmlDeviceGetPowerUsage", device),
        query_unsigned(library, "nvmlDeviceGetPowerManagementLimit", device),
        query_selected(library, "nvmlDeviceGetClockInfo", device, 0),
        query_selected(library, "nvmlDeviceGetClockInfo", device, 2),
        query_unsigned(library, "nvmlDeviceGetFanSpeed", device),
        query_video(library, "nvmlDeviceGetEncoderUtilization", device),
        query_video(library, "nvmlDeviceGetDecoderUtilization", device),
        query_unsigned(library, "nvmlDeviceGetCurrPcieLinkGeneration", device),
        query_unsigned(library, "nvmlDeviceGetCurrPcieLinkWidth", device), pci);
}

/** Loads, queries and shuts down NVML within one unprivileged worker observation. */
char *processes_nvml_snapshot(void)
{
    void *library = dlopen("libnvidia-ml.so.1", RTLD_NOW | RTLD_LOCAL);
    if (library == NULL) {
        return NULL;
    }
    int (*init)(void) = dlsym(library, "nvmlInit_v2");
    int (*shutdown)(void) = dlsym(library, "nvmlShutdown");
    int (*count_devices)(unsigned int *) = dlsym(library, "nvmlDeviceGetCount_v2");
    int (*get_device)(unsigned int, Device *) = dlsym(library, "nvmlDeviceGetHandleByIndex_v2");
    if (init == NULL || shutdown == NULL || count_devices == NULL || get_device == NULL ||
        init() != 0) {
        dlclose(library);
        return NULL;
    }
    unsigned int count = 0;
    char *output = NULL;
    if (count_devices(&count) == 0) {
        output = calloc(MAX_DEVICES * RECORD_SIZE + 1, 1);
        size_t used = 0;
        for (unsigned int index = 0; output != NULL && index < count && index < MAX_DEVICES;
             ++index) {
            Device device = NULL;
            if (get_device(index, &device) != 0) {
                continue;
            }
            int written = write_device(library, device, output + used, RECORD_SIZE);
            if (written > 0 && (unsigned int)written < RECORD_SIZE) {
                used += (size_t)written;
            } else {
                output[used] = '\0';
            }
        }
    }
    shutdown();
    dlclose(library);
    return output;
}

/** Public NVML process-utilization ABI; use only the unversioned sample API. */
typedef struct {
    unsigned int pid;
    unsigned long long timestamp;
    unsigned int sm;
    unsigned int memory;
    unsigned int encoder;
    unsigned int decoder;
} ProcessUtilization;

/** Maximum serialized samples across all devices in a single bounded query. */
#define MAX_PROCESS_SAMPLES 4096U
/** Maximum size of a serialized process sample. */
#define PROCESS_RECORD_SIZE 256U

/** Queries recent per-process samples, retaining device identity and driver timestamp. */
char *processes_nvml_process_snapshot(unsigned long long since_us)
{
    void *library = dlopen("libnvidia-ml.so.1", RTLD_NOW | RTLD_LOCAL);
    if (library == NULL) {
        return NULL;
    }
    int (*init)(void) = dlsym(library, "nvmlInit_v2");
    int (*shutdown)(void) = dlsym(library, "nvmlShutdown");
    int (*count_devices)(unsigned int *) = dlsym(library, "nvmlDeviceGetCount_v2");
    int (*get_device)(unsigned int, Device *) = dlsym(library, "nvmlDeviceGetHandleByIndex_v2");
    int (*get_uuid)(Device, char *, unsigned int) = dlsym(library, "nvmlDeviceGetUUID");
    int (*query)(Device, ProcessUtilization *, unsigned int *, unsigned long long) =
        dlsym(library, "nvmlDeviceGetProcessUtilization");
    if (init == NULL || shutdown == NULL || count_devices == NULL || get_device == NULL ||
        get_uuid == NULL || query == NULL || init() != 0) {
        dlclose(library);
        return NULL;
    }
    unsigned int count = 0;
    char *output = calloc(MAX_PROCESS_SAMPLES * PROCESS_RECORD_SIZE + 1, 1);
    ProcessUtilization *samples = calloc(MAX_PROCESS_SAMPLES, sizeof(*samples));
    size_t used = 0;
    unsigned int remaining = MAX_PROCESS_SAMPLES;
    if (output != NULL && samples != NULL && count_devices(&count) == 0) {
        for (unsigned int index = 0; index < count && index < MAX_DEVICES && remaining > 0;
             ++index) {
            Device device = NULL;
            char uuid[128] = {0};
            if (get_device(index, &device) != 0 || get_uuid(device, uuid, sizeof(uuid)) != 0) {
                continue;
            }
            uuid[sizeof(uuid) - 1] = '\0';
            sanitize(uuid);
            if (uuid[0] == '\0' || strchr(uuid, '/') != NULL) {
                continue;
            }
            unsigned int requested = 0;
            /* The size query can return NVML_ERROR_INSUFFICIENT_SIZE with a valid count. */
            (void)query(device, NULL, &requested, since_us);
            if (requested == 0 || requested > remaining) {
                continue;
            }
            unsigned int returned = remaining;
            if (query(device, samples, &returned, since_us) != 0 || returned > remaining) {
                continue;
            }
            for (unsigned int row = 0; row < returned; ++row) {
                ProcessUtilization *sample = &samples[row];
                if (sample->pid == 0 || sample->pid > INT_MAX || sample->timestamp <= since_us) {
                    continue;
                }
                int written = snprintf(output + used, PROCESS_RECORD_SIZE,
                    "%s\t%u\t%llu\t%ld\t%ld\t%ld\t%ld\n", uuid, sample->pid,
                    sample->timestamp, sample->sm <= 100 ? (long)sample->sm : -1L,
                    sample->memory <= 100 ? (long)sample->memory : -1L,
                    sample->encoder <= 100 ? (long)sample->encoder : -1L,
                    sample->decoder <= 100 ? (long)sample->decoder : -1L);
                if (written > 0 && (unsigned int)written < PROCESS_RECORD_SIZE) {
                    used += (size_t)written;
                } else {
                    output[used] = '\0';
                }
            }
            remaining -= returned;
        }
    }
    if (samples == NULL) {
        free(output);
        output = NULL;
    }
    free(samples);
    shutdown();
    dlclose(library);
    return output;
}

/** Stable NVML v3 process memory layout, including instance identity. */
typedef struct {
    unsigned int pid;
    unsigned long long memory;
    unsigned int gpu_instance;
    unsigned int compute_instance;
} ProcessMemory;

/** Queries both running-process lists; each list can be independently unsupported. */
char *processes_nvml_memory_snapshot(void)
{
    void *library = dlopen("libnvidia-ml.so.1", RTLD_NOW | RTLD_LOCAL);
    if (library == NULL) {
        return NULL;
    }
    int (*init)(void) = dlsym(library, "nvmlInit_v2");
    int (*shutdown)(void) = dlsym(library, "nvmlShutdown");
    int (*count_devices)(unsigned int *) = dlsym(library, "nvmlDeviceGetCount_v2");
    int (*get_device)(unsigned int, Device *) = dlsym(library, "nvmlDeviceGetHandleByIndex_v2");
    int (*get_uuid)(Device, char *, unsigned int) = dlsym(library, "nvmlDeviceGetUUID");
    if (!init || !shutdown || !count_devices || !get_device || !get_uuid || init() != 0) {
        dlclose(library);
        return NULL;
    }
    char *output = calloc(MAX_PROCESS_SAMPLES * PROCESS_RECORD_SIZE + 1, 1);
    ProcessMemory *records = calloc(MAX_PROCESS_SAMPLES, sizeof(*records));
    unsigned int count = 0;
    unsigned int remaining = MAX_PROCESS_SAMPLES;
    size_t used = 0;
    const char *symbols[] = {"nvmlDeviceGetComputeRunningProcesses_v3",
                             "nvmlDeviceGetGraphicsRunningProcesses_v3"};
    if (output && records && count_devices(&count) == 0) {
        for (unsigned int index = 0; index < count && index < MAX_DEVICES; ++index) {
            Device device = NULL;
            char uuid[128] = {0};
            if (get_device(index, &device) != 0 || get_uuid(device, uuid, sizeof(uuid)) != 0) {
                continue;
            }
            uuid[sizeof(uuid) - 1] = '\0';
            sanitize(uuid);
            if (!uuid[0] || strchr(uuid, '/')) {
                continue;
            }
            for (unsigned int kind = 0; kind < 2 && remaining > 0; ++kind) {
                int (*query)(Device, unsigned int *, ProcessMemory *) =
                    dlsym(library, symbols[kind]);
                unsigned int requested = 0;
                if (!query) {
                    continue;
                }
                (void)query(device, &requested, NULL);
                if (!requested || requested > remaining) {
                    continue;
                }
                unsigned int returned = remaining;
                if (query(device, &returned, records) != 0 || returned > remaining) {
                    continue;
                }
                for (unsigned int row = 0; row < returned; ++row) {
                    ProcessMemory *record = &records[row];
                    if (!record->pid || record->pid > INT_MAX || record->memory > LLONG_MAX) {
                        continue;
                    }
                    int written = snprintf(output + used, PROCESS_RECORD_SIZE,
                        "%s\t%u\t%u\t%u\t%llu\n", uuid, record->pid,
                        record->gpu_instance, record->compute_instance, record->memory);
                    if (written > 0 && (unsigned int)written < PROCESS_RECORD_SIZE) {
                        used += (size_t)written;
                    } else {
                        output[used] = '\0';
                    }
                }
                remaining -= returned;
            }
        }
    }
    if (!records) {
        free(output);
        output = NULL;
    }
    free(records);
    shutdown();
    dlclose(library);
    return output;
}
