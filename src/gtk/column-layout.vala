namespace Processes {
    /** Persists an administrative table's original column identities, order and widths. */
    internal sealed class ColumnLayout : Object {
        /** Settings are owned for the lifetime of the page. */
        private Settings settings;
        /** Stable per-table settings key. */
        private string key;
        /** Original columns, independent of their displayed ordering. */
        private GenericArray<Gtk.ColumnViewColumn> columns =
            new GenericArray<Gtk.ColumnViewColumn> ();
        /** The view is owned by the page, not the layout. */
        private unowned Gtk.ColumnView view;

        /** Captures the default column identities, then restores a validated saved layout. */
        public ColumnLayout (Gtk.ColumnView view, Settings settings, string key) {
            this.view = view;
            this.settings = settings;
            this.key = key;
            view.reorderable = true;
            for (uint index = 0; index < view.columns.get_n_items (); index++) {
                columns.add ((Gtk.ColumnViewColumn) view.columns.get_item (index));
            }
            var seen = new HashTable<uint, bool> (direct_hash, direct_equal);
            uint position = 0;
            foreach (var entry in settings.get_strv (key)) {
                var fields = entry.split (":");
                uint index = 0;
                int width = 0;
                if (position >= columns.length) {
                    break;
                }
                if (fields.length != 3 || !uint.try_parse (fields[0], out index) ||
                    index >= columns.length || seen.contains (index) ||
                    !int.try_parse (fields[1], out width) ||
                    (fields[2] != "0" && fields[2] != "1")) {
                    continue;
                }
                seen.insert (index, true);
                var column = columns.get (index);
                view.remove_column (column);
                view.insert_column (position++, column);
                column.fixed_width = width == -1 ? -1 : width.clamp (40, 4096);
                column.visible = index == 0 || fields[2] == "1";
            }
        }

        /** Installs a bounded native popover and keeps the identity column visible. */
        public void configure_menu (Gtk.MenuButton button) {
            var choices = new Gtk.Box (Gtk.Orientation.VERTICAL, 4);
            choices.margin_top = 8;
            choices.margin_bottom = 8;
            choices.margin_start = 8;
            choices.margin_end = 8;
            for (uint index = 1; index < columns.length; index++) {
                var column = columns.get (index);
                var check = new Gtk.CheckButton.with_label (column.title);
                column.bind_property ("visible", check, "active",
                    BindingFlags.BIDIRECTIONAL | BindingFlags.SYNC_CREATE);
                choices.append (check);
            }
            var scroll = new Gtk.ScrolledWindow ();
            scroll.set_policy (Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC);
            scroll.min_content_width = 200;
            scroll.max_content_height = 360;
            scroll.propagate_natural_height = true;
            scroll.child = choices;
            var popover = new Gtk.Popover ();
            popover.child = scroll;
            button.popover = popover;
        }

        /** Saves the current layout using the captured identities, not mutable titles. */
        public void save () {
            string[] entries = {};
            for (uint position = 0; position < view.columns.get_n_items (); position++) {
                var column = (Gtk.ColumnViewColumn) view.columns.get_item (position);
                for (uint index = 0; index < columns.length; index++) {
                    if (columns.get (index) == column) {
                        entries += "%u:%d:%d".printf (index, column.fixed_width,
                            column.visible ? 1 : 0);
                        break;
                    }
                }
            }
            settings.set_strv (key, entries);
        }
    }
}
