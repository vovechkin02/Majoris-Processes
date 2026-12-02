#define _GNU_SOURCE
#include "process-native.h"

#include <arpa/inet.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/ioprio.h>
#include <pwd.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

/** Maximum supported CPU index plus one for the bounded affinity parser. */
#define MAX_CPU_COUNT 8192

/** Maximum number of observed threads modified by one scheduling request. */
#define MAX_THREAD_COUNT 32768U

/** Restrict specialist real-time requests to low priorities and finite CPU bursts. */
#define MAX_RT_PRIORITY 10
#define MAX_RT_CPU_US 1000000

/** Reads field 22 of proc stat, handling spaces and parentheses in comm. */
static int read_start_path(const char *path, uint64_t *start)
{
    FILE *file = fopen(path, "re");
    if (file == NULL) {
        return errno;
    }
    char *line = NULL;
    size_t capacity = 0;
    ssize_t length = getline(&line, &capacity, file);
    int result = EINVAL;
    if (length < 0) {
        result = ferror(file) ? EIO : ESRCH;
    } else {
        char *cursor = strrchr(line, ')');
        if (cursor != NULL && cursor[1] == ' ') {
            char *save = NULL;
            char *field = strtok_r(cursor + 2, " \n", &save);
            for (int index = 3; field != NULL; index++) {
                if (index == 22) {
                    char *end = NULL;
                    errno = 0;
                    unsigned long long value = strtoull(field, &end, 10);
                    if (errno == 0 && end != field && *end == '\0' && *field != '-') {
                        *start = (uint64_t)value;
                        result = 0;
                    }
                    break;
                }
                field = strtok_r(NULL, " \n", &save);
            }
        }
    }
    free(line);
    fclose(file);
    return result;
}

/** Reads the leader lifetime from procfs. */
static int read_start(int pid, uint64_t *start)
{
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/stat", pid);
    return read_start_path(path, start);
}

/** Rejects protected PIDs and opens a lifetime-specific kernel reference. */
static int open_target(int pid, uint64_t start, int *fd)
{
    if (pid <= 1 || pid == getpid() || start == 0) {
        return EINVAL;
    }
    int handle = (int)syscall(SYS_pidfd_open, pid, 0);
    if (handle < 0) {
        return errno;
    }
    uint64_t actual = 0;
    int result = read_start(pid, &actual);
    if (result == 0 && actual != start) {
        result = ESRCH;
    }
    /* A dead pidfd must not be treated as the newly reused numeric PID. */
    if (result == 0 && syscall(SYS_pidfd_send_signal, handle, 0, NULL, 0) < 0 &&
        errno != EPERM) {
        result = errno;
    }
    if (result != 0) {
        close(handle);
        return result;
    }
    *fd = handle;
    return 0;
}

/** Returns the byte multiplier for resident page counters. */
long processes_page_size(void)
{
    return sysconf(_SC_PAGESIZE);
}

/** Returns the conversion divisor for Linux process accounting ticks. */
long processes_clock_ticks(void)
{
    return sysconf(_SC_CLK_TCK);
}

/** Returns the real UID for the current-user filter. */
unsigned int processes_current_uid(void)
{
    return (unsigned int)getuid();
}

/** Resolves a UID with a bounded reentrant NSS buffer; the caller owns the result. */
char *processes_user_name(unsigned int uid)
{
    struct passwd entry;
    struct passwd *result = NULL;
    char buffer[16384];
    if (getpwuid_r((uid_t)uid, &entry, buffer, sizeof(buffer), &result) != 0 ||
        result == NULL) {
        return NULL;
    }
    return strdup(entry.pw_name);
}

/** Maps an internal operation token to one of four permitted Linux signals. */
int processes_signal(int pid, uint64_t start, int action)
{
    int signal_number;
    switch (action) {
    case 0:
        signal_number = SIGTERM;
        break;
    case 1:
        signal_number = SIGKILL;
        break;
    case 2:
        signal_number = SIGSTOP;
        break;
    case 3:
        signal_number = SIGCONT;
        break;
    default:
        return EINVAL;
    }
    int fd = -1;
    int result = open_target(pid, start, &fd);
    if (result != 0) {
        return result;
    }
    if (syscall(SYS_pidfd_send_signal, fd, signal_number, NULL, 0) < 0) {
        result = errno;
    }
    close(fd);
    return result;
}

/** Rechecks identity after a numeric-PID operation; the kernel has no pidfd API for it. */
static int finish_numeric(int pid, uint64_t start, int fd, int result)
{
    uint64_t actual = 0;
    if (result == 0 && (read_start(pid, &actual) != 0 || actual != start)) {
        result = ESRCH;
    }
    close(fd);
    return result;
}

