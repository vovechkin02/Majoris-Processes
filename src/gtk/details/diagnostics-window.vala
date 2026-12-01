namespace Processes {
    /** Presents explicit, bounded diagnostic requests without elevating the GUI. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/diagnostics-window.ui")]
    internal sealed class DiagnosticsWindow : Gtk.Window {
        /** Linux SIGTERM requests cooperative helper cancellation. */
        private const int SIGNAL_TERMINATE = 15;

        /** Selects a fixed diagnostic operation. */
        [GtkChild]
        private unowned Gtk.DropDown operation;
        /** Accepts a file query or soft-limit assignment. */
        [GtkChild]
        private unowned Gtk.Entry argument;
        /** Starts the selected operation. */
        [GtkChild]
        private unowned Gtk.Button run_button;
        /** Requests cooperative cancellation of the active diagnostic helper. */
        [GtkChild]
        private unowned Gtk.Button cancel_button;
        /** Saves the currently displayed diagnostic text. */
        [GtkChild]
        private unowned Gtk.Button export_button;
        /** Displays operation state. */
        [GtkChild]
        private unowned Gtk.Label status;
        /** Displays plain text without interpreting markup. */
        [GtkChild]
        private unowned Gtk.TextView content;
        /** Optional selected process lifetime. */
        private ProcessIdentity? target;
        /** Prevents overlapping operations and closing during an active request. */
        private bool busy;
        /** Owns the helper until it has exited and its output has been drained. */
        private Subprocess? active_child;
        /** Prevents repeated cancellation signals during cleanup. */
        private bool cancel_requested;

        /** Constructs either a system-wide or a process-specific diagnostic window. */
        public DiagnosticsWindow (Gtk.Window? parent, ProcessIdentity? target = null,
            uint initial_operation = 0) {
            Object (transient_for: parent);
            this.target = target;
            if (target != null) {
                title = "Diagnostics — PID %d".printf (target.pid);
            }
            operation.notify["selected"].connect (update_controls);
            run_button.clicked.connect (run_selected);
            export_button.clicked.connect (export_text);
            cancel_button.clicked.connect (cancel_active);
            ((Gtk.Widget) this).unrealize.connect (cancel_active);
            close_request.connect (() => {
                if (busy) {
                    cancel_active ();
                }
                return busy;
            });
            operation.selected = initial_operation <= 12 ? initial_operation : 0;
            update_controls ();
        }

        /** Updates input affordances and prevents unsupported target operations. */
        private void update_controls () {
            uint selected = operation.selected;
            operation.sensitive = !busy;
            argument.sensitive = !busy && (selected == 0 || selected == 5 ||
                selected == 8 || selected == 9 || selected == 11 || selected == 12);
            if (selected == 5) {
                argument.placeholder_text = "nofile=1024 (see supported limits in tooltip)";
                argument.tooltip_text = "nofile, core, fsize, cpu, as, stack, data, rss, nproc, " +
                    "memlock, msgqueue, sigpending, nice, rtprio, rttime";
            } else if (selected == 8 || selected == 9) {
                argument.placeholder_text = "Exact crash ID from Recent Crash Reports";
            } else if (selected == 11 || selected == 12) {
                argument.placeholder_text = "Managed dump ID from List Managed Dumps";
            } else {
                argument.placeholder_text = "File path or literal descriptor target";
            }
            run_button.sensitive = !busy && (target != null ||
                selected == 0 || selected == 2 || selected == 3 || selected >= 8);
            cancel_button.sensitive = active_child != null && !cancel_requested;
            export_button.sensitive = !busy && content.buffer.get_char_count () > 0;
        }

        /** Requests confirmation before intrusive operations or deleting a managed file. */
        private void run_selected () {
            uint selected = operation.selected;
            var value = argument.text;
            string? question = null;
            string message = "";
            switch (selected) {
            case 4:
                question = "Generate core dump?";
                message = "This temporarily stops the process and stores sensitive memory. " +
                    "Linux permissions, a 512 MiB limit and a residual PID race apply.";
                break;
            case 5:
                question = "Change soft resource limit?";
                message = "This can disrupt or terminate the process. Only the soft limit " +
                    "changes. A residual numeric PID race applies.";
                break;
            case 6:
                question = "Sample user-space stacks?";
                message = "The debugger temporarily stops the process. Stack traces may " +
                    "contain sensitive names and addresses. A residual attach race applies.";
                break;
            case 9:
                question = "Retrieve crash dump?";
                message = "A private copy of potentially sensitive process memory will be " +
                    "retained in managed storage. The original is not modified.";
                break;
            case 12:
                question = "Remove managed dump?";
                message = "This permanently removes the selected managed copy. " +
                    "Journal originals and external exports are not removed.";
                break;
            case 11:
                choose_dump_destination (value);
                return;
            default:
                break;
            }
            if (question == null) {
                execute (selected, value);
                return;
            }
            var dialog = new Adw.MessageDialog (this, question, message);
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("apply", "Continue");
            dialog.close_response = "cancel";
            dialog.default_response = "cancel";
            dialog.set_response_appearance ("apply", Adw.ResponseAppearance.DESTRUCTIVE);
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            busy = true;
            update_controls ();
            dialog.response.connect ((response) => {
                busy = false;
                if (response == "apply") {
                    execute (selected, value);
                } else {
                    update_controls ();
                }
            });
            dialog.present ();
        }

        /** Selects an explicit local destination; the backend refuses existing files. */
        private void choose_dump_destination (string identifier) {
            var chooser = new Gtk.FileChooserNative ("Export private core", this,
                Gtk.FileChooserAction.SAVE, "Export", "Cancel");
            chooser.set_current_name ("processes.core");
            busy = true;
            update_controls ();
            chooser.response.connect ((response) => {
                var destination = chooser.get_file ();
                chooser.destroy ();
                busy = false;
                if (response == Gtk.ResponseType.ACCEPT && destination != null) {
                    var path = destination.get_path ();
                    if (path != null) {
                        execute (11, identifier, path);
                        return;
                    }
                    status.label = "Select a new local file for the private core.";
                }
                update_controls ();
            });
            chooser.show ();
        }

        /** Starts a fixed helper request on the main context without blocking GTK. */
        private void execute (uint selected, string value, string destination = "") {
            string[] commands = { "search", "sample", "report", "crashes", "core", "limit",
                "stacks", "wait", "crash-info", "crash-dump", "dump-list", "dump-export",
                "dump-delete" };
            if (selected >= commands.length || busy) {
                return;
            }
            busy = true;
            cancel_requested = false;
            content.buffer.text = "";
            status.label = "Collecting diagnostics…";
            var identity = target;
            try {
                string[] argv = { "/usr/bin/python3", "-B", DIAGNOSTICS_HELPER,
                    commands[selected], identity == null ? "0" : identity.pid.to_string (),
                    identity == null ? "0" : identity.start_time_ticks.to_string (),
                    "--", value, destination };
                var child = new Subprocess.newv (argv, SubprocessFlags.STDOUT_PIPE |
                    SubprocessFlags.STDERR_PIPE);
                active_child = child;
                update_controls ();
                collect.begin (child);
            } catch (Error error) {
                busy = false;
                status.label = error.message;
                update_controls ();
            }
        }

        /** Waits for cooperative cleanup before permitting another operation or close. */
        private async void collect (Subprocess child) {
            string? result = null;
            string? failure = null;
            try {
                yield child.communicate_utf8_async (null, null, out result, out failure);
                if (!child.get_successful ()) {
                    throw new IOError.FAILED (failure == null || failure.strip () == "" ?
                        "Diagnostic operation interrupted or failed" : failure.strip ());
                }
                content.buffer.text = result ?? "";
                status.label = cancel_requested ? "Completed before cancellation took effect." :
                    "Completed. Permission and collection limits apply.";
            } catch (Error error) {
                status.label = error.message;
            }
            active_child = null;
            busy = false;
            cancel_requested = false;
            update_controls ();
        }

        /** Signals the helper, which owns cancellation, subprocess reaping and cleanup. */
        private void cancel_active () {
            var child = active_child;
            if (child == null || cancel_requested) {
                return;
            }
            cancel_requested = true;
            child.send_signal (SIGNAL_TERMINATE);
            status.label = "Canceling and cleaning up…";
            update_controls ();
        }

        /** Writes explicitly selected text to a local private destination off the GTK thread. */
        private void export_text () {
            var text = content.buffer.text;
            var chooser = new Gtk.FileChooserNative ("Export diagnostics", this,
                Gtk.FileChooserAction.SAVE, "Export", "Cancel");
            chooser.set_current_name ("processes-diagnostics.txt");
            busy = true;
            update_controls ();
            chooser.response.connect ((response) => {
                var destination = chooser.get_file ();
                chooser.destroy ();
                if (response != Gtk.ResponseType.ACCEPT || destination == null ||
                    !destination.is_native ()) {
                    busy = false;
                    update_controls ();
                    return;
                }
                new Thread<void*> ("diagnostics-export", () => {
                    string result = "Diagnostics exported.";
                    try {
                        string? etag;
                        destination.replace_contents (text.data, null, false,
                            FileCreateFlags.PRIVATE | FileCreateFlags.REPLACE_DESTINATION,
                            out etag, null);
                    } catch (Error error) {
                        result = error.message;
                    }
                    Idle.add (() => {
                        busy = false;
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
