namespace Processes {
    /** One DRM engine counter for a deduplicated client on a PCI device. */
    internal sealed class DrmEngine : Object {
        /** Stable PCI address exported by the kernel. */
        public string device { get; private set; }
        /** Driver-defined engine identifier. */
        public string engine { get; private set; }
        /** Nanoseconds spent executing client work, or negative if absent. */
        public int64 busy_ns { get; set; default = -1; }
        /** Busy cycles, for drivers that expose cycle-based accounting. */
        public int64 cycles { get; set; default = -1; }
        /** Total cycles sampled in the same GPU clock domain. */
        public int64 total_cycles { get; set; default = -1; }
        /** Number of identical execution engines represented by the counter. */
        public int64 capacity { get; set; default = 1; }
        /** True for known compute accelerator drivers, not graphics devices. */
        public bool accelerator { get; private set; }

        /** Constructs a counter with explicit device and engine identity. */
        public DrmEngine (string device, string engine, bool accelerator) {
            this.device = device;
            this.engine = engine;
            this.accelerator = accelerator;
        }

        /** Calculates capacity-normalized usage; rejects resets and incompatible observations. */
        public double usage (DrmEngine? old, double seconds) {
            if (old == null || seconds <= 0 || capacity <= 0 || capacity != old.capacity) {
                return -1;
            }
            double value = -1;
            if (cycles >= 0 && old.cycles >= 0 && cycles >= old.cycles &&
                total_cycles > old.total_cycles && old.total_cycles >= 0) {
                value = 100.0 * (cycles - old.cycles) /
                    ((double) (total_cycles - old.total_cycles) * capacity);
            } else if (busy_ns >= 0 && old.busy_ns >= 0 && busy_ns >= old.busy_ns) {
                value = 100.0 * (busy_ns - old.busy_ns) / (seconds * 1000000000.0 * capacity);
            }
            return value >= 0 && value <= 100 ? value : -1;
        }
    }

    /** Read-only DRM client telemetry for a single observed process lifetime. */
    internal sealed class DrmObservation : Object {
        /** Device/client/engine keys prevent duplicate descriptor accounting. */
        public HashTable<string, DrmEngine> engines { get; private set; }
        /** Resident device-local buffer bytes by client; shared buffers may overlap. */
        public HashTable<string, DrmMemory> memory { get; private set; }

        /** Allocates empty observation tables. */
        public DrmObservation () {
            engines = new HashTable<string, DrmEngine> (str_hash, str_equal);
            memory = new HashTable<string, DrmMemory> (str_hash, str_equal);
        }

        /** Finds the busiest observed graphics client engine; not whole-device utilization. */
        public double graphics_usage (DrmObservation old, double seconds, bool accelerator = false) {
            double maximum = -1;
            engines.foreach ((key, engine) => {
                if (engine.accelerator == accelerator) {
                    maximum = double.max (maximum, engine.usage (old.engines.lookup (key), seconds));
                }
            });
            return maximum;
        }

        /** Sums known resident buffers by client; shared buffers can overlap. */
        public double resident_bytes (bool local) {
            double total = -1;
            memory.foreach ((key, client) => {
                double value = local ? client.local_bytes : client.system_bytes;
                if (value >= 0) {
                    total = double.max (total, 0) + value;
                }
            });
            return total;
        }
    }

    /** Device-local and system-resident DRM buffer counters for one client. */
    internal sealed class DrmMemory : Object {
        /** Device-local resident bytes, or negative when not reported. */
        public double local_bytes { get; set; default = -1; }
        /** System-resident bytes, not necessarily exclusively owned by this client. */
        public double system_bytes { get; set; default = -1; }
    }

    /** Bounded, unprivileged reader of standardized DRM fdinfo records. */
    internal sealed class DrmReader : Object {
        /** Upper bound on descriptor checks per collection, not a completeness claim. */
        private const uint MAX_DESCRIPTORS = 32768;
        /** Per-process descriptor budget prevents one process starving the scan. */
        private const uint MAX_PROCESS_DESCRIPTORS = 2048;
        /** Remaining descriptor checks for this collection. */
        private uint remaining = MAX_DESCRIPTORS;

        /** True when a global or per-process descriptor budget prevented further reads. */
        public bool limited { get; private set; }

