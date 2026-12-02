namespace Processes {
    /** Owns the history column factories and local filtering/sorting. */
    internal sealed class HistoryTable : Object {
        /** Persistent administrative column layout. */
        private ColumnLayout layout;
        /** Presentation preferences injected by the owning page. */
        private Settings settings;
        /** Selection model shared by the column view. */
        private Gtk.NoSelection selection;

        /** Creates all columns once, using theme-provided GTK styling. */
        public HistoryTable (Gtk.ColumnView view, Settings? settings = null) {
            this.settings = settings ?? new Settings ("com.majoris.processes");
            string[] names = { "Name", "CPU Time", "Runtime", "Average Memory", "Peak Memory",
                "Disk Read", "Disk Write", "Network Received", "Network Sent", "GPU Time",
                "Estimated Energy", "Last Used", "Socket Received", "Socket Sent", "Estimated NVIDIA Time" };
            for (uint index = 0; index < names.length; index++) {
                view.append_column (create_column (names[index], index));
            }
            layout = new ColumnLayout (view, this.settings, "history-columns");
            selection = new Gtk.NoSelection (new ListStore (typeof (HistoryRecord)));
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

        /** Filters by name or identity and sorts missing numeric values after known values. */
        public void replace (HistoryReport? report, string query, uint sort, bool descending) {
            var rows = new ListStore (typeof (HistoryRecord));
            var needle = query.strip ().down ();
            if (report != null) {
                for (uint index = 0; index < report.rows.get_n_items (); index++) {
                    var row = (HistoryRecord) report.rows.get_item (index);
                    if (row.name.down ().contains (needle) || row.id.down ().contains (needle)) {
                        rows.append (row);
                    }
                }
            }
            rows.sort ((left, right) => {
                var first = (HistoryRecord) left;
                var second = (HistoryRecord) right;
                if (sort != 0) {
                    double a = first.metric (sort);
                    double b = second.metric (sort);
                    if ((a < 0) != (b < 0)) {
                        return a < 0 ? 1 : -1;
                    }
                    if (a != b) {
                        return (a < b ? -1 : 1) * (descending ? -1 : 1);
                    }
                }
                int order = strcmp (first.name.down (), second.name.down ());
                if (order == 0) {
                    order = strcmp (first.id, second.id);
                }
                return descending ? -order : order;
            });
            selection.set_model (rows);
        }

        /** Creates a reusable label factory with the stable application ID in the tooltip. */
        private Gtk.ColumnViewColumn create_column (string title, uint index) {
            var factory = new Gtk.SignalListItemFactory ();
            var preferences = settings;
            factory.setup.connect ((item) => {
                var label = new Gtk.Label (null);
                label.xalign = index == 0 ? 0 : 1;
                label.ellipsize = Pango.EllipsizeMode.END;
                ((Gtk.ListItem) item).child = label;
            });
            factory.bind.connect ((item) => {
                var row = (HistoryRecord) ((Gtk.ListItem) item).item;
                var label = (Gtk.Label) ((Gtk.ListItem) item).child;
                label.label = row.cell (index, preferences.get_boolean ("decimal-units"));
                label.tooltip_text = index == 0 ? row.id : label.label;
            });
            var column = new Gtk.ColumnViewColumn (title, factory);
            column.resizable = true;
            column.fixed_width = index == 0 ? 210 : 140;
            return column;
        }
    }
}
