namespace Processes {
    /** Collects host counters from Linux procfs and sysfs on a single worker thread. */
    internal sealed class PerformanceReader : Object {
        /** Linux diskstats sectors are always 512 bytes, regardless of logical block size. */
        private const double SECTOR_BYTES = 512;
        /** Procfs root; fixtures may supply an isolated directory. */
        private string proc_root;
        /** Sysfs root; fixtures may supply an isolated directory. */
        private string sys_root;
        /** Optional manager metadata, accessed only by this reader worker. */
        private NetworkMetadataReader network_metadata = new NetworkMetadataReader ();
        /** Kernel page size for vmstat swap counters. */
        private long page_size;

        /** Creates a reader for the host or a deterministic test fixture. */
        public PerformanceReader (string proc_root = "/proc", string sys_root = "/sys",
            long page_size = 0) {
            this.proc_root = proc_root;
            this.sys_root = sys_root;
            this.page_size = page_size > 0 ? page_size : Native.page_size ();
        }

        /** Collects one observation and calculates rates against the previous observation. */
        public PerformanceSnapshot scan (PerformanceSnapshot? previous, Cancellable request,
            int64 time_us = 0, bool desktop_only = false) throws Error {
            request.set_error_if_cancelled ();
            var result = new PerformanceSnapshot (time_us > 0 ? time_us : get_monotonic_time ());
            double seconds = previous == null ? 0 :
                (result.time_us - previous.time_us) / 1000000.0;
            if (seconds <= 0) {
                previous = null;
            }
            collect_cpu (result, previous, seconds, request);
            request.set_error_if_cancelled ();
            collect_memory (result, previous, seconds);
            collect_pressure (result, previous, seconds);
            request.set_error_if_cancelled ();
            collect_disks (result, previous, seconds, request);
            collect_network (result, previous, seconds, request, !desktop_only);
            request.set_error_if_cancelled ();
            var hardware = new HardwareReader (proc_root, sys_root);
            if (desktop_only) {
                hardware.collect_desktop (result, previous, seconds, request);
            } else {
                hardware.collect (result, previous, seconds, request);
            }
            request.set_error_if_cancelled ();
            return result;
        }

        /** Reads a kernel text file; unreadable values remain absent. */
        private static string read (string path) {
            try {
                string text;
                FileUtils.get_contents (path, out text);
                return text.make_valid ().strip ();
            } catch (FileError error) {
                return "";
            }
        }

        /** Reads a path relative to the configured procfs root. */
        private string proc (string path) {
            return read (Path.build_filename (proc_root, path));
        }

        /** Reads a path relative to the configured sysfs root. */
        private string sys (string path) {
            return read (Path.build_filename (sys_root, path));
        }

        /** Splits kernel records on ASCII whitespace without empty fields. */
        internal static string[] words (string text) {
            string[] fields = {};
            foreach (var field in text.replace ("\t", " ").split (" ")) {
                if (field != "") {
                    fields += field;
                }
            }
            return fields;
        }

        /** Reads a nonnegative decimal value from a whitespace-separated counter record. */
        private static int64 counter_at (string[] fields, int index) {
            return index < fields.length ? ProcfsReader.counter (fields[index]) : -1;
        }

        /** Converts a named meminfo value from KiB to bytes with overflow checking. */
        private static double memory (string text, string name) {
            var fields = words (ProcfsReader.field (text, name));
            int64 value = counter_at (fields, 0);
            if (fields.length != 2 || fields[1] != "kB" || value < 0 ||
                value > int64.MAX / 1024) {
                return -1;
            }
            return (double) value * 1024;
        }

        /** Resolves the preceding observation only for the same resource identity. */
        private static PerformanceResource? old_resource (PerformanceSnapshot? previous,
            PerformanceResource current) {
            return previous == null ? null : previous.find (current.id);
        }

