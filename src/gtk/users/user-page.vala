namespace Processes {
    /** Controls login-manager collection, expandable user views and confirmed session actions. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/user-page.ui")]
    internal sealed class UserPage : Gtk.Box {
        /** Poll interval in seconds while the page is visible. */
        private const uint REFRESH_SECONDS = 5;
        /** Requests navigation to an observed process lifetime. */
        public signal void inspect_requested (ProcessIdentity identity);
        /** Filters user, session and process records. */
        [GtkChild]
        private unowned Gtk.SearchEntry search;
        /** Selects the numeric or name sort key. */
        [GtkChild]
        private unowned Gtk.DropDown sort_column;
        /** Reverses the selected sort order. */
        [GtkChild]
        private unowned Gtk.ToggleButton descending;
        /** Displays the hierarchical resource table. */
        [GtkChild]
        private unowned Gtk.ColumnView user_view;
        /** Controls the visibility of optional administrative columns. */
        [GtkChild]
        private unowned Gtk.MenuButton columns_button;
        /** Requests a fresh scan. */
        [GtkChild]
        private unowned Gtk.Button refresh_button;
        /** Expands or collapses the selected user or session. */
        [GtkChild]
        private unowned Gtk.Button expand_button;
        /** Opens login metadata for the selected record. */
        [GtkChild]
        private unowned Gtk.Button properties_button;
        /** Navigates to the selected process or session leader. */
        [GtkChild]
        private unowned Gtk.Button process_button;
        /** Selects the allowlisted login operation. */
        [GtkChild]
        private unowned Gtk.DropDown operation;
        /** Requests confirmation for the selected operation. */
        [GtkChild]
        private unowned Gtk.Button apply_button;
        /** Reports collection and operation state. */
        [GtkChild]
        private unowned Gtk.Label status;
        /** Presents and restores the table model. */
        private UserTable table;
        /** Most recent snapshot, immutable after publication. */
        private UserSnapshot? snapshot;
        /** Cancels the single outstanding read. */
        private Cancellable? scan_request;
        /** Generation invalidates reads after navigation and mutations. */
        private uint generation;
        /** Owned timer removed when the page unmaps. */
        private uint timer_id;
        /** Earliest scheduled collection following a slow observation. */
        private int64 next_automatic_us;
        /** Prevents simultaneous destructive requests. */
        private bool action_busy;
        /** Retains the last action outcome across refreshes. */
        private string action_status = "";
        /** Fixed action tokens shared by control validation and confirmation. */
        private const string[] ACTIONS = { "lock", "activate", "terminate", "terminate-user" };

        /** Shared process snapshots avoid a second scan when switching pages. */
        private SnapshotCoordinator coordinator;

        /** Initializes the page without contacting logind until mapped. */
        public UserPage (Settings? settings = null, SnapshotCoordinator? coordinator = null) {
            Object ();
            this.coordinator = coordinator ?? new SnapshotCoordinator (true);
            table = new UserTable (user_view, settings);
            table.configure_columns (columns_button);
            search.search_changed.connect (rebuild);
            sort_column.notify["selected"].connect (rebuild);
            descending.toggled.connect (rebuild);
            refresh_button.clicked.connect (refresh);
            expand_button.clicked.connect (() => {
                var record = table.selected ();
                if (record != null) {
                    activate_row (record);
                }
            });
            user_view.activate.connect ((position) => {
                var record = table.at (position);
                if (record != null) {
                    activate_row (record);
                }
            });
            properties_button.clicked.connect (show_properties);
            process_button.clicked.connect (() => {
                var identity = selected_identity ();
                if (identity != null) {
                    inspect_requested (identity);
                }
            });
            apply_button.clicked.connect (confirm_action);
            operation.notify["selected"].connect (update_controls);
            var selection = (Gtk.SingleSelection) user_view.model;
            selection.notify["selected-item"].connect (update_controls);
            update_controls ();
        }

        /** Starts mapped-only sampling. */
        public override void map () {
            base.map ();
            generation++;
            refresh ();
            timer_id = Timeout.add_seconds (REFRESH_SECONDS, () => {
                if (get_monotonic_time () >= next_automatic_us) {
                    refresh ();
                }
                return Source.CONTINUE;
            });
        }

        /** Stops polling and invalidates unfinished reads without retrying submitted actions. */
        public override void unmap () {
            table.save_layout ();
            generation++;
            if (timer_id != 0) {
                Source.remove (timer_id);
                timer_id = 0;
            }
            scan_request?.cancel ();
            snapshot = null;
            rebuild ();
            base.unmap ();
        }

        /** Collects logind and procfs off the GTK thread and publishes only current results. */
        private void refresh () {
            if (!get_mapped () || scan_request != null || action_busy) {
                return;
            }
            int64 started_us = get_monotonic_time ();
            var request = new Cancellable ();
            scan_request = request;
            uint requested_generation = generation;
            var previous = snapshot;
            if (previous == null) {
                status.label = "Reading login manager…";
            }
            new Thread<void*> ("user-sampler", () => {
                UserSnapshot? result = null;
                string failure = "";
                try {
                    try {
                        result = new LogindClient (request).collect (request);
                    } catch (Error error) {
                        request.set_error_if_cancelled ();
                        result = new UserSnapshot ();
                        result.warning = "Login manager unavailable: " + error.message;
                    }
                    try {
                        var scan = coordinator.collect_processes (request);
                        result.account (scan);
                    } catch (Error error) {
                        request.set_error_if_cancelled ();
                        result.warning += " · Process accounting unavailable: " + error.message;
                    }
                } catch (Error error) {
                    result = null;
                    failure = error.message;
                }
                Idle.add (() => {
                    scan_request = null;
                    next_automatic_us = get_monotonic_time () + int64.min (30000000,
                        2 * (get_monotonic_time () - started_us));
                    if (requested_generation == generation && !request.is_cancelled () &&
                        get_mapped ()) {
                        snapshot = result;
                        rebuild ();
                        status.label = result == null ? "Login manager unavailable: " + failure :
                            "%u users · %u sessions".printf (result.users.size (),
                                result.sessions.size ()) +
                            (result.warning == "" ? "" : " · " + result.warning);
                        if (action_status != "") {
                            status.label += " · " + action_status;
                        }
                    } else if (get_mapped ()) {
                        refresh ();
                    }
                    return Source.REMOVE;
                });
                return null;
            });
        }

        /** Rebuilds visible rows without reading the system bus. */
        private void rebuild () {
            table.replace (snapshot, search.text, sort_column.selected, descending.active);
            update_controls ();
        }

        /** Resolves the selected process or observed session leader without guessing a lifetime. */
        private ProcessIdentity? selected_identity () {
            var record = table.selected ();
            if (record == null) {
                return null;
            }
            if (record.process != null) {
                return record.process.record.identity;
            }
            for (uint index = 0; index < record.processes.length; index++) {
                var sample = record.processes.get (index);
                if (record.leader > 0 && (uint) sample.record.identity.pid == record.leader) {
                    return sample.record.identity;
                }
            }
            return null;
        }

        /** Enables only valid operations for the selected login identity. */
        private void update_controls () {
            var record = table.selected ();
            bool group = record != null && record.process == null;
            expand_button.sensitive = group && search.text.strip () == "";
            expand_button.label = group && table.is_expanded (record) ? "Collapse" : "Expand";
            properties_button.sensitive = group;
            process_button.sensitive = selected_identity () != null;
            apply_button.sensitive = group && !action_busy && operation.selected < ACTIONS.length &&
                record.allows (ACTIONS[operation.selected]);
            operation.sensitive = !action_busy;
        }

        /** Expands group rows and navigates process leaves to the Details page. */
        private void activate_row (UserRecord record) {
            if (record.process != null) {
                inspect_requested (record.process.record.identity);
                return;
            }
            if (search.text.strip () == "") {
                table.toggle (record);
                rebuild ();
            }
        }

        /** Shows selected user or session properties from the current snapshot. */
        private void show_properties () {
            var record = table.selected ();
            if (record == null || record.process != null) {
                return;
            }
            string body = "UID: %u\nSession: %s\nState: %s\nLogin: %s\nLeader PID: %s\n".printf (
                record.uid, record.session == "" ? "All" : record.session, record.state,
                record.login_text (), record.leader == 0 ? "—" : record.leader.to_string ()) +
                record.description + "\nScope: " + record.scope +
                "\nVisible processes: " +
                (record.accounted ? record.processes.length.to_string () : "—");
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, record.name, body);
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            dialog.add_response ("close", "Close");
            dialog.close_response = "close";
            dialog.present ();
        }

        /** Confirms the exact operation and target, including potentially lost unsaved work. */
        private void confirm_action () {
            var record = table.selected ();
            uint index = operation.selected;
            if (record == null || action_busy || index >= ACTIONS.length ||
                !record.allows (ACTIONS[index])) {
                return;
            }
            string action = ACTIONS[index];
            string[] labels = { "Lock session", "Activate session", "Terminate session",
                "Sign out user" };
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, labels[index] + "?",
                "%s (UID %u)%s\n%s".printf (record.name, record.uid,
                    record.session == "" ? " · All sessions and user processes" :
                        " · Session " + record.session,
                    index >= 2 ? "Unsaved work may be lost, including your own session." :
                    "Availability and permission depend on logind and the desktop session."));
            var authorize = new Gtk.CheckButton.with_label ("Allow interactive authorization");
            dialog.extra_child = authorize;
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("apply", labels[index]);
            if (index >= 2) {
                dialog.set_response_appearance ("apply", Adw.ResponseAppearance.DESTRUCTIVE);
            }
            dialog.default_response = "cancel";
            dialog.close_response = "cancel";
            action_busy = true;
            update_controls ();
            dialog.response.connect ((response) => {
                if (response == "apply" && get_mapped ()) {
                    apply_action (record, action, authorize.active);
                } else {
                    action_busy = false;
                    update_controls ();
                }
            });
            dialog.present ();
        }

        /** Executes one confirmed action off-thread and never retries an uncertain response. */
        private void apply_action (UserRecord target, string action, bool authorize) {
            generation++;
            scan_request?.cancel ();
            status.label = "Requesting " + action + "…";
            new Thread<void*> ("login-action", () => {
                string outcome;
                try {
                    new LogindClient ().perform (target, action, authorize);
                    outcome = "Request accepted; actual session state will refresh.";
                } catch (Error error) {
                    outcome = "Request not confirmed: " + error.message;
                }
                Idle.add (() => {
                    action_busy = false;
                    action_status = target.name + ": " + outcome;
                    update_controls ();
                    if (get_mapped ()) {
                        status.label = action_status;
                        refresh ();
                    }
                    return Source.REMOVE;
                });
                return null;
            });
        }
    }
}