/** Confirms all kernel UID fields match the non-elevated caller. */
static int thread_owned(int tid)
{
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/status", tid);
    FILE *file = fopen(path, "re");
    if (file == NULL) {
        return errno;
    }
    char line[4096];
    int result = EPERM;
    while (fgets(line, sizeof(line), file) != NULL) {
        unsigned int real, effective, saved, filesystem;
        if (sscanf(line, "Uid: %u %u %u %u", &real, &effective, &saved, &filesystem) == 4) {
            uid_t uid = getuid();
            if (uid == geteuid() && real == uid && effective == uid &&
                saved == uid && filesystem == uid) {
                result = 0;
            }
            break;
        }
    }
    fclose(file);
    return result;
}

/** Applies one validated scheduling operation to a numeric thread ID. */
static int apply_thread(int tid, int operation, int value, const cpu_set_t *mask,
                        size_t bytes)
{
    if (operation == 0) {
        return setpriority(PRIO_PROCESS, (id_t)tid, value) < 0 ? errno : 0;
    }
    if (operation == 1) {
        return sched_setaffinity(tid, bytes, mask) < 0 ? errno : 0;
    }
    if (operation == 3) {
#ifdef SYS_ioprio_set
        return syscall(SYS_ioprio_set, IOPRIO_WHO_PROCESS, tid, value) < 0 ? errno : 0;
#else
        return ENOSYS;
#endif
    }
    if (operation == 5) {
        char path[64];
        snprintf(path, sizeof(path), "/proc/%d", tid);
        struct stat information;
        if (stat(path, &information) < 0) {
            return errno;
        }
        if (tid <= 1 || tid == getpid() || information.st_uid != getuid() ||
            getuid() != geteuid()) {
            return EPERM;
        }
        int ownership = thread_owned(tid);
        if (ownership != 0) {
            return ownership;
        }
        int current = sched_getscheduler(tid);
        if (current < 0) {
            return errno;
        }
        current &= ~SCHED_RESET_ON_FORK;
        if (current != SCHED_OTHER && current != SCHED_BATCH && current != SCHED_IDLE &&
            current != SCHED_FIFO && current != SCHED_RR) {
            return EOPNOTSUPP;
        }
        int policy = value / 100;
        int priority = value % 100;
        if (policy != SCHED_OTHER) {
            struct rlimit limit;
            if (prlimit(tid, RLIMIT_RTTIME, NULL, &limit) < 0) {
                return errno;
            }
            if (limit.rlim_max == RLIM_INFINITY || limit.rlim_max > MAX_RT_CPU_US) {
                return EPERM;
            }
            policy |= SCHED_RESET_ON_FORK;
        }
        struct sched_param parameter = { .sched_priority = priority };
        return sched_setscheduler(tid, policy, &parameter) < 0 ? errno : 0;
    }
    if (operation == 4) {
        int current = sched_getscheduler(tid);
        if (current < 0) {
            return errno;
        }
        if (current != SCHED_OTHER && current != SCHED_BATCH && current != SCHED_IDLE) {
            return EOPNOTSUPP;
        }
        struct sched_param parameter = { .sched_priority = 0 };
        return sched_setscheduler(tid, value, &parameter) < 0 ? errno : 0;
    }
    int policy = sched_getscheduler(tid);
    if (policy < 0) {
        return errno;
    }
    if (policy != SCHED_OTHER && policy != SCHED_IDLE) {
        return EOPNOTSUPP;
    }
    struct sched_param parameter = { .sched_priority = 0 };
    return sched_setscheduler(tid, value ? SCHED_IDLE : SCHED_OTHER, &parameter) < 0 ?
        errno : 0;
}

/** Visits a bounded thread-group snapshot; failures may leave earlier threads changed. */
static int apply_group(int pid, uint64_t start, int operation, int value,
                       const cpu_set_t *mask, size_t bytes)
{
    int fd = -1;
    int result = open_target(pid, start, &fd);
    if (result != 0) {
        return result;
    }
    char directory[64];
    snprintf(directory, sizeof(directory), "/proc/%d/task", pid);
    DIR *tasks = opendir(directory);
    if (tasks == NULL) {
        return finish_numeric(pid, start, fd, errno);
    }
    unsigned int count = 0;
    struct dirent *entry;
    for (;;) {
        errno = 0;
        entry = readdir(tasks);
        if (entry == NULL) {
            result = errno;
            break;
        }
        char *end = NULL;
        errno = 0;
        long tid = strtol(entry->d_name, &end, 10);
        if (errno != 0 || end == entry->d_name || *end != '\0' || tid <= 0 || tid > INT_MAX) {
            continue;
        }
        if (++count > MAX_THREAD_COUNT) {
            result = E2BIG;
            break;
        }
        uint64_t leader = 0;
        uint64_t before = 0;
        uint64_t after = 0;
        char path[96];
        snprintf(path, sizeof(path), "%s/%ld/stat", directory, tid);
        if (read_start(pid, &leader) != 0 || leader != start ||
            read_start_path(path, &before) != 0) {
            result = ESRCH;
            break;
        }
        result = apply_thread((int)tid, operation, value, mask, bytes);
        if (result != 0) {
            break;
        }
        if (read_start_path(path, &after) != 0 || before != after) {
            result = ESRCH;
            break;
        }
    }
    closedir(tasks);
    if (count == 0 && result == 0) {
        result = ESRCH;
    }
    return finish_numeric(pid, start, fd, result);
}