        /** Calculates a percentage only when the numerator and denominator are meaningful. */
        private static double percent (double numerator, double denominator) {
            if (numerator < 0 || denominator <= 0 || numerator > denominator) {
                return -1;
            }
            return 100 * numerator / denominator;
        }

        /** Reads CPU time without counting guest ticks twice, and includes each logical CPU. */
        private void collect_cpu (PerformanceSnapshot result, PerformanceSnapshot? previous,
            double seconds, Cancellable request) throws Error {
            var cpuinfo = proc ("cpuinfo");
            var model = cpu_model (cpuinfo);
            var uptime = words (proc ("uptime"));
            var load = words (proc ("loadavg"));
            var stat = proc ("stat");
            uint logical_cpus = 0;
            foreach (var line in stat.split ("\n")) {
                if (line.has_prefix ("cpu") && line.length > 3 &&
                    line[3] >= '0' && line[3] <= '9') {
                    logical_cpus++;
                }
            }
            foreach (var line in stat.split ("\n")) {
                request.set_error_if_cancelled ();
                var fields = words (line);
                if (fields.length < 5 || !fields[0].has_prefix ("cpu")) {
                    continue;
                }
                var name = fields[0];
                bool aggregate = name == "cpu";
                if (!aggregate && ProcfsReader.counter (name.substring (3)) < 0) {
                    continue;
                }
                var resource = new PerformanceResource (name,
                    aggregate ? "CPU" : "CPU " + name.substring (3));
                int64[] counters = new int64[8];
                for (int index = 0; index < counters.length; index++) {
                    counters[index] = counter_at (fields, index + 1);
                }
                resource.counters = counters;
                var old = old_resource (previous, resource);
                double[] differences = new double[8];
                double total = 0;
                for (int index = 0; index < differences.length; index++) {
                    differences[index] = PerformanceSnapshot.delta (resource, old, index);
                    if (differences[index] < 0) {
                        total = -1;
                        break;
                    }
                    total += differences[index];
                }
                double user = differences[0] + differences[1];
                double kernel = differences[2] + differences[5] + differences[6];
                double idle = differences[3] + differences[4];
                resource.add ("Utilization", "%",
                    seconds > 0 ? percent (total - idle, total) : -1, 100);
                resource.add ("User and nice", "%", percent (user, total), 100);
                resource.add ("Kernel and interrupts", "%", percent (kernel, total), 100);
                resource.add ("Idle", "%", percent (differences[3], total), 100);
                resource.add ("I/O wait", "%", percent (differences[4], total), 100);
                resource.add ("Steal", "%", percent (differences[7], total), 100);
                if (aggregate) {
                    resource.description = model == "" ? "Aggregate logical CPU time" : model;
                    resource.add ("Logical processors", "", logical_cpus);
                    string flags = "";
                    foreach (var cpuinfo_line in cpuinfo.split ("\n")) {
                        var colon = cpuinfo_line.index_of_char (':');
                        if (colon > 0 && cpuinfo_line.substring (0, colon).strip () == "flags") {
                            flags = cpuinfo_line.substring (colon + 1).strip ();
                            break;
                        }
                    }
                    if (flags != "") {
                        var features = words (flags);
                        resource.description += " · CPU virtualization flags: " +
                            ("vmx" in features ? "Intel VMX" : "svm" in features ? "AMD SVM" :
                             "Not exposed");
                    }
                    resource.add ("Context switches", "", vm_counter (stat, "ctxt"));
                    resource.add ("Uptime", "s", decimal_at (uptime, 0));
                    resource.add ("Load average (1 minute)", "", decimal_at (load, 0));
                    resource.add ("Load average (5 minutes)", "", decimal_at (load, 1));
                    resource.add ("Load average (15 minutes)", "", decimal_at (load, 2));
                    if (load.length > 3) {
                        var tasks = load[3].split ("/");
                        resource.add ("Runnable tasks", "", counter_at (tasks, 0));
                        resource.add ("Total tasks", "", counter_at (tasks, 1));
                    } else {
                        resource.add ("Runnable tasks", "", -1);
                        resource.add ("Total tasks", "", -1);
                    }
                } else {
                    var frequency = sys ("devices/system/cpu/" + name +
                        "/cpufreq/scaling_cur_freq");
                    int64 khz = ProcfsReader.counter (frequency);
                    resource.add ("Current frequency", "MHz", khz < 0 ? -1 : khz / 1000.0);
                }
                result.add (resource);
            }
        }

