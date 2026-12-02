namespace Processes {
    /** An observation published by the sampler and subsequently treated as immutable. */
    internal sealed class PerformanceSnapshot : Object {
        /** Monotonic collection start in microseconds. */
        public int64 time_us { get; private set; }
        /** True for presentation-only personal monitor observations. */
        public bool shared { get; set; default = false; }
        /** Resources in deterministic selection order. */
        public GenericArray<PerformanceResource> resources { get; private set; }
        /** Previous-interval DRM counters indexed by unique visible client and engine. */
        public HashTable<string, ObservedEngine> drm_engines { get; private set; }
        /** Indexed device lookup avoids repeated scans for per-core deltas. */
        private HashTable<string, PerformanceResource> index;

        /** Creates an empty observation at the given monotonic time. */
        public PerformanceSnapshot (int64 time_us) {
            this.time_us = time_us;
            resources = new GenericArray<PerformanceResource> ();
            drm_engines = new HashTable<string, ObservedEngine> (str_hash, str_equal);
            index = new HashTable<string, PerformanceResource> (str_hash, str_equal);
        }

        /** Adds one uniquely identified resource to both views of the observation. */
        public void add (PerformanceResource resource) {
            if (index.contains (resource.id)) {
                return;
            }
            resources.add (resource);
            index.insert (resource.id, resource);
        }

        /** Resolves a device or returns null if not observed. */
        public PerformanceResource? find (string id) {
            return index.lookup (id);
        }

        /** Returns a nonnegative counter delta, or -1 on reset or missing data. */
        public static double delta (PerformanceResource current, PerformanceResource? previous,
            int slot) {
            if (previous == null || slot >= current.counters.length ||
                slot >= previous.counters.length) {
                return -1;
            }
            int64 now = current.counters[slot];
            int64 old = previous.counters[slot];
            return old < 0 || now < old ? -1 : (double) (now - old);
        }

        /** Converts a valid delta to a rate over the actual monotonic interval. */
        public static double rate (double difference, double seconds, double factor = 1) {
            return difference < 0 || seconds <= 0 ? -1 : difference * factor / seconds;
        }
    }
}
