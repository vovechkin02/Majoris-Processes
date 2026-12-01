namespace Processes {
    /** Optional read-only window observations and explicit compositor actions. */
    internal sealed class WindowClient : Object {
        /** GNOME Shell owns the optional versioned bridge. */
        private const string DESTINATION = "org.gnome.Shell";
        /** Interface path shared with the shell extension. */
        private const string PATH = "/com/majoris/processes/Windows";
        /** Versioned window management interface. */
        private const string INTERFACE = "com.majoris.processes.Windows1";

        /** Adds exact-lifetime window observations on the sampling worker, if available. */
        public static void observe (ProcessSnapshot snapshot, Cancellable request) {
            try {
                var bus = Bus.get_sync (BusType.SESSION, request);
                var reply = bus.call_sync (DESTINATION, PATH, INTERFACE, "ListWindows", null,
                    new VariantType ("(a(isss))"), DBusCallFlags.NO_AUTO_START, 1500, request);
                apply_observations (snapshot, reply.get_child_value (0));
            } catch (Error error) {
                // No compositor observation is not evidence of responsiveness.
                debug ("Window observations unavailable: %s", error.message);
            }
        }

        /** Applies only bounded, current-user observations matching both PID and start ticks. */
        internal static void apply_observations (ProcessSnapshot snapshot, Variant rows) {
            if (!rows.is_of_type (new VariantType ("a(isss)")) || rows.n_children () > 2048) {
                return;
            }
            for (size_t index = 0; index < rows.n_children (); index++) {
                var row = rows.get_child_value (index);
                var sample = snapshot.samples.lookup (row.get_child_value (0).get_int32 ());
                if (sample == null || sample.record.uid != Native.current_uid () ||
                    row.get_child_value (1).get_string () !=
                        sample.record.identity.start_time_ticks.to_string ()) {
                    continue;
                }
                sample.has_window = true;
                if (row.get_child_value (3).get_string () == "unresponsive") {
                    sample.window_unresponsive = true;
                }
            }
        }

        /** Sends one confirmed lifetime action without auto-starting the shell or escalating. */
        public static async string perform (ProcessIdentity identity, bool restart) throws Error {
            var bus = yield Bus.get (BusType.SESSION);
            var reply = yield bus.call (DESTINATION, PATH, INTERFACE,
                restart ? "Restart" : "Activate",
                new Variant ("(is)", identity.pid, identity.start_time_ticks.to_string ()),
                new VariantType ("(s)"), DBusCallFlags.NO_AUTO_START, restart ? 15000 : 4000, null);
            return reply.get_child_value (0).get_string ();
        }
    }
}
