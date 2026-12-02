namespace Processes {
    /** Owns the visible performance dashboard and one cancellable collection worker. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/performance-page.ui")]
    internal sealed class PerformancePage : Gtk.Box {
        /** Resource selection includes dynamically discovered CPUs, disks and interfaces. */
        [GtkChild]
        private unowned Gtk.DropDown resource_choice;
        /** Metric selection within the currently selected device. */
        [GtkChild]
        private unowned Gtk.DropDown metric_choice;
        /** Sampling interval, including an explicit paused mode. */
        [GtkChild]
        private unowned Gtk.DropDown refresh_choice;
        /** Visible history span in seconds. */
        [GtkChild]
        private unowned Gtk.DropDown history_choice;
        /** Placeholder for the custom drawing area. */
        [GtkChild]
        private unowned Gtk.Box chart_host;
        /** Selected resource identification and measurement interpretation. */
        [GtkChild]
        private unowned Gtk.Label description;
        /** Latest numeric value of the selected metric. */
        [GtkChild]
        private unowned Gtk.Label current_value;
        /** Text equivalent of the vertical axis. */
        [GtkChild]
        private unowned Gtk.Label axis_label;
        /** Text equivalent of the horizontal axis. */
        [GtkChild]
        private unowned Gtk.Label time_label;
        /** Accessible list of the latest values of every metric on the selected device. */
        [GtkChild]
        private unowned Gtk.Label details;
        /** Opens a selected block device in the installed storage application. */
        [GtkChild]
        private unowned Gtk.Button disks_button;
        /** Sampling and unavailable-data explanation. */
        [GtkChild]
        private unowned Gtk.Label status;
        /** Persistent preferences shared with the main window. */
        private Settings settings;
        /** Expandable previews for devices or logical CPUs. */
        [GtkChild]
        private unowned Gtk.Expander preview_expander;
        /** Selects a bounded page of resource or CPU previews. */
        [GtkChild]
        private unowned Gtk.DropDown preview_page;
        /** Hosts a fixed maximum of twelve preview graphs at a time. */
        [GtkChild]
        private unowned Gtk.Grid preview_grid;
        /** Resource identities and labels associated with live preview widgets. */
        private string[] preview_ids = {};
        /** Graphs owned by the preview grid. */
        private GenericArray<PerformanceChart> previews = new GenericArray<PerformanceChart> ();
        /** Accessible current values beside each miniature graph. */
        private GenericArray<Gtk.Label> preview_labels = new GenericArray<Gtk.Label> ();
        /** Number of device pages before the logical CPU pages. */
        private uint device_pages;
        /** Logical processors separated from device-level resources. */
        private string[] cpu_ids = {};
        /** Other resources in snapshot order. */
        private string[] device_ids = {};
        /** Persistent preference handler owned by the page. */
        private ulong preference_handler;
        /** Drawing area is owned by the widget hierarchy. */
        private PerformanceChart chart;
        /** Shared coordinator serializes performance collection. */
        private SnapshotCoordinator coordinator;
        /** Numeric history belongs exclusively to the GTK context. */
        private PerformanceHistory history = new PerformanceHistory ();
        /** Last published observation, retained while changing chart selection. */
        private PerformanceSnapshot? snapshot;
        /** Previous observation for deltas; discarded after pause or unmap. */
        private PerformanceSnapshot? baseline;
        /** Active cancellable until the worker's completion is dispatched. */
        private Cancellable? active_request;
        /** Invalidates completion from a previous sampling session. */
        private uint generation;
        /** Timer source, removed when hidden or paused. */
        private uint timer_id;
        /** Resource identities matching the dropdown indices. */
        private string[] resource_ids = {};
        /** Names matching the current metric dropdown model. */
        private string[] metric_names = {};
        /** Suppresses synchronous selection notifications during model updates. */
        private bool updating;

        /** Initializes the XML dashboard and its themed graph. */
        public PerformancePage (Settings? settings = null, SnapshotCoordinator? coordinator = null) {
            Object ();
            this.coordinator = coordinator ?? new SnapshotCoordinator ();
            this.settings = settings ?? new Settings ("com.majoris.processes");
            chart = new PerformanceChart ();
            chart_host.append (chart);
            resource_choice.notify["selected"].connect (on_resource_changed);
            metric_choice.notify["selected"].connect (render_selection);
            history_choice.notify["selected"].connect (render_selection);
            refresh_choice.notify["selected"].connect (restart_sampling);
            disks_button.clicked.connect (() => open_disks.begin ());
            this.settings.bind ("performance-refresh", refresh_choice, "selected",
                SettingsBindFlags.DEFAULT);
            this.settings.bind ("performance-history", history_choice, "selected",
                SettingsBindFlags.DEFAULT);
            this.settings.bind ("resource-previews", preview_expander, "visible",
                SettingsBindFlags.GET);
            preview_page.notify["selected"].connect (render_previews);
            preview_expander.notify["expanded"].connect (render_previews);
            WeakRef owner = WeakRef (this);
            preference_handler = this.settings.changed.connect ((key) => {
                var page = owner.get () as PerformancePage;
                if (page != null) {
                    page.preference_changed (key);
                }
            });
        }

        /** Applies live preference changes without replacing the active collection worker. */
        private void preference_changed (string key) {
            if (key == "shared-performance" ||
                (key == "custom-refresh" && refresh_choice.selected == 4)) {
                restart_sampling ();
            } else if (key == "graph-style" || key == "paired-graphs" ||
                key == "decimal-units" || key == "network-bits" || key == "resource-previews") {
                render_selection ();
            }
        }

        /** Starts a fresh observation when Performance becomes visible. */
        public override void map () {
            base.map ();
            restart_sampling ();
        }

        /** Cancels collection and drops the delta baseline before leaving the page. */
        public override void unmap () {
            stop_sampling ();
            base.unmap ();
        }

        /** Returns the selected refresh interval or zero when paused. */
        private uint interval () {
            switch (refresh_choice.selected) {
                case 0:
                    return 1;
                case 1:
                    return 2;
                case 2:
                    return 5;
                case 4:
                    return settings.get_uint ("custom-refresh");
                default:
                    return 0;
            }
        }

        /** Returns the requested visible graph duration. */
        private int history_seconds () {
            switch (history_choice.selected) {
                case 1:
                    return 120;
                case 2:
                    return 300;
                default:
                    return 60;
            }
        }

        /** Stops periodic work and invalidates any in-flight completion. */
        private void stop_sampling () {
            generation++;
            if (timer_id != 0) {
                Source.remove (timer_id);
                timer_id = 0;
            }
            active_request?.cancel ();
            baseline = null;
        }

        /** Restarts periodic sampling with the selected frequency. */
        private void restart_sampling () {
            stop_sampling ();
            if (!get_mapped ()) {
                return;
            }
            uint seconds = interval ();
            if (seconds == 0) {
                status.label = "Paused · displayed values are the last observation.";
                return;
            }
            status.label = "Collecting performance data…";
            refresh ();
            timer_id = Timeout.add_seconds (seconds, () => {
                refresh ();
                return Source.CONTINUE;
            });
        }

        /** Schedules collection off the main loop, never overlapping workers. */
        private void refresh () {
            if (!get_mapped () || interval () == 0 || active_request != null) {
                return;
            }
            var request = new Cancellable ();
            active_request = request;
            uint requested_generation = generation;
            bool reuse = settings.get_boolean ("shared-performance");
            int64 minimum_time = baseline == null ? 0 : baseline.time_us;
            new Thread<void*> ("performance-sampler", () => {
                PerformanceSnapshot? result = null;
                string failure = "";
                try {
                    if (reuse) {
                        result = SharedPerformance.read (request);
                    }
                    if (result == null || result.time_us < minimum_time) {
                        result = coordinator.collect_performance (request);
                    }
                } catch (Error error) {
                    failure = error.message;
                }
                Idle.add (() => {
                    active_request = null;
                    if (requested_generation == generation && !request.is_cancelled () &&
                        get_mapped ()) {
                        if (result != null) {
                            if (baseline == null || result.time_us > baseline.time_us) {
                                history.append (result, baseline == null ||
                                    baseline.shared != result.shared);
                            } else if (result.time_us < baseline.time_us) {
                                // Do not replace a newer live observation with an older cache.
                                return Source.REMOVE;
                            }
                            baseline = result;
                            snapshot = result;
                            update_preview_pages (result);
                            update_resources (result);
                            status.label = result.shared ?
                                "Personal monitor · %.1f seconds old".printf (
                                    (get_monotonic_time () - result.time_us) / 1000000.0) :
                                "Live · Unavailable means unsupported, unreadable, " +
                                "reset or awaiting a second sample.";
                        } else {
                            baseline = null;
                            status.label = "Collection failed: " + failure;
                        }
                    } else if (get_mapped () && interval () > 0) {
                        refresh ();
                    }
                    return Source.REMOVE;
                });
                return null;
            });
        }

        /** Resolves the selected resource from the latest observation. */
        private PerformanceResource? selected_resource () {
            if (snapshot == null || resource_choice.selected >= resource_ids.length) {
                return null;
            }
            return snapshot.find (resource_ids[resource_choice.selected]);
        }

        /** Refreshes device choices only on change, preserving selection by identity. */
        private void update_resources (PerformanceSnapshot result) {
            string selected_id = resource_choice.selected < resource_ids.length ?
                resource_ids[resource_choice.selected] : "cpu";
            string[] ids = new string[result.resources.length];
            string[] titles = new string[result.resources.length];
            bool changed = result.resources.length != resource_ids.length;
            uint selection = 0;
            for (uint index = 0; index < result.resources.length; index++) {
                var resource = result.resources.get (index);
                ids[index] = resource.id;
                titles[index] = resource.title;
                if (index >= resource_ids.length || resource_ids[index] != resource.id) {
                    changed = true;
                }
                if (resource.id == selected_id) {
                    selection = index;
                }
            }
            if (changed) {
                updating = true;
                resource_ids = ids;
                resource_choice.model = new Gtk.StringList (titles);
                resource_choice.selected = selection;
                updating = false;
                update_metrics ();
            } else {
                var resource = selected_resource ();
                bool metrics_changed = resource == null ||
                    resource.metrics.length != metric_names.length;
                if (resource != null && !metrics_changed) {
                    for (uint index = 0; index < resource.metrics.length; index++) {
                        if (resource.metrics.get (index).name != metric_names[index]) {
                            metrics_changed = true;
                            break;
                        }
                    }
                }
                if (metrics_changed) {
                    update_metrics ();
                } else {
                    render_selection ();
                }
            }
        }

        /** Rebuilds metric choices when the user selects another resource. */
        private void on_resource_changed () {
            if (!updating) {
                update_metrics ();
            }
        }

        /** Preserves a matching metric label on device change; otherwise chooses the first. */
        private void update_metrics () {
            var resource = selected_resource ();
            string previous_name = metric_choice.selected < metric_names.length ?
                metric_names[metric_choice.selected] : "";
            string[] names = {};
            uint selection = 0;
            if (resource != null) {
                for (uint index = 0; index < resource.metrics.length; index++) {
                    var metric = resource.metrics.get (index);
                    names += metric.name;
                    if (metric.name == previous_name) {
                        selection = index;
                    }
                }
            }
            updating = true;
            metric_names = names;
            metric_choice.model = new Gtk.StringList (names);
            metric_choice.selected = selection;
            updating = false;
            render_selection ();
        }

        /** Delegates the selected disk without guessing a private application command line. */
        private async void open_disks () {
            var resource = selected_resource ();
            if (resource == null || !resource.id.has_prefix ("disk:")) {
                return;
            }
            var fields = resource.id.split (":");
            if (fields.length < 5) {
                return;
            }
            try {
                var device = MountRecord.resolve_block_device (fields[1] + ":" + fields[2]);
                if (device == null || Path.get_basename (device) != fields[3]) {
                    throw new IOError.NOT_FOUND ("Selected block device is no longer available");
                }
                status.label = yield DesktopLauncher.open_disks (device, fields[1] + ":" + fields[2]);
            } catch (Error error) {
                status.label = error.message;
            }
        }

        /** Publishes current values and the chosen metric's actual time-series history. */
        private void render_selection () {
            if (updating) {
                return;
            }
            var resource = selected_resource ();
            var current = snapshot;
            disks_button.visible = resource != null && resource.id.has_prefix ("disk:");
            uint index = metric_choice.selected;
            if (resource == null || current == null || index >= resource.metrics.length) {
                description.label = "No resource selected";
                current_value.label = "Unavailable";
                details.label = "";
                axis_label.label = "";
                time_label.label = "";
                chart.clear ();
                return;
            }
            var metric = resource.metrics.get (index);
            description.label = resource.title + (resource.description == "" ? "" :
                " · " + resource.description);
            int paired = settings.get_boolean ("paired-graphs") ?
                paired_metric (resource, index) : -1;
            current_value.label = metric.name + ": " + format_value (metric, metric.value);
            if (paired >= 0) {
                var second = resource.metrics.get ((uint) paired);
                current_value.label += " (solid) · " + second.name + ": " +
                    format_value (second, second.value) + " (dashed)";
            }
            int seconds = history_seconds ();
            double maximum = chart.show_metric (history, resource.id, index, metric.maximum,
                current.time_us, seconds, paired, settings.get_uint ("graph-style") == 1, interval ());
            axis_label.label = "Graph scale: 0 – " + format_value (metric, maximum);
            time_label.label = "%d seconds ago → Last sample".printf (seconds);
            var text = new StringBuilder ();
            for (uint position = 0; position < resource.metrics.length; position++) {
                var entry = resource.metrics.get (position);
                if (position > 0) {
                    text.append ("\n");
                }
                text.append (entry.name + ": " + format_value (entry, entry.value));
            }
            details.label = text.str;
            render_previews ();
        }

        /** Selects compatible read/write, receive/send and CPU activity pairs. */
        internal static int paired_metric (PerformanceResource resource, uint index) {
            if (index >= resource.metrics.length) {
                return -1;
            }
            var metric = resource.metrics.get (index);
            string partner = "";
            switch (metric.name) {
                case "Read":
                    partner = "Write";
                    break;
                case "Write":
                    partner = "Read";
                    break;
                case "Receive":
                    partner = "Send";
                    break;
                case "Send":
                    partner = "Receive";
                    break;
                case "Utilization":
                    partner = resource.id.has_prefix ("cpu") ?
                    "Kernel and interrupts" : "";
                    break;
                case "Kernel and interrupts":
                    partner = "Utilization";
                    break;
                default:
                    return -1;
            }
            for (uint position = 0; position < resource.metrics.length; position++) {
                var other = resource.metrics.get (position);
                if (other.name == partner && other.unit == metric.unit &&
                    other.maximum == metric.maximum) {
                    return (int) position;
                }
            }
            return -1;
        }

        /** Applies display units only, preserving raw counters and graph scale. */
        private string format_value (PerformanceMetric metric, double value, string? id = null) {
            if (value < 0) {
                return "Unavailable";
            }
            var resource = selected_resource ();
            string resource_id = id ?? (resource == null ? "" : resource.id);
            bool bits = resource_id.has_prefix ("network:") &&
                metric.unit == "B/s" && settings.get_boolean ("network-bits");
            if (bits) {
                return "%.2f Mb/s".printf (value * 8 / 1000000);
            }
            if (settings.get_boolean ("decimal-units") &&
                (metric.unit == "B" || metric.unit == "B/s")) {
                return format_size ((uint64) value) + (metric.unit == "B/s" ? "/s" : "");
            }
            return metric.format (value);
        }

        /** Updates page choices only when the observed resource topology changes. */
        private void update_preview_pages (PerformanceSnapshot current) {
            string[] devices = {};
            string[] cpus = {};
            for (uint index = 0; index < current.resources.length; index++) {
                var resource = current.resources.get (index);
                if (resource.metrics.length == 0) {
                    continue;
                }
                if (resource.id.has_prefix ("cpu") && resource.id != "cpu" &&
                    ProcfsReader.counter (resource.id.substring (3)) >= 0) {
                    cpus += resource.id;
                } else {
                    devices += resource.id;
                }
            }
            if (string.joinv ("|", devices) == string.joinv ("|", device_ids) &&
                string.joinv ("|", cpus) == string.joinv ("|", cpu_ids)) {
                return;
            }
            device_ids = devices;
            cpu_ids = cpus;
            device_pages = (uint) ((devices.length + 11) / 12);
            var labels = new Gtk.StringList (null);
            for (uint index = 0; index < device_pages; index++) {
                labels.append ("Resources · page %u".printf (index + 1));
            }
            for (int index = 0; index < (cpus.length + 11) / 12; index++) {
                labels.append ("Logical CPUs · page %d".printf (index + 1));
            }
            uint old = preview_page.selected;
            preview_page.model = labels;
            preview_page.selected = old < labels.get_n_items () ? old : 0;
        }

        /** Renders up to twelve graphs, retaining widgets while their identities are unchanged. */
        private void render_previews () {
            var current = snapshot;
            if (current == null || !preview_expander.expanded || !preview_expander.visible) {
                return;
            }
            uint page = preview_page.selected;
            if (page == uint.MAX) {
                return;
            }
            bool cores = page >= device_pages;
            uint start = (cores ? page - device_pages : page) * 12;
            var source = cores ? cpu_ids : device_ids;
            string[] ids = {};
            for (uint index = start; index < source.length && index < start + 12; index++) {
                ids += source[index];
            }
            if (string.joinv ("|", ids) != string.joinv ("|", preview_ids)) {
                while (preview_grid.get_first_child () != null) {
                    preview_grid.remove (preview_grid.get_first_child ());
                }
                previews = new GenericArray<PerformanceChart> ();
                preview_labels = new GenericArray<Gtk.Label> ();
                preview_ids = ids;
                for (int index = 0; index < ids.length; index++) {
                    var box = new Gtk.Box (Gtk.Orientation.VERTICAL, 4);
                    var label = new Gtk.Label (null);
                    label.wrap = true;
                    label.xalign = 0;
                    var mini = new PerformanceChart ();
                    mini.content_width = 100;
                    mini.content_height = 64;
                    box.append (label);
                    box.append (mini);
                    preview_grid.attach (box, index % 3, index / 3, 1, 1);
                    previews.add (mini);
                    preview_labels.add (label);
                }
            }
            for (uint index = 0; index < ids.length; index++) {
                var resource = current.find (ids[index]);
                if (resource == null || resource.metrics.length == 0) {
                    previews.get (index).clear ();
                    continue;
                }
                var metric = resource.metrics.get (0);
                preview_labels.get (index).label = resource.title + " · " + metric.name +
                    " · " + format_value (metric, metric.value, resource.id);
                previews.get (index).show_metric (history, resource.id, 0, metric.maximum,
                    current.time_us, history_seconds (), -1,
                    settings.get_uint ("graph-style") == 1, interval ());
            }
        }

        /** Disconnects the preference subscription before disposing the widget. */
        public override void dispose () {
            if (preference_handler != 0) {
                SignalHandler.disconnect (settings, preference_handler);
                preference_handler = 0;
            }
            base.dispose ();
        }
    }
}
