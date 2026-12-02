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

    /** Registers the focused, non-GUI snapshot coordination tests. */
    public int main (string[] args) {
        Test.init (ref args);
        Test.add_func ("/monitoring/coordinator/reuse-and-cancellation", test_coordinator);
        Test.add_func ("/monitoring/coordinator/shared-performance", test_shared_performance);
        return Test.run ();
    }
}
