namespace Processes {
    /** A package energy reading with its counter range; subdomains are excluded. */
    internal sealed class PackageEnergy : Object {
        /** Current cumulative energy in microjoules. */
        public int64 energy_uj { get; private set; }
        /** Maximum counter range in microjoules. */
        public int64 range_uj { get; private set; }

        /** Retains the validated counter and range. */
        public PackageEnergy (int64 energy_uj, int64 range_uj) {
            this.energy_uj = energy_uj;
            this.range_uj = range_uj;
        }

        /** Reads top-level package domains only, bounded to 64 directory entries. */
        public static HashTable<string, PackageEnergy> read (string root) {
            var result = new HashTable<string, PackageEnergy> (str_hash, str_equal);
            try {
                var directory = Dir.open (root);
                string? name = null;
                uint count = 0;
                while (count++ < 64 && (name = directory.read_name ()) != null) {
                    if (name.split (":").length != 2) {
                        continue;
                    }
                    try {
                        var path = Path.build_filename (root, name);
                        string label;
                        string energy;
                        string range;
                        FileUtils.get_contents (Path.build_filename (path, "name"), out label);
                        if (!label.strip ().has_prefix ("package-")) {
                            continue;
                        }
                        FileUtils.get_contents (Path.build_filename (path, "energy_uj"),
                            out energy);
                        FileUtils.get_contents (Path.build_filename (path, "max_energy_range_uj"),
                            out range);
                        int64 value = ProcfsReader.counter (energy.strip ());
                        int64 maximum = ProcfsReader.counter (range.strip ());
                        if (value >= 0 && maximum > value) {
                            result.insert (name, new PackageEnergy (value, maximum));
                        }
                    } catch (FileError error) {
                        // Unreadable domains are unavailable, not zero-energy domains.
                    }
                }
            } catch (FileError error) {
                // RAPL is optional and may require privileges not granted to Processes.
            }
            return result;
        }

        /** Returns observed package watts, rejecting missing domains, resets and long gaps. */
        public static double watts (HashTable<string, PackageEnergy> current,
            HashTable<string, PackageEnergy> previous, double seconds) {
            if (seconds <= 0 || seconds > 30 || current.size () == 0 ||
                current.size () != previous.size ()) {
                return -1;
            }
            bool valid = true;
            double total = 0;
            current.foreach ((name, value) => {
                var old = previous.lookup (name);
                if (old == null || old.range_uj != value.range_uj ||
                    old.energy_uj > value.energy_uj) {
                    valid = false;
                } else {
                    total += value.energy_uj - old.energy_uj;
                }
            });
            return valid ? total / (seconds * 1000000.0) : -1;
        }
    }

    /** Deduplicates observed DRM client-engine usage within a process or presentation group. */
    internal sealed class GraphicsUsage : Object {
        /** Percentages indexed by device/driver/client/engine. */
        private HashTable<string, double?> clients =
            new HashTable<string, double?> (str_hash, str_equal);

        /** Cached peak invalidated only by new or increased observations. */
        private double cached_peak = -1;
        /** True when the cached result has not incorporated a changed observation. */
        private bool dirty = true;

        /** Retains the maximum observation for a shared client instead of summing duplicates. */
        public void add (string key, double value) {
            if (value < 0 || value > 100) {
                return;
            }
            double? previous = clients.lookup (key);
            if (previous == null || value > (double) previous) {
                clients.insert (key, value);
                dirty = true;
            }
        }

        /** Merges another observation without transferring ownership or duplicating clients. */
        public void merge (GraphicsUsage other) {
            other.clients.foreach ((key, value) => {
                add (key, (double) value);
            });
        }

        /** Copies display measurements without exposing the mutable client table. */
        public HashTable<string, double?> copy_observations () {
            var result = new HashTable<string, double?> (str_hash, str_equal);
            clients.foreach ((key, value) => {
                result.insert (key, value);
            });
            return result;
        }

        /** Returns the busiest observed device/driver engine, not device-wide utilization. */
        public double peak () {
            if (!dirty) {
                return cached_peak;
            }
            var engines = new HashTable<string, double?> (str_hash, str_equal);
            clients.foreach ((key, value) => {
                var parts = key.split ("/");
                if (parts.length == 4) {
                    var engine = parts[0] + "/" + parts[1] + "/" + parts[3];
                    double? previous = engines.lookup (engine);
                    engines.insert (engine, (previous ?? 0.0) + (double) value);
                }
            });
            double maximum = -1;
            engines.foreach ((key, value) => {
                // Overlapping or incompatible engine counters are not a valid percentage.
                if (value <= 100) {
                    maximum = double.max (maximum, (double) value);
                }
            });
            cached_peak = maximum;
            dirty = false;
            return cached_peak;
        }
    }
}