/** Applies a validated nice value to observed threads in the selected process. */
int processes_set_nice(int pid, uint64_t start, int value)
{
    if (value < -20 || value > 19) {
        return EINVAL;
    }
    return apply_group(pid, start, 0, value, NULL, 0);
}

/** Changes only non-real-time policies for the validated observed thread group. */
int processes_set_scheduler(int pid, uint64_t start, int policy)
{
    if (policy != SCHED_OTHER && policy != SCHED_BATCH && policy != SCHED_IDLE) {
        return EINVAL;
    }
    return apply_group(pid, start, 4, policy, NULL, 0);
}

/** Applies a bounded opt-in real-time policy without elevating privileges. */
int processes_set_realtime(int pid, uint64_t start, int policy, int priority)
{
    if ((policy == SCHED_OTHER && priority != 0) ||
        (policy != SCHED_OTHER && (policy != SCHED_FIFO && policy != SCHED_RR)) ||
        (policy != SCHED_OTHER && (priority < 1 || priority > MAX_RT_PRIORITY))) {
        return EINVAL;
    }
    if (pid <= 1 || pid == getpid() || (policy != SCHED_OTHER && getuid() == 0)) {
        return EPERM;
    }
    return apply_group(pid, start, 5, policy * 100 + priority, NULL, 0);
}

/** Reads the leader I/O priority without exposing a stale numeric PID observation. */
int processes_get_io_priority(int pid, uint64_t start)
{
#ifdef SYS_ioprio_get
    uint64_t before = 0;
    uint64_t after = 0;
    if (pid <= 0 || start == 0 || read_start(pid, &before) != 0 || before != start) {
        return -1;
    }
    long result = syscall(SYS_ioprio_get, IOPRIO_WHO_PROCESS, pid);
    if (result < 0 || result > INT_MAX || read_start(pid, &after) != 0 || after != start) {
        return -1;
    }
    return (int)result;
#else
    (void)pid;
    (void)start;
    return -1;
#endif
}

/** Applies an allowlisted I/O priority to the observed thread group. */
int processes_set_io_priority(int pid, uint64_t start, int priority_class, int level)
{
    if ((priority_class != IOPRIO_CLASS_NONE && priority_class != IOPRIO_CLASS_BE &&
         priority_class != IOPRIO_CLASS_IDLE) || level < 0 || level >= IOPRIO_BE_NR ||
        (priority_class != IOPRIO_CLASS_BE && level != 0)) {
        return EINVAL;
    }
    return apply_group(pid, start, 3, (priority_class << IOPRIO_CLASS_SHIFT) | level, NULL, 0);
}

/** Parses a single CPU number without accepting signs, whitespace or overflow. */
static int parse_cpu(const char **cursor, unsigned long *value)
{
    if (**cursor < '0' || **cursor > '9') {
        return EINVAL;
    }
    char *end = NULL;
    errno = 0;
    *value = strtoul(*cursor, &end, 10);
    if (errno != 0 || *value >= MAX_CPU_COUNT) {
        return EINVAL;
    }
    *cursor = end;
    return 0;
}

/** Validates comma-separated CPU numbers and inclusive ranges into a CPU mask. */
static int parse_affinity(const char *list, cpu_set_t *mask, size_t bytes)
{
    const char *cursor = list;
    if (cursor == NULL || *cursor == '\0' || strlen(cursor) > MAX_CPU_COUNT * 6U) {
        return EINVAL;
    }
    CPU_ZERO_S(bytes, mask);
    while (*cursor != '\0') {
        unsigned long first = 0;
        if (parse_cpu(&cursor, &first) != 0) {
            return EINVAL;
        }
        unsigned long last = first;
        if (*cursor == '-') {
            cursor++;
            if (parse_cpu(&cursor, &last) != 0 || last < first) {
                return EINVAL;
            }
        }
        for (unsigned long cpu = first; cpu <= last; cpu++) {
            CPU_SET_S(cpu, bytes, mask);
        }
        if (*cursor == '\0') {
            return 0;
        }
        if (*cursor != ',' || cursor[1] == '\0') {
            return EINVAL;
        }
        cursor++;
    }
    return EINVAL;
}