        /** Reads the first architecture-appropriate CPU model field. */
        private static string cpu_model (string text) {
            foreach (var line in text.split ("\n")) {
                int colon = line.index_of_char (':');
                if (colon < 0) {
                    continue;
                }
                var name = line.substring (0, colon).strip ();
                if (name == "model name" || name == "Hardware" || name == "Processor") {
                    return line.substring (colon + 1).strip ();
                }
            }
            return "";
        }

        /** Parses a finite nonnegative decimal using GLib's locale-independent conversion. */
        private static double decimal_at (string[] fields, int index) {
            double number = 0;
            if (index >= fields.length || !double.try_parse (fields[index], out number) ||
                !(number >= 0 && number <= double.MAX)) {
                return -1;
            }
            return number;
        }

        /** Returns the difference of two valid capacity observations. */
        private static double remaining (double total, double available) {
            return total < 0 || available < 0 || available > total ? -1 : total - available;
        }

        /** Reads named vmstat counters without requiring them to be present. */
        private static int64 vm_counter (string text, string name) {
            foreach (var line in text.split ("\n")) {
                if (line.has_prefix (name + " ")) {
                    return counter_at (words (line), 1);
                }
            }
            return -1;
        }

        /** Reports memory composition, swap capacity, and paging using separate metrics. */
        private void collect_memory (PerformanceSnapshot result, PerformanceSnapshot? previous,
            double seconds) {
            var text = proc ("meminfo");
            var vm = proc ("vmstat");
            var resource = new PerformanceResource ("memory", "Memory");
            double total = memory (text, "MemTotal");
            double available = memory (text, "MemAvailable");
            double used = remaining (total, available);
            resource.description = "Used memory = total minus available; composition fields overlap.";
            resource.counters = { vm_counter (vm, "pgfault"), vm_counter (vm, "pgmajfault") };
            var old = old_resource (previous, resource);
            resource.add ("Utilization", "%", percent (used, total), 100);
            resource.add ("Used", "B", used);
            resource.add ("Total", "B", total);
            resource.add ("Available", "B", available);
            string[] names = { "MemFree", "Cached", "Buffers", "SReclaimable", "SUnreclaim",
                "Slab", "Shmem", "Unevictable", "Mlocked", "AnonPages", "SwapCached" };
            string[] labels = { "Free", "Page cache", "Buffers", "Reclaimable slab",
                "Unreclaimable slab", "Slab", "Shared memory", "Unevictable", "Locked",
                "Anonymous pages", "Swap cache" };
            for (int index = 0; index < names.length; index++) {
                resource.add (labels[index], "B", memory (text, names[index]));
            }
            resource.add ("Page faults", "/s", PerformanceSnapshot.rate (
                PerformanceSnapshot.delta (resource, old, 0), seconds));
            resource.add ("Major page faults", "/s", PerformanceSnapshot.rate (
                PerformanceSnapshot.delta (resource, old, 1), seconds));
            result.add (resource);

            var swap = new PerformanceResource ("swap", "Swap");
            double swap_total = memory (text, "SwapTotal");
            double swap_free = memory (text, "SwapFree");
            double swap_used = remaining (swap_total, swap_free);
            swap.description = swap_total == 0 ? "No swap configured" : "All swap areas";
            swap.counters = { vm_counter (vm, "pswpin"), vm_counter (vm, "pswpout") };
            var old_swap = old_resource (previous, swap);
            swap.add ("Utilization", "%", percent (swap_used, swap_total), 100);
            swap.add ("Used", "B", swap_used);
            swap.add ("Total", "B", swap_total);
            swap.add ("Free", "B", swap_free);
            swap.add ("Swap in", "B/s", page_size > 0 ? PerformanceSnapshot.rate (
                PerformanceSnapshot.delta (swap, old_swap, 0), seconds, page_size) : -1);
            swap.add ("Swap out", "B/s", page_size > 0 ? PerformanceSnapshot.rate (
                PerformanceSnapshot.delta (swap, old_swap, 1), seconds, page_size) : -1);
            swap.add ("Zswap compressed pool", "B", memory (text, "Zswap"));
            swap.add ("Zswap original pages", "B", memory (text, "Zswapped"));
            result.add (swap);
            foreach (var line in proc ("swaps").split ("\n")) {
                var fields = words (line);
                if (fields.length < 5 || fields[0] == "Filename") {
                    continue;
                }
                var device = new PerformanceResource ("swap:" + fields[0], "Swap · " + fields[0]);
                double capacity = kib_counter (fields, 2);
                double occupied = kib_counter (fields, 3);
                device.description = fields[1] + " · priority " + fields[4];
                device.add ("Utilization", "%", percent (occupied, capacity), 100);
                device.add ("Used", "B", occupied);
                device.add ("Total", "B", capacity);
                device.add ("Free", "B", remaining (capacity, occupied));
                var name = Path.get_basename (fields[0]);
                if (name.has_prefix ("zram") && safe_name (name)) {
                    var stats = words (sys ("block/" + name + "/mm_stat"));
                    device.add ("Original data", "B", counter_at (stats, 0));
                    device.add ("Compressed data", "B", counter_at (stats, 1));
                    device.add ("Memory allocated", "B", counter_at (stats, 2));
                }
                result.add (device);
            }
        }

