namespace Processes {
    /** Owns the display cells and complete report of one immutable observation. */
    internal sealed class SystemObservationRow : Object {
        /** Serialized detail with all fields, including owner lifetimes and provenance. */
        public string report { get; private set; }
        /** Exact target returned by an administrative provider, or empty for read-only rows. */
        public string target { get; private set; }
        /** Optimistic identity token for one observed administrative target. */
        public string identity { get; private set; }
        /** Local runtime adapter, if this row is a verified runtime object. */
        public string runtime { get; private set; }
        /** Local manager scope, if this row is an exact systemd unit. */
        public string manager { get; private set; }
        /** Stable history series key including lifetime and unit. */
        public string history_key { get; private set; }
        /** UTC bucket start, or zero for nonhistorical records. */
        public int64 history_time { get; private set; }
        /** Bucket duration in seconds. */
        public int64 history_tier { get; private set; }
        /** Raw sample-weighted average. */
        public double history_average { get; private set; }
        /** Lowest observation in the bucket. */
        public double history_minimum { get; private set; }
        /** Highest observation in the bucket. */
        public double history_maximum { get; private set; }
        /** Display fields in stable column order. */
        private string[] cells;

        /** Converts a trusted helper observation to display data without retaining JSON nodes. */
        public SystemObservationRow (Json.Object row, bool connection, bool decimal_units,
                                     bool network_bits) {
            string[] keys = connection ?
                new string[] { "protocol", "local", "remote", "state", "uid", "namespace",
                    "owners" } :
                new string[] { "resource", "metric", "value", "unit", "detail", "", "" };
            target = row.has_member ("target") ? field (row, "target") : "";
            identity = row.has_member ("identity") ? field (row, "identity") : "";
            runtime = row.has_member ("runtime") ? field (row, "runtime") : "";
            manager = row.has_member ("manager") ? field (row, "manager") : "";
            history_key = "";
            if (row.has_member ("tier") && row.has_member ("minimum") &&
                row.has_member ("maximum") && row.has_member ("observed") &&
                !row.get_null_member ("value")) {
                var key = new StringBuilder ();
                foreach (var name in new string[] { "resource", "identity", "metric", "unit" }) {
                    string value = field (row, name);
                    key.append_printf ("%d:%s", value.length, value);
                }
                history_key = key.str;
                history_time = row.get_int_member ("observed");
                history_tier = row.get_int_member ("tier");
                history_average = row.get_double_member ("value");
                history_minimum = row.get_double_member ("minimum");
                history_maximum = row.get_double_member ("maximum");
            }
            cells = new string[keys.length];
            for (uint index = 0; index < keys.length; index++) {
                cells[index] = field (row, keys[index]);
            }
            if (!connection && row.has_member ("age_seconds") && row.has_member ("stale")) {
                cells[4] = "%s · %s seconds old at query".printf (row.get_boolean_member ("stale") ?
                    "Stale" : "Recent", field (row, "age_seconds"));
            }
            if (!connection && (cells[3] == "B" || cells[3] == "bytes" ||
                cells[3] == "B/s" || cells[3] == "bytes/s")) {
                double amount;
                if (double.try_parse (cells[2], out amount) && amount >= 0 &&
                    amount < (double) int64.MAX) {
                    bool rate = cells[3].has_suffix ("/s");
                    if (rate && network_bits && cells[0].has_prefix ("network:")) {
                        cells[2] = "%.2f Mb/s".printf (amount * 8 / 1000000);
                    } else {
                        cells[2] = format_size ((uint64) amount, decimal_units ?
                            FormatSizeFlags.DEFAULT : FormatSizeFlags.IEC_UNITS) +
                            (rate ? "/s" : "");
                    }
                }
            }
            if (connection && row.has_member ("owners") && !row.get_null_member ("owners")) {
                unowned Json.Array owners = row.get_array_member ("owners");
                var names = new StringBuilder ();
                for (uint index = 0; index < owners.get_length (); index++) {
                    unowned Json.Object owner = owners.get_object_element (index);
                    if (index > 0) {
                        names.append (", ");
                    }
                    names.append_printf ("%s (%s)", field (owner, "name"), field (owner, "pid"));
                }
                cells[6] = names.str;
            }
            var details = new StringBuilder ();
            foreach (var key in row.get_members ()) {
                details.append_printf ("%s: %s\n", key, field (row, key));
            }
            report = details.str;
        }

        /** Returns a display cell for the column factory. */
        public string get_cell (uint index) {
            return cells[index];
        }

        /** Preserves missing values and serializes compound fields without interpreting markup. */
        private static string field (Json.Object row, string key) {
            if (key == "") {
                return "";
            }
            if (!row.has_member (key) || row.get_null_member (key)) {
                return "Unavailable";
            }
            unowned Json.Node node = row.get_member (key);
            if (node.get_node_type () == Json.NodeType.VALUE &&
                node.get_value_type () == typeof (string)) {
                return (node.get_string () ?? "").make_valid ();
            }
            var generator = new Json.Generator ();
            generator.set_root (node);
            return generator.to_data (null);
        }
    }

