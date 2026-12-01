namespace Processes {
    /** Reads optional advanced telemetry from Linux sysfs and the NVIDIA adapter. */
    internal sealed class HardwareReader : Object {
        /** Procfs path used for visible DRM clients. */
        private string proc_root;
        /** Sysfs root, injectable for deterministic fixture tests. */
        private string sys_root;

        /** Initializes a collector without accessing hardware on the GTK thread. */
        public HardwareReader (string proc_root, string sys_root) {
            this.proc_root = proc_root;
            this.sys_root = sys_root;
        }

        /** Collects optional resources; missing drivers never prevent core monitoring. */
        public void collect (PerformanceSnapshot result, PerformanceSnapshot? previous,
            double seconds, Cancellable request) throws Error {
            collect_graphics (result, previous, seconds, request, true);
            collect_sensors (result, request);
            collect_powercap (result, previous, seconds, request);
            collect_batteries (result, request);
            collect_cpu_inventory (result, request);
            collect_memory_inventory (result, request);
            collect_firmware_memory (result, request);
            collect_system_inventory (result);
        }

        /** Collects device-level graphics telemetry without scanning process descriptors. */
        public void collect_desktop (PerformanceSnapshot result, PerformanceSnapshot? previous,
            double seconds, Cancellable request) throws Error {
            collect_graphics (result, previous, seconds, request, false);
        }

        /** Adds non-sensitive firmware model identification when exposed by the kernel. */
        private void collect_system_inventory (PerformanceSnapshot result) {
            var resource = new PerformanceResource ("system-model", "System hardware");
            foreach (var field in new string[] { "sys_vendor", "product_name", "product_version",
                "board_vendor", "board_name", "bios_vendor", "bios_version", "bios_date" }) {
                var value = read ("class/dmi/id/" + field);
                if (value != "") {
                    resource.description += field + ": " + value + " · ";
                }
            }
            if (resource.description != "") {
                result.add (resource);
            }
        }

        /** Reads one small sysfs text attribute without manufacturing a value on failure. */
        private string read (string path) {
            try {
                string text;
                FileUtils.get_contents (Path.build_filename (sys_root, path), out text);
                return text.make_valid ().strip ();
            } catch (FileError error) {
                return "";
            }
        }

        /** Lists an optional directory in deterministic order. */
        private string[] entries (string path) {
            string[] names = {};
            try {
                var directory = Dir.open (Path.build_filename (sys_root, path));
                string? name;
                while ((name = directory.read_name ()) != null) {
                    names += name;
                }
            } catch (FileError error) {
                return names;
            }
            // Insertion sorting small hardware directories keeps the selection predictable.
            for (int index = 1; index < names.length; index++) {
                var name = names[index];
                int position = index;
                while (position > 0 && names[position - 1].collate (name) > 0) {
                    names[position] = names[position - 1];
                    position--;
                }
                names[position] = name;
            }
            return names;
        }

        /** Reads an optional nonnegative counter with an explicit physical unit conversion. */
        private double number (string path, double divisor = 1) {
            int64 value = ProcfsReader.counter (read (path));
            return value < 0 ? -1 : value / divisor;
        }

        /** Recognizes a numbered kernel node without matching connector subdirectories. */
        private static bool numbered (string name, string prefix) {
            if (!name.has_prefix (prefix) || name.length == prefix.length) {
                return false;
            }
            var suffix = name.substring (prefix.length);
            for (int index = 0; index < suffix.length; index++) {
                char character = suffix[index];
                if (character < '0' || character > '9') {
                    return false;
                }
            }
            return true;
        }

        /** Finds the physical identity from a sysfs device link or PCI uevent record. */
        private string device_id (string path, string fallback) {
            var slot = uevent (read (path + "/uevent"), "PCI_SLOT_NAME");
            if (slot != "") {
                return slot;
            }
            try {
                return FileUtils.read_link (Path.build_filename (sys_root, path));
            } catch (FileError error) {
                return fallback;
            }
        }

        /** Extracts a single kernel key=value record. */
        private static string uevent (string text, string key) {
            foreach (var line in text.split ("\n")) {
                if (line.has_prefix (key + "=")) {
                    return line.substring (key.length + 1);
                }
            }
            return "";
        }

        /** Maps common graphics vendors without assuming a specific device model. */
        private static string vendor_name (string vendor) {
            switch (vendor) {
                case "0x8086":
                    return "Intel";
                case "0x1002":
                    return "AMD";
                case "0x10de":
                    return "NVIDIA";
                default:
                    return vendor == "" ? "Unknown vendor" : vendor;
            }
        }

        /** Finds a readable hardware-monitor attribute associated with a physical device. */
        private double device_sensor (string path, string attribute, double divisor) {
            foreach (var name in entries (path + "/hwmon")) {
                double value = number (path + "/hwmon/" + name + "/" + attribute, divisor);
                if (value >= 0) {
                    return value;
                }
            }
            return -1;
        }

        /** Collects DRM graphics and compute accelerator devices with their native counters. */
        private void collect_graphics (PerformanceSnapshot result, PerformanceSnapshot? previous,
            double seconds, Cancellable request, bool include_clients) throws Error {
            bool has_devices = false;
            uint intel_samples = 0;
            foreach (var name in entries ("class/drm")) {
                request.set_error_if_cancelled ();
                if (!numbered (name, "card")) {
                    continue;
                }
                var path = "class/drm/" + name + "/device";
                var identity = device_id (path, name);
                var vendor = read (path + "/vendor");
                var driver = uevent (read (path + "/uevent"), "DRIVER");
                var resource = new PerformanceResource ("gpu:" + identity + ":" + driver,
                    "GPU · " + vendor_name (vendor) + " · " + name);
                resource.description = identity + " · " + driver + " · PCI ID " +
                    read (path + "/device") + " · Link " + read (path + "/current_link_speed");
                double busy = number (path + "/gpu_busy_percent");
                if (busy < 0 && driver == "i915" && sys_root == "/sys" && intel_samples < 4) {
                    intel_samples++;
                    busy = Native.i915_peak (identity);
                    resource.description += " · Utilization is the busiest measured i915 engine " +
                        "over a short device-wide PMU sample.";
                }
                if (busy < 0 && driver == "xe" && sys_root == "/sys" && intel_samples < 4) {
                    intel_samples++;
                    busy = Native.xe_peak (identity);
                    resource.description += " · Utilization is the busiest measured Xe engine " +
                        "from paired active and total device PMU ticks.";
                }
                double memory_busy = number (path + "/mem_busy_percent");
                resource.add ("Utilization", "%", busy <= 100 ? busy : -1, 100);
                resource.add ("Memory controller activity", "%", memory_busy <= 100 ? memory_busy : -1, 100);
                resource.add ("Dedicated memory used", "B", number (path + "/mem_info_vram_used"));
                resource.add ("Dedicated memory total", "B", number (path + "/mem_info_vram_total"));
                resource.add ("GTT memory used", "B", number (path + "/mem_info_gtt_used"));
                resource.add ("GTT memory total", "B", number (path + "/mem_info_gtt_total"));
                double frequency = number ("class/drm/" + name + "/gt_cur_freq_mhz");
                if (frequency < 0) {
                    frequency = number (path + "/tile0/gt0/freq0/act_freq");
                }
                if (frequency < 0) {
                    frequency = device_sensor (path, "freq1_input", 1000000);
                }
                resource.add ("Graphics clock", "MHz", frequency);
                resource.add ("Memory clock", "MHz", device_sensor (path, "freq2_input", 1000000));
                resource.add ("Temperature", "°C", device_sensor (path, "temp1_input", 1000));
                resource.add ("Average power", "W", device_sensor (path, "power1_average", 1000000));
                resource.add ("Power limit", "W", device_sensor (path, "power1_cap", 1000000));
                resource.add ("Fan speed", "RPM", device_sensor (path, "fan1_input", 1));
                resource.add ("PCIe link width", "lanes", number (path + "/current_link_width"));
                result.add (resource);
                has_devices = true;
            }
            foreach (var name in entries ("class/accel")) {
                request.set_error_if_cancelled ();
                if (!numbered (name, "accel")) {
                    continue;
                }
                var path = "class/accel/" + name + "/device";
                var driver = uevent (read (path + "/uevent"), "DRIVER");
                var identity = device_id (path, name);
                var resource = new PerformanceResource ("npu:" + identity + ":" + driver,
                    "Accelerator · " + vendor_name (read (path + "/vendor")) + " · " + name);
                resource.description = identity + " · " + driver + " · PCI ID " + read (path + "/device");
                resource.counters = { ProcfsReader.counter (read (path + "/npu_busy_time_us")) };
                var old = previous == null ? null : previous.find (resource.id);
                double usage = PerformanceSnapshot.rate (PerformanceSnapshot.delta (resource, old, 0),
                    seconds, 0.0001);
                resource.add ("Utilization", "%", usage <= 100 ? usage : -1, 100);
                resource.add ("Device memory used", "B", number (path + "/mem_info_vram_used"));
                resource.add ("Device memory total", "B", number (path + "/mem_info_vram_total"));
                resource.add ("Accelerator clock", "MHz", device_sensor (path, "freq1_input", 1000000));
                resource.add ("Power limit", "W", device_sensor (path, "power1_cap", 1000000));
                resource.add ("Temperature", "°C", device_sensor (path, "temp1_input", 1000));
                resource.add ("Average power", "W", device_sensor (path, "power1_average", 1000000));
                result.add (resource);
                has_devices = true;
            }
            if (sys_root == "/sys" && proc_root == "/proc") {
                add_nvml (result, Native.nvml_snapshot () ?? "");
            }
            if (has_devices && include_clients) {
                collect_visible_engines (result, previous, seconds, request);
            }
        }

        /** Decodes the bounded native NVML records without assuming optional fields succeeded. */
        internal static void add_nvml (PerformanceSnapshot result, string text) {
            string[] labels = { "Utilization", "Memory controller activity", "Dedicated memory used",
                "Dedicated memory total", "Temperature", "Power", "Power limit", "Graphics clock",
                "Memory clock", "Fan speed", "Video encode", "Video decode", "PCIe generation",
                "PCIe link width" };
            string[] units = { "%", "%", "B", "B", "°C", "W", "W", "MHz", "MHz", "%",
                "%", "%", "", "lanes" };
            foreach (var line in text.make_valid ().split ("\n")) {
                var fields = line.split ("\t");
                if ((fields.length != 16 && fields.length != 17) || fields[0] == "") {
                    continue;
                }
                var resource = new PerformanceResource ("nvml:" + fields[0], "GPU · " + fields[1]);
                resource.description = "NVIDIA NVML · " + fields[0] +
                    " · Vendor telemetry";
                for (int index = 0; index < labels.length; index++) {
                    double value = ProcfsReader.counter (fields[index + 2]);
                    if (value >= 0 && units[index] == "W") {
                        value /= 1000;
                    }
                    if (units[index] == "%" && value > 100) {
                        value = -1;
                    }
                    resource.add (labels[index], units[index], value, units[index] == "%" ? 100 : 0);
                }
                PerformanceResource? matching = null;
                if (fields.length == 17 && fields[16] != "-") {
                    var prefix = "gpu:" + fields[16] + ":";
                    for (uint index = 0; index < result.resources.length; index++) {
                        var candidate = result.resources.get (index);
                        if (candidate.id.has_prefix (prefix)) {
                            matching = candidate;
                            break;
                        }
                    }
                }
                if (matching != null) {
                    matching.merge_metrics (resource);
                } else {
                    result.add (resource);
                }
            }
        }

        /** Reads visible DRM engines, deduplicating shared clients across process lifetimes. */
        private void collect_visible_engines (PerformanceSnapshot result, PerformanceSnapshot? previous,
            double seconds, Cancellable request) throws Error {
            var reader = new DrmReader ();
            Dir directory;
            try {
                directory = Dir.open (proc_root);
            } catch (FileError error) {
                return;
            }
            string? name;
            while ((name = directory.read_name ()) != null) {
                request.set_error_if_cancelled ();
                int pid;
                if (!int.try_parse (name, out pid) || pid <= 0 || name != pid.to_string ()) {
                    continue;
                }
                var path = Path.build_filename (proc_root, name);
                var first = read_stat (path, pid);
                if (first == null) {
                    continue;
                }
                var observation = reader.read_process (path, request);
                var last = read_stat (path, pid);
                if (last == null || !first.record.identity.matches (last.record.identity)) {
                    continue;
                }
                observation.engines.foreach ((key, engine) => {
                    // Shared clients are represented once; retain the observing process lifetime.
                    if (!result.drm_engines.contains (key)) {
                        result.drm_engines.insert (key, new ObservedEngine (first.key (), engine));
                    }
                });
            }
            var groups = new HashTable<string, EngineSummary> (str_hash, str_equal);
            result.drm_engines.foreach ((key, current) => {
                var engine = current.counter;
                var parts = key.split ("/");
                var id = "drm-engine:" + engine.device + ":" + parts[1] + ":" + engine.engine;
                var group = groups.lookup (id);
                if (group == null) {
                    group = new EngineSummary (id, engine);
                    groups.insert (id, group);
                }
                var old = previous == null ? null : previous.drm_engines.lookup (key);
                double usage = old == null || old.owner != current.owner ? -1 :
                    engine.usage (old.counter, seconds);
                group.add (usage);
            });
            groups.foreach ((key, group) => {
                result.add (group.resource ());
            });
        }

        /** Reads only process identity, skipping exited or unreadable PIDs. */
        private static ProcessSample? read_stat (string path, int pid) {
            try {
                string text;
                FileUtils.get_contents (Path.build_filename (path, "stat"), out text);
                return ProcfsReader.parse_stat (pid, text, 0);
            } catch (FileError error) {
                return null;
            }
        }

        /** Discovers individual temperature, fan, power and energy sensors by hwmon channel. */
        private void collect_sensors (PerformanceSnapshot result, Cancellable request) throws Error {
            foreach (var name in entries ("class/hwmon")) {
                request.set_error_if_cancelled ();
                var path = "class/hwmon/" + name;
                var chip = read (path + "/name");
                var identity = device_id (path + "/device", name) + ":" + chip;
                foreach (var attribute in entries (path)) {
                    request.set_error_if_cancelled ();
                    var parts = attribute.split ("_");
                    if (parts.length != 2) {
                        continue;
                    }
                    var channel = parts[0];
                    var kind = parts[1];
                    string unit = "";
                    double divisor = 1;
                    if (numbered (channel, "temp") && kind == "input") {
                        unit = "°C";
                        divisor = 1000;
                    } else if (numbered (channel, "fan") && kind == "input") {
                        unit = "RPM";
                    } else if (numbered (channel, "power") && (kind == "input" || kind == "average")) {
                        unit = "W";
                        divisor = 1000000;
                    } else if (numbered (channel, "energy") && kind == "input") {
                        unit = "J";
                        divisor = 1000000;
                    } else {
                        continue;
                    }
                    var label = read (path + "/" + channel + "_label");
                    var resource = new PerformanceResource ("sensor:" + identity + ":" + attribute,
                        "Sensor · " + chip + " · " + (label == "" ? attribute : label + " " + kind));
                    resource.description = name + " · " + attribute + " · Measured hardware telemetry.";
                    resource.add ("Reading", unit, number (path + "/" + attribute, divisor));
                    if (unit == "°C") {
                        resource.add ("Maximum", unit, number (path + "/" + channel + "_max", divisor));
                        resource.add ("Critical", unit, number (path + "/" + channel + "_crit", divisor));
                    }
                    result.add (resource);
                }
            }
            foreach (var name in entries ("class/thermal")) {
                request.set_error_if_cancelled ();
                if (!numbered (name, "thermal_zone")) {
                    continue;
                }
                var path = "class/thermal/" + name;
                var kind = read (path + "/type");
                var resource = new PerformanceResource ("thermal:" + name + ":" + kind,
                    "Thermal · " + kind + " · " + name);
                resource.add ("Temperature", "°C", number (path + "/temp", 1000));
                result.add (resource);
            }
        }

        /** Reads powercap zones independently; overlapping domains must never be summed. */
        private void collect_powercap (PerformanceSnapshot result, PerformanceSnapshot? previous,
            double seconds, Cancellable request) throws Error {
            foreach (var name in entries ("class/powercap")) {
                request.set_error_if_cancelled ();
                var path = "class/powercap/" + name;
                var label = read (path + "/name");
                if (label == "") {
                    continue;
                }
                var resource = new PerformanceResource ("powercap:" + name + ":" + label,
                    "Power · " + label + " · " + name);
                resource.description = "Measured energy domain; may overlap other power domains.";
                resource.counters = { ProcfsReader.counter (read (path + "/energy_uj")),
                    ProcfsReader.counter (read (path + "/max_energy_range_uj")) };
                var old = previous == null ? null : previous.find (resource.id);
                double delta = PerformanceSnapshot.delta (resource, old, 0);
                // A decrease could be a wrap or a device reset; do not guess which occurred.
                resource.add ("Average power", "W", PerformanceSnapshot.rate (delta, seconds, 0.000001));
                resource.add ("Energy counter", "J", resource.counters[0] < 0 ? -1 :
                    resource.counters[0] / 1000000.0);
                resource.add ("Counter range", "J", resource.counters[1] < 0 ? -1 :
                    resource.counters[1] / 1000000.0);
                resource.add ("Power limit", "W", number (path + "/constraint_0_power_limit_uw", 1000000));
                result.add (resource);
            }
        }

        /** Reports battery charge, measured power, energy and a conditional runtime estimate. */
        private void collect_batteries (PerformanceSnapshot result, Cancellable request) throws Error {
            foreach (var name in entries ("class/power_supply")) {
                request.set_error_if_cancelled ();
                var path = "class/power_supply/" + name;
                if (read (path + "/type") != "Battery" || read (path + "/present") == "0") {
                    continue;
                }
                var state = read (path + "/status");
                var serial = read (path + "/serial_number");
                var resource = new PerformanceResource ("battery:" + name + ":" + serial,
                    "Battery · " + name);
                resource.description = state + " · " + read (path + "/manufacturer") + " " +
                    read (path + "/model_name") + " · Runtime is an estimate at current power.";
                double capacity = number (path + "/capacity");
                double power = number (path + "/power_now", 1000000);
                double energy = number (path + "/energy_now", 1000000);
                double full = number (path + "/energy_full", 1000000);
                double voltage = number (path + "/voltage_now", 1000000);
                double current = number (path + "/current_now", 1000000);
                if (power < 0 && voltage >= 0 && current >= 0) {
                    power = voltage * current;
                }
                double design = number (path + "/energy_full_design", 1000000);
                resource.add ("Charging power", "W", state == "Charging" ? power : -1);
                resource.add ("Discharging power", "W", state == "Discharging" ? power : -1);
                resource.add ("Battery health (energy ratio)", "%",
                    design > 0 && full >= 0 ? full * 100 / design : -1);
                resource.add ("Charge", "%", capacity <= 100 ? capacity : -1, 100);
                resource.add ("Power magnitude", "W", power);
                resource.add ("Energy remaining", "Wh", energy);
                resource.add ("Full charge energy", "Wh", full);
                resource.add ("Design energy", "Wh", number (path + "/energy_full_design", 1000000));
                resource.add ("Voltage", "V", number (path + "/voltage_now", 1000000));
                resource.add ("Current magnitude", "A", number (path + "/current_now", 1000000));
                resource.add ("Cycle count", "", number (path + "/cycle_count"));
                resource.add ("Estimated remaining time", "h", state == "Discharging" &&
                    power > 0 && energy >= 0 ? energy / power : -1);
                resource.add ("Estimated time to full", "h", state == "Charging" &&
                    power > 0 && energy >= 0 && full >= energy ? (full - energy) / power : -1);
                result.add (resource);
            }
        }

        /** Adds CPU topology, frequency limits and per-core cache descriptors. */
        private void collect_cpu_inventory (PerformanceSnapshot result, Cancellable request) throws Error {
            var packages = new HashTable<string, string> (str_hash, str_equal);
            var cores = new HashTable<string, string> (str_hash, str_equal);
            var root = "devices/system/cpu";
            foreach (var name in entries (root)) {
                request.set_error_if_cancelled ();
                if (!numbered (name, "cpu") || result.find (name) == null) {
                    continue;
                }
                var path = root + "/" + name;
                var package = read (path + "/topology/physical_package_id");
                var core = read (path + "/topology/core_id");
                var die = read (path + "/topology/die_id");
                if (ProcfsReader.counter (package) >= 0) {
                    packages.insert (package, package);
                    if (ProcfsReader.counter (core) >= 0) {
                        var identity = package + ":" + die + ":" + core;
                        cores.insert (identity, identity);
                    }
                }
                var resource = result.find (name);
                if (resource == null) {
                    continue;
                }
                resource.description += " · Package " + (package == "" ? "?" : package) +
                    " · Core " + (core == "" ? "?" : core);
                resource.add ("Minimum frequency", "MHz", number (path + "/cpufreq/cpuinfo_min_freq", 1000));
                resource.add ("Maximum frequency", "MHz", number (path + "/cpufreq/cpuinfo_max_freq", 1000));
                resource.add ("Base frequency", "MHz", number (path + "/cpufreq/base_frequency", 1000));
                resource.add ("Core thermal throttle events", "",
                    number (path + "/thermal_throttle/core_throttle_count"));
                resource.add ("Package thermal throttle events", "",
                    number (path + "/thermal_throttle/package_throttle_count"));
                foreach (var index in entries (path + "/cache")) {
                    if (!numbered (index, "index")) {
                        continue;
                    }
                    var cache = path + "/cache/" + index;
                    resource.description += " · L" + read (cache + "/level") + " " +
                        read (cache + "/type") + " " + read (cache + "/size");
                }
            }
            var aggregate = result.find ("cpu");
            if (aggregate != null) {
                aggregate.add ("Observed physical packages", "", packages.size () == 0 ? -1.0 : (double) packages.size ());
                aggregate.add ("Observed physical cores", "",
                    cores.size () == 0 ? -1.0 : (double) cores.size ());
                uint nodes = 0;
                foreach (var name in entries ("devices/system/node")) {
                    if (numbered (name, "node")) {
                        nodes++;
                    }
                }
                aggregate.add ("Observed NUMA nodes", "", nodes == 0 ? -1.0 : (double) nodes);
            }
        }
        /** Reports readable SMBIOS slots, including empty slots and configured memory speeds. */
        private void collect_firmware_memory (PerformanceSnapshot result, Cancellable request)
            throws Error {
            var root = "firmware/dmi/entries";
            uint count = 0;
            foreach (var slot in entries (root)) {
                request.set_error_if_cancelled ();
                if (!numbered (slot, "17-")) {
                    continue;
                }
                if (count++ >= 128) {
                    break;
                }
                var record = Native.smbios_memory (Path.build_filename (sys_root, root, slot, "raw"));
                if (record == null) {
                    continue;
                }
                var fields = record.make_valid ().split ("\t");
                if (fields.length != 9) {
                    continue;
                }
                var resource = new PerformanceResource ("firmware-memory:" + fields[0],
                    "Firmware memory slot · " + (fields[5] == "" ? slot : fields[5]));
                resource.description = "SMBIOS-reported slot · " + fields[6] + " · " +
                    fields[7] + " · " + fields[8] + " · Type code " + fields[4] +
                    " · May overlap the separate EDAC inventory.";
                resource.add ("Capacity", "B", ProcfsReader.counter (fields[1]));
                resource.add ("Rated speed", "MT/s", ProcfsReader.counter (fields[2]));
                resource.add ("Configured speed", "MT/s", ProcfsReader.counter (fields[3]));
                result.add (resource);
            }
        }

        /** Reports EDAC-exposed populated memory modules without probing privileged DMI data. */
        private void collect_memory_inventory (PerformanceSnapshot result, Cancellable request)
            throws Error {
            var root = "devices/system/edac/mc";
            uint count = 0;
            foreach (var controller in entries (root)) {
                if (!numbered (controller, "mc")) {
                    continue;
                }
                foreach (var slot in entries (root + "/" + controller)) {
                    request.set_error_if_cancelled ();
                    if (count >= 128) {
                        return;
                    }
                    if (!numbered (slot, "dimm")) {
                        continue;
                    }
                    var path = root + "/" + controller + "/" + slot;
                    double size_mib = number (path + "/size");
                    if (size_mib == 0) {
                        continue;
                    }
                    var resource = new PerformanceResource ("memory-module:" + controller + ":" +
                        slot, "Memory module · " + controller + "/" + slot);
                    resource.description = "EDAC-reported memory module";
                    foreach (var field in new string[] { "dimm_label", "dimm_location",
                        "dimm_mem_type", "dimm_dev_type", "dimm_edac_mode" }) {
                        var value = read (path + "/" + field);
                        if (value != "") {
                            resource.description += " · " + value;
                        }
                    }
                    resource.add ("Capacity", "B", size_mib < 0 ? -1 : size_mib * 1048576);
                    resource.add ("Corrected errors", "", number (path + "/dimm_ce_count"));
                    resource.add ("Uncorrected errors", "", number (path + "/dimm_ue_count"));
                    result.add (resource);
                    count++;
                }
            }
        }
    }

    /** Accumulates capacity-normalized, deduplicated visible engine observations. */
    internal sealed class EngineSummary : Object {
        /** Stable device, driver and engine identity. */
        private string id;
        /** Description of the engine shared by the visible clients. */
        private DrmEngine engine;
        /** Sum of valid client observations; may omit inaccessible clients. */
        private double total;
        /** Busiest individual valid client. */
        private double maximum = -1;
        /** Number of clients with comparable counters. */
        private uint valid;
        /** Number of clients observed, including missing or reset counters. */
        private uint count;

        /** Initializes one engine aggregate without claiming device-wide coverage. */
        public EngineSummary (string id, DrmEngine engine) {
            this.id = id;
            this.engine = engine;
        }

        /** Records a valid interval or an unavailable observation. */
        public void add (double usage) {
            count++;
            if (usage >= 0) {
                total += usage;
                maximum = double.max (maximum, usage);
                valid++;
            }
        }

        /** Publishes separate coverage and usage metrics with fixed column ordering. */
        public PerformanceResource resource () {
            var resource = new PerformanceResource (id, (engine.accelerator ? "Accelerator" : "GPU") +
                " engine · " + engine.device + " · " + engine.engine);
            resource.description = "Visible DRM clients only; not total device utilization.";
            resource.add ("Busiest visible client", "%", maximum, 100);
            resource.add ("Sum of visible client utilization", "%",
                valid > 0 && total <= 100 ? total : -1, 100);
            resource.add ("Clients with valid intervals", "", valid);
            resource.add ("Observed clients", "", count);
            return resource;
        }
    }

    /** Associates a DRM client counter with one validated process lifetime for deltas. */
    internal sealed class ObservedEngine : Object {
        /** Observing process lifetime key. */
        public string owner { get; private set; }
        /** Engine telemetry retained until the next scan. */
        public DrmEngine counter { get; private set; }

        /** Constructs one immutable association. */
        public ObservedEngine (string owner, DrmEngine counter) {
            this.owner = owner;
            this.counter = counter;
        }
    }
}
