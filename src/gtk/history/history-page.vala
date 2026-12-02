namespace Processes {
    /** Presents persistent current-user history and explicitly authorized collection controls. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/history-page.ui")]
    internal sealed class HistoryPage : Gtk.Box {
        /** UTC calendar-day periods shared with the command protocol. */
        private const int[] PERIODS = { 1, 7, 30, 90, 0 };
        /** Supported retention policy choices. */
        private const int[] RETENTION = { 7, 30, 90, 365 };
        /** Filters locally without requerying the database. */
        [GtkChild]
        private unowned Gtk.SearchEntry search;
        /** Selects the queried period. */
        [GtkChild]
        private unowned Gtk.DropDown period;
        /** Selects the ordering metric. */
        [GtkChild]
        private unowned Gtk.DropDown sort_column;
        /** Reverses ordering. */
        [GtkChild]
        private unowned Gtk.ToggleButton descending;
        /** Selects a retention policy to apply explicitly. */
        [GtkChild]
        private unowned Gtk.DropDown retention;
        /** Displays historical rows. */
        [GtkChild]
        private unowned Gtk.ColumnView history_view;
        /** Controls the visibility of optional administrative columns. */
        [GtkChild]
        private unowned Gtk.MenuButton columns_button;
        /** Requests a new report. */
        [GtkChild]
        private unowned Gtk.Button refresh_button;
        /** Explicitly starts and enables the collector. */
        [GtkChild]
        private unowned Gtk.Button enable_button;
        /** Explicitly stops and disables the collector. */
        [GtkChild]
        private unowned Gtk.Button disable_button;
        /** Persists the selected retention and prunes expired data. */
        [GtkChild]
        private unowned Gtk.Button retention_button;
        /** Clears the entire local history after confirmation. */
        [GtkChild]
        private unowned Gtk.Button reset_button;
        /** Exports the selected reporting period as CSV. */
        [GtkChild]
        private unowned Gtk.Button export_button;
        /** Opens the retained battery and qualified startup report. */
        [GtkChild]
        private unowned Gtk.Button device_history_button;
        /** Opens independent application-unit accounting for the selected period. */
        [GtkChild]
        private unowned Gtk.Button unit_history_button;
        /** Communicates collection state, errors and data limitations. */
        [GtkChild]
        private unowned Gtk.Label status;
        /** Owns row rendering and local ordering. */
        private HistoryTable table;
        /** Most recent successfully decoded report. */
        private HistoryReport? report;
        /** In-flight read cancellation token; mutations are not canceled by navigation. */
        private Cancellable? reading;
        /** Prevents overlapping changes and exports. */
        private bool busy;
        /** Last operation result, retained through the next query. */
        private string outcome = "";

        /** Initializes controls without starting background collection. */
        public HistoryPage (Settings? settings = null) {
            Object ();
            table = new HistoryTable (history_view, settings);
            table.configure_columns (columns_button);
            period.selected = 2;
            sort_column.selected = 1;
            descending.active = true;
            retention.selected = 1;
            search.search_changed.connect (rebuild);
            sort_column.notify["selected"].connect (rebuild);
            descending.toggled.connect (rebuild);
            period.notify["selected"].connect (() => {
                reading?.cancel ();
                report = null;
                rebuild ();
                refresh ();
            });
            refresh_button.clicked.connect (refresh);
            enable_button.clicked.connect (() => confirm ("enable", 0,
                "Enable application history?", "Processes will record your application resource " +
                "usage and available battery/startup observations in private local storage. Collection " +
                "continues while your systemd user manager is running."));
            disable_button.clicked.connect (() => mutate ("disable", 0));
            retention_button.clicked.connect (() => confirm ("retention",
                RETENTION[retention.selected], "Apply retention?",
                "Records outside the chosen retention period will be deleted."));
            reset_button.clicked.connect (() => confirm ("reset", 0, "Reset retained history?",
                "All retained application, application-unit, battery and startup observations will be deleted. Active collection will continue."));
            export_button.clicked.connect (export_report);
            device_history_button.clicked.connect (show_device_history);
            unit_history_button.clicked.connect (show_unit_history);
            update_controls ();
        }

        /** Refreshes on entry; sampling is owned by the independent service. */
        public override void map () {
            base.map ();
            refresh ();
        }

        /** Cancels reads on navigation without attempting to roll back approved changes. */
        public override void unmap () {
            table.save_layout ();
            reading?.cancel ();
            report = null;
            rebuild ();
            base.unmap ();
        }

        /** Reads the selected period on a worker and discards canceled or superseded results. */
        private void refresh () {
            if (!get_mapped () || reading != null || busy) {
                return;
            }
            var request = new Cancellable ();
            reading = request;
            int days = PERIODS[period.selected];
            status.label = "Reading application history…";
            update_controls ();
            new Thread<void*> ("history-report", () => {
                string output = "";
                string failure = "";
                try {
                    output = HistoryClient.run ("report", days, request);
                } catch (Error error) {
                    failure = error.message;
                }
                Idle.add (() => {
                    reading = null;
                    if (get_mapped () && !request.is_cancelled () &&
                        days == PERIODS[period.selected]) {
                        try {
                            if (failure != "") {
                                throw new IOError.FAILED (failure);
                            }
                            report = new HistoryReport (output);
                            publish ();
                        } catch (Error error) {
                            report = null;
                            status.label = "History unavailable: " + error.message;
                        }
                        rebuild ();
                    } else if (get_mapped ()) {
                        refresh ();
                    }
                    update_controls ();
                    return Source.REMOVE;
                });
                return null;
            });
        }

        /** Publishes service and coverage information and the saved retention choice. */
        private void publish () {
            if (report == null) {
                return;
            }
            for (uint index = 0; index < RETENTION.length; index++) {
                if (RETENTION[index] == report.retention) {
                    retention.selected = index;
                    break;
                }
            }
            string last = "No samples yet";
            if (report.last_sample > 0) {
                var date = new DateTime.from_unix_local (report.last_sample);
                last = "Last sample: " + date.format ("%Y-%m-%d %H:%M:%S");
            }
            status.label = "%u applications · %s · %s".printf (report.rows.get_n_items (),
                report.service, last);
            if (report.truncated) {
                status.label += " · Report limited; select a shorter period for export.";
            }
            if (outcome != "") {
                status.label += " · " + outcome;
            }
        }

        /** Updates the table using only the current immutable report. */
        private void rebuild () {
            table.replace (report, search.text, sort_column.selected, descending.active);
        }

        /** Prevents overlapping operations while preserving recovery from a failed read. */
        private void update_controls () {
            bool ready = reading == null && !busy;
            refresh_button.sensitive = ready;
            enable_button.sensitive = ready;
            disable_button.sensitive = ready;
            retention_button.sensitive = ready && report != null;
            reset_button.sensitive = ready && report != null;
            export_button.sensitive = ready && report != null && !report.truncated;
            device_history_button.sensitive = ready;
            unit_history_button.sensitive = ready;
            period.sensitive = !busy;
        }

        /** Reads the selected device history asynchronously and displays a selectable battery graph and text. */
        private void show_device_history () {
            if (busy || reading != null) {
                return;
            }
            busy = true;
            int days = PERIODS[period.selected];
            update_controls ();
            new Thread<void*> ("device-history", () => {
                string output;
                string series = "";
                try {
                    output = HistoryClient.run ("devices", days, null);
                    series = HistoryClient.run ("battery-series", days, null);
                } catch (Error error) {
                    output = "History unavailable: " + error.message;
                }
                Idle.add (() => {
                    busy = false;
                    update_controls ();
                    if (get_mapped ()) {
                        var dialog = new Adw.MessageDialog (get_root () as Gtk.Window,
                            "Battery and startup history", null);
                        var scroll = new Gtk.ScrolledWindow ();
                        scroll.min_content_width = 600;
                        scroll.min_content_height = 340;
                        var view = new Gtk.TextView ();
                        view.editable = false;
                        view.cursor_visible = false;
                        view.wrap_mode = Gtk.WrapMode.WORD_CHAR;
                        view.buffer.text = output;
                        scroll.child = view;
                        var content = new Gtk.Box (Gtk.Orientation.VERTICAL, 8);
                        content.append (new BatteryHistoryChart (series));
                        content.append (scroll);
                        dialog.extra_child = content;
                        dialog.add_response ("close", "Close");
                        dialog.close_response = "close";
                        dialog.destroy_with_parent = true;
                        dialog.present ();
                    }
                    return Source.REMOVE;
                });
                return null;
            });
        }

        /** Reads the independent unit report off the GTK thread without changing collection. */
        private void show_unit_history () {
            if (busy || reading != null) {
                return;
            }
            busy = true;
            int days = PERIODS[period.selected];
            update_controls ();
            new Thread<void*> ("unit-history", () => {
                string output;
                try {
                    output = HistoryClient.run ("unit-report-text", days, null);
                } catch (Error error) {
                    output = "History unavailable: " + error.message;
                }
                Idle.add (() => {
                    busy = false;
                    update_controls ();
                    if (get_mapped ()) {
                        var dialog = new Adw.MessageDialog (get_root () as Gtk.Window,
                            "Application unit history", null);
                        var scroll = new Gtk.ScrolledWindow ();
                        scroll.min_content_width = 600;
                        scroll.min_content_height = 340;
                        var view = new Gtk.TextView ();
                        view.editable = false;
                        view.cursor_visible = false;
                        view.wrap_mode = Gtk.WrapMode.WORD_CHAR;
                        view.buffer.text = output;
                        scroll.child = view;
                        dialog.extra_child = scroll;
                        dialog.add_response ("close", "Close");
                        dialog.close_response = "close";
                        dialog.destroy_with_parent = true;
                        dialog.present ();
                    }
                    return Source.REMOVE;
                });
                return null;
            });
        }

        /** Requests explicit confirmation before starting collection or deleting history. */
        private void confirm (string command, int days, string title, string explanation) {
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, title, explanation);
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("apply", "Apply");
            dialog.default_response = "cancel";
            dialog.close_response = "cancel";
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            if (command != "enable") {
                dialog.set_response_appearance ("apply", Adw.ResponseAppearance.DESTRUCTIVE);
            }
            busy = true;
            update_controls ();
            dialog.response.connect ((response) => {
                busy = false;
                if (response == "apply" && get_mapped ()) {
                    mutate (command, days);
                } else {
                    update_controls ();
                }
            });
            dialog.present ();
        }

        /** Executes one approved change and queries the authoritative state afterward. */
        private void mutate (string command, int days) {
            busy = true;
            status.label = "Applying history settings…";
            update_controls ();
            new Thread<void*> ("history-change", () => {
                string result = "History settings updated.";
                try {
                    HistoryClient.run (command, days, null);
                } catch (Error error) {
                    result = error.message;
                }
                Idle.add (() => {
                    busy = false;
                    outcome = result;
                    update_controls ();
                    refresh ();
                    return Source.REMOVE;
                });
                return null;
            });
        }

        /** Exports a fresh snapshot to a user-selected destination without shell evaluation. */
        private void export_report () {
            var chooser = new Gtk.FileChooserNative ("Export application history",
                get_root () as Gtk.Window, Gtk.FileChooserAction.SAVE, "Export", "Cancel");
            chooser.set_current_name ("processes-history.csv");
            int days = PERIODS[period.selected];
            busy = true;
            update_controls ();
            chooser.response.connect ((response) => {
                var destination = chooser.get_file ();
                chooser.destroy ();
                if (response != Gtk.ResponseType.ACCEPT || destination == null) {
                    busy = false;
                    update_controls ();
                    return;
                }
                if (!destination.is_native ()) {
                    busy = false;
                    status.label = "Choose a local file for history export.";
                    update_controls ();
                    return;
                }
                new Thread<void*> ("history-export", () => {
                    string result = "History exported.";
                    try {
                        var csv = HistoryClient.run ("export", days, null);
                        string? etag;
                        destination.replace_contents (csv.data, null, false,
                            FileCreateFlags.PRIVATE | FileCreateFlags.REPLACE_DESTINATION,
                            out etag, null);
                    } catch (Error error) {
                        result = "Export failed: " + error.message;
                    }
                    Idle.add (() => {
                        busy = false;
                        outcome = result;
                        status.label = result;
                        update_controls ();
                        return Source.REMOVE;
                    });
                    return null;
                });
            });
            chooser.show ();
        }
    }
}
