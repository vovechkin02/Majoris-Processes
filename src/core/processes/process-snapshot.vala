namespace Processes {
    /** A complete scan published once; never modified by the sampler after publication. */
    internal sealed class ProcessSnapshot : Object {
        /** Observations indexed by the PID visible during this scan. */
        public HashTable<int, ProcessSample> samples { get; private set; }
        /** True for read-only cached presentation; never a rate baseline. */
        public bool shared { get; set; }
        /** Number of validated lifetimes in the source cache before the desktop cap. */
        public uint shared_rows { get; set; }
        /** Whether the source or desktop observation is incomplete. */
        public bool shared_incomplete { get; set; }
        /** Monotonic sample time in microseconds. */
        public int64 time_us { get; private set; }
        /** Realtime at completed process scan, used only to qualify fresh vendor samples. */
        public int64 completed_real_us { get; set; }
        /** Monotonic time paired with the completed realtime sample. */
        public int64 completed_mono_us { get; set; }
        /** Numeric PID entries encountered, including inaccessible or exited lifetimes. */
        public uint candidates { get; set; }
        /** True when the scan encountered a descriptor collection limit. */
        public bool graphics_limited { get; set; }
        /** Aggregate CPU ticks across all logical CPUs, excluding guest double counting. */
        public uint64 host_ticks { get; set; }
        /** Number of logical processor records in the same host sample. */
        public uint logical_cpus { get; set; }
        /** Host CPU percentage, or negative for the first observation. */
        public double cpu_percent { get; set; default = -1; }
        /** Idle and I/O wait ticks used for host CPU calculation. */
        public uint64 idle_ticks { get; set; }
        /** Total host memory in bytes, or zero when unknown. */
        public uint64 memory_total { get; set; }
        /** Available host memory in bytes, or negative when unknown. */
        public int64 memory_available { get; set; default = -1; }

        /** Current-user application-unit counters indexed by exact cgroup path. */
        public HashTable<string, ScopeNetwork> network_scopes { get; private set; }
        /** Readable top-level package energy domains, excluding overlapping subdomains. */
        public HashTable<string, PackageEnergy> package_energy { get; set; }

        /** Allocates a scan with the supplied monotonic timestamp. */
        public ProcessSnapshot (int64 time_us) {
            this.time_us = time_us;
            samples = new HashTable<int, ProcessSample> (direct_hash, direct_equal);
            network_scopes = new HashTable<string, ScopeNetwork> (str_hash, str_equal);
            package_energy = new HashTable<string, PackageEnergy> (str_hash, str_equal);
        }

        /** Resolves a parent only when its observed lifetime precedes its child. */
        public ProcessSample? parent_of (ProcessSample sample) {
            var parent = samples.lookup (sample.record.parent_pid);
            if (parent == null) {
                return null;
            }
            var parent_id = parent.record.identity;
            var child_id = sample.record.identity;
            if (parent_id.start_time_ticks > child_id.start_time_ticks ||
                (parent_id.start_time_ticks == child_id.start_time_ticks &&
                 parent_id.pid >= child_id.pid)) {
                return null;
            }
            return parent;
        }

        /** Calculates deltas only for matching lifetimes and nondecreasing counters. */
        public void calculate_rates (ProcessSnapshot? previous) {
            if (previous == null || time_us <= previous.time_us) {
                return;
            }
            double seconds = (time_us - previous.time_us) / 1000000.0;
            uint64 total = previous.host_ticks > 0 && host_ticks > previous.host_ticks ?
                host_ticks - previous.host_ticks : 0;
            if (total > 0 && idle_ticks >= previous.idle_ticks) {
                uint64 idle = idle_ticks - previous.idle_ticks;
                cpu_percent = 100.0 * (1.0 - (double) uint64.min (idle, total) / total);
            }
            network_scopes.foreach ((path, scope) => {
                scope.calculate (previous.network_scopes.lookup (path), seconds);
            });
            var owners = new HashTable<string, string> (str_hash, str_equal);
            var ambiguous = new HashTable<string, bool> (str_hash, str_equal);
            // Resolve only visible current-user processes in a canonical ancestor scope.
            uint uid = Native.current_uid ();
            samples.foreach ((pid, sample) => {
                if (sample.record.uid != uid) {
                    return;
                }
                var path = sample.cgroup;
                while (path != "" && path != "/") {
                    var scope = network_scopes.lookup (path);
                    if (scope != null) {
                        sample.network_scope = scope;
                        var owner = owners.lookup (path);
                        if (owner == null) {
                            owners.insert (path, sample.app_id);
                        } else if (owner != sample.app_id) {
                            ambiguous.insert (path, true);
                        }
                        break;
                    }
                    path = Path.get_dirname (path);
                    if (path == ".") {
                        break;
                    }
                }
            });
            samples.foreach ((pid, sample) => {
                if (sample.network_scope != null &&
                    ambiguous.contains (sample.network_scope.path)) {
                    sample.network_scope = null;
                }
            });
            double watts = PackageEnergy.watts (package_energy, previous.package_energy, seconds);
            uint64 busy = total > 0 && idle_ticks >= previous.idle_ticks &&
                idle_ticks - previous.idle_ticks < total ?
                total - (idle_ticks - previous.idle_ticks) : 0;
            double observed_ticks = 0;
            samples.foreach ((pid, sample) => {
                var old = previous.samples.lookup (pid);
                if (old != null && sample.record.identity.matches (old.record.identity) &&
                    sample.cpu_ticks >= old.cpu_ticks) {
                    observed_ticks += sample.cpu_ticks - old.cpu_ticks;
                }
            });
            double clock_difference = (double) (completed_real_us - previous.completed_real_us) -
                (completed_mono_us - previous.completed_mono_us);
            bool clock_stable = previous.completed_real_us > 0 &&
                completed_real_us > previous.completed_real_us &&
                completed_mono_us > previous.completed_mono_us &&
                clock_difference > -250000 && clock_difference < 250000;
            samples.foreach ((pid, sample) => {
                var old = previous.samples.lookup (pid);
                if (old == null || !sample.record.identity.matches (old.record.identity)) {
                    return;
                }
                if (sample.payload != null) {
                    sample.payload_rate = sample.payload.rate (old.payload);
                }
                sample.drm.engines.foreach ((key, engine) => {
                    if (!engine.accelerator) {
                        sample.graphics.add (key, engine.usage (old.drm.engines.lookup (key),
                            seconds));
                    }
                });
                if (clock_stable && sample.executable != "" && sample.executable == old.executable) {
                    sample.nvml.foreach ((device, reading) => {
                        if (reading.timestamp_us <= previous.completed_real_us ||
                            reading.timestamp_us > completed_real_us) {
                            return;
                        }
                        string[] names = { "compute", "memory-controller", "encode", "decode" };
                        for (int index = 0; index < names.length; index++) {
                            sample.graphics.add (device + "/nvml/" + pid.to_string () + "/" +
                                names[index], reading.values[index]);
                        }
                    });
                }
                sample.gpu_percent = sample.graphics.peak ();
                if (watts >= 0 && busy > 0 && observed_ticks <= busy &&
                    sample.cpu_ticks >= old.cpu_ticks && sample.executable != "" &&
                    sample.executable == old.executable && sample.app_id == old.app_id) {
                    sample.energy_watts = watts * (sample.cpu_ticks - old.cpu_ticks) / busy;
                }
                sample.accelerator_percent = sample.drm.graphics_usage (old.drm, seconds, true);
                if (total > 0 && sample.cpu_ticks >= old.cpu_ticks) {
                    sample.cpu_percent = double.min (100.0,
                        100.0 * (sample.cpu_ticks - old.cpu_ticks) / total);
                }
                if (sample.read_bytes >= 0 && old.read_bytes >= 0 &&
                    sample.write_bytes >= 0 && old.write_bytes >= 0 &&
                    sample.read_bytes >= old.read_bytes && sample.write_bytes >= old.write_bytes) {
                    sample.disk_rate = ((double) (sample.read_bytes - old.read_bytes) +
                        (double) (sample.write_bytes - old.write_bytes)) / seconds;
                }
            });
        }
    }
}
