namespace Processes.Tests {
    /** Constructs a deterministic process stat fixture, including spaces and parentheses. */
    private string stat_fixture (int pid, int parent, uint64 start, uint64 cpu_ticks) {
        string[] fields = new string[39];
        for (int index = 0; index < fields.length; index++) {
            fields[index] = "0";
        }
        fields[0] = "S";
        fields[1] = parent.to_string ();
        fields[11] = cpu_ticks.to_string ();
        fields[16] = "5";
        fields[19] = start.to_string ();
        fields[21] = "3";
        fields[38] = "5";
        return "%d (test ) command) %s".printf (pid, string.joinv (" ", fields));
    }

    /** Validates stat field indexing and negative/unavailable counters. */
    private void test_stat_parser () {
        var sample = ProcfsReader.parse_stat (42, stat_fixture (42, 1, 100, 50), 1000);
        assert (sample != null);
        assert (sample.record.name == "test ) command");
        assert (sample.record.parent_pid == 1);
        assert (sample.record.identity.start_time_ticks == 100);
        assert (sample.cpu_ticks == 50);
        assert (sample.nice_value == 5);
        assert (sample.policy == 5);
        assert (sample.resident_bytes == 3 * Native.page_size ());
        assert (sample.cpu_percent < 0 && sample.disk_rate < 0);
        assert (ProcfsReader.parse_stat (43, stat_fixture (42, 1, 100, 50), 1000) == null);
        assert (ProcfsReader.parse_stat (42, "invalid", 1000) == null);
        assert (ProcfsReader.counter ("") == -1);
        assert (ProcfsReader.counter ("0") == 0);
        assert (ProcfsReader.counter ("-1") == -1);
    }

    /** Inserts a fixture process into a snapshot with cumulative disk counters. */
    private ProcessSample insert (ProcessSnapshot snapshot, int pid, int parent,
                                  uint64 start, uint64 ticks, int64 bytes) {
        var sample = ProcfsReader.parse_stat (pid, stat_fixture (pid, parent, start, ticks), 1000);
        assert (sample != null);
        sample.read_bytes = bytes;
        sample.write_bytes = bytes;
        snapshot.samples.insert (pid, sample);
        return sample;
    }

    /** Checks normalized CPU, elapsed-time disk rate, PID reuse and counter regression. */
    private void test_rates () {
        var before = new ProcessSnapshot (1000000);
        before.host_ticks = 1000;
        before.idle_ticks = 500;
        insert (before, 42, 1, 100, 10, 100);
        insert (before, 43, 1, 100, 10, 100);
        insert (before, 44, 1, 100, 10, 100);
        var after = new ProcessSnapshot (3000000);
        after.host_ticks = 1200;
        after.idle_ticks = 650;
        var same = insert (after, 42, 1, 100, 30, 300);
        var reused = insert (after, 43, 1, 101, 40, 500);
        var reset = insert (after, 44, 1, 100, 1, 0);
        after.calculate_rates (before);
        assert (after.cpu_percent == 25.0);
        assert (same.cpu_percent == 10.0);
        assert (same.disk_rate == 200.0);
        assert (reused.cpu_percent < 0 && reused.disk_rate < 0);
        assert (reset.cpu_percent < 0 && reset.disk_rate < 0);
    }

    /** Checks group totals, tree structure, filters and child-first action ordering. */
    private void test_tree_and_groups () {
        var snapshot = new ProcessSnapshot (1000000);
        var root = insert (snapshot, 42, 1, 100, 10, 100);
        var child = insert (snapshot, 43, 42, 101, 10, 100);
        var unrelated = insert (snapshot, 44, 42, 99, 10, 100);
        root.app_id = "example.desktop";
        child.app_id = "example.desktop";
        root.app_name = "Example";
        child.app_name = "Example";
        root.cpu_percent = 5.0;
        child.cpu_percent = 10.0;
        assert (snapshot.parent_of (child) == root);
        assert (snapshot.parent_of (unrelated) == null);
        var keys = new HashTable<string, bool> (str_hash, str_equal);
        keys.insert (root.key (), true);
        var model = new ProcessViewModel (snapshot, "", 0, 0, false, keys);
        var groups = model.build (ProcessViewModel.APPLICATIONS);
        assert (groups.get_n_items () == 2);
        var category = (ProcessRow) groups.get_item (0);
        var application = (ProcessRow) category.children.get_item (0);
        assert (application.application_group && application.children.get_n_items () == 2);
        assert (application.cpu == 15.0);
        var tree = model.build (ProcessViewModel.TREE);
        assert (tree.get_n_items () == 2);
        var actions = new ProcessActions ();
        var targets = actions.targets (snapshot, keys, true);
        assert (targets.length == 2 && targets[0].pid == 43 && targets[1].pid == 42);
        var selected = new ProcessViewModel (snapshot, "", 3, 0, false, keys);
        assert (selected.build (ProcessViewModel.FLAT).get_n_items () == 1);
        var searched = new ProcessViewModel (snapshot, "example.desktop", 0, 0, false, keys);
        assert (searched.build (ProcessViewModel.FLAT).get_n_items () == 2);
    }

    /** Verifies real procfs scanning in the current namespace without modifying processes. */
    private void test_live_scan () {
        var reader = new ProcfsReader ();
        try {
            var snapshot = reader.scan (new Cancellable ());
            assert (snapshot.samples.size () > 0);
            var cancellable = new Cancellable ();
            cancellable.cancel ();
            try {
                reader.scan (cancellable);
                Test.fail ();
            } catch (IOError.CANCELLED error) {
                assert (error.message.length > 0);
            }
        } catch (Error error) {
            Test.message ("Scan failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Checks package counter deltas, GPU deduplication and scope invocation changes. */
    private void test_shared_accounting () {
        var old = new HashTable<string, PackageEnergy> (str_hash, str_equal);
        var current = new HashTable<string, PackageEnergy> (str_hash, str_equal);
        old.insert ("package", new PackageEnergy (1000000, 100000000));
        current.insert ("package", new PackageEnergy (5000000, 100000000));
        assert (PackageEnergy.watts (current, old, 2) == 2.0);
        assert (PackageEnergy.watts (old, current, 2) < 0);
        var first = new GraphicsUsage ();
        var second = new GraphicsUsage ();
        first.add ("device/driver/1/render", 20.0);
        second.add ("device/driver/1/render", 20.0);
        second.add ("device/driver/2/render", 30.0);
        first.merge (second);
        assert (first.peak () == 50.0);
        var previous_scope = new ScopeNetwork ("/app", "old", 100, 200);
        var next_scope = new ScopeNetwork ("/app", "old", 200, 300);
        next_scope.calculate (previous_scope, 2.0);
        var usage = new NetworkUsage ();
        usage.add (next_scope);
        usage.add (next_scope);
        assert (usage.rate == 100.0);
        var replacement = new ScopeNetwork ("/app", "new", 200, 300);
        replacement.calculate (previous_scope, 2.0);
        assert (replacement.rate < 0);
    }

    /** Registers focused parser, accounting, grouping and real-procfs checks. */
    public int main (string[] args) {
        Test.init (ref args);
        Test.add_func ("/process/sampling/stat-parser", test_stat_parser);
        Test.add_func ("/process/sampling/rates", test_rates);
        Test.add_func ("/process/sampling/shared-accounting", test_shared_accounting);
        Test.add_func ("/process/model/tree-and-groups", test_tree_and_groups);
        Test.add_func ("/process/sampling/live-and-canceled", test_live_scan);
        return Test.run ();
    }
}
