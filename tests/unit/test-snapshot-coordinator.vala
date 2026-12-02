namespace Processes.Tests {
    /** Checks shared observation identity, independent resources and canceled cache requests. */
    private void test_coordinator () {
        string? root = null;
        try {
            root = DirUtils.make_tmp ("processes-coordinator-XXXXXX");
            FileUtils.set_contents (Path.build_filename (root, "stat"),
                "cpu 100 0 100 200 10 0 0 0\ncpu0 100 0 100 200 10 0 0 0\n");
            FileUtils.set_contents (Path.build_filename (root, "meminfo"),
                "MemTotal: 1000 kB\nMemAvailable: 400 kB\n");
            var coordinator = new SnapshotCoordinator (false, root, root);
            var request = new Cancellable ();
            var first = coordinator.collect_processes (request);
            assert (first == coordinator.collect_processes (request));
            assert (first.memory_total == 1024000);
            var performance = coordinator.collect_performance (request);
            assert (performance == coordinator.collect_performance (request, true));
            assert (performance.find ("memory") != null);
            var canceled = new Cancellable ();
            canceled.cancel ();
            try {
                coordinator.collect_processes (canceled);
                Test.fail ();
            } catch (IOError.CANCELLED error) {
                assert (error.message.length > 0);
            }
            Thread.usleep (300000);
            var later = coordinator.collect_processes (request);
            assert (later != first && later.time_us > first.time_us);
        } catch (Error error) {
            Test.message ("Coordinator fixture failed: %s", error.message);
            Test.fail ();
        } finally {
            if (root != null) {
                FileUtils.unlink (Path.build_filename (root, "stat"));
                FileUtils.unlink (Path.build_filename (root, "meminfo"));
                DirUtils.remove (root);
            }
        }
    }

    /** Rejects stale snapshots and decodes explicit missing metrics without raw counters. */
    private void test_shared_performance () {
        try {
            string text = "{\"schema_version\":1,\"kind\":\"performance\"," +
                "\"source\":\"personal-monitor\",\"monotonic_us\":1000000,\"rows\":[{" +
                "\"resource\":\"cpu\",\"title\":\"CPU\",\"description\":\"\"," +
                "\"metric\":\"Usage\",\"unit\":\"%\",\"value\":null,\"maximum\":100}]}";
            var snapshot = SharedPerformance.decode (text, 2000000);
            assert (snapshot != null && snapshot.shared && snapshot.time_us == 1000000);
            var cpu = snapshot.find ("cpu");
            assert (cpu != null && cpu.metrics.length == 1 && cpu.counters.length == 0);
            assert (cpu.metrics.get (0).value == -1);
            assert (SharedPerformance.decode (text, 47000000) == null);
            assert (SharedPerformance.decode (text, 500000) == null);
        } catch (Error error) {
            Test.message ("Cache decoder fixture failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Decodes a flat cached lifetime and rejects stale or duplicate cached process rows. */
    private void test_shared_processes () {
        try {
            string row = "{\"pid\":42,\"start_time_ticks\":\"99\",\"parent_pid\":1," +
                "\"uid\":1000,\"user\":\"user\",\"name\":\"worker\",\"state\":\"S\"," +
                "\"kernel_thread\":false,\"cgroup\":\"/\",\"cpu_percent\":2.5," +
                "\"resident_bytes\":4096,\"disk_bytes_per_second\":null," +
                "\"socket_bytes_per_second\":null,\"gpu_percent\":null," +
                "\"estimated_cpu_package_watts\":null,\"threads\":1}";
            string envelope = "{\"schema_version\":1,\"kind\":\"processes\"," +
                "\"source\":\"personal-monitor\",\"monotonic_us\":1000000," +
                "\"candidates\":2,\"logical_cpus\":8,\"memory_total\":8192," +
                "\"memory_available\":4096,\"host_cpu_percent\":3,\"rows\":[";
            var snapshot = SharedProcesses.decode (envelope + row + "]}", 2000000);
            assert (snapshot != null && snapshot.shared && snapshot.samples.size () == 1);
            var sample = snapshot.samples.lookup (42);
            assert (sample != null && sample.cpu_percent == 2.5 && sample.disk_rate == -1);
            assert (SharedProcesses.decode (envelope + row + "]}", 47000000) == null);
            assert (SharedProcesses.decode (envelope + row + "," + row + "]}", 2000000) == null);
        } catch (Error error) {
            Test.message ("Shared process decoder fixture failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Builds a private presentation page with exact field and continuation metadata. */
    private string shared_page (int64 stamp, int pid, int after, string next) {
        return "{\"schema_version\":1,\"kind\":\"processes\",\"source\":\"personal-monitor\"," +
            "\"presentation_version\":1,\"graphics_limited\":false,\"monotonic_us\":" + stamp.to_string () +
            ",\"snapshot_stamp\":" + stamp.to_string () + ",\"candidates\":3,\"snapshot_rows\":2," +
            "\"desktop_rows\":2,\"coverage_incomplete\":true,\"page_after_pid\":" + after.to_string () +
            ",\"next_after_pid\":" + next + ",\"logical_cpus\":8,\"memory_total\":8192," +
            "\"memory_available\":4096,\"host_cpu_percent\":3,\"rows\":[{\"pid\":" + pid.to_string () +
            ",\"start_time_ticks\":\"99\",\"parent_pid\":1,\"uid\":1000,\"user\":\"user\",\"name\":\"worker\"," +
            "\"state\":\"S\",\"kernel_thread\":false,\"cgroup\":\"/\",\"cpu_percent\":2.5,\"resident_bytes\":4096," +
            "\"disk_bytes_per_second\":null,\"socket_bytes_per_second\":null,\"gpu_percent\":4," +
            "\"estimated_cpu_package_watts\":null,\"threads\":1,\"app_id\":\"org.example.Worker.desktop\"," +
            "\"app_name\":\"Worker\",\"app_icon\":\"\",\"executable\":\"/usr/bin/worker\",\"package_name\":\"worker\"," +
            "\"architecture\":\"amd64\",\"affinity\":\"0-7\",\"context_switches\":\"\",\"gids\":\"\"," +
            "\"capabilities\":\"\",\"seccomp\":\"\",\"nice\":-5,\"policy\":0,\"cpu_ticks\":\"100\"," +
            "\"session_id\":1,\"user_ticks\":90,\"system_ticks\":10,\"last_cpu\":0,\"virtual_bytes\":8192," +
            "\"peak_bytes\":4096,\"swap_bytes\":null,\"read_bytes\":1,\"write_bytes\":2,\"read_calls\":3," +
            "\"write_calls\":4,\"nvml_memory\":null,\"accelerator_percent\":null,\"drm_local_bytes\":null," +
            "\"drm_system_bytes\":1024,\"graphics_clients\":{\"device/driver/client/engine\":4}," +
            "\"scope_path\":\"/app.slice/worker.scope\",\"scope_invocation\":\"invocation\",\"scope_rate\":12}]}\n";
    }

    /** Decodes the private page transport using memory rather than a running monitor. */
    private ProcessSnapshot? decode_shared_pages (string pages) throws Error {
        var stream = new MemoryInputStream.from_bytes (new Bytes (pages.data));
        return SharedProcesses.decode_pages (stream, new Cancellable ());
    }

    /** Verifies grouping fields, deduplicated counters and rejection of mixed or incomplete pages. */
    private void test_shared_pages () {
        try {
            int64 stamp = get_monotonic_time () - 1000;
            var first = shared_page (stamp, 42, 0, "42");
            var second = shared_page (stamp, 43, 42, "null");
            var result = decode_shared_pages (first + second);
            assert (result != null && result.shared && result.shared_incomplete && result.shared_rows == 2);
            assert (result.samples.size () == 2);
            var worker = result.samples.lookup (42);
            assert (worker.app_id == "org.example.Worker.desktop" && worker.nice_value == -5);
            assert (worker.virtual_bytes == 8192 && worker.command == "" && !worker.has_window);
            assert (worker.network_scope != null && worker.network_scope.rate == 12);
            var model = new ProcessViewModel (result, "", 0, 0, false,
                new HashTable<string, bool> (str_hash, str_equal));
            var roots = model.build (ProcessViewModel.APPLICATIONS);
            var group = (ProcessRow) roots.get_item (0);
            assert (group.cpu_partial && group.memory_partial && group.gpu == 4);
            assert (group.network.rate == 12);
            assert (decode_shared_pages (first) == null);
            foreach (var invalid in new string[] {
                first + shared_page (stamp + 1, 43, 42, "null"),
                first + shared_page (stamp, 42, 42, "null"),
                first + shared_page (stamp, 43, 41, "null"),
                first + second + second }) {
                try {
                    decode_shared_pages (invalid);
                    Test.fail ();
                } catch (IOError.INVALID_DATA error) {
                    assert (error.message.length > 0);
                }
            }
        } catch (Error error) {
            Test.message ("Shared page fixture failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Registers the focused, non-GUI snapshot coordination tests. */
    public int main (string[] args) {
        Test.init (ref args);
        Test.add_func ("/monitoring/coordinator/reuse-and-cancellation", test_coordinator);
        Test.add_func ("/monitoring/coordinator/shared-performance", test_shared_performance);
        Test.add_func ("/monitoring/coordinator/shared-processes", test_shared_processes);
        Test.add_func ("/monitoring/coordinator/shared-pages", test_shared_pages);
        return Test.run ();
    }
}