    /** Displays bounded read-only advanced system observations from the shared helper. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/system-observation-page.ui")]
    internal sealed class SystemObservationPage : Gtk.Box {
        /** Shared resource-unit preferences for presentation only. */
        private Settings settings = new Settings ("com.majoris.processes");
        /** Fixed command vocabulary, matching the UI selector order. */
        private const string[] KINDS = { "connections", "namespaces", "protocols", "numa",
            "storage", "accelerators", "system-history", "system-events", "system-diagnostics",
            "service-details", "timers", "jobs", "containers", "system-availability",
            "boot-diagnostics", "health-config", "exit-accounting", "proportional-memory",
            "hardware-counters", "exit-accounting", "metrics" };
        /** Chooses one observation provider. */
        [GtkChild]
        private unowned Gtk.DropDown provider;
        /** Filters results by their numeric endpoints or other visible fields. */
        [GtkChild]
        private unowned Gtk.SearchEntry search;
        /** Limits network observations to listeners and bound UDP sockets. */
        [GtkChild]
        private unowned Gtk.CheckButton listening;
        /** Requests visible network namespaces instead of only the current namespace. */
        [GtkChild]
        private unowned Gtk.CheckButton namespaces;
        /** Opts in to the optional NVIDIA utility query. */
        [GtkChild]
        private unowned Gtk.CheckButton vendor;
        /** Explicitly opts into local container and VM runtime queries. */
        [GtkChild]
        private unowned Gtk.CheckButton runtime_queries;
        /** Contains targeted inventory filters. */
        [GtkChild]
        private unowned Gtk.Box target_controls;
        /** Exact visible namespace filter. */
        [GtkChild]
        private unowned Gtk.Entry namespace_target;
        /** Local runtime adapter selection. */
        [GtkChild]
        private unowned Gtk.DropDown runtime_target;
        /** Proportional memory aggregation scope. */
        [GtkChild]
        private unowned Gtk.DropDown pss_group;
        /** Optional real UID filter for proportional memory. */
        [GtkChild]
        private unowned Gtk.Entry pss_uid;
        /** Optional canonical unified cgroup subtree filter. */
        [GtkChild]
        private unowned Gtk.Entry pss_cgroup;
        /** Selects the optional hardware counter scope. */
        [GtkChild]
        private unowned Gtk.DropDown perf_scope;
        /** Exact PID, logical CPU or canonical cgroup path. */
        [GtkChild]
        private unowned Gtk.Entry perf_target;
        /** Exact process lifetime for process-scoped measurements. */
        [GtkChild]
        private unowned Gtk.Entry perf_ticks;
        /** Chooses the current user manager for service observations. */
        [GtkChild]
        private unowned Gtk.CheckButton user_manager;
        /** Shows the selected retained history series. */
        [GtkChild]
        private unowned Gtk.Box chart_controls;
        /** Requests all retained buckets for the currently selected exact series. */
        [GtkChild]
        private unowned Gtk.Button plot_series;
        /** Returns from the exact series query to the general history inventory. */
        [GtkChild]
        private unowned Gtk.Button all_series;
        /** Enables comparison of compatible visible series. */
        [GtkChild]
        private unowned Gtk.CheckButton compare_series;
        /** Exact resource, metric, lifetime and unit for the current query. */
        private string[] selected_series = {};
        /** Exact JSON identities staged independently of the current inventory page. */
        private string[] pinned_series = {};
        /** Stable row keys corresponding to the staged identities. */
        private string[] pinned_keys = {};
        /** Readable names for the staged resource, metric and lifetime identities. */
        private string[] pinned_names = {};
        /** Source unit shared by the staged series. */
        private string pinned_unit = "";
        /** Whether the next query requests the staged comparison. */
        private bool plotting_pins;
        /** Adds or removes the selected exact series. */
        [GtkChild]
        private unowned Gtk.Button pin_series;
        /** Loads independent buckets for the staged series. */
        [GtkChild]
        private unowned Gtk.Button plot_pins;
        /** Clears the staged comparison. */
        [GtkChild]
        private unowned Gtk.Button clear_pins;
        /** Lists staged series identities even while another resource is searched. */
        [GtkChild]
        private unowned Gtk.Label pinned_label;
        /** Theme-colored historical plot surface. */
        [GtkChild]
        private unowned Gtk.DrawingArea history_plot;
        /** Accessible range and series description. */
        [GtkChild]
        private unowned Gtk.Label history_label;
        /** Owns the selected series rendering independently of the table. */
        private HistoryChart chart;
        /** Personal configuration editing area. */
        [GtkChild]
        private unowned Gtk.Box health_editor;
        /** Hosts the typed personal rule editor. */
        [GtkChild]
        private unowned Gtk.Box rule_host;
        /** Stages rule changes in the shared JSON draft. */
        private HealthRuleEditor rule_editor;
        /** Bounded JSON configuration text, loaded from the personal helper. */
        [GtkChild]
        private unowned Gtk.TextView health_text;
        /** Explicitly saves validated personal settings. */
        [GtkChild]
        private unowned Gtk.Button save_health;
        /** Contains controls for the retained history and event queries. */
        [GtkChild]
        private unowned Gtk.Box history_controls;
        /** Selects private personal or restricted system history. */
        [GtkChild]
        private unowned Gtk.DropDown history_scope;
        /** Selects the history or event query time range. */
        [GtkChild]
        private unowned Gtk.DropDown history_period;
        /** Selects the retained history bucket resolution. */
        [GtkChild]
        private unowned Gtk.DropDown history_resolution;
        /** Requests estimated interval-weighted history at supported coarse tiers. */
        [GtkChild]
        private unowned Gtk.CheckButton history_weighted;
        /** Opts in to classified, visible kernel journal observations. */
        [GtkChild]
        private unowned Gtk.CheckButton journal;
        /** Starts a new read-only observation. */
        [GtkChild]
        private unowned Gtk.Button refresh_button;
        /** Holds navigation for bounded service and timer inventories. */
        [GtkChild]
        private unowned Gtk.Box page_controls;
        /** Returns to the first unit page. */
        [GtkChild]
        private unowned Gtk.Button first_page;
        /** Advances to the next unit page. */
        [GtkChild]
        private unowned Gtk.Button next_page;
        /** Current unit cursor, reset when query filters change. */
        private string page_after = "";
        /** Continuation returned by the current observation. */
        private string next_after = "";
        /** Cancels the current collection. */
        [GtkChild]
        private unowned Gtk.Button cancel_button;
        /** Opens the confirmed management dialog for a verified selected row. */
        [GtkChild]
        private unowned Gtk.Button manage_button;
        /** Prevents overlapping management or collection while a mutation is pending. */
        private bool managing;
        /** Scroll container hidden while editing configuration. */
        [GtkChild]
        private unowned Gtk.ScrolledWindow observation_scroll;
        /** Virtualized table of the current observation. */
        [GtkChild]
        private unowned Gtk.ColumnView table;
        /** Displays the full selected record. */
        [GtkChild]
        private unowned Gtk.TextView detail;
        /** Displays coverage, collection errors and sample counts. */
        [GtkChild]
        private unowned Gtk.Label status;
        /** List ownership remains local to the mapped page. */
        private ListStore records = new ListStore (typeof (SystemObservationRow));
        /** Selection associated with the observation model. */
        private Gtk.SingleSelection selection;
        /** Columns are reused when switching providers. */
        private Gtk.ColumnViewColumn[] columns = {};
        /** Current child; only one collection may be in flight. */
        private Subprocess? reader;
        /** Invalidates results from superseded requests. */
        private uint generation;
        /** Marks a request to refresh after an earlier child has been reaped. */
        private bool pending;

