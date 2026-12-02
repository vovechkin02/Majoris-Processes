namespace Processes.Tests {
    /** Instantiates the actual template and verifies navigation and persisted defaults. */
    private void test_navigation () {
        var app = new Application ();
        Idle.add (() => {
            verify_navigation (app);
            app.quit ();
            return Source.REMOVE;
        });
        assert (app.run ({ "test-main-window" }) == 0);
    }

    /** Exercises the registered application before its normal D-Bus shutdown. */
    private void verify_navigation (Application app) {
        var settings = new Settings ("com.majoris.processes");
        settings.reset ("default-page");
        settings.reset ("window-width");
        settings.reset ("window-height");
        settings.reset ("window-maximized");
        app.activate ();
        var window = (MainWindow) app.get_active_window ();
        assert (window != null);
        app.activate ();
        assert (app.get_active_window () == window);
        assert (app.get_windows ().length () == 1);
        assert (window.get_current_page () == "processes");
        string[] pages = { "processes", "performance", "app-history", "startup-apps",
            "users", "details", "services", "file-systems", "workloads",
                    "advanced-system", "settings" };
        foreach (var page in pages) {
            assert (window.navigate_to (page));
            assert (window.get_current_page () == page);
        }

        assert (!window.navigate_to ("missing"));
        assert (window.get_current_page () == "settings");
        assert (!window.set_default_page ("missing"));
        assert (window.set_default_page ("details"));
        assert (settings.get_string ("default-page") == "details");
        // Explicit normal-window request; no assertions about compositor geometry.
        window.set_default_size (800, 600);
        window.close ();
        assert (settings.get_int ("window-width") == 800);
        assert (settings.get_int ("window-height") == 600);

        // GTK may enlarge a presented window to fit its current page.
        var unopened = new MainWindow (app, settings);
        int width;
        int height;
        unopened.get_default_size (out width, out height);
        assert (width == 800 && height == 600);
        unopened.destroy ();

        app.activate ();
        var restored = (MainWindow) app.get_active_window ();
        assert (restored != null);
        assert (restored != window);
        assert (restored.get_current_page () == "details");
        restored.destroy ();
    }

    /** Finds a column view in the real template without exposing test-only production APIs. */
    private Gtk.ColumnView? find_table (Gtk.Widget widget) {
        if (widget is Gtk.ColumnView && widget.get_mapped ()) {
            return (Gtk.ColumnView) widget;
        }
        unowned Gtk.Widget? child = widget.get_first_child ();
        while (child != null) {
            var table = find_table (child);
            if (table != null) {
                return table;
            }
            child = child.get_next_sibling ();
        }
        return null;
    }

    /** Waits for a live process scan in an actual mapped GTK window. */
    private void test_live_page () {
        var app = new Adw.Application ("com.majoris.processes.Test",
            GLib.ApplicationFlags.NON_UNIQUE);
        try {
            app.register (null);
        } catch (Error error) {
            Test.message ("Application registration failed: %s", error.message);
            Test.fail ();
            return;
        }
        var settings = new Settings ("com.majoris.processes");
        settings.set_string ("default-page", "processes");
        var window = new MainWindow (app, settings);
        window.set_default_size (960, 640);
        window.present ();
        var table = find_table (window);
        assert (table != null);
        int64 deadline = get_monotonic_time () + 10000000;
        var context = MainContext.default ();
        while (get_monotonic_time () < deadline) {
            // Bound the drain to one dispatch per iteration to avoid a busy context.
            context.iteration (false);
            if (table.model != null && table.model.get_n_items () > 0) {
                break;
            }
            Thread.usleep (10000);
        }
        assert (table.model != null && table.model.get_n_items () > 0);
        assert (table.columns.get_n_items () == 17);
        assert (window.navigate_to ("details"));
        // Stack transitions can briefly map both pages; wait for the advanced table.
        deadline = get_monotonic_time () + 10000000;
        bool advanced_ready = false;
        while (get_monotonic_time () < deadline) {
            context.iteration (false);
            var advanced = find_table (window);
            if (advanced != null && advanced.columns.get_n_items () == 43 &&
                advanced.model != null && advanced.model.get_n_items () > 0) {
                advanced_ready = true;
                break;
            }
            Thread.usleep (10000);
        }
        assert (advanced_ready);
        window.destroy ();
    }

    /** Locates the performance resource selector inside its real page template. */
    private Gtk.DropDown? find_performance_selector (Gtk.Widget widget, bool in_page = false) {
        bool inside = in_page || widget is PerformancePage;
        if (inside && widget is Gtk.DropDown) {
            return (Gtk.DropDown) widget;
        }
        unowned Gtk.Widget? child = widget.get_first_child ();
        while (child != null) {
            var selector = find_performance_selector (child, inside);
            if (selector != null) {
                return selector;
            }
            child = child.get_next_sibling ();
        }
        return null;
    }

    /** Checks that the mapped performance page populates live resource choices. */
    private void test_performance_page () {
        var app = new Adw.Application ("com.majoris.processes.PerformanceTest",
            GLib.ApplicationFlags.NON_UNIQUE);
        try {
            app.register (null);
        } catch (Error error) {
            Test.message ("Application registration failed: %s", error.message);
            Test.fail ();
            return;
        }
        var settings = new Settings ("com.majoris.processes");
        settings.set_string ("default-page", "performance");
        var window = new MainWindow (app, settings);
        window.set_default_size (960, 640);
        window.present ();
        var selector = find_performance_selector (window);
        assert (selector != null);
        int64 deadline = get_monotonic_time () + 10000000;
        var context = MainContext.default ();
        while (get_monotonic_time () < deadline) {
            context.iteration (false);
            if (selector.model != null && selector.model.get_n_items () >= 5) {
                break;
            }
            Thread.usleep (10000);
        }
        assert (selector.model != null && selector.model.get_n_items () >= 5);
        bool memory_found = false;
        for (uint index = 0; index < selector.model.get_n_items (); index++) {
            var item = (Gtk.StringObject) selector.model.get_item (index);
            if (item.get_string () == "Memory") {
                selector.selected = index;
                memory_found = true;
                break;
            }
        }
        assert (memory_found);
        assert (window.navigate_to ("settings"));
        assert (window.navigate_to ("performance"));
        window.destroy ();
    }

    /** Confirms the Services template opens even without a reachable systemd manager. */
    private void test_services_page () {
        var app = new Adw.Application ("com.majoris.processes.ServiceTest",
            GLib.ApplicationFlags.NON_UNIQUE);
        try {
            app.register (null);
        } catch (Error error) {
            Test.message ("Application registration failed: %s", error.message);
            Test.fail ();
            return;
        }
        var settings = new Settings ("com.majoris.processes");
        settings.set_string ("default-page", "services");
        var window = new MainWindow (app, settings);
        window.set_default_size (960, 640);
        window.present ();
        var table = find_table (window);
        assert (table != null && table.columns.get_n_items () == 9);
        assert (table.model != null);
        assert (window.navigate_to ("settings"));
        assert (window.navigate_to ("services"));
        window.destroy ();
    }

    /** Confirms the Users template opens even without a reachable login manager. */
    private void test_users_page () {
        var app = new Adw.Application ("com.majoris.processes.UserTest",
            GLib.ApplicationFlags.NON_UNIQUE);
        try {
            app.register (null);
        } catch (Error error) {
            Test.message ("Application registration failed: %s", error.message);
            Test.fail ();
            return;
        }
        var settings = new Settings ("com.majoris.processes");
        settings.set_string ("default-page", "users");
        var window = new MainWindow (app, settings);
        window.set_default_size (960, 640);
        window.present ();
        var table = find_table (window);
        assert (table != null && table.columns.get_n_items () == 10);
        assert (table.model != null);
        assert (window.navigate_to ("settings"));
        assert (window.navigate_to ("users"));
        window.destroy ();
    }

    /** Confirms the Startup Apps template and navigation without mutating startup files. */
    private void test_startup_page () {
        var app = new Adw.Application ("com.majoris.processes.StartupTest",
            GLib.ApplicationFlags.NON_UNIQUE);
        try {
            app.register (null);
        } catch (Error error) {
            Test.message ("Application registration failed: %s", error.message);
            Test.fail ();
            return;
        }
        var settings = new Settings ("com.majoris.processes");
        settings.set_string ("default-page", "startup-apps");
        var window = new MainWindow (app, settings);
        window.set_default_size (960, 640);
        window.present ();
        var table = find_table (window);
        assert (table != null && table.columns.get_n_items () == 9);
        assert (table.model != null);
        assert (window.navigate_to ("settings"));
        assert (window.navigate_to ("startup-apps"));
        window.destroy ();
    }

    /** Confirms the history template is usable without enabling the collector. */
    private void test_history_page () {
        var app = new Adw.Application ("com.majoris.processes.HistoryTest",
            GLib.ApplicationFlags.NON_UNIQUE);
        try {
            app.register (null);
        } catch (Error error) {
            Test.message ("Application registration failed: %s", error.message);
            Test.fail ();
            return;
        }
        var settings = new Settings ("com.majoris.processes");
        settings.set_string ("default-page", "app-history");
        var window = new MainWindow (app, settings);
        window.set_default_size (960, 640);
        window.present ();
        var table = find_table (window);
        assert (table != null && table.columns.get_n_items () == 15);
        assert (table.model != null);
        assert (window.navigate_to ("settings"));
        assert (window.navigate_to ("app-history"));
        window.destroy ();
    }

    /** Exercises compact activation and independently closing the secondary window. */
    private void test_compact_window () {
        var app = new Application ();
        app.flags |= GLib.ApplicationFlags.NON_UNIQUE;
        try {
            app.register (null);
        } catch (Error error) {
            Test.message ("Application registration failed: %s", error.message);
            Test.fail ();
            return;
        }
        var settings = new Settings ("com.majoris.processes");
        settings.set_boolean ("background-monitoring", false);
        app.activate ();
        var window = app.get_active_window () as MainWindow;
        assert (window != null);
        app.activate_action ("compact", null);
        app.activate_action ("compact", null);
        assert (app.get_windows ().length () == 2);
        Gtk.Window? compact = null;
        foreach (var candidate in app.get_windows ()) {
            if (candidate is CompactWindow) {
                compact = candidate;
            }
        }
        assert (compact != null);
        app.activate_action ("performance", null);
        assert (window.get_current_page () == "performance");
        assert (window.navigate_to ("file-systems"));
        assert (find_table (window) != null);
        compact.destroy ();
        window.destroy ();
    }

    /** Tests actual column layout restoration, malformed settings, and shared-axis pairing. */
    private void test_dashboard_preferences () {
        var settings = new Settings ("com.majoris.processes");
        settings.reset ("process-columns");
        settings.reset ("details-columns");
        var view = new Gtk.ColumnView (null);
        var menu = new Gtk.MenuButton ();
        var table = new ProcessTable (view, menu, false, settings);
        var cpu = (Gtk.ColumnViewColumn) view.columns.get_item (2);
        view.remove_column (cpu);
        view.insert_column (1, cpu);
        cpu.fixed_width = 180;
        cpu.visible = false;
        table.save_layout ();
        var restored = new Gtk.ColumnView (null);
        var restored_menu = new Gtk.MenuButton ();
        var restored_table = new ProcessTable (restored, restored_menu, false, settings);
        var column = (Gtk.ColumnViewColumn) restored.columns.get_item (1);
        assert (column.title == "CPU" && column.fixed_width == 180 && !column.visible);
        assert (settings.get_strv ("details-columns").length == 0);
        restored_table.save_layout ();
        settings.set_strv ("process-columns", { "2:180:0", "2:100:1", "999:100:1", "bad" });
        var invalid_view = new Gtk.ColumnView (null);
        var invalid_menu = new Gtk.MenuButton ();
        var invalid_table = new ProcessTable (invalid_view, invalid_menu, false, settings);
        assert (invalid_view.columns.get_n_items () == 17);
        invalid_table.save_layout ();
        settings.reset ("process-columns");
        settings.set_strv ("service-columns", { "2:180:1", "0:220:1", "2:99:0", "bad" });
        var services = new Gtk.ColumnView (null);
        var service_table = new ServiceTable (services);
        var pid_column = (Gtk.ColumnViewColumn) services.columns.get_item (0);
        assert (pid_column.title == "PID" && pid_column.fixed_width == 180);
        service_table.save_layout ();
        settings.reset ("service-columns");
        var disk = new PerformanceResource ("disk:test", "Disk");
        disk.add ("Read", "B/s", 5);
        disk.add ("Write", "B/s", 100);
        disk.add ("Active time", "%", 20, 100);
        assert (PerformancePage.paired_metric (disk, 0) == 1);
        assert (PerformancePage.paired_metric (disk, 1) == 0);
        assert (PerformancePage.paired_metric (disk, 2) == -1);
        assert (PerformancePage.paired_metric (disk, 3) == -1);
        var sample = new PerformanceSnapshot (1000000);
        sample.add (disk);
        var history = new PerformanceHistory ();
        history.append (sample);
        var chart = new PerformanceChart ();
        assert (chart.show_metric (history, disk.id, 0, 0, sample.time_us, 60, 1) == 100);
        settings.set_boolean ("decimal-units", false);
        settings.set_boolean ("network-bits", false);
        var summary = new PerformanceResource (DesktopSummary.RESOURCE, "Summary");
        summary.add ("Busiest network interface", "B/s", 2048);
        sample.add (summary);
        invalid_table.update_host_summary (sample);
        var network_column = (Gtk.ColumnViewColumn) invalid_view.columns.get_item (5);
        assert (network_column.title == "Network (observed) · peak " +
            format_size (2048, FormatSizeFlags.IEC_UNITS) + "/s");
        settings.reset ("decimal-units");
        settings.reset ("network-bits");
    }

    /** Initializes GTK and registers the isolated window test. */
    public int main (string[] args) {
        Test.init (ref args);
        Gtk.init ();
        Adw.init ();
        Test.add_func ("/ui/window/navigation-and-preferences", test_navigation);
        Test.add_func ("/ui/performance/dashboard-preferences", test_dashboard_preferences);
        Test.add_func ("/ui/processes/live-model", test_live_page);
        Test.add_func ("/ui/performance/live-resource-selection", test_performance_page);
        Test.add_func ("/ui/services/template-and-navigation", test_services_page);
        Test.add_func ("/ui/users/template-and-navigation", test_users_page);
        Test.add_func ("/ui/startup/template-and-navigation", test_startup_page);
        Test.add_func ("/ui/history/template-and-navigation", test_history_page);
        Test.add_func ("/ui/desktop/compact-and-file-systems", test_compact_window);
        return Test.run ();
    }
}
