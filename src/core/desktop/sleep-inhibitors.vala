namespace Processes {
    /** Reads logind and GNOME session inhibitor records without modifying locks. */
    internal sealed class SleepInhibitors : Object {
        /** Maximum number of records retained from each provider. */
        private const uint MAX_RECORDS = 256;
        /** Maximum individual bus request duration in milliseconds. */
        private const int TIMEOUT_MS = 1500;

        /** Formats a bounded system logind reply, preserving blocking and delay modes. */
        internal static string format_logind (Variant rows) {
            var output = new StringBuilder ();
            if (!rows.is_of_type (new VariantType ("a(ssssuu)"))) {
                return "Unexpected logind response.\n";
            }
            uint relevant = 0;
            for (size_t index = 0; index < rows.n_children () && index < MAX_RECORDS; index++) {
                var row = rows.get_child_value (index);
                var what = row.get_child_value (0).get_string ();
                var kinds = what.split (":");
                if (!("sleep" in kinds) && !("idle" in kinds)) {
                    continue;
                }
                relevant++;
                output.append_printf ("%s · %s · %s\nPID %u · UID %u\n%s\n\n",
                    row.get_child_value (1).get_string (), what,
                    row.get_child_value (3).get_string (), row.get_child_value (5).get_uint32 (),
                    row.get_child_value (4).get_uint32 (), row.get_child_value (2).get_string ());
            }
            if (relevant == 0) {
                output.append ("No sleep or idle inhibitors observed.\n");
            }
            if (rows.n_children () > MAX_RECORDS) {
                output.append ("Record limit reached; additional inhibitors may exist.\n");
            }
            return output.str;
        }

        /** Reads both providers asynchronously and labels unavailable or partial observations. */
        public static async string read () {
            var output = new StringBuilder ("System sleep and idle inhibitors (logind)\n\n");
            try {
                var bus = yield Bus.get (BusType.SYSTEM);
                var reply = yield bus.call ("org.freedesktop.login1", "/org/freedesktop/login1",
                    "org.freedesktop.login1.Manager", "ListInhibitors", null,
                    new VariantType ("(a(ssssuu))"), DBusCallFlags.NO_AUTO_START, TIMEOUT_MS, null);
                output.append (format_logind (reply.get_child_value (0)));
            } catch (Error error) {
                output.append_printf ("Unavailable: %s\n", error.message);
            }
            output.append ("\nGNOME session sleep and idle inhibitors\n\n");
            try {
                var bus = yield Bus.get (BusType.SESSION);
                var owner_reply = yield bus.call ("org.freedesktop.DBus", "/org/freedesktop/DBus",
                    "org.freedesktop.DBus", "GetNameOwner",
                    new Variant ("(s)", "org.gnome.SessionManager"), new VariantType ("(s)"),
                    DBusCallFlags.NO_AUTO_START, TIMEOUT_MS, null);
                var owner = owner_reply.get_child_value (0).get_string ();
                var reply = yield bus.call (owner, "/org/gnome/SessionManager",
                    "org.gnome.SessionManager", "GetInhibitors", null,
                    new VariantType ("(ao)"), DBusCallFlags.NO_AUTO_START, TIMEOUT_MS, null);
                var paths = reply.get_child_value (0);
                int64 deadline = get_monotonic_time () + 5000000;
                uint relevant = 0;
                uint unreadable = 0;
                size_t index = 0;
                for (; index < paths.n_children () && index < MAX_RECORDS &&
                    get_monotonic_time () < deadline; index++) {
                    var path = paths.get_child_value (index).get_string ();
                    try {
                        var flags = yield inhibitor_value (bus, owner, path, "GetFlags", "(u)");
                        uint value = flags.get_uint32 ();
                        if ((value & 12) == 0) {
                            continue;
                        }
                        var app = yield inhibitor_value (bus, owner, path, "GetAppId", "(s)");
                        var reason = yield inhibitor_value (bus, owner, path, "GetReason", "(s)");
                        output.append_printf ("%s · %s%s\n%s\n\n", app.get_string (),
                            (value & 4) != 0 ? "Suspend " : "",
                            (value & 8) != 0 ? "Idle" : "", reason.get_string ());
                        relevant++;
                    } catch (Error error) {
                        unreadable++;
                    }
                }
                if (relevant == 0) {
                    output.append ("No readable sleep or idle inhibitors observed.\n");
                }
                if (unreadable > 0 || index < paths.n_children ()) {
                    output.append ("Partial results: some inhibitors disappeared, were inaccessible, " +
                        "or exceeded the collection budget.\n");
                }
            } catch (Error error) {
                output.append_printf ("Unavailable: %s\n", error.message);
            }
            return output.str;
        }

        /** Reads one typed inhibitor method from the pinned session manager owner. */
        private static async Variant inhibitor_value (DBusConnection bus, string owner,
            string path, string method, string signature) throws Error {
            var reply = yield bus.call (owner, path, "org.gnome.SessionManager.Inhibitor", method,
                null, new VariantType (signature), DBusCallFlags.NO_AUTO_START, TIMEOUT_MS, null);
            return reply.get_child_value (0);
        }
    }
}
