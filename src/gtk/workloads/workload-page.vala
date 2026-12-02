namespace Processes {
    /** Presents shared cgroup observations and confirmed systemd resource operations. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/workload-page.ui")]
    internal sealed class WorkloadPage : Gtk.Box {
        /** Requests a read-only process search for a selected subtree. */
        public signal void processes_requested (string path);
        /** Opens the selected service name in the explicitly selected manager. */
        public signal void service_requested (string unit, string path, bool user);
        /** Refresh cadence, with no overlap between paired collection requests. */
        private const uint REFRESH_SECONDS = 5;
        /** Restricts an inventory to a selected subtree. */
        [GtkChild]
        private unowned Gtk.Entry prefix;
        /** Selects an observed workload by its full path. */
        [GtkChild]
        private unowned Gtk.ColumnView workload;
        /** Orders the current page by path or resource use. */
        [GtkChild]
        private unowned Gtk.DropDown sort_column;
        /** Selects a concrete observed row. */
        private Gtk.SingleSelection selection;
        /** Virtualized tree of observed rows for the current page. */
        private Gtk.TreeListModel? tree;
        /** Opens the corresponding service in its manager. */
        [GtkChild]
        private unowned Gtk.Button service_button;
        /** Selects a fixed management operation. */
        [GtkChild]
        private unowned Gtk.DropDown operation;
        /** Starts a bounded inventory request. */
        [GtkChild]
        private unowned Gtk.Button refresh_button;
        /** Returns to the first workload page. */
        [GtkChild]
        private unowned Gtk.Button first_page;
        /** Requests the next bounded workload page. */
        [GtkChild]
        private unowned Gtk.Button next_page;
        /** Current continuation, retained across ordinary refreshes. */
        private string page_after = "";
        /** Last returned continuation, valid for the displayed subtree only. */
        private string next_after = "";
        /** Earliest automatic refresh following expensive collection. */
        private int64 next_automatic_us;
        /** Selects optional exact-unit IP accounting. */
        [GtkChild]
        private unowned Gtk.CheckButton unit_ip;
        /** Selects the manager used for optional unit IP accounting. */
        [GtkChild]
        private unowned Gtk.CheckButton user_manager;
        /** Navigates to visible processes in the selected subtree. */
        [GtkChild]
        private unowned Gtk.Button process_button;
        /** Opens an explicit management confirmation. */
        [GtkChild]
        private unowned Gtk.Button apply_button;
        /** Displays all available measurements and controller properties. */
        [GtkChild]
        private unowned Gtk.TextView content;
        /** Reports permission, coverage and operation state. */
        [GtkChild]
        private unowned Gtk.Label status;
        /** Retains the parser owning the current immutable inventory. */
        private Json.Parser? inventory;
        /** Prevents overlapping collection and mutation. */
        private bool busy;
        /** Refresh source owned by the mapped page. */
        private uint timer_id;
        /** Suppresses refresh while the user is confirming a resource operation. */
        private bool confirming;
        /** Current read child, terminated when the page is hidden. */
        private Subprocess? reader;

        /** Connects template controls without reading the host during construction. */
        public WorkloadPage () {
            Object ();
            refresh_button.clicked.connect (refresh);
            prefix.activate.connect (refresh);
            prefix.changed.connect (() => {
                page_after = next_after = "";
                first_page.sensitive = next_page.sensitive = false;
                if (selection != null) {
                    inventory = null;
                    rebuild_table ();
                    show_selection ();
                }
            });
            first_page.clicked.connect (() => {
                page_after = "";
                refresh ();
            });
            next_page.clicked.connect (() => {
                page_after = next_after;
                refresh ();
            });
            selection = new Gtk.SingleSelection (new ListStore (typeof (WorkloadSummary)));
            selection.autoselect = false;
            selection.can_unselect = true;
            workload.model = selection;
            string[] columns = { "Workload", "CPU (one core)", "Memory", "Tasks", "Read/s", "Write/s" };
            for (uint index = 0; index < columns.length; index++) {
                workload.append_column (create_column (columns[index], index));
            }
            selection.notify["selected-item"].connect (show_selection);
            sort_column.notify["selected"].connect (() => { rebuild_table (); });
            service_button.clicked.connect (() => {
                unowned Json.Object? row = selected ();
                if (row != null && !row.get_null_member ("unit")) {
                    service_requested (row.get_string_member ("unit"), row.get_string_member ("path"),
                        user_manager.active);
                }
            });
            apply_button.clicked.connect (confirm_control);
            process_button.clicked.connect (() => {
                unowned Json.Object? row = selected ();
                if (row != null) {
                    processes_requested (row.get_string_member ("path"));
                }
            });
        }

        /** Collects when the page is opened. */
        public override void map () {
            base.map ();
            refresh ();
            if (timer_id == 0) {
                timer_id = Timeout.add_seconds (REFRESH_SECONDS, () => {
                    if (get_monotonic_time () >= next_automatic_us) {
                        refresh ();
                    }
                    return Source.CONTINUE;
                });
            }
        }

        /** Stops a read without claiming to reverse a submitted management request. */
        public override void unmap () {
            if (timer_id != 0) {
                Source.remove (timer_id);
                timer_id = 0;
            }
            if (reader != null) {
                reader.send_signal (15);
            }
            base.unmap ();
        }

        /** Returns the selected record while the inventory remains owned by the page. */
        private unowned Json.Object? selected () {
            if (inventory == null) {
                return null;
            }
            unowned Json.Array rows = inventory.get_root ().get_object ().get_array_member ("rows");
            var item = selected_summary ();
            if (item == null || item.index >= rows.get_length ()) {
                return null;
            }
            return rows.get_object_element (item.index);
        }

        /** Unwraps the selected tree row without borrowing JSON across refreshes. */
        private WorkloadSummary? selected_summary () {
            var row = selection.get_selected_item () as Gtk.TreeListRow;
            return row == null ? null : row.get_item () as WorkloadSummary;
        }

        /** Updates control availability and renders the selected observation. */
        private void show_selection () {
            unowned Json.Object? row = selected ();
            process_button.sensitive = row != null;
            service_button.sensitive = !busy && row != null && !row.get_null_member ("unit") &&
                row.get_string_member ("unit").has_suffix (".service");
            apply_button.sensitive = !busy && !confirming && row != null && !row.get_null_member ("unit");
            if (row == null) {
                content.buffer.text = "";
                return;
            }
            var report = new StringBuilder ();
            foreach (var key in row.get_members ()) {
                var generator = new Json.Generator ();
                generator.set_root (row.get_member (key));
                report.append_printf ("%s: %s\n", key, generator.to_data (null));
            }
            content.buffer.text = report.str;
        }

        /** Filters to a service's observed control group and resets the continuation. */
        public void focus_service (string path, bool user) {
            prefix.text = path;
            user_manager.active = user;
            inventory = null;
            rebuild_table ();
            page_after = next_after = "";
            refresh ();
        }

        /** Builds a virtualized plain-text column for bounded workload pages. */
        private Gtk.ColumnViewColumn create_column (string title, uint index) {
            var factory = new Gtk.SignalListItemFactory ();
            factory.setup.connect ((factory_item) => {
                var item = (Gtk.ListItem) factory_item;
                var label = new Gtk.Label (null);
                label.xalign = index == 0 ? 0 : 1;
                label.ellipsize = Pango.EllipsizeMode.END;
                if (index == 0) {
                    var expander = new Gtk.TreeExpander ();
                    expander.child = label;
                    item.child = expander;
                } else {
                    item.child = label;
                }
            });
            factory.bind.connect ((factory_item) => {
                var item = (Gtk.ListItem) factory_item;
                var tree_row = (Gtk.TreeListRow) item.item;
                var row = (WorkloadSummary) tree_row.get_item ();
                Gtk.Label label;
                if (index == 0) {
                    var expander = (Gtk.TreeExpander) item.child;
                    expander.list_row = tree_row;
                    label = (Gtk.Label) expander.child;
                } else {
                    label = (Gtk.Label) item.child;
                }
                label.label = row.cell (index);
                label.tooltip_text = index == 0 ? row.path : label.label;
            });
            factory.unbind.connect ((factory_item) => {
                if (index == 0) {
                    var item = (Gtk.ListItem) factory_item;
                    ((Gtk.TreeExpander) item.child).list_row = null;
                }
            });
            var column = new Gtk.ColumnViewColumn (title, factory);
            column.resizable = true;
            column.expand = index == 0;
            return column;
        }

        /** Rebuilds the bounded sorted page, retaining only an exact observed lifetime. */
        private void rebuild_table (string previous_path = "", string previous_identity = "") {
            var old = selected_summary ();
            if (previous_path == "" && old != null) {
                previous_path = old.path;
                previous_identity = old.identity;
            }
            var expansion = new HashTable<string, bool> (str_hash, str_equal);
            if (tree != null) {
                for (uint index = 0; index < tree.get_n_items (); index++) {
                    var item = tree.get_row (index);
                    var row = (WorkloadSummary) item.get_item ();
                    if (item.is_expandable ()) {
                        expansion.insert (row.key (), item.expanded);
                    }
                }
            }
            var model = new ListStore (typeof (WorkloadSummary));
            var by_path = new HashTable<string, WorkloadSummary> (str_hash, str_equal);
            if (inventory != null) {
                unowned Json.Array rows = inventory.get_root ().get_object ().get_array_member ("rows");
                for (uint index = 0; index < rows.get_length (); index++) {
                    var row = new WorkloadSummary (rows.get_object_element (index), index);
                    by_path.insert (row.path, row);
                }
            }
            // Missing ancestors are not invented; attach to the nearest observed ancestor.
            by_path.foreach ((path, row) => {
                var parent = path;
                while (parent != "/") {
                    parent = Path.get_dirname (parent);
                    var ancestor = by_path.lookup (parent);
                    if (ancestor != null) {
                        ancestor.children.append (row);
                        return;
                    }
                }
                model.append (row);
            });
            uint order = sort_column.selected;
            sort_siblings (model, order);
            by_path.foreach ((path, row) => {
                sort_siblings (row.children, order);
            });
            tree = new Gtk.TreeListModel (model, false, false, (item) => {
                var row = (WorkloadSummary) item;
                return row.children.get_n_items () > 0 ? row.children : null;
            });
            selection.set_model (tree);
            selection.set_selected (uint.MAX);
            for (uint index = 0; index < tree.get_n_items (); index++) {
                var item = tree.get_row (index);
                var row = (WorkloadSummary) item.get_item ();
                if (item.is_expandable ()) {
                    item.expanded = !expansion.contains (row.key ()) || expansion.lookup (row.key ());
                }
                if (row.path == previous_path && row.identity == previous_identity) {
                    selection.set_selected (index);
                }
            }
        }

        /** Sorts siblings without flattening the cgroup hierarchy. */
        private void sort_siblings (ListStore model, uint order) {
            model.sort ((a, b) => {
                return ((WorkloadSummary) a).compare ((WorkloadSummary) b, order);
            });
        }

        /** Runs a shared, unprivileged inventory command without blocking GTK. */
        private void refresh () {
            if (busy || confirming || !get_mapped ()) {
                return;
            }
            if (!FileUtils.test (WORKLOAD_HELPER, FileTest.IS_EXECUTABLE) ||
                !FileUtils.test ("/sys/fs/cgroup/cgroup.controllers", FileTest.EXISTS)) {
                status.label = "Workload provider or visible cgroup v2 hierarchy unavailable.";
                process_button.sensitive = false;
                apply_button.sensitive = false;
                return;
            }
            query.begin ();
        }

        /** Replaces the inventory only after a successful complete protocol reply. */
        private async void query () {
            unowned Json.Object? previous = selected ();
            string previous_path = previous == null ? "" : previous.get_string_member ("path");
            string previous_identity = previous == null ? "" : previous.get_string_member ("identity");
            int64 started_us = get_monotonic_time ();
            string requested_prefix = prefix.text;
            bool requested_user = user_manager.active;
            busy = true;
            next_after = "";
            first_page.sensitive = next_page.sensitive = false;
            refresh_button.sensitive = false;
            apply_button.sensitive = false;
            service_button.sensitive = false;
            status.label = "Collecting workload observations…";
            try {
                string[] argv = { WORKLOAD_HELPER, "workloads", "--path", prefix.text,
                    "--limit", "512" };
                if (page_after != "") {
                    argv += "--after=" + page_after;
                }
                if (unit_ip.active) {
                    argv += "--unit-ip";
                }
                if (user_manager.active) {
                    argv += "--user";
                }
                var child = new Subprocess.newv (argv,
                    SubprocessFlags.STDOUT_PIPE | SubprocessFlags.STDERR_PIPE);
                reader = child;
                string? output;
                string? errors;
                yield child.communicate_utf8_async (null, null, out output, out errors);
                reader = null;
                if (!child.get_successful () || output == null) {
                    throw new IOError.FAILED (errors ?? "Workload collection failed");
                }
                if (!get_mapped () || requested_prefix != prefix.text || requested_user != user_manager.active) {
                    return;
                }
                var parser = new Json.Parser ();
                parser.load_from_data (output);
                unowned Json.Object root = parser.get_root ().get_object ();
                if (root.get_int_member ("schema_version") != 1 ||
                    root.get_string_member ("kind") != "workloads") {
                    throw new IOError.INVALID_DATA ("Unsupported workload snapshot");
                }
                if (root.has_member ("next_after") && !root.get_null_member ("next_after")) {
                    next_after = root.get_string_member ("next_after");
                }
                unowned Json.Array rows = root.get_array_member ("rows");
                inventory = parser;
                rebuild_table (previous_path, previous_identity);
                status.label = "%u workloads · %s".printf (rows.get_length (),
                    root.get_string_member ("warning"));
            } catch (Error error) {
                inventory = null;
                rebuild_table ();
                status.label = error.message;
            } finally {
                reader = null;
                busy = false;
                refresh_button.sensitive = true;
                first_page.sensitive = page_after != "";
                next_page.sensitive = next_after != "";
                next_automatic_us = get_monotonic_time () + int64.min (30000000,
                    2 * (get_monotonic_time () - started_us));
                show_selection ();
            }
        }

        /** Captures the observed lifetime and requests confirmation before any mutation. */
        private void confirm_control () {
            unowned Json.Object? row = selected ();
            if (busy || confirming || row == null || row.get_null_member ("unit")) {
                return;
            }
            string path = row.get_string_member ("path");
            string identity = row.get_string_member ("identity");
            string[] actions = { "set", "freeze", "thaw" };
            if (operation.selected >= actions.length) {
                return;
            }
            string action = actions[operation.selected];
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window,
                "Modify workload?", path + "\nChanges affect all workload members. " +
                "Memory limits can cause OOM termination. Systemd authorization applies.");
            var fields = new Gtk.Box (Gtk.Orientation.VERTICAL, 8);
            string[] properties = { "CPUWeight", "CPUQuota", "MemoryMin", "MemoryLow",
                "MemoryHigh", "MemoryMax", "MemorySwapMax", "TasksMax", "IOWeight",
                "IOReadBandwidthMax", "IOWriteBandwidthMax", "IOReadIOPSMax", "IOWriteIOPSMax",
                "AllowedCPUs", "AllowedMemoryNodes" };
            var property_names = new Gtk.StringList (properties);
            var property_selector = new Gtk.DropDown (property_names, null);
            var value = new Gtk.Entry ();
            value.placeholder_text = "Value (bytes, percent, weight, or device + rate)";
            var persistent = new Gtk.CheckButton.with_label ("Persist across reboots");
            var user = new Gtk.CheckButton.with_label ("Current-user systemd manager");
            user.active = user_manager.active;
            var authorize = new Gtk.CheckButton.with_label ("Allow interactive authorization");
            if (action == "set") {
                fields.append (property_selector);
                fields.append (value);
                fields.append (persistent);
            }
            fields.append (user);
            fields.append (authorize);
            dialog.extra_child = fields;
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("apply", "Apply");
            dialog.default_response = "cancel";
            dialog.close_response = "cancel";
            dialog.set_response_appearance ("apply", Adw.ResponseAppearance.DESTRUCTIVE);
            confirming = true;
            show_selection ();
            dialog.response.connect ((response) => {
                confirming = false;
                show_selection ();
                if (response != "apply" || busy) {
                    return;
                }
                string[] argv = { WORKLOAD_HELPER, "workload-control", path, identity, action,
                    "--yes" };
                if (action == "set") {
                    argv += "--property=" + properties[property_selector.selected];
                    argv += "--value=" + value.text;
                    if (persistent.active) {
                        argv += "--persistent";
                    }
                }
                if (user.active) {
                    argv += "--user";
                }
                if (authorize.active) {
                    argv += "--authorize";
                }
                apply.begin (argv);
            });
            dialog.present ();
        }

        /** Reports manager acceptance without claiming inode-atomic modification. */
        private async void apply (string[] argv) {
            busy = true;
            refresh_button.sensitive = false;
            apply_button.sensitive = false;
            try {
                var child = new Subprocess.newv (argv,
                    SubprocessFlags.STDOUT_PIPE | SubprocessFlags.STDERR_PIPE);
                string? output;
                string? errors;
                yield child.communicate_utf8_async (null, null, out output, out errors);
                if (!child.get_successful ()) {
                    status.label = "Operation failed: " + (errors ?? "Unknown error");
                } else {
                    status.label = "Systemd accepted the operation. Refresh to verify effective settings.";
                    try {
                        var parser = new Json.Parser ();
                        parser.load_from_data (output ?? "");
                        unowned Json.Array rows = parser.get_root ().get_object ().get_array_member ("rows");
                        if (rows.get_length () == 1) {
                            unowned Json.Object row = rows.get_object_element (0);
                            if (row.has_member ("requested_memory_nodes")) {
                                if (row.get_null_member ("effective_memory_nodes")) {
                                    status.label = "Systemd accepted NUMA settings; effective mask unavailable.";
                                } else {
                                    status.label = "Requested nodes: %s · Effective nodes: %s".printf (
                                        row.get_string_member ("requested_memory_nodes"),
                                        row.get_string_member ("effective_memory_nodes"));
                                    if (!row.get_null_member ("memory_nodes_match") &&
                                        !row.get_boolean_member ("memory_nodes_match")) {
                                        status.label += " · Effective mask differs from request.";
                                    }
                                }
                            }
                        }
                    } catch (Error error) {
                        status.label += " Readback unavailable.";
                    }
                }
            } catch (Error error) {
                status.label = error.message;
            }
            busy = false;
            inventory = null;
            rebuild_table ();
            refresh_button.sensitive = true;
            show_selection ();
        }
    }
}
