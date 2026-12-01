namespace Processes {
    /** Adapts logind's system-bus API without privileged helpers or shell commands. */
    internal sealed class LogindClient : Object {
        /** Well-known login manager service. */
        private const string DESTINATION = "org.freedesktop.login1";
        /** Manager object path. */
        private const string MANAGER_PATH = "/org/freedesktop/login1";
        /** Manager interface. */
        private const string MANAGER = "org.freedesktop.login1.Manager";
        /** Per-read deadline in milliseconds. */
        private const int READ_TIMEOUT_MS = 2000;
        /** Interactive authorization deadline in milliseconds. */
        private const int ACTION_TIMEOUT_MS = 90000;
        /** Maximum retained login records per list. */
        private const uint MAX_RECORDS = 4096;
        /** Maximum time spent reading optional properties, plus one in-flight call. */
        private const int64 PROPERTY_BUDGET_US = 6000000;
        /** Worker-owned system bus connection. */
        private DBusConnection connection;
        /** Unique manager owner to prevent operations against a replacement daemon. */
        private string owner;

        /** Resolves the currently running login manager without auto-starting it. */
        public LogindClient (Cancellable? request = null) throws Error {
            connection = Bus.get_sync (BusType.SYSTEM, request);
            var reply = connection.call_sync ("org.freedesktop.DBus", "/org/freedesktop/DBus",
                "org.freedesktop.DBus", "GetNameOwner", new Variant ("(s)", DESTINATION),
                new VariantType ("(s)"), DBusCallFlags.NO_AUTO_START, READ_TIMEOUT_MS, request);
            owner = reply.get_child_value (0).get_string ();
        }

        /** Reads a list or lookup reply with its exact D-Bus signature. */
        private Variant manager (string method, Variant? arguments, string signature,
                                 Cancellable? request) throws Error {
            return connection.call_sync (owner, MANAGER_PATH, MANAGER, method, arguments,
                new VariantType (signature), DBusCallFlags.NO_AUTO_START, READ_TIMEOUT_MS, request);
        }

        /** Reads the current graphical session's start when its environment and UID agree. */
        public uint64 current_graphical_session_start (Cancellable request) throws Error {
            var session = Environment.get_variable ("XDG_SESSION_ID");
            if (session == null || session == "") {
                return 0;
            }
            var reply = manager ("GetSession", new Variant ("(s)", session), "(o)", request);
            var record = new UserRecord (Native.current_uid (), "", session, owner,
                reply.get_child_value (0).get_string ());
            var values = read_properties (record, request);
            populate (record, values);
            var type = text (values, "Type");
            return type == "wayland" || type == "x11" ? record.timestamp : 0;
        }

        /** Parses ListUsers and ListSessions records, preserving users without sessions. */
        internal static UserSnapshot parse_lists (Variant users, Variant sessions, string owner)
            throws Error {
            if (!users.is_of_type (new VariantType ("a(uso)")) ||
                !sessions.is_of_type (new VariantType ("a(susso)"))) {
                throw new IOError.INVALID_DATA ("Unexpected login-manager list signature");
            }
            if (users.n_children () > MAX_RECORDS || sessions.n_children () > MAX_RECORDS) {
                throw new IOError.NO_SPACE ("Login-manager list exceeds the supported limit");
            }
            var result = new UserSnapshot ();
            for (size_t index = 0; index < users.n_children (); index++) {
                var row = users.get_child_value (index);
                uint uid = row.get_child_value (0).get_uint32 ();
                result.users.insert (uid, new UserRecord (uid,
                    row.get_child_value (1).get_string (), "", owner,
                    row.get_child_value (2).get_string ()));
            }
            for (size_t index = 0; index < sessions.n_children (); index++) {
                var row = sessions.get_child_value (index);
                var id = row.get_child_value (0).get_string ();
                uint uid = row.get_child_value (1).get_uint32 ();
                if (id == "") {
                    continue;
                }
                var record = new UserRecord (uid, row.get_child_value (2).get_string (),
                    id, owner, row.get_child_value (4).get_string ());
                record.description = "Seat: " + row.get_child_value (3).get_string ();
                result.sessions.insert (id, record);
                if (!result.users.contains (uid)) {
                    // A login may appear between the two list requests. No actions on this row.
                    result.users.insert (uid, new UserRecord (uid, record.name, "", owner, ""));
                }
            }
            return result;
        }

        /** Reads the typed interface dictionary for a user or session. */
        private Variant read_properties (UserRecord record, Cancellable? request) throws Error {
            var interface_name = record.session == "" ? "User" : "Session";
            var reply = connection.call_sync (owner, record.path,
                "org.freedesktop.DBus.Properties", "GetAll",
                new Variant ("(s)", "org.freedesktop.login1." + interface_name),
                new VariantType ("(a{sv})"), DBusCallFlags.NO_AUTO_START, READ_TIMEOUT_MS, request);
            return reply.get_child_value (0);
        }

        /** Reads an optional unsigned timestamp with no implicit type coercion. */
        private static uint64 counter (Variant properties, string key) {
            var value = properties.lookup_value (key, new VariantType ("t"));
            return value == null ? 0 : value.get_uint64 ();
        }

        /** Reads optional string metadata without interpreting it as markup or commands. */
        private static string text (Variant properties, string key) {
            var value = properties.lookup_value (key, new VariantType ("s"));
            return value == null ? "" : value.get_string ();
        }

        /** Updates one observed record; refuses a mismatched UID or session ID. */
        internal static void populate (UserRecord record, Variant values) throws Error {
            if (record.session == "") {
                var uid = values.lookup_value ("UID", new VariantType ("u"));
                if (uid == null || uid.get_uint32 () != record.uid) {
                    throw new IOError.INVALID_DATA ("User identity changed");
                }
            } else {
                var user = values.lookup_value ("User", new VariantType ("(uo)"));
                if (text (values, "Id") != record.session || user == null ||
                    user.get_child_value (0).get_uint32 () != record.uid) {
                    throw new IOError.INVALID_DATA ("Session identity changed");
                }
            }
            record.timestamp = counter (values, "TimestampMonotonic");
            record.login_us = counter (values, "Timestamp");
            var state = text (values, "State");
            record.state = state == "" ? "—" : state;
            if (record.session != "") {
                record.scope = text (values, "Scope");
                var leader = values.lookup_value ("Leader", new VariantType ("u"));
                record.leader = leader == null ? 0 : leader.get_uint32 ();
                var remote = values.lookup_value ("Remote", new VariantType ("b"));
                record.description += "\nType: " + text (values, "Type") +
                    "\nClass: " + text (values, "Class") + "\nService: " +
                    text (values, "Service") + "\nRemote: " +
                    (remote == null ? "—" : (remote.get_boolean () ? "Yes" : "No")) +
                    "\nRemote host: " + text (values, "RemoteHost") +
                    "\nTTY: " + text (values, "TTY");
            }
        }

        /** Collects list and optional metadata within a bounded property time budget. */
        public UserSnapshot collect (Cancellable request) throws Error {
            var users = manager ("ListUsers", null, "(a(uso))", request);
            var sessions = manager ("ListSessions", null, "(a(susso))", request);
            var result = parse_lists (users.get_child_value (0), sessions.get_child_value (0),
                owner);
            int64 deadline = get_monotonic_time () + PROPERTY_BUDGET_US;
            uint missing = 0;
            var records = new GenericArray<UserRecord> ();
            result.sessions.foreach ((id, record) => records.add (record));
            result.users.foreach ((uid, record) => records.add (record));
            for (uint index = 0; index < records.length; index++) {
                var record = records.get (index);
                request.set_error_if_cancelled ();
                if (record.path == "" || get_monotonic_time () >= deadline) {
                    missing++;
                    continue;
                }
                try {
                    populate (record, read_properties (record, request));
                } catch (Error error) {
                    request.set_error_if_cancelled ();
                    missing++;
                }
            }
            if (missing > 0) {
                result.warning = "%u login records lack verified properties".printf (missing);
            }
            return result;
        }

        /** Executes only allowlisted operations against a freshly verified login lifetime. */
        public void perform (UserRecord target, string action, bool authorize) throws Error {
            if (target.owner != owner || !target.allows (action)) {
                throw new IOError.INVALID_ARGUMENT ("Login target or operation is no longer valid");
            }
            bool user = target.session == "";
            var args = user ? new Variant ("(u)", target.uid) :
                new Variant ("(s)", target.session);
            var lookup = manager (user ? "GetUser" : "GetSession", args, "(o)", null);
            if (lookup.get_child_value (0).get_string () != target.path) {
                throw new IOError.NOT_FOUND ("Login object changed");
            }
            var current = new UserRecord (target.uid, target.name, target.session,
                owner, target.path);
            populate (current, read_properties (current, null));
            if (current.timestamp != target.timestamp) {
                throw new IOError.NOT_FOUND ("Login lifetime changed");
            }
            string method;
            switch (action) {
                case "lock":
                    method = "Lock";
                    break;
                case "activate":
                    method = "Activate";
                    break;
                default:
                    method = "Terminate";
                    break;
            }
            var flags = DBusCallFlags.NO_AUTO_START;
            if (authorize) {
                flags |= DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION;
            }
            connection.call_sync (owner, target.path,
                user ? "org.freedesktop.login1.User" : "org.freedesktop.login1.Session",
                method, null, new VariantType ("()"), flags, ACTION_TIMEOUT_MS, null);
        }
    }
}
