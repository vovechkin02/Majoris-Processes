namespace Processes {
    /** Loads bounded, read-only information for one validated Linux process lifetime. */
    internal sealed class ProcessInspector : Object {
        /** Maximum bytes per kernel text entry, including maps and environment. */
        private const int MAX_BYTES = 1024 * 1024;
        /** Maximum entries inspected per descriptor or thread directory. */
        private const uint MAX_ENTRIES = 4096;
        /** Procfs mount, injectable for deterministic tests. */
        private string root;

        /** Creates an inspector without reading sensitive process data. */
        public ProcessInspector (string root = "/proc") {
            this.root = root;
        }

        /** Reads only the chosen section, rejecting stale identities and canceled requests. */
        public string inspect (ProcessIdentity identity, uint section, Cancellable request)
            throws Error {
            var path = Path.build_filename (root, identity.pid.to_string ());
            verify_identity (path, identity, request);
            var output = new StringBuilder ();
            switch (section) {
                case 0:
                    general (path, identity, output, request);
                    break;
                case 1:
                    resources (path, output, request);
                    break;
                case 2:
                    threads (path, output, request);
                    break;
                case 3:
                    descriptors (path, output, request, null);
                    break;
                case 4:
                    append_file (path, "maps", "Mapped ranges (kernel format)", output, request);
                    append_file (path, "smaps", "Per-region memory accounting (kernel kB)",
                        output, request);
                    break;
                case 5:
                    network (path, output, request);
                    break;
                case 6:
                    security (path, output, request);
                    break;
                case 7:
                    append_file (path, "environ", "Initial environment (may contain secrets)",
                        output, request, true);
                    break;
                case 8:
                    append_file (path, "limits", "Soft and hard resource limits", output, request);
                    break;
                case 9:
                    append_file (path, "cgroup", "Control groups", output, request);
                    append_file (path, "wchan", "Main-thread waiting channel", output, request);
                    append_file (path, "schedstat", "Scheduler accounting (kernel format)",
                        output, request);
                    break;
                default:
                    throw new IOError.INVALID_ARGUMENT ("Unknown process property section");
            }
            verify_identity (path, identity, request);
            return output.str.make_valid ();
        }

        /** Revalidates an observed descriptor before revealing its host-visible path. */
        public string verify_descriptor (ProcessIdentity identity, string descriptor,
            string expected, Cancellable request) throws Error {
            var path = Path.build_filename (root, identity.pid.to_string ());
            verify_identity (path, identity, request);
            if (root != "/proc" || !numeric_entry (descriptor) || !Path.is_absolute (expected) ||
                expected.has_suffix (" (deleted)") || !PackageCatalog.local_process (path)) {
                throw new IOError.NOT_SUPPORTED ("Descriptor is not in the local file system view");
            }
            var target = FileUtils.read_link (Path.build_filename (path, "fd", descriptor));
            if (target != expected) {
                throw new IOError.NOT_FOUND ("The descriptor target changed; refresh before opening");
            }
            verify_identity (path, identity, request);
            return target;
        }

        /** Refuses disclosure when the PID has exited or no longer denotes the chosen lifetime. */
        private void verify_identity (string path, ProcessIdentity identity, Cancellable request)
            throws Error {
            var stat = read_bounded (Path.build_filename (path, "stat"), request);
            var current = ProcfsReader.parse_stat (identity.pid, stat, 0);
            if (current == null || !current.record.identity.matches (identity)) {
                throw new IOError.NOT_FOUND ("The selected process lifetime is no longer available");
            }
        }

        /** Reads at most one MiB plus one probe byte; preserves NUL boundaries for display. */
        private string read_bounded (string path, Cancellable request, bool nul_records = false)
            throws Error {
            var stream = File.new_for_path (path).read (request);
            var text = new StringBuilder ();
            int remaining = MAX_BYTES;
            while (remaining > 0) {
                request.set_error_if_cancelled ();
                var block = stream.read_bytes (int.min (remaining, 16384), request);
                unowned uint8[]? bytes = block.get_data ();
                if (bytes == null || bytes.length == 0) {
                    break;
                }
                for (int index = 0; index < bytes.length; index++) {
                    uint8 value = bytes[index];
                    if (value == 0) {
                        text.append_c (nul_records ? '\n' : ' ');
                    } else if (value < 32 && value != 9 && value != 10) {
                        text.append_printf ("\\x%02x", (uint) value);
                    } else {
                        text.append_c ((char) value);
                    }
                }
                remaining -= bytes.length;
            }
            if (remaining == 0 && stream.read_bytes (1, request).get_size () > 0) {
                text.append ("\n[Truncated at the inspection byte limit]\n");
            }
            return text.str.make_valid ();
        }

        /** Appends optional files with explicit errors but never suppresses cancellation. */
        private void append_file (string path, string file, string heading, StringBuilder output,
            Cancellable request, bool nul_records = false) throws Error {
            output.append_printf ("%s\n", heading);
            try {
                var text = read_bounded (Path.build_filename (path, file), request, nul_records);
                output.append (text == "" ? "(empty)" : text);
                output.append ("\n\n");
            } catch (Error error) {
                request.set_error_if_cancelled ();
                output.append ("Unavailable (not exposed or permission denied)\n\n");
            }
        }

        /** Presents a selected status field without guessing missing values. */
        private void append_field (StringBuilder output, string status, string field) {
            var value = ProcfsReader.field (status, field);
            output.append_printf ("%s: %s\n", field, value == "" ? "—" : value);
        }

        /** Returns a symbolic-link target without following the target or opening its contents. */
        private string link_target (string path) {
            try {
                return FileUtils.read_link (path).make_valid ();
            } catch (FileError error) {
                return "Unavailable";
            }
        }

        /** Displays identity, executable, working directory, command and namespaces. */
        private void general (string path, ProcessIdentity identity, StringBuilder output,
            Cancellable request) throws Error {
            var status = read_bounded (Path.build_filename (path, "status"), request);
            foreach (var field in new string[] { "Name", "State", "Pid", "PPid", "Uid", "Gid",
                "Tgid", "NSpid", "Threads" }) {
                append_field (output, status, field);
            }
            output.append_printf ("Start ticks: %s\n", identity.start_time_ticks.to_string ());
            if (root == "/proc") {
                int priority = Native.get_io_priority (identity.pid, identity.start_time_ticks);
                if (priority >= 0) {
                    string[] classes = { "Default", "Real-time", "Best effort", "Idle" };
                    int class_index = (priority >> 13) & 7;
                    string class_name = class_index < classes.length ? classes[class_index] :
                        "Other";
                    output.append_printf ("Main-thread I/O priority: %s (level %d)\n",
                        class_name, priority & 7);
                } else {
                    output.append ("Main-thread I/O priority: —\n");
                }
            }
            long ticks_per_second = Native.clock_ticks ();
            if (ticks_per_second > 0) {
                double start_seconds = (double) identity.start_time_ticks / ticks_per_second;
                output.append_printf ("Start seconds since boot: %.2f\n", start_seconds);
                try {
                    var uptime = read_bounded (Path.build_filename (root, "uptime"), request);
                    double seconds;
                    if (double.try_parse (uptime.split (" ")[0], out seconds) &&
                        seconds >= start_seconds) {
                        output.append_printf ("Elapsed seconds: %.2f\n", seconds - start_seconds);
                    }
                } catch (Error error) {
                    request.set_error_if_cancelled ();
                }
            }
            foreach (var link in new string[] { "exe", "cwd", "root" }) {
                output.append_printf ("%s: %s\n", link,
                    link_target (Path.build_filename (path, link)));
            }
            output.append_printf ("Executable architecture: %s\n",
                Native.executable_architecture (Path.build_filename (path, "exe")) ?? "—");
            if (root == "/proc" && PackageCatalog.local_process (path)) {
                var catalog = new PackageCatalog ();
                var executable = link_target (Path.build_filename (path, "exe"));
                try {
                    catalog.resolve (new string[] { executable }, request);
                    var package = catalog.lookup (executable);
                    output.append_printf ("Debian package (path owner): %s\n",
                        package == "" ? "—" : package);
                } catch (Error error) {
                    request.set_error_if_cancelled ();
                }
            }
            output.append ("\n");
            append_file (path, "cmdline", "Command arguments (one per line)", output, request, true);
        }

        /** Displays memory, proportional/private rollup, CPU and I/O accounting. */
        private void resources (string path, StringBuilder output, Cancellable request)
            throws Error {
            var status = read_bounded (Path.build_filename (path, "status"), request);
            foreach (var field in new string[] { "VmPeak", "VmSize", "VmHWM", "VmRSS", "RssAnon",
                "RssFile", "RssShmem", "VmData", "VmStk", "VmExe", "VmLib", "VmSwap", "VmLck",
                "Threads", "Cpus_allowed_list", "Mems_allowed_list", "voluntary_ctxt_switches",
                "nonvoluntary_ctxt_switches" }) {
                append_field (output, status, field);
            }
            output.append ("\n");
            append_file (path, "smaps_rollup", "Proportional and private memory (kernel kB)",
                output, request);
            try {
                var rollup = read_bounded (Path.build_filename (path, "smaps_rollup"), request);
                int64 clean = ProcfsReader.memory_bytes (ProcfsReader.field (rollup, "Private_Clean"));
                int64 dirty = ProcfsReader.memory_bytes (ProcfsReader.field (rollup, "Private_Dirty"));
                if (clean >= 0 && dirty >= 0 && clean <= int64.MAX - dirty) {
                    output.append_printf ("USS (private clean + dirty, bytes): %s\n", (clean + dirty).to_string ());
                }
            } catch (Error error) {
                request.set_error_if_cancelled ();
            }
            var stat = read_bounded (Path.build_filename (path, "stat"), request);
            int pid = int.parse (Path.get_basename (path));
            var sample = ProcfsReader.parse_stat (pid, stat, 0);
            long ticks_per_second = Native.clock_ticks ();
            if (sample != null && ticks_per_second > 0) {
                output.append_printf ("CPU seconds: %.2f (user %.2f, kernel %.2f)\n\n",
                    (double) sample.cpu_ticks / ticks_per_second,
                    (double) sample.user_ticks / ticks_per_second,
                    (double) sample.system_ticks / ticks_per_second);
            }
            append_file (path, "io", "I/O counters (syscalls and storage bytes)", output, request);
        }

        /** Validates a decimal directory entry before constructing a procfs child path. */
        private bool numeric_entry (string name) {
            uint value;
            return uint.try_parse (name, out value) && value.to_string () == name;
        }

        /** Lists individual threads with CPU ticks, state, priority, CPU and wait channel. */
        private void threads (string path, StringBuilder output, Cancellable request) throws Error {
            var task_path = Path.build_filename (path, "task");
            var directory = Dir.open (task_path);
            output.append ("TID\tState\tCPU ticks\tNice\tCPU\tWait channel\tName\tStart ticks\tPolicy\tRT priority\n");
            string? name;
            uint count = 0;
            while ((name = directory.read_name ()) != null) {
                request.set_error_if_cancelled ();
                if (!numeric_entry (name)) {
                    continue;
                }
                if (count++ >= MAX_ENTRIES) {
                    output.append ("[Thread entry limit reached]\n");
                    break;
                }
                var task = Path.build_filename (task_path, name);
                try {
                    var stat = read_bounded (Path.build_filename (task, "stat"), request);
                    var sample = ProcfsReader.parse_stat (int.parse (name), stat, 0);
                    if (sample == null) {
                        continue;
                    }
                    string wait = "—";
                    try {
                        wait = read_bounded (Path.build_filename (task, "wchan"), request).strip ();
                    } catch (Error error) {
                        request.set_error_if_cancelled ();
                    }
                    output.append_printf ("%s\t%s\t%s\t%d\t%s\t%s\t%s\t%s\t%s\t%s\n", name, sample.state,
                        sample.cpu_ticks.to_string (), sample.nice_value,
                        sample.last_cpu < 0 ? "—" : sample.last_cpu.to_string (), wait,
                        sample.record.name.replace ("\t", "\\t").replace ("\n", "\\n"),
                        sample.record.identity.start_time_ticks.to_string (), sample.scheduling_policy_text (),
                        sample.realtime_priority < 0 ? "—" : sample.realtime_priority.to_string ());
                } catch (Error error) {
                    request.set_error_if_cancelled ();
                    output.append_printf ("%s\tUnavailable (thread exited or inaccessible)\n", name);
                }
            }
        }

        /** Lists file descriptors and optionally collects socket inodes for namespace correlation. */
        private void descriptors (string path, StringBuilder output, Cancellable request,
            HashTable<string, bool>? sockets) throws Error {
            var fd_path = Path.build_filename (path, "fd");
            var directory = Dir.open (fd_path);
            if (sockets == null) {
                output.append ("FD\tTarget (files, devices, pipes, sockets)\n");
            }
            string? name;
            uint count = 0;
            while ((name = directory.read_name ()) != null) {
                request.set_error_if_cancelled ();
                if (!numeric_entry (name)) {
                    continue;
                }
                if (count++ >= MAX_ENTRIES) {
                    output.append ("[Descriptor entry limit reached]\n");
                    break;
                }
                var target = link_target (Path.build_filename (fd_path, name));
                if (sockets == null) {
                    if (target.contains ("\n") || target.contains ("\r") || target.contains ("\t")) {
                        target = "[Target contains control characters; navigation unavailable]";
                    }
                    output.append_printf ("%s\t%s\n", name, target);
                } else if (target.has_prefix ("socket:[") && target.has_suffix ("]")) {
                    sockets.insert (target.substring (8, target.length - 9), true);
                }
            }
        }

        /** Splits the kernel's whitespace-separated network table columns. */
        private string[] columns (string line) {
            string[] result = {};
            foreach (var token in line.replace ("\t", " ").split (" ")) {
                if (token != "") {
                    result += token;
                }
            }
            return result;
        }

        /** Filters namespace-wide socket tables by observed descriptor inode, not PID guesses. */
        private void network (string path, StringBuilder output, Cancellable request) throws Error {
            var sockets = new HashTable<string, bool> (str_hash, str_equal);
            descriptors (path, output, request, sockets);
            output.append ("Protocol\tLocal endpoint\tRemote endpoint\tState\tInode\n");
            foreach (var protocol in new string[] { "tcp", "tcp6", "udp", "udp6", "raw", "raw6",
                "unix" }) {
                try {
                    var data = read_bounded (Path.build_filename (path, "net", protocol), request);
                    foreach (var line in data.split ("\n")) {
                        request.set_error_if_cancelled ();
                        var fields = columns (line);
                        int inode_index = protocol == "unix" ? 6 : 9;
                        if (fields.length <= inode_index || !sockets.contains (fields[inode_index])) {
                            continue;
                        }
                        if (protocol == "unix") {
                            var endpoint = new StringBuilder ();
                            for (int index = 7; index < fields.length; index++) {
                                endpoint.append ((index == 7 ? "" : " ") + fields[index]);
                            }
                            output.append_printf ("unix\t%s\t—\t%s\t%s\n",
                                endpoint.len == 0 ? "(unnamed)" : endpoint.str,
                                unix_state (fields[5]), fields[6]);
                        } else {
                            output.append_printf ("%s\t%s\t%s\t%s\t%s\n", protocol,
                                Native.socket_endpoint (fields[1]) ?? "—",
                                Native.socket_endpoint (fields[2]) ?? "—",
                                socket_state (fields[3]), fields[9]);
                        }
                    }
                    if (data.contains ("[Truncated at the inspection byte limit]")) {
                        output.append ("[Namespace table truncated; results may be incomplete]\n");
                    }
                } catch (Error error) {
                    request.set_error_if_cancelled ();
                    output.append ("[" + protocol + " unavailable]\n");
                }
            }
        }

        /** Decodes Linux inet socket state numbers without guessing undocumented values. */
        private string socket_state (string state) {
            string[] names = { "Unknown", "Established", "SYN sent", "SYN received", "FIN wait 1",
                "FIN wait 2", "Time wait", "Closed", "Close wait", "Last ACK", "Listening",
                "Closing", "New SYN received", "Bound inactive" };
            for (uint index = 1; index < names.length; index++) {
                if (state.up () == "%02X".printf (index)) {
                    return names[index];
                }
            }
            return "Kernel state " + state;
        }

        /** Decodes the distinct Unix-domain socket state enumeration. */
        private string unix_state (string state) {
            switch (state) {
                case "01":
                    return "Unconnected";
                case "02":
                    return "Connecting";
                case "03":
                    return "Connected";
                case "04":
                    return "Disconnecting";
                default:
                    return "Kernel state " + state;
            }
        }

        /** Displays kernel credentials, capabilities, sandbox flags and LSM context. */
        private void security (string path, StringBuilder output, Cancellable request) throws Error {
            var status = read_bounded (Path.build_filename (path, "status"), request);
            foreach (var field in new string[] { "Uid", "Gid", "Groups", "CapInh", "CapPrm",
                "CapEff", "CapBnd", "CapAmb", "NoNewPrivs", "Seccomp", "Seccomp_filters",
                "TracerPid", "NSpid" }) {
                append_field (output, status, field);
            }
            output.append ("\n");
            append_file (path, "attr/current", "Security module context", output, request);
            foreach (var item in new string[] { "user", "pid", "mnt", "net", "ipc", "uts", "cgroup" }) {
                output.append_printf ("%s namespace: %s\n", item,
                    link_target (Path.build_filename (path, "ns", item)));
            }
        }
    }
}
