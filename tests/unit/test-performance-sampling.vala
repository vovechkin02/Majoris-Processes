namespace Processes.Tests {
    /** Writes one deterministic fixture file, creating its parent directories. */
    private void write_fixture (string root, string path, string text) throws Error {
        var filename = Path.build_filename (root, path);
        DirUtils.create_with_parents (Path.get_dirname (filename), 0700);
        FileUtils.set_contents (filename, text);
    }

    /** Removes only the isolated fixture tree and never follows symbolic links. */
    private void remove_fixture (string path) throws Error {
        var file = File.new_for_path (path);
        if (file.query_file_type (FileQueryInfoFlags.NOFOLLOW_SYMLINKS) == FileType.DIRECTORY) {
            var children = file.enumerate_children ("standard::name",
                FileQueryInfoFlags.NOFOLLOW_SYMLINKS);
            FileInfo? child;
            while ((child = children.next_file ()) != null) {
                remove_fixture (Path.build_filename (path, child.get_name ()));
            }
            children.close ();
        }
        file.delete ();
    }

    /** Builds a two-sample fixture with controlled CPU, paging, disk, network and PSI deltas. */
    private void fixture (string root, bool later) throws Error {
        write_fixture (root, "proc/stat", later ?
            "cpu 140 0 120 240 10 0 0 0 100 0\ncpu0 140 0 120 240 10 0 0 0 100 0\n" :
            "cpu 100 0 100 200 10 0 0 0 80 0\ncpu0 100 0 100 200 10 0 0 0 80 0\n");
        write_fixture (root, "proc/cpuinfo", "model name\t: Fixture processor\n");
        write_fixture (root, "proc/meminfo", "MemTotal: 1000 kB\nMemAvailable: 400 kB\n" +
            "MemFree: 100 kB\nCached: 200 kB\nSwapTotal: 500 kB\nSwapFree: 200 kB\n");
        write_fixture (root, "proc/vmstat", later ?
            "pgfault 120\npgmajfault 6\npswpin 5\npswpout 8\n" :
            "pgfault 100\npgmajfault 2\npswpin 1\npswpout 2\n");
        write_fixture (root, "proc/swaps", "Filename Type Size Used Priority\n/dev/zram0 partition 500 300 10\n");
        write_fixture (root, "sys/block/zram0/mm_stat", "4096 1024 2048 0 0 0 0 0\n");
        write_fixture (root, "proc/pressure/memory", later ?
            "some avg10=1.50 avg60=0.50 avg300=0.20 total=200000\nfull avg10=0.20 avg60=0.10 avg300=0.05 total=50000\n" :
            "some avg10=1.50 avg60=0.50 avg300=0.20 total=100000\nfull avg10=0.20 avg60=0.10 avg300=0.05 total=10000\n");
        write_fixture (root, "proc/pressure/cpu", "some avg10=0.00 avg60=0.00 avg300=0.00 total=0\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n");
        write_fixture (root, "proc/diskstats", later ?
            "8 0 sda 12 0 120 50 24 0 240 90 2 1200 0\n8 1 sda1 12 0 120 50 24 0 240 90 2 1200 0\n" :
            "8 0 sda 10 0 100 30 20 0 200 50 0 200 0\n8 1 sda1 10 0 100 30 20 0 200 50 0 200 0\n");
        write_fixture (root, "sys/dev/block/8:0/size", "4096\n");
        write_fixture (root, "sys/dev/block/8:0/diskseq", "9\n");
        write_fixture (root, "sys/dev/block/8:1/partition", "1\n");
        write_fixture (root, "proc/net/dev", later ?
            "eth0: 500 10 1 2 0 0 0 0 900 20 3 4 0 0 0 0\n" :
            "eth0: 100 2 0 0 0 0 0 0 300 4 1 1 0 0 0 0\n");
        write_fixture (root, "sys/class/net/eth0/ifindex", "2\n");
        write_fixture (root, "sys/class/net/eth0/operstate", "up\n");
    }

    /** Retrieves a named measurement and fails if the expected resource or field is absent. */
    private double value (PerformanceSnapshot snapshot, string id, string name) {
        var resource = snapshot.find (id);
        assert (resource != null);
        for (uint index = 0; index < resource.metrics.length; index++) {
            var metric = resource.metrics.get (index);
            if (metric.name == name) {
                return metric.value;
            }
        }
        assert_not_reached ();
    }

    /** Verifies exact deltas, unavailable observations, guest exclusion and device identity. */
    private void test_fixture_rates () {
        string? root = null;
        try {
            root = DirUtils.make_tmp ("processes-performance-XXXXXX");
            fixture (root, false);
            var reader = new PerformanceReader (Path.build_filename (root, "proc"),
                Path.build_filename (root, "sys"), 4096);
            var request = new Cancellable ();
            var first = reader.scan (null, request, 1000000);
            assert (value (first, "cpu", "Utilization") < 0);
            assert (value (first, "memory", "Used") == 614400);
            assert (value (first, "memory", "Utilization") == 60);
            assert (value (first, "memory", "Locked") < 0);
            assert (value (first, "swap:/dev/zram0", "Compressed data") == 1024);
            assert (first.find ("disk:8:1:sda1:") == null);
            fixture (root, true);
            var second = reader.scan (first, request, 3000000);
            assert (value (second, "cpu", "Utilization") == 60);
            assert (value (second, "cpu0", "Kernel and interrupts") == 20);
            assert (value (second, "memory", "Page faults") == 10);
            assert (value (second, "swap", "Swap in") == 8192);
            assert (value (second, "pressure:memory", "Some stall") == 5);
            assert (value (second, "pressure:memory", "Full stall") == 2);
            assert (value (second, "pressure:cpu", "Full stall") < 0);
            assert (value (second, "pressure:io", "Some average (10 s)") < 0);
            assert (value (second, "disk:8:0:sda:9", "Read") == 5120);
            assert (value (second, "disk:8:0:sda:9", "Write") == 10240);
            assert (value (second, "disk:8:0:sda:9", "Active time") == 50);
            assert (value (second, "disk:8:0:sda:9", "Average read/write completion") == 10);
            assert (value (second, "network:eth0:2", "Receive") == 200);
            assert (value (second, "network:eth0:2", "Send") == 300);
            fixture (root, false);
            write_fixture (root, "sys/dev/block/8:0/diskseq", "10\n");
            write_fixture (root, "sys/class/net/eth0/ifindex", "3\n");
            var reset = reader.scan (second, request, 5000000);
            assert (value (reset, "cpu", "Utilization") < 0);
            assert (value (reset, "disk:8:0:sda:10", "Read") < 0);
            assert (value (reset, "network:eth0:3", "Receive") < 0);
            var no_interval = reader.scan (reset, request, 5000000);
            assert (value (no_interval, "cpu", "Utilization") < 0);
        } catch (Error error) {
            Test.message ("Fixture failed: %s", error.message);
            Test.fail ();
        } finally {
            if (root != null) {
                try {
                    remove_fixture (root);
                } catch (Error error) {
                    Test.message ("Cleanup failed: %s", error.message);
                    Test.fail ();
                }
            }
        }
    }

    /** Exercises synthetic hardware, unit conversion, missing data and counter resets. */
    private void test_hardware () {
        string? root = null;
        try {
            root = DirUtils.make_tmp ("processes-hardware-XXXXXX");
            fixture (root, false);
            write_fixture (root, "sys/class/drm/card0/device/uevent",
                "DRIVER=amdgpu\nPCI_SLOT_NAME=0000:01:00.0\n");
            write_fixture (root, "sys/class/drm/card0/device/vendor", "0x1002\n");
            write_fixture (root, "sys/class/drm/card0/device/gpu_busy_percent", "42\n");
            write_fixture (root, "sys/class/drm/card0/device/mem_info_vram_total", "8192\n");
            write_fixture (root, "sys/class/accel/accel0/device/uevent",
                "DRIVER=intel_vpu\nPCI_SLOT_NAME=0000:02:00.0\n");
            write_fixture (root, "sys/class/accel/accel0/device/npu_busy_time_us", "100000\n");
            write_fixture (root, "sys/class/hwmon/hwmon0/name", "coretemp\n");
            write_fixture (root, "sys/class/hwmon/hwmon0/temp1_input", "42500\n");
            write_fixture (root, "sys/class/powercap/intel-rapl:0/name", "package-0\n");
            write_fixture (root, "sys/class/powercap/intel-rapl:0/energy_uj", "1000000\n");
            write_fixture (root, "sys/class/power_supply/BAT0/type", "Battery\n");
            write_fixture (root, "sys/class/power_supply/BAT0/status", "Discharging\n");
            write_fixture (root, "sys/class/power_supply/BAT0/energy_now", "40000000\n");
            write_fixture (root, "sys/class/power_supply/BAT0/power_now", "10000000\n");
            write_fixture (root, "sys/devices/system/edac/mc/mc0/dimm0/size", "8192\n");
            write_fixture (root, "sys/devices/system/edac/mc/mc0/dimm0/dimm_mem_type", "DDR4\n");
            write_fixture (root, "sys/devices/system/cpu/cpu0/topology/core_id", "0\n");
            write_fixture (root, "sys/devices/system/cpu/cpu0/topology/physical_package_id", "0\n");
            var reader = new PerformanceReader (Path.build_filename (root, "proc"),
                Path.build_filename (root, "sys"), 4096);
            var request = new Cancellable ();
            var first = reader.scan (null, request, 1000000);
            assert (value (first, "gpu:0000:01:00.0:amdgpu", "Utilization") == 42);
            assert (value (first, "gpu:0000:01:00.0:amdgpu", "Temperature") < 0);
            assert (value (first, "sensor:hwmon0:coretemp:temp1_input", "Reading") == 42.5);
            assert (value (first, "battery:BAT0:", "Estimated remaining time") == 4);
            assert (value (first, "cpu", "Observed physical cores") == 1);
            assert (value (first, "memory-module:mc0:dimm0", "Capacity") == 8589934592.0);
            assert (value (first, "npu:0000:02:00.0:intel_vpu", "Utilization") < 0);
            assert (value (first, "powercap:intel-rapl:0:package-0", "Average power") < 0);
            write_fixture (root, "sys/class/accel/accel0/device/npu_busy_time_us", "600000\n");
            write_fixture (root, "sys/class/powercap/intel-rapl:0/energy_uj", "21000000\n");
            var next = reader.scan (first, request, 3000000);
            assert (value (next, "npu:0000:02:00.0:intel_vpu", "Utilization") == 25);
            assert (value (next, "powercap:intel-rapl:0:package-0", "Average power") == 10);
            write_fixture (root, "sys/class/powercap/intel-rapl:0/energy_uj", "100\n");
            var reset = reader.scan (next, request, 5000000);
            assert (value (reset, "powercap:intel-rapl:0:package-0", "Average power") < 0);
        } catch (Error error) {
            Test.message ("Hardware fixture failed: %s", error.message);
            Test.fail ();
        } finally {
            if (root != null) {
                try {
                    remove_fixture (root);
                } catch (Error error) {
                    Test.message ("Cleanup failed: %s", error.message);
                    Test.fail ();
                }
            }
        }
    }

    /** Checks deduplication, capacity, cycle timing, memory units and invalid deltas. */
    private void test_drm () {
        var first = new DrmObservation ();
        var next = new DrmObservation ();
        var prefix = "drm-driver: i915\ndrm-pdev: 0000:00:02.0\ndrm-client-id: 7\n";
        DrmReader.parse (prefix + "drm-engine-render: 100000000 ns\n" +
            "drm-engine-capacity-render: 2\ndrm-resident-system: 3 KiB\n", first);
        var later = prefix + "drm-engine-render: 1100000000 ns\n" +
            "drm-engine-capacity-render: 2\ndrm-resident-system: 4 KiB\n";
        DrmReader.parse (later, next);
        DrmReader.parse (later, next);
        assert (next.engines.size () == 1);
        assert (next.memory.size () == 1);
        assert (next.graphics_usage (first, 2) == 25);
        assert (next.resident_bytes (false) == 4096);
        assert (first.graphics_usage (next, 2) < 0);
        assert (next.graphics_usage (first, 2, true) < 0);
        var cycles_first = new DrmObservation ();
        var cycles_next = new DrmObservation ();
        DrmReader.parse (prefix + "drm-cycles-render: 100\ndrm-total-cycles-render: 1000\n",
            cycles_first);
        DrmReader.parse (prefix + "drm-cycles-render: 200\ndrm-total-cycles-render: 1400\n",
            cycles_next);
        assert (cycles_next.graphics_usage (cycles_first, 2) == 25);
        var xdna_first = new DrmObservation ();
        var xdna_next = new DrmObservation ();
        var xdna = "drm-driver: amdxdna_accel_driver\ndrm-pdev: 0000:01:00.0\ndrm-client-id: 7\n";
        DrmReader.parse (xdna + "drm-engine-amdxdna_accel_driver: 100000000 ns\n",
            xdna_first);
        DrmReader.parse (xdna + "drm-engine-amdxdna_accel_driver: 600000000 ns\n",
            xdna_next);
        assert (xdna_next.graphics_usage (xdna_first, 2, true) == 25);
        assert (xdna_next.graphics_usage (xdna_first, 2) < 0);
    }

    /** Validates vendor decoding independently of a proprietary driver. */
    private void test_nvml_record () {
        var snapshot = new PerformanceSnapshot (1);
        HardwareReader.add_nvml (snapshot, "GPU-test\tFixture\t20\t-1\t1024\t2048\t" +
            "40\t25000\t50000\t1000\t500\t-1\t10\t0\t4\t16\n");
        assert (value (snapshot, "nvml:GPU-test", "Power") == 25);
        assert (value (snapshot, "nvml:GPU-test", "Memory controller activity") < 0);
        assert (value (snapshot, "nvml:GPU-test", "Video decode") == 0);
        var drm = new PerformanceResource ("gpu:0000:03:02.1:nvidia", "GPU");
        drm.add ("Utilization", "%", -1, 100);
        drm.add ("Fan speed", "RPM", 1000);
        snapshot.add (drm);
        HardwareReader.add_nvml (snapshot, "GPU-other\tFixture\t37\t18\t4096\t8192\t" +
            "40\t25000\t50000\t1000\t500\t50\t10\t0\t4\t16\t0000:03:02.1\n");
        assert (snapshot.find ("nvml:GPU-other") == null);
        assert (value (snapshot, drm.id, "Utilization") == 37);
        assert (value (snapshot, drm.id, "Fan speed (%)") == 50);
    }

    /** Checks history retention, invalid timestamps, and absent device gaps. */
    private void test_history () {
        var history = new PerformanceHistory ();
        for (int index = 1; index <= 305; index++) {
            var sample = new PerformanceSnapshot ((int64) index * 1000000);
            if (index != 304) {
                var resource = new PerformanceResource ("cpu", "CPU");
                resource.add ("Utilization", "%", 25, 100);
                sample.add (resource);
            }
            history.append (sample);
        }
        assert (history.frames.length == 301);
        assert (history.frames.get (0).time_us == 5000000);
        assert (history.frames.get (299).get_value ("cpu", 0) < 0);
        assert (history.frames.get (300).get_value ("cpu", 0) == 25);
        history.append (new PerformanceSnapshot (1000000));
        assert (history.frames.length == 301);
        history.clear ();
        assert (history.frames.length == 0);
    }

    /** Verifies restart boundaries and safe NetworkManager device/SSID decoding. */
    private void test_presentation_metadata () {
        var history = new PerformanceHistory ();
        history.append (new PerformanceSnapshot (1000000));
        history.append (new PerformanceSnapshot (2000000), true);
        assert (!history.frames.get (0).break_before);
        assert (history.frames.get (1).break_before);
        var first = new PerformanceSnapshot (3000000);
        var initial = new PerformanceResource ("dynamic", "Dynamic device");
        initial.add ("Read", "B/s", 10);
        initial.add ("Write", "B/s", 20);
        first.add (initial);
        history.append (first);
        var second = new PerformanceSnapshot (4000000);
        var changed = new PerformanceResource ("dynamic", "Dynamic device");
        changed.add ("Write", "B/s", 30);
        changed.add ("Read", "B/s", 40);
        second.add (changed);
        history.append (second);
        var key = history.frames.get (3).metric_key ("dynamic", 0);
        assert (history.frames.get (2).get_named_value ("dynamic", key) == 20);
        assert (history.frames.get (3).get_named_value ("dynamic", key) == 30);
        assert (NetworkMetadata.classify (2) == "Wi-Fi");
        assert (NetworkMetadata.classify (8) == "Cellular modem");
        assert (NetworkMetadata.classify (16) == "TUN/TAP");
        assert (NetworkMetadata.classify (999) == "");
        try {
            var ssid = Variant.parse (new VariantType ("ay"), "[0x41, 0x00, 0xff, 0x42]");
            assert (NetworkMetadata.display_ssid (ssid) == "A\\x00\\xffB");
            assert (NetworkMetadata.display_ssid (new Variant.string ("invalid")) == "");
        } catch (Error error) {
            Test.message ("SSID fixture failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Checks collection in the real namespace and cancellation before any sample is read. */
    private void test_live () {
        var reader = new PerformanceReader ();
        try {
            var request = new Cancellable ();
            var sample = reader.scan (null, request);
            assert (sample.find ("cpu") != null);
            assert (value (sample, "memory", "Total") > 0);
            request.cancel ();
            try {
                reader.scan (sample, request);
                Test.fail ();
            } catch (IOError.CANCELLED error) {
                assert (error.message.length > 0);
            }
        } catch (Error error) {
            Test.message ("Live collection failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Registers deterministic accounting, history, and live collection checks. */
    public int main (string[] args) {
        Test.init (ref args);
        Test.add_func ("/performance/sampling/fixture-rates", test_fixture_rates);
        Test.add_func ("/performance/hardware/sysfs", test_hardware);
        Test.add_func ("/performance/hardware/drm", test_drm);
        Test.add_func ("/performance/hardware/nvml-record", test_nvml_record);
        Test.add_func ("/performance/history/retention-and-gaps", test_history);
        Test.add_func ("/performance/presentation/metadata", test_presentation_metadata);
        Test.add_func ("/performance/sampling/live-and-canceled", test_live);
        return Test.run ();
    }
}
