namespace Processes.Tests {
    /** Finds a fixture row by stable desktop filename, without relying on enumeration order. */
    private StartupRecord find_entry (StartupSnapshot inventory, string id) {
        for (uint index = 0; index < inventory.records.get_n_items (); index++) {
            var row = (StartupRecord) inventory.records.get_item (index);
            if (row.id == id) {
                return row;
            }
        }
        assert_not_reached ();
    }

    /** Deletes only the isolated fixture tree, including any symlinks without following them. */
    private void cleanup_startup_fixture (File file) throws Error {
        if (file.query_file_type (FileQueryInfoFlags.NOFOLLOW_SYMLINKS) == FileType.DIRECTORY) {
            var entries = file.enumerate_children ("standard::name",
                FileQueryInfoFlags.NOFOLLOW_SYMLINKS);
            FileInfo? info;
            while ((info = entries.next_file ()) != null) {
                cleanup_startup_fixture (file.get_child (info.get_name ()));
            }
            entries.close ();
        }
        file.delete ();
    }

    /** Verifies precedence, restricted writes, fallback restoration and stale edits in a temp tree. */
    private void test_autostart_store () {
        string? root = null;
        try {
            root = DirUtils.make_tmp ("process-startup-XXXXXX");
            var user = Path.build_filename (root, "user");
            var system = Path.build_filename (root, "system");
            var lower = Path.build_filename (root, "lower");
            assert (DirUtils.create (system, 0700) == 0);
            assert (DirUtils.create (lower, 0700) == 0);
            var path = Path.build_filename (system, "example.desktop");
            var original = "[Desktop Entry]\nType=Application\nName=Example\nExec=/usr/bin/true\n" +
                "OnlyShowIn=GNOME;\nX-Custom=preserve\n";
            FileUtils.set_contents (path, original);
            FileUtils.set_contents (Path.build_filename (lower, "example.desktop"),
                "[Desktop Entry]\nHidden=true\n");
            FileUtils.set_contents (Path.build_filename (system, "other.desktop"),
                "[Desktop Entry]\nType=Application\nName=Other\nExec=/usr/bin/true\n" +
                "NotShowIn=GNOME;\n");
            FileUtils.set_contents (Path.build_filename (system, "missing.desktop"),
                "[Desktop Entry]\nType=Application\nName=Missing\nExec=/usr/bin/true\n" +
                "TryExec=/nonexistent-processes-fixture\n");
            var request = new Cancellable ();
            var store = new AutostartStore (user, new string[] { system, lower }, "GNOME:Majoris");
            var inventory = store.collect (request);
            assert (inventory.records.get_n_items () == 3);
            var entry = find_entry (inventory, "example.desktop");
            assert (entry.status == "Enabled" && !entry.user_local && entry.has_fallback);
            assert (find_entry (inventory, "other.desktop").status == "Other desktop");
            assert (find_entry (inventory, "missing.desktop").status == "Executable unavailable");
            store.set_enabled (entry, false, request);
            var disabled = find_entry (store.collect (request), entry.id);
            assert (disabled.disabled && disabled.user_local && disabled.has_fallback);
            assert (disabled.contents.contains ("X-Custom=preserve"));
            string current;
            FileUtils.get_contents (path, out current);
            assert (current == original);
            try {
                store.set_enabled (entry, true, request);
                assert_not_reached ();
            } catch (IOError.BUSY error) {
                // The system row is stale after the user override is created.
            }
            store.set_enabled (disabled, true, request);
            var enabled = find_entry (store.collect (request), entry.id);
            store.save (enabled, "Edited", "/usr/bin/true --fixture", request);
            var edited = find_entry (store.collect (request), entry.id);
            assert (edited.name == "Edited" && edited.command == "/usr/bin/true --fixture");
            store.remove (edited, request);
            assert (!find_entry (store.collect (request), entry.id).user_local);
            store.save (null, "Created", "/usr/bin/true", request);
            inventory = store.collect (request);
            assert (inventory.records.get_n_items () == 4);
            var created = false;
            for (uint index = 0; index < inventory.records.get_n_items (); index++) {
                var row = (StartupRecord) inventory.records.get_item (index);
                if (row.name == "Created") {
                    assert (row.user_local && row.valid && row.id.has_prefix ("processes-"));
                    store.remove (row, request);
                    created = true;
                    break;
                }
            }
            assert (created);
            assert (store.collect (request).records.get_n_items () == 3);
            try {
                store.remove (find_entry (store.collect (request), entry.id), request);
                assert_not_reached ();
            } catch (IOError.PERMISSION_DENIED error) {
                // System-wide files may not be deleted by this store.
            }
            var link = File.new_for_path (Path.build_filename (user, "symlink.desktop"));
            link.make_symbolic_link (path);
            var linked = find_entry (store.collect (request), "symlink.desktop");
            try {
                store.set_enabled (linked, false, request);
                assert_not_reached ();
            } catch (IOError.PERMISSION_DENIED error) {
                // Replacing a user symlink is rejected instead of changing its target.
            }
            request.cancel ();
            try {
                store.collect (request);
                assert_not_reached ();
            } catch (IOError.CANCELLED error) {
                // A canceled scan must not return a partial inventory.
            }
        } catch (Error error) {
            Test.message ("Startup fixture failed: %s", error.message);
            Test.fail ();
        } finally {
            if (root != null) {
                try {
                    cleanup_startup_fixture (File.new_for_path (root));
                } catch (Error error) {
                    Test.message ("Fixture cleanup failed: %s", error.message);
                    Test.fail ();
                }
            }
        }
    }

