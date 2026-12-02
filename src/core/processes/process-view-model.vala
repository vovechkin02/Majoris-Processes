namespace Processes {
    /** Converts a scan into filtered, sorted process trees without depending on GTK. */
    internal sealed class ProcessViewModel : Object {
        /** Application and category grouping. */
        public const uint APPLICATIONS = 0;
        /** Parent-child hierarchy. */
        public const uint TREE = 1;
        /** Flat process list. */
        public const uint FLAT = 2;
        /** Exact cgroup membership, grouped without pretending to count invisible descendants. */
        public const uint CGROUPS = 3;
        /** Nearest enclosing service or scope, with the full path retained as identity. */
        public const uint SERVICES = 4;
        /** The latest immutable snapshot, owned by the caller and retained here. */
        private ProcessSnapshot snapshot;
        /** Case-folded search string. */
        private string query;
        /** Optional exact, case-sensitive cgroup subtree search. */
        private string scope_query;
        /** Optional exact numeric owner filter extracted from a uid: search prefix. */
        private string uid_query;
        /** Filter index corresponding to the UI choices. */
        private uint filter;
        /** Sort column index corresponding to the UI choices. */
        private uint sort;
        /** Whether the sort comparison is reversed. */
        private bool descending;
        /** Lifetime keys included by the selected-only filter. */
        private HashTable<string, bool> selected;

        /** Captures one view configuration for a single model construction. */
        public ProcessViewModel (ProcessSnapshot snapshot, string query, uint filter,
                                 uint sort, bool descending, HashTable<string, bool> selected) {
            this.snapshot = snapshot;
            this.query = query.strip ().casefold ();
            scope_query = query.has_prefix ("cgroup:/") ? query.substring (7) : "";
            uid_query = "";
            if (this.query.has_prefix ("uid:")) {
                var parts = this.query.substring (4).split (" ", 2);
                uid_query = parts[0];
                this.query = parts.length > 1 ? parts[1].strip () : "";
                if (uid_query == "") {
                    uid_query = "invalid";
                }
            }
            this.filter = filter;
            this.sort = sort;
            this.descending = descending;
            this.selected = selected;
        }

        /** Builds a new list model preserving hierarchy and sorting siblings only. */
        public ListStore build (uint grouping) {
            var roots = new ListStore (typeof (ProcessRow));
            var rows = new HashTable<int, ProcessRow> (direct_hash, direct_equal);
            snapshot.samples.foreach ((pid, sample) => {
                if (matches (sample)) {
                    rows.insert (pid, new ProcessRow.process (sample));
                }
            });
            if (grouping == APPLICATIONS) {
                build_applications (roots, rows);
            } else if (grouping == CGROUPS || grouping == SERVICES) {
                build_workloads (roots, rows, grouping == SERVICES);
            } else {
                rows.foreach ((pid, row) => {
                    ProcessSample? parent = null;
                    if (grouping == TREE && row.sample != null) {
                        parent = snapshot.parent_of (row.sample);
                    }
                    ProcessRow? parent_row = null;
                    if (parent != null) {
                        parent_row = rows.lookup (parent.record.identity.pid);
                    }
                    if (parent_row != null) {
                        parent_row.add (row);
                    } else {
                        roots.append (row);
                    }
                });
                sort_tree (roots);
            }
            if (snapshot.shared_incomplete) {
                var pending = new Queue<ListStore> ();
                pending.push_tail (roots);
                while (!pending.is_empty ()) {
                    var siblings = pending.pop_head ();
                    for (uint index = 0; index < siblings.get_n_items (); index++) {
                        var row = (ProcessRow) siblings.get_item (index);
                        row.mark_incomplete ();
                        if (row.children.get_n_items () > 0) {
                            pending.push_tail (row.children);
                        }
                    }
                }
            }
            return roots;
        }

        /** Retains flat rows using the same reconciliation contract as grouped inventories. */
        public static void reconcile_flat (ListStore current, ListStore next) {
            reconcile_tree (current, next);
        }

        /** Reuses stable siblings and their child stores, bounding recursive traversal depth. */
        public static void reconcile_tree (ListStore current, ListStore next, uint depth = 0) {
            var previous = new HashTable<string, ProcessRow> (str_hash, str_equal);
            uint old_count = current.get_n_items ();
            uint new_count = next.get_n_items ();
            for (uint index = 0; index < old_count; index++) {
                var row = (ProcessRow) current.get_item (index);
                previous.insert (row.key, row);
            }
            Object[] ordered = new Object[(int) new_count];
            for (uint index = 0; index < new_count; index++) {
                var row = (ProcessRow) next.get_item (index);
                var existing = previous.lookup (row.key);
                // GTK remembers whether a row can expand. Replace it when that contract changes.
                if (existing != null && depth < 64 &&
                    (existing.sample == null) == (row.sample == null) &&
                    existing.application_group == row.application_group &&
                    (existing.children.get_n_items () == 0) == (row.children.get_n_items () == 0)) {
                    if (row.children.get_n_items () > 0) {
                        reconcile_tree (existing.children, row.children, depth + 1);
                    }
                    existing.refresh_from (row);
                    ordered[index] = existing;
                } else {
                    ordered[index] = row;
                }
            }
            uint prefix = 0;
            uint suffix = 0;
            while (prefix < old_count && prefix < new_count &&
                current.get_item (prefix) == ordered[prefix]) {
                prefix++;
            }
            while (suffix < old_count - prefix && suffix < new_count - prefix &&
                current.get_item (old_count - suffix - 1) == ordered[new_count - suffix - 1]) {
                suffix++;
            }
            if (prefix != old_count || prefix != new_count) {
                current.splice (prefix, old_count - prefix - suffix,
                    ordered[(int) prefix:(int) (new_count - suffix)]);
            }
        }

        /** Groups unambiguous desktop applications by UID, retaining background/system sections. */
        private void build_applications (ListStore roots, HashTable<int, ProcessRow> rows) {
            var apps = new ProcessRow.group ("category:apps", "Applications");
            var background = new ProcessRow.group ("category:background", "Background processes");
            var system = new ProcessRow.group ("category:system", "System processes");
            var groups = new HashTable<string, ProcessRow> (str_hash, str_equal);
            rows.foreach ((pid, row) => {
                var sample = row.sample;
                if (sample == null) {
                    return;
                }
                if (sample.app_id != "") {
                    var key = "app:%u:%s".printf (sample.record.uid, sample.app_id);
                    var group = groups.lookup (key);
                    if (group == null) {
                        group = new ProcessRow.group (key, sample.app_name, true);
                        group.icon = sample.app_icon;
                        groups.insert (key, group);
                    }
                    group.add (row);
                } else if (sample.record.uid < 1000 || sample.record.uid == 65534) {
                    system.add (row);
                } else {
                    background.add (row);
                }
            });
            groups.foreach ((key, group) => {
                apps.add (group);
            });
            foreach (var category in new ProcessRow[] { apps, background, system }) {
                if (category.children.get_n_items () > 0) {
                    sort_tree (category.children);
                    roots.append (category);
                }
            }
        }

        /** Groups visible processes by exact cgroup or nearest service/scope ancestor. */
        private void build_workloads (ListStore roots, HashTable<int, ProcessRow> rows,
                                      bool services_only) {
            var groups = new HashTable<string, ProcessRow> (str_hash, str_equal);
            rows.foreach ((pid, row) => {
                var sample = row.sample;
                if (sample == null) {
                    return;
                }
                var path = sample.cgroup;
                if (services_only) {
                    while (path != "" && path != "/" && !path.has_suffix (".service") &&
                        !path.has_suffix (".scope")) {
                        path = Path.get_dirname (path);
                        if (path == ".") {
                            path = "";
                        }
                    }
                    if (path == "/") {
                        path = "";
                    }
                }
                var group = groups.lookup (path);
                if (group == null) {
                    group = new ProcessRow.group ("workload:" + path,
                        path == "" ? "Unattributed processes" : path);
                    groups.insert (path, group);
                    roots.append (group);
                }
                group.add (row);
            });
            sort_tree (roots);
        }

        /** Evaluates the combined scope and case-insensitive search. */
        private bool matches (ProcessSample sample) {
            if (filter == 1 && sample.record.uid != Native.current_uid ()) {
                return false;
            }
            if (filter == 2 && sample.state != "R" && sample.cpu_percent <= 0 &&
                sample.gpu_percent <= 0 && sample.accelerator_percent <= 0) {
                return false;
            }
            if (filter == 3 && !selected.contains (sample.key ())) {
                return false;
            }
            if (uid_query != "" && sample.record.uid.to_string () != uid_query) {
                return false;
            }
            if ((filter == 4 && sample.state != "R") ||
                (filter == 5 && sample.state != "S") ||
                (filter == 6 && sample.state != "D") ||
                (filter == 7 && sample.state != "T" && sample.state != "t") ||
                (filter == 8 && sample.state != "Z") ||
                (filter == 9 && !sample.kernel_thread) ||
                (filter == 10 && sample.kernel_thread)) {
                return false;
            }
            if (scope_query != "") {
                return sample.cgroup == scope_query || (scope_query == "/" &&
                    sample.cgroup.has_prefix ("/")) || sample.cgroup.has_prefix (scope_query + "/");
            }
            if (query == "") {
                return true;
            }
            var haystack = "%s %s %s %s %s %s %s %s %d %u".printf (sample.record.name,
                sample.user, sample.executable.make_valid (), sample.command, sample.app_name,
                sample.app_id, sample.package_name, sample.cgroup, sample.record.identity.pid, sample.record.uid);
            return haystack.casefold ().contains (query);
        }

        /** Applies the same comparator within each sibling collection, never across tree levels. */
        private void sort_tree (ListStore store) {
            var pending = new Queue<ListStore> ();
            pending.push_tail (store);
            while (!pending.is_empty ()) {
                var siblings = pending.pop_head ();
                siblings.sort ((left, right) => compare ((ProcessRow) left, (ProcessRow) right));
                for (uint index = 0; index < siblings.get_n_items (); index++) {
                    var row = (ProcessRow) siblings.get_item (index);
                    if (row.children.get_n_items () > 0) {
                        pending.push_tail (row.children);
                    }
                }
            }
        }

        /** Lists stable sort keys; the original first 16 indices remain compatible. */
        public static string[] sort_names (bool advanced) {
            string[] names = { "Name", "CPU", "Memory", "Disk", "PID", "User", "GPU (client)" };
            if (advanced) {
                names += "Threads";
                names += "CPU time";
                names += "Virtual memory";
                names += "Peak RSS";
                names += "Swap";
                names += "Read bytes";
                names += "Write bytes";
                names += "Parent PID";
                names += "Start time";
            }
            foreach (var name in new string[] { "Status", "Network (observed)",
                "Estimated CPU Power", "Priority", "Affinity", "Executable", "DRM local buffers",
                "DRM system buffers", "Accelerator (client)", "NVIDIA memory (observed)" }) {
                names += name;
            }
            if (advanced) {
                foreach (var name in new string[] { "Session", "User ticks", "Kernel ticks",
                    "Read calls", "Write calls", "Last CPU", "Policy", "Context switches (V / I)",
                    "UID", "GIDs", "Effective capabilities", "Seccomp", "Control group",
                    "Application ID", "Command line", "Debian package", "Executable architecture" }) {
                    names += name;
                }
            }
            return names;
        }

        /** Maps the shorter consumer sort list to the stable advanced key space. */
        public static uint sort_key (uint index, bool advanced) {
            return !advanced && index >= 7 ? index + 9 : index;
        }

        /** Sorts numeric and textual observations, keeping absent values last in either direction. */
        private int compare (ProcessRow left, ProcessRow right) {
            int result = 0;
            if (sort == 17) {
                // Socket payload and unit IP observations are not comparable traffic counters.
                int first = network_kind (left);
                int second = network_kind (right);
                if (first != second) {
                    return first < second ? -1 : 1;
                }
            }
            if (sort == 0 || sort == 5 || sort == 16 || sort == 20 || sort == 21 ||
                sort == 33 || (sort >= 35 && sort <= 42)) {
                var first = text_value (left);
                var second = text_value (right);
                if ((first == "") != (second == "")) {
                    return first == "" ? 1 : -1;
                }
                result = first.make_valid ().collate (second.make_valid ());
            } else if (sort == 8 || sort == 15) {
                if ((left.sample == null) != (right.sample == null)) {
                    return left.sample == null ? 1 : -1;
                }
                if (left.sample != null && right.sample != null) {
                    uint64 first = sort == 8 ? left.sample.cpu_ticks :
                        left.sample.record.identity.start_time_ticks;
                    uint64 second = sort == 8 ? right.sample.cpu_ticks :
                        right.sample.record.identity.start_time_ticks;
                    result = first < second ? -1 : first > second ? 1 : 0;
                }
            } else {
                double first = numeric_value (left);
                double second = numeric_value (right);
                if ((first < 0) != (second < 0)) {
                    return first < 0 ? 1 : -1;
                }
                result = first < second ? -1 : first > second ? 1 : 0;
            }
            if (result == 0) {
                result = left.name.collate (right.name);
            }
            if (result == 0) {
                result = left.key.collate (right.key);
            }
            return descending ? -result : result;
        }

        /** Orders observed socket data, unit IP data and unavailable observations separately. */
        private static int network_kind (ProcessRow row) {
            return row.network.payload_rate >= 0 ? 0 : row.network.rate >= 0 ? 1 : 2;
        }

        /** Returns the raw group or process numeric value, never formatted units. */
        private double numeric_value (ProcessRow row) {
            switch (sort) {
                case 1:
                    return row.cpu;
                case 2:
                    return row.memory;
                case 3:
                    return row.disk;
                case 6:
                    return row.gpu;
                case 17:
                    return row.network.payload_rate >= 0 ? row.network.payload_rate : row.network.rate;
                case 18:
                    return row.energy;
                default:
                    break;
            }
            var sample = row.sample;
            if (sample == null) {
                return -1;
            }
            switch (sort) {
                case 4:
                    return sample.record.identity.pid;
                case 7:
                    return sample.thread_count;
                case 9:
                    return sample.virtual_bytes;
                case 10:
                    return sample.peak_bytes;
                case 11:
                    return sample.swap_bytes;
                case 12:
                    return sample.read_bytes;
                case 13:
                    return sample.write_bytes;
                case 14:
                    return sample.record.parent_pid;
                case 19:
                    // Offset the signed Linux nice range so negative nice is not missing data.
                    return sample.nice_value + 20;
                case 22:
                    return sample.drm.resident_bytes (true);
                case 23:
                    return sample.drm.resident_bytes (false);
                case 24:
                    return sample.accelerator_percent;
                case 25:
                    return sample.nvml_memory;
                case 26:
                    return sample.session_id;
                case 27:
                    return sample.user_ticks;
                case 28:
                    return sample.system_ticks;
                case 29:
                    return sample.read_calls;
                case 30:
                    return sample.write_calls;
                case 31:
                    return sample.last_cpu;
                case 32:
                    return sample.policy;
                case 34:
                    return sample.record.uid;
                default:
                    return -1;
            }
        }

        /** Returns text fields; combined context switches and IDs retain kernel order. */
        private string text_value (ProcessRow row) {
            if (sort == 0) {
                return row.name;
            }
            var sample = row.sample;
            if (sample == null) {
                return sort == 16 && row.window_unresponsive ? "Window unresponsive" : "";
            }
            switch (sort) {
                case 5:
                    return sample.user;
                case 16:
                    return sample.status_text ();
                case 20:
                    return sample.affinity;
                case 21:
                    return sample.executable;
                case 33:
                    return sample.context_switches;
                case 35:
                    return sample.gids;
                case 36:
                    return sample.capabilities;
                case 37:
                    return sample.seccomp;
                case 38:
                    return sample.cgroup;
                case 39:
                    return sample.app_id;
                case 40:
                    return sample.command;
                case 41:
                    return sample.package_name;
                case 42:
                    return sample.architecture;
                default:
                    return "";
            }
        }
    }
}
