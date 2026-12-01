namespace Processes.Tests {
    /** Verifies missing readings and non-overlapping peak device aggregation. */
    private void test_summary () {
        var sample = new PerformanceSnapshot (1000000);
        var cpu = new PerformanceResource ("cpu", "CPU");
        cpu.add ("Utilization", "%", 37, 100);
        sample.add (cpu);
        var first_disk = new PerformanceResource ("disk:8:0:sda:1", "Disk 1");
        first_disk.add ("Active time", "%", 80, 100);
        sample.add (first_disk);
        var second_disk = new PerformanceResource ("disk:8:16:sdb:2", "Disk 2");
        second_disk.add ("Active time", "%", 50, 100);
        sample.add (second_disk);
        var network = new PerformanceResource ("network:eth0:2", "Ethernet");
        network.add ("Receive", "B/s", 500);
        network.add ("Send", "B/s", 200);
        sample.add (network);
        var loopback = new PerformanceResource ("network:lo:1", "Loopback");
        loopback.description = "Loopback · up";
        loopback.add ("Receive", "B/s", 5000);
        loopback.add ("Send", "B/s", 5000);
        sample.add (loopback);
        var gpu = new PerformanceResource ("nvml:gpu1", "GPU");
        gpu.add ("Utilization", "%", 55, 100);
        sample.add (gpu);
        var summary = DesktopSummary.summarize (sample).find (DesktopSummary.RESOURCE);
        assert (summary != null && summary.metrics.length == DesktopSummary.COUNT);
        double[] expected = { 37, -1, 80, 700, 55 };
        for (uint index = 0; index < expected.length; index++) {
            assert (summary.metrics.get (index).value == expected[index]);
        }
    }

    /** Verifies consecutive observations, missing-data gaps and recovery hysteresis. */
    private void test_alert () {
        var alert = new ResourceAlert ();
        assert (!alert.observe (90, 90, 80));
        assert (!alert.observe (92, 90, 80));
        assert (!alert.observe (-1, 90, 80));
        assert (!alert.observe (99, 90, 80));
        assert (!alert.observe (99, 90, 80));
        assert (alert.observe (99, 90, 80));
        assert (!alert.observe (99, 90, 80));
        assert (!alert.observe (85, 90, 80));
        assert (!alert.observe (99, 90, 80));
        assert (!alert.observe (80, 90, 80));
        assert (!alert.observe (99, 90, 80));
        assert (!alert.observe (99, 90, 80));
        assert (alert.observe (99, 90, 80));
        alert.reset ();
        assert (!alert.observe (99, 90, 80));
    }

    /** Verifies mountinfo escaping, optional fields, read-only state and malformed inputs. */
    private void test_mount () {
        var mount = MountRecord.parse (
            "29 12 8:1 / /media/test\\040disk ro,nosuid shared:3 - ext4 /dev/sda1 ro");
        assert (mount != null);
        assert (mount.path == "/media/test disk" && mount.device_number == "8:1");
        assert (mount.read_only && !mount.hidden && mount.source == "/dev/sda1");
        var other = MountRecord.parse (
            "30 12 8:1 / /media/test\\040disk rw - ext4 /dev/sda1 rw");
        assert (other != null && !mount.matches (other));
        var hidden = MountRecord.parse ("31 12 0:4 / /proc rw - proc proc rw");
        assert (hidden != null && hidden.hidden && !hidden.read_only);
        assert (MountRecord.decode ("a\\134040b") == "a\\040b");
        assert (MountRecord.parse ("31 12 0:4 / relative rw - proc proc rw") == null);
        assert (MountRecord.parse ("31 12 bad / /proc rw - proc proc rw") == null);
        assert (MountRecord.parse ("invalid") == null);
    }

    /** Checks real capacity metadata, unknowns, stale identities, and automatic probing policy. */
    private void test_mount_capacity () {
        var mount = MountRecord.parse ("29 12 8:1 / /mnt rw - ext4 /dev/sda1 rw");
        var remote = MountRecord.parse ("30 12 0:55 / /net rw - nfs server:/data rw");
        assert (mount != null && mount.supports_automatic_capacity ());
        assert (remote != null && !remote.supports_automatic_capacity ());
        assert (mount.usage_fraction () < 0);
        var info = new FileInfo ();
        info.set_attribute_uint64 ("filesystem::size", 1000);
        info.set_attribute_uint64 ("filesystem::used", 400);
        info.set_attribute_uint64 ("filesystem::free", 500);
        mount.update_capacity (info);
        assert (mount.total_bytes == 1000 && mount.used_bytes == 400);
        assert (mount.free_bytes () == 600 && mount.available_bytes == 500);
        assert (mount.usage_fraction () == 0.4);
        remote.restore_capacity (mount);
        assert (remote.total_bytes < 0);
        var incomplete = new FileInfo ();
        incomplete.set_attribute_uint64 ("filesystem::size", 100);
        mount.update_capacity (incomplete);
        assert (mount.free_bytes () < 0 && mount.usage_fraction () < 0);
    }

    /** Verifies exact process lifetime matching and group propagation of window status. */
    private void test_window_observations () {
        var snapshot = new ProcessSnapshot (1);
        try {
            var identity = new ProcessIdentity (42, 100);
            var sample = new ProcessSample (new ProcessRecord (identity, 1, "Example",
                Native.current_uid ()));
            snapshot.samples.insert (42, sample);
            var stale = Variant.parse (new VariantType ("a(isss)"),
                "[(42, '99', 'example.desktop', 'unresponsive')]");
            WindowClient.apply_observations (snapshot, stale);
            assert (!sample.has_window && !sample.window_unresponsive);
            var rows = Variant.parse (new VariantType ("a(isss)"),
                "[(42, '100', 'example.desktop', 'unresponsive'), " +
                "(42, '100', 'example.desktop', 'responsive')]");
            WindowClient.apply_observations (snapshot, rows);
            assert (sample.has_window && sample.window_unresponsive);
            var group = new ProcessRow.group ("app", "Example", true);
            group.add (new ProcessRow.process (sample));
            assert (group.window_unresponsive);
        } catch (Error error) {
            assert_not_reached ();
        }
    }

    /** Verifies logind filtering, PID/UID order and preservation of delay locks. */
    private void test_inhibitors () {
        try {
            var rows = Variant.parse (new VariantType ("a(ssssuu)"),
                "[('sleep:idle', 'Example', 'Working', 'delay', 1000, 42), " +
                "('shutdown', 'Other', 'Shutdown only', 'block', 1000, 43)]");
            var report = SleepInhibitors.format_logind (rows);
            assert (report.contains ("Example") && report.contains ("delay"));
            assert (report.contains ("PID 42 · UID 1000") && !report.contains ("Other"));
            var empty = Variant.parse (new VariantType ("a(ssssuu)"), "[]");
            assert (SleepInhibitors.format_logind (empty).contains ("No sleep"));
        } catch (Error error) {
            assert_not_reached ();
        }
    }

    /** Registers focused desktop aggregation, alert and mount parser tests. */
    public int main (string[] args) {
        Test.init (ref args);
        Test.add_func ("/desktop/summary/peak-device-accounting", test_summary);
        Test.add_func ("/desktop/alerts/hysteresis", test_alert);
        Test.add_func ("/desktop/mounts/kernel-format", test_mount);
        Test.add_func ("/desktop/mounts/capacity-and-policy", test_mount_capacity);
        Test.add_func ("/desktop/windows/exact-lifetime", test_window_observations);
        Test.add_func ("/desktop/inhibitors/typed-logind", test_inhibitors);
        return Test.run ();
    }
}