        /** Converts a KiB counter from a swap record to bytes. */
        private static double kib_counter (string[] fields, int index) {
            int64 value = counter_at (fields, index);
            return value < 0 || value > int64.MAX / 1024 ? -1 : (double) value * 1024;
        }

        /** Extracts one key from a PSI line without interpreting absent entries as zero. */
        private static string pressure_field (string text, string key) {
            foreach (var field in words (text)) {
                if (field.has_prefix (key + "=")) {
                    return field.substring (key.length + 1);
                }
            }
            return "";
        }

        /** Reports kernel pressure averages and interval stall percentages. */
        private void collect_pressure (PerformanceSnapshot result, PerformanceSnapshot? previous,
            double seconds) {
            string[] kinds = { "cpu", "memory", "io" };
            foreach (var kind in kinds) {
                var resource = new PerformanceResource ("pressure:" + kind,
                    "Pressure · " + kind.up ());
                resource.description = "Kernel PSI stall time, not resource utilization.";
                var text = proc ("pressure/" + kind);
                string some = "";
                string full = "";
                foreach (var line in text.split ("\n")) {
                    if (line.has_prefix ("some ")) {
                        some = line;
                    } else if (line.has_prefix ("full ")) {
                        full = line;
                    }
                }
                // System-wide CPU full is undefined and may be exported as a zero placeholder.
                if (kind == "cpu") {
                    full = "";
                }
                resource.counters = { ProcfsReader.counter (pressure_field (some, "total")),
                    ProcfsReader.counter (pressure_field (full, "total")) };
                var old = old_resource (previous, resource);
                string[] states = { some, full };
                for (int index = 0; index < states.length; index++) {
                    var label = index == 0 ? "Some" : "Full";
                    double delta = PerformanceSnapshot.delta (resource, old, index);
                    resource.add (label + " stall", "%", percent (delta, seconds * 1000000), 100);
                    foreach (var period in new string[] { "10", "60", "300" }) {
                        double value = decimal_at (words (pressure_field (states[index],
                            "avg" + period)), 0);
                        resource.add (label + " average (" + period + " s)", "%",
                            value <= 100 ? value : -1, 100);
                    }
                }
                result.add (resource);
            }
        }

