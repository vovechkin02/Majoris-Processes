namespace Processes {
    /** Coordinates the two startup inventory sources and their distinct mutation contracts. */
    internal sealed class StartupCatalog : Object {
        /** Collects effective XDG entries even when the user manager is unavailable. */
        public StartupSnapshot collect (Cancellable request) throws Error {
            var result = new AutostartStore ().collect (request);
            try {
                uint64 session_start_us = 0;
                try {
                    session_start_us = new LogindClient (request)
                        .current_graphical_session_start (request);
                } catch (Error error) {
                    request.set_error_if_cancelled ();
                    result.warn ("Graphical login timestamp unavailable");
                }
                new SystemdClient (true, request).collect_startup (result, request,
                    session_start_us);
            } catch (Error error) {
                request.set_error_if_cancelled ();
                result.warn ("User service manager unavailable: " + error.message);
            }
            try {
                apply_retained (result, HistoryClient.run ("startup-report", 0, request));
            } catch (Error error) {
                request.set_error_if_cancelled ();
                result.warn ("Retained startup measurements unavailable");
            }
            try {
                apply_publishers (result, request);
            } catch (Error error) {
                request.set_error_if_cancelled ();
                result.warn ("Debian package maintainers unavailable");
            }
            return result;
        }

        /** Fills absent publisher metadata with explicitly labeled installed-package maintainers. */
        private void apply_publishers (StartupSnapshot inventory, Cancellable request) throws Error {
            var catalog = new PackageCatalog ();
            string[] paths = {};
            for (uint index = 0; index < inventory.records.get_n_items (); index++) {
                var row = (StartupRecord) inventory.records.get_item (index);
                if (row.publisher == "") {
                    var path = row.service != null ? row.executable_path :
                        AutostartStore.executable (row.command) ?? "";
                    paths += path;
                }
            }
            catalog.resolve (paths, request);
            var maintainers = new HashTable<string, string> (str_hash, str_equal);
            for (uint index = 0; index < inventory.records.get_n_items (); index++) {
                request.set_error_if_cancelled ();
                var row = (StartupRecord) inventory.records.get_item (index);
                if (row.publisher != "") {
                    continue;
                }
                var path = row.service != null ? row.executable_path :
                    AutostartStore.executable (row.command) ?? "";
                var package = catalog.lookup (path);
                if (package == "") {
                    continue;
                }
                if (!maintainers.contains (package)) {
                    maintainers.insert (package, PackageCatalog.maintainer (package, request));
                }
                var maintainer = maintainers.lookup (package) ?? "";
                if (maintainer != "") {
                    row.publisher = "Debian maintainer: " + maintainer;
                }
            }
        }

        /** Fills missing live metrics from the newest matching retained unit or source path. */
        internal static void apply_retained (StartupSnapshot inventory, string text) {
            foreach (var line in text.split ("\n")) {
                var fields = line.split ("\t");
                if (fields.length != 5 && fields.length != 7) {
                    continue;
                }
                var unit = Uri.unescape_string (fields[0]);
                var source = Uri.unescape_string (fields[1]);
                int64 observed = ProcfsReader.counter (fields[2]);
                if (unit == null || source == null || observed < 0 || observed > 253402214399L) {
                    continue;
                }
                for (uint index = 0; index < inventory.records.get_n_items (); index++) {
                    var row = (StartupRecord) inventory.records.get_item (index);
                    bool matches = row.service != null ? row.id == unit :
                        source != "" && row.path == source;
                    if (!matches || row.measurement.has_prefix ("Retained") ||
                        row.cpu_ns != uint64.MAX || row.io_bytes != uint64.MAX) {
                        continue;
                    }
                    int64 cpu = ProcfsReader.counter (fields[3]);
                    int64 io = ProcfsReader.counter (fields[4]);
                    if (cpu < 0 && io < 0) {
                        continue;
                    }
                    row.cpu_ns = cpu < 0 ? uint64.MAX : (uint64) cpu;
                    row.io_bytes = io < 0 ? uint64.MAX : (uint64) io;
                    bool app_scope = fields.length == 7 && fields[6] == "direct-marked-app-scope";
                    var inferred = fields.length == 7 && fields[6] == "direct-executable-candidate";
                    bool direct = fields.length == 7 &&
                        (fields[6] == "direct-marked-observation" || app_scope || inferred);
                    int64 duration = fields.length == 7 ? ProcfsReader.counter (fields[5]) : -1;
                    if (!direct && duration >= 0 && row.activation_us == uint64.MAX) {
                        row.activation_us = (uint64) duration;
                    }
                    row.measurement = (direct ? "Retained direct autostart marker observation" :
                        "Retained graphical-login unit counters") + " (UTC " +
                        new DateTime.from_unix_utc (observed).format ("%Y-%m-%d %H:%M") +
                        "); " + (direct ? "first 15 seconds of one observed process lifetime" :
                        "observed within 120 seconds of login") + "; not exact startup cost.";
                    if (inferred) {
                        row.measurement = "Retained executable-match startup candidate; " +
                            "launch cause is unverified; not exact startup cost.";
                    }
                    if (app_scope) {
                        row.measurement += " User-manager scope; session attribution inferred from the recent login.";
                    }
                    if (duration >= 0) {
                        row.measurement += " · " + (direct ? "Observed age: " : "Activation duration: ") +
                            "%.2f s".printf (duration / 1000000.0);
                    }
                }
            }
        }

        /** Restricts service changes to the current user manager and persistent enablement. */
        public static bool can_set_enabled (StartupRecord row, bool enabled) {
            if (row.service == null) {
                return row.valid && row.disabled == enabled;
            }
            return row.service.user_scope && (enabled ? row.status == "disabled" :
                row.status == "enabled");
        }

        /** Dispatches an explicit enablement request to the owning backend. */
        public string set_enabled (StartupRecord row, bool enabled, Cancellable request)
            throws Error {
            if (!can_set_enabled (row, enabled)) {
                throw new IOError.NOT_SUPPORTED ("This entry cannot be changed to that state");
            }
            if (row.service != null) {
                return new SystemdClient (true, request).set_user_startup (row.service,
                    enabled, request);
            }
            new AutostartStore ().set_enabled (row, enabled, request);
            return "User autostart configuration saved; applies at a subsequent login.";
        }
    }
}
