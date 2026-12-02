namespace Processes {
    /** Presents expandable user and session rows with stable process lifetime selection. */
    internal sealed class UserTable : Object {
        /** Persistent administrative column layout. */
        private ColumnLayout layout;
        /** Presentation preferences injected by the owning page. */
        private Settings settings;
        /** Selection model owned by the page's column view. */
        private Gtk.SingleSelection selection;
        /** Expanded row identities, pruned when their login lifetimes disappear. */
        private HashTable<string, bool> expanded =
            new HashTable<string, bool> (str_hash, str_equal);

        /** True while search temporarily expands matching group rows. */
        private bool searching;

        /** Builds virtualized resource columns and an initially empty selection. */
        public UserTable (Gtk.ColumnView view, Settings? settings = null) {
            this.settings = settings ?? new Settings ("com.majoris.processes");
            string[] titles = { "User / Process", "Session", "Status", "CPU", "Memory (RSS)",
                "Disk", "Network (observed)", "GPU (observed engine)", "Login Time", "Processes" };
            view.reorderable = true;
            for (uint index = 0; index < titles.length; index++) {
                view.append_column (create_column (titles[index], index));
            }
            layout = new ColumnLayout (view, settings, "user-columns");
            selection = new Gtk.SingleSelection (new ListStore (typeof (UserRecord)));
            selection.autoselect = false;
            selection.can_unselect = true;
            selection.set_selected (uint.MAX);
            view.model = selection;
        }

        /** Connects the shared visibility selector to the persistent layout. */
        public void configure_columns (Gtk.MenuButton button) {
            layout.configure_menu (button);
        }

        /** Persists column changes when the owning page becomes hidden. */
        public void save_layout () {
            layout.save ();
        }

        /** Returns the explicitly selected record. */
        public UserRecord? selected () {
            return selection.get_selected_item () as UserRecord;
        }

        /** Returns the record associated with a row activation. */
        public UserRecord? at (uint position) {
            return selection.get_item (position) as UserRecord;
        }

        /** Changes expansion state for a user or session, never for process leaves. */
        public void toggle (UserRecord record) {
            if (record.process != null) {
                return;
            }
            if (!expanded.remove (record.key ())) {
                expanded.insert (record.key (), true);
            }
        }

        /** Reports whether the selected user or session is expanded. */
        public bool is_expanded (UserRecord record) {
            return expanded.contains (record.key ());
        }

        /** Matches user, session metadata or a visible process name/PID. */
        private bool matches (UserRecord record, string needle) {
            if (needle == "" || (record.name + " " + record.uid.to_string () + " " +
                record.session + " " + record.state + " " + record.description).down ()
                .contains (needle)) {
                return true;
            }
            for (uint index = 0; index < record.processes.length; index++) {
                var sample = record.processes.get (index);
                if (process_matches (sample, needle)) {
                    return true;
                }
            }
            return false;
        }

        /** Searches process name and PID without exposing command-line arguments. */
        private bool process_matches (ProcessSample sample, string needle) {
            return needle == "" || sample.record.name.down ().contains (needle) ||
                sample.record.identity.pid.to_string ().contains (needle);
        }

        /** Orders user and session rows by numeric resource values or stable identity. */
        private int compare (UserRecord left, UserRecord right, uint sort, bool descending) {
            double first = 0;
            double second = 0;
            switch (sort) {
                case 1:
                    first = left.cpu_count == 0 ? -1 : left.cpu;
                    second = right.cpu_count == 0 ? -1 : right.cpu;
                    break;
                case 2:
                    first = left.memory_count == 0 ? -1 : (double) left.memory;
                    second = right.memory_count == 0 ? -1 : (double) right.memory;
                    break;
                case 3:
                    first = left.disk_count == 0 ? -1 : left.disk;
                    second = right.disk_count == 0 ? -1 : right.disk;
                    break;
                case 4:
                    first = left.accounted ? (double) left.processes.length : -1;
                    second = right.accounted ? (double) right.processes.length : -1;
                    break;
            }
            if ((first < 0) != (second < 0)) {
                return first < 0 ? 1 : -1;
            }
            int order = first < second ? -1 : (first > second ? 1 :
                strcmp (sort_name (left) + left.key (), sort_name (right) + right.key ()));
            return descending ? -order : order;
        }

        /** Uses the process name for leaf sorting, rather than its owning user name. */
        private string sort_name (UserRecord record) {
            return record.process == null ? record.name + record.session :
                record.process.record.name;
        }

        /** Appends matching process leaves beneath an expanded user or session. */
        private void append_processes (ListStore rows, UserRecord record, string needle,
                                       uint sort, bool descending) {
            var leaves = new ListStore (typeof (UserRecord));
            for (uint index = 0; index < record.processes.length; index++) {
                var sample = record.processes.get (index);
                if (needle == "" || process_matches (sample, needle)) {
                    leaves.append (new UserRecord.child (record, sample));
                }
            }
            leaves.sort ((left, right) => compare ((UserRecord) left, (UserRecord) right,
                sort, descending));
            for (uint index = 0; index < leaves.get_n_items (); index++) {
                rows.append (leaves.get_item (index));
            }
        }

        /** Rebuilds hierarchy with one user-wide process view and separate session subsets. */
        public void replace (UserSnapshot? snapshot, string query, uint sort, bool descending) {
            searching = query.strip () != "";
            var previous = selected ();
            var rows = new ListStore (typeof (UserRecord));
            if (snapshot != null) {
                var alive = new HashTable<string, bool> (str_hash, str_equal);
                var users = new ListStore (typeof (UserRecord));
                var sessions = new ListStore (typeof (UserRecord));
                var needle = query.strip ().down ();
                snapshot.users.foreach ((uid, record) => {
                    alive.insert (record.key (), true);
                    users.append (record);
                });
                snapshot.sessions.foreach ((id, record) => {
                    alive.insert (record.key (), true);
                    sessions.append (record);
                });
                expanded.foreach_remove ((key, value) => !alive.contains (key));
                users.sort ((left, right) => compare ((UserRecord) left, (UserRecord) right,
                    sort, descending));
                sessions.sort ((left, right) => compare ((UserRecord) left, (UserRecord) right,
                    sort, descending));
                var sessions_by_uid = new HashTable<uint, GenericArray<UserRecord>> (
                    direct_hash, direct_equal);
                for (uint index = 0; index < sessions.get_n_items (); index++) {
                    var session = (UserRecord) sessions.get_item (index);
                    var siblings = sessions_by_uid.lookup (session.uid);
                    if (siblings == null) {
                        siblings = new GenericArray<UserRecord> ();
                        sessions_by_uid.insert (session.uid, siblings);
                    }
                    siblings.add (session);
                }
                for (uint index = 0; index < users.get_n_items (); index++) {
                    var user = (UserRecord) users.get_item (index);
                    bool user_matches = matches (user, needle);
                    var children = new GenericArray<UserRecord> ();
                    var siblings = sessions_by_uid.lookup (user.uid);
                    if (siblings != null) {
                        for (uint child = 0; child < siblings.length; child++) {
                            var session = siblings.get (child);
                            if (user_matches || matches (session, needle)) {
                                children.add (session);
                            }
                        }
                    }
                    if (!user_matches && children.length == 0) {
                        continue;
                    }
                    rows.append (user);
                    if (is_expanded (user) || needle != "") {
                        for (uint child = 0; child < children.length; child++) {
                            var session = children.get (child);
                            rows.append (session);
                            if (is_expanded (session) || needle != "") {
                                append_processes (rows, session, needle, sort, descending);
                            }
                        }
                        // User-wide rows deliberately include processes outside session scopes.
                        append_processes (rows, user, needle, sort, descending);
                    }
                }
            }
            selection.set_model (rows);
            selection.set_selected (uint.MAX);
            if (previous != null) {
                for (uint index = 0; index < rows.get_n_items (); index++) {
                    var row = (UserRecord) rows.get_item (index);
                    if (row.key () == previous.key ()) {
                        selection.set_selected (index);
                        break;
                    }
                }
            }
        }

        /** Creates a virtualized text column without interpreting source strings as markup. */
        private Gtk.ColumnViewColumn create_column (string title, uint index) {
            var factory = new Gtk.SignalListItemFactory ();
            WeakRef owner = WeakRef (this);
            factory.setup.connect ((factory_item) => {
                var item = (Gtk.ListItem) factory_item;
                var label = new Gtk.Label (null);
                label.xalign = index >= 3 && index != 8 ? 1 : 0;
                label.ellipsize = Pango.EllipsizeMode.END;
                item.child = label;
            });
            factory.bind.connect ((factory_item) => {
                var item = (Gtk.ListItem) factory_item;
                var label = (Gtk.Label) item.child;
                var record = (UserRecord) item.item;
                var table = owner.get () as UserTable;
                if (table != null) {
                    label.label = table.cell (record, index);
                }
                label.tooltip_text = label.label;
            });
            var column = new Gtk.ColumnViewColumn (title, factory);
            column.resizable = true;
            column.fixed_width = index == 0 || index == 8 ? 200 : 115;
            return column;
        }

        /** Marks partially observed metrics with an asterisk and missing metrics with a dash. */
        private string metric (string value, uint count, UserRecord record) {
            return count == 0 ? "—" : value + (count < record.processes.length ? " *" : "");
        }

        /** Formats one resource or identity field for display. */
        private string cell (UserRecord record, uint index) {
            switch (index) {
                case 0:
                    if (record.process != null) {
                        return (record.session == "" ? "    " : "        ") +
                            record.process.record.name +
                            " (%d)".printf (record.process.record.identity.pid);
                    }
                    string arrow = is_expanded (record) || searching ? "▾ " : "▸ ";
                    return record.session == "" ?
                        arrow + record.name + " (%u)".printf (record.uid) :
                        "    " + arrow + "Session " + record.session;
                case 1:
                    return record.session == "" ? "All user processes" : record.session;
                case 2:
                    return record.state;
                case 3:
                    return metric ("%.1f%%".printf (record.cpu), record.cpu_count, record);
                case 4:
                    return metric (format_size (record.memory, settings.get_boolean ("decimal-units") ?
                        FormatSizeFlags.DEFAULT : FormatSizeFlags.IEC_UNITS),
                        record.memory_count, record);
                case 5:
                    return metric (settings.get_boolean ("decimal-units") ?
                        "%.1f kB/s".printf (record.disk / 1000) :
                        "%.1f KiB/s".printf (record.disk / 1024),
                        record.disk_count, record);
                case 6:
                    return record.network.display (settings.get_boolean ("network-bits"),
                        settings.get_boolean ("decimal-units"));
                case 7:
                    return record.gpu < 0 ? "—" : "%.1f%%".printf (record.gpu);
                case 8:
                    return record.process == null ? record.login_text () : "—";
                default:
                    return record.process == null && record.accounted ?
                        record.processes.length.to_string () : "—";
            }
        }
    }
}
