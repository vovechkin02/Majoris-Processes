namespace Processes {
    /** Owns the startup browser, cancellable scans, and confirmed user-only edits. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/startup-page.ui")]
    internal sealed class StartupPage : Gtk.Box {
        /** Matches names, commands, locations and states. */
        [GtkChild]
        private unowned Gtk.SearchEntry search;
        /** Chooses the source category. */
        [GtkChild]
        private unowned Gtk.DropDown scope;
        /** Chooses the ordering metric. */
        [GtkChild]
        private unowned Gtk.DropDown sort_column;
        /** Reverses the ordering without moving unavailable metrics first. */
        [GtkChild]
        private unowned Gtk.ToggleButton descending;
        /** Presents the startup inventory. */
        [GtkChild]
        private unowned Gtk.ColumnView startup_view;
        /** Controls the visibility of optional administrative columns. */
        [GtkChild]
        private unowned Gtk.MenuButton columns_button;
        /** Requests a new bounded inventory. */
        [GtkChild]
        private unowned Gtk.Button refresh_button;
        /** Creates a user desktop entry. */
        [GtkChild]
        private unowned Gtk.Button add_button;
        /** Edits a desktop entry using a user-local override. */
        [GtkChild]
        private unowned Gtk.Button edit_button;
        /** Enables the selected entry. */
        [GtkChild]
        private unowned Gtk.Button enable_button;
        /** Disables the selected entry. */
        [GtkChild]
        private unowned Gtk.Button disable_button;
        /** Removes a user-local desktop file only. */
        [GtkChild]
        private unowned Gtk.Button remove_button;
        /** Opens the executable or configuration directory. */
        [GtkChild]
        private unowned Gtk.Button location_button;
        /** Opens read-only metadata and measurement provenance. */
        [GtkChild]
        private unowned Gtk.Button properties_button;
        /** Reports read, write and measurement limitations. */
        [GtkChild]
        private unowned Gtk.Label status;
        /** Owns sorting and row presentation. */
        private StartupTable table;
        /** Last published inventory, only used on the GTK main context. */
        private StartupSnapshot? snapshot;
        /** Single in-flight scan, canceled on unmap. */
        private Cancellable? scan;
        /** Prevents overlapping mutations and confirmation dialogs. */
        private bool busy;
        /** Preserves the last mutation outcome through subsequent refresh. */
        private string outcome = "";

        /** Connects the template to the local view without filesystem or bus I/O. */
        public StartupPage () {
            Object ();
            table = new StartupTable (startup_view);
            table.configure_columns (columns_button);
            table.selection.notify["selected-item"].connect (update_controls);
            search.search_changed.connect (rebuild);
            scope.notify["selected"].connect (rebuild);
            sort_column.notify["selected"].connect (rebuild);
            descending.toggled.connect (rebuild);
            refresh_button.clicked.connect (refresh);
            add_button.clicked.connect (() => open_editor (null));
            edit_button.clicked.connect (() => open_editor (table.selected ()));
            enable_button.clicked.connect (() => confirm_change ("enable"));
            disable_button.clicked.connect (() => confirm_change ("disable"));
            remove_button.clicked.connect (() => confirm_change ("remove"));
            properties_button.clicked.connect (show_properties);
            location_button.clicked.connect (open_location);
            startup_view.activate.connect ((position) => {
                table.selection.selected = position;
                show_properties ();
            });
            update_controls ();
        }

        /** Refreshes on entry without a persistent background collector. */
        public override void map () {
            base.map ();
            refresh ();
        }

        /** Cancels outstanding reads but does not claim to undo a confirmed write. */
        public override void unmap () {
            table.save_layout ();
            scan?.cancel ();
            snapshot = null;
            rebuild ();
            base.unmap ();
        }

        /** Collects off the GTK thread and discards results for canceled or hidden pages. */
        private void refresh () {
            if (!get_mapped () || scan != null || busy) {
                return;
            }
            var request = new Cancellable ();
            scan = request;
            status.label = "Reading startup configuration…";
            update_controls ();
            new Thread<void*> ("startup-inventory", () => {
                StartupSnapshot? result = null;
                string failure = "";
                try {
                    result = new StartupCatalog ().collect (request);
                } catch (Error error) {
                    failure = error.message;
                }
                Idle.add (() => {
                    scan = null;
                    if (!request.is_cancelled () && get_mapped ()) {
                        snapshot = result;
                        rebuild ();
                        status.label = result == null ? "Startup inventory unavailable: " + failure :
                            "%u entries · Impact: last measured activation, not login-only".printf (
                                result.records.get_n_items ()) +
                            (result.warning == "" ? "" : " · " + result.warning);
                        if (outcome != "") {
                            status.label += " · " + outcome;
                        }
                    } else if (get_mapped ()) {
                        refresh ();
                    }
                    update_controls ();
                    return Source.REMOVE;
                });
                return null;
            });
        }

        /** Applies the selected local scope, search and sort. */
        private void rebuild () {
            table.replace (snapshot, search.text, scope.selected, sort_column.selected,
                descending.active);
            update_controls ();
        }

        /** Only enables mutations supported by the current backend and selection. */
        private void update_controls () {
            var row = table.selected ();
            bool ready = !busy && scan == null;
            refresh_button.sensitive = ready;
            add_button.sensitive = ready && snapshot != null;
            edit_button.sensitive = ready && row != null && row.service == null && row.valid;
            remove_button.sensitive = ready && row != null && row.service == null &&
                row.user_local && row.digest != "";
            enable_button.sensitive = ready && row != null &&
                StartupCatalog.can_set_enabled (row, true);
            disable_button.sensitive = ready && row != null &&
                StartupCatalog.can_set_enabled (row, false);
            properties_button.sensitive = row != null;
            location_button.sensitive = row != null && row.path != "";
        }

        /** Displays plain-text metadata, including measurement provenance and fallback semantics. */
        private void show_properties () {
            var row = table.selected ();
            if (row == null) {
                return;
            }
            var description = "Identifier: " + row.id + "\nStatus: " + row.status +
                "\nConfiguration: " + row.path + "\nCommand: " + row.command +
                "\nStartup impact: " + row.impact () + "\nMeasurement: " + row.measurement;
            if (row.activation_us != uint64.MAX) {
                description += "\nActivation time: %.3f s".printf (row.activation_us / 1e6);
            }
            if (row.has_fallback) {
                description += "\nA lower-priority desktop entry also exists.";
            }
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, row.name, description);
            dialog.add_response ("close", "Close");
            dialog.close_response = "close";
            dialog.present ();
        }

        /** Resolves the executable on a worker, falling back to the configuration directory. */
        private void open_location () {
            var row = table.selected ();
            if (row == null) {
                return;
            }
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, "Open location",
                "Choose which directory to open for " + row.name + ".");
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("config", "Configuration");
            if (row.command != "") {
                dialog.add_response ("exec", "Executable");
            }
            dialog.close_response = "cancel";
            dialog.response.connect ((response) => {
                if (response == "config" || response == "exec") {
                    new Thread<void*> ("startup-location", () => {
                        string? path = response == "config" ? row.path :
                            (row.executable_path != "" ?
                            AutostartStore.resolve_executable (row.executable_path) :
                            AutostartStore.executable (row.command));
                        Idle.add (() => {
                            if (get_mapped () && path != null && Path.is_absolute (path)) {
                                DesktopLauncher.reveal_file.begin (get_root () as Gtk.Window,
                                    path);
                            } else if (get_mapped ()) {
                                status.label = "The selected location is unavailable.";
                            }
                            return Source.REMOVE;
                        });
                        return null;
                    });
                }
            });
            dialog.present ();
        }

        /** Shows the XML editor and saves only after the explicit response. */
        private void open_editor (StartupRecord? row) {
            if (busy || scan != null || (row != null && (row.service != null || !row.valid))) {
                return;
            }
            var builder = new Gtk.Builder.from_resource (
                "/com/majoris/processes/ui/startup-editor.ui");
            var name = (Gtk.Entry) builder.get_object ("name_entry");
            var command = (Gtk.Entry) builder.get_object ("command_entry");
            if (row != null) {
                name.text = row.name;
                command.text = row.command;
            }
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window,
                row == null ? "Add startup application" : "Edit startup application",
                "The command may run at a subsequent login if enabled. Changes affect only your user. " +
                "Existing desktop restrictions and D-Bus activation settings are preserved.");
            dialog.extra_child = (Gtk.Widget) builder.get_object ("editor");
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("save", "Save");
            dialog.default_response = "cancel";
            dialog.close_response = "cancel";
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            busy = true;
            update_controls ();
            dialog.response.connect ((response) => {
                if (response == "save" && get_mapped ()) {
                    mutate (row, "save", name.text, command.text);
                } else {
                    busy = false;
                    update_controls ();
                }
            });
            dialog.present ();
        }

        /** Freezes the selected target and explains the effect before changing startup behavior. */
        private void confirm_change (string operation) {
            var row = table.selected ();
            if (row == null || busy || scan != null) {
                return;
            }
            string title = operation == "remove" ? "Remove startup entry?" :
                (operation == "enable" ? "Enable startup entry?" : "Disable startup entry?");
            string explanation = row.name + "\nChanges apply to your user at a subsequent login.";
            if (operation == "remove" && row.has_fallback) {
                explanation += " Removing this override exposes the lower-priority entry again.";
            }
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, title, explanation);
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("apply", "Apply");
            dialog.set_response_appearance ("apply", Adw.ResponseAppearance.DESTRUCTIVE);
            dialog.default_response = "cancel";
            dialog.close_response = "cancel";
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            busy = true;
            update_controls ();
            dialog.response.connect ((response) => {
                if (response == "apply" && get_mapped ()) {
                    mutate (row, operation, "", "");
                } else {
                    busy = false;
                    update_controls ();
                }
            });
            dialog.present ();
        }

        /** Runs an explicitly approved mutation off-thread and refreshes without automatic retry. */
        private void mutate (StartupRecord? row, string operation, string name, string command) {
            status.label = "Saving startup configuration…";
            new Thread<void*> ("startup-change", () => {
                var request = new Cancellable ();
                string result;
                try {
                    if (operation == "save") {
                        new AutostartStore ().save (row, name, command, request);
                        result = "User startup entry saved.";
                    } else if (row == null) {
                        throw new IOError.INVALID_ARGUMENT ("No startup entry selected");
                    } else if (operation == "remove") {
                        new AutostartStore ().remove (row, request);
                        result = "User startup entry removed.";
                    } else {
                        result = new StartupCatalog ().set_enabled (row, operation == "enable",
                            request);
                    }
                } catch (Error error) {
                    result = "Change not confirmed: " + error.message;
                }
                Idle.add (() => {
                    busy = false;
                    outcome = result;
                    if (get_mapped ()) {
                        refresh ();
                    }
                    update_controls ();
                    return Source.REMOVE;
                });
                return null;
            });
        }
    }
}
