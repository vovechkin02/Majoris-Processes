namespace Processes {
    /** Headless read operations share the desktop monitoring readers and Linux action helper. */
    internal sealed class SnapshotCommand : Object {
        /** One coordinator per invocation; no compositor or graphical session is required. */
        private SnapshotCoordinator coordinator = new SnapshotCoordinator ();
        /** Minimum observation interval for counter deltas in one-shot commands. */
        private const ulong SAMPLE_INTERVAL_US = 1000000;

        /** Collects two comparable process observations instead of presenting initial zero rates. */
        private ProcessSnapshot sample_processes (Cancellable request) throws Error {
            coordinator.collect_processes (request);
            Thread.usleep (SAMPLE_INTERVAL_US);
            return coordinator.collect_processes (request);
        }

        /** Encodes visible processes; lack of permission or visibility remains explicit. */
        private string list_processes (Cancellable request, bool shared = false) throws Error {
            var sample = sample_processes (request);
            var output = new SnapshotOutput ("processes", sample.time_us,
                "Validated %u of %u observed PIDs; inaccessible metrics are null; CPU is host-normalized.".printf (
                    sample.samples.size (), sample.candidates) +
                (sample.graphics_limited ? " Graphics descriptor budget reached." : ""));
            sample.samples.foreach ((pid, process) => {
                output.process (process, shared);
            });
            return output.finish (null, sample, shared);
        }

        /** Encodes all existing performance resources using the desktop collector. */
        private string performance (Cancellable request) throws Error {
            coordinator.collect_performance (request);
            Thread.usleep (SAMPLE_INTERVAL_US);
            var sample = coordinator.collect_performance (request);
            var output = new SnapshotOutput ("performance", sample.time_us,
                "Measurements reflect the collector's kernel namespace and permissions.");
            for (uint index = 0; index < sample.resources.length; index++) {
                var resource = sample.resources.get (index);
                for (uint slot = 0; slot < resource.metrics.length; slot++) {
                    output.metric (resource, resource.metrics.get (slot));
                }
            }
            return output.finish ();
        }

        /** Queries only the selected systemd manager; unavailable managers return an error. */
        private string services (bool user_scope, Cancellable request, string after = "",
            uint limit = 256) throws Error {
            var client = new SystemdClient (user_scope, request);
            // Both observations must cover the same accounting page to calculate rates.
            var baseline = client.collect (null, request, after, limit);
            Thread.usleep (SAMPLE_INTERVAL_US);
            var sample = client.collect (baseline, request, after, limit);
            var output = new SnapshotOutput ("services", get_monotonic_time (), sample.warning);
            sample.records.foreach ((name, record) => {
                output.service (record);
            });
            return output.finish (sample.accounting_cursor);
        }

        /** Combines login-manager metadata with the same visible process accounting as GTK. */
        private string users (Cancellable request) throws Error {
            UserSnapshot sample;
            try {
                sample = new LogindClient (request).collect (request);
            } catch (Error error) {
                request.set_error_if_cancelled ();
                sample = new UserSnapshot ();
                sample.warning = "Login manager unavailable: " + error.message;
            }
            var processes = sample_processes (request);
            sample.account (processes);
            var output = new SnapshotOutput ("users", processes.time_us,
                "Visible process owners and login-manager sessions; resident memory may count shared pages. " +
                sample.warning);
            var boot = current_boot ();
            sample.users.foreach ((uid, record) => {
                output.user (record, login_identity (record, boot));
            });
            sample.sessions.foreach ((id, record) => {
                output.user (record, login_identity (record, boot));
            });
            return output.finish ();
        }

        /** Reads the local boot ID; missing identity disables administrative tokens. */
        private string current_boot () {
            try {
                string value;
                FileUtils.get_contents ("/proc/sys/kernel/random/boot_id", out value);
                return value.strip ();
            } catch (Error error) {
                return "";
            }
        }

        /** Binds a login selection to the boot, unique bus owner and observed lifetime. */
        private string login_identity (UserRecord record, string boot) {
            if (boot == "" || record.timestamp == 0 || record.path == "" || record.owner == "") {
                return "";
            }
            return Checksum.compute_for_string (ChecksumType.SHA256, boot + "\n" + record.key ());
        }

        /** Reuses the logind client for confirmed operations without interactive escalation. */
        private string login_control (string target, string identity, string action,
                                      Cancellable request) throws Error {
            if (identity.length != 64 || target.length > 1024) {
                throw new IOError.INVALID_ARGUMENT ("Invalid login target or identity");
            }
            var client = new LogindClient (request);
            var sample = client.collect (request);
            UserRecord? record = null;
            if (target.has_prefix ("uid:")) {
                var text = target.substring (4);
                uint uid;
                if (uint.try_parse (text, out uid) && uid.to_string () == text) {
                    record = sample.users.lookup (uid);
                }
            } else if (target.has_prefix ("session:")) {
                record = sample.sessions.lookup (target.substring (8));
            }
            if (record == null || login_identity (record, current_boot ()) != identity) {
                throw new IOError.NOT_FOUND ("Login target changed; refresh users first");
            }
            client.perform (record, action, false);
            var output = new SnapshotOutput ("session-control", get_monotonic_time (),
                "Login operation requested; refresh to verify final state.");
            output.operation_result (target, action);
            return output.finish ();
        }

        /** Binds startup mutations to the effective source, content and manager state. */
        private string startup_identity (StartupRecord record, string boot) {
            if (boot == "") {
                return "";
            }
            var service = record.service;
            string source;
            if (service != null) {
                source = service.owner + "\n" + service.name + "\n" + service.file_path +
                    "\n" + service.file_state;
            } else {
                if (!record.valid || record.digest == "" || record.etag == "") {
                    return "";
                }
                source = record.path + "\n" + record.digest + "\n" + record.etag;
            }
            return Checksum.compute_for_string (ChecksumType.SHA256, boot + "\n" + source);
        }

        /** Lists the same effective XDG and current-user systemd startup records as GTK. */
        private string startup (Cancellable request) throws Error {
            var inventory = new StartupCatalog ().collect (request);
            var output = new SnapshotOutput ("startup", get_monotonic_time (), inventory.warning);
            var boot = current_boot ();
            for (uint index = 0; index < inventory.records.get_n_items (); index++) {
                var row = inventory.records.get_item (index) as StartupRecord;
                if (row != null) {
                    output.startup (row, startup_identity (row, boot));
                }
            }
            return output.finish ();
        }

        /** Dispatches confirmed startup changes through the existing owning backends. */
        private string startup_control (string target, string identity, string action,
                                        string name, string command, Cancellable request) throws Error {
            bool editing = action == "add" || action == "edit";
            if (!editing && (name != "" || command != "")) {
                throw new IOError.INVALID_ARGUMENT ("Only add and edit accept entry contents");
            }
            var catalog = new StartupCatalog ();
            var store = new AutostartStore ();
            if (action == "add" && target == "" && identity == "") {
                store.save (null, name, command, request);
            } else {
                if (identity.length != 64 || target.length > 4096) {
                    throw new IOError.INVALID_ARGUMENT ("Invalid startup target or identity");
                }
                var inventory = catalog.collect (request);
                var boot = current_boot ();
                StartupRecord? selected = null;
                for (uint index = 0; index < inventory.records.get_n_items (); index++) {
                    var row = inventory.records.get_item (index) as StartupRecord;
                    if (row != null && row.id == target && startup_identity (row, boot) == identity) {
                        selected = row;
                        break;
                    }
                }
                if (selected == null) {
                    throw new IOError.NOT_FOUND ("Startup entry changed; refresh first");
                }
                if (action == "enable" || action == "disable") {
                    catalog.set_enabled (selected, action == "enable", request);
                } else if (selected.service == null && action == "edit") {
                    store.save (selected, name, command, request);
                } else if (selected.service == null && action == "remove") {
                    store.remove (selected, request);
                } else {
                    throw new IOError.NOT_SUPPORTED ("Unsupported startup operation");
                }
            }
            var output = new SnapshotOutput ("startup-control", get_monotonic_time (),
                "Startup settings changed for the current user; refresh to verify.");
            output.operation_result (target, action);
            return output.finish ();
        }

        /** Validates a canonical positive PID without accepting path or option fragments. */
        private int parse_pid (string value) throws Error {
            int pid;
            if (!int.try_parse (value, out pid) || pid <= 0 || pid.to_string () != value) {
                throw new IOError.INVALID_ARGUMENT ("PID must be a positive decimal integer");
            }
            return pid;
        }

        /** Inspects the observed lifetime, omitting environment variables from CLI inspection. */
        private string inspect (int pid, string section, Cancellable request, string? expected = null) throws Error {
            uint index;
            switch (section) {
                case "general":
                    index = 0;
                    break;
                case "resources":
                    index = 1;
                    break;
                case "threads":
                    index = 2;
                    break;
                case "files":
                    index = 3;
                    break;
                case "maps":
                    index = 4;
                    break;
                case "network":
                    index = 5;
                    break;
                case "security":
                    index = 6;
                    break;
                case "limits":
                    index = 8;
                    break;
                case "diagnostics":
                    index = 9;
                    break;
                default:
                    throw new IOError.INVALID_ARGUMENT ("Unknown inspection section");
            }
            var snapshot = coordinator.collect_processes (request);
            var sample = snapshot.samples.lookup (pid);
            if (sample == null) {
                throw new IOError.NOT_FOUND ("Process is not visible");
            }
            var identity = sample.record.identity;
            if (expected != null && expected != identity.start_time_ticks.to_string ()) {
                throw new IOError.NOT_FOUND ("Process lifetime changed");
            }
            var report = new ProcessInspector ().inspect (identity, index, request);
            var output = new SnapshotOutput ("inspection", get_monotonic_time ());
            output.inspection (identity, report);
            return output.finish ();
        }

        /** Executes only a native lifetime-checked signal under the caller's existing credentials. */
        private string signal_process (int pid, string ticks, string action) throws Error {
            uint64 start;
            if (!uint64.try_parse (ticks, out start) || ticks != start.to_string ()) {
                throw new IOError.INVALID_ARGUMENT ("Invalid process start ticks");
            }
            int operation;
            switch (action) {
                case "terminate":
                    operation = ProcessActions.TERMINATE;
                    break;
                case "force":
                    operation = ProcessActions.FORCE_STOP;
                    break;
                case "suspend":
                    operation = ProcessActions.SUSPEND;
                    break;
                case "resume":
                    operation = ProcessActions.RESUME;
                    break;
                default:
                    throw new IOError.INVALID_ARGUMENT ("Unknown signal operation");
            }
            var identity = new ProcessIdentity (pid, start);
            int result = Native.send_signal (pid, start, operation);
            if (result != 0) {
                throw new IOError.FAILED ("Signal rejected: " + strerror (result));
            }
            var output = new SnapshotOutput ("signal", get_monotonic_time ());
            output.signal_result (identity, action);
            return output.finish ();
        }

        /** Applies a confirmed I/O priority without privilege escalation. */
        private string io_priority (int pid, string ticks, string policy) throws Error {
            uint64 start;
            if (!uint64.try_parse (ticks, out start) || ticks != start.to_string ()) {
                throw new IOError.INVALID_ARGUMENT ("Invalid process start ticks");
            }
            int priority_class = 0;
            int level = 0;
            if (policy == "idle") {
                priority_class = 3;
            } else if (policy != "default") {
                priority_class = 2;
                if (!int.try_parse (policy, out level) || level < 0 || level > 7 ||
                    policy != level.to_string ()) {
                    throw new IOError.INVALID_ARGUMENT ("Expected default, idle or level 0–7");
                }
            }
            int result = Native.set_io_priority (pid, start, priority_class, level);
            if (result != 0) {
                throw new IOError.FAILED ("Not fully applied; earlier threads may have changed: " +
                    strerror (result));
            }
            var output = new SnapshotOutput ("io-priority", get_monotonic_time (),
                "Observed threads only; the operation is not atomic.");
            output.scheduling_result (new ProcessIdentity (pid, start), policy);
            return output.finish ();
        }

        /** Updates observed threads using the existing native lifetime guards. */
        private string scheduling (string kind, int pid, string ticks, string policy) throws Error {
            uint64 start;
            if (!uint64.try_parse (ticks, out start) || start == 0 || ticks != start.to_string ()) {
                throw new IOError.INVALID_ARGUMENT ("Invalid process start ticks");
            }
            int result;
            if (kind == "nice") {
                int priority;
                if (!int.try_parse (policy, out priority) || priority < -20 || priority > 19 ||
                    policy != priority.to_string ()) {
                    throw new IOError.INVALID_ARGUMENT ("Expected nice value -20 through 19");
                }
                result = Native.set_nice (pid, start, priority);
            } else if (kind == "scheduler" && policy.has_prefix ("rt-")) {
                var fields = policy.split (":");
                int priority = 0;
                if (fields.length == 1 && policy == "rt-normal") {
                    result = Native.set_realtime (pid, start, 0, 0);
                } else if (fields.length == 2 &&
                    (fields[0] == "rt-fifo" || fields[0] == "rt-rr") &&
                    int.try_parse (fields[1], out priority) && priority >= 1 && priority <= 10 &&
                    fields[1] == priority.to_string ()) {
                    result = Native.set_realtime (pid, start,
                        fields[0] == "rt-fifo" ? 1 : 2, priority);
                } else {
                    throw new IOError.INVALID_ARGUMENT ("Expected rt-fifo:1..10, rt-rr:1..10 or rt-normal");
                }
            } else if (kind == "scheduler") {
                int selected;
                switch (policy) {
                    case "normal":
                        selected = 0;
                        break;
                    case "batch":
                        selected = 3;
                        break;
                    case "idle":
                        selected = 5;
                        break;
                    default:
                        throw new IOError.INVALID_ARGUMENT ("Expected normal, batch or idle");
                }
                result = Native.set_scheduler (pid, start, selected);
            } else {
                if (policy.length == 0 || policy.length > 4096) {
                    throw new IOError.INVALID_ARGUMENT ("Invalid CPU list");
                }
                result = Native.set_affinity (pid, start, policy);
            }
            if (result != 0) {
                throw new IOError.FAILED ("Not fully applied; earlier threads may have changed: " +
                    strerror (result));
            }
            var output = new SnapshotOutput (kind, get_monotonic_time (),
                "Observed threads only; the operation is not atomic.");
            output.scheduling_result (new ProcessIdentity (pid, start), policy, kind);
            return output.finish ();
        }

        /** Dispatches the internal JSON protocol using exact command and argument counts. */
        public int run (string[] args) {
            var request = new Cancellable ();
            try {
                string output;
                if (args.length == 2 && (args[1] == "list" || args[1] == "list-shared")) {
                    output = list_processes (request, args[1] == "list-shared");
                } else if (args.length == 2 && args[1] == "performance") {
                    output = performance (request);
                } else if (args.length == 3 && args[1] == "services" &&
                    (args[2] == "system" || args[2] == "user")) {
                    output = services (args[2] == "user", request);
                } else if (args.length == 5 && args[1] == "services" &&
                    (args[2] == "system" || args[2] == "user")) {
                    uint limit = 0;
                    if (args[3].length > 1024 || !uint.try_parse (args[4], out limit) ||
                        limit == 0 || limit > 256) {
                        throw new IOError.INVALID_ARGUMENT ("Invalid service accounting page");
                    }
                    output = services (args[2] == "user", request, args[3], limit);
                } else if (args.length == 2 && args[1] == "users") {
                    output = users (request);
                } else if (args.length == 6 && args[1] == "session-control" &&
                    args[5] == "--yes") {
                    output = login_control (args[2], args[3], args[4], request);
                } else if (args.length == 2 && args[1] == "startup") {
                    output = startup (request);
                } else if (args.length == 8 && args[1] == "startup-control" &&
                    args[7] == "--yes") {
                    output = startup_control (args[2], args[3], args[4], args[5], args[6], request);
                } else if (args.length == 4 && args[1] == "inspect") {
                    output = inspect (parse_pid (args[2]), args[3], request);
                } else if (args.length == 5 && args[1] == "inspect") {
                    output = inspect (parse_pid (args[2]), args[3], request, args[4]);
                } else if (args.length == 6 && (args[1] == "nice" || args[1] == "affinity" || args[1] == "scheduler") &&
                    args[5] == "--yes") {
                    output = scheduling (args[1], parse_pid (args[2]), args[3], args[4]);
                } else if (args.length == 6 && args[1] == "signal" && args[5] == "--yes") {
                    output = signal_process (parse_pid (args[2]), args[3], args[4]);
                } else if (args.length == 6 && args[1] == "io-priority" && args[5] == "--yes") {
                    output = io_priority (parse_pid (args[2]), args[3], args[4]);
                } else {
                    stderr.printf ("Invalid snapshot command or missing explicit confirmation.\n");
                    return 2;
                }
                stdout.printf ("%s\n", output);
                return 0;
            } catch (Error error) {
                stderr.printf ("%s\n", error.message);
                return 1;
            }
        }
    }
}