        /** Connects controls and constructs the reusable observation table. */
        public SystemObservationPage () {
            Object ();
            chart = new HistoryChart (history_plot, history_label);
            rule_editor = new HealthRuleEditor (health_text.buffer);
            rule_host.append (rule_editor);
            selection = new Gtk.SingleSelection (records);
            selection.autoselect = false;
            selection.can_unselect = true;
            table.model = selection;
            for (uint index = 0; index < 7; index++) {
                var column = create_column (index);
                table.append_column (column);
                columns += column;
            }
            selection.notify["selected-item"].connect (() => {
                var row = selection.get_selected_item () as SystemObservationRow;
                detail.buffer.text = row == null ? "" : row.report;
                update_management ();
                update_chart ();
            });
            provider.notify["selected"].connect (change_provider);
            refresh_button.clicked.connect (refresh);
            search.activate.connect (reset_page);
            first_page.clicked.connect (reset_page);
            next_page.clicked.connect (() => {
                page_after = next_after;
                refresh ();
            });
            listening.toggled.connect (reset_page);
            namespaces.toggled.connect (reset_page);
            vendor.toggled.connect (refresh);
            user_manager.toggled.connect (reset_page);
            runtime_queries.toggled.connect (() => {
                runtime_target.sensitive = runtime_queries.active;
                reset_page ();
            });
            runtime_target.notify["selected"].connect (reset_page);
            pss_group.notify["selected"].connect (reset_page);
            namespace_target.activate.connect (reset_page);
            pss_uid.activate.connect (reset_page);
            pss_cgroup.activate.connect (reset_page);
            namespace_target.changed.connect (invalidate_target);
            pss_uid.changed.connect (invalidate_target);
            pss_cgroup.changed.connect (invalidate_target);
            perf_scope.notify["selected"].connect (() => {
                update_perf_controls ();
                invalidate_target ();
            });
            perf_target.changed.connect (invalidate_target);
            perf_ticks.changed.connect (invalidate_target);
            perf_target.activate.connect (refresh);
            perf_ticks.activate.connect (refresh);
            history_scope.notify["selected"].connect (() => {
                reset_pins ();
                reset_page ();
            });
            history_period.notify["selected"].connect (refresh);
            history_resolution.notify["selected"].connect (() => {
                history_weighted.sensitive = history_resolution.selected > 0;
                refresh ();
            });
            history_weighted.toggled.connect (refresh);
            journal.toggled.connect (refresh);
            cancel_button.clicked.connect (cancel);
            manage_button.clicked.connect (confirm_management);
            save_health.clicked.connect (confirm_health_save);
            plot_series.clicked.connect (() => {
                var row = selection.get_selected_item () as SystemObservationRow;
                if (row != null && row.history_key != "") {
                    plotting_pins = false;
                    selected_series = { row.get_cell (0), row.get_cell (1), row.identity,
                        row.get_cell (3) };
                    refresh ();
                }
            });
            pin_series.clicked.connect (toggle_pin);
            plot_pins.clicked.connect (() => {
                if (pinned_series.length > 0) {
                    selected_series = {};
                    plotting_pins = true;
                    refresh ();
                }
            });
            clear_pins.clicked.connect (() => {
                reset_pins ();
                reset_page ();
            });
            all_series.clicked.connect (reset_page);
            compare_series.toggled.connect (update_chart);
            update_columns ();
        }

