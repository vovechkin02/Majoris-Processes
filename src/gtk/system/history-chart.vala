namespace Processes {
    /** Retains the buckets for one exact resource, metric, lifetime and unit. */
    internal sealed class HistoryPlotSeries : Object {
        /** Exact series key from the shared observation protocol. */
        public string key { get; private set; }
        /** Human-readable legend, including the observed lifetime. */
        public string name { get; private set; }
        /** Buckets in newest-first order. */
        public GenericArray<SystemObservationRow> points { get; private set; default = new GenericArray<SystemObservationRow> (); }

        /** Captures the exact series identity and an accessible legend. */
        public HistoryPlotSeries (SystemObservationRow row) {
            key = row.history_key;
            name = "%s · %s · %s".printf (row.get_cell (0), row.get_cell (1), row.identity);
        }
    }

    /** Renders up to four compatible historical series with explicit missing gaps. */
    internal sealed class HistoryChart : Object {
        /** Maximum simultaneous series, to keep comparison readable and bounded. */
        private const uint MAX_SERIES = 4;
        /** XML-owned plot surface. */
        private weak Gtk.DrawingArea area;
        /** XML-owned accessible range description. */
        private weak Gtk.Label label;
        /** Selected and compatible comparison series. */
        private GenericArray<HistoryPlotSeries> series = new GenericArray<HistoryPlotSeries> ();
        /** Inclusive start of the requested UTC display range. */
        private int64 start;
        /** End of the requested UTC display range. */
        private int64 end;
        /** Lower observed value. */
        private double minimum;
        /** Upper observed value. */
        private double maximum;

        /** Binds theme-aware drawing to the lifetime of the page controller. */
        public HistoryChart (Gtk.DrawingArea area, Gtk.Label label) {
            this.area = area;
            this.label = label;
            WeakRef owner = WeakRef (this);
            area.set_draw_func ((widget, context, width, height) => {
                var chart = owner.get () as HistoryChart;
                if (chart != null) {
                    chart.draw (context, width, height);
                }
            });
        }

        /** Removes stale data on provider, selection or query changes. */
        public void clear () {
            series = new GenericArray<HistoryPlotSeries> ();
            label.label = "Select a history row to plot its series. Missing buckets remain blank.";
            area.queue_draw ();
        }

        /** Compares only compatible units and tiers in the returned bounded inventory. */
        public void show_series (ListStore records, SystemObservationRow selected, int hours,
            bool compare = false) {
            series = new GenericArray<HistoryPlotSeries> ();
            if (selected.history_key == "" || selected.history_tier <= 0) {
                clear ();
                return;
            }
            end = get_real_time () / 1000000;
            start = end - (int64) hours * 3600;
            start -= start % selected.history_tier;
            minimum = selected.history_minimum;
            maximum = selected.history_maximum;
            var lookup = new HashTable<string, HistoryPlotSeries> (str_hash, str_equal);
            var primary = new HistoryPlotSeries (selected);
            series.add (primary);
            lookup.insert (primary.key, primary);
            for (uint index = 0; index < records.get_n_items (); index++) {
                var row = records.get_item (index) as SystemObservationRow;
                if (row == null || row.history_key == "" ||
                    row.history_tier != selected.history_tier ||
                    row.get_cell (3) != selected.get_cell (3) ||
                    row.history_time < start || row.history_time > end) {
                    continue;
                }
                var target = lookup.lookup (row.history_key);
                if (target == null) {
                    if (!compare || series.length >= MAX_SERIES) {
                        continue;
                    }
                    target = new HistoryPlotSeries (row);
                    series.add (target);
                    lookup.insert (target.key, target);
                }
                target.points.add (row);
                minimum = double.min (minimum, row.history_minimum);
                maximum = double.max (maximum, row.history_maximum);
            }
            string[] styles = { "Solid", "Dashed", "Dotted", "Dash-dot" };
            var legend = new StringBuilder ("%.4g–%.4g %s · %d hours\n".printf (
                minimum, maximum, selected.get_cell (3), hours));
            for (uint index = 0; index < series.length; index++) {
                var item = series.get (index);
                legend.append_printf ("%s: %s (%u buckets)\n", styles[index], item.name,
                    item.points.length);
            }
            legend.append ("Average lines; selected-series min/max ranges. Only returned buckets are plotted.");
            label.label = legend.str;
            area.queue_draw ();
        }

        /** Maps one observation to the shared vertical scale, including constant series. */
        private double ordinate (double value, double height) {
            return maximum > minimum ? 4 + height * (maximum - value) / (maximum - minimum) :
                4 + height / 2;
        }

        /** Draws the shared scale and each series without joining missing buckets. */
        private void draw (Cairo.Context context, int width, int height) {
            if (area == null || series.length == 0 || end <= start) {
                return;
            }
            var color = area.get_style_context ().get_color ();
            double graph_width = double.max (1, width - 8);
            double graph_height = double.max (1, height - 8);
            context.set_line_width (1);
            context.set_source_rgba (color.red, color.green, color.blue, 0.18);
            for (int index = 0; index <= 4; index++) {
                double y = 4 + graph_height * index / 4;
                context.move_to (4, y);
                context.line_to (4 + graph_width, y);
            }
            context.stroke ();
            for (uint index = 0; index < series.length; index++) {
                draw_series (context, series.get (index), index, graph_width, graph_height, color);
            }
        }

        /** Uses distinct line patterns rather than hard-coded theme colors. */
        private void draw_series (Cairo.Context context, HistoryPlotSeries item, uint style,
            double width, double height, Gdk.RGBA color) {
            int64 previous = 0;
            double previous_x = 0;
            double previous_y = 0;
            double[] dashes = {};
            if (style == 1) {
                dashes = { 6.0, 3.0 };
            } else if (style == 2) {
                dashes = { 1.0, 3.0 };
            } else if (style == 3) {
                dashes = { 6.0, 2.0, 1.0, 2.0 };
            }
            context.save ();
            context.set_dash (dashes, 0);
            for (uint index = item.points.length; index > 0; index--) {
                var row = item.points.get (index - 1);
                double x = 4 + width * (row.history_time - start) / (end - start);
                double y = ordinate (row.history_average, height);
                if (style == 0) {
                    context.set_source_rgba (color.red, color.green, color.blue, 0.35);
                    context.move_to (x, ordinate (row.history_minimum, height));
                    context.line_to (x, ordinate (row.history_maximum, height));
                    context.stroke ();
                }
                context.set_source_rgba (color.red, color.green, color.blue, 0.95);
                if (previous != 0 && row.history_time - previous == row.history_tier) {
                    context.move_to (previous_x, previous_y);
                    context.line_to (x, y);
                    context.stroke ();
                }
                context.rectangle (x - 1, y - 1, 2, 2);
                context.fill ();
                previous = row.history_time;
                previous_x = x;
                previous_y = y;
            }
            context.restore ();
        }
    }
}
