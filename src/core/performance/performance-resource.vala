namespace Processes {
    /** A numeric observation with an explicit unit and an unavailable sentinel. */
    internal sealed class PerformanceMetric : Object {
        /** Stable display label within the resource. */
        public string name { get; private set; }
        /** Unit used for presentation and graph scaling. */
        public string unit { get; private set; }
        /** Nonnegative observation, or -1 when unavailable. */
        public double value { get; private set; }
        /** Fixed graph maximum, or zero for an automatically scaled graph. */
        public double maximum { get; private set; }

        /** Constructs one metric without substituting zero for missing data. */
        public PerformanceMetric (string name, string unit, double value, double maximum = 0) {
            this.name = name;
            this.unit = unit;
            this.value = value;
            this.maximum = maximum;
        }

        /** Formats a measurement consistently for the graph and detail rows. */
        public string format (double observation) {
            if (observation < 0) {
                return "Unavailable";
            }
            if (unit == "B" || unit == "B/s") {
                string[] units = { "B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB" };
                int index = 0;
                while (observation >= 1024 && index < units.length - 1) {
                    observation /= 1024;
                    index++;
                }
                return "%.2f %s%s".printf (observation, units[index],
                    unit == "B/s" ? "/s" : "");
            }
            return "%.2f%s%s".printf (observation, unit == "" ? "" : " ", unit);
        }
    }

    /** Describes one host resource with ordered measurements and raw delta counters. */
    internal sealed class PerformanceResource : Object {
        /** Stable device identity, including kernel generation identifiers when available. */
        public string id { get; private set; }
        /** Human-readable selection label. */
        public string title { get; private set; }
        /** Device information that is not a time series. */
        public string description { get; set; default = ""; }
        /** Metric ordering is fixed for each resource kind, including missing values. */
        public GenericArray<PerformanceMetric> metrics { get; private set; }
        /** Raw counters are private to the collection and delta calculation boundary. */
        public int64[] counters;

        /** Creates an empty resource before the worker fills its measurements. */
        public PerformanceResource (string id, string title) {
            this.id = id;
            this.title = title;
            metrics = new GenericArray<PerformanceMetric> ();
            counters = {};
        }

        /** Merges a secondary provider, preferring valid primary readings of identical units. */
        public void merge_metrics (PerformanceResource secondary) {
            for (uint index = 0; index < secondary.metrics.length; index++) {
                var incoming = secondary.metrics.get (index);
                bool found = false;
                for (uint current = 0; current < metrics.length; current++) {
                    var existing = metrics.get (current);
                    if (existing.name == incoming.name && existing.unit == incoming.unit) {
                        if (existing.value < 0 && incoming.value >= 0) {
                            metrics.set (current, incoming);
                        }
                        found = true;
                        break;
                    }
                }
                if (!found) {
                    var label = incoming.name;
                    for (uint current = 0; current < metrics.length; current++) {
                        if (metrics.get (current).name == label) {
                            label += " (" + incoming.unit + ")";
                            break;
                        }
                    }
                    add (label, incoming.unit, incoming.value, incoming.maximum);
                }
            }
            description += " · " + secondary.description;
        }

        /** Appends a metric in the stable resource-specific order. */
        public void add (string name, string unit, double value, double maximum = 0) {
            metrics.add (new PerformanceMetric (name, unit, value, maximum));
        }
    }
}
