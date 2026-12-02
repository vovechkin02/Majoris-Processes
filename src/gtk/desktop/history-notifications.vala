namespace Processes {
    /** Owns desktop health notification delivery and newly committed personal event polling. */
    internal sealed class HistoryNotifications : Object {
        /** Application owns the monitor and notification reader. */
        private weak Gtk.Application application;
        /** In-flight helper, reaped before another query begins. */
        private Subprocess? reader;
        /** Next poll on the monotonic clock. */
        private int64 next_poll;
        /** Largest previously observed event ID. */
        private int64 cursor;
        /** Tracks live notices for duplicate suppression in the shared delivery boundary. */
        private HashTable<string, bool> live_notices = new HashTable<string, bool> (str_hash, str_equal);
        /** Fingerprint of the independent retained incident lifetimes currently displayed. */
        private string incident_signature = "";
        /** First successful read establishes a baseline. */
        private bool baselined;
        /** Generation rejects results from disabled sessions. */
        private uint generation;

        /** Creates a dormant reader for the opted-in background monitor. */
        public HistoryNotifications (Gtk.Application application) {
            this.application = application;
        }

        /** Publishes live or retained incidents through one desktop delivery boundary. */
        public void publish (string id, string title, string body) {
            if (application == null) {
                return;
            }
            var notification = new Notification (title);
            notification.set_body (body);
            notification.set_default_action ("app.performance");
            application.send_notification (id, notification);
            if (id == "cpu-pressure" || id == "memory-pressure") {
                live_notices.insert (id, true);
            }
        }

        /** Withdraws an owned live or retained notice. */
        public void withdraw (string id) {
            application?.withdraw_notification (id);
            live_notices.remove (id);
        }

        /** Resets delivery and cancels outstanding reads. */
        public void stop () {
            generation++;
            reader?.send_signal (15);
            baselined = false;
            cursor = 0;
            next_poll = 0;
            incident_signature = "";
            withdraw ("persistent-health");
            withdraw ("persistent-active-health");
            withdraw ("persistent-health-events");
        }

        /** Schedules at most one read every thirty seconds. */
        public void poll () {
            if (reader != null || get_monotonic_time () < next_poll) {
                return;
            }
            next_poll = get_monotonic_time () + 30000000;
            read_events.begin ();
        }

        /** Reconciles the active incident summary from all retained states, not just new events. */
        private void reconcile_incidents (Json.Array groups) {
            var signature = new StringBuilder ();
            int64 count = 0;
            string example = "";
            for (uint index = 0; index < groups.get_length (); index++) {
                unowned Json.Object group = groups.get_object_element (index);
                string category = group.get_string_member ("category");
                if (live_notices.contains (category)) {
                    continue;
                }
                int64 number = group.get_int_member ("count");
                if (number <= 0) {
                    continue;
                }
                signature.append (group.get_string_member ("digest"));
                count += number;
                if (example == "") {
                    example = group.get_string_member ("example").make_valid ();
                }
            }
            // A stable summary ID also reconciles stale notices after a reader restart.
            withdraw ("persistent-health");
            if (count == 0) {
                if (!baselined || incident_signature != "") {
                    withdraw ("persistent-active-health");
                }
            } else if (!baselined || incident_signature != signature.str) {
                publish ("persistent-active-health", "Active system health incidents",
                    count.to_string () + " retained active incidents. " + example);
            }
            incident_signature = signature.str;
        }

        /** Summarizes new non-legacy incidents from the private history store. */
        private async void read_events () {
            uint current = generation;
            try {
                string[] argv = { SYSTEM_HELPER, "system-events", "--scope", "personal",
                    "--since-hours", "1", "--limit", "100", "--include-incidents" };
                var child = new Subprocess.newv (argv,
                    SubprocessFlags.STDOUT_PIPE | SubprocessFlags.STDERR_PIPE);
                reader = child;
                string? output;
                string? errors;
                yield child.communicate_utf8_async (null, null, out output, out errors);
                if (current != generation || !child.get_successful () || output == null) {
                    return;
                }
                var parser = new Json.Parser ();
                parser.load_from_data (output);
                unowned Json.Object root = parser.get_root ().get_object ();
                if (root.get_int_member ("schema_version") != 1 ||
                    root.get_string_member ("kind") != "system-events") {
                    return;
                }
                if (!root.has_member ("active_incidents")) {
                    return;
                }
                reconcile_incidents (root.get_array_member ("active_incidents"));
                unowned Json.Array rows = root.get_array_member ("rows");
                int64 newest = 0;
                int64 now = get_real_time () / 1000000;
                uint count = 0;
                string latest = "";
                for (uint index = 0; index < rows.get_length (); index++) {
                    unowned Json.Object row = rows.get_object_element (index);
                    int64 id = row.get_int_member ("id");
                    int64 observed = row.get_int_member ("observed");
                    if (id > newest) {
                        newest = id;
                    }
                    if (!baselined || id <= cursor || observed < now - 120 || observed > now) {
                        continue;
                    }
                    string state = row.get_string_member ("state");
                    string resource = row.get_string_member ("resource");
                    string metric = row.get_string_member ("metric");
                    // Threshold incidents are reconciled separately, including recovery.
                    if (state != "increase" &&
                        !(state == "observed" && resource == "kernel journal")) {
                        continue;
                    }
                    if (count == 0) {
                        latest = resource.make_valid () + " · " + metric.make_valid ();
                    }
                    count++;
                }
                if (newest > 0) {
                    cursor = newest;
                }
                if (!baselined) {
                    withdraw ("persistent-health-events");
                }
                baselined = true;
                if (count > 0 && application != null) {
                    publish ("persistent-health-events", "System health observations",
                        "%u new health events. %s".printf (count, latest));
                }
            } catch (Error error) {
                debug ("Personal health notifications unavailable: %s", error.message);
            } finally {
                reader = null;
            }
        }
    }
}
