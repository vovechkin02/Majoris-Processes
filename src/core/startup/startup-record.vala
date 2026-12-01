namespace Processes {
    /** An effective XDG desktop entry or current-user systemd service observation. */
    internal sealed class StartupRecord : Object {
        /** Desktop filename or canonical unit name. */
        public string id { get; private set; }
        /** Display name, never interpreted as markup. */
        public string name { get; set; default = ""; }
        /** Declared publisher or explicitly labeled installed Debian package maintainer. */
        public string publisher { get; set; default = ""; }
        /** Effective configuration location. */
        public string path { get; set; default = ""; }
        /** Desktop Exec string or observed service arguments; never executed by Processes. */
        public string command { get; set; default = ""; }
        /** Exact executable reported by the service manager, when available. */
        public string executable_path { get; set; default = ""; }
        /** Effective startup eligibility or native unit-file state. */
        public string status { get; set; default = "Unknown"; }
        /** True for an effective user-local desktop file. */
        public bool user_local { get; set; }
        /** True if a lower-priority desktop file exists. */
        public bool has_fallback { get; set; }
        /** True when the desktop entry is structurally readable. */
        public bool valid { get; set; }
        /** True when Hidden or GNOME's autostart flag disables the entry. */
        public bool disabled { get; set; }
        /** GIO ETag of the effective file for optimistic concurrency. */
        public string etag { get; set; default = ""; }
        /** SHA-256 of the effective contents for stale-selection detection. */
        public string digest { get; set; default = ""; }
        /** Original unmodified desktop file bytes as UTF-8 text. */
        public string contents { get; set; default = ""; }
        /** Manager-scoped service identity, absent for desktop entries. */
        public ServiceRecord? service { get; set; }
        /** Last completed activation duration in microseconds, or unknown. */
        public uint64 activation_us { get; set; default = uint64.MAX; }
        /** CPU nanoseconds from an early login observation or completed oneshot, or unknown. */
        public uint64 cpu_ns { get; set; default = uint64.MAX; }
        /** Storage bytes from an early login observation or completed oneshot, or unknown. */
        public uint64 io_bytes { get; set; default = uint64.MAX; }
        /** Explains the origin and limits of startup measurements. */
        public string measurement { get; set; default = "Not measured"; }

        /** Creates a row with a stable source identifier. */
        public StartupRecord (string id) {
            this.id = id;
            name = id;
        }

        /** Returns an ordinal impact from qualified counters or activation latency. */
        public uint64 impact_rank () {
            if (cpu_ns != uint64.MAX && io_bytes != uint64.MAX) {
                if (cpu_ns >= 1000000000 || io_bytes >= 3 * 1024 * 1024) {
                    return 2;
                }
                return cpu_ns >= 300000000 || io_bytes >= 300 * 1024 ? 1 : 0;
            }
            if (activation_us == uint64.MAX) {
                return uint64.MAX;
            }
            return activation_us >= 2000000 ? 2 : (activation_us >= 500000 ? 1 : 0);
        }

        /** Classifies qualified resource observations separately from activation latency. */
        public string impact () {
            var rank = impact_rank ();
            if (rank == uint64.MAX) {
                return "Not measured";
            }
            string[] labels = { "Low", "Medium", "High" };
            return labels[(int) rank] + (cpu_ns != uint64.MAX && io_bytes != uint64.MAX ?
                " (observed cost)" : " (latency)");
        }

        /** Filters across identity, command, source and status. */
        public bool matches (string query) {
            return name.down ().contains (query) || id.down ().contains (query) ||
                command.down ().contains (query) || path.down ().contains (query) ||
                status.down ().contains (query) || publisher.down ().contains (query);
        }
    }

    /** One immutable-after-publication startup inventory. */
    internal sealed class StartupSnapshot : Object {
        /** Effective desktop and user-service rows. */
        public ListStore records { get; private set; }
        /** Partial discovery or measurement warnings. */
        public string warning { get; private set; default = ""; }

        /** Allocates the inventory without contacting the host. */
        public StartupSnapshot () {
            records = new ListStore (typeof (StartupRecord));
        }

        /** Appends bounded diagnostic text. */
        public void warn (string message) {
            if (warning.length < 2048) {
                warning += (warning == "" ? "" : " · ") + message;
            }
        }
    }
}
