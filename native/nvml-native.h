#ifndef PROCESSES_NVML_NATIVE_H
#define PROCESSES_NVML_NATIVE_H

/**
 * processes_nvml_snapshot:
 *
 * Queries optional NVIDIA telemetry without linking against the proprietary driver.
 * Returns: (transfer full) (nullable): tab-separated records, or NULL if unavailable.
 */
char *processes_nvml_snapshot(void);

/**
 * processes_nvml_process_snapshot:
 * @since_us: driver sample timestamp lower bound in microseconds
 *
 * Queries bounded optional recent process samples; no privilege changes.
 * Returns: (transfer full) (nullable): timestamped tab-separated records.
 */
char *processes_nvml_process_snapshot(unsigned long long since_us);

/**
 * processes_nvml_memory_snapshot:
 *
 * Queries optional current graphics and compute process memory observations.
 * Returns: (transfer full) (nullable): device, PID, instance and bytes records.
 */
char *processes_nvml_memory_snapshot(void);

#endif