        /** Creates one label factory; the bound column index is immutable per factory. */
        private Gtk.ColumnViewColumn create_column (uint index) {
            var factory = new Gtk.SignalListItemFactory ();
            factory.setup.connect ((item) => {
                var label = new Gtk.Label (null);
                label.xalign = 0;
                label.ellipsize = Pango.EllipsizeMode.END;
                ((Gtk.ListItem) item).child = label;
            });
            factory.bind.connect ((item) => {
                var row = (SystemObservationRow) ((Gtk.ListItem) item).item;
                var label = (Gtk.Label) ((Gtk.ListItem) item).child;
                label.label = row.get_cell (index);
            });
            var column = new Gtk.ColumnViewColumn ("", factory);
            column.resizable = true;
            column.expand = index == 1 || index == 2;
            return column;
        }

        /** Selects the correct table headings and provider-specific options. */
        private void update_columns () {
            bool connection = provider.selected == 0;
            string[] names = connection ?
                new string[] { "Protocol", "Local Endpoint", "Remote Endpoint", "State", "UID",
                    "Namespace", "Observed Owners" } :
                new string[] { "Resource", "Metric", "Value", "Source Unit", "Details", "", "" };
            for (uint index = 0; index < columns.length; index++) {
                columns[index].title = names[index];
                columns[index].visible = names[index] != "";
            }
            target_controls.visible = connection || provider.selected == 3 || provider.selected == 12 ||
                provider.selected == 17 || provider.selected == 18;
            update_perf_controls ();
            namespace_target.visible = connection;
            runtime_target.visible = provider.selected == 12;
            runtime_target.sensitive = runtime_queries.active;
            pss_group.visible = pss_uid.visible = pss_cgroup.visible = provider.selected == 17;
            listening.visible = connection;
            namespaces.visible = connection;
            vendor.visible = provider.selected == 5;
            runtime_queries.visible = provider.selected == 12;
            user_manager.visible = provider.selected >= 9 && provider.selected <= 11;
            history_controls.visible = provider.selected == 6 || provider.selected == 7 ||
                provider.selected == 13 || provider.selected == 20;
            history_resolution.visible = provider.selected == 6 || provider.selected == 13;
            chart_controls.visible = history_resolution.visible;
            history_weighted.visible = provider.selected == 6;
            history_weighted.sensitive = history_resolution.selected > 0;
            history_period.visible = provider.selected != 20;
            health_editor.visible = provider.selected == 15;
            observation_scroll.visible = provider.selected != 15;
            save_health.sensitive = false;
            chart.clear ();
            journal.visible = provider.selected == 8;
            page_controls.visible = connection || provider.selected == 1 || provider.selected == 9 || provider.selected == 10 ||
                provider.selected == 12 || provider.selected == 17;
            update_management ();
        }

        /** Discards old data when changing the interpretation of the table. */
        private void change_provider () {
            perf_target.text = "";
            perf_ticks.text = "";
            reset_pins ();
            records.remove_all ();
            detail.buffer.text = "";
            update_columns ();
            reset_page ();
        }

