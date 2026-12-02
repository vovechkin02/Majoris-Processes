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
        private string list_processes (Cancellable request) throws Error {
            var sample = sample_processes (request);
            var output = new SnapshotOutput ("processes", sample.time_us,
                "Validated %u of %u observed PIDs; inaccessible metrics are null; CPU is host-normalized.".printf (
                    sample.samples.size (), sample.candidates) +
                (sample.graphics_limited ? " Graphics descriptor budget reached." : ""));
            sample.samples.foreach ((pid, process) => {
                output.process (process);
            });
            return output.finish ();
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
            sample.users.foreach ((uid, record) => {
                output.user (record);
            });
            sample.sessions.foreach ((id, record) => {
                output.user (record);
            });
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
                if (args.length == 2 && args[1] == "list") {
                    output = list_processes (request);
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
