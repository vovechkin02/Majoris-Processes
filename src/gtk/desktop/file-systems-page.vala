namespace Processes {
    /** Lists current mounts and measures an explicitly selected file system on demand. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/file-systems-page.ui")]
    internal sealed class FileSystemsPage : Gtk.Box {
        /** Table of mount identities and paths. */
        [GtkChild]
        private unowned Gtk.ColumnView mount_view;
        /** Controls the visibility of optional administrative columns. */
        [GtkChild]
        private unowned Gtk.MenuButton columns_button;
        /** Toggles normally hidden pseudo and temporary mounts. */
        [GtkChild]
        private unowned Gtk.CheckButton show_hidden;
        /** Re-reads the mount table without probing mounted file systems. */
        [GtkChild]
        private unowned Gtk.Button refresh_button;
        /** Opens the selected mount through the desktop's default file manager. */
        [GtkChild]
        private unowned Gtk.Button open_button;
        /** Opens the disk management application for a local block device. */
        [GtkChild]
        private unowned Gtk.Button disks_button;
        /** Explicitly requests filesystem capacity, potentially requiring remote I/O. */
        [GtkChild]
        private unowned Gtk.Button measure_button;
        /** Reports measurement and launch results without replacing the table. */
        [GtkChild]
        private unowned Gtk.Label status;
        /** Displays selected file system usage if a valid measurement exists. */
        [GtkChild]
        private unowned Gtk.ProgressBar usage;
        /** Selection model owned by this page. */
        private Gtk.SingleSelection selection;
        /** Latest mount inventory. */
        private GenericArray<MountRecord> records = new GenericArray<MountRecord> ();
        /** Capacity request, canceled on selection change or unmap. */
        private Cancellable? measurement;
        /** Prevents a canceled explicit query from overlapping another explicit query. */
        private bool explicit_busy;

        /** Shared presentation and automatic measurement preferences. */
        private Settings settings;
        /** Persistent mount column layout. */
        private ColumnLayout layout;
        /** The periodic inventory and capacity timer exists only while mapped. */
        private uint timer_id;
        /** One outstanding automatic batch, canceled when the page is hidden. */
        private Cancellable? automatic_request;

        /** Initializes the table once and connects controls to their owning operations. */
        public FileSystemsPage (Settings? settings = null) {
            Object ();
            this.settings = settings ?? new Settings ("com.majoris.processes");
            string[] names = { "Device", "Mount Point", "Type", "Status", "Total", "Used",
                "Free", "Available (GIO)", "Usage" };
            for (uint index = 0; index < names.length; index++) {
                var column = create_column (names[index], index);
                mount_view.append_column (column);
            }
            layout = new ColumnLayout (mount_view, this.settings, "mount-columns");
            layout.configure_menu (columns_button);
            selection = new Gtk.SingleSelection (new ListStore (typeof (MountRecord)));
            selection.autoselect = false;
            selection.can_unselect = true;
            mount_view.model = selection;
            selection.notify["selected-item"].connect (selection_changed);
            show_hidden.toggled.connect (rebuild);
            refresh_button.clicked.connect (refresh);
            open_button.clicked.connect (open_mount);
            disks_button.clicked.connect (() => open_disks.begin ());
            measure_button.clicked.connect (measure);
            selection_changed ();
        }

        /** Reads only the local kernel mount inventory on entering the page. */
        public override void map () {
            base.map ();
            refresh ();
            timer_id = Timeout.add_seconds (15, () => {
                if (!explicit_busy && automatic_request == null) {
                    refresh ();
                }
                return Source.CONTINUE;
            });
        }

        /** Invalidates pending capacity results when leaving the page. */
        public override void unmap () {
            layout.save ();
            cancel_measurement ();
            automatic_request?.cancel ();
            if (timer_id != 0) {
                Source.remove (timer_id);
                timer_id = 0;
            }
            base.unmap ();
        }

        /** Creates a reusable label factory for mount fields. */
        private Gtk.ColumnViewColumn create_column (string title, uint index) {
            var factory = new Gtk.SignalListItemFactory ();
            WeakRef owner = WeakRef (this);
            factory.setup.connect ((item) => {
                var label = new Gtk.Label (null);
                label.xalign = 0;
                label.ellipsize = Pango.EllipsizeMode.END;
                if (index == 8) {
                    var meter = new Gtk.ProgressBar ();
                    meter.show_text = true;
                    ((Gtk.ListItem) item).child = meter;
                } else {
                    ((Gtk.ListItem) item).child = label;
                }
            });
            factory.bind.connect ((item) => {
                var page = owner.get () as FileSystemsPage;
                if (page == null) {
                    return;
                }
                var record = (MountRecord) ((Gtk.ListItem) item).item;
                if (index == 8) {
                    var meter = (Gtk.ProgressBar) ((Gtk.ListItem) item).child;
                    double fraction = record.usage_fraction ();
                    meter.fraction = fraction < 0 ? 0 : fraction;
                    meter.text = fraction < 0 ? "Unavailable" : "%.1f%%".printf (fraction * 100);
                    return;
                }
                var label = (Gtk.Label) ((Gtk.ListItem) item).child;
                switch (index) {
                    case 0:
                        label.label = record.source.make_valid ();
                        break;
                    case 1:
                        label.label = record.path.make_valid ();
                        break;
                    case 2:
                        label.label = record.kind;
                        break;
                    case 3:
                        label.label = record.read_only ? "Read-only" : "Mounted";
                        break;
                    case 4:
                        label.label = page.capacity_text (record.total_bytes);
                        break;
                    case 5:
                        label.label = page.capacity_text (record.used_bytes);
                        break;
                    case 6:
                        label.label = page.capacity_text (record.free_bytes ());
                        break;
                    default:
                        label.label = page.capacity_text (record.available_bytes);
                        break;
                }
                label.tooltip_text = label.label;
                if (index >= 4 && record.measured_at > 0) {
                    var observed = new DateTime.from_unix_local (record.measured_at);
                    label.tooltip_text += " · Last measured " + observed.format ("%H:%M:%S");
                }
            });
            var column = new Gtk.ColumnViewColumn (title, factory);
            column.resizable = true;
            column.fixed_width = index < 2 ? 200 : 112;
            return column;
        }

        /** Formats capacity using the selected unit convention. */
        private string capacity_text (double value) {
            return value < 0 ? "Unavailable" : format_size ((uint64) value,
                settings.get_boolean ("decimal-units") ? FormatSizeFlags.DEFAULT :
                FormatSizeFlags.IEC_UNITS);
        }

        /** Refreshes the mount table and reports read errors explicitly. */
        private void refresh () {
            if (automatic_request != null || explicit_busy) {
                return;
            }
            try {
                var previous = new HashTable<string, MountRecord> (str_hash, str_equal);
                for (uint index = 0; index < records.length; index++) {
                    var row = records.get (index);
                    previous.insert (row.id, row);
                }
                records = MountRecord.read_all ();
                for (uint index = 0; index < records.length; index++) {
                    var row = records.get (index);
                    var old = previous.lookup (row.id);
                    if (old != null && row.matches (old)) {
                        row.restore_capacity (old);
                    }
                }
                rebuild ();
                if (settings.get_boolean ("automatic-mount-capacity") && get_mapped ()) {
                    var request = new Cancellable ();
                    automatic_request = request;
                    measure_local.begin (records, request);
                }
            } catch (Error error) {
                records = new GenericArray<MountRecord> ();
                rebuild ();
                status.label = error.message;
            }
        }

        /** Measures at most one local filesystem at a time, with a bounded batch. */
        private async void measure_local (GenericArray<MountRecord> batch, Cancellable request) {
            uint count = 0;
            for (uint index = 0; index < batch.length && count < 128; index++) {
                var row = batch.get (index);
                if (request.is_cancelled () || !settings.get_boolean ("automatic-mount-capacity")) {
                    break;
                }
                if (!row.supports_automatic_capacity ()) {
                    continue;
                }
                count++;
                try {
                    if (!row.is_current ()) {
                        continue;
                    }
                    var info = yield File.new_for_path (row.path).query_filesystem_info_async (
                        "filesystem::size,filesystem::free,filesystem::used", Priority.DEFAULT,
                        request);
                    if (!request.is_cancelled () && row.is_current ()) {
                        row.update_capacity (info);
                    }
                } catch (Error error) {
                    // Failed and inaccessible filesystems retain unavailable observations.
                    debug ("Capacity unavailable: %s", error.message);
                }
            }
            automatic_request = null;
            if (!request.is_cancelled () && get_mapped () && !explicit_busy) {
                rebuild ();
            }
        }

        /** Applies the hidden-mount filter and deterministic path ordering. */
        private void rebuild () {
            var previous = selection.get_selected_item () as MountRecord;
            var rows = new ListStore (typeof (MountRecord));
            for (uint index = 0; index < records.length; index++) {
                var row = records.get (index);
                if (show_hidden.active || !row.hidden) {
                    rows.append (row);
                }
            }
            rows.sort ((first, second) => strcmp (((MountRecord) first).path,
                ((MountRecord) second).path));
            selection.set_model (rows);
            if (previous != null) {
                for (uint index = 0; index < rows.get_n_items (); index++) {
                    var row = (MountRecord) rows.get_item (index);
                    if (row.matches (previous)) {
                        selection.selected = index;
                        break;
                    }
                }
            }
            selection_changed ();
        }

        /** Clears the previous capacity and enables actions only for a selected row. */
        private void selection_changed () {
            cancel_measurement ();
            var row = selection.get_selected_item () as MountRecord;
            open_button.sensitive = row != null;
            measure_button.sensitive = row != null && !explicit_busy;
            disks_button.sensitive = row != null && row.block_device () != null;
            status.label = row == null ? "Select a mount to inspect it." :
                "Select Measure to request capacity. Remote file systems may respond slowly.";
            usage.visible = false;
            if (row != null && row.measured_at > 0) {
                var observed = new DateTime.from_unix_local (row.measured_at);
                status.label = "Last measured %s · Total: %s · Used: %s · Free: %s · Available: %s"
                    .printf (observed.format ("%H:%M:%S"), capacity_text (row.total_bytes),
                        capacity_text (row.used_bytes), capacity_text (row.free_bytes ()),
                        capacity_text (row.available_bytes));
                double fraction = row.usage_fraction ();
                usage.visible = fraction >= 0;
                if (fraction >= 0) {
                    usage.fraction = fraction;
                    usage.text = "%.1f%% used".printf (fraction * 100);
                }
            }
        }

        /** Returns a verified current mount, or displays a stale-record error. */
        private MountRecord? verified_selection () {
            var row = selection.get_selected_item () as MountRecord;
            if (row == null) {
                return null;
            }
            try {
                if (row.is_current ()) {
                    return row;
                }
                status.label = "Mount changed or is stacked. Refresh the mount table.";
            } catch (Error error) {
                status.label = error.message;
            }
            return null;
        }

        /** Opens the selected mount path using the registered file manager. */
        private void open_mount () {
            var row = verified_selection ();
            if (row != null) {
                DesktopLauncher.open_folder.begin (get_root () as Gtk.Window, row.path);
            }
        }

        /** Delegates disk management rather than implementing destructive disk operations. */
        private async void open_disks () {
            var row = verified_selection ();
            if (row == null) {
                return;
            }
            try {
                var device = row.block_device ();
                if (device == null) {
                    throw new IOError.NOT_FOUND ("Block device is unavailable");
                }
                status.label = yield DesktopLauncher.open_disks (device, row.device_number);
            } catch (Error error) {
                status.label = error.message;
            }
        }

        /** Cancels the prior capacity request and rejects its eventual callback. */
        private void cancel_measurement () {
            measurement?.cancel ();
            measurement = null;
        }

        /** Requests capacity via asynchronous GIO only on explicit user action. */
        private void measure () {
            if (explicit_busy) {
                return;
            }
            var row = verified_selection ();
            if (row == null) {
                return;
            }
            automatic_request?.cancel ();
            cancel_measurement ();
            var request = new Cancellable ();
            measurement = request;
            explicit_busy = true;
            measure_button.sensitive = false;
            usage.visible = false;
            status.label = "Measuring selected file system…";
            measure_async.begin (row, request);
        }

        /** Publishes capacity only if the selected mount and request still match. */
        private async void measure_async (MountRecord row, Cancellable request) {
            try {
                var info = yield File.new_for_path (row.path).query_filesystem_info_async (
                    "filesystem::size,filesystem::free,filesystem::used", Priority.DEFAULT,
                    request);
                if (measurement != request || request.is_cancelled ()) {
                    return;
                }
                if (!row.is_current ()) {
                    throw new IOError.NOT_FOUND ("Mount changed during measurement");
                }
                row.update_capacity (info);
                status.label = "Total: %s · Used: %s · Free: %s · Available (GIO): %s".printf (
                    capacity_text (row.total_bytes), capacity_text (row.used_bytes),
                    capacity_text (row.free_bytes ()), capacity_text (row.available_bytes));
                double fraction = row.usage_fraction ();
                if (fraction >= 0) {
                    usage.fraction = fraction;
                    usage.text = "%.1f%% used".printf (100 * usage.fraction);
                    usage.visible = true;
                }
            } catch (Error error) {
                if (measurement == request && !request.is_cancelled ()) {
                    status.label = error.message;
                }
            } finally {
                explicit_busy = false;
                if (measurement != request) {
                    measure_button.sensitive = selection.get_selected_item () != null;
                }
            }
            if (measurement == request) {
                measurement = null;
                measure_button.sensitive = true;
                var rows = selection.model as ListStore;
                if (rows != null) {
                    for (uint index = 0; index < rows.get_n_items (); index++) {
                        if (rows.get_item (index) == row) {
                            var message = status.label;
                            rows.splice (index, 1, { row });
                            selection.selected = index;
                            status.label = message;
                            double fraction = row.usage_fraction ();
                            usage.visible = fraction >= 0;
                            if (fraction >= 0) {
                                usage.fraction = fraction;
                                usage.text = "%.1f%% used".printf (100 * fraction);
                            }
                            break;
                        }
                    }
                }
            }
        }
    }
}