        /** Shows only target fields applicable to the selected hardware scope. */
        private void update_perf_controls () {
            bool hardware = provider.selected == 18;
            bool numa = provider.selected == 3;
            perf_scope.visible = hardware;
            perf_target.visible = numa || (hardware && perf_scope.selected > 0);
            perf_ticks.visible = numa || (hardware && perf_scope.selected == 1);
            perf_target.placeholder_text = numa ? "PID (empty for host NUMA)" :
                perf_scope.selected == 1 ? "PID" :
                perf_scope.selected == 2 ? "Logical CPU index" : "Canonical cgroup path";
        }

        /** Invalidates stale results while an explicit target is being edited. */
        private void invalidate_target () {
            cancel ();
            page_after = next_after = "";
            first_page.sensitive = next_page.sensitive = false;
            records.remove_all ();
            status.label = "Target changed; press Enter or Refresh.";
        }

        /** Clears a continuation when the provider, manager or search changes. */
        private void reset_page () {
            plotting_pins = false;
            selected_series = {};
            page_after = next_after = "";
            first_page.sensitive = next_page.sensitive = false;
            refresh ();
        }

        /** Collects when the page becomes visible, without persistent background polling. */
        public override void map () {
            base.map ();
            refresh ();
        }

        /** Cancels hidden-page work and prevents late results from being shown. */
        public override void unmap () {
            cancel ();
            base.unmap ();
        }

        /** Invalidates the in-flight read and cancels the helper, if present. */
        private void cancel () {
            generation++;
            pending = false;
            if (reader != null) {
                reader.send_signal (15);
            }
            status.label = "Collection canceled";
        }

        /** Serializes requests, retaining only the latest refresh if a child is active. */
        private void refresh () {
            if (!get_mapped () || managing || provider.selected >= KINDS.length) {
                return;
            }
            if (!FileUtils.test (SYSTEM_HELPER, FileTest.IS_EXECUTABLE)) {
                status.label = "Advanced system provider is not installed or executable.";
                manage_button.sensitive = false;
                return;
            }
            if (reader != null) {
                generation++;
                pending = true;
                reader.send_signal (15);
                return;
            }
            query.begin ();
        }

        /** Enables mutations only for a completed, verified inventory row. */
        private void update_management () {
            var row = selection.get_selected_item () as SystemObservationRow;
            manage_button.visible = provider.selected == 9 || provider.selected == 10 ||
                provider.selected == 12;
            manage_button.sensitive = !managing && reader == null && row != null &&
                row.target != "" && row.identity != "" &&
                (row.manager != "" || row.runtime != "");
        }

