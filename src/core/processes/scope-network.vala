namespace Processes {
    /** One systemd application-unit counter observation, never an individual PID total. */
    internal sealed class ScopeNetwork : Object {
        /** Canonical cgroup path belonging to the current user's manager. */
        public string path { get; private set; }
        /** Invocation identifier; a replacement invalidates the interval. */
        public string invocation { get; private set; }
        /** Cumulative IP ingress bytes, or negative when unavailable. */
        public int64 received { get; private set; }
        /** Cumulative IP egress bytes, or negative when unavailable. */
        public int64 sent { get; private set; }
        /** Combined observed throughput, or negative when either counter is absent. */
        public double rate { get; private set; default = -1; }

        /** Constructs a validated unit observation. */
        public ScopeNetwork (string path, string invocation, int64 received, int64 sent) {
            this.path = path;
            this.invocation = invocation;
            this.received = received;
            this.sent = sent;
        }

        /** Reconstructs a display-only interval without providing a counter baseline. */
        public ScopeNetwork.cached (string path, string invocation, double rate) {
            this.path = path;
            this.invocation = invocation;
            this.received = -1;
            this.sent = -1;
            this.rate = rate;
        }

        /** Calculates the observed interval only for the same unit invocation. */
        public void calculate (ScopeNetwork? old, double seconds) {
            if (old == null || old.invocation != invocation || old.path != path ||
                seconds <= 0 || seconds > 30 || old.received < 0 || old.sent < 0 ||
                received < old.received || sent < old.sent) {
                return;
            }
            rate = ((double) (received - old.received) + (double) (sent - old.sent)) / seconds;
        }
    }

    /** Adapts the shared bounded systemd accounting helper to the live process collector. */
    internal sealed class ScopeNetworkReader : Object {
        /** Limits manager requests and matches only visible current-user app units. */
        public static string unit_for (string path, uint uid) {
            var prefix = "/user.slice/user-%u.slice/user@%u.service/".printf (uid, uid);
            if (!path.has_prefix (prefix)) {
                return "";
            }
            foreach (var part in path.substring (prefix.length).split ("/")) {
                if (part.has_prefix ("app-") && part.length <= 244 &&
                    (part.has_suffix (".scope") || part.has_suffix (".service"))) {
                    return part;
                }
            }
            return "";
        }

        /** Reads optional unit observations on the worker, without activating IP accounting. */
        public static void collect (ProcessSnapshot snapshot, Cancellable request) throws Error {
            var units = new HashTable<string, bool> (str_hash, str_equal);
            uint uid = Native.current_uid ();
            snapshot.samples.foreach ((pid, sample) => {
                if (sample.record.uid == uid) {
                    var unit = unit_for (sample.cgroup, uid);
                    if (unit != "" && units.size () < 32) {
                        units.insert (unit, true);
                    }
                }
            });
            if (units.size () == 0) {
                return;
            }
            string[] argv = { "/usr/bin/python3", "-B", HISTORY_HELPER, "scopes" };
            foreach (var unit in units.get_keys ()) {
                argv += unit;
            }
            Subprocess? child = null;
            try {
                child = new Subprocess.newv (argv, SubprocessFlags.STDOUT_PIPE |
                    SubprocessFlags.STDERR_SILENCE);
                string? output;
                string? failure;
                child.communicate_utf8 (null, request, out output, out failure);
                if (!child.get_successful () || output == null || output.length > 262144) {
                    return;
                }
                foreach (var line in output.split ("\n")) {
                    var fields = line.split ("\t");
                    if (fields.length != 4 || fields[1].length != 32) {
                        continue;
                    }
                    var path = Uri.unescape_string (fields[0]);
                    if (path == null || !units.contains (unit_for (path, uid)) ||
                        !path.has_suffix ("/" + unit_for (path, uid))) {
                        continue;
                    }
                    snapshot.network_scopes.insert (path, new ScopeNetwork (path, fields[1],
                        ProcfsReader.counter (fields[2]), ProcfsReader.counter (fields[3])));
                }
            } catch (Error error) {
                if (child != null) {
                    child.force_exit ();
                    try {
                        child.wait (null);
                    } catch (Error wait_error) {
                        warning ("Unable to reap scope accounting: %s", wait_error.message);
                    }
                }
                request.set_error_if_cancelled ();
            }
        }
    }

    /** Aggregates unique process payloads and scope IP rates without mixing their semantics. */
    internal sealed class NetworkUsage : Object {
        /** Observed scope rates indexed by canonical path and invocation. */
        private HashTable<string, ScopeNetwork> scopes =
            new HashTable<string, ScopeNetwork> (str_hash, str_equal);
        /** Combined observed rate; negative when there are no known observations. */
        public double rate { get; private set; default = -1; }
        /** Unique process payload rates, kept separate from IP unit bytes. */
        private HashTable<string, double?> payloads =
            new HashTable<string, double?> (str_hash, str_equal);
        /** Sum of known process payload rates, never added to unit IP rates. */
        public double payload_rate { get; private set; default = -1; }

        /** Adds a process lifetime once, preserving missing observations. */
        public void add_payload (string key, double value) {
            if (value < 0 || payloads.contains (key)) {
                return;
            }
            payloads.insert (key, value);
            payload_rate = double.max (0, payload_rate) + value;
        }

        /** Presents explicitly labeled observations without combining unlike counters. */
        public string display (bool bits = false, bool decimal_units = false) {
            double value = payload_rate >= 0 ? payload_rate : rate;
            if (value < 0) {
                return "—";
            }
            string suffix = payload_rate >= 0 ? " (socket)*" : " (IP)*";
            if (bits) {
                return "%.2f Mb/s".printf (value * 8 / 1000000) + suffix;
            }
            return decimal_units ? "%.1f kB/s".printf (value / 1000) + suffix :
                "%.1f KiB/s".printf (value / 1024) + suffix;
        }

        /** Adds an observed unit once; unknown scopes do not manufacture a zero. */
        public void add (ScopeNetwork? scope) {
            if (scope == null || scope.rate < 0 || scopes.contains (scope.path)) {
                return;
            }
            scopes.insert (scope.path, scope);
            rate = double.max (0, rate) + scope.rate;
        }

        /** Merges the unit observations from another presentation group. */
        public void merge (NetworkUsage other) {
            other.scopes.foreach ((key, scope) => {
                add (scope);
            });
            other.payloads.foreach ((key, value) => {
                add_payload (key, (double) value);
            });
        }
    }
}
