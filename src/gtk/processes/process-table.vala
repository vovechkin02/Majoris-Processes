namespace Processes {
    /** Owns the GTK column factories, tree expansion and lifetime-based selection restoration. */
    internal sealed class ProcessTable : Object {
        /** The column view borrowed from the page template. */
        private unowned Gtk.ColumnView view;
        /** Currently displayed flattened tree, retained while its selection is active. */
        private Gtk.TreeListModel? tree;
        /** Stable root store shared by flat and grouped inventories. */
        private ListStore? retained_roots;
        /** GTK selection for the current tree. */
        private Gtk.MultiSelection? selection;
        /** Known expandable rows and their previous expansion state. */
        private HashTable<string, bool> expansion = new HashTable<string, bool> (str_hash,
            str_equal);
        /** CPU column title also shows host utilization. */
        private Gtk.ColumnViewColumn cpu_column;
        /** Memory column title also shows host utilization. */
        private Gtk.ColumnViewColumn memory_column;

        /** Shared presentation settings; layout is separate for each table mode. */
        private Settings settings;
        /** Stable column registry, independent of drag order and dynamic titles. */
        private GenericArray<Gtk.ColumnViewColumn> columns =
            new GenericArray<Gtk.ColumnViewColumn> ();
        /** Host memory capacity for relative resource shading. */
        private uint64 memory_total;
        /** Logical CPU count in the current host sample. */
        private uint logical_cpus;
        /** Peak observed individual process storage throughput for relative shading. */
        private double disk_peak;
        /** Peak observed process socket payload rate, separate from unit IP rates. */
        private double payload_peak;
        /** Peak observed application-unit IP rate. */
        private double scope_peak;
        /** Peak observed estimated per-process package power. */
        private double energy_peak;
        /** True when the table includes the advanced process fields. */
        private bool advanced_mode;

        /** Initializes columns and a visibility menu using only theme-provided widgets. */
        public ProcessTable (Gtk.ColumnView view, Gtk.MenuButton columns_button,
            bool advanced = false, Settings? settings = null) {
            this.view = view;
            this.settings = settings ?? new Settings ("com.majoris.processes");
            advanced_mode = advanced;
            view.reorderable = true;
            var names = new string[] { "Name", "Status", "CPU", "Memory", "Disk", "Network (observed)",
                "GPU (observed engine)", "Estimated CPU Power", "PID", "User", "Priority", "Affinity", "Executable",
                "DRM local buffers", "DRM system buffers", "Accelerator (client)" };
            if (advanced) {
                names += "Parent PID";
                names += "Session";
                names += "Threads";
                names += "CPU ticks";
                names += "User ticks";
                names += "Kernel ticks";
                names += "Virtual memory";
                names += "Peak RSS";
                names += "Swap";
                names += "Read bytes";
                names += "Write bytes";
                names += "Read calls";
                names += "Write calls";
                names += "Last CPU";
                names += "Policy";
                names += "Context switches (V / I)";
                names += "Start ticks";
                names += "UID";
                names += "GIDs";
                names += "Effective capabilities";
                names += "Seccomp";
                names += "Control group";
                names += "Application ID";
                names += "Command line";
            }
            names += "NVIDIA memory (observed)";
            if (advanced) {
                names += "Debian package";
                names += "Executable architecture";
            }
            var choices = new Gtk.Box (Gtk.Orientation.VERTICAL, 4);
            choices.margin_top = 8;
            choices.margin_bottom = 8;
            choices.margin_start = 8;
            choices.margin_end = 8;
            for (uint index = 0; index < names.length; index++) {
                var column = create_column (names[index], index);
                view.append_column (column);
                columns.add (column);
                if (index == 2) {
                    cpu_column = column;
                } else if (index == 3) {
                    memory_column = column;
                }
                if (index != 0) {
                    column.visible = advanced ?
                        (index == 1 || index == 2 || index == 3 || index == 8 || index == 9 ||
                         index == 16 || index == 18 || index == 22) : index < 8;
                    var check = new Gtk.CheckButton.with_label (names[index]);
                    check.active = column.visible;
                    check.bind_property ("active", column, "visible",
                        BindingFlags.BIDIRECTIONAL | BindingFlags.SYNC_CREATE);
                    choices.append (check);
                }
            }
            var popover = new Gtk.Popover ();
            var scroll = new Gtk.ScrolledWindow ();
            scroll.set_policy (Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC);
            scroll.max_content_height = 360;
            scroll.propagate_natural_height = true;
            scroll.child = choices;
            popover.child = scroll;
            columns_button.popover = popover;
            restore_layout ();
        }

        /** Returns the stable settings key for the current table mode. */
        private string layout_key () {
            return advanced_mode ? "details-columns" : "process-columns";
        }

        /** Saves visible order, width and visibility using stable column indices. */
        public void save_layout () {
            string[] entries = {};
            var ordered = view.columns;
            for (uint position = 0; position < ordered.get_n_items (); position++) {
                var column = (Gtk.ColumnViewColumn) ordered.get_item (position);
                for (uint index = 0; index < columns.length; index++) {
                    if (columns.get (index) == column) {
                        entries += "%u:%d:%d".printf (index, column.fixed_width,
                            column.visible ? 1 : 0);
                        break;
                    }
                }
            }
            settings.set_strv (layout_key (), entries);
        }

        /** Restores valid known columns; malformed and unknown settings are ignored. */
        private void restore_layout () {
            var seen = new HashTable<uint, bool> (direct_hash, direct_equal);
            uint position = 0;
            foreach (var entry in settings.get_strv (layout_key ())) {
                if (position >= columns.length) {
                    break;
                }
                var fields = entry.split (":");
                uint index = 0;
                int width = 0;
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

        /** Captures currently visible selected keys, including selected application children. */
        public HashTable<string, bool> selected_keys () {
            var keys = new HashTable<string, bool> (str_hash, str_equal);
            if (tree == null || selection == null) {
                return keys;
            }
            for (uint index = 0; index < tree.get_n_items (); index++) {
                if (!selection.is_selected (index)) {
                    continue;
                }
                var row = get_row (index);
                if (row != null) {
                    keys.insert (row.key, true);
                    if (row.application_group) {
                        for (uint child = 0; child < row.children.get_n_items (); child++) {
                            var item = (ProcessRow) row.children.get_item (child);
                            keys.insert (item.key, true);
                        }
                    }
                }
            }
            return keys;
        }

        /** Returns a selected process row only when exactly one concrete lifetime is selected. */
        public ProcessSample? single_sample (ProcessSnapshot snapshot) {
            var keys = selected_keys ();
            ProcessSample? result = null;
            bool multiple = false;
            snapshot.samples.foreach ((pid, sample) => {
                if (keys.contains (sample.key ())) {
                    if (result != null) {
                        multiple = true;
                    }
                    result = sample;
                }
            });
            return multiple ? null : result;
        }

        /** Replaces the displayed model while restoring expansion and selected lifetimes. */
        public void replace (ListStore roots, HashTable<string, bool> keys,
                             ProcessSnapshot snapshot, bool flat = false) {
            memory_total = snapshot.memory_total;
            logical_cpus = snapshot.logical_cpus;
            disk_peak = payload_peak = scope_peak = energy_peak = 0;
            snapshot.samples.foreach ((pid, sample) => {
                disk_peak = double.max (disk_peak, sample.disk_rate);
                payload_peak = double.max (payload_peak, sample.payload_rate);
                energy_peak = double.max (energy_peak, sample.energy_watts);
                if (sample.network_scope != null) {
                    scope_peak = double.max (scope_peak, sample.network_scope.rate);
                }
            });
            remember_expansion ();
            if (retained_roots != null && selection != null) {
                if (flat) {
                    ProcessViewModel.reconcile_flat (retained_roots, roots);
                } else {
                    ProcessViewModel.reconcile_tree (retained_roots, roots);
                }
                selection.unselect_all ();
            } else {
                retained_roots = roots;
                tree = new Gtk.TreeListModel (roots, false, false, (item) => {
                    var row = (ProcessRow) item;
                    return row.children.get_n_items () > 0 ? row.children : null;
                });
                selection = new Gtk.MultiSelection (tree);
                view.model = selection;
            }
            // Expanding a row inserts its children immediately after that row.
            for (uint index = 0; index < tree.get_n_items (); index++) {
                var tree_row = tree.get_row (index);
                var row = (ProcessRow) tree_row.get_item ();
                if (tree_row.is_expandable ()) {
                    bool expanded = expansion.contains (row.key) ? expansion.lookup (row.key) :
                        row.key.has_prefix ("category:");
                    tree_row.set_expanded (expanded);
                }
                if (keys.contains (row.key)) {
                    selection.select_item (index, false);
                }
            }
            string cpu_title = settings.get_boolean ("per-core-cpu") ?
                "CPU (per core)" : "CPU";
            cpu_column.title = snapshot.cpu_percent >= 0 ? cpu_title +
                " · host %.0f%%".printf (snapshot.cpu_percent) : cpu_title;
            if (snapshot.memory_total > 0 && snapshot.memory_available >= 0 &&
                (uint64) snapshot.memory_available <= snapshot.memory_total) {
                double percent = 100.0 * (1.0 -
                    (double) snapshot.memory_available / snapshot.memory_total);
                memory_column.title = "Memory %.0f%%".printf (percent);
            } else {
                memory_column.title = "Memory";
            }
        }

        /** Updates device summaries without combining overlapping interfaces or GPU engines. */
        public void update_host_summary (PerformanceSnapshot? sample) {
            var resource = sample == null ? null : sample.find (DesktopSummary.RESOURCE);
            double disk = DesktopSummary.metric (resource, "Busiest disk");
            double network = DesktopSummary.metric (resource, "Busiest network interface");
            double gpu = DesktopSummary.metric (resource, "Busiest measured GPU");
            columns.get (4).title = disk < 0 ? "Disk" : "Disk · peak %.0f%%".printf (disk);
            var flags = settings.get_boolean ("decimal-units") ? FormatSizeFlags.DEFAULT :
                FormatSizeFlags.IEC_UNITS;
            string rate = "";
            if (network >= 0) {
                rate = settings.get_boolean ("network-bits") ?
                    "%.2f Mbit/s".printf (network * 8 / 1000000) :
                    format_size ((uint64) network, flags) + "/s";
            }
            columns.get (5).title = "Network (observed)" + (rate == "" ? "" : " · peak " + rate);
            columns.get (6).title = gpu < 0 ? "GPU (observed engine)" :
                "GPU · peak %.0f%%".printf (gpu);
        }

        /** Saves only currently visible expansion states, bounding retained keys to the scan. */
        private void remember_expansion () {
            expansion.remove_all ();
            if (tree == null) {
                return;
            }
            for (uint index = 0; index < tree.get_n_items (); index++) {
                var tree_row = tree.get_row (index);
                if (tree_row.is_expandable ()) {
                    var row = (ProcessRow) tree_row.get_item ();
                    expansion.insert (row.key, tree_row.get_expanded ());
                }
            }
        }

        /** Returns the concrete process at an activated row, never an application group. */
        public ProcessSample? sample_at (uint index) {
            var row = get_row (index);
            return row == null ? null : row.sample;
        }

        /** Resolves a visible GTK tree row to its domain presentation node. */
        private ProcessRow? get_row (uint index) {
            if (tree == null) {
                return null;
            }
            var row = tree.get_row (index);
            return row == null ? null : (ProcessRow) row.get_item ();
        }

        /** Builds a recycling column factory, including the tree expander in the name column. */
        private Gtk.ColumnViewColumn create_column (string title, uint index) {
            var factory = new Gtk.SignalListItemFactory ();
            WeakRef owner = WeakRef (this);
            factory.setup.connect ((factory_item) => {
                var item = (Gtk.ListItem) factory_item;
                var label = new Gtk.Label (null);
                label.xalign = (index >= 2 && index <= 8) || index >= 13 ? 1 : 0;
                label.ellipsize = Pango.EllipsizeMode.END;
                if (index == 0) {
                    var box = new Gtk.Box (Gtk.Orientation.HORIZONTAL, 8);
                    var image = new Gtk.Image ();
                    image.pixel_size = 16;
                    box.append (image);
                    box.append (label);
                    var expander = new Gtk.TreeExpander ();
                    expander.child = box;
                    item.child = expander;
                } else if (index >= 2 && index <= 7) {
                    item.child = new ResourceCell ();
                } else {
                    item.child = label;
                }
            });
            factory.bind.connect ((factory_item) => {
                var item = (Gtk.ListItem) factory_item;
                var tree_row = (Gtk.TreeListRow) item.item;
                var row = (ProcessRow) tree_row.get_item ();
                var table = owner.get () as ProcessTable;
                if (table == null) {
                    return;
                }
                table.render_item (item, tree_row, row, index);
                WeakRef bound_item = WeakRef (item);
                ulong handler = row.refreshed.connect (() => {
                    var active_item = bound_item.get () as Gtk.ListItem;
                    var active_table = owner.get () as ProcessTable;
                    if (active_item != null && active_table != null) {
                        var active_row = active_item.item as Gtk.TreeListRow;
                        if (active_row != null) {
                            active_table.render_item (active_item, active_row,
                                (ProcessRow) active_row.get_item (), index);
                        }
                    }
                });
                item.set_data<ulong> ("process-refresh-handler", handler);
            });
            factory.unbind.connect ((factory_item) => {
                var item = (Gtk.ListItem) factory_item;
                var tree_row = item.item as Gtk.TreeListRow;
                ulong handler = item.get_data<ulong> ("process-refresh-handler");
                if (tree_row != null && handler != 0) {
                    SignalHandler.disconnect (tree_row.get_item (), handler);
                }
                item.set_data<ulong> ("process-refresh-handler", 0);
                if (index == 0) {
                    ((Gtk.TreeExpander) item.child).list_row = null;
                }
            });
            var column = new Gtk.ColumnViewColumn (title, factory);
            column.resizable = true;
            column.expand = index == 0;
            return column;
        }

        /** Renders only bound widgets when a stable process row receives a new sample. */
        private void render_item (Gtk.ListItem item, Gtk.TreeListRow tree_row,
            ProcessRow row, uint index) {
            if (index == 0) {
                var expander = (Gtk.TreeExpander) item.child;
                expander.list_row = tree_row;
                var box = (Gtk.Box) expander.child;
                var image = (Gtk.Image) box.get_first_child ();
                var label = (Gtk.Label) box.get_last_child ();
                if (row.icon != null) {
                    image.set_from_gicon (row.icon);
                } else {
                    image.set_from_icon_name (row.sample != null ? "application-x-executable" :
                        "folder-symbolic");
                }
                label.label = row.application_group ? "%s (%u)".printf (row.name,
                    row.children.get_n_items ()) : row.name;
                label.tooltip_text = row.sample != null ? row.sample.command : row.name;
            } else {
                if (item.child is ResourceCell) {
                    var cell = (ResourceCell) item.child;
                    string scale = index == 2 ? "Share of host CPU" :
                        index == 3 ? "Share of host memory (RSS; may overlap)" :
                        index == 6 ? "Busiest observed graphics engine" :
                        "Relative to peak observed process or comparable unit in this sample";
                    cell.update_value (cell_text (row, index),
                        resource_fraction (row, index),
                        settings.get_boolean ("resource-heatmaps"), scale);
                    return;
                }
                var label = (Gtk.Label) item.child;
                label.label = cell_text (row, index);
                if (index == 6 || index == 15) {
                    label.tooltip_text = label.label + " · Busiest visible client engine";
                } else if (index == 13 || index == 14) {
                    label.tooltip_text = label.label + " · Known resident buffers; shared buffers may overlap";
                } else {
                    label.tooltip_text = label.label;
                }
            }
        }

        /** Computes a meaningful normalized fraction; unknown denominators stay unavailable. */
        private double resource_fraction (ProcessRow row, uint index) {
            switch (index) {
                case 2:
                    return row.cpu < 0 ? -1 : row.cpu / 100;
                case 3:
                    return row.memory < 0 || memory_total == 0 ? -1 :
                        row.memory / memory_total;
                case 4:
                    return relative_fraction (row.disk, disk_peak);
                case 5:
                    return row.network.payload_rate >= 0 ?
                        relative_fraction (row.network.payload_rate, payload_peak) :
                        relative_fraction (row.network.rate, scope_peak);
                case 6:
                    return row.gpu < 0 ? -1 : row.gpu / 100;
                case 7:
                    return relative_fraction (row.energy, energy_peak);
                default:
                    return -1;
            }
        }

        /** Avoids division by zero and preserves missing values for relative heatmaps. */
        private static double relative_fraction (double value, double peak) {
            return value < 0 ? -1 : value == 0 ? 0 : peak > 0 ? value / peak : -1;
        }

        /** Formats actual measurements and marks incomplete aggregate values as lower bounds. */
        private string cell_text (ProcessRow row, uint index) {
            var sample = row.sample;
            if (index == (advanced_mode ? 40 : 16)) {
                return sample == null ? "—" : format_metric (sample.nvml_memory, true, false);
            }
            switch (index) {
                case 1:
                    if (sample == null) {
                        return row.application_group && row.window_unresponsive ?
                            "Window unresponsive" : "";
                    }
                    return sample.policy == 5 ? sample.status_text () + " · Efficient" :
                        sample.status_text ();
                case 2:
                    return row.cpu < 0 || (settings.get_boolean ("per-core-cpu") &&
                        logical_cpus == 0) ? "—" : (row.cpu_partial ? "≥" : "") +
                        "%.1f%%".printf (settings.get_boolean ("per-core-cpu") && logical_cpus > 0 ?
                            row.cpu * logical_cpus : row.cpu);
                case 3:
                    return format_metric (row.memory, row.memory_partial, false);
                case 4:
                    return format_metric (row.disk, row.disk_partial, true);
                case 5:
                    return row.network.display (settings.get_boolean ("network-bits"),
                        settings.get_boolean ("decimal-units"));
                case 6:
                    return row.gpu < 0 ? "—" : "%.1f%%".printf (row.gpu);
                case 7:
                    return row.energy < 0 ? "—" : (row.energy_partial ? "≥" : "") +
                        "%.3f W".printf (row.energy);
                case 8:
                    return sample == null ? "" : sample.record.identity.pid.to_string ();
                case 9:
                    return sample == null ? "" : sample.user;
                case 10:
                    return sample == null ? "" : sample.nice_value.to_string ();
                case 11:
                    return sample == null || sample.affinity == "" ? "—" : sample.affinity;
                case 12:
                    return sample == null || sample.executable == "" ? "—" :
                        sample.executable.make_valid ();
                case 13:
                    return sample == null ? "—" :
                        format_metric (sample.drm.resident_bytes (true), false, false);
                case 14:
                    return sample == null ? "—" :
                        format_metric (sample.drm.resident_bytes (false), false, false);
                case 15:
                    return sample == null || sample.accelerator_percent < 0 ? "—" :
                        "%.1f%%".printf (sample.accelerator_percent);
                default:
                    return sample == null ? "—" : advanced_text (sample, index);
            }
        }

        /** Formats advanced columns from the already collected scan, without extra I/O. */
        private string advanced_text (ProcessSample sample, uint index) {
            switch (index) {
                case 16:
                    return sample.record.parent_pid.to_string ();
                case 17:
                    return format_count (sample.session_id);
                case 18:
                    return format_count (sample.thread_count);
                case 19:
                    return sample.cpu_ticks.to_string ();
                case 20:
                    return format_count (sample.user_ticks);
                case 21:
                    return format_count (sample.system_ticks);
                case 22:
                    return format_metric (sample.virtual_bytes, false, false);
                case 23:
                    return format_metric (sample.peak_bytes, false, false);
                case 24:
                    return format_metric (sample.swap_bytes, false, false);
                case 25:
                    return format_metric (sample.read_bytes, false, false);
                case 26:
                    return format_metric (sample.write_bytes, false, false);
                case 27:
                    return format_count (sample.read_calls);
                case 28:
                    return format_count (sample.write_calls);
                case 29:
                    return format_count (sample.last_cpu);
                case 30:
                    return sample.scheduling_policy_text ();
                case 31:
                    return available_text (sample.context_switches);
                case 32:
                    return sample.record.identity.start_time_ticks.to_string ();
                case 33:
                    return sample.record.uid.to_string ();
                case 34:
                    return available_text (sample.gids);
                case 35:
                    return available_text (sample.capabilities);
                case 36:
                    return available_text (sample.seccomp);
                case 37:
                    return available_text (sample.cgroup);
                case 38:
                    return available_text (sample.app_id);
                case 39:
                    return available_text (sample.command);
                case 41:
                    return available_text (sample.package_name);
                case 42:
                    return available_text (sample.architecture);
                default:
                    return "—";
            }
        }

        /** Displays an unavailable numeric counter without replacing it with zero. */
        private static string format_count (int64 value) {
            return value < 0 ? "—" : value.to_string ();
        }

        /** Keeps empty or non-UTF-8 procfs strings safe for display. */
        private static string available_text (string value) {
            return value == "" ? "—" : value.make_valid ();
        }

        /** Formats byte values in IEC units without inventing missing readings. */
        private string format_metric (double value, bool partial, bool rate) {
            if (value < 0) {
                return "—";
            }
            return (partial ? "≥" : "") + format_size ((uint64) value,
                settings.get_boolean ("decimal-units") ? FormatSizeFlags.DEFAULT :
                FormatSizeFlags.IEC_UNITS) + (rate ? "/s" : "");
        }
    }
}
