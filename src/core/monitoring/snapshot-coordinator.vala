namespace Processes {
    /** Serializes collection per resource family and shares completed observations across workers. */
    internal sealed class SnapshotCoordinator : Object {
        /** Concurrent requests within this interval reuse the same completed observation. */
        private const int64 REUSE_US = 250000;
        /** Do not calculate rates across a long inactive collection interval. */
        internal const int64 BASELINE_MAX_US = 30000000;
        /** Only desktop consumers need compositor observations. */
        private bool observe_windows;
        /** Protects process collection, its cache and the reader's mutable catalog. */
        private Mutex process_lock;
        /** Protects both performance collection modes and their independent baselines. */
        private Mutex performance_lock;
        /** Reader owned for the coordinator lifetime. */
        private ProcfsReader process_reader;
        /** Reader owned for the coordinator lifetime. */
        private PerformanceReader performance_reader;
        /** Last successful process observation. */
        private ProcessSnapshot? processes;
        /** Last full performance observation. */
        private PerformanceSnapshot? performance;
        /** Last reduced-cost desktop observation. */
        private PerformanceSnapshot? lightweight;
        /** Completion timestamps measure freshness after slow collection. */
        private int64 process_completed;
        /** Completion timestamp of full performance collection. */
        private int64 performance_completed;
        /** Completion timestamp of reduced-cost collection. */
        private int64 lightweight_completed;

        /** Creates independent reader state; all methods are synchronous worker operations. */
        public SnapshotCoordinator (bool observe_windows = false,
            string proc_root = "/proc", string sys_root = "/sys") {
            this.observe_windows = observe_windows;
            process_reader = new ProcfsReader (proc_root);
            performance_reader = new PerformanceReader (proc_root, sys_root);
        }

        /** Acquires a collection lock without trapping canceled waiting consumers. */
        private static void acquire (ref Mutex mutex, Cancellable request) throws Error {
            while (!mutex.trylock ()) {
                request.set_error_if_cancelled ();
                Thread.usleep (20000);
            }
        }

        /** Returns a completed process observation, treated as immutable by every consumer. */
        internal ProcessSnapshot collect_processes (Cancellable request,
            int64 baseline_max_us = BASELINE_MAX_US, bool force = false) throws Error {
            acquire (ref process_lock, request);
            try {
                request.set_error_if_cancelled ();
                if (!force && processes != null && get_monotonic_time () - process_completed < REUSE_US) {
                    return processes;
                }
                var result = process_reader.scan (request);
                result.calculate_rates (processes != null &&
                    result.time_us - processes.time_us <= int64.min (120000000,
                        int64.max (BASELINE_MAX_US, baseline_max_us)) ? processes : null);
                if (observe_windows) {
                    WindowClient.observe (result, request);
                }
                request.set_error_if_cancelled ();
                processes = result;
                process_completed = get_monotonic_time ();
                return result;
            } finally {
                process_lock.unlock ();
            }
        }

        /** Shares a fresh full observation with lightweight consumers without demanding GPU scans. */
        public PerformanceSnapshot collect_performance (Cancellable request,
            bool desktop_only = false) throws Error {
            acquire (ref performance_lock, request);
            try {
                request.set_error_if_cancelled ();
                int64 now = get_monotonic_time ();
                if (performance != null && now - performance_completed < REUSE_US) {
                    return performance;
                }
                if (desktop_only && lightweight != null &&
                    now - lightweight_completed < REUSE_US) {
                    return lightweight;
                }
                var previous = desktop_only ? lightweight : performance;
                if (previous != null && now - previous.time_us > BASELINE_MAX_US) {
                    previous = null;
                }
                var result = performance_reader.scan (previous, request, 0, desktop_only);
                request.set_error_if_cancelled ();
                if (desktop_only) {
                    lightweight = result;
                    lightweight_completed = get_monotonic_time ();
                } else {
                    performance = result;
                    performance_completed = get_monotonic_time ();
                }
                return result;
            } finally {
                performance_lock.unlock ();
            }
        }
    }
}
