namespace Processes {
    /** Reads selected journal/configuration text as the current user, never through a shell. */
    internal sealed class ServiceOutput : Object {
        /** Maximum text bytes returned per explicit request. */
        private const int MAX_BYTES = 262144;
        /** Maximum number of recent journal records requested from journalctl. */
        private const string JOURNAL_LINES = "--lines=100";

        /** Constructs a fixed argument vector; no user text is evaluated as a command. */
        public static string[] arguments (ServiceRecord record, bool logs) {
            if (logs) {
                return new string[] { "/usr/bin/journalctl", "--no-pager", "--quiet",
                    "--output=short-iso", JOURNAL_LINES,
                    record.user_scope ? "--user" : "--system",
                    (record.user_scope ? "--user-unit=" : "--unit=") + record.name };
            }
            return new string[] { "/usr/bin/systemctl", "--no-pager", "--no-ask-password",
                record.user_scope ? "--user" : "--system", "cat", "--", record.name };
        }

        /** Shows dependency directives from installed files without loading an unloaded unit. */
        public string declared_dependencies (ServiceRecord record, Cancellable request) throws Error {
            var source = read (record, false, request);
            return dependency_directives (source);
        }

        /** Preserves declared unit relationships and source order without claiming resolved edges. */
        internal static string dependency_directives (string source) {
            var output = new StringBuilder ();
            output.append ("Declared dependencies only; not resolved by systemd.\n" +
                "Implicit dependencies and .wants/.requires links may be absent.\n\n");
            string[] keys = { "Requires", "Wants", "Requisite", "BindsTo", "PartOf", "Before",
                "After", "Conflicts", "Upholds", "OnFailure", "OnSuccess", "PropagatesStopTo",
                "StopPropagatedFrom", "RequiresMountsFor", "WantsMountsFor" };
            bool unit_section = false;
            bool continuation = false;
            uint count = 0;
            foreach (var line in source.split ("\n")) {
                var stripped = line.strip ();
                if (stripped.has_prefix ("# /")) {
                    unit_section = false;
                    continuation = false;
                    output.append (stripped + "\n");
                } else if (stripped.has_prefix ("[")) {
                    unit_section = stripped == "[Unit]";
                    continuation = false;
                } else if (unit_section) {
                    int separator = stripped.index_of ("=");
                    if (continuation || (separator > 0 &&
                        stripped.substring (0, separator).strip () in keys)) {
                        output.append (stripped + "\n");
                        count++;
                        continuation = stripped.has_suffix ("\\");
                    }
                }
                if (output.len >= MAX_BYTES / 2) {
                    output.append ("[Declaration output limited]\n");
                    break;
                }
            }
            if (count == 0) {
                output.append ("No visible explicit dependency directives.\n");
            }
            return output.str;
        }

        /** Captures bounded plain text and stops the child on cancellation or truncation. */
        public string read (ServiceRecord record, bool logs, Cancellable request) throws Error {
            request.set_error_if_cancelled ();
            var argv = arguments (record, logs);
            var child = new Subprocess.newv (argv, SubprocessFlags.STDOUT_PIPE |
                SubprocessFlags.STDERR_MERGE);
            var text = new StringBuilder ();
            bool finished = false;
            try {
                var stream = child.get_stdout_pipe ();
                int remaining = MAX_BYTES;
                while (remaining > 0) {
                    request.set_error_if_cancelled ();
                    var block = stream.read_bytes (int.min (remaining, 8192), request);
                    unowned uint8[]? bytes = block.get_data ();
                    if (bytes == null || bytes.length == 0) {
                        child.wait (request);
                        finished = true;
                        if (!child.get_successful ()) {
                            throw new IOError.FAILED ("Command failed: " + text.str.make_valid ());
                        }
                        return text.len == 0 ? "No readable records." : text.str.make_valid ();
                    }
                    for (int index = 0; index < bytes.length; index++) {
                        uint8 byte_value = bytes[index];
                        if (byte_value < 32 && byte_value != 9 && byte_value != 10) {
                            text.append_printf ("\\x%02x", (uint) byte_value);
                        } else {
                            text.append_c ((char) byte_value);
                        }
                    }
                    remaining -= bytes.length;
                }
                text.append ("\n[Output stopped at the byte limit]\n");
                return text.str.make_valid ();
            } finally {
                if (!finished) {
                    child.force_exit ();
                    // The child has been killed; GLib reaps it without using the canceled request.
                    try {
                        child.wait (null);
                    } catch (Error error) {
                        warning ("Unable to reap service output reader: %s", error.message);
                    }
                }
            }
        }
    }
}
