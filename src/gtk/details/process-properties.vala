namespace Processes {
    /** Owns one transient, read-only inspector and its cancellable section requests. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/process-properties.ui")]
    internal sealed class ProcessProperties : Gtk.Window {
        /** Header identifying the immutable target lifetime. */
        [GtkChild]
        private unowned Gtk.Label identity_label;
        /** Selects the inspection category. */
        [GtkChild]
        private unowned Gtk.DropDown section;
        /** Explicitly reloads the selected section, including sensitive environment data. */
        [GtkChild]
        private unowned Gtk.Button refresh_button;
        /** Displays collection state and permission limitations. */
        [GtkChild]
        private unowned Gtk.Label status;
        /** Read-only selectable kernel information; never interprets markup. */
        [GtkChild]
        private unowned Gtk.TextView content;
        /** Plain-text report container for non-tabular sections. */
        [GtkChild]
        private unowned Gtk.ScrolledWindow text_scroll;
        /** Structured table container. */
        [GtkChild]
        private unowned Gtk.ScrolledWindow table_scroll;
        /** Sort and row action toolbar. */
        [GtkChild]
        private unowned Gtk.Box table_controls;
        /** Property records display. */
        [GtkChild]
        private unowned Gtk.ColumnView records_view;
        /** Selects the column to sort. */
        [GtkChild]
        private unowned Gtk.DropDown sort_by;
        /** Reverses the selected ordering. */
        [GtkChild]
        private unowned Gtk.ToggleButton reverse_sort;
        /** Opens a descriptor location or the existing confirmed limit editor. */
        [GtkChild]
        private unowned Gtk.Button record_action;
        /** Owns structured table presentation. */
        private InspectionView table;
        /** Previous matching thread observation for interval utilization. */
        private InspectionTable? previous_threads;
        /** Monotonic completion timestamp of the preceding thread observation. */
        private int64 previous_threads_us;
        /** Lifetime captured from a validated process sample. */
        private ProcessIdentity identity;
        /** Active worker cancellation, invalidated on navigation or close. */
        private Cancellable? active_request;
        /** True when a newer section must be collected after a canceled worker finishes. */
        private bool pending;
        /** Main-context source for visible thread-only refreshes. */
        private uint thread_refresh_id;
        /** Explicit environment consent for this section selection only. */
        private bool environment_allowed;

        /** Creates a transient window without reading any environment variables. */
        public ProcessProperties (Gtk.Window? parent, ProcessIdentity identity, string name) {
            Object (transient_for: parent);
            this.identity = identity;
            table = new InspectionView (records_view, sort_by, reverse_sort);
            record_action.clicked.connect (() => {
                if (section.selected == 3) {
                    var record = table.selected ();
                    if (record != null && Path.is_absolute (record.cell (1)) &&
                        !record.cell (1).has_suffix (" (deleted)")) {
                        reveal_descriptor (record);
                    }
                } else if (section.selected == 8) {
                    new DiagnosticsWindow (this, identity, 5).present ();
                }
            });
            identity_label.label = "%s · PID %d · start ticks %s".printf (name,
                identity.pid, identity.start_time_ticks.to_string ());
            section.notify["selected"].connect (select_section);
            refresh_button.clicked.connect (() => {
                environment_allowed = section.selected == 7;
                reload ();
            });
        }

        /** Rechecks the descriptor on a worker and reveals only the same local target. */
        private void reveal_descriptor (InspectionRecord record) {
            var target = identity;
            var descriptor = record.cell (0);
            var expected = record.cell (1);
            record_action.sensitive = false;
            new Thread<void*> ("descriptor-location", () => {
                string location = "";
                string failure = "";
                try {
                    location = new ProcessInspector ().verify_descriptor (target, descriptor,
                        expected, new Cancellable ());
                } catch (Error error) {
                    failure = error.message;
                }
                Idle.add (() => {
                    record_action.sensitive = true;
                    if (get_mapped () && section.selected == 3) {
                        if (location != "") {
                            DesktopLauncher.reveal_file.begin (this, location);
                        } else {
                            status.label = failure;
                        }
                    }
                    return Source.REMOVE;
                });
                return null;
            });
        }

        /** Loads the initial visible section on presentation. */
        public override void map () {
            base.map ();
            select_section ();
            thread_refresh_id = Timeout.add_seconds (2, () => {
                if (section.selected == 2 && active_request == null) {
                    reload (true);
                }
                return Source.CONTINUE;
            });
        }

        /** Cancels work and clears potentially sensitive text before hiding the window. */
        public override void unmap () {
            if (thread_refresh_id != 0) {
                Source.remove (thread_refresh_id);
                thread_refresh_id = 0;
            }
            pending = false;
            previous_threads = null;
            environment_allowed = false;
            active_request?.cancel ();
            content.buffer.text = "";
            table.clear ();
            base.unmap ();
        }

        /** Invalidates the previous selection; environment always needs explicit consent. */
        private void select_section () {
            environment_allowed = false;
            previous_threads = null;
            reload ();
        }

        /** Schedules one worker at a time, with stale results discarded on the GTK context. */
        private void reload (bool periodic = false) {
            if (!periodic) {
                content.buffer.text = "";
                table.clear ();
            }
            bool structured = InspectionTable.supports (section.selected);
            text_scroll.visible = !structured;
            table_scroll.visible = structured;
            table_controls.visible = structured;
            record_action.visible = section.selected == 3 || section.selected == 8;
            record_action.label = section.selected == 8 ? "Change soft limit…" : "Open file location";
            pending = false;
            active_request?.cancel ();
            if (!get_mapped ()) {
                return;
            }
            if (section.selected == 7 && !environment_allowed) {
                refresh_button.label = "Reveal environment";
                status.label = "Environment values can contain secrets. Reveal only if needed.";
                return;
            }
            refresh_button.label = section.selected == 7 ? "Reveal environment" : "Refresh";
            status.label = "Reading process information…";
            if (active_request != null) {
                pending = true;
                return;
            }
            var request = new Cancellable ();
            active_request = request;
            uint selected = section.selected;
            var target = identity;
            new Thread<void*> ("process-inspector", () => {
                string result = "";
                bool success = false;
                InspectionTable? records = null;
                int64 observed_us = 0;
                try {
                    result = new ProcessInspector ().inspect (target, selected, request);
                    observed_us = get_monotonic_time ();
                    if (InspectionTable.supports (selected)) {
                        records = new InspectionTable (selected, result);
                    }
                    success = true;
                } catch (Error error) {
                    // Do not log kernel data or environment values.
                    result = "Process inspection unavailable: " + error.message;
                }
                Idle.add (() => {
                    active_request = null;
                    if (get_mapped () && !request.is_cancelled () && section.selected == selected) {
                        if (success && records != null) {
                            if (selected == 2) {
                                if (previous_threads != null) {
                                    records.apply_thread_rates (previous_threads,
                                        (observed_us - previous_threads_us) / 1000000.0);
                                }
                                previous_threads = records;
                                previous_threads_us = observed_us;
                            }
                            table.replace (records, periodic);
                        } else {
                            table.clear ();
                            content.buffer.text = success ? result : "";
                        }
                        status.label = success ?
                            "Point-in-time observation · — unavailable · permission and size limits apply" :
                            result;
                        if (records != null && records.warning != "") {
                            status.label += " · " + records.warning;
                        }
                    }
                    if (pending && get_mapped ()) {
                        reload ();
                    }
                    return Source.REMOVE;
                });
                return null;
            });
        }
    }
}
