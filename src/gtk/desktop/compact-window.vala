namespace Processes {
    /** Displays a compact, independently closable graph backed by the shared sampler. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/compact-window.ui")]
    internal sealed class CompactWindow : Adw.ApplicationWindow {
        /** Selector follows DesktopSummary's stable metric order. */
        [GtkChild]
        private unowned Gtk.DropDown metric_choice;
        /** Current measurement and explicit unavailable status. */
        [GtkChild]
        private unowned Gtk.Label current_value;
        /** Accessible graph time and scale description. */
        [GtkChild]
        private unowned Gtk.Label graph_description;
        /** Holds the existing themed performance chart. */
        [GtkChild]
        private unowned Gtk.Box chart_host;
        /** The shared monitor is owned by the application. */
        private DesktopMonitor monitor;
        /** Owned by the widget tree. */
        private PerformanceChart chart;
        /** Shared presentation preferences. */
        private Settings settings = new Settings ("com.majoris.processes");
        /** Connection exists only while the window is mapped. */
        private ulong changed_handler;

        /** Constructs a compact window without starting collection prematurely. */
        public CompactWindow (Application application, DesktopMonitor monitor) {
            Object (application: application);
            this.monitor = monitor;
            chart = new PerformanceChart ();
            chart.content_height = 100;
            chart_host.append (chart);
            metric_choice.notify["selected"].connect (render);
        }

        /** Acquires one sampler consumer while the compact graph is visible. */
        public override void map () {
            base.map ();
            changed_handler = monitor.changed.connect (render);
            monitor.acquire ();
            render ();
        }

        /** Disconnects from the monitor and releases its sampling lease. */
        public override void unmap () {
            if (changed_handler != 0) {
                SignalHandler.disconnect (monitor, changed_handler);
                changed_handler = 0;
                monitor.release ();
            }
            base.unmap ();
        }

        /** Formats the compact network rate using the same units as Performance. */
        private string format_value (PerformanceMetric metric, double value) {
            if (metric.unit == "B/s" && value >= 0) {
                if (settings.get_boolean ("network-bits")) {
                    return "%.2f Mb/s".printf (value * 8 / 1000000);
                }
                if (settings.get_boolean ("decimal-units")) {
                    return format_size ((uint64) value) + "/s";
                }
            }
            return metric.format (value);
        }

        /** Updates the graph and accessible numeric equivalent from the latest sample. */
        private void render () {
            var snapshot = monitor.latest;
            var resource = snapshot == null ? null : snapshot.find (DesktopSummary.RESOURCE);
            uint selected = metric_choice.selected;
            if (snapshot == null || resource == null || selected >= resource.metrics.length ||
                get_monotonic_time () - snapshot.time_us > 20000000) {
                current_value.label = "Collecting measurements…";
                graph_description.label = "60-second history";
                chart.clear ();
                return;
            }
            var metric = resource.metrics.get (selected);
            current_value.label = format_value (metric, metric.value);
            double scale = chart.show_metric (monitor.history, resource.id, selected,
                metric.maximum, snapshot.time_us, 60);
            graph_description.label = "60 seconds · Scale: " + format_value (metric, scale);
        }
    }
}