/** Applies an explicitly entered CPU mask to observed threads. */
int processes_set_affinity(int pid, uint64_t start, const char *list)
{
    size_t bytes = CPU_ALLOC_SIZE(MAX_CPU_COUNT);
    cpu_set_t *mask = CPU_ALLOC(MAX_CPU_COUNT);
    if (mask == NULL) {
        return ENOMEM;
    }
    int result = parse_affinity(list, mask, bytes);
    if (result == 0) {
        result = apply_group(pid, start, 1, 0, mask, bytes);
    }
    CPU_FREE(mask);
    return result;
}

/** Transitions observed normal/idle threads without overriding other scheduling policies. */
int processes_set_efficiency(int pid, uint64_t start, int enabled)
{
    if (enabled != 0 && enabled != 1) {
        return EINVAL;
    }
    return apply_group(pid, start, 2, enabled, NULL, 0);
}

/** Distinguishes denied permissions from stale identities and invalid operations. */
int processes_permission_error(int error)
{
    return error == EPERM || error == EACCES;
}

/** Reads the ELF identification and machine fields without executing the binary. */
char *processes_executable_architecture(const char *path)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) {
        return NULL;
    }
    struct stat info;
    unsigned char header[20];
    ssize_t length = -1;
    if (fstat(fd, &info) == 0 && S_ISREG(info.st_mode)) {
        length = read(fd, header, sizeof(header));
    }
    close(fd);
    if (length != sizeof(header) || memcmp(header, "\177ELF", 4) != 0 ||
        (header[4] != 1 && header[4] != 2) || (header[5] != 1 && header[5] != 2)) {
        return NULL;
    }
    unsigned int machine = header[5] == 1 ? header[18] | (header[19] << 8) :
        header[19] | (header[18] << 8);
    const char *name = NULL;
    switch (machine) {
    case 3:
        name = "x86";
        break;
    case 40:
        name = "ARM";
        break;
    case 62:
        name = "x86-64";
        break;
    case 183:
        name = "AArch64";
        break;
    case 243:
        name = "RISC-V";
        break;
    case 21:
        name = "PowerPC64";
        break;
    case 22:
        name = "S390";
        break;
    case 258:
        name = "LoongArch";
        break;
    default:
        name = "Unknown ELF machine";
        break;
    }
    char result[96];
    snprintf(result, sizeof(result), "%s (%u-bit, %s-endian, machine %u)", name,
             header[4] == 1 ? 32U : 64U, header[5] == 1 ? "little" : "big", machine);
    return strdup(result);
}

/** Parses a fixed-width hexadecimal field without signs, whitespace or trailing text. */
static int parse_hex(const char *text, size_t length, unsigned long *value)
{
    *value = 0;
    for (size_t index = 0; index < length; index++) {
        unsigned int digit;
        unsigned char c = text[index];
        if (c >= '0' && c <= '9') {
            digit = c - '0';
        } else if (c >= 'a' && c <= 'f') {
            digit = c - 'a' + 10;
        } else if (c >= 'A' && c <= 'F') {
            digit = c - 'A' + 10;
        } else {
            return EINVAL;
        }
        *value = (*value << 4) | digit;
    }
    return 0;
}

/** Converts procfs native-endian IPv4/IPv6 words and a hex port to a numeric endpoint. */
char *processes_socket_endpoint(const char *field)
{
    size_t length = strlen(field);
    size_t words = length == 13 ? 1 : length == 37 ? 4 : 0;
    if (words == 0 || field[words * 8] != ':') {
        return NULL;
    }
    uint32_t address[4] = {0};
    for (size_t index = 0; index < words; index++) {
        unsigned long value;
        if (parse_hex(field + index * 8, 8, &value) != 0) {
            return NULL;
        }
        address[index] = (uint32_t)value;
    }
    unsigned long port;
    if (parse_hex(field + words * 8 + 1, 4, &port) != 0) {
        return NULL;
    }
    char ip[INET6_ADDRSTRLEN];
    if (inet_ntop(words == 1 ? AF_INET : AF_INET6, address, ip, sizeof(ip)) == NULL) {
        return NULL;
    }
    char result[INET6_ADDRSTRLEN + 12];
    snprintf(result, sizeof(result), words == 1 ? "%s:%lu" : "[%s]:%lu", ip, port);
    return strdup(result);
}
