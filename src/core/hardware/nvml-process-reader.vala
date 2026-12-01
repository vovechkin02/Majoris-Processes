namespace Processes {
    /** One driver timestamp and observed per-engine utilization for an NVIDIA process. */
    internal sealed class NvmlProcessReading : Object {
        /** Driver sample realtime timestamp in microseconds. */
        public int64 timestamp_us { get; private set; }
        /** SM, memory-controller, encoder and decoder utilization, or negative if unavailable. */
        public double[] values;

        /** Holds the latest observation for a unique device and process. */
        public NvmlProcessReading (int64 timestamp_us, double[] values) {
            this.timestamp_us = timestamp_us;
            this.values = values;
        }
    }

    /** Decodes bounded NVIDIA observations without conflating them with DRM client counters. */
    internal sealed class NvmlProcessReader : Object {
        /** Deduplicates compute and graphics memory by physical GPU and instance identity. */
        public static void parse_memory (ProcessSnapshot snapshot, string text) {
            var records = new HashTable<string, int64?> (str_hash, str_equal);
            foreach (var line in text.split ("\n")) {
                var fields = line.split ("\t");
                int pid = 0;
                uint gpu_instance;
                uint compute_instance;
                int64 bytes = 0;
                if (fields.length != 5 || fields[0] == "" || fields[0].contains ("/") ||
                    !int.try_parse (fields[1], out pid) || !snapshot.samples.contains (pid) ||
                    !uint.try_parse (fields[2], out gpu_instance) ||
                    !uint.try_parse (fields[3], out compute_instance) ||
                    !int64.try_parse (fields[4], out bytes) || bytes < 0) {
                    continue;
                }
                // A physical GPU allocation can overlap across compute instances; retain
                // the largest report per GPU rather than summing potentially shared memory.
                var key = pid.to_string () + "/" + fields[0];
                int64? old = records.lookup (key);
                if (old == null || bytes > (int64) old) {
                    records.insert (key, bytes);
                }
            }
            records.foreach ((key, bytes) => {
                int pid;
                if (!int.try_parse (key.split ("/")[0], out pid)) {
                    return;
                }
                var sample = snapshot.samples.lookup (pid);
                int64 previous = int64.max (0, sample.nvml_memory);
                sample.nvml_memory = previous + int64.min ((int64) bytes, int64.MAX - previous);
            });
        }

        /** Attaches the latest valid vendor sample for each visible process/device pair. */
        public static void parse (ProcessSnapshot snapshot, string text, int64 earliest_us,
            int64 latest_us) {
            foreach (var line in text.split ("\n")) {
                var fields = line.split ("\t");
                int pid = 0;
                if (fields.length != 7 || fields[0] == "" || fields[0].contains ("/") ||
                    !int.try_parse (fields[1], out pid) || pid <= 0) {
                    continue;
                }
                var sample = snapshot.samples.lookup (pid);
                int64 timestamp = ProcfsReader.counter (fields[2]);
                if (sample == null || timestamp <= earliest_us || timestamp > latest_us) {
                    continue;
                }
                var old = sample.nvml.lookup (fields[0]);
                if (old != null && old.timestamp_us >= timestamp) {
                    continue;
                }
                double[] values = new double[4];
                for (int index = 0; index < values.length; index++) {
                    int64 value = ProcfsReader.counter (fields[index + 3]);
                    values[index] = value <= 100 ? value : -1;
                }
                sample.nvml.insert (fields[0], new NvmlProcessReading (timestamp, values));
            }
        }
    }
}
