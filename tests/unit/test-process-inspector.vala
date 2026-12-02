namespace Processes.Tests {
    /** Creates a minimal stat record with a controlled lifetime and thread counters. */
    private string inspector_stat (uint64 start) {
        string[] fields = new string[39];
        for (int index = 0; index < fields.length; index++) {
            fields[index] = "0";
        }
        fields[0] = "S";
        fields[1] = "1";
        fields[11] = "50";
        fields[12] = "20";
        fields[17] = "1";
        fields[19] = start.to_string ();
        fields[20] = "8192";
        fields[21] = "2";
        return "42 (fixture) " + string.joinv (" ", fields);
    }

    /** Recursively removes only the isolated test fixture, without following links. */
    private void remove_fixture (File file) throws Error {
        if (file.query_file_type (FileQueryInfoFlags.NOFOLLOW_SYMLINKS) == FileType.DIRECTORY) {
            var entries = file.enumerate_children ("standard::name",
                FileQueryInfoFlags.NOFOLLOW_SYMLINKS);
            FileInfo? info;
            while ((info = entries.next_file ()) != null) {
                remove_fixture (file.get_child (info.get_name ()));
            }
        }
        file.delete ();
    }

    /** Tests lifetime validation, lazy environment reads, descriptors, sockets and cancellation. */
    private void test_inspector () {
        string? root = null;
        try {
            root = DirUtils.make_tmp ("process-inspector-XXXXXX");
            var path = Path.build_filename (root, "42");
            assert (DirUtils.create (path, 0700) == 0);
            assert (DirUtils.create (Path.build_filename (path, "fd"), 0700) == 0);
            assert (DirUtils.create (Path.build_filename (path, "net"), 0700) == 0);
            assert (DirUtils.create_with_parents (Path.build_filename (path, "task", "42"),
                0700) == 0);
            FileUtils.set_contents (Path.build_filename (path, "stat"), inspector_stat (123));
            FileUtils.set_contents (Path.build_filename (path, "status"),
                "Name:\tfixture\nUid:\t1000\nVmRSS:\t8 kB\nThreads:\t1\n");
            FileUtils.set_contents (Path.build_filename (path, "environ"), "SECRET=fixture-only");
            FileUtils.set_contents (Path.build_filename (path, "maps"),
                "1000-2000 rw-p 00000000 00:00 0 [heap]\n");
            FileUtils.set_contents (Path.build_filename (path, "limits"), "Max open files 64 64");
            FileUtils.set_contents (Path.build_filename (path, "task", "42", "stat"),
                inspector_stat (123));
            File.new_for_path (Path.build_filename (path, "fd", "3")).make_symbolic_link (
                "socket:[1234]");
            File.new_for_path (Path.build_filename (path, "fd", "4")).make_symbolic_link (
                "/tmp/fixture.txt");
            FileUtils.set_contents (Path.build_filename (path, "net", "tcp"),
                "0: 0100007F:1234 00000000:0000 0A 0:0 0:0 0 1000 0 1234\n" +
                "1: 0200007F:4321 00000000:0000 0A 0:0 0:0 0 1000 0 9999\n");
            var inspector = new ProcessInspector (root);
            var identity = new ProcessIdentity (42, 123);
            var request = new Cancellable ();
            var general = inspector.inspect (identity, 0, request);
            assert (general.contains ("fixture") && !general.contains ("SECRET="));
            assert (inspector.inspect (identity, 7, request).contains ("SECRET=fixture-only"));
            assert (inspector.inspect (identity, 2, request).contains ("fixture"));
            assert (inspector.inspect (identity, 3, request).contains ("/tmp/fixture.txt"));
            assert (inspector.inspect (identity, 4, request).contains ("[heap]"));
            assert (inspector.inspect (identity, 8, request).contains ("Max open files"));
            var network = inspector.inspect (identity, 5, request);
            assert (network.contains ("127.0.0.1:4660") && !network.contains ("127.0.0.2:17185"));
            request.cancel ();
            try {
                inspector.inspect (identity, 0, request);
                assert_not_reached ();
            } catch (IOError.CANCELLED error) {
                // The request must not disclose any records when canceled.
            }
            FileUtils.set_contents (Path.build_filename (path, "stat"), inspector_stat (124));
            try {
                inspector.inspect (identity, 7, new Cancellable ());
                assert_not_reached ();
            } catch (IOError.NOT_FOUND error) {
                // A recycled PID must not expose the replacement's environment.
            }
        } catch (Error error) {
            Test.message ("Inspection fixture failed: %s", error.message);
            Test.fail ();
        } finally {
            if (root != null) {
                try {
                    remove_fixture (File.new_for_path (root));
                } catch (Error error) {
                    Test.message ("Fixture cleanup failed: %s", error.message);
                    Test.fail ();
                }
            }
        }
    }

    /** Exercises structured records, private region accounting and thread lifetime deltas. */
    private void test_structured () {
        var fields = new InspectionTable (0, "Name: example\nRaw command line\n");
        assert (fields.rows.get_n_items () == 2);
        assert (((InspectionRecord) fields.rows.get_item (0)).cell (1) == "example");
        assert (((InspectionRecord) fields.rows.get_item (1)).cell (1) == "Raw command line");
        assert (!InspectionTable.supports (7));
        var maps = new InspectionTable (4, "1000-2000 rw-p 00000000 00:00 0 [heap]\n" +
            "1000-2000 rw-p 00000000 00:00 0 [heap]\nRss: 8 kB\nPss: 4 kB\n");
        assert (maps.rows.get_n_items () == 1);
        var region = (InspectionRecord) maps.rows.get_item (0);
        assert (region.cell (5) == "[heap]" && region.cell (6) == "8");
        assert (region.cell (8) == "—");
        var limits = new InspectionTable (8, "Max open files 64 128 files\n");
        var limit = (InspectionRecord) limits.rows.get_item (0);
        assert (limit.cell (0) == "Max open files" && limit.cell (1) == "64");
        var before = new InspectionTable (2, "header\n42\tS\t10\t0\t1\t—\tworker\t12\n");
        var after = new InspectionTable (2, "header\n42\tS\t20\t0\t1\t—\tworker\t12\tReal-time FIFO\t2\n" +
            "43\tS\t30\t0\t1\t—\tnew\t13\n");
        after.apply_thread_rates (before, 1.0);
        assert (((InspectionRecord) after.rows.get_item (0)).cell (8) != "—");
        assert (((InspectionRecord) after.rows.get_item (0)).cell (9) == "Real-time FIFO");
        assert (((InspectionRecord) after.rows.get_item (0)).cell (10) == "2");
        assert (((InspectionRecord) after.rows.get_item (1)).cell (8) == "—");
        assert (!PackageCatalog.valid_path ("/usr/bin/*"));
        assert (PackageCatalog.valid_path ("/usr/bin/example"));
    }

    /** Registers the focused inspection fixture without initializing GTK. */
    public int main (string[] args) {
        Test.init (ref args);
        Test.add_func ("/details/inspection/lifetime-and-sections", test_inspector);
        Test.add_func ("/details/inspection/structured-records", test_structured);
        return Test.run ();
    }
}