    /** Checks hidden masks, malformed restrictions, desktop matching and executable resolution. */
    private void test_desktop_eligibility () {
        try {
            var store = new AutostartStore ("/unused", new string[] {}, "GNOME:Majoris");
            var row = new StartupRecord ("fixture.desktop");
            row.contents = "[Desktop Entry]\nHidden=true\n";
            store.decode (row);
            assert (row.valid && row.disabled && row.status == "Disabled");
            row = new StartupRecord ("fixture.desktop");
            row.contents = "[Desktop Entry]\nType=Application\nName=Fixture\nExec=/usr/bin/true\n" +
                "OnlyShowIn=Majoris;\nNotShowIn=GNOME;\n";
            store.decode (row);
            assert (!row.valid);
            assert (AutostartStore.executable ("/usr/bin/true --test") == "/usr/bin/true");
            assert (AutostartStore.executable ("./true") == null);
            assert (AutostartStore.executable ("/usr/bin") == null);
        } catch (Error error) {
            Test.message ("Desktop eligibility fixture failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Validates measurement provenance, missing values, timestamp races and thresholds. */
    private void test_startup_measurement () {
        try {
            var before = Variant.parse (new VariantType ("a{sv}"),
                "{'InactiveExitTimestampMonotonic': <uint64 1000000>, " +
                "'ActiveEnterTimestampMonotonic': <uint64 1750000>, " +
                "'WantedBy': <['default.target']>}");
            var after = Variant.parse (new VariantType ("a{sv}"),
                "{'InactiveExitTimestampMonotonic': <uint64 1000000>, " +
                "'ActiveEnterTimestampMonotonic': <uint64 1750000>, " +
                "'CPUUsageNSec': <uint64 0>, 'IOReadBytes': <uint64 4096>, " +
                "'IOWriteBytes': <uint64 512>, 'TasksCurrent': <uint64 0>, " +
                "'ActiveState': <'active'>, 'SubState': <'exited'>}");
            assert (SystemdClient.is_startup_dependency (before));
            var row = new StartupRecord ("fixture.service");
            SystemdClient.apply_startup_measurement (row, before, after, true, 900000);
            assert (row.activation_us == 750000 && row.impact () == "Low (observed cost)");
            assert (row.cpu_ns == 0 && row.io_bytes == 4608);
            assert (row.measurement.contains ("graphical login"));
            row = new StartupRecord ("fixture.service");
            SystemdClient.apply_startup_measurement (row, before, after, false);
            assert (row.activation_us == 750000 && row.cpu_ns == uint64.MAX);
            assert (row.io_bytes == uint64.MAX);
            row = new StartupRecord ("fixture.service");
            SystemdClient.apply_startup_measurement (row, before, after, false, 900000, 2000000);
            assert (row.cpu_ns == 0 && row.io_bytes == 4608);
            assert (row.measurement.contains ("observed during the login window"));
            row = new StartupRecord ("fixture.service");
            SystemdClient.apply_startup_measurement (row, before, after, false, 900000, 130000000);
            assert (row.cpu_ns == uint64.MAX && row.io_bytes == uint64.MAX);
            var reset = Variant.parse (new VariantType ("a{sv}"),
                "{'InactiveExitTimestampMonotonic': <uint64 2000000>, " +
                "'ActiveEnterTimestampMonotonic': <uint64 2500000>}");
            row = new StartupRecord ("fixture.service");
            SystemdClient.apply_startup_measurement (row, before, reset, true);
            assert (row.impact () == "Not measured");
            assert (!SystemdClient.is_startup_dependency (reset));
            row.activation_us = 499999;
            assert (row.impact () == "Low (latency)");
            row.activation_us = 2000000;
            assert (row.impact () == "High (latency)");
        } catch (Error error) {
            Test.message ("Startup measurement fixture failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Registers isolated tests; no real autostart files or services are mutated. */
    public int main (string[] args) {
        Test.init (ref args);
        Test.add_func ("/startup/xdg/precedence-and-writes", test_autostart_store);
        Test.add_func ("/startup/xdg/eligibility", test_desktop_eligibility);
        Test.add_func ("/startup/systemd/activation-accounting", test_startup_measurement);
        return Test.run ();
    }
}