        /** Collects individual whole block devices, avoiding partition double counting. */
        private void collect_disks (PerformanceSnapshot result, PerformanceSnapshot? previous,
            double seconds, Cancellable request) throws Error {
            foreach (var line in proc ("diskstats").split ("\n")) {
                request.set_error_if_cancelled ();
                var fields = words (line);
                if (fields.length < 14 || counter_at (fields, 0) < 0 ||
                    counter_at (fields, 1) < 0 || !safe_name (fields[2])) {
                    continue;
                }
                var name = fields[2];
                var path = "dev/block/" + fields[0] + ":" + fields[1];
                if (sys (path + "/partition") != "") {
                    continue;
                }
                var generation = sys (path + "/diskseq");
                var resource = new PerformanceResource ("disk:" + fields[0] + ":" + fields[1] +
                    ":" + name + ":" + generation, "Disk · " + name);
                var model = sys (path + "/device/model");
                var rotational = sys (path + "/queue/rotational");
                resource.description = (model == "" ? name : model) +
                    (rotational == "1" ? " · Rotational" : rotational == "0" ?
                        " · Non-rotational" : "");
                // Read/write completions, sectors, service milliseconds, active milliseconds.
                resource.counters = { counter_at (fields, 3), counter_at (fields, 5),
                    counter_at (fields, 6), counter_at (fields, 7), counter_at (fields, 9),
                    counter_at (fields, 10), counter_at (fields, 12) };
                var old = old_resource (previous, resource);
                double[] delta = new double[7];
                for (int index = 0; index < delta.length; index++) {
                    delta[index] = PerformanceSnapshot.delta (resource, old, index);
                }
                double operations = delta[0] < 0 || delta[3] < 0 ? -1 : delta[0] + delta[3];
                double duration = delta[2] < 0 || delta[5] < 0 ? -1 : delta[2] + delta[5];
                resource.add ("Active time", "%", percent (delta[6], seconds * 1000), 100);
                resource.add ("Read", "B/s",
                    PerformanceSnapshot.rate (delta[1], seconds, SECTOR_BYTES));
                resource.add ("Write", "B/s",
                    PerformanceSnapshot.rate (delta[4], seconds, SECTOR_BYTES));
                resource.add ("Read operations", "/s", PerformanceSnapshot.rate (delta[0], seconds));
                resource.add ("Write operations", "/s", PerformanceSnapshot.rate (delta[3], seconds));
                resource.add ("Average read/write completion", "ms",
                    operations > 0 && duration >= 0 ? duration / operations : -1);
                resource.add ("Outstanding I/O", "", counter_at (fields, 11));
                resource.add ("Total read", "B", sector_bytes (resource.counters[1]));
                resource.add ("Total written", "B", sector_bytes (resource.counters[4]));
                resource.add ("Capacity", "B",
                    sector_bytes (ProcfsReader.counter (sys (path + "/size"))));
                result.add (resource);
            }
        }

        /** Converts a nonnegative Linux sector count to bytes. */
        private static double sector_bytes (int64 sectors) {
            return sectors < 0 || sectors > int64.MAX / 512 ? -1 : sectors * SECTOR_BYTES;
        }

        /** Rejects path traversal through a kernel device name. */
        private static bool safe_name (string name) {
            return name != "" && name != "." && name != ".." && !name.contains ("/");
        }

        /** Reports the kernel wireless link quality without assuming a percentage scale. */
        private static double wireless_quality (string text, string name) {
            foreach (var line in text.split ("\n")) {
                int colon = line.last_index_of_char (':');
                if (colon > 0 && line.substring (0, colon).strip () == name) {
                    var fields = words (line.substring (colon + 1));
                    return decimal_at (fields, 1);
                }
            }
            return -1;
        }

