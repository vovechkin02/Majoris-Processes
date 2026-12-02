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
        assert (sample.scheduling_policy_text () == "Idle");
        sample.policy = 1;
        assert (sample.scheduling_policy_text () == "Real-time FIFO");
        sample.policy = 2;
        assert (sample.scheduling_policy_text () == "Real-time round-robin");
        sample.policy = -1;
        assert (sample.scheduling_policy_text () == "Unavailable");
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
        root.cgroup = "/system.slice/example.service";
        child.cgroup = "/system.slice/example.service/worker";
        unrelated.cgroup = "/user.slice/example.service";
        assert (model.build (ProcessViewModel.CGROUPS).get_n_items () == 3);
        assert (model.build (ProcessViewModel.SERVICES).get_n_items () == 2);
        var workload = new ProcessViewModel (snapshot, "cgroup:/system.slice/example.service",
            0, 0, false, keys);
        assert (workload.build (ProcessViewModel.FLAT).get_n_items () == 2);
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

    /** Checks new sort keys, UID and state filters, and missing values in both directions. */
    private void test_extended_view () {
        var snapshot = new ProcessSnapshot (1000000);
        var first = insert (snapshot, 42, 1, 100, 10, 100);
        var second = insert (snapshot, 43, 1, 101, 10, 100);
        var third = insert (snapshot, 44, 1, 102, 10, 100);
        first.payload_rate = 10;
        second.payload_rate = 100;
        third.state = "Z";
        third.kernel_thread = true;
        first.nice_value = -10;
        second.nice_value = 5;
        var keys = new HashTable<string, bool> (str_hash, str_equal);
        assert (ProcessViewModel.sort_names (true).length == 43);
        assert (ProcessViewModel.sort_names (false).length == 17);
        assert (ProcessViewModel.sort_key (8, false) == 17);
        foreach (var descending in new bool[] { false, true }) {
            var model = new ProcessViewModel (snapshot, "uid:1000", 0, 17, descending, keys);
            var rows = model.build (ProcessViewModel.FLAT);
            assert (((ProcessRow) rows.get_item (0)).sample == (descending ? second : first));
            assert (((ProcessRow) rows.get_item (2)).sample == third);
        }
        var zombies = new ProcessViewModel (snapshot, "", 8, 0, false, keys);
        assert (zombies.build (ProcessViewModel.FLAT).get_n_items () == 1);
        var kernel = new ProcessViewModel (snapshot, "", 9, 0, false, keys);
        assert (kernel.build (ProcessViewModel.FLAT).get_n_items () == 1);
        var other = new ProcessViewModel (snapshot, "uid:42", 0, 0, false, keys);
        assert (other.build (ProcessViewModel.FLAT).get_n_items () == 0);
    }

    /** Retains exact lifetimes on reorder, updates metrics, and replaces recycled PIDs. */
    private void test_flat_reconciliation () {
        var before = new ProcessSnapshot (1000000);
        var after = new ProcessSnapshot (2000000);
        var first = insert (before, 42, 1, 100, 10, 100);
        var second = insert (before, 43, 1, 101, 10, 100);
        var updated = insert (after, 42, 1, 100, 20, 200);
        var recycled = insert (after, 43, 1, 102, 20, 200);
        updated.cpu_percent = 10;
        var current = new ListStore (typeof (ProcessRow));
        var next = new ListStore (typeof (ProcessRow));
        var retained = new ProcessRow.process (first);
        var retired = new ProcessRow.process (second);
        current.append (retained);
        current.append (retired);
        next.append (new ProcessRow.process (recycled));
        next.append (new ProcessRow.process (updated));
        uint changes = 0;
        uint refreshes = 0;
        current.items_changed.connect ((position, removed, added) => {
            changes++;
        });
        retained.refreshed.connect (() => {
            refreshes++;
        });
        ProcessViewModel.reconcile_flat (current, next);
        assert (current.get_item (1) == retained && retained.sample == updated);
        assert (retained.cpu == 10 && current.get_item (0) != retired);
        assert (changes == 1 && refreshes == 1);
        ProcessViewModel.reconcile_flat (current, next);
        assert (changes == 1 && refreshes == 2);
        ProcessViewModel.reconcile_flat (current, new ListStore (typeof (ProcessRow)));
        assert (current.get_n_items () == 0 && changes == 2);
    }

    /** Retains grouped child models and replaces rows when expandability changes. */
    private void test_grouped_reconciliation () {
        var before = new ProcessSnapshot (1000000);
        var first = insert (before, 42, 1, 100, 10, 100);
        first.cpu_percent = 4;
        var current = new ListStore (typeof (ProcessRow));
        var group = new ProcessRow.group ("category:test", "Test");
        var child = new ProcessRow.process (first);
        group.add (child);
        current.append (group);
        var after = new ProcessSnapshot (2000000);
        var second = insert (after, 42, 1, 100, 20, 200);
        second.cpu_percent = 12;
        var next = new ListStore (typeof (ProcessRow));
        var replacement = new ProcessRow.group ("category:test", "Test");
        replacement.add (new ProcessRow.process (second));
        next.append (replacement);
        ProcessViewModel.reconcile_tree (current, next);
        assert (current.get_item (0) == group);
        assert (group.children.get_item (0) == child);
        assert (child.sample == second && group.cpu == 12);
        var empty = new ListStore (typeof (ProcessRow));
        var leaf = new ProcessRow.group ("category:test", "Test");
        empty.append (leaf);
        ProcessViewModel.reconcile_tree (current, empty);
        assert (current.get_item (0) == leaf);
    }

    /** Resolves a deep same-owner chain without recursion or cross-UID attribution. */
    private void test_application_ancestry () {
        var snapshot = new ProcessSnapshot (1000000);
        var parent = insert (snapshot, 1, 0, 1, 1, 0);
        parent.app_id = "fixture.desktop";
        parent.app_name = "Fixture";
        for (int pid = 2; pid <= 10000; pid++) {
            insert (snapshot, pid, pid - 1, (uint64) pid, 1, 0);
        }
        var different = ProcfsReader.parse_stat (10001,
            stat_fixture (10001, 10000, 10001, 1), 1001);
        assert (different != null);
        snapshot.samples.insert (10001, different);
        var catalog = new ApplicationCatalog ();
        catalog.classify (snapshot);
        assert (snapshot.samples.lookup (10000).app_id == "fixture.desktop");
        assert (different.app_id == "");
    }

    /** Registers focused parser, accounting, grouping and real-procfs checks. */
    public int main (string[] args) {
        Test.init (ref args);
        Test.add_func ("/process/sampling/stat-parser", test_stat_parser);
        Test.add_func ("/process/sampling/rates", test_rates);
        Test.add_func ("/process/sampling/shared-accounting", test_shared_accounting);
        Test.add_func ("/process/model/tree-and-groups", test_tree_and_groups);
        Test.add_func ("/process/model/extended-view", test_extended_view);
        Test.add_func ("/process/model/flat-reconciliation", test_flat_reconciliation);
        Test.add_func ("/process/model/application-ancestry", test_application_ancestry);
        Test.add_func ("/process/model/grouped-reconciliation", test_grouped_reconciliation);
        Test.add_func ("/process/sampling/live-and-canceled", test_live_scan);
        return Test.run ();
    }
}
