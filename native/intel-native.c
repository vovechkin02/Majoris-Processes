#include "intel-native.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/perf_event.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

/** Maximum simultaneously observed engine counters per device. */
#define MAX_ENGINES 32U
/** Maximum text size for a sysfs property. */
#define PROPERTY_SIZE 128U
/** Sample length in nanoseconds; this function is called only on a worker. */
#define SAMPLE_NS 100000000L

/** Kernel read format with enabled and running duration in nanoseconds. */
typedef struct {
    uint64_t value;
    uint64_t enabled;
    uint64_t running;
} PerfReading;

/** Owns an engine descriptor and its first observation. */
typedef struct {
    int fd;
    PerfReading first;
} EngineReading;

/** Reads a small kernel attribute and rejects truncated results. */
static int read_attribute(const char *directory, const char *name, char *value, size_t size)
{
    char path[PATH_MAX];
    int length = snprintf(path, sizeof(path), "%s/%s", directory, name);
    if (length < 0 || (size_t)length >= sizeof(path)) {
        return 0;
    }
    FILE *stream = fopen(path, "re");
    if (stream == NULL) {
        return 0;
    }
    int valid = fgets(value, (int)size, stream) != NULL && !ferror(stream) &&
        (strchr(value, '\n') != NULL || feof(stream));
    fclose(stream);
    if (valid) {
        value[strcspn(value, "\r\n")] = '\0';
    }
    return valid;
}

/** Parses a complete nonnegative sysfs integer without allowing suffixes. */
static int parse_number(const char *text, int base, uint64_t *value)
{
    if (text[0] < '0' || text[0] > '9') {
        return 0;
    }
    char *end = NULL;
    errno = 0;
    unsigned long long parsed = strtoull(text, &end, base);
    if (errno != 0 || end == text || *end != '\0') {
        return 0;
    }
    *value = parsed;
    return 1;
}

/** Resolves the PMU associated with a canonical PCI address, without path traversal. */
static int pmu_path(const char *pci, char *path, size_t size)
{
    if (pci == NULL || strlen(pci) != 12 || pci[4] != ':' || pci[7] != ':' || pci[10] != '.') {
        return 0;
    }
    char identifier[13];
    for (size_t index = 0; index < 12; ++index) {
        char value = pci[index];
        if (index == 4 || index == 7) {
            identifier[index] = '_';
        } else if (index == 10 || strchr("0123456789abcdef", value) != NULL) {
            identifier[index] = value;
        } else {
            return 0;
        }
    }
    identifier[12] = '\0';
    int length = snprintf(path, size, "/sys/bus/event_source/devices/i915_%s", identifier);
    if (length < 0 || (size_t)length >= size) {
        return 0;
    }
    if (access(path, F_OK) == 0) {
        return 1;
    }
    // The unqualified i915 PMU belongs to the conventional integrated PCI function.
    if (strcmp(pci, "0000:00:02.0") != 0) {
        return 0;
    }
    length = snprintf(path, size, "/sys/bus/event_source/devices/i915");
    return length >= 0 && (size_t)length < size && access(path, F_OK) == 0;
}

/** Opens a system-wide i915 event using only the kernel-provided type and config. */
static int open_event(uint32_t type, uint64_t config, int cpu)
{
    struct perf_event_attr attr = {0};
    attr.size = sizeof(attr);
    attr.type = type;
    attr.config = config;
    attr.read_format = PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING;
    return (int)syscall(SYS_perf_event_open, &attr, -1, cpu, -1, PERF_FLAG_FD_CLOEXEC);
}

/** Validates an engine interval; incomplete or multiplexed samples are not extrapolated. */
static double engine_percent(const PerfReading *first, const PerfReading *last)
{
    if (last->value < first->value || last->running <= first->running ||
        last->enabled <= first->enabled) {
        return -1;
    }
    uint64_t running = last->running - first->running;
    uint64_t enabled = last->enabled - first->enabled;
    if (running != enabled) {
        return -1;
    }
    double percent = 100.0 * (double)(last->value - first->value) / (double)running;
    return percent <= 100.0 ? percent : -1;
}

