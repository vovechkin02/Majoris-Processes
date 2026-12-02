namespace Processes {
    /** Presents one immutable-after-publication property table with explicit sorting controls. */
    internal sealed class InspectionView : Object {
        /** Borrowed GTK column view owned by the inspector template. */
        private unowned Gtk.ColumnView view;
        /** Shared byte-unit presentation preference. */
        private Settings settings = new Settings ("com.majoris.processes");
        /** Borrowed sort column selector. */
        private unowned Gtk.DropDown sort_by;
        /** Borrowed sort direction selector. */
        private unowned Gtk.ToggleButton reverse;
        /** Single record selection used for explicit descriptor navigation. */
        private Gtk.SingleSelection selection;
        /** Most recent table for this section; cleared on navigation. */
        private InspectionTable? current;

        /** Connects the template controls without collecting process data. */
        public InspectionView (Gtk.ColumnView view, Gtk.DropDown sort_by, Gtk.ToggleButton reverse) {
            this.view = view;
            this.sort_by = sort_by;
            this.reverse = reverse;
            selection = new Gtk.SingleSelection (null);
            selection.autoselect = false;
            selection.can_unselect = true;
            view.model = selection;
            WeakRef owner = WeakRef (this);
            sort_by.notify["selected"].connect (() => {
                var table = owner.get () as InspectionView;
                table?.sort ();
            });
            reverse.toggled.connect (() => {
                var table = owner.get () as InspectionView;
                table?.sort ();
            });
        }

        /** Clears rows and selection before a new section or request. */
        public void clear () {
            current = null;
            selection.set_model (null);
        }

        /** Returns only the currently selected displayed record. */
        public InspectionRecord? selected () {
            return selection.get_selected_item () as InspectionRecord;
        }

        /** Recreates columns for the selected record type and publishes sorted rows. */
        public void replace (InspectionTable records, bool preserve_columns = false) {
            if (preserve_columns && current != null &&
                view.columns.get_n_items () == records.headings.length) {
                current = records;
                sort ();
                return;
            }
            clear ();
            while (view.columns.get_n_items () > 0) {
                view.remove_column ((Gtk.ColumnViewColumn) view.columns.get_item (0));
            }
            for (uint index = 0; index < records.headings.length; index++) {
                view.append_column (create_column (records.headings[index], index));
            }
            sort_by.model = new Gtk.StringList (records.headings);
            sort_by.selected = 0;
            reverse.active = false;
            current = records;
            sort ();
        }

        /** Sorts a separate presentation store, preserving the observation for interval calculations. */
        private void sort () {
            if (current == null) {
                return;
            }
            uint column = sort_by.selected;
            var sorted = new ListStore (typeof (InspectionRecord));
            for (uint index = 0; index < current.rows.get_n_items (); index++) {
                var row = current.rows.get_item (index);
                if (row != null) {
                    sorted.append (row);
                }
            }
            bool descending = reverse.active;
            sorted.sort ((left, right) => {
                var first = ((InspectionRecord) left).cell (column);
                var second = ((InspectionRecord) right).cell (column);
                if ((first == "—") != (second == "—")) {
                    return first == "—" ? 1 : -1;
                }
                double a;
                double b = 0;
                int comparison = double.try_parse (first, out a) && double.try_parse (second, out b) ?
                    (a < b ? -1 : a > b ? 1 : 0) : strcmp (first, second);
                return descending ? -comparison : comparison;
            });
            selection.set_model (sorted);
            selection.set_selected (uint.MAX);
        }

        /** Builds a virtualized plain-text column with no markup interpretation. */
        private Gtk.ColumnViewColumn create_column (string title, uint index) {
            var factory = new Gtk.SignalListItemFactory ();
            factory.setup.connect ((factory_item) => {
                var item = (Gtk.ListItem) factory_item;
                var label = new Gtk.Label (null);
                label.xalign = 0;
                label.ellipsize = Pango.EllipsizeMode.END;
                item.child = label;
            });
            var preferences = settings;
            factory.bind.connect ((factory_item) => {
                var item = (Gtk.ListItem) factory_item;
                var row = (InspectionRecord) item.item;
                var label = (Gtk.Label) item.child;
                var raw = row.cell (index);
                label.label = raw;
                label.tooltip_text = raw;
                if (title == "Value" && raw.has_suffix (" kB") &&
                    (row.cell (0).has_prefix ("Vm") || row.cell (0).has_prefix ("Rss") ||
                     row.cell (0) == "Pss" || row.cell (0).has_prefix ("Private_") ||
                     row.cell (0).has_prefix ("Shared_") || row.cell (0) == "Swap")) {
                    int64 bytes = ProcfsReader.memory_bytes (raw);
                    if (bytes >= 0) {
                        label.label = format_size ((uint64) bytes,
                            preferences.get_boolean ("decimal-units") ?
                            FormatSizeFlags.DEFAULT : FormatSizeFlags.IEC_UNITS);
                    }
                }
            });
            var column = new Gtk.ColumnViewColumn (title, factory);
            column.resizable = true;
            column.fixed_width = index == 0 ? 160 : 180;
            return column;
        }
    }
}
