namespace Processes.Tests {
    /** Exercises runtime and installed-unit merging with real GVariant wire shapes. */
    private void test_unit_merge () {
        try {
            var loaded = Variant.parse (new VariantType ("(ssssssouso)"),
                "('example.service', 'Example', 'loaded', 'active', 'running', '', " +
                "objectpath '/org/freedesktop/systemd1/unit/example_2eservice', uint32 0, " +
                "'', objectpath '/')");
            var record = SystemdClient.decode_unit (loaded, false, ":1.7");
            var snapshot = new ServiceSnapshot ();
            snapshot.records.insert (record.name, record);
            var files = Variant.parse (new VariantType ("a(ss)"),
                "[('/usr/lib/systemd/system/example.service', 'enabled'), " +
                "('/usr/lib/systemd/system/example.timer', 'disabled')]");
            SystemdClient.merge_files (snapshot, files, false, ":1.7");
            assert (snapshot.records.size () == 2);
            assert (record.active_state == "active" && record.file_state == "enabled");
            assert (record.description == "Example" && record.owner == ":1.7");
            assert (record.matches ("example"));
            assert (!record.matches ("missing"));
            var timer = snapshot.records.lookup ("example.timer");
            assert (timer != null && timer.object_path == "" && timer.file_state == "disabled");
            assert (timer.memory_bytes == uint64.MAX && timer.cpu_percent < 0);
        } catch (Error error) {
            Test.message ("Unit fixture failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Verifies optional counters and rejects cross-activation, reset and first-sample rates. */
    private void test_accounting () {
        try {
            var first = new ServiceRecord ("example.service", true, ":1.7");
            var second = new ServiceRecord ("example.service", true, ":1.7");
            var counters = Variant.parse (new VariantType ("a{sv}"),
                "{'MainPID': <uint32 42>, 'ExecMainStartTimestampMonotonic': <uint64 25>, " +
                "'CPUUsageNSec': <uint64 1000000000>, 'MemoryCurrent': <uint64 0>}");
            SystemdClient.apply_accounting (first, counters);
            SystemdClient.apply_accounting (second, counters);
            assert (first.main_pid == 42 && first.memory_bytes == 0);
            first.identity = new ProcessIdentity (42, 10);
            second.identity = new ProcessIdentity (42, 10);
            first.sample_us = 1000000;
            second.sample_us = 2000000;
            second.cpu_ns = 2500000000;
            second.calculate_rate (null);
            assert (second.cpu_percent < 0);
            second.calculate_rate (first);
            assert (second.cpu_percent == 150.0);
            second.cpu_ns = 0;
            second.calculate_rate (first);
            assert (second.cpu_percent < 0);
            second.cpu_ns = 2500000000;
            second.identity = new ProcessIdentity (42, 11);
            second.calculate_rate (first);
            assert (second.cpu_percent < 0);
            var missing = Variant.parse (new VariantType ("a{sv}"),
                "{'MemoryCurrent': <'wrong type'>}");
            SystemdClient.apply_accounting (second, missing);
            assert (second.memory_bytes == uint64.MAX && second.cpu_ns == uint64.MAX);
        } catch (Error error) {
            Test.message ("Accounting fixture failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Verifies scope-specific argv and keeps even hostile text within one argument. */
    private void test_output_arguments () {
        var unit = new ServiceRecord ("fixture.service", true, ":1.2");
        var logs = ServiceOutput.arguments (unit, true);
        assert (logs[0] == "/usr/bin/journalctl");
        assert (logs[5] == "--user" && logs[6] == "--user-unit=fixture.service");
        var config = ServiceOutput.arguments (unit, false);
        assert (config[0] == "/usr/bin/systemctl" && config[5] == "--");
        assert (config[6] == "fixture.service");
        var hostile = new ServiceRecord ("--example; echo unsafe", false, ":1.2");
        config = ServiceOutput.arguments (hostile, false);
        assert (config.length == 7 && config[3] == "--system" && config[6] == hostile.name);
        logs = ServiceOutput.arguments (hostile, true);
        assert (logs.length == 7 && logs[6] == "--unit=" + hostile.name);
    }

    /** Verifies bounded accounting rotation and file-only dependency declaration extraction. */
    private void test_rotation_and_declarations () {
        var active = new ListStore (typeof (ServiceRecord));
        active.append (new ServiceRecord ("a.service", false, ":1.2"));
        active.append (new ServiceRecord ("b.service", false, ":1.2"));
        active.append (new ServiceRecord ("c.service", false, ":1.2"));
        assert (SystemdClient.next_accounting_index (active, "b.service") == 2);
        assert (SystemdClient.next_accounting_index (active, "c.service") == 0);
        var text = ServiceOutput.dependency_directives ("# /usr/lib/systemd/system/a.service\n" +
            "[Unit]\nRequires=b.service\nAfter=b.service\n[Service]\nExecStart=/bin/true\n");
        assert (text.contains ("Requires=b.service") && text.contains ("After=b.service"));
        assert (!text.contains ("ExecStart"));
    }

    /** Registers isolated tests that do not require systemd or mutate host services. */
    public int main (string[] args) {
        Test.init (ref args);
        Test.add_func ("/services/unit-merge", test_unit_merge);
        Test.add_func ("/services/accounting", test_accounting);
        Test.add_func ("/services/output-arguments", test_output_arguments);
        Test.add_func ("/services/rotation-and-declarations", test_rotation_and_declarations);
        return Test.run ();
    }
}