/** Samples all readable busy events together and returns the busiest observed engine. */
double processes_i915_peak(const char *pci)
{
    char path[PATH_MAX];
    char value[PROPERTY_SIZE];
    uint64_t type;
    if (!pmu_path(pci, path, sizeof(path)) ||
        !read_attribute(path, "type", value, sizeof(value)) ||
        !parse_number(value, 10, &type) || type > UINT32_MAX ||
        !read_attribute(path, "cpumask", value, sizeof(value))) {
        return -1;
    }
    char *end = NULL;
    errno = 0;
    long cpu = strtol(value, &end, 10);
    if (errno != 0 || end == value || cpu < 0 || cpu > INT_MAX ||
        (*end != '\0' && *end != ',' && *end != '-')) {
        return -1;
    }
    char events[PATH_MAX];
    int length = snprintf(events, sizeof(events), "%s/events", path);
    if (length < 0 || (size_t)length >= sizeof(events)) {
        return -1;
    }
    DIR *directory = opendir(events);
    if (directory == NULL) {
        return -1;
    }
    EngineReading readings[MAX_ENGINES];
    unsigned int count = 0;
    unsigned int inspected = 0;
    struct dirent *entry;
    while (count < MAX_ENGINES && inspected++ < 256 && (entry = readdir(directory)) != NULL) {
        size_t name_length = strlen(entry->d_name);
        uint64_t config;
        if (name_length <= 5 || strcmp(entry->d_name + name_length - 5, "-busy") != 0 ||
            !read_attribute(events, entry->d_name, value, sizeof(value)) ||
            strncmp(value, "config=", 7) != 0 || !parse_number(value + 7, 0, &config)) {
            continue;
        }
        int fd = open_event((uint32_t)type, config, (int)cpu);
        if (fd < 0) {
            continue;
        }
        PerfReading first;
        if (read(fd, &first, sizeof(first)) != (ssize_t)sizeof(first)) {
            close(fd);
            continue;
        }
        readings[count].fd = fd;
        readings[count++].first = first;
    }
    closedir(directory);
    if (count == 0) {
        return -1;
    }
    struct timespec duration = {.tv_sec = 0, .tv_nsec = SAMPLE_NS};
    int complete = nanosleep(&duration, NULL) == 0;
    double maximum = -1;
    for (unsigned int index = 0; index < count; ++index) {
        PerfReading last;
        if (complete && read(readings[index].fd, &last, sizeof(last)) == (ssize_t)sizeof(last)) {
            double percent = engine_percent(&readings[index].first, &last);
            if (percent > maximum) {
                maximum = percent;
            }
        }
        close(readings[index].fd);
    }
    return maximum;
}

/** Stable DRM Xe device query ABI; only the read-only engine query is used. */
typedef struct {
    uint64_t extensions;
    uint32_t query;
    uint32_t size;
    uint64_t data;
    uint64_t reserved[2];
} XeQuery;

/** One enumerated hardware engine instance from the Xe kernel UAPI. */
typedef struct {
    uint16_t engine_class;
    uint16_t instance;
    uint16_t gt;
    uint16_t pad;
    uint64_t reserved[3];
} XeEngine;

/** Variable-length, bounded engine enumeration returned by the driver. */
typedef struct {
    uint32_t count;
    uint32_t pad;
    XeEngine engines[];
} XeEngines;

/** Engine query ioctl (DRM_COMMAND_BASE + DRM_XE_DEVICE_QUERY). */
#define XE_ENGINE_QUERY _IOWR('d', 0x40, XeQuery)
/** Maximum byte length for a read-only engine enumeration. */
#define XE_QUERY_MAX 65536U

/** Validate ABI layouts even when libdrm development headers are unavailable. */
_Static_assert(sizeof(XeQuery) == 40 && sizeof(XeEngine) == 32 && sizeof(XeEngines) == 8,
               "Unexpected Xe UAPI structure layout");

