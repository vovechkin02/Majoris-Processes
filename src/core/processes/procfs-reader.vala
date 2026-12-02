namespace Processes {
    /** Reads Linux procfs without requiring elevated privileges; used on a worker thread. */
    internal sealed class ProcfsReader : Object {
        /** Procfs mount or test fixture directory. */
        private string root;
        /** Desktop executable index, populated once per reader. */
        private ApplicationCatalog catalog = new ApplicationCatalog ();

        /** Cached Debian package ownership for visible executable paths. */
        private PackageCatalog packages = new PackageCatalog ();

        /** Uses the real procfs by default; fixtures can supply an isolated root. */
        public ProcfsReader (string root = "/proc") {
            this.root = root;
        }

        /** Scans visible PIDs, skipping exited or unreadable records and honoring cancellation. */
        public ProcessSnapshot scan (Cancellable cancellable) throws Error {
            cancellable.set_error_if_cancelled ();
            var snapshot = new ProcessSnapshot (get_monotonic_time ());
            read_host (snapshot);
            if (root == "/proc") {
                snapshot.package_energy = PackageEnergy.read ("/sys/class/powercap");
            }
            var drm_reader = new DrmReader ();
            var directory = Dir.open (root);
            string? name;
            while ((name = directory.read_name ()) != null) {
                cancellable.set_error_if_cancelled ();
                int pid;
                if (!int.try_parse (name, out pid) || pid <= 0 || name != pid.to_string ()) {
                    continue;
                }
                snapshot.candidates++;
                var sample = read_process (pid, drm_reader, cancellable);
                if (sample != null) {
                    snapshot.samples.insert (pid, sample);
                }
            }
            snapshot.graphics_limited = drm_reader.limited;
            catalog.classify (snapshot);
            if (root == "/proc") {
                collect_packages (snapshot, cancellable);
                ScopeNetworkReader.collect (snapshot, cancellable);
                var namespace_ids = PerformanceReader.words (field (read_text (
                    root + "/self/status"), "NSpid"));
                if (namespace_ids.length == 1) {
                    PayloadNetworkReader.collect (snapshot, cancellable);
                }
                collect_nvml (snapshot, cancellable);
            }
            snapshot.completed_real_us = get_real_time ();
            snapshot.completed_mono_us = get_monotonic_time ();
            cancellable.set_error_if_cancelled ();
            return snapshot;
        }

        /** Resolves visible local executable ownership without attributing container paths. */
        private void collect_packages (ProcessSnapshot snapshot, Cancellable request) throws Error {
            string[] paths = new string[(int) snapshot.samples.size ()];
            var seen = new HashTable<string, bool> (str_hash, str_equal);
            int count = 0;
            snapshot.samples.foreach ((pid, sample) => {
                if (sample.executable != "" && !seen.contains (sample.executable) &&
                    PackageCatalog.local_process ("/proc/%d".printf (pid))) {
                    seen.insert (sample.executable, true);
                    paths[count++] = sample.executable;
                }
            });
            try {
                packages.resolve (paths[0:count], request);
            } catch (Error error) {
                request.set_error_if_cancelled ();
                return;
            }
            snapshot.samples.foreach ((pid, sample) => {
                var path = "/proc/%d".printf (pid);
                if (sample.executable == "" || !PackageCatalog.local_process (path)) {
                    return;
                }
                var check = parse_stat (pid, read_text (path + "/stat"), sample.record.uid);
                if (check == null || !check.record.identity.matches (sample.record.identity)) {
                    return;
                }
                try {
                    if (FileUtils.read_link (path + "/exe") == sample.executable) {
                        sample.package_name = packages.lookup (sample.executable);
                    }
                } catch (FileError error) {
                    // An exited or replaced executable has no verified host ownership.
                }
            });
        }

        /** Queries recent driver observations and revalidates visible PID lifetimes afterward. */
        private void collect_nvml (ProcessSnapshot snapshot, Cancellable request) throws Error {
            // Driver PIDs can refer to a different namespace; do not map nested namespace PIDs.
            var namespace_ids = PerformanceReader.words (field (read_text (root + "/self/status"),
                "NSpid"));
            if (namespace_ids.length != 1) {
                return;
            }
            int64 earliest = get_real_time () - 5000000;
            var text = Native.nvml_process_snapshot ((uint64) earliest);
            if (text != null) {
                NvmlProcessReader.parse (snapshot, text, earliest, get_real_time ());
            }
            NvmlProcessReader.parse_memory (snapshot, Native.nvml_memory_snapshot () ?? "");
            snapshot.samples.foreach ((pid, sample) => {
                if (sample.nvml.size () == 0 && sample.nvml_memory < 0) {
                    return;
                }
                var check = parse_stat (pid, read_text (root + "/" + pid.to_string () + "/stat"),
                    sample.record.uid);
                if (check == null || !check.record.identity.matches (sample.record.identity)) {
                    sample.nvml.remove_all ();
                    sample.nvml_memory = -1;
                }
            });
            request.set_error_if_cancelled ();
        }

        /** Reads one small procfs text entry, returning empty for missing data. */
        private string read_text (string path) {
            try {
                string text;
                FileUtils.get_contents (path, out text);
                return text;
            } catch (FileError error) {
                return "";
            }
        }

        /** Parses a colon-delimited procfs field without conflating absent and zero values. */
        internal static string field (string text, string key) {
            foreach (var line in text.split ("\n")) {
                if (line.has_prefix (key + ":")) {
                    return line.substring (key.length + 1).strip ();
                }
            }
            return "";
        }

        /** Parses a nonnegative decimal counter; returns negative when absent or invalid. */
        internal static int64 counter (string text) {
            int64 value = 0;
            if (text == "" || !int64.try_parse (text, out value) || value < 0) {
                return -1;
            }
            return value;
        }

        /** Converts a procfs kB field to bytes with overflow and unit checks. */
        internal static int64 memory_bytes (string text) {
            if (!text.has_suffix (" kB")) {
                return -1;
            }
            int64 value = counter (text.substring (0, text.length - 3).strip ());
            if (value < 0 || value > int64.MAX / 1024) {
                return -1;
            }
            return value * 1024;
        }

        /** Parses a stat record using the last closing parenthesis of the command field. */
        internal static ProcessSample? parse_stat (int pid, string stat, uint uid) {
            int first = stat.index_of_char ('(');
            int last = stat.last_index_of_char (')');
            if (first < 1 || last <= first || last + 2 >= stat.length ||
                stat.substring (0, first).strip () != pid.to_string ()) {
                return null;
            }
            var values = stat.substring (last + 2).strip ().split (" ");
            if (values.length < 22) {
                return null;
            }
            int parent;
            int nice_value = 0;
            uint64 start = 0;
            uint64 user_ticks = 0;
            uint64 system_ticks = 0;
            if (!int.try_parse (values[1], out parent) ||
                !uint64.try_parse (values[19], out start) ||
                !uint64.try_parse (values[11], out user_ticks) ||
                !uint64.try_parse (values[12], out system_ticks) ||
                user_ticks > uint64.MAX - system_ticks ||
                !int.try_parse (values[16], out nice_value)) {
                return null;
            }
            try {
                var identity = new ProcessIdentity (pid, start);
                var record = new ProcessRecord (identity, parent,
                    stat.substring (first + 1, last - first - 1).make_valid (), uid);
                var sample = new ProcessSample (record);
                sample.state = values[0];
                uint64 flags;
                if (uint64.try_parse (values[6], out flags)) {
                    sample.kernel_thread = (flags & 0x00200000) != 0;
                }
                sample.cpu_ticks = user_ticks + system_ticks;
                sample.nice_value = nice_value;
                sample.session_id = counter (values[3]);
                sample.thread_count = counter (values[17]);
                sample.user_ticks = counter (values[11]);
                sample.system_ticks = counter (values[12]);
                sample.virtual_bytes = counter (values[20]);
                if (values.length > 36) {
                    sample.last_cpu = counter (values[36]);
                }
                long page_size = Native.page_size ();
                int64 pages = counter (values[21]);
                if (page_size > 0 && pages >= 0 && pages <= int64.MAX / page_size) {
                    sample.resident_bytes = pages * page_size;
                }
                if (values.length > 37) {
                    sample.realtime_priority = counter (values[37]);
                }
                if (values.length > 38) {
                    int policy;
                    if (int.try_parse (values[38], out policy)) {
                        sample.policy = policy;
                    }
                }
                return sample;
            } catch (IOError error) {
                return null;
            }
        }

        /** Reads metadata and verifies that the PID did not change during the observation. */
        private ProcessSample? read_process (int pid, DrmReader drm_reader,
            Cancellable request) throws Error {
            var path = Path.build_filename (root, pid.to_string ());
            var stat = read_text (Path.build_filename (path, "stat"));
            var status = read_text (Path.build_filename (path, "status"));
            var uid_text = field (status, "Uid").split ("\t");
            uint uid = 0;
            if (uid_text.length == 0 || !uint.try_parse (uid_text[0].strip (), out uid)) {
                return null;
            }
            var sample = parse_stat (pid, stat, uid);
            if (sample == null) {
                return null;
            }
            sample.user = catalog.user_name (uid);
            sample.affinity = field (status, "Cpus_allowed_list");
            int64 rss = memory_bytes (field (status, "VmRSS"));
            if (rss >= 0) {
                sample.resident_bytes = rss;
            }
            sample.peak_bytes = memory_bytes (field (status, "VmHWM"));
            sample.swap_bytes = memory_bytes (field (status, "VmSwap"));
            sample.gids = field (status, "Gid");
            sample.capabilities = field (status, "CapEff");
            sample.seccomp = field (status, "Seccomp");
            var voluntary = field (status, "voluntary_ctxt_switches");
            var involuntary = field (status, "nonvoluntary_ctxt_switches");
            if (voluntary != "" && involuntary != "") {
                sample.context_switches = voluntary + " / " + involuntary;
            }
            var io = read_text (Path.build_filename (path, "io"));
            sample.read_bytes = counter (field (io, "read_bytes"));
            sample.write_bytes = counter (field (io, "write_bytes"));
            sample.read_calls = counter (field (io, "syscr"));
            sample.write_calls = counter (field (io, "syscw"));
            try {
                sample.executable = FileUtils.read_link (Path.build_filename (path, "exe"));
                if (root == "/proc") {
                    sample.architecture = Native.executable_architecture (path + "/exe") ?? "";
                }
            } catch (FileError error) {
                // The kernel can deny executable disclosure for another user.
            }
            foreach (var line in read_text (Path.build_filename (path, "cgroup")).split ("\n")) {
                if (line.has_prefix ("0::")) {
                    sample.cgroup = line.substring (3).make_valid ();
                    break;
                }
            }
            sample.command = read_command (Path.build_filename (path, "cmdline"));
            sample.drm = drm_reader.read_process (path, request);
            var check = parse_stat (pid, read_text (Path.build_filename (path, "stat")), uid);
            if (check == null || !check.record.identity.matches (sample.record.identity)) {
                return null;
            }
            return sample;
        }

        /** Converts NUL-delimited arguments to bounded, valid UTF-8 display text. */
        private string read_command (string path) {
            try {
                var stream = File.new_for_path (path).read ();
                var block = stream.read_bytes (8192);
                unowned uint8[]? bytes = block.get_data ();
                if (bytes == null) {
                    return "";
                }
                var text = new StringBuilder ();
                for (int index = 0; index < bytes.length; index++) {
                    text.append_c (bytes[index] == 0 ? ' ' : (char) bytes[index]);
                }
                return text.str.make_valid ().strip ();
            } catch (Error error) {
                return "";
            }
        }

        /** Collects aggregate CPU ticks and memory totals, excluding guest double counting. */
        private void read_host (ProcessSnapshot snapshot) {
            var lines = read_text (Path.build_filename (root, "stat")).split ("\n");
            var cpu = lines.length > 0 ? lines[0] : "";
            foreach (var line in lines) {
                if (line.has_prefix ("cpu") && line.length > 3 &&
                    line[3] >= '0' && line[3] <= '9') {
                    snapshot.logical_cpus++;
                }
            }
            uint64 total = 0;
            uint64 idle = 0;
            int index = 0;
            if (cpu.has_prefix ("cpu ")) {
                foreach (var value in cpu.substring (4).split (" ")) {
                    if (value == "") {
                        continue;
                    }
                    if (index >= 8) {
                        break;
                    }
                    uint64 ticks;
                    if (!uint64.try_parse (value, out ticks) || ticks > uint64.MAX - total) {
                        return;
                    }
                    total += ticks;
                    if (index == 3 || index == 4) {
                        idle += ticks;
                    }
                    index++;
                }
                if (index >= 4) {
                    snapshot.host_ticks = total;
                    snapshot.idle_ticks = idle;
                }
            }
            var memory = read_text (Path.build_filename (root, "meminfo"));
            int64 total_memory = memory_bytes (field (memory, "MemTotal"));
            if (total_memory > 0) {
                snapshot.memory_total = (uint64) total_memory;
            }
            snapshot.memory_available = memory_bytes (field (memory, "MemAvailable"));
        }
    }
}
