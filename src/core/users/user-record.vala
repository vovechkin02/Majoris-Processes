namespace Processes {
    /** One login-manager user or session, or a visible process belonging to it. */
    internal sealed class UserRecord : Object {
        /** Real numeric UID, also used for user-wide process accounting. */
        public uint uid { get; private set; }
        /** User name supplied by logind. */
        public string name { get; private set; }
        /** Session identifier, empty for user-wide rows. */
        public string session { get; private set; }
        /** Unique login-manager bus owner; changes invalidate management targets. */
        public string owner { get; private set; }
        /** Login-manager object path. */
        public string path { get; private set; }
        /** Monotonic creation timestamp; zero prevents management operations. */
        public uint64 timestamp { get; set; }
        /** Realtime creation timestamp in microseconds, or zero when unavailable. */
        public uint64 login_us { get; set; }
        /** Login-manager state. */
        public string state { get; set; default = "—"; }
        /** Session type, class, seat, remote status and service details. */
        public string description { get; set; default = ""; }
        /** Session scope name used for conservative cgroup attribution. */
        public string scope { get; set; default = ""; }
        /** Session leader PID, or zero when unknown. */
        public uint leader { get; set; }
        /** Optional process row; never a login-manager action target. */
        public ProcessSample? process { get; private set; }
        /** Visible process observations assigned to this user or session. */
        public GenericArray<ProcessSample> processes { get; private set; }
        /** True after a successful process scan and valid attribution scope. */
        public bool accounted { get; set; }
        /** Number of visible observations with CPU deltas. */
        public uint cpu_count { get; private set; }
        /** Number of visible observations with resident memory. */
        public uint memory_count { get; private set; }
        /** Number of visible observations with storage deltas. */
        public uint disk_count { get; private set; }
        /** Sum of available host-normalized process CPU percentages. */
        public double cpu { get; private set; }
        /** Sum of visible resident bytes; shared pages can be counted repeatedly. */
        public uint64 memory { get; private set; }
        /** Sum of observed process storage bytes per second. */
        public double disk { get; private set; }
        /** Separate observed socket payload and application-unit IP totals. */
        public NetworkUsage network { get; private set; }
        /** Deduplicated graphics observations for the visible user or session. */
        private GraphicsUsage graphics = new GraphicsUsage ();
        /** Busiest observed device engine across unique clients, not whole-device usage. */
        public double gpu {
            get {
                return graphics.peak ();
            }
        }

        /** Creates a login-manager identity without implying access to its properties. */
        public UserRecord (uint uid, string name, string session, string owner, string path) {
            this.uid = uid;
            this.name = name;
            this.session = session;
            this.owner = owner;
            this.path = path;
            processes = new GenericArray<ProcessSample> ();
            network = new NetworkUsage ();
        }

        /** Creates a process child using the parent identity for selection isolation. */
        public UserRecord.child (UserRecord parent, ProcessSample sample) {
            this (parent.uid, parent.name, parent.session, parent.owner, parent.path);
            timestamp = parent.timestamp;
            process = sample;
            accounted = true;
            state = sample.status_text ();
            add_sample (sample);
        }

        /** Returns a stable row identity including the manager and observed lifetime. */
        public string key () {
            string base_key = owner + ":" + uid.to_string () + ":" + session + ":" + path +
                ":" + timestamp.to_string ();
            return process == null ? base_key : base_key + ":" + process.key ();
        }

        /** Checks session membership using the actual session scope under the UID slice. */
        public bool contains (ProcessSample sample) {
            if (sample.record.uid != uid) {
                return false;
            }
            if (session == "") {
                return true;
            }
            if (scope == "" || scope.contains ("/") || !scope.has_suffix (".scope")) {
                return false;
            }
            var prefix = "/user.slice/user-%u.slice/%s".printf (uid, scope);
            return sample.cgroup == prefix || sample.cgroup.has_prefix (prefix + "/");
        }

        /** Adds an observation once; unknown readings never contribute a fabricated zero. */
        public void add_sample (ProcessSample sample) {
            processes.add (sample);
            if (sample.cpu_percent >= 0) {
                cpu += sample.cpu_percent;
                cpu_count++;
            }
            if (sample.resident_bytes >= 0) {
                uint64 bytes = (uint64) sample.resident_bytes;
                memory += uint64.min (bytes, uint64.MAX - memory);
                memory_count++;
            }
            if (sample.disk_rate >= 0) {
                disk += sample.disk_rate;
                disk_count++;
            }
            graphics.merge (sample.graphics);
            network.add_payload (sample.key (), sample.payload_rate);
            if (session == "" && process == null) {
                network.add (sample.network_scope);
            }
        }

        /** Formats the login timestamp in the local timezone without treating zero as epoch. */
        public string login_text () {
            // Keep conversion within the range supported by GLib DateTime.
            if (login_us == 0 || login_us / 1000000 >= 253402214400UL) {
                return "—";
            }
            var date = new DateTime.from_unix_local ((int64) (login_us / 1000000));
            return date == null ? "—" : date.format ("%Y-%m-%d %H:%M:%S");
        }

        /** Allows only operations applicable to this observed login-manager object. */
        public bool allows (string action) {
            if (process != null || timestamp == 0 || path == "") {
                return false;
            }
            if (session == "") {
                return action == "terminate-user";
            }
            return action == "lock" || action == "activate" || action == "terminate";
        }
    }
}
