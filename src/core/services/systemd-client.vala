namespace Processes {
    /** Adapts systemd's D-Bus manager and property APIs without a privileged application. */
    internal sealed class SystemdClient : Object {
        /** Well-known manager bus name. */
        private const string DESTINATION = "org.freedesktop.systemd1";
        /** Manager object path. */
        private const string MANAGER_PATH = "/org/freedesktop/systemd1";
        /** Manager method interface. */
        private const string MANAGER = "org.freedesktop.systemd1.Manager";
        /** Generic unit property interface. */
        private const string UNIT = "org.freedesktop.systemd1.Unit";
        /** Service-specific property interface. */
        private const string SERVICE = "org.freedesktop.systemd1.Service";
        /** Per-call read deadline in milliseconds. */
        private const int READ_TIMEOUT_MS = 2000;
        /** Interactive operations allow time for the native authorization agent. */
        private const int ACTION_TIMEOUT_MS = 90000;
        /** Maximum distinct units retained in a snapshot. */
        private const uint MAX_UNITS = 5000;
        /** Maximum individual resource queries per collection. */
        internal const uint MAX_ACCOUNTING = 256;
        /** Overall accounting time budget in microseconds (plus one in-flight call). */
        private const int64 ACCOUNTING_BUDGET_US = 6000000;
        /** Early graphical login window used to qualify cumulative startup observations. */
        private const uint64 STARTUP_WINDOW_US = 120000000;
        /** Connection used only by the owning worker for this request. */
        private DBusConnection connection;
        /** Unique owner resolved on the selected bus. */
        private string owner;
        /** Selected manager scope. */
        private bool user_scope;

        /** Connects to the requested manager without activating an absent service. */
        public SystemdClient (bool user_scope, Cancellable? request = null) throws Error {
            this.user_scope = user_scope;
            connection = Bus.get_sync (user_scope ? BusType.SESSION : BusType.SYSTEM, request);
            var result = connection.call_sync ("org.freedesktop.DBus", "/org/freedesktop/DBus",
                "org.freedesktop.DBus", "GetNameOwner", new Variant ("(s)", DESTINATION),
                new VariantType ("(s)"), DBusCallFlags.NO_AUTO_START, READ_TIMEOUT_MS, request);
            owner = result.get_child_value (0).get_string ();
        }

        /** Reads a complete manager method reply with its expected wire signature. */
        private Variant read_manager (string method, Variant? arguments, string signature,
                                      Cancellable request) throws Error {
            return connection.call_sync (owner, MANAGER_PATH, MANAGER, method, arguments,
                new VariantType (signature), DBusCallFlags.NO_AUTO_START, READ_TIMEOUT_MS, request);
        }

        /** Reads a single interface dictionary for a loaded object. */
        private Variant read_properties (string path, string interface_name, Cancellable request)
            throws Error {
            var result = connection.call_sync (owner, path, "org.freedesktop.DBus.Properties",
                "GetAll", new Variant ("(s)", interface_name), new VariantType ("(a{sv})"),
                DBusCallFlags.NO_AUTO_START, READ_TIMEOUT_MS, request);
            return result.get_child_value (0);
        }

        /** Reads only named properties; bulk service GetAll would also collect environments. */
        private Variant selected_properties (string path, string interface_name, string[] keys,
                                             Cancellable request, int64 deadline_us = 0) throws Error {
            var dictionary = new VariantBuilder (new VariantType ("a{sv}"));
            foreach (var key in keys) {
                request.set_error_if_cancelled ();
                if (deadline_us > 0 && get_monotonic_time () >= deadline_us) {
                    throw new IOError.TIMED_OUT ("Service accounting time budget reached");
                }
                try {
                    var reply = connection.call_sync (owner, path,
                        "org.freedesktop.DBus.Properties", "Get",
                        new Variant ("(ss)", interface_name, key), new VariantType ("(v)"),
                        DBusCallFlags.NO_AUTO_START, READ_TIMEOUT_MS, request);
                    var entry = new Variant ("{sv}", key,
                        reply.get_child_value (0).get_variant ());
                    dictionary.add_value (entry);
                } catch (Error error) {
                    request.set_error_if_cancelled ();
                    // Older managers and unavailable counters may omit individual properties.
                    // Stop on transport failures so the per-scan time budget remains bounded.
                    if (!DBusError.is_remote_error (error)) {
                        throw error;
                    }
                }
            }
            return dictionary.end ();
        }

        /** Accepts only typed systemd property values; absent or differently typed values stay null. */
        public static Variant? value (Variant dictionary, string key, string signature) {
            return dictionary.lookup_value (key, new VariantType (signature));
        }

        /** Reads a typed unsigned process ID or its unavailable sentinel. */
        private static uint read_pid (Variant dictionary) {
            var property = value (dictionary, "MainPID", "u");
            return property == null ? 0 : property.get_uint32 ();
        }

        /** Reads a typed 64-bit counter or a caller-provided unavailable sentinel. */
        private static uint64 read_counter (Variant dictionary, string key, uint64 missing) {
            var property = value (dictionary, key, "t");
            return property == null ? missing : property.get_uint64 ();
        }

        /** Decodes the documented ListUnits tuple, retaining its canonical object path. */
        public static ServiceRecord decode_unit (Variant item, bool user_scope, string owner) {
            var record = new ServiceRecord (item.get_child_value (0).get_string (), user_scope,
                owner);
            record.description = item.get_child_value (1).get_string ();
            record.load_state = item.get_child_value (2).get_string ();
            record.active_state = item.get_child_value (3).get_string ();
            record.sub_state = item.get_child_value (4).get_string ();
            record.object_path = item.get_child_value (6).get_string ();
            return record;
        }

        /** Merges file-only units and startup states into the runtime observations. */
        public static void merge_files (ServiceSnapshot snapshot, Variant files, bool user_scope,
                                        string owner) {
            for (size_t index = 0; index < files.n_children (); index++) {
                var item = files.get_child_value (index);
                var path = item.get_child_value (0).get_string ();
                var name = Path.get_basename (path);
                var record = snapshot.records.lookup (name);
                if (record == null) {
                    if (snapshot.records.size () >= MAX_UNITS) {
                        snapshot.add_warning ("Unit list truncated");
                        break;
                    }
                    record = new ServiceRecord (name, user_scope, owner);
                    snapshot.records.insert (name, record);
                }
                record.file_path = path;
                record.file_state = item.get_child_value (1).get_string ();
            }
        }

        /** Applies optional resource properties without conflating an absent counter with zero. */
        public static void apply_accounting (ServiceRecord record, Variant dictionary) {
            record.main_pid = read_pid (dictionary);
            record.start_us = read_counter (dictionary, "ExecMainStartTimestampMonotonic", 0);
            record.cpu_ns = read_counter (dictionary, "CPUUsageNSec", uint64.MAX);
            record.memory_bytes = read_counter (dictionary, "MemoryCurrent", uint64.MAX);
            record.sample_us = get_monotonic_time ();
        }

        /** Collects runtime and installed units; partial enumeration remains explicitly marked. */
        internal ServiceSnapshot collect (ServiceSnapshot? previous, Cancellable request,
            string? accounting_after = null, uint accounting_limit = MAX_ACCOUNTING) throws Error {
            if (accounting_limit == 0 || accounting_limit > MAX_ACCOUNTING) {
                throw new IOError.INVALID_ARGUMENT ("Invalid service accounting budget");
            }
            var snapshot = new ServiceSnapshot ();
            var loaded = read_manager ("ListUnits", null, "(a(ssssssouso))", request)
                .get_child_value (0);
            for (size_t index = 0; index < loaded.n_children (); index++) {
                request.set_error_if_cancelled ();
                if (snapshot.records.size () >= MAX_UNITS) {
                    snapshot.add_warning ("Runtime unit list truncated");
                    break;
                }
                var record = decode_unit (loaded.get_child_value (index), user_scope, owner);
                snapshot.records.insert (record.name, record);
            }
            try {
                var files = read_manager ("ListUnitFiles", null, "(a(ss))", request);
                merge_files (snapshot, files.get_child_value (0), user_scope, owner);
            } catch (Error error) {
                request.set_error_if_cancelled ();
                snapshot.add_warning ("Installed unit files unavailable: " + error.message);
            }
            // Query active services first; inactive services do not have meaningful live rates.
            var active = new ListStore (typeof (ServiceRecord));
            snapshot.records.foreach ((name, record) => {
                if (name.has_suffix (".service") && record.object_path != "" &&
                    record.active_state != "inactive") {
                    active.append (record);
                }
            });
            active.sort ((left, right) => strcmp (((ServiceRecord) left).name,
                ((ServiceRecord) right).name));
            int64 deadline = get_monotonic_time () + ACCOUNTING_BUDGET_US;
            snapshot.accounting_owner = owner;
            uint start_index = 0;
            uint count = active.get_n_items ();
            if (previous != null && previous.accounting_owner == owner) {
                previous.baselines.foreach ((name, record) => {
                    var current = snapshot.records.lookup (name);
                    if (current != null && current.active_state != "inactive" &&
                        get_monotonic_time () - record.sample_us <= 120000000) {
                        snapshot.baselines.insert (name, record);
                    }
                });
                start_index = next_accounting_index (active, previous.accounting_cursor);
            }
            if (accounting_after != null) {
                start_index = next_accounting_index (active, accounting_after);
            }
            uint failures = 0;
            for (uint index = 0; index < count; index++) {
                request.set_error_if_cancelled ();
                if (index >= accounting_limit || get_monotonic_time () >= deadline) {
                    snapshot.add_warning ("Resource accounting rotates through part of the active list");
                    break;
                }
                var record = (ServiceRecord) active.get_item ((start_index + index) % count);
                snapshot.accounting_cursor = record.name;
                try {
                    var counters = selected_properties (record.object_path, SERVICE,
                        new string[] { "MainPID", "ExecMainStartTimestampMonotonic", "CPUUsageNSec",
                            "MemoryCurrent", "ControlGroup" }, request, deadline);
                    apply_accounting (record, counters);
                    var group = value (counters, "ControlGroup", "s");
                    record.control_group = group == null ? "" : group.get_string ();
                    if (record.main_pid > 0 && record.main_pid <= (uint) int.MAX &&
                        record.start_us > 0 && group != null) {
                        record.identity = read_identity ((int) record.main_pid, group.get_string ());
                        if (record.identity != null) {
                            var verified = selected_properties (record.object_path, SERVICE,
                                new string[] { "MainPID", "ExecMainStartTimestampMonotonic" },
                                request, deadline);
                            if (read_pid (verified) != record.main_pid || read_counter (verified,
                                "ExecMainStartTimestampMonotonic", 0) != record.start_us) {
                                record.identity = null;
                                record.cpu_ns = uint64.MAX;
                                record.memory_bytes = uint64.MAX;
                            }
                        }
                    }
                    record.calculate_rate (snapshot.baselines.lookup (record.name));
                    if (record.identity != null && record.cpu_ns != uint64.MAX) {
                        snapshot.baselines.insert (record.name, record);
                    } else {
                        snapshot.baselines.remove (record.name);
                    }
                } catch (Error error) {
                    request.set_error_if_cancelled ();
                    record.identity = null;
                    snapshot.baselines.remove (record.name);
                    failures++;
                }
            }
            if (failures > 0) {
                snapshot.add_warning ("%u service accounting queries incomplete".printf (failures));
            }
            return snapshot;
        }

        /** Finds the first sorted unit after the previous scan cursor, wrapping at the end. */
        internal static uint next_accounting_index (ListStore active, string cursor) {
            for (uint index = 0; index < active.get_n_items (); index++) {
                var record = (ServiceRecord) active.get_item (index);
                if (strcmp (record.name, cursor) > 0) {
                    return index;
                }
            }
            return 0;
        }

        /** Collects installed user services and maps generated autostart units by SourcePath. */
        public void collect_startup (StartupSnapshot inventory, Cancellable request,
                                     uint64 session_start_us = 0) throws Error {
            if (!user_scope) {
                throw new IOError.PERMISSION_DENIED ("Startup services require the user manager");
            }
            var snapshot = new ServiceSnapshot ();
            var loaded = read_manager ("ListUnits", null, "(a(ssssssouso))", request)
                .get_child_value (0);
            for (size_t index = 0; index < loaded.n_children (); index++) {
                request.set_error_if_cancelled ();
                if (snapshot.records.size () >= MAX_UNITS) {
                    throw new IOError.NO_SPACE ("User unit inventory exceeds the limit");
                }
                var unit = decode_unit (loaded.get_child_value (index), true, owner);
                snapshot.records.insert (unit.name, unit);
            }
            var files = read_manager ("ListUnitFiles", null, "(a(ss))", request);
            merge_files (snapshot, files.get_child_value (0), true, owner);
            if (snapshot.warning != "") {
                inventory.warn (snapshot.warning);
            }
            var rows = new ListStore (typeof (ServiceRecord));
            snapshot.records.foreach ((name, unit) => {
                if (name.has_suffix (".service") && !name.contains ("@.service")) {
                    rows.append (unit);
                }
            });
            rows.sort ((left, right) => strcmp (((ServiceRecord) left).name,
                ((ServiceRecord) right).name));
            int64 deadline = get_monotonic_time () + ACCOUNTING_BUDGET_US;
            uint queried = 0;
            uint failures = 0;
            for (uint index = 0; index < rows.get_n_items (); index++) {
                request.set_error_if_cancelled ();
                var unit = (ServiceRecord) rows.get_item (index);
                var row = new StartupRecord (unit.name);
                row.service = unit;
                row.name = unit.description == "" ? unit.name : unit.description;
                row.path = unit.file_path;
                row.status = unit.file_state;
                row.valid = true;
                row.disabled = unit.file_state == "disabled";
                bool generated = unit.file_state == "generated" ||
                    unit.name.has_suffix ("@autostart.service");
                if (unit.object_path != "" && queried < MAX_ACCOUNTING &&
                    get_monotonic_time () < deadline) {
                    queried++;
                    try {
                        var values = selected_properties (unit.object_path, UNIT, new string[] {
                            "SourcePath", "FragmentPath", "WantedBy", "RequiredBy",
                            "InactiveExitTimestampMonotonic", "ActiveEnterTimestampMonotonic",
                            "ActiveState", "SubState" }, request, deadline);
                        var source = value (values, "SourcePath", "s");
                        var fragment = value (values, "FragmentPath", "s");
                        if (fragment != null && fragment.get_string () != "") {
                            row.path = fragment.get_string ();
                        }
                        var target = source == null ? null : find_startup_source (inventory,
                            source.get_string ());
                        var execution = selected_properties (unit.object_path, SERVICE,
                            new string[] { "ExecStart", "Type" }, request, deadline);
                        var exec = value (execution, "ExecStart", "a(sasbttttuii)");
                        if (exec != null && exec.n_children () > 0) {
                            var first = exec.get_child_value (0);
                            row.executable_path = first.get_child_value (0).get_string ();
                            var argv = first.get_child_value (1).dup_strv ();
                            var command = new StringBuilder ();
                            foreach (var argument in argv) {
                                if (command.len > 0) {
                                    command.append_c (' ');
                                }
                                command.append (Shell.quote (argument));
                                if (command.len > 16384) {
                                    command.truncate (16384);
                                    command.append ("…");
                                    break;
                                }
                            }
                            row.command = command.str.make_valid ();
                        }
                        if (target != null || is_startup_dependency (values)) {
                            var counters = selected_properties (unit.object_path, UNIT,
                                new string[] { "CPUUsageNSec", "IOReadBytes", "IOWriteBytes",
                                    "TasksCurrent", "InactiveExitTimestampMonotonic",
                                    "ActiveEnterTimestampMonotonic", "ActiveState", "SubState" },
                                request, deadline);
                            var type = value (execution, "Type", "s");
                            apply_startup_measurement (row, values, counters,
                                type != null && type.get_string () == "oneshot", session_start_us,
                                (uint64) get_monotonic_time ());
                            if (target != null && !target.disabled) {
                                target.activation_us = row.activation_us;
                                target.cpu_ns = row.cpu_ns;
                                target.io_bytes = row.io_bytes;
                                target.measurement = row.measurement + " (" + unit.name + ")";
                                generated = true;
                            }
                        }
                    } catch (Error error) {
                        request.set_error_if_cancelled ();
                        failures++;
                    }
                }
                if (!generated && unit.file_state != "transient" &&
                    unit.file_state != "alias" && (unit.file_path != "" || row.path != "")) {
                    inventory.records.append (row);
                }
            }
            if (failures > 0 || queried >= MAX_ACCOUNTING || get_monotonic_time () >= deadline) {
                inventory.warn ("User-service activation measurement is partial");
            }
        }

        /** Matches an exact effective desktop source path, never just a basename. */
        private static StartupRecord? find_startup_source (StartupSnapshot inventory, string path) {
            if (path == "") {
                return null;
            }
            for (uint index = 0; index < inventory.records.get_n_items (); index++) {
                var record = (StartupRecord) inventory.records.get_item (index);
                if (record.service == null && record.path == path) {
                    return record;
                }
            }
            return null;
        }

        /** Recognizes direct login/default-target dependencies, not arbitrary active services. */
        internal static bool is_startup_dependency (Variant values) {
            foreach (var key in new string[] { "WantedBy", "RequiredBy" }) {
                var targets = value (values, key, "as");
                if (targets == null) {
                    continue;
                }
                foreach (var target in targets.dup_strv ()) {
                    if (target == "default.target" || target == "graphical-session.target" ||
                        target == "xdg-desktop-autostart.target") {
                        return true;
                    }
                }
            }
            return false;
        }

        /** Derives activation latency and task-free oneshot counters from a stable observation. */
        internal static void apply_startup_measurement (StartupRecord row, Variant before,
                                                        Variant after, bool oneshot,
                                                        uint64 session_start_us = 0,
                                                        uint64 observed_us = 0) {
            uint64 start = read_counter (before, "InactiveExitTimestampMonotonic", 0);
            uint64 end = read_counter (before, "ActiveEnterTimestampMonotonic", 0);
            if (start == 0 || end < start ||
                start != read_counter (after, "InactiveExitTimestampMonotonic", 0) ||
                end != read_counter (after, "ActiveEnterTimestampMonotonic", 0)) {
                return;
            }
            row.activation_us = end - start;
            bool login_activation = session_start_us > 0 && start >= session_start_us &&
                start - session_start_us <= STARTUP_WINDOW_US;
            row.measurement = login_activation ?
                "Activation began within 120 seconds of this graphical login" :
                "Last completed activation; not necessarily the current login";
            var state = value (after, "ActiveState", "s");
            var substate = value (after, "SubState", "s");
            bool active = state != null && state.get_string () == "active";
            bool early_sample = login_activation && active && observed_us >= end &&
                observed_us - session_start_us <= STARTUP_WINDOW_US;
            bool completed_oneshot = oneshot && active && substate != null &&
                substate.get_string () == "exited" &&
                read_counter (after, "TasksCurrent", uint64.MAX) == 0;
            if (!early_sample && !completed_oneshot) {
                return;
            }
            row.cpu_ns = read_counter (after, "CPUUsageNSec", uint64.MAX);
            uint64 read = read_counter (after, "IOReadBytes", uint64.MAX);
            uint64 written = read_counter (after, "IOWriteBytes", uint64.MAX);
            if (read != uint64.MAX && written != uint64.MAX && written < uint64.MAX - read) {
                row.io_bytes = read + written;
            }
            row.measurement += early_sample ?
                "; cumulative unit counters observed during the login window" :
                "; completed oneshot unit counters (not login-exclusive)";
        }

        /** Joins a main PID only when procfs confirms membership and a stable lifetime. */
        private ProcessIdentity? read_identity (int pid, string group) {
            if (group == "" || group == "/") {
                return null;
            }
            var path = "/proc/%d/".printf (pid);
            try {
                string stat;
                FileUtils.get_contents (path + "stat", out stat);
                var before = ProcfsReader.parse_stat (pid, stat, 0);
                if (before == null) {
                    return null;
                }
                string groups;
                FileUtils.get_contents (path + "cgroup", out groups);
                bool belongs = false;
                foreach (var line in groups.split ("\n")) {
                    if (line == "0::" + group || line.has_prefix ("0::" + group + "/")) {
                        belongs = true;
                        break;
                    }
                }
                FileUtils.get_contents (path + "stat", out stat);
                var after = ProcfsReader.parse_stat (pid, stat, 0);
                return belongs && after != null &&
                    before.record.identity.matches (after.record.identity) ?
                    before.record.identity : null;
            } catch (Error error) {
                // Exited, hidden or namespace-mismatched processes are not navigation targets.
                return null;
            }
        }

        /** Reads current unit metadata without loading a file-only unit into the manager. */
        public string inspect (ServiceRecord record, bool dependencies, Cancellable request)
            throws Error {
            verify_owner (record);
            var path_reply = read_manager ("GetUnit", new Variant ("(s)", record.name), "(o)",
                request);
            var dictionary = read_properties (path_reply.get_child_value (0).get_string (), UNIT,
                request);
            string[] keys = dependencies ? new string[] { "Requires", "Wants", "Requisite",
                "BindsTo", "PartOf", "Before", "After", "Conflicts", "RequiredBy", "WantedBy",
                "Triggers", "TriggeredBy" } : new string[] { "Id", "Description", "LoadState",
                "ActiveState", "SubState", "UnitFileState", "FragmentPath", "DropInPaths",
                "SourcePath", "CanStart", "CanStop", "CanReload", "RefuseManualStart",
                "RefuseManualStop" };
            var text = new StringBuilder ();
            foreach (var key in keys) {
                var property = dictionary.lookup_value (key, null);
                text.append_printf ("%s: %s\n", key,
                    property == null ? "—" : property.print (false));
                if (text.len > 262144) {
                    text.append ("\n[Output limited]\n");
                    break;
                }
            }
            if (!dependencies && record.name.has_suffix (".service")) {
                string[] service_keys = { "MainPID", "ControlGroup", "Type", "Result",
                    "ExecMainStatus", "CPUUsageNSec", "MemoryCurrent" };
                var service = selected_properties (path_reply.get_child_value (0).get_string (),
                    SERVICE, service_keys, request);
                foreach (var key in service_keys) {
                    var property = service.lookup_value (key, null);
                    text.append_printf ("%s: %s\n", key,
                        property == null ? "—" : property.print (false));
                }
            }
            return text.str.make_valid ();
        }

        /** Rejects action targets from another manager or an earlier manager owner. */
        private void verify_owner (ServiceRecord record) throws Error {
            if (record.user_scope != user_scope || record.owner != owner) {
                throw new IOError.FAILED ("The service manager changed. Refresh before continuing.");
            }
        }

        /** Sends a fixed manager mutation, with interactive authorization only when requested. */
        private Variant mutate (string method, Variant? args, string signature, bool authorize)
            throws Error {
            var flags = DBusCallFlags.NO_AUTO_START;
            if (authorize) {
                flags |= DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION;
            }
            return connection.call_sync (owner, MANAGER_PATH, MANAGER, method, args,
                new VariantType (signature), flags, ACTION_TIMEOUT_MS, null);
        }

        /** Checks the current unit-file state before requesting a persistent user startup change. */
        public string set_user_startup (ServiceRecord record, bool enabled, Cancellable request)
            throws Error {
            if (!user_scope || !record.user_scope || !record.name.has_suffix (".service")) {
                throw new IOError.PERMISSION_DENIED ("Only user services can be changed here");
            }
            verify_owner (record);
            var reply = read_manager ("GetUnitFileState", new Variant ("(s)", record.name),
                "(s)", request);
            var expected = enabled ? "disabled" : "enabled";
            if (record.file_state != expected || reply.get_child_value (0).get_string () != expected) {
                throw new IOError.BUSY ("Service startup state changed; refresh and try again");
            }
            return change_startup (record, enabled, false);
        }

        /** Maps an allowlisted operation to systemd and observes the exact queued job result. */
        public string perform (ServiceRecord record, string operation, bool authorize) throws Error {
            verify_owner (record);
            string method;
            switch (operation) {
                case "start":
                    method = "StartUnit";
                    break;
                case "stop":
                    method = "StopUnit";
                    break;
                case "restart":
                    method = "RestartUnit";
                    break;
                case "reload":
                    method = "ReloadUnit";
                    break;
                case "reset":
                    mutate ("ResetFailedUnit", new Variant ("(s)", record.name), "()", authorize);
                    return "Failed state reset requested successfully.";
                case "enable":
                case "disable":
                    return change_startup (record, operation == "enable", authorize);
                default:
                    throw new IOError.INVALID_ARGUMENT ("Unsupported service operation");
            }
            return track_job (record.name, method, authorize);
        }

        /** Waits for the exact JobRemoved path on a private subscribed bus connection. */
        private string track_job (string name, string method, bool authorize) throws Error {
            var context = new MainContext ();
            context.push_thread_default ();
            DBusConnection? bus = null;
            uint subscription = 0;
            try {
                var bus_type = user_scope ? BusType.SESSION : BusType.SYSTEM;
                var address = bus_type.get_address_sync ();
                bus = new DBusConnection.for_address_sync (address,
                    DBusConnectionFlags.AUTHENTICATION_CLIENT |
                    DBusConnectionFlags.MESSAGE_BUS_CONNECTION, null, null);
                var events = new HashTable<string, string> (str_hash, str_equal);
                subscription = bus.signal_subscribe (owner, MANAGER, "JobRemoved", MANAGER_PATH,
                    null, DBusSignalFlags.NONE, (connection, sender, path, iface, signal_name, args) => {
                        if (args.is_of_type (new VariantType ("(uoss)")) &&
                            events.size () < 4096) {
                            events.insert (args.get_child_value (1).get_string (),
                                args.get_child_value (3).get_string ());
                        }
                    });
                bus.call_sync (owner, MANAGER_PATH, MANAGER, "Subscribe", null,
                    new VariantType ("()"), DBusCallFlags.NO_AUTO_START, READ_TIMEOUT_MS, null);
                var flags = DBusCallFlags.NO_AUTO_START;
                if (authorize) {
                    flags |= DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION;
                }
                var reply = bus.call_sync (owner, MANAGER_PATH, MANAGER, method,
                    new Variant ("(ss)", name, "fail"), new VariantType ("(o)"), flags,
                    ACTION_TIMEOUT_MS, null);
                var job = reply.get_child_value (0).get_string ();
                int64 deadline = get_monotonic_time () + 90000000;
                while (get_monotonic_time () < deadline && !bus.is_closed ()) {
                    for (uint index = 0; index < 64 && context.pending (); index++) {
                        context.iteration (false);
                    }
                    var outcome = events.lookup (job);
                    if (outcome != null) {
                        return outcome == "done" ? "Job completed successfully." :
                            "Job completed with result: " + outcome;
                    }
                    Thread.usleep (20000);
                }
                return "Job accepted: " + job + ". Final result not observed; refresh the state.";
            } finally {
                if (bus != null) {
                    if (subscription != 0) {
                        bus.signal_unsubscribe (subscription);
                    }
                    try {
                        bus.close_sync (null);
                    } catch (Error error) {
                        // The private connection may already have disconnected.
                    }
                }
                context.pop_thread_default ();
            }
        }

        /** Resolves a service from a verified process lifetime through the selected manager. */
        public ServiceRecord service_for_process (ProcessIdentity identity, Cancellable request)
            throws Error {
            var path = "/proc/%d/".printf (identity.pid);
            string stat;
            FileUtils.get_contents (path + "stat", out stat);
            var before = ProcfsReader.parse_stat (identity.pid, stat, 0);
            if (before == null || !before.record.identity.matches (identity)) {
                throw new IOError.NOT_FOUND ("Process lifetime changed");
            }
            var reply = read_manager ("GetUnitByPID", new Variant ("(u)", (uint) identity.pid),
                "(o)", request);
            var unit_path = reply.get_child_value (0).get_string ();
            var fields = read_properties (unit_path, UNIT, request);
            var id = value (fields, "Id", "s");
            if (id == null || !id.get_string ().has_suffix (".service")) {
                throw new IOError.NOT_FOUND ("The manager did not resolve a service for this process");
            }
            var service = selected_properties (unit_path, SERVICE,
                new string[] { "ControlGroup" }, request);
            var group = value (service, "ControlGroup", "s");
            if (group == null) {
                throw new IOError.NOT_FOUND ("Service control group unavailable");
            }
            var observed = read_identity (identity.pid, group.get_string ());
            if (observed == null || !observed.matches (identity)) {
                throw new IOError.NOT_FOUND ("Service membership or process identity changed");
            }
            var record = new ServiceRecord (id.get_string (), user_scope, owner);
            record.object_path = unit_path;
            return record;
        }

        /** Changes persistent enablement and reloads the manager; reports partial success honestly. */
        private string change_startup (ServiceRecord record, bool enable, bool authorize)
            throws Error {
            string[] names = { record.name };
            var units = new Variant.strv (names);
            Variant[] args = enable ? new Variant[] { units, new Variant.boolean (false),
                new Variant.boolean (false) } : new Variant[] { units, new Variant.boolean (false) };
            mutate (enable ? "EnableUnitFiles" : "DisableUnitFiles", new Variant.tuple (args),
                enable ? "(ba(sss))" : "(a(sss))", authorize);
            try {
                mutate ("Reload", null, "()", authorize);
            } catch (Error error) {
                return "Unit-file request succeeded, but manager reload was not confirmed: " +
                    error.message;
            }
            return "Unit-file request succeeded and manager reloaded. Check the startup state.";
        }
    }
}
