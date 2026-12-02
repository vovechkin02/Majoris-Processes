namespace Processes {
    /** Adapts an owner- and context-validated cache into a read-only process inventory. */
    internal sealed class SharedProcesses : Object {
        /** Keep the same maximum cache age as the personal performance adapter. */
        private const int64 MAX_AGE_US = 45000000;

        /** Reads one frozen inventory through bounded pages, never publishing an incomplete transport. */
        public static ProcessSnapshot? read (Cancellable request) throws Error {
            Subprocess? child = null;
            try {
                string[] argv = { CLI_PATH, "list", "--shared-only", "--shared-pages", "--format", "json" };
                child = new Subprocess.newv (argv, SubprocessFlags.STDOUT_PIPE |
                    SubprocessFlags.STDERR_SILENCE);
                var result = decode_pages (child.get_stdout_pipe (), request);
                child.wait (request);
                request.set_error_if_cancelled ();
                if (!child.get_successful () || result == null ||
                    get_monotonic_time () - result.time_us > MAX_AGE_US) {
                    return null;
                }
                return result;
            } catch (Error error) {
                if (child != null) {
                    child.force_exit ();
                    try {
                        child.wait (null);
                    } catch (Error wait_error) {
                        debug ("Unable to reap process cache reader: %s", wait_error.message);
                    }
                }
                request.set_error_if_cancelled ();
                return null;
            }
        }

        /** Reassembles one complete bounded page sequence, or rejects the entire observation. */
        internal static ProcessSnapshot? decode_pages (InputStream input, Cancellable request) throws Error {
            var stream = new DataInputStream (input);
            ProcessSnapshot? result = null;
            int64 previous = 0;
            int64 expected_rows = -1;
            int64 total_bytes = 0;
            bool finished = false;
            while (true) {
                size_t length;
                string? output = stream.read_line (out length, request);
                if (output == null) {
                    break;
                }
                total_bytes += (int64) length + 1;
                if (finished || length > 4194304 || total_bytes > 67108864) {
                    throw new IOError.INVALID_DATA ("Invalid shared process transport budget");
                }
                var parser = new Json.Parser ();
                parser.load_from_data (output);
                var root = parser.get_root ();
                if (root == null || root.get_node_type () != Json.NodeType.OBJECT) {
                    throw new IOError.INVALID_DATA ("Invalid shared process page");
                }
                unowned Json.Object envelope = root.get_object ();
                var page = decode_envelope (envelope, get_monotonic_time ());
                var total = integer (envelope, "snapshot_rows");
                var desktop_rows = integer (envelope, "desktop_rows");
                if (page == null || integer (envelope, "presentation_version") != 1 ||
                    integer (envelope, "snapshot_stamp") != page.time_us ||
                    integer (envelope, "page_after_pid") != previous ||
                    total < desktop_rows || total > page.candidates || desktop_rows < 0 ||
                    desktop_rows > 20000 || page.samples.size () > 512 ||
                    !envelope.has_member ("next_after_pid") ||
                    boolean (envelope, "coverage_incomplete") !=
                        (total < page.candidates || total > desktop_rows)) {
                    throw new IOError.INVALID_DATA ("Invalid shared process page coverage");
                }
                if (result == null) {
                    result = new ProcessSnapshot (page.time_us);
                    result.shared = true;
                    result.candidates = page.candidates;
                    result.logical_cpus = page.logical_cpus;
                    result.memory_total = page.memory_total;
                    result.memory_available = page.memory_available;
                    result.cpu_percent = page.cpu_percent;
                    result.graphics_limited = page.graphics_limited;
                    result.shared_rows = (uint) total;
                    result.shared_incomplete = total < page.candidates || total > desktop_rows;
                    expected_rows = desktop_rows;
                }
                if (result.time_us != page.time_us || result.candidates != page.candidates ||
                    result.logical_cpus != page.logical_cpus || result.memory_total != page.memory_total ||
                    result.memory_available != page.memory_available || result.cpu_percent != page.cpu_percent ||
                    result.graphics_limited != page.graphics_limited || result.shared_rows != total ||
                    expected_rows != desktop_rows) {
                    throw new IOError.INVALID_DATA ("Shared process generation changed");
                }
                int64 last = previous;
                foreach (var sample in page.samples.get_values ()) {
                    var pid = sample.record.identity.pid;
                    if (pid <= previous || result.samples.contains (pid)) {
                        throw new IOError.INVALID_DATA ("Duplicate or reversed shared process PID");
                    }
                    result.samples.insert (pid, sample);
                    last = int64.max (last, pid);
                }
                if (result.samples.size () > expected_rows) {
                    throw new IOError.INVALID_DATA ("Shared process row budget exceeded");
                }
                finished = envelope.get_null_member ("next_after_pid");
                if (finished ? result.samples.size () != expected_rows :
                    (last <= previous || integer (envelope, "next_after_pid") != last ||
                     result.samples.size () >= expected_rows)) {
                    throw new IOError.INVALID_DATA ("Invalid shared process continuation");
                }
                previous = last;
            }
            request.set_error_if_cancelled ();
            if (!finished || result == null || get_monotonic_time () - result.time_us > MAX_AGE_US) {
                return null;
            }
            return result;
        }

        /** Validates boolean metadata without accepting string or numeric coercion. */
        private static bool boolean (Json.Object item, string key) throws IOError {
            if (!item.has_member (key) || item.get_member (key).get_value_type () != typeof (bool)) {
                throw new IOError.INVALID_DATA ("Invalid cached boolean: " + key);
            }
            return item.get_boolean_member (key);
        }

        /** Validates required integer fields without coercing untrusted JSON types. */
        private static int64 integer (Json.Object item, string key) throws IOError {
            if (!item.has_member (key) || item.get_member (key).get_value_type () != typeof (int64)) {
                throw new IOError.INVALID_DATA ("Invalid cached integer: " + key);
            }
            return item.get_int_member (key);
        }

        /** Reads a required string field from the bounded cache envelope. */
        private static string text (Json.Object item, string key) throws IOError {
            if (!item.has_member (key) || item.get_member (key).get_value_type () != typeof (string)) {
                throw new IOError.INVALID_DATA ("Invalid cached text: " + key);
            }
            return item.get_string_member (key);
        }

        /** Preserves unavailable metrics and rejects invalid numeric values. */
        private static double number (Json.Object item, string key) throws IOError {
            if (item.has_member (key) && item.get_null_member (key)) {
                return -1;
            }
            if (!item.has_member (key) || (item.get_member (key).get_value_type () != typeof (double) &&
                item.get_member (key).get_value_type () != typeof (int64))) {
                throw new IOError.INVALID_DATA ("Invalid cached measurement: " + key);
            }
            var value = item.get_double_member (key);
            if (!(value >= 0 && value <= double.MAX)) {
                throw new IOError.INVALID_DATA ("Invalid cached measurement range");
            }
            return value;
        }

        /** Validates nullable exact byte and count measurements without rounding. */
        private static int64 count (Json.Object item, string key) throws IOError {
            if (item.has_member (key) && item.get_null_member (key)) {
                return -1;
            }
            var value = integer (item, key);
            if (value < 0) {
                throw new IOError.INVALID_DATA ("Negative cached count");
            }
            return value;
        }

        /** Reconstructs display-only metadata; command arguments and compositor evidence stay live-only. */
        private static void presentation (Json.Object item, ProcessSample sample) throws Error {
            sample.app_id = text (item, "app_id");
            sample.app_name = text (item, "app_name");
            var icon = text (item, "app_icon");
            if (icon != "" && icon.length <= 256 && !icon.contains ("/")) {
                sample.app_icon = new ThemedIcon (icon);
            }
            sample.executable = text (item, "executable");
            sample.package_name = text (item, "package_name");
            sample.architecture = text (item, "architecture");
            sample.affinity = text (item, "affinity");
            sample.context_switches = text (item, "context_switches");
            sample.gids = text (item, "gids");
            sample.capabilities = text (item, "capabilities");
            sample.seccomp = text (item, "seccomp");
            var nice = integer (item, "nice");
            var policy = count (item, "policy");
            uint64 ticks = 0;
            var tick_text = text (item, "cpu_ticks");
            if (nice < -20 || nice > 19 || policy > int.MAX ||
                !uint64.try_parse (tick_text, out ticks) || ticks.to_string () != tick_text) {
                throw new IOError.INVALID_DATA ("Invalid cached scheduling fields");
            }
            sample.nice_value = (int) nice;
            sample.policy = (int) policy;
            sample.cpu_ticks = ticks;
            sample.session_id = count (item, "session_id");
            sample.user_ticks = count (item, "user_ticks");
            sample.system_ticks = count (item, "system_ticks");
            sample.last_cpu = count (item, "last_cpu");
            sample.virtual_bytes = count (item, "virtual_bytes");
            sample.peak_bytes = count (item, "peak_bytes");
            sample.swap_bytes = count (item, "swap_bytes");
            sample.read_bytes = count (item, "read_bytes");
            sample.write_bytes = count (item, "write_bytes");
            sample.read_calls = count (item, "read_calls");
            sample.write_calls = count (item, "write_calls");
            sample.nvml_memory = count (item, "nvml_memory");
            sample.accelerator_percent = number (item, "accelerator_percent");
            var memory = new DrmMemory ();
            memory.local_bytes = number (item, "drm_local_bytes");
            memory.system_bytes = number (item, "drm_system_bytes");
            sample.drm.memory.insert (sample.key (), memory);
            if (!item.has_member ("graphics_clients") ||
                item.get_member ("graphics_clients").get_node_type () != Json.NodeType.OBJECT) {
                throw new IOError.INVALID_DATA ("Invalid cached graphics observations");
            }
            unowned Json.Object clients = item.get_object_member ("graphics_clients");
            foreach (var key in clients.get_members ()) {
                var value = number (clients, key);
                if (value < 0 || value > 100 || key.split ("/").length != 4) {
                    throw new IOError.INVALID_DATA ("Invalid cached graphics client");
                }
                sample.graphics.add (key, value);
            }
            sample.gpu_percent = sample.graphics.peak ();
            if (item.has_member ("scope_path")) {
                var path = text (item, "scope_path");
                var invocation = text (item, "scope_invocation");
                var rate = number (item, "scope_rate");
                if (!path.has_prefix ("/") || invocation == "") {
                    throw new IOError.INVALID_DATA ("Invalid cached application-unit identity");
                }
                sample.network_scope = new ScopeNetwork.cached (path, invocation, rate);
            }
        }

        /** Decodes a bounded page; legacy rows remain available to the decoder fixture. */
        public static ProcessSnapshot? decode (string output, int64 now) throws Error {
            var parser = new Json.Parser ();
            parser.load_from_data (output);
            var root = parser.get_root ();
            if (root == null || root.get_node_type () != Json.NodeType.OBJECT) {
                return null;
            }
            return decode_envelope (root.get_object (), now);
        }

        /** Decodes one validated JSON object while retaining the page's original host metadata. */
        private static ProcessSnapshot? decode_envelope (Json.Object envelope, int64 now) throws Error {
            if (integer (envelope, "schema_version") != 1 || text (envelope, "kind") != "processes" ||
                text (envelope, "source") != "personal-monitor") {
                return null;
            }
            var stamp = integer (envelope, "monotonic_us");
            var candidates = integer (envelope, "candidates");
            var logical_cpus = integer (envelope, "logical_cpus");
            if (stamp <= 0 || stamp > now || now - stamp > MAX_AGE_US ||
                candidates < 0 || candidates > uint.MAX || logical_cpus <= 0 ||
                logical_cpus > uint.MAX || !envelope.has_member ("rows") ||
                envelope.get_member ("rows").get_node_type () != Json.NodeType.ARRAY) {
                return null;
            }
            unowned Json.Array rows = envelope.get_array_member ("rows");
            if (rows.get_length () > 20000 || (int64) rows.get_length () > candidates) {
                return null;
            }
            var result = new ProcessSnapshot (stamp);
            result.shared = true;
            bool extended = envelope.has_member ("presentation_version");
            if (extended) {
                if (integer (envelope, "presentation_version") != 1) {
                    return null;
                }
                result.graphics_limited = boolean (envelope, "graphics_limited");
            }
            result.candidates = (uint) candidates;
            result.logical_cpus = (uint) logical_cpus;
            result.memory_total = (uint64) int64.max (0, count (envelope, "memory_total"));
            result.memory_available = count (envelope, "memory_available");
            result.cpu_percent = number (envelope, "host_cpu_percent");
            for (uint index = 0; index < rows.get_length (); index++) {
                unowned Json.Node node = rows.get_element (index);
                if (node.get_node_type () != Json.NodeType.OBJECT) {
                    return null;
                }
                unowned Json.Object item = node.get_object ();
                var pid = integer (item, "pid");
                var parent = integer (item, "parent_pid");
                var uid = integer (item, "uid");
                var ticks = text (item, "start_time_ticks");
                uint64 start = 0;
                if (pid <= 0 || pid > int.MAX || parent < 0 || parent > int.MAX ||
                    uid < 0 || uid >= uint.MAX || !uint64.try_parse (ticks, out start) ||
                    start == 0 || start.to_string () != ticks || result.samples.contains ((int) pid)) {
                    return null;
                }
                var record = new ProcessRecord (new ProcessIdentity ((int) pid, start),
                    (int) parent, text (item, "name"), (uint) uid);
                var sample = new ProcessSample (record);
                sample.user = text (item, "user");
                sample.state = text (item, "state");
                sample.cgroup = text (item, "cgroup");
                if (!item.has_member ("kernel_thread") ||
                    item.get_member ("kernel_thread").get_value_type () != typeof (bool)) {
                    return null;
                }
                sample.kernel_thread = item.get_boolean_member ("kernel_thread");
                sample.cpu_percent = number (item, "cpu_percent");
                sample.resident_bytes = count (item, "resident_bytes");
                sample.disk_rate = number (item, "disk_bytes_per_second");
                sample.payload_rate = number (item, "socket_bytes_per_second");
                sample.gpu_percent = number (item, "gpu_percent");
                sample.energy_watts = number (item, "estimated_cpu_package_watts");
                sample.thread_count = count (item, "threads");
                if (extended) {
                    presentation (item, sample);
                }
                result.samples.insert ((int) pid, sample);
            }
            return result;
        }
    }
}