        /** Confirms an exact target, scope, operation and unit-file persistence. */
        private void confirm_management () {
            var row = selection.get_selected_item () as SystemObservationRow;
            if (row == null || !manage_button.sensitive) {
                return;
            }
            bool service = row.manager != "";
            string[] actions = service ? new string[] { "start", "stop", "restart", "reload",
                "reset-failed", "enable", "disable", "mask", "unmask" } :
                new string[] { "start", "stop", "restart", "pause", "resume" };
            if (row.runtime == "nspawn") {
                actions = { "stop", "restart", "pause", "resume" };
            } else if (row.runtime == "containerd") {
                actions = { "stop", "pause", "resume" };
            }
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, "Manage workload?",
                row.target + " · " + (service ? row.manager : row.runtime) +
                "\nChanges may interrupt workloads. Container stop and restart may force-stop " +
                "after a 10-second grace period. Existing permissions apply.");
            var controls = new Gtk.Box (Gtk.Orientation.VERTICAL, 8);
            var action = new Gtk.DropDown.from_strings (actions);
            var persistent = new Gtk.CheckButton.with_label ("Persistent unit-file change");
            persistent.visible = service;
            persistent.sensitive = false;
            action.notify["selected"].connect (() => {
                persistent.sensitive = service && action.selected >= 5;
                if (!persistent.sensitive) {
                    persistent.active = false;
                }
            });
            controls.append (action);
            controls.append (persistent);
            dialog.extra_child = controls;
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("apply", "Apply");
            dialog.default_response = "cancel";
            dialog.close_response = "cancel";
            dialog.set_response_appearance ("apply", Adw.ResponseAppearance.DESTRUCTIVE);
            managing = true;
            provider.sensitive = false;
            update_management ();
            dialog.response.connect ((response) => {
                if (response == "apply" && get_mapped () && action.selected < actions.length) {
                    string[] argv = { SYSTEM_HELPER, service ? "service-control" : "runtime-control",
                        "--yes", "--target=" + row.target, "--identity=" + row.identity,
                        "--action=" + actions[action.selected] };
                    if (service && row.manager == "user") {
                        argv += "--user";
                    }
                    if (service && persistent.active) {
                        argv += "--persistent";
                    }
                    if (!service) {
                        argv += "--runtime=" + row.runtime;
                    }
                    manage.begin (argv);
                } else {
                    managing = false;
                    provider.sensitive = true;
                    update_management ();
                }
            });
            dialog.present ();
        }

        /** Runs one confirmed mutation without retrying or implying cancellation rolls it back. */
        private async void manage (string[] argv) {
            status.label = "Requesting local management operation…";
            try {
                var child = new Subprocess.newv (argv,
                    SubprocessFlags.STDOUT_PIPE | SubprocessFlags.STDERR_PIPE);
                string? output;
                string? errors;
                yield child.communicate_utf8_async (null, null, out output, out errors);
                if (!child.get_successful ()) {
                    throw new IOError.FAILED (errors ?? "Operation unconfirmed; refresh state");
                }
                status.label = "Command completed. Refresh to verify effective state.";
            } catch (Error error) {
                status.label = "Operation failed or unconfirmed: " + error.message;
            } finally {
                records.remove_all ();
                managing = false;
                provider.sensitive = true;
                update_management ();
            }
        }

        /** Clears staged identities when the provider or authorization scope changes. */
        private void reset_pins () {
            pinned_series = {};
            pinned_keys = {};
            pinned_names = {};
            pinned_unit = "";
            plotting_pins = false;
            pinned_label.label = "No comparison series selected.";
        }

        /** Finds an exact staged key without comparing formatted metric values. */
        private int pinned_index (string key) {
            for (int index = 0; index < pinned_keys.length; index++) {
                if (pinned_keys[index] == key) {
                    return index;
                }
            }
            return -1;
        }

        /** Stages an exact series using JSON serialization rather than delimiter parsing. */
        private void toggle_pin () {
            var row = selection.get_selected_item () as SystemObservationRow;
            if (row == null || row.history_key == "") {
                return;
            }
            int existing = pinned_index (row.history_key);
            if (existing >= 0) {
                string[] keys = {};
                string[] values = {};
                string[] names = {};
                for (int index = 0; index < pinned_keys.length; index++) {
                    if (index != existing) {
                        keys += pinned_keys[index];
                        values += pinned_series[index];
                        names += pinned_names[index];
                    }
                }
                pinned_keys = keys;
                pinned_series = values;
                pinned_names = names;
                if (values.length == 0) {
                    pinned_unit = "";
                }
            } else {
                if (pinned_series.length >= 4 || (pinned_series.length > 0 &&
                    pinned_unit != row.get_cell (3))) {
                    status.label = "Choose up to four distinct series with the same source unit.";
                    return;
                }
                var builder = new Json.Builder ();
                builder.begin_array ();
                foreach (var value in new string[] { row.get_cell (0), row.get_cell (1),
                    row.identity, row.get_cell (3) }) {
                    builder.add_string_value (value);
                }
                builder.end_array ();
                var generator = new Json.Generator ();
                generator.set_root (builder.get_root ());
                pinned_series += generator.to_data (null);
                pinned_keys += row.history_key;
                pinned_names += "%s · %s · %s [%s]".printf (row.get_cell (0),
                    row.get_cell (1), row.identity, row.get_cell (3));
                pinned_unit = row.get_cell (3);
            }
            var description = new StringBuilder ("Selected comparison series:\n");
            foreach (var value in pinned_names) {
                description.append (value + "\n");
            }
            pinned_label.label = pinned_series.length > 0 ? description.str :
                "No comparison series selected.";
            // The chart is stale until the new selection is explicitly loaded.
            if (plotting_pins) {
                plotting_pins = false;
                selected_series = {};
                chart.clear ();
                status.label = "Comparison changed; select Plot comparison to load it.";
            }
            update_chart ();
        }

        /** Plots only selected compatible series using the currently returned buckets. */
        private void update_chart () {
            all_series.sensitive = selected_series.length == 4 || plotting_pins;
            plot_pins.sensitive = pinned_series.length > 0;
            clear_pins.sensitive = pinned_series.length > 0;
            pin_series.sensitive = false;
            plot_series.sensitive = false;
            if (!chart_controls.visible) {
                return;
            }
            var row = selection.get_selected_item () as SystemObservationRow;
            int[] hours = { 1, 24, 168, 2160, 8760 };
            if (row == null || history_period.selected >= hours.length) {
                chart.clear ();
                return;
            }
            plot_series.sensitive = row.history_key != "" && selected_series.length == 0 && !plotting_pins;
            int existing = pinned_index (row.history_key);
            pin_series.label = existing >= 0 ? "Remove selected series" : "Add selected series";
            pin_series.sensitive = row.history_key != "" && !plotting_pins && (existing >= 0 ||
                (pinned_series.length < 4 && (pinned_series.length == 0 || pinned_unit == row.get_cell (3))));
            compare_series.sensitive = selected_series.length == 0 && !plotting_pins;
            chart.show_series (records, row, hours[history_period.selected],
                plotting_pins || (compare_series.active && selected_series.length == 0));
        }

        /** Confirms a personal-only edit before sending bounded JSON to the helper. */
        private void confirm_health_save () {
            if (reader != null || managing || provider.selected != 15) {
                return;
            }
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window,
                "Save personal health rules?", "Validated rules replace the personal configuration. " +
                "The monitoring service applies them during its next collection cycle.");
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("save", "Save");
            dialog.default_response = "cancel";
            dialog.close_response = "cancel";
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            dialog.response.connect ((response) => {
                if (response == "save" && get_mapped () && provider.selected == 15 &&
                    reader == null && !managing) {
                    save_configuration.begin (health_text.buffer.text);
                }
            });
            dialog.present ();
        }

        /** Saves through the shared validator without privileged file access. */
        private async void save_configuration (string content) {
            if (content.length > 65536) {
                status.label = "Health configuration exceeds 64 KiB.";
                return;
            }
            managing = true;
            provider.sensitive = false;
            save_health.sensitive = false;
            try {
                string[] argv = { SYSTEM_HELPER, "health-config-save", "--yes" };
                var child = new Subprocess.newv (argv, SubprocessFlags.STDIN_PIPE |
                    SubprocessFlags.STDOUT_PIPE | SubprocessFlags.STDERR_PIPE);
                string? output;
                string? errors;
                yield child.communicate_utf8_async (content, null, out output, out errors);
                if (!child.get_successful ()) {
                    throw new IOError.FAILED (errors ?? "Configuration not saved");
                }
                status.label = "Personal configuration saved.";
            } catch (Error error) {
                status.label = error.message;
            } finally {
                managing = false;
                provider.sensitive = true;
                save_health.sensitive = true;
            }
        }

        /** Runs the bounded helper asynchronously and publishes a matching complete response. */
        private async void query () {
            uint request = ++generation;
            string kind = KINDS[provider.selected];
            bool exact_series = selected_series.length == 4 &&
                (kind == "system-history" || kind == "system-availability");
            bool comparison = plotting_pins && pinned_series.length > 0 &&
                (kind == "system-history" || kind == "system-availability");
            string[] argv = { SYSTEM_HELPER, kind, "--limit", exact_series || comparison ? "20000" : "4096",
                "--search=" + search.text };
            if (exact_series) {
                string[] keys = { "resource", "metric", "identity", "unit" };
                for (uint index = 0; index < keys.length; index++) {
                    argv += "--series-" + keys[index] + "=" + selected_series[index];
                }
            }
            if (comparison) {
                foreach (var value in pinned_series) {
                    argv += "--compare-series=" + value;
                }
            }
            if (provider.selected == 19) {
                argv += "--retained";
            }
            next_after = "";
            first_page.sensitive = next_page.sensitive = false;
            if ((kind == "service-details" || kind == "timers" || kind == "connections" ||
                kind == "namespaces" || kind == "containers" || kind == "proportional-memory") && page_after != "") {
                argv += "--after=" + page_after;
            }
            if (kind == "numa") {
                var pid = perf_target.text.strip ();
                var ticks = perf_ticks.text.strip ();
                if ((pid == "") != (ticks == "")) {
                    status.label = "Enter both PID and observed start ticks, or leave both empty for host NUMA.";
                    return;
                }
                if (pid != "") {
                    argv += "--numa-pid=" + pid;
                    argv += "--numa-start-ticks=" + ticks;
                }
            }
            if (kind == "hardware-counters" && perf_scope.selected > 0) {
                string[] options = { "", "--perf-pid=", "--perf-cpu=", "--perf-cgroup=" };
                if (perf_scope.selected >= options.length || perf_target.text.strip () == "" ||
                    (perf_scope.selected == 1 && perf_ticks.text.strip () == "")) {
                    status.label = "Enter an exact hardware target before collecting.";
                    return;
                }
                argv += options[perf_scope.selected] + perf_target.text.strip ();
                if (perf_scope.selected == 1) {
                    argv += "--perf-start-ticks=" + perf_ticks.text.strip ();
                }
            }
            if (kind == "proportional-memory") {
                string[] groups = { "uid", "workload", "service", "application",
                    "desktop-application" };
                if (pss_group.selected < groups.length) {
                    argv += "--group-by=" + groups[pss_group.selected];
                }
                if (pss_uid.text.strip () != "") {
                    argv += "--pss-uid=" + pss_uid.text.strip ();
                }
                if (pss_cgroup.text.strip () != "") {
                    argv += "--cgroup=" + pss_cgroup.text.strip ();
                }
            }
            if (kind == "containers" && runtime_queries.active) {
                string[] adapters = { "", "docker", "docker-rootless", "podman", "libvirt-system",
                    "libvirt-session", "nspawn", "containerd" };
                if (runtime_target.selected > 0 && runtime_target.selected < adapters.length) {
                    argv += "--runtime=" + adapters[runtime_target.selected];
                }
            }
            if (kind == "connections") {
                if (namespace_target.text.strip () != "") {
                    argv += "--namespace=" + namespace_target.text.strip ();
                }
                if (listening.active) {
                    argv += "--listening";
                }
                if (namespaces.active) {
                    argv += "--all-namespaces";
                }
            }
            if ((kind == "accelerators" && vendor.active) ||
                (kind == "containers" && runtime_queries.active)) {
                argv += "--vendor";
            }
            if ((kind == "service-details" || kind == "timers" || kind == "jobs") &&
                user_manager.active) {
                argv += "--user";
            }
            if (kind == "system-history" || kind == "system-events" ||
                kind == "system-availability" || kind == "metrics") {
                int[] hours = { 1, 24, 168, 2160, 8760 };
                int[] resolutions = { 5, 60, 900, 3600 };
                if (history_period.selected >= hours.length ||
                    history_resolution.selected >= resolutions.length) {
                    return;
                }
                argv += "--scope";
                argv += history_scope.selected == 1 ? "system" : "personal";
                argv += "--since-hours";
                argv += hours[history_period.selected].to_string ();
                argv += "--resolution";
                argv += resolutions[history_resolution.selected].to_string ();
                if (kind == "system-history" && history_weighted.active &&
                    history_resolution.selected > 0) {
                    argv += "--time-weighted";
                }
            }
            if (kind == "system-diagnostics" && journal.active) {
                argv += "--journal";
            }
            status.label = "Collecting observations…";
            save_health.sensitive = false;
            cancel_button.sensitive = true;
            manage_button.sensitive = false;
            uint deadline_id = 0;
            bool timed_out = false;
            try {
                var child = new Subprocess.newv (argv,
                    SubprocessFlags.STDOUT_PIPE | SubprocessFlags.STDERR_PIPE);
                reader = child;
                deadline_id = Timeout.add_seconds (20, () => {
                    deadline_id = 0;
                    timed_out = true;
                    child.force_exit ();
                    return Source.REMOVE;
                });
                string? output;
                string? errors;
                yield child.communicate_utf8_async (null, null, out output, out errors);
                if (request != generation || !get_mapped ()) {
                    return;
                }
                if (timed_out || !child.get_successful () || output == null) {
                    throw new IOError.FAILED (timed_out ? "Collection deadline exceeded" :
                        (errors ?? "Collection failed"));
                }
                var parser = new Json.Parser ();
                parser.load_from_data (output);
                unowned Json.Object root = parser.get_root ().get_object ();
                if (root.get_int_member ("schema_version") != 1 ||
                    root.get_string_member ("kind") != kind) {
                    throw new IOError.INVALID_DATA ("Unsupported observation snapshot");
                }
                if (root.has_member ("next_after") && !root.get_null_member ("next_after")) {
                    next_after = root.get_string_member ("next_after");
                }
                unowned Json.Array rows = root.get_array_member ("rows");
                records.remove_all ();
                chart.clear ();
                if (kind == "health-config" && rows.get_length () == 1) {
                    health_text.buffer.text = rows.get_object_element (0).get_string_member ("value");
                    rule_editor.reload ();
                    save_health.sensitive = true;
                }
                for (uint index = 0; index < rows.get_length (); index++) {
                    records.append (new SystemObservationRow (rows.get_object_element (index),
                        kind == "connections", settings.get_boolean ("decimal-units"),
                        settings.get_boolean ("network-bits")));
                }
                if ((exact_series || comparison) && records.get_n_items () > 0) {
                    selection.selected = 0;
                }
                update_chart ();
                int64 observed_us = root.get_int_member ("observed_realtime_us");
                var stamp = new DateTime.from_unix_local (observed_us / 1000000);
                bool partial = root.has_member ("coverage_incomplete") &&
                    root.get_boolean_member ("coverage_incomplete");
                status.label = "%u observations · Query completed %s%s%s · %s".printf (
                    rows.get_length (), stamp.format ("%Y-%m-%d %H:%M:%S"),
                    next_after == "" ? "" : " · More pages available",
                    partial ? " · Partial coverage" : "",
                    root.get_string_member ("warning"));
            } catch (Error error) {
                if (request == generation) {
                    records.remove_all ();
                    chart.clear ();
                    status.label = error.message;
                }
            } finally {
                if (deadline_id != 0) {
                    Source.remove (deadline_id);
                }
                reader = null;
                cancel_button.sensitive = false;
                first_page.sensitive = page_after != "";
                next_page.sensitive = next_after != "";
                update_management ();
                if (pending && get_mapped ()) {
                    pending = false;
                    refresh ();
                }
            }
        }
    }
}
