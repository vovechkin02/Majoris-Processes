namespace Processes {
    /** Presents effective startup entries with stable selection and numeric sorting. */
    internal sealed class StartupTable : Object {
        /** Persistent administrative column layout. */
        private ColumnLayout layout;
        /** Shared unit presentation preferences. */
        private Settings settings;
        /** Selection owns the current filtered list. */
        public Gtk.SingleSelection selection { get; private set; }

        /** Configures virtualized columns without markup interpretation. */
        public StartupTable (Gtk.ColumnView view) {
            settings = new Settings ("com.majoris.processes");
            view.reorderable = true;
            string[] names = { "Name", "Publisher", "Status", "Startup Impact", "CPU Time",
                "Disk Activity", "Startup Type", "Command", "Location" };
            for (uint index = 0; index < names.length; index++) {
                view.append_column (create_column (names[index], index));
            }
            layout = new ColumnLayout (view, settings, "startup-columns");
            selection = new Gtk.SingleSelection (new ListStore (typeof (StartupRecord)));
            selection.autoselect = false;
            selection.can_unselect = true;
            selection.selected = uint.MAX;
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

        /** Returns only an explicitly selected row. */
        public StartupRecord? selected () {
            return selection.get_selected_item () as StartupRecord;
        }

        /** Identifies records across scans without conflating desktop and service IDs. */
        private bool same (StartupRecord first, StartupRecord second) {
            return first.id == second.id && (first.service == null && second.service == null ||
                first.service != null && second.service != null &&
                first.service.owner == second.service.owner);
        }

        /** Rebuilds the view from a completed snapshot, retaining the selected identity. */
        public void replace (StartupSnapshot? snapshot, string query, uint scope, uint sort,
                             bool descending) {
            var old = selected ();
            var rows = new ListStore (typeof (StartupRecord));
            if (snapshot != null) {
                var needle = query.strip ().down ();
                for (uint index = 0; index < snapshot.records.get_n_items (); index++) {
                    var row = (StartupRecord) snapshot.records.get_item (index);
                    bool included = scope == 0 || (scope == 1 && row.service == null &&
                        row.user_local) || (scope == 2 && row.service == null && !row.user_local) ||
                        (scope == 3 && row.service != null);
                    if (included && row.matches (needle)) {
                        rows.append (row);
                    }
                }
            }
            rows.sort ((left, right) => {
                var first = (StartupRecord) left;
                var second = (StartupRecord) right;
                if (sort >= 2) {
                    uint64 a = metric (first, sort);
                    uint64 b = metric (second, sort);
                    if ((a == uint64.MAX) != (b == uint64.MAX)) {
                        return a == uint64.MAX ? 1 : -1;
                    }
                    if (a != b) {
                        return (a < b ? -1 : 1) * (descending ? -1 : 1);
                    }
                }
                int order = sort == 1 ? strcmp (first.status, second.status) : 0;
                if (order == 0) {
                    order = strcmp (first.name.down (), second.name.down ());
                }
                if (order == 0) {
                    order = strcmp (first.id, second.id);
                }
                return descending ? -order : order;
            });
            selection.set_model (rows);
            selection.selected = uint.MAX;
            if (old != null) {
                for (uint index = 0; index < rows.get_n_items (); index++) {
                    if (same (old, (StartupRecord) rows.get_item (index))) {
                        selection.selected = index;
                        break;
                    }
                }
            }
        }

        /** Returns the unformatted measurement for numeric sorting. */
        private uint64 metric (StartupRecord row, uint sort) {
            return sort == 2 ? row.impact_rank () : (sort == 3 ? row.cpu_ns : row.io_bytes);
        }

        /** Formats a column without substituting zero for unavailable metrics. */
        private string cell (StartupRecord row, uint index) {
            switch (index) {
                case 0:
                    return row.name;
                case 1:
                    return row.publisher == "" ? "—" : row.publisher;
                case 2:
                    return row.status;
                case 3:
                    return row.impact ();
                case 4:
                    return row.cpu_ns == uint64.MAX ? "—" : "%.3f s".printf (row.cpu_ns / 1e9);
                case 5:
                    return row.io_bytes == uint64.MAX ? "—" : format_size (row.io_bytes, settings.get_boolean ("decimal-units") ?
                            FormatSizeFlags.DEFAULT : FormatSizeFlags.IEC_UNITS);
                case 6:
                    return row.service != null ? "User service" :
                        (row.user_local ? "User XDG" : "System XDG");
                case 7:
                    return row.command == "" ? "—" : row.command;
                default:
                    return row.path == "" ? "—" : row.path;
            }
        }

        /** Creates a resizable column with full text and measurement provenance in tooltips. */
        private Gtk.ColumnViewColumn create_column (string title, uint index) {
            var factory = new Gtk.SignalListItemFactory ();
            factory.setup.connect ((item) => {
                var label = new Gtk.Label (null);
                label.xalign = index == 4 || index == 5 ? 1 : 0;
                label.ellipsize = Pango.EllipsizeMode.END;
                ((Gtk.ListItem) item).child = label;
            });
            factory.bind.connect ((item) => {
                var record = (StartupRecord) ((Gtk.ListItem) item).item;
                var label = (Gtk.Label) ((Gtk.ListItem) item).child;
                label.label = cell (record, index);
                label.tooltip_text = index >= 3 && index <= 5 ?
                    label.label + " — " + record.measurement : label.label;
            });
            var column = new Gtk.ColumnViewColumn (title, factory);
            column.resizable = true;
            column.fixed_width = index == 0 || index >= 7 ? 220 : 132;
            return column;
        }
    }
}
