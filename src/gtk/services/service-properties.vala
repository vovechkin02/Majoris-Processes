namespace Processes {
    /** Owns a read-only service inspector and cancels hidden or superseded requests. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/service-properties.ui")]
    internal sealed class ServiceProperties : Gtk.Window {
        /** Deadline for an inspection, including subprocess output collection. */
        private const uint DEADLINE_SECONDS = 12;
        /** Selected immutable observation and manager scope. */
        private ServiceRecord record;
        /** Unit name and scope displayed as plain text. */
        [GtkChild]
        private unowned Gtk.Label identity_label;
        /** Chooses summary, dependencies, configuration or journal. */
        [GtkChild]
        private unowned Gtk.DropDown section;
        /** Refreshes the current section explicitly. */
        [GtkChild]
        private unowned Gtk.Button refresh_button;
        /** Reports permission and operation status. */
        [GtkChild]
        private unowned Gtk.Label status;
        /** Selectable, noneditable inspection output. */
        [GtkChild]
        private unowned Gtk.TextView content;
        /** Current worker; at most one runs per inspector. */
        private Cancellable? active_request;
        /** A newer selection is waiting for the canceled request to unwind. */
        private bool pending;
        /** Source for the current deadline, removed before completion or hide. */
        private uint deadline_id;

        /** Builds a transient inspector without reading logs or configuration on construction. */
        public ServiceProperties (Gtk.Window? parent, ServiceRecord record) {
            Object (transient_for: parent);
            this.record = record;
            identity_label.label = record.name + (record.user_scope ? " · User" : " · System");
            section.notify["selected"].connect (reload);
            refresh_button.clicked.connect (reload);
        }

        /** Loads only the selected section when visible. */
        public override void map () {
            base.map ();
            reload ();
        }

        /** Clears retained output and cancels work on hide. */
        public override void unmap () {
            pending = false;
            active_request?.cancel ();
            clear_deadline ();
            content.buffer.text = "";
            base.unmap ();
        }

        /** Removes the current timeout source if it is still registered. */
        private void clear_deadline () {
            if (deadline_id != 0) {
                Source.remove (deadline_id);
                deadline_id = 0;
            }
        }

        /** Starts an explicit section read, replacing stale work without racing GTK updates. */
        private void reload () {
            content.buffer.text = "";
            active_request?.cancel ();
            clear_deadline ();
            pending = false;
            if (!get_mapped ()) {
                return;
            }
            status.label = "Reading service information…";
            if (active_request != null) {
                pending = true;
                return;
            }
            var request = new Cancellable ();
            active_request = request;
            uint selected = section.selected;
            var target = record;
            deadline_id = Timeout.add_seconds (DEADLINE_SECONDS, () => {
                deadline_id = 0;
                request.cancel ();
                status.label = "Inspection timed out. Refresh to retry.";
                return Source.REMOVE;
            });
            new Thread<void*> ("service-inspector", () => {
                string result = "";
                string failure = "";
                try {
                    if (selected >= 2) {
                        result = new ServiceOutput ().read (target, selected == 3, request);
                    } else if (target.object_path == "" && selected == 1) {
                        result = new ServiceOutput ().declared_dependencies (target, request);
                    } else if (target.object_path == "") {
                        result = "Not loaded in the manager.\nUnit file: " + target.file_path +
                            "\nStartup: " + target.file_state +
                            "\nSelect Configuration to inspect the installed file.";
                    } else {
                        result = new SystemdClient (target.user_scope, request).inspect (target,
                            selected == 1, request);
                    }
                } catch (Error error) {
                    failure = error.message;
                }
                Idle.add (() => {
                    clear_deadline ();
                    active_request = null;
                    if (get_mapped () && !request.is_cancelled () && section.selected == selected) {
                        content.buffer.text = failure == "" ? result : failure;
                        status.label = failure == "" ?
                            "Point-in-time view · current-user permissions · bounded output" :
                            "Inspection unavailable or incomplete";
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
