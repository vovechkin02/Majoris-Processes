namespace Processes {
    /** Executes allowlisted process operations without invoking an arbitrary privileged command. */
    internal sealed class ProcessActions : Object {
        /** Normal termination request. Matches the restricted native helper protocol. */
        public const int TERMINATE = 0;
        /** Forced termination request. */
        public const int FORCE_STOP = 1;
        /** Suspend request. */
        public const int SUSPEND = 2;
        /** Resume request. */
        public const int RESUME = 3;

        /** Builds a deduplicated target list; optionally includes observed descendants. */
        public ProcessIdentity[] targets (ProcessSnapshot snapshot, HashTable<string, bool> keys,
                                          bool descendants) {
            var selected = new HashTable<int, bool> (direct_hash, direct_equal);
            snapshot.samples.foreach ((pid, sample) => {
                if (keys.contains (sample.key ())) {
                    selected.insert (pid, true);
                }
            });
            var result = new ListStore (typeof (ProcessIdentity));
            snapshot.samples.foreach ((pid, sample) => {
                bool included = selected.contains (pid);
                if (!included && descendants) {
                    var parent = snapshot.parent_of (sample);
                    while (parent != null) {
                        if (selected.contains (parent.record.identity.pid)) {
                            included = true;
                            break;
                        }
                        parent = snapshot.parent_of (parent);
                    }
                }
                if (included) {
                    result.append (sample.record.identity);
                }
            });
            // Reverse lifetime order ensures visible descendants are signaled before parents.
            result.sort ((left, right) => {
                var a = (ProcessIdentity) left;
                var b = (ProcessIdentity) right;
                if (a.start_time_ticks != b.start_time_ticks) {
                    return a.start_time_ticks > b.start_time_ticks ? -1 : 1;
                }
                return a.pid > b.pid ? -1 : (a.pid < b.pid ? 1 : 0);
            });
            var identities = new ProcessIdentity[(int) result.get_n_items ()];
            for (uint index = 0; index < result.get_n_items (); index++) {
                identities[index] = (ProcessIdentity) result.get_item (index);
            }
            return identities;
        }

        /** Sends one signal, optionally asking Polkit only after a permission denial. */
        public async string? signal_target (ProcessIdentity identity, int action,
                                            bool authorize) {
            Idle.add (signal_target.callback);
            yield;
            int error = Native.send_signal (identity.pid, identity.start_time_ticks, action);
            if (error == 0) {
                return null;
            }
            if (!authorize || Native.permission_error (error) == 0) {
                return strerror (error);
            }
            if (!FileUtils.test (ACTION_HELPER, FileTest.IS_EXECUTABLE) ||
                !FileUtils.test ("/usr/bin/pkexec", FileTest.IS_EXECUTABLE)) {
                return "Administrator authorization helper is not installed";
            }
            try {
                string[] argv = { "/usr/bin/pkexec", "--disable-internal-agent", ACTION_HELPER,
                    identity.pid.to_string (), identity.start_time_ticks.to_string (),
                    action.to_string () };
                var process = new Subprocess.newv (argv, SubprocessFlags.STDERR_PIPE);
                string? output;
                string? errors;
                yield process.communicate_utf8_async (null, null, out output, out errors);
                if (!process.get_successful ()) {
                    return errors == null || errors.strip () == "" ?
                        "Authorization or process action failed" : errors.strip ();
                }
                return null;
            } catch (Error failure) {
                return failure.message;
            }
        }
    }
}