        /** Reads only descriptors pointing at DRM or accelerator device nodes. */
        public DrmObservation read_process (string path, Cancellable request) throws Error {
            var observation = new DrmObservation ();
            if (remaining == 0) {
                limited = true;
                return observation;
            }
            Dir directory;
            try {
                directory = Dir.open (Path.build_filename (path, "fd"));
            } catch (FileError error) {
                return observation;
            }
            uint count = 0;
            string? name = null;
            while (remaining > 0 && count < MAX_PROCESS_DESCRIPTORS &&
                (name = directory.read_name ()) != null) {
                request.set_error_if_cancelled ();
                remaining--;
                count++;
                if (ProcfsReader.counter (name) < 0) {
                    continue;
                }
                try {
                    var target = FileUtils.read_link (Path.build_filename (path, "fd", name));
                    if (!target.has_prefix ("/dev/dri/") && !target.has_prefix ("/dev/accel/")) {
                        continue;
                    }
                    var file = File.new_for_path (Path.build_filename (path, "fdinfo", name));
                    var stream = file.read (request);
                    var block = stream.read_bytes (65536, request);
                    // Discard truncated records rather than publishing incomplete counters.
                    if (block.get_size () >= 65536) {
                        continue;
                    }
                    unowned uint8[]? data = block.get_data ();
                    if (data != null) {
                        var text = new StringBuilder ();
                        foreach (var byte_value in data) {
                            text.append_c ((char) byte_value);
                        }
                        parse (text.str, observation);
                    }
                } catch (Error error) {
                    request.set_error_if_cancelled ();
                    // Descriptors can close or become inaccessible during the scan.
                }
            }
            if (remaining == 0 || count >= MAX_PROCESS_DESCRIPTORS) {
                limited = true;
            }
            return observation;
        }

        /** Parses a byte counter, accepting only the documented unit spellings. */
        private static double bytes (string text) {
            var fields = PerformanceReader.words (text);
            if (fields.length < 1 || fields.length > 2) {
                return -1;
            }
            int64 value = ProcfsReader.counter (fields[0]);
            if (value < 0) {
                return -1;
            }
            if (fields.length == 1 || fields[1] == "B") {
                return value;
            }
            if (fields[1] == "KiB") {
                return value * 1024.0;
            }
            return fields[1] == "MiB" ? value * 1048576.0 : -1;
        }

        /** Reads a unitless or nanosecond counter without coercing invalid input. */
        private static int64 counter (string text, bool nanoseconds = false) {
            var fields = PerformanceReader.words (text);
            if (nanoseconds ? fields.length != 2 || fields[1] != "ns" : fields.length != 1) {
                return -1;
            }
            return ProcfsReader.counter (fields[0]);
        }

        /** Parses a PCI DRM client, merging duplicate descriptors without summing them. */
        internal static void parse (string text, DrmObservation observation) {
            var driver = ProcfsReader.field (text, "drm-driver");
            var device = ProcfsReader.field (text, "drm-pdev");
            var client = ProcfsReader.field (text, "drm-client-id");
            if (driver == "" || device == "" || driver.contains ("/") || device.contains ("/") ||
                ProcfsReader.counter (client) < 0) {
                return;
            }
            var prefix = device + "/" + driver + "/" + client;
            bool accelerator = driver == "ivpu" || driver == "intel_vpu" ||
                driver == "amdxdna" || driver == "amdxdna_accel_driver";
            foreach (var line in text.split ("\n")) {
                int colon = line.index_of_char (':');
                if (colon < 1) {
                    continue;
                }
                var field = line.substring (0, colon);
                var value = line.substring (colon + 1).strip ();
                string kind = "";
                foreach (var candidate in new string[] { "drm-engine-capacity-", "drm-engine-",
                    "drm-cycles-", "drm-total-cycles-" }) {
                    if (field.has_prefix (candidate)) {
                        kind = candidate;
                        break;
                    }
                }
                if (kind == "" || field.length == kind.length || field.contains ("/")) {
                    continue;
                }
                var name = field.substring (kind.length);
                var key = prefix + "/" + name;
                var engine = observation.engines.lookup (key);
                if (engine == null) {
                    engine = new DrmEngine (device, name, accelerator);
                    observation.engines.insert (key, engine);
                }
                if (kind == "drm-engine-capacity-") {
                    engine.capacity = counter (value);
                } else if (kind == "drm-engine-") {
                    engine.busy_ns = int64.max (engine.busy_ns, counter (value, true));
                } else if (kind == "drm-cycles-") {
                    engine.cycles = int64.max (engine.cycles, counter (value));
                } else {
                    engine.total_cycles = int64.max (engine.total_cycles, counter (value));
                }
            }
            var memory = new DrmMemory ();
            memory.local_bytes = bytes (ProcfsReader.field (text, "drm-resident-vram"));
            if (memory.local_bytes < 0) {
                memory.local_bytes = bytes (ProcfsReader.field (text, "drm-memory-vram"));
            }
            memory.system_bytes = bytes (ProcfsReader.field (text, "drm-resident-system"));
            if (memory.system_bytes < 0) {
                memory.system_bytes = bytes (ProcfsReader.field (text, "drm-resident-memory"));
            }
            observation.memory.insert (prefix, memory);
        }
    }
}
