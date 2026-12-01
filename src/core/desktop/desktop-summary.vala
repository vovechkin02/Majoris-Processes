namespace Processes {
    /** Reduces device observations to a small, explicitly labeled desktop summary. */
    internal sealed class DesktopSummary : Object {
        /** Stable resource ID used by the compact history. */
        public const string RESOURCE = "desktop-summary";
        /** Number of exported graph measurements. */
        public const int COUNT = 5;

        /** Finds a named measurement, preserving missing values. */
        public static double metric (PerformanceResource? resource, string name) {
            if (resource != null) {
                for (uint index = 0; index < resource.metrics.length; index++) {
                    var entry = resource.metrics.get (index);
                    if (entry.name == name) {
                        return entry.value;
                    }
                }
            }
            return -1;
        }

        /** Creates a compact observation without summing overlapping device activity. */
        public static PerformanceSnapshot summarize (PerformanceSnapshot source) {
            double disk = -1;
            double network = -1;
            double gpu = -1;
            for (uint index = 0; index < source.resources.length; index++) {
                var resource = source.resources.get (index);
                if (resource.id.has_prefix ("disk:")) {
                    disk = double.max (disk, metric (resource, "Active time"));
                } else if (resource.id.has_prefix ("network:") &&
                    !resource.description.has_prefix ("Loopback")) {
                    double receive = metric (resource, "Receive");
                    double send = metric (resource, "Send");
                    if (receive >= 0 && send >= 0) {
                        network = double.max (network, receive + send);
                    }
                } else if (resource.id.has_prefix ("gpu:") ||
                    resource.id.has_prefix ("nvml:")) {
                    gpu = double.max (gpu, metric (resource, "Utilization"));
                }
            }
            var result = new PerformanceSnapshot (source.time_us);
            var summary = new PerformanceResource (RESOURCE, "Desktop monitoring");
            summary.add ("CPU", "%", metric (source.find ("cpu"), "Utilization"), 100);
            summary.add ("Memory", "%", metric (source.find ("memory"), "Utilization"), 100);
            summary.add ("Busiest disk", "%", disk, 100);
            summary.add ("Busiest network interface", "B/s", network);
            summary.add ("Busiest measured GPU", "%", gpu, 100);
            result.add (summary);
            return result;
        }
    }

    /** Detects sustained high resource usage without warning on missing data. */
    internal sealed class ResourceAlert : Object {
        /** Number of consecutive high observations required. */
        private const uint REQUIRED = 3;
        /** Number of consecutive high observations since recovery. */
        private uint count;
        /** Suppresses repeat notifications until a valid recovery observation. */
        private bool active;

        /** Returns true once per high episode; unavailable samples reset the streak. */
        public bool observe (double value, double threshold, double recovery) {
            if (value < 0) {
                count = 0;
                return false;
            }
            if (value <= recovery) {
                reset ();
            } else if (value < threshold) {
                count = 0;
            } else if (!active) {
                count++;
                if (count >= REQUIRED) {
                    active = true;
                    return true;
                }
            }
            return false;
        }

        /** Resets the incident when monitoring is disabled or restarted. */
        public void reset () {
            count = 0;
            active = false;
        }
    }
}
