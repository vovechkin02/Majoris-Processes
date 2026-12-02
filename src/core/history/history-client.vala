namespace Processes {
    /** Immutable report and collector metadata returned by the history command. */
    internal sealed class HistoryReport : Object {
        /** Retention in UTC calendar days. */
        public int retention { get; private set; }
        /** Last successful collector sample, or zero before the first sample. */
        public int64 last_sample { get; private set; }
        /** Whether the report exceeded its bounded row limit. */
        public bool truncated { get; private set; }
        /** Current systemd user service status. */
        public string service { get; private set; }
        /** Report rows, owned by this main-context snapshot. */
        public ListStore rows { get; private set; }

        /** Parses the fixed wire protocol; invalid output is never published as an empty report. */
        public HistoryReport (string text) throws IOError {
            rows = new ListStore (typeof (HistoryRecord));
            var lines = text.split ("\n");
            var header = lines[0].split ("\t");
            int days = 0;
            int64 last = 0;
            if (header.length != 5 || (header[0] != "history-v1" && header[0] != "history-v2" &&
                header[0] != "history-v3" && header[0] != "history-v4") ||
                !int.try_parse (header[1], out days) ||
                !(days == 7 || days == 30 || days == 90 || days == 365) ||
                !int64.try_parse (header[2], out last) || last < 0 || last > 253402214399L ||
                !(header[3] == "0" || header[3] == "1")) {
                throw new IOError.INVALID_DATA ("Invalid history report header");
            }
            retention = days;
            last_sample = last;
            truncated = header[3] == "1";
            service = Uri.unescape_string (header[4]) ?? "Unknown";
            for (int index = 1; index < lines.length; index++) {
                if (lines[index] == "" && index == lines.length - 1) {
                    break;
                }
                var fields = lines[index].split ("\t");
                if (fields.length != (header[0] == "history-v1" ? 11 : (header[0] == "history-v2" ? 13 :
                    (header[0] == "history-v3" ? 15 : 16)))) {
                    throw new IOError.INVALID_DATA ("History row does not match protocol version");
                }
                rows.append (new HistoryRecord (fields));
            }
        }
    }

    /** Adapts the installed Python history service command to a bounded GUI operation. */
    internal sealed class HistoryClient : Object {
        /** Runs fixed arguments without a shell; errors retain the owning command diagnostic. */
        public static string run (string command, int days, Cancellable? request) throws Error {
            string[] argv = { "/usr/bin/python3", "-B", HISTORY_HELPER, command };
            if (command == "report" || command == "export" || command == "retention" ||
                command == "devices" || command == "startup-report" || command == "battery-series" ||
                command == "unit-report-text") {
                argv += days.to_string ();
            }
            var child = new Subprocess.newv (argv, SubprocessFlags.STDOUT_PIPE |
                SubprocessFlags.STDERR_PIPE);
            try {
                string? output;
                string? failure;
                child.communicate_utf8 (null, request, out output, out failure);
                if (!child.get_successful ()) {
                    throw new IOError.FAILED (failure ?? "History command failed");
                }
                return output ?? "";
            } catch (Error error) {
                child.force_exit ();
                try {
                    child.wait (null);
                } catch (Error wait_error) {
                    warning ("Unable to reap history command: %s", wait_error.message);
                }
                throw error;
            }
        }
    }
}
