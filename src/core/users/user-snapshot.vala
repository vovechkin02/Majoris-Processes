namespace Processes {
    /** Published login-manager records and their associated process observation. */
    internal sealed class UserSnapshot : Object {
        /** Users indexed by numeric UID. */
        public HashTable<uint, UserRecord> users { get; private set; }
        /** Sessions indexed by login-manager session ID. */
        public HashTable<string, UserRecord> sessions { get; private set; }
        /** Previous observation is retained only for delta calculation. */
        public ProcessSnapshot? processes { get; set; }
        /** Nonfatal collection limitations displayed to the user. */
        public string warning { get; set; default = ""; }

        /** Creates empty user and session collections. */
        public UserSnapshot () {
            users = new HashTable<uint, UserRecord> (direct_hash, direct_equal);
            sessions = new HashTable<string, UserRecord> (str_hash, str_equal);
        }

        /** Aggregates each process once per UID and at most once per session scope. */
        public void account (ProcessSnapshot scan) {
            processes = scan;
            var scopes = new HashTable<string, UserRecord> (str_hash, str_equal);
            users.foreach ((uid, user) => {
                user.accounted = true;
            });
            sessions.foreach ((id, session) => {
                if (session.scope != "" && !session.scope.contains ("/") &&
                    session.scope.has_suffix (".scope")) {
                    session.accounted = true;
                    scopes.insert ("/user.slice/user-%u.slice/%s".printf (session.uid,
                        session.scope), session);
                }
            });
            scan.samples.foreach ((pid, sample) => {
                var user = users.lookup (sample.record.uid);
                if (user == null) {
                    user = new UserRecord (sample.record.uid, sample.user, "", "", "");
                    user.state = "No observed login";
                    user.description = "Visible process owner; no login-manager identity";
                    user.accounted = true;
                    users.insert (sample.record.uid, user);
                }
                user.add_sample (sample);
                // Match only the session scope, not arbitrary nested cgroup components.
                var parts = sample.cgroup.split ("/", 5);
                if (parts.length >= 4) {
                    var prefix = "%s/%s/%s/%s".printf (parts[0], parts[1], parts[2], parts[3]);
                    var session = scopes.lookup (prefix);
                    if (session != null && session.contains (sample)) {
                        session.add_sample (sample);
                    }
                }
            });
        }
    }
}