        /** Reports independent interface counters, identity, link state and link speed. */
        private void collect_network (PerformanceSnapshot result, PerformanceSnapshot? previous,
            double seconds, Cancellable request, bool include_metadata) throws Error {
            var addresses = proc_root == "/proc" ?
                (Native.network_addresses () ?? "").make_valid () : "";
            var wireless = proc ("net/wireless");
            HashTable<string, NetworkMetadata>? metadata = null;
            if (include_metadata && proc_root == "/proc" && sys_root == "/sys") {
                metadata = network_metadata.collect (request);
            }
            foreach (var line in proc ("net/dev").split ("\n")) {
                request.set_error_if_cancelled ();
                int colon = line.last_index_of_char (':');
                if (colon < 1) {
                    continue;
                }
                var name = line.substring (0, colon).strip ();
                var fields = words (line.substring (colon + 1));
                if (!safe_name (name) || fields.length < 16) {
                    continue;
                }
                var path = "class/net/" + name;
                var ifindex = sys (path + "/ifindex");
                var resource = new PerformanceResource ("network:" + name + ":" + ifindex,
                    "Network · " + name);
                var state = sys (path + "/operstate");
                var address = sys (path + "/address");
                var type = sys (path + "/type");
                var wireless_path = Path.build_filename (sys_root, path, "wireless");
                var kind = FileUtils.test (wireless_path, FileTest.IS_DIR) ? "Wi-Fi" :
                    type == "772" ? "Loopback" : type == "1" ? "Ethernet-compatible" :
                    "Network interface";
                var managed = metadata == null ? null : metadata.lookup (name);
                if (managed != null && managed.kind != "" && type != "772") {
                    kind = managed.kind;
                } else if (type == "65534" && FileUtils.test (
                    Path.build_filename (sys_root, path, "tun_flags"), FileTest.EXISTS)) {
                    kind = "TUN/TAP";
                }
                resource.description = kind + " · " + (state == "" ? "Unknown state" : state) +
                    (address == "" ? "" : " · " + address);
                foreach (var entry in addresses.split ("\n")) {
                    if (entry.has_prefix (name + "\t")) {
                        resource.description += " · " + entry.substring (name.length + 1);
                    }
                }
                resource.counters = { counter_at (fields, 0), counter_at (fields, 8),
                    counter_at (fields, 1), counter_at (fields, 9), counter_at (fields, 2),
                    counter_at (fields, 10), counter_at (fields, 3), counter_at (fields, 11) };
                var old = old_resource (previous, resource);
                string[] labels = { "Receive", "Send", "Received packets", "Sent packets",
                    "Receive errors", "Send errors", "Receive drops", "Send drops" };
                for (int index = 0; index < labels.length; index++) {
                    resource.add (labels[index], index < 2 ? "B/s" : "/s",
                        PerformanceSnapshot.rate (
                            PerformanceSnapshot.delta (resource, old, index), seconds));
                }
                resource.add ("Total received", "B", resource.counters[0]);
                resource.add ("Total sent", "B", resource.counters[1]);
                resource.add ("Link speed", "Mb/s",
                    ProcfsReader.counter (sys (path + "/speed")));
                resource.add ("Wireless link quality", "", wireless_quality (wireless, name));
                resource.add ("Wi-Fi signal", "%", managed == null ? -1 :
                    managed.signal_percent, 100);
                resource.add ("Wi-Fi bitrate", "Mb/s", managed == null ? -1 :
                    managed.bitrate_mbps);
                resource.add ("Wi-Fi frequency", "MHz", managed == null ? -1 :
                    managed.frequency_mhz);
                if (managed != null && managed.ssid != "") {
                    resource.description += " · SSID (NetworkManager): " + managed.ssid;
                }
                result.add (resource);
            }
        }
    }
}
