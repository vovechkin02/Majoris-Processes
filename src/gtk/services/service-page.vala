namespace Processes {
    /** Owns the visible service browser, refresh lifecycle and confirmed manager actions. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/service-page.ui")]
    internal sealed class ServicePage : Gtk.Box {
        /** Refresh cadence while the page is visible; never overlaps scans. */
        private const uint REFRESH_SECONDS = 5;
        /** Navigates to the associated process only with an observed lifetime. */
        public signal void inspect_requested (ProcessIdentity identity);
        /** Navigates to an observed control group in the matching manager. */
        public signal void workload_requested (string path, bool user);
        /** Opens the selected workload. */
        [GtkChild]
        private unowned Gtk.Button workload_button;
        /** Selects system or current-user manager. */
        [GtkChild]
        private unowned Gtk.DropDown scope;
        /** Selects service, all units or an advanced unit category. */
        [GtkChild]
        private unowned Gtk.DropDown type_filter;
        /** Filters displayed names, descriptions and states. */
        [GtkChild]
        private unowned Gtk.SearchEntry search;
        /** Selects the row sort key. */
        [GtkChild]
        private unowned Gtk.DropDown sort_column;
        /** Reverses the row sort direction. */
        [GtkChild]
        private unowned Gtk.ToggleButton descending;
        /** Presents the live service rows. */
        [GtkChild]
        private unowned Gtk.ColumnView service_view;
        /** Controls the visibility of optional administrative columns. */
        [GtkChild]
        private unowned Gtk.MenuButton columns_button;
        /** Refreshes the currently selected manager. */
        [GtkChild]
        private unowned Gtk.Button refresh_button;
        /** Opens properties for the selected service. */
        [GtkChild]
        private unowned Gtk.Button properties_button;
        /** Navigates to Details for the selected main process. */
        [GtkChild]
        private unowned Gtk.Button process_button;
        /** Selects a fixed management operation. */
        [GtkChild]
        private unowned Gtk.DropDown operation;
        /** Opens the confirmation for the selected operation. */
        [GtkChild]
        private unowned Gtk.Button apply_button;
        /** Reports current collection and action state. */
        [GtkChild]
        private unowned Gtk.Label status;
        /** Presentation helper for the column view. */
        private ServiceTable table;
        /** Last completed, immutable snapshot for the selected scope. */
        private ServiceSnapshot? snapshot;
        /** Pending explicit navigation target, consumed after the matching manager refresh. */
        private ServiceRecord? focus_target;
        /** Pending read-only workload navigation, verified against the next snapshot. */
        private string workload_target = "";
        /** Pending exact cgroup path. */
        private string workload_path = "";
        /** Single in-flight collection request. */
        private Cancellable? scan_request;
        /** Invalidates results when the user changes manager or hides the page. */
        private uint generation;
        /** Periodic refresh source, removed on unmap. */
        private uint timer_id;
        /** Earliest scheduled collection following a slow observation. */
        private int64 next_automatic_us;
        /** Prevents overlapping confirmations or manager operations. */
        private bool action_busy;
        /** Retains the latest action result across periodic refreshes. */
        private string action_status = "";

        /** Connects navigation and controls without contacting systemd during construction. */
        public ServicePage () {
            Object ();
            table = new ServiceTable (service_view);
            table.configure_columns (columns_button);
            scope.notify["selected"].connect (change_scope);
            type_filter.notify["selected"].connect (rebuild);
            sort_column.notify["selected"].connect (rebuild);
            descending.toggled.connect (rebuild);
            search.search_changed.connect (rebuild);
            refresh_button.clicked.connect (refresh);
            properties_button.clicked.connect (() => {
                var selected = table.selected ();
                if (selected != null) {
                    open_properties (selected);
                }
            });
            service_view.activate.connect ((position) => {
                var selected = table.at (position);
                if (selected != null) {
                    open_properties (selected);
                }
            });
            process_button.clicked.connect (() => {
                var selected = table.selected ();
                var identity = selected == null ? null : selected.identity;
                if (identity != null) {
                    inspect_requested (identity);
                }
            });
            workload_button.clicked.connect (() => {
                var record = table.selected ();
                if (record != null && record.control_group.has_prefix ("/") && record.control_group != "/") {
                    workload_requested (record.control_group, record.user_scope);
                }
            });
            apply_button.clicked.connect (confirm_action);
            ((Gtk.SingleSelection) service_view.model).notify["selected-item"].connect (update_controls);
            operation.notify["selected"].connect (update_controls);
            update_controls ();
        }

        /** Filters to and selects a previously verified service in its owning manager. */
        public void focus_service (ServiceRecord record) {
            if (action_busy) {
                status.label = "Wait for the current service operation before navigating.";
                return;
            }
            scope.selected = record.user_scope ? 1 : 0;
            type_filter.selected = 0;
            search.text = record.name;
            workload_target = workload_path = "";
            focus_target = record;
            rebuild ();
            refresh ();
        }

        /** Filters the chosen manager to an observed workload name without authorizing actions. */
        public void focus_workload (string unit, string path, bool user) {
            if (action_busy) {
                return;
            }
            scope.selected = user ? 1 : 0;
            type_filter.selected = 0;
            search.text = unit;
            focus_target = null;
            workload_target = unit;
            workload_path = path;
            rebuild ();
            refresh ();
        }

        /** Collects only while this page is mapped. */
        public override void map () {
            base.map ();
            generation++;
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

        /** Cancels reads, but does not pretend to undo an already submitted mutation. */
        public override void unmap () {
            table.save_layout ();
            generation++;
            focus_target = null;
            workload_target = workload_path = "";
            if (timer_id != 0) {
                Source.remove (timer_id);
                timer_id = 0;
            }
            scan_request?.cancel ();
            snapshot = null;
            rebuild ();
            base.unmap ();
        }

        /** Clears the old manager's data and invalidates outstanding reads immediately. */
        private void change_scope () {
            generation++;
            scan_request?.cancel ();
            snapshot = null;
            action_status = "";
            rebuild ();
            status.label = "Waiting for the selected service manager…";
            refresh ();
        }

        /** Collects the selected manager on a worker and publishes only current results. */
        private void refresh () {
            if (!get_mapped () || scan_request != null || action_busy) {
                return;
            }
            int64 started_us = get_monotonic_time ();
            var request = new Cancellable ();
            scan_request = request;
            uint requested_generation = generation;
            bool user_scope = scope.selected == 1;
            var previous = snapshot;
            if (previous == null) {
                status.label = "Reading service manager…";
            }
            new Thread<void*> ("service-sampler", () => {
                ServiceSnapshot? result = null;
                string failure = "";
                try {
                    result = new SystemdClient (user_scope, request).collect (previous, request);
                } catch (Error error) {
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
                        if (result == null) {
                            status.label = "Service manager unavailable: " + failure +
                                (action_status == "" ? "" : " · " + action_status);
                        } else {
                            status.label = "%u units · — unavailable · CPU: one logical core".printf (
                                result.records.size ()) +
                                (result.warning == "" ? "" : " · " + result.warning) +
                                (action_status == "" ? "" : " · " + action_status);
                        }
                    } else if (get_mapped ()) {
                        refresh ();
                    }
                    return Source.REMOVE;
                });
                return null;
            });
        }

        /** Rebuilds the local view without performing another manager query. */
        private void rebuild () {
            table.replace (snapshot, search.text, type_filter.selected, sort_column.selected,
                descending.active);
            if (snapshot != null && workload_target != "") {
                var record = snapshot.records.lookup (workload_target);
                if (record != null && record.control_group == workload_path && table.focus (record)) {
                    workload_target = workload_path = "";
                }
            }
            if (focus_target != null && table.focus (focus_target)) {
                focus_target = null;
            }
            update_controls ();
        }

        /** Keeps controls unavailable when no concrete unit or process is selected. */
        private void update_controls () {
            var selected = table.selected ();
            properties_button.sensitive = selected != null;
            workload_button.sensitive = selected != null && selected.control_group.has_prefix ("/") &&
                selected.control_group != "/";
            process_button.sensitive = selected != null && selected.identity != null;
            apply_button.sensitive = selected != null && !action_busy && operation.selected < 7;
            scope.sensitive = !action_busy;
            operation.sensitive = !action_busy;
        }

        /** Opens a transient on-demand inspection for the selected manager and unit. */
        private void open_properties (ServiceRecord record) {
            var window = new ServiceProperties (get_root () as Gtk.Window, record);
            window.present ();
        }

        /** Requires explicit confirmation, including the exact unit, scope and operation. */
        private void confirm_action () {
            var target = table.selected ();
            string[] operations = { "start", "stop", "restart", "reload", "enable", "disable",
                "reset" };
            string[] labels = { "Start", "Stop", "Restart", "Reload", "Enable", "Disable",
                "Reset failed state" };
            uint index = operation.selected;
            if (target == null || action_busy || index >= operations.length) {
                return;
            }
            string action = operations[index];
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, labels[index] + " unit?",
                target.name + (target.user_scope ? " (User manager)" : " (System manager)") +
                "\nThis operation may affect dependent units, sessions or startup behavior. " +
                "Systemd authorization and unit restrictions apply.");
            var authorize = new Gtk.CheckButton.with_label ("Allow interactive authorization");
            dialog.extra_child = authorize;
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("apply", labels[index]);
            dialog.set_response_appearance ("apply", Adw.ResponseAppearance.DESTRUCTIVE);
            dialog.default_response = "cancel";
            dialog.close_response = "cancel";
            action_busy = true;
            update_controls ();
            dialog.response.connect ((response) => {
                if (response == "apply" && get_mapped ()) {
                    apply_action (target, action, authorize.active);
                } else {
                    action_busy = false;
                    update_controls ();
                }
            });
            dialog.present ();
        }

        /** Runs the confirmed mutation off-thread and refreshes without retrying uncertain jobs. */
        private void apply_action (ServiceRecord target, string action, bool authorize) {
            generation++;
            scan_request?.cancel ();
            status.label = "Requesting " + action + " for " + target.name + "…";
            new Thread<void*> ("service-action", () => {
                string result;
                try {
                    result = new SystemdClient (target.user_scope).perform (target, action,
                        authorize);
                } catch (Error error) {
                    result = "Request not confirmed (may have been submitted): " + error.message;
                }
                Idle.add (() => {
                    action_busy = false;
                    action_status = target.name + ": " + result;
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