/** Opens the render node associated with the exact PCI device. */
static int open_xe_render(const char *pci)
{
    char path[PATH_MAX];
    int length = snprintf(path, sizeof(path), "/sys/bus/pci/devices/%s/drm", pci);
    if (length < 0 || (size_t)length >= sizeof(path)) {
        return -1;
    }
    DIR *directory = opendir(path);
    if (!directory) {
        return -1;
    }
    struct dirent *entry;
    int fd = -1;
    while ((entry = readdir(directory)) != NULL) {
        uint64_t minor;
        if (strncmp(entry->d_name, "renderD", 7) != 0 ||
            !parse_number(entry->d_name + 7, 10, &minor) || minor > 255) {
            continue;
        }
        length = snprintf(path, sizeof(path), "/dev/dri/%s", entry->d_name);
        if (length > 0 && (size_t)length < sizeof(path)) {
            fd = open(path, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
        }
        if (fd >= 0) {
            break;
        }
    }
    closedir(directory);
    return fd;
}

/** Enumerates only existing hardware engines, never guesses instance identifiers. */
static XeEngines *xe_engines(const char *pci)
{
    int fd = open_xe_render(pci);
    if (fd < 0) {
        return NULL;
    }
    XeQuery query = {0};
    XeEngines *engines = NULL;
    if (ioctl(fd, XE_ENGINE_QUERY, &query) == 0 && query.size >= sizeof(XeEngines) &&
        query.size <= XE_QUERY_MAX) {
        uint32_t size = query.size;
        engines = calloc(1, size);
        if (engines) {
            query.data = (uintptr_t)engines;
            if (ioctl(fd, XE_ENGINE_QUERY, &query) != 0 || query.size != size ||
                engines->count > (size - sizeof(XeEngines)) / sizeof(XeEngine)) {
                free(engines);
                engines = NULL;
            }
        }
    }
    close(fd);
    return engines;
}

/** Requires the exact documented Xe PMU format rather than guessing bit encodings. */
static int xe_format(const char *path, const char *property, const char *expected)
{
    char value[PROPERTY_SIZE];
    return read_attribute(path, property, value, sizeof(value)) && strcmp(value, expected) == 0;
}

/** Reads a Xe event selector from the kernel's advertised events directory. */
static int xe_event(const char *path, const char *property, uint64_t *event)
{
    char value[PROPERTY_SIZE];
    return read_attribute(path, property, value, sizeof(value)) &&
        strncmp(value, "event=", 6) == 0 && parse_number(value + 6, 0, event) && *event < 4096;
}

/** Calculates active/total engine tick ratio without extrapolating multiplexed counters. */
static double xe_percent(const PerfReading *active_first, const PerfReading *active_last,
                         const PerfReading *total_first, const PerfReading *total_last)
{
    if (active_last->value < active_first->value || total_last->value <= total_first->value ||
        active_last->enabled <= active_first->enabled ||
        total_last->enabled <= total_first->enabled ||
        active_last->running < active_first->running ||
        total_last->running < total_first->running ||
        active_last->running - active_first->running !=
            active_last->enabled - active_first->enabled ||
        total_last->running - total_first->running !=
            total_last->enabled - total_first->enabled) {
        return -1;
    }
    double result = 100.0 * (double)(active_last->value - active_first->value) /
        (double)(total_last->value - total_first->value);
    return result <= 100 ? result : -1;
}

/** Samples paired Xe active/total tick counters for enumerated hardware engines. */
double processes_xe_peak(const char *pci)
{
    if (!pci || strlen(pci) != 12 || pci[4] != ':' || pci[7] != ':' || pci[10] != '.') {
        return -1;
    }
    char identifier[13];
    for (size_t index = 0; index < 12; ++index) {
        if (index == 4 || index == 7) {
            identifier[index] = '_';
        } else if (index == 10 || strchr("0123456789abcdef", pci[index])) {
            identifier[index] = pci[index];
        } else {
            return -1;
        }
    }
    identifier[12] = '\0';
    char path[PATH_MAX];
    int length = snprintf(path, sizeof(path), "/sys/bus/event_source/devices/xe_%s", identifier);
    char value[PROPERTY_SIZE];
    uint64_t type, active, total;
    if (length < 0 || (size_t)length >= sizeof(path) ||
        !read_attribute(path, "type", value, sizeof(value)) ||
        !parse_number(value, 10, &type) || type > UINT32_MAX ||
        !xe_format(path, "format/gt", "config:60-63") ||
        !xe_format(path, "format/engine_class", "config:20-27") ||
        !xe_format(path, "format/engine_instance", "config:12-19") ||
        !xe_format(path, "format/event", "config:0-11") ||
        !xe_event(path, "events/engine-active-ticks", &active) ||
        !xe_event(path, "events/engine-total-ticks", &total) || active == total) {
        return -1;
    }
    int cpu = 0;
    if (read_attribute(path, "cpumask", value, sizeof(value))) {
        char *end = NULL;
        errno = 0;
        long selected = strtol(value, &end, 10);
        if (errno || end == value || selected < 0 || selected > INT_MAX ||
            (*end && *end != ',' && *end != '-')) {
            return -1;
        }
        cpu = (int)selected;
    }
    XeEngines *engines = xe_engines(pci);
    if (!engines) {
        return -1;
    }
    EngineReading active_readings[MAX_ENGINES], total_readings[MAX_ENGINES];
    unsigned int count = 0;
    for (unsigned int index = 0; index < engines->count && count < MAX_ENGINES; ++index) {
        XeEngine *engine = &engines->engines[index];
        if (engine->gt > 15 || engine->engine_class > 255 || engine->instance > 255) {
            continue;
        }
        uint64_t config = (uint64_t)engine->gt << 60 |
            (uint64_t)engine->engine_class << 20 | (uint64_t)engine->instance << 12;
        int first = open_event((uint32_t)type, config | active, cpu);
        int second = open_event((uint32_t)type, config | total, cpu);
        if (first >= 0 && second >= 0 &&
            read(first, &active_readings[count].first, sizeof(PerfReading)) == sizeof(PerfReading) &&
            read(second, &total_readings[count].first, sizeof(PerfReading)) == sizeof(PerfReading)) {
            active_readings[count].fd = first;
            total_readings[count++].fd = second;
        } else {
            if (first >= 0) {
                close(first);
            }
            if (second >= 0) {
                close(second);
            }
        }
    }
    free(engines);
    if (!count) {
        return -1;
    }
    struct timespec duration = {.tv_sec = 0, .tv_nsec = SAMPLE_NS};
    int complete = nanosleep(&duration, NULL) == 0;
    double peak = -1;
    for (unsigned int index = 0; index < count; ++index) {
        PerfReading active_last, total_last;
        if (complete && read(active_readings[index].fd, &active_last, sizeof(active_last)) ==
            sizeof(active_last) && read(total_readings[index].fd, &total_last, sizeof(total_last)) ==
            sizeof(total_last)) {
            double result = xe_percent(&active_readings[index].first, &active_last,
                &total_readings[index].first, &total_last);
            if (result > peak) {
                peak = result;
            }
        }
        close(active_readings[index].fd);
        close(total_readings[index].fd);
    }
    return peak;
}
