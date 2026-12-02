namespace Processes {
    /** A point-in-time systemd unit observation; missing counters use explicit sentinels. */
    internal sealed class ServiceRecord : Object {
        /** Canonical unit name within its manager. */
        public string name { get; private set; }
        /** True for the current user's manager, false for the system manager. */
        public bool user_scope { get; private set; }
        /** Unique bus owner observed during discovery; never silently retarget a mutation. */
        public string owner { get; private set; }
        /** Manager-provided unit description. */
        public string description { get; set; default = ""; }
        /** Load state, or not loaded for a file-only unit. */
        public string load_state { get; set; default = "not loaded"; }
        /** High-level activity state, unknown for file-only units. */
        public string active_state { get; set; default = "—"; }
        /** Type-specific activity state. */
        public string sub_state { get; set; default = "—"; }
        /** Persistent unit-file state, distinct from runtime activity. */
        public string file_state { get; set; default = "—"; }
        /** Runtime object path, empty if no loaded unit was observed. */
        public string object_path { get; set; default = ""; }
        /** Discovered unit-file path, if known. */
        public string file_path { get; set; default = ""; }
        /** Observed systemd control group for read-only workload navigation. */
        public string control_group { get; set; default = ""; }
        /** Main process ID, zero if absent or unobserved. */
        public uint main_pid { get; set; }
        /** Validated process lifetime, or null when not readable. */
        public ProcessIdentity? identity { get; set; }
        /** Main process activation timestamp in monotonic microseconds. */
        public uint64 start_us { get; set; }
        /** Monotonic counter observation time in microseconds. */
        public int64 sample_us { get; set; }
        /** CPU time in nanoseconds; UINT64_MAX means unavailable. */
        public uint64 cpu_ns { get; set; default = uint64.MAX; }
        /** Current unit-wide memory in bytes; UINT64_MAX means unavailable. */
        public uint64 memory_bytes { get; set; default = uint64.MAX; }
        /** Unit-wide CPU rate in percent of one logical CPU, or negative if unknown. */
        public double cpu_percent { get; set; default = -1; }

        /** Creates an observation scoped to exactly one manager owner and unit name. */
        public ServiceRecord (string name, bool user_scope, string owner) {
            this.name = name;
            this.user_scope = user_scope;
            this.owner = owner;
        }

        /** Computes a rate only for comparable observations of the same activation. */
        public void calculate_rate (ServiceRecord? previous) {
            cpu_percent = -1;
            if (previous == null || previous.name != name || previous.owner != owner ||
                previous.user_scope != user_scope || main_pid == 0 ||
                previous.main_pid != main_pid || start_us == 0 || previous.start_us != start_us ||
                identity == null || previous.identity == null ||
                !identity.matches (previous.identity) || sample_us <= previous.sample_us ||
                cpu_ns == uint64.MAX || previous.cpu_ns == uint64.MAX ||
                cpu_ns < previous.cpu_ns) {
                return;
            }
            cpu_percent = (double) (cpu_ns - previous.cpu_ns) /
                ((sample_us - previous.sample_us) * 1000.0) * 100.0;
        }

        /** Matches case-insensitive unit name, description, state, or main PID. */
        public bool matches (string query) {
            return query == "" || name.down ().contains (query) ||
                description.down ().contains (query) || active_state.down ().contains (query) ||
                file_state.down ().contains (query) || main_pid.to_string () == query;
        }
    }

    /** One bounded collection from a single systemd manager. */
    internal sealed class ServiceSnapshot : Object {
        /** Records indexed by unit name, immutable after publication to GTK. */
        public HashTable<string, ServiceRecord> records { get; private set; }
        /** Human-readable warning when discovery or accounting is partial. */
        public string warning { get; set; default = ""; }

        /** Unique manager owning the accounting cursor and retained baselines. */
        public string accounting_owner { get; set; default = ""; }
        /** Last attempted active unit, used to rotate the next bounded collection. */
        public string accounting_cursor { get; set; default = ""; }
        /** Recent comparable counter observations, never displayed as current measurements. */
        public HashTable<string, ServiceRecord> baselines { get; private set; }

        /** Allocates an empty result for the collector. */
        public ServiceSnapshot () {
            records = new HashTable<string, ServiceRecord> (str_hash, str_equal);
            baselines = new HashTable<string, ServiceRecord> (str_hash, str_equal);
        }

        /** Appends an explicit qualification note without suppressing other warnings. */
        public void add_warning (string message) {
            warning += (warning == "" ? "" : " · ") + message;
        }
    }
}
