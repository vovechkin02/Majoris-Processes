namespace Processes.Native {
    /** Returns optional NVIDIA device telemetry, or null when the driver is unavailable. */
    [CCode (cname = "processes_nvml_snapshot", cheader_filename = "nvml-native.h")]
    internal extern string? nvml_snapshot ();
    /** Samples the busiest device-wide i915 engine without changing privileges. */
    [CCode (cname = "processes_i915_peak", cheader_filename = "intel-native.h")]
    internal extern double i915_peak (string pci);
    /** Samples optional Xe device-wide active and total engine tick counters. */
    [CCode (cname = "processes_xe_peak", cheader_filename = "intel-native.h")]
    internal extern double xe_peak (string pci);
    /** Returns recent timestamped NVIDIA process telemetry, or null when unavailable. */
    [CCode (cname = "processes_nvml_process_snapshot", cheader_filename = "nvml-native.h")]
    internal extern string? nvml_process_snapshot (uint64 since_us);
    /** Queries optional NVML memory observations independently of utilization. */
    [CCode (cname = "processes_nvml_memory_snapshot", cheader_filename = "nvml-native.h")]
    internal extern string? nvml_memory_snapshot ();
    /** Reads an optional kernel-exposed SMBIOS memory device record. */
    [CCode (cname = "processes_smbios_memory", cheader_filename = "smbios-native.h")]
    internal extern string? smbios_memory (string path);
    /** Returns numeric addresses in the current network namespace, or null on failure. */
    [CCode (cname = "processes_network_addresses", cheader_filename = "network-native.h")]
    internal extern string? network_addresses ();

    /** Returns the kernel page size. */
    [CCode (cname = "processes_page_size", cheader_filename = "process-native.h")]
    internal extern long page_size ();

    /** Returns kernel accounting clock ticks per second. */
    [CCode (cname = "processes_clock_ticks", cheader_filename = "process-native.h")]
    internal extern long clock_ticks ();

    /** Returns the real user ID for filtering. */
    [CCode (cname = "processes_current_uid", cheader_filename = "process-native.h")]
    internal extern uint current_uid ();

    /** Resolves a UID using NSS; null means no name is available. */
    [CCode (cname = "processes_user_name", cheader_filename = "process-native.h")]
    internal extern string? user_name (uint uid);

    /** Sends a signal using a validated process lifetime. Returns errno or zero. */
    [CCode (cname = "processes_signal", cheader_filename = "process-native.h")]
    internal extern int send_signal (int pid, uint64 start, int action);

    /** Applies a thread-group nice value and returns errno or zero. */
    [CCode (cname = "processes_set_nice", cheader_filename = "process-native.h")]
    internal extern int set_nice (int pid, uint64 start, int value);

    /** Changes observed non-real-time threads to normal, batch or idle policy. */
    [CCode (cname = "processes_set_scheduler", cheader_filename = "process-native.h")]
    internal extern int set_scheduler (int pid, uint64 start, int policy);

    /** Applies explicitly restricted real-time policies without privilege escalation. */
    [CCode (cname = "processes_set_realtime", cheader_filename = "process-native.h")]
    internal extern int set_realtime (int pid, uint64 start, int policy, int priority);

    /** Applies a thread-group affinity list and returns errno or zero. */
    [CCode (cname = "processes_set_affinity", cheader_filename = "process-native.h")]
    internal extern int set_affinity (int pid, uint64 start, string list);

    /** Changes thread-group idle scheduling and returns errno or zero. */
    [CCode (cname = "processes_set_efficiency", cheader_filename = "process-native.h")]
    internal extern int set_efficiency (int pid, uint64 start, int enabled);

    /** Returns the leader's kernel-encoded I/O priority, or -1 when unavailable. */
    [CCode (cname = "processes_get_io_priority", cheader_filename = "process-native.h")]
    internal extern int get_io_priority (int pid, uint64 start);

    /** Applies default, best-effort or idle I/O priority to observed threads. */
    [CCode (cname = "processes_set_io_priority", cheader_filename = "process-native.h")]
    internal extern int set_io_priority (int pid, uint64 start, int priority_class, int level);

    /** Reads ELF architecture from a regular executable without running it. */
    [CCode (cname = "processes_executable_architecture", cheader_filename = "process-native.h")]
    internal extern string? executable_architecture (string path);

    /** Converts one kernel socket endpoint to numeric host and port notation. */
    [CCode (cname = "processes_socket_endpoint", cheader_filename = "process-native.h")]
    internal extern string? socket_endpoint (string field);

    /** Determines whether a failed signal is eligible for explicit authorization. */
    [CCode (cname = "processes_permission_error", cheader_filename = "process-native.h")]
    internal extern int permission_error (int error);
}
