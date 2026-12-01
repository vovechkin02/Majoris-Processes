namespace Processes {
    /** Immutable metric identity list, reused across observations with an unchanged layout. */
    internal sealed class HistoryLayout : Object {
        /** Metric identities combine names and units rather than unstable array positions. */
        public string[] keys;

        /** Builds a layout only when the resource's measurement identities change. */
        public HistoryLayout (PerformanceResource resource) {
            keys = new string[resource.metrics.length];
            for (uint index = 0; index < resource.metrics.length; index++) {
                var metric = resource.metrics.get (index);
                keys[index] = metric.name + "\n" + metric.unit;
            }
        }

        /** Checks a published resource's ordered metric identities before reusing its layout. */
        public bool matches (PerformanceResource resource) {
            if (keys.length != resource.metrics.length) {
                return false;
            }
            for (uint index = 0; index < resource.metrics.length; index++) {
                var metric = resource.metrics.get (index);
                var key = keys[index];
                if (!key.has_prefix (metric.name + "\n") ||
                    key.substring (metric.name.length + 1) != metric.unit) {
                    return false;
                }
            }
            return true;
        }
    }

    /** Compact numeric values for one device; layouts are shared with the preceding frame. */
    internal sealed class HistoryValues : Object {
        /** Metric values in their stable resource-specific order. */
        public double[] values;
        /** Immutable identity list shared with compatible neighboring observations. */
        public HistoryLayout layout { get; private set; }

        /** Copies only numbers, not the full collection's device metadata. */
        public HistoryValues (PerformanceResource resource, HistoryLayout? previous = null) {
            layout = previous != null && previous.matches (resource) ? previous :
                new HistoryLayout (resource);
            values = new double[resource.metrics.length];
            for (uint index = 0; index < resource.metrics.length; index++) {
                values[index] = resource.metrics.get (index).value;
            }
        }
    }

    /** Compact historical observation, with missing devices represented by absent entries. */
    internal sealed class HistoryFrame : Object {
        /** Monotonic sample timestamp. */
        public int64 time_us { get; private set; }
        /** True after a sampling restart; charts must not bridge this boundary. */
        public bool break_before { get; private set; }
        /** Device measurements at this instant. */
        private HashTable<string, HistoryValues> values;

        /** Takes a numeric copy of a published snapshot. */
        public HistoryFrame (PerformanceSnapshot snapshot, bool break_before = false,
            HistoryFrame? previous = null) {
            this.break_before = break_before;
            time_us = snapshot.time_us;
            values = new HashTable<string, HistoryValues> (str_hash, str_equal);
            for (uint index = 0; index < snapshot.resources.length; index++) {
                var resource = snapshot.resources.get (index);
                var old = previous == null ? null : previous.values.lookup (resource.id);
                values.insert (resource.id, new HistoryValues (resource,
                    old == null ? null : old.layout));
            }
        }

        /** Returns the stable identity for the selected metric in this observation. */
        public string? metric_key (string id, uint metric) {
            var entry = values.lookup (id);
            return entry == null || metric >= entry.layout.keys.length ? null :
                entry.layout.keys[metric];
        }

        /** Resolves a named and unit-qualified metric across changes in device layout. */
        public double get_named_value (string id, string? key) {
            var entry = values.lookup (id);
            if (entry == null || key == null) {
                return -1;
            }
            for (uint index = 0; index < entry.layout.keys.length; index++) {
                if (entry.layout.keys[index] == key) {
                    return entry.values[index];
                }
            }
            return -1;
        }

        /** Returns the observed number or -1 for an absent device or metric. */
        public double get_value (string id, uint metric) {
            var entry = values.lookup (id);
            if (entry == null || metric >= entry.values.length) {
                return -1;
            }
            return entry.values[metric];
        }
    }

    /** Holds a bounded five-minute history on the GTK main context. */
    internal sealed class PerformanceHistory : Object {
        /** Maximum retention in microseconds. */
        private const int64 RETENTION_US = 300000000;
        /** Upper bound even if refresh frequency changes or the clock is synthetic. */
        private const uint CAPACITY = 301;
        /** Chronological frames; only the oldest entry is removed on expiration. */
        public GenericArray<HistoryFrame> frames { get; private set; }

        /** Initializes an empty history. */
        public PerformanceHistory () {
            frames = new GenericArray<HistoryFrame> ();
        }

        /** Clears history when collection is deliberately restarted. */
        public void clear () {
            frames = new GenericArray<HistoryFrame> ();
        }

        /** Appends strictly increasing samples and expires old frames. */
        public void append (PerformanceSnapshot snapshot, bool break_before = false) {
            if (frames.length > 0 &&
                frames.get (frames.length - 1).time_us >= snapshot.time_us) {
                return;
            }
            var previous = frames.length == 0 ? null : frames.get (frames.length - 1);
            frames.add (new HistoryFrame (snapshot, break_before, previous));
            while (frames.length > CAPACITY ||
                snapshot.time_us - frames.get (0).time_us > RETENTION_US) {
                frames.remove_index (0);
            }
        }
    }
}
