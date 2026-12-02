namespace Processes {
    /** One sampled process, with negative metrics representing unavailable data. */
    internal sealed class ProcessSample : Object {
        /** Stable process metadata for this observation. */
        public ProcessRecord record { get; private set; }
        /** Whether the compositor observed a window for this exact lifetime. */
        public bool has_window { get; set; }
        /** True when at least one matched window was reported unresponsive. */
        public bool window_unresponsive { get; set; }
        /** True if the kernel stat flags identify a kernel thread (PF_KTHREAD). */
        public bool kernel_thread { get; set; }
        /** Kernel state character. */
        public string state { get; set; default = "?"; }
        /** Display name of the real user, or the numeric UID. */
        public string user { get; set; default = ""; }
        /** Executable path, empty when inaccessible. */
        public string executable { get; set; default = ""; }
        /** Exact host Debian package ownership, when available. */
        public string package_name { get; set; default = ""; }
        /** ELF architecture observed from the process executable. */
        public string architecture { get; set; default = ""; }
        /** Display-only command line; never executed. */
        public string command { get; set; default = ""; }
        /** Unified cgroup path, empty if unavailable. */
        public string cgroup { get; set; default = ""; }
        /** Desktop application identifier when unambiguously resolved. */
        public string app_id { get; set; default = ""; }
        /** Desktop application display name. */
        public string app_name { get; set; default = ""; }
        /** Desktop icon; null for unclassified processes. */
        public Icon? app_icon { get; set; }
        /** CPU time in clock ticks, including user and kernel time. */
        public uint64 cpu_ticks { get; set; }
        /** Host-normalized CPU percentage, or negative before a valid delta. */
        public double cpu_percent { get; set; default = -1; }
        /** Resident bytes; negative when unavailable. */
        public int64 resident_bytes { get; set; default = -1; }
        /** Storage read bytes, or negative when inaccessible. */
        public int64 read_bytes { get; set; default = -1; }
        /** Storage write bytes, or negative when inaccessible. */
        public int64 write_bytes { get; set; default = -1; }
        /** Combined storage bytes per second, or negative when not measured. */
        public double disk_rate { get; set; default = -1; }
        /** DRM client observations, empty when unavailable. */
        public DrmObservation drm { get; set; }
        /** Observed containing application unit; not an individual process network metric. */
        public ScopeNetwork? network_scope { get; set; }
        /** Observed socket payload counters for this exact process lifetime. */
        public PayloadNetwork? payload { get; set; }
        /** Observed socket payload bytes per second, or negative when unavailable. */
        public double payload_rate { get; set; default = -1; }
        /** Estimated CPU-package power share in watts; negative when unavailable. */
        public double energy_watts { get; set; default = -1; }
        /** Latest NVIDIA process samples keyed by device UUID; not cumulative engine time. */
        public HashTable<string, NvmlProcessReading> nvml { get; private set; }
        /** Observed NVIDIA memory bytes, separate from potentially overlapping DRM buffers. */
        public int64 nvml_memory { get; set; default = -1; }
        /** Deduplicated graphics client-engine percentages for this interval. */
        public GraphicsUsage graphics { get; private set; }
        /** Busiest observed graphics engine percentage; not a device total. */
        public double gpu_percent { get; set; default = -1; }
        /** Busiest observed accelerator client engine percentage. */
        public double accelerator_percent { get; set; default = -1; }
        /** Main-thread nice value. */
        public int nice_value { get; set; }
        /** Main-thread scheduling policy, or negative when unknown. */
        public int policy { get; set; default = -1; }

        /** Main-thread real-time priority from stat, or negative when unavailable. */
        public int64 realtime_priority { get; set; default = -1; }
        /** Allowed CPU list as reported by procfs. */
        public string affinity { get; set; default = ""; }

        /** Parent session ID from stat, or negative when unavailable. */
        public int64 session_id { get; set; default = -1; }
        /** Number of threads, or negative when unavailable. */
        public int64 thread_count { get; set; default = -1; }
        /** User-mode CPU ticks, or negative when unavailable. */
        public int64 user_ticks { get; set; default = -1; }
        /** Kernel-mode CPU ticks, or negative when unavailable. */
        public int64 system_ticks { get; set; default = -1; }
        /** Last logical CPU reported by stat. */
        public int64 last_cpu { get; set; default = -1; }
        /** Virtual address space in bytes, or negative when unavailable. */
        public int64 virtual_bytes { get; set; default = -1; }
        /** Peak resident memory in bytes, or negative when unavailable. */
        public int64 peak_bytes { get; set; default = -1; }
        /** Swapped private anonymous pages, as reported by VmSwap. */
        public int64 swap_bytes { get; set; default = -1; }
        /** Voluntary and involuntary context-switch counts for the main thread. */
        public string context_switches { get; set; default = ""; }
        /** Effective and real GID fields, in kernel order. */
        public string gids { get; set; default = ""; }
        /** Effective capability mask in hexadecimal. */
        public string capabilities { get; set; default = ""; }
        /** Seccomp mode from status; empty when unavailable. */
        public string seccomp { get; set; default = ""; }
        /** Read and write syscall counts; not physical I/O operations. */
        public int64 read_calls { get; set; default = -1; }
        /** Write syscall count, or negative when unavailable. */
        public int64 write_calls { get; set; default = -1; }

        /** Constructs an observation for the validated metadata record. */
        public ProcessSample (ProcessRecord record) {
            this.record = record;
            drm = new DrmObservation ();
            graphics = new GraphicsUsage ();
            nvml = new HashTable<string, NvmlProcessReading> (str_hash, str_equal);
        }

        /** Returns a lifetime key suitable for restoring selection across refreshes. */
        public string key () {
            return "%d:%s".printf (record.identity.pid, record.identity.start_time_ticks.to_string ());
        }

        /** Formats the observed Linux leader policy without implying uniform thread policies. */
        public string scheduling_policy_text () {
            switch (policy) {
                case 0:
                    return "Normal";
                case 1:
                    return "Real-time FIFO";
                case 2:
                    return "Real-time round-robin";
                case 3:
                    return "Batch";
                case 5:
                    return "Idle";
                case 6:
                    return "Deadline";
                default:
                    return policy < 0 ? "Unavailable" : "Policy %d".printf (policy);
            }
        }

        /** Returns observed window unresponsiveness or the user-facing Linux state. */
        public string status_text () {
            if (window_unresponsive) {
                return "Window unresponsive";
            }
            switch (state) {
                case "R":
                    return "Running";
                case "S":
                    return "Sleeping";
                case "D":
                    return "I/O wait";
                case "T":
                    return "Suspended";
                case "t":
                    return "Tracing stop";
                case "Z":
                    return "Zombie";
                case "I":
                    return "Idle";
                case "X":
                    return "Dead";
                default:
                    return "Unknown";
            }
        }
    }
}
