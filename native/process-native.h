#ifndef PROCESS_NATIVE_H
#define PROCESS_NATIVE_H

#include <stdint.h>

/**
 * processes_page_size:
 *
 * Returns: The kernel page size in bytes, or a negative value on failure.
 */
long processes_page_size(void);

/**
 * processes_clock_ticks:
 *
 * Returns: Kernel accounting clock ticks per second, or a negative value on failure.
 */
long processes_clock_ticks(void);

/**
 * processes_current_uid:
 *
 * Returns: The current real user ID for filtering.
 */
unsigned int processes_current_uid(void);

/**
 * processes_user_name:
 * @uid: A real Linux user ID.
 *
 * Resolves the user through a bounded, reentrant NSS lookup.
 *
 * Returns: A newly allocated name (free with free()), or NULL on failure.
 */
char *processes_user_name(unsigned int uid);

/**
 * processes_signal:
 * @pid: Positive nonprotected process ID.
 * @start: Kernel start time in ticks since boot.
 * @action: 0 terminate, 1 force-stop, 2 suspend, 3 resume.
 *
 * Validates identity and sends the signal through a pidfd, never a numeric PID.
 *
 * Returns: Zero on success, or the positive errno on failure.
 */
int processes_signal(int pid, uint64_t start, int action);

/**
 * processes_set_nice:
 * @pid: Positive nonprotected process ID.
 * @start: Observed start ticks.
 * @value: Nice value from -20 through 19.
 *
 * Changes observed thread-group priority without escalating. Numeric PID operations have
 * a residual identity race despite before/after validation. Changes are not atomic;
 * failure can leave earlier threads modified.
 *
 * Returns: Zero on success, or the positive errno on failure.
 */
int processes_set_nice(int pid, uint64_t start, int value);

/**
 * processes_set_scheduler:
 * @pid: process ID
 * @start: observed process start ticks
 * @policy: Linux normal, batch or idle policy
 *
 * Changes observed non-real-time threads, without privilege escalation.
 * Returns: zero or an errno; partial application is possible.
 */
int processes_set_scheduler(int pid, uint64_t start, int policy);

/**
 * processes_set_realtime:
 * @pid: observed process ID
 * @start: exact lifetime start ticks
 * @policy: FIFO, RR or OTHER
 * @priority: 1–10 for real-time or zero for OTHER
 *
 * Promotion requires a non-root caller, caller-owned observed threads, and a finite
 * hard RLIMIT_RTTIME no greater
 * than one second for real-time, and existing kernel authorization. Returns errno
 * or zero; the thread-group operation is not atomic.
 */
int processes_set_realtime(int pid, uint64_t start, int policy, int priority);

/**
 * processes_set_affinity:
 * @pid: Positive nonprotected process ID.
 * @start: Observed start ticks.
 * @list: Non-NULL comma-separated CPU numbers and inclusive ranges.
 *
 * Sets observed thread-group affinity subject to the same numeric PID limitation as priority.
 *
 * Returns: Zero on success, or the positive errno on failure.
 */
int processes_set_affinity(int pid, uint64_t start, const char *list);

/**
 * processes_set_efficiency:
 * @pid: Positive nonprotected process ID.
 * @start: Observed start ticks.
 * @enabled: Nonzero for SCHED_IDLE; zero for SCHED_OTHER.
 *
 * Changes observed thread policies only between normal and idle scheduling, without
 * changing nice or bypassing kernel permission checks.
 *
 * Returns: Zero on success, or the positive errno on failure.
 */
int processes_set_efficiency(int pid, uint64_t start, int enabled);

/**
 * processes_get_io_priority:
 * @pid: Positive process ID.
 * @start: Observed start ticks.
 *
 * Reads the leader's kernel-encoded I/O class and priority level.
 * Returns: Nonnegative encoded priority, or -1 when unavailable or stale.
 */
int processes_get_io_priority(int pid, uint64_t start);

/**
 * processes_set_io_priority:
 * @pid: Positive nonprotected process ID.
 * @start: Observed start ticks.
 * @priority_class: Zero (default), two (best effort), or three (idle).
 * @level: Best-effort priority 0–7; zero for other supported classes.
 *
 * Applies I/O priority to observed threads without escalating privileges. Changes are
 * non-atomic and retain the numeric thread ID lifetime limitation.
 *
 * Returns: Zero on success, or a positive errno on failure.
 */
int processes_set_io_priority(int pid, uint64_t start, int priority_class, int level);

/**
 * processes_permission_error:
 * @error: A positive errno or zero.
 *
 * Returns: Nonzero only for permission errors eligible for authorization.
 */
int processes_permission_error(int error);
/**
 * processes_executable_architecture:
 * @path: Executable file or procfs executable link.
 *
 * Returns: Newly allocated ELF architecture description, or NULL if unavailable.
 */
char *processes_executable_architecture(const char *path);

/**
 * processes_socket_endpoint:
 * @field: Procfs hexadecimal endpoint.
 *
 * Returns: Newly allocated numeric endpoint, or NULL on invalid input.
 */
char *processes_socket_endpoint(const char *field);
#endif
