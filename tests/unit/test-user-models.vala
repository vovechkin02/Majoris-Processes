namespace Processes.Tests {
    /** Decodes real wire signatures and keeps users without active sessions. */
    private void test_lists () {
        try {
            var users = Variant.parse (new VariantType ("a(uso)"),
                "[(uint32 1000, 'alice', objectpath '/user/1000'), " +
                "(uint32 1001, 'bob', objectpath '/user/1001')]");
            var sessions = Variant.parse (new VariantType ("a(susso)"),
                "[('a', uint32 1000, 'alice', 'seat0', objectpath '/session/a'), " +
                "('b', uint32 1002, 'carol', '', objectpath '/session/b')]");
            var snapshot = LogindClient.parse_lists (users, sessions, ":1.4");
            assert (snapshot.users.size () == 3 && snapshot.sessions.size () == 2);
            assert (snapshot.users.lookup (1001).name == "bob");
            assert (snapshot.users.lookup (1002).path == "");
            assert (!snapshot.users.lookup (1002).allows ("terminate-user"));
            var session = snapshot.sessions.lookup ("a");
            assert (session.uid == 1000 && session.owner == ":1.4");
            assert (!session.allows ("lock"));
            var properties = Variant.parse (new VariantType ("a{sv}"),
                "{'Id': <'a'>, 'User': <(uint32 1000, objectpath '/user/1000')>, " +
                "'TimestampMonotonic': <uint64 900>, 'Timestamp': <uint64 1700000000000000>, " +
                "'State': <'active'>, 'Scope': <'session-a.scope'>, 'Leader': <uint32 42>, " +
                "'Remote': <false>, 'Type': <'wayland'>}");
            LogindClient.populate (session, properties);
            assert (session.allows ("lock") && session.allows ("activate"));
            assert (session.allows ("terminate") && !session.allows ("terminate-user"));
            assert (session.state == "active" && session.timestamp == 900 && session.leader == 42);
            var old_key = session.key ();
            session.timestamp++;
            assert (session.key () != old_key);
            var user = snapshot.users.lookup (1000);
            LogindClient.populate (user, Variant.parse (new VariantType ("a{sv}"),
                "{'UID': <uint32 1000>, 'TimestampMonotonic': <uint64 900>}"));
            assert (user.allows ("terminate-user") && !user.allows ("terminate"));
            bool rejected = false;
            try {
                LogindClient.populate (user, Variant.parse (new VariantType ("a{sv}"),
                    "{'UID': <uint32 1001>, 'TimestampMonotonic': <uint64 900>}"));
            } catch (IOError.INVALID_DATA error) {
                rejected = true;
            }
            assert (rejected);
        } catch (Error error) {
            Test.message ("Login list fixture failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Builds a process fixture without reading procfs. */
    private ProcessSample sample (int pid, uint uid, string cgroup) throws Error {
        var result = new ProcessSample (new ProcessRecord (new ProcessIdentity (pid, 100),
            0, "fixture", uid));
        result.cgroup = cgroup;
        return result;
    }

    /** Verifies real-UID and exact scope attribution, partial counters and process identity. */
    private void test_accounting () {
        try {
            var snapshot = new UserSnapshot ();
            var user = new UserRecord (1000, "alice", "", ":1.4", "/user/1000");
            var session = new UserRecord (1000, "alice", "a", ":1.4", "/session/a");
            session.scope = "session-a.scope";
            var missing = new UserRecord (1000, "alice", "b", ":1.4", "/session/b");
            snapshot.users.insert (1000, user);
            snapshot.sessions.insert ("a", session);
            snapshot.sessions.insert ("b", missing);
            var scan = new ProcessSnapshot (1000000);
            var first = sample (42, 1000, "/user.slice/user-1000.slice/session-a.scope/child");
            first.cpu_percent = 5;
            first.resident_bytes = 4096;
            first.disk_rate = 2048;
            first.graphics.add ("device/driver/1/render", 12);
            var second = sample (43, 1000, "/user.slice/user-1000.slice/session-a.scope2");
            second.resident_bytes = 4096;
            second.graphics.add ("device/driver/2/render", 8);
            var other = sample (44, 1001, first.cgroup);
            scan.samples.insert (42, first);
            scan.samples.insert (43, second);
            scan.samples.insert (44, other);
            snapshot.account (scan);
            var service_account = snapshot.users.lookup (1001);
            assert (service_account != null && service_account.accounted);
            assert (service_account.processes.length == 1);
            assert (!service_account.allows ("terminate-user"));
            assert (user.accounted && session.accounted && !missing.accounted);
            assert (user.processes.length == 2 && session.processes.length == 1);
            assert (user.cpu == 5 && user.cpu_count == 1 && user.memory_count == 2);
            assert (user.memory == 8192 && user.disk_count == 1 && user.disk == 2048);
            assert (user.gpu == 20 && session.gpu == 12);
            assert (!session.contains (other) && !session.contains (second));
            var child = new UserRecord.child (session, first);
            assert (child.process == first && child.key () != session.key ());
            assert (!child.allows ("terminate"));
        } catch (Error error) {
            Test.message ("User accounting fixture failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Registers deterministic tests with no live logind mutations. */
    public int main (string[] args) {
        Test.init (ref args);
        Test.add_func ("/users/list-and-identity", test_lists);
        Test.add_func ("/users/scope-and-accounting", test_accounting);
        return Test.run ();
    }
}
