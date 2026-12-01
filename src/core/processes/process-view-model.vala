namespace Processes {
    /** Converts a scan into filtered, sorted process trees without depending on GTK. */
    internal sealed class ProcessViewModel : Object {
        /** Application and category grouping. */
        public const uint APPLICATIONS = 0;
        /** Parent-child hierarchy. */
        public const uint TREE = 1;
        /** Flat process list. */
        public const uint FLAT = 2;
        /** The latest immutable snapshot, owned by the caller and retained here. */
        private ProcessSnapshot snapshot;
        /** Case-folded search string. */
        private string query;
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
            return roots;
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
            if (query == "") {
                return true;
            }
            var haystack = "%s %s %s %s %s %s %s %d %u".printf (sample.record.name,
                sample.user, sample.executable.make_valid (), sample.command, sample.app_name,
                sample.app_id, sample.package_name, sample.record.identity.pid, sample.record.uid);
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

        /** Compares numeric resource values without treating unknown as zero. */
        private int compare (ProcessRow left, ProcessRow right) {
            int result = 0;
            if ((sort >= 1 && sort <= 3) || sort == 6) {
                double a = sort == 6 ? left.gpu :
                    sort == 1 ? left.cpu : (sort == 2 ? left.memory : left.disk);
                double b = sort == 6 ? right.gpu :
                    sort == 1 ? right.cpu : (sort == 2 ? right.memory : right.disk);
                if (a < 0 && b >= 0) {
                    return 1;
                }
                if (b < 0 && a >= 0) {
                    return -1;
                }
                result = a < b ? -1 : (a > b ? 1 : 0);
            } else if (sort == 4 && left.sample != null && right.sample != null) {
                int a = left.sample.record.identity.pid;
                int b = right.sample.record.identity.pid;
                result = a < b ? -1 : (a > b ? 1 : 0);
            } else if (sort == 5 && left.sample != null && right.sample != null) {
                result = left.sample.user.collate (right.sample.user);
            }
            if (sort >= 7 && left.sample != null && right.sample != null) {
                double a = advanced_sort_value (left.sample);
                double b = advanced_sort_value (right.sample);
                if (a < 0 && b >= 0) {
                    return 1;
                }
                if (b < 0 && a >= 0) {
                    return -1;
                }
                result = a < b ? -1 : (a > b ? 1 : 0);
            }
            if (result == 0) {
                result = left.name.collate (right.name);
            }
            if (result == 0) {
                result = left.key.collate (right.key);
            }
            return descending ? -result : result;
        }
        /** Returns the numeric sort key corresponding to the Details dropdown. */
        private double advanced_sort_value (ProcessSample sample) {
            switch (sort) {
                case 7:
                    return sample.thread_count;
                case 8:
                    return sample.cpu_ticks;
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
                case 15:
                    return sample.record.identity.start_time_ticks;
                default:
                    return -1;
            }
        }
    }
}
