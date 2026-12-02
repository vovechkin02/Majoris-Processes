namespace Processes {
    /** Owns service column presentation and stable name/scope selection restoration. */
    internal sealed class ServiceTable : Object {
        /** Persistent administrative column layout. */
        private ColumnLayout layout;
        /** Shared unit presentation preferences. */
        private Settings settings;
        /** Borrowed column view owned by the page template. */
        private unowned Gtk.ColumnView view;
        /** Current single selection, intentionally not auto-selected. */
        private Gtk.SingleSelection selection;

        /** Creates resizable service columns and an initially empty selection. */
        public ServiceTable (Gtk.ColumnView view) {
            settings = new Settings ("com.majoris.processes");
            this.view = view;
            view.reorderable = true;
            string[] names = { "Name", "Description", "PID", "Status", "Startup", "Type",
                "CPU (one core)", "Memory", "Load state" };
            for (uint index = 0; index < names.length; index++) {
                view.append_column (create_column (names[index], index));
            }
            layout = new ColumnLayout (view, settings, "service-columns");
            selection = new Gtk.SingleSelection (new ListStore (typeof (ServiceRecord)));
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

        /** Returns the explicitly selected unit, or null. */
        public ServiceRecord? selected () {
            return selection.get_selected_item () as ServiceRecord;
        }

        /** Resolves a row activation against the currently displayed model. */
        public ServiceRecord? at (uint position) {
            return selection.get_item (position) as ServiceRecord;
        }

        /** Selects only the exact requested name and manager owner in the current model. */
        public bool focus (ServiceRecord target) {
            for (uint index = 0; index < selection.get_n_items (); index++) {
                var record = selection.get_item (index) as ServiceRecord;
                if (record != null && record.name == target.name && record.owner == target.owner &&
                    record.user_scope == target.user_scope) {
                    selection.set_selected (index);
                    return true;
                }
            }
            return false;
        }

        /** Rebuilds filtered rows while preserving selection only for the same manager and name. */
        public void replace (ServiceSnapshot? snapshot, string query, uint type_filter,
                             uint sort, bool descending) {
            var old = selected ();
            var rows = new ListStore (typeof (ServiceRecord));
            if (snapshot != null) {
                var needle = query.strip ().down ();
                snapshot.records.foreach ((name, record) => {
                    bool matches_type = type_filter == 1 || (type_filter == 0 &&
                        name.has_suffix (".service")) || (type_filter == 2 &&
                        name.has_suffix (".socket")) || (type_filter == 3 &&
                        name.has_suffix (".timer")) || (type_filter == 4 &&
                        (name.has_suffix (".mount") || name.has_suffix (".automount")));
                    if (matches_type && record.matches (needle)) {
                        rows.append (record);
                    }
                });
            }
            rows.sort ((left, right) => {
                var first = (ServiceRecord) left;
                var second = (ServiceRecord) right;
                bool first_missing = missing (first, sort);
                bool second_missing = missing (second, sort);
                if (first_missing != second_missing) {
                    return first_missing ? 1 : -1;
                }
                int order = compare (first, second, sort);
                return descending ? -order : order;
            });
            selection.set_model (rows);
            selection.set_selected (uint.MAX);
            if (old != null) {
                for (uint index = 0; index < rows.get_n_items (); index++) {
                    var record = (ServiceRecord) rows.get_item (index);
                    if (record.name == old.name && record.owner == old.owner &&
                        record.user_scope == old.user_scope) {
                        selection.set_selected (index);
                        break;
                    }
                }
            }
        }

        /** Keeps missing numeric observations at the end in both sort directions. */
        private bool missing (ServiceRecord record, uint sort) {
            return (sort == 3 && record.main_pid == 0) ||
                (sort == 4 && record.cpu_percent < 0) ||
                (sort == 5 && record.memory_bytes == uint64.MAX);
        }

        /** Orders measurements numerically and uses names as deterministic tie breakers. */
        private int compare (ServiceRecord left, ServiceRecord right, uint sort) {
            int result = 0;
            switch (sort) {
                case 1:
                    result = strcmp (left.active_state, right.active_state);
                    break;
                case 2:
                    result = strcmp (left.file_state, right.file_state);
                    break;
                case 3:
                    result = left.main_pid < right.main_pid ? -1 :
                        (left.main_pid > right.main_pid ? 1 : 0);
                    break;
                case 4:
                    result = left.cpu_percent < right.cpu_percent ? -1 :
                        (left.cpu_percent > right.cpu_percent ? 1 : 0);
                    break;
                case 5:
                    result = left.memory_bytes < right.memory_bytes ? -1 :
                        (left.memory_bytes > right.memory_bytes ? 1 : 0);
                    break;
            }
            return result == 0 ? strcmp (left.name, right.name) : result;
        }

        /** Creates a virtualized, plain-text column without interpreting unit text as markup. */
        private Gtk.ColumnViewColumn create_column (string title, uint index) {
            var factory = new Gtk.SignalListItemFactory ();
            factory.setup.connect ((factory_item) => {
                var item = (Gtk.ListItem) factory_item;
                var label = new Gtk.Label (null);
                label.xalign = index == 2 || index == 6 || index == 7 ? 1 : 0;
                label.ellipsize = Pango.EllipsizeMode.END;
                item.child = label;
            });
            factory.bind.connect ((factory_item) => {
                var item = (Gtk.ListItem) factory_item;
                var record = (ServiceRecord) item.item;
                var label = (Gtk.Label) item.child;
                label.label = cell (record, index);
                label.tooltip_text = label.label;
            });
            var column = new Gtk.ColumnViewColumn (title, factory);
            column.resizable = true;
            column.fixed_width = index == 0 || index == 1 ? 220 : 110;
            return column;
        }

        /** Formats each optional measurement using an explicit unavailable marker. */
        private string cell (ServiceRecord record, uint index) {
            switch (index) {
                case 0:
                    return record.name;
                case 1:
                    return record.description == "" ? "—" : record.description;
                case 2:
                    return record.main_pid == 0 ? "—" : record.main_pid.to_string ();
                case 3:
                    return record.active_state + " / " + record.sub_state;
                case 4:
                    return record.file_state;
                case 5:
                    return record.user_scope ? "User" : "System";
                case 6:
                    return record.cpu_percent < 0 ? "—" : "%.1f%%".printf (record.cpu_percent);
                case 7:
                    return record.memory_bytes == uint64.MAX ? "—" :
                        format_size (record.memory_bytes, settings.get_boolean ("decimal-units") ?
                            FormatSizeFlags.DEFAULT : FormatSizeFlags.IEC_UNITS);
                default:
                    return record.load_state;
            }
        }
    }
}
