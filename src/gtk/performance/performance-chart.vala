namespace Processes {
    /** Draws a selected measurement using theme colors and monotonic sample spacing. */
    internal sealed class PerformanceChart : Gtk.DrawingArea {
        /** The owning page supplies a bounded history on the GTK context. */
        private PerformanceHistory? history;
        /** Selected stable resource identity. */
        private string resource_id = "";
        /** Stable metric identity in the latest selected resource layout. */
        private string? metric_key;
        /** Stable identity of the optional paired measurement. */
        private string? paired_key;
        /** Optional second measurement sharing the same unit and scale. */
        private int paired_index = -1;
        /** Whether the primary line includes a translucent area. */
        private bool filled;
        /** Upper bound of the graph's vertical axis. */
        private double maximum = 1;
        /** Right edge of the graph in monotonic microseconds. */
        private int64 end_us;
        /** Largest acceptable time between adjacent samples for this graph. */
        private int64 maximum_gap_us = 12000000;
        /** Horizontal axis span in microseconds. */
        private int64 span_us;

        /** Configures rendering without introducing application-specific CSS. */
        public PerformanceChart () {
            Object (content_width: 240, content_height: 200, hexpand: true, vexpand: true);
            WeakRef owner = WeakRef (this);
            set_draw_func ((area, context, width, height) => {
                var chart = owner.get () as PerformanceChart;
                if (chart != null) {
                    chart.draw_history (context, width, height);
                }
            });
        }

        /** Updates selection and scaling; returns the maximum for the accessible axis label. */
        public double show_metric (PerformanceHistory history, string id, uint metric,
            double fixed_maximum, int64 end_us, int seconds, int paired = -1,
            bool filled = false, uint interval_seconds = 2) {
            this.history = history;
            resource_id = id;
            paired_index = paired;
            metric_key = null;
            paired_key = null;
            for (uint count = history.frames.length; count > 0; count--) {
                var frame = history.frames.get (count - 1);
                if (frame.time_us <= end_us) {
                    metric_key = frame.metric_key (id, metric);
                    if (paired >= 0) {
                        paired_key = frame.metric_key (id, (uint) paired);
                    }
                    break;
                }
            }
            this.filled = filled;
            maximum_gap_us = interval_seconds == 0 ? 180000000 :
                (int64) uint.max (12, interval_seconds * 3) * 1000000;
            this.end_us = end_us;
            span_us = (int64) seconds * 1000000;
            maximum = fixed_maximum > 0 ? fixed_maximum : 1;
            if (fixed_maximum <= 0) {
                for (uint index = 0; index < history.frames.length; index++) {
                    var frame = history.frames.get (index);
                    if (frame.time_us >= end_us - span_us && frame.time_us <= end_us) {
                        maximum = double.max (maximum, frame.get_named_value (id, metric_key));
                        if (paired >= 0) {
                            maximum = double.max (maximum, frame.get_named_value (id, paired_key));
                        }
                    }
                }
            }
            queue_draw ();
            return maximum;
        }

        /** Removes outdated graph content when no metric is available for selection. */
        public void clear () {
            history = null;
            queue_draw ();
        }

        /** Draws gaps for unavailable values, missing devices and long collection pauses. */
        private void draw_history (Cairo.Context context, int width, int height) {
            var color = get_style_context ().get_color ();
            double left = 1;
            double top = 1;
            double graph_width = double.max (1, width - 2);
            double graph_height = double.max (1, height - 2);
            context.set_line_width (1);
            context.set_source_rgba (color.red, color.green, color.blue, 0.18);
            for (int index = 0; index <= 4; index++) {
                double y = top + graph_height * index / 4;
                context.move_to (left, y);
                context.line_to (left + graph_width, y);
            }
            for (int index = 0; index <= 6; index++) {
                double x = left + graph_width * index / 6;
                context.move_to (x, top);
                context.line_to (x, top + graph_height);
            }
            context.stroke ();
            var current = history;
            if (current == null || span_us <= 0) {
                return;
            }
            context.rectangle (left, top, graph_width, graph_height);
            context.clip ();
            context.set_source_rgba (color.red, color.green, color.blue, 0.9);
            draw_series (context, current, metric_key, left, top, graph_width, graph_height,
                filled);
            if (paired_index >= 0) {
                context.set_dash ({ 5.0, 3.0 }, 0);
                draw_series (context, current, paired_key, left, top, graph_width,
                    graph_height, false);
                context.set_dash ({}, 0);
            }
        }

        /** Draws one series, breaking the path at missing observations or long pauses. */
        private void draw_series (Cairo.Context context, PerformanceHistory current, string? key,
            double left, double top, double graph_width, double graph_height, bool fill) {
            context.set_line_width (2);
            int64 start_us = end_us - span_us;
            int64 previous_us = 0;
            bool connected = false;
            double previous_x = 0;
            double previous_y = 0;
            for (uint index = 0; index < current.frames.length; index++) {
                var frame = current.frames.get (index);
                if (frame.time_us < start_us || frame.time_us > end_us) {
                    continue;
                }
                double value = frame.get_named_value (resource_id, key);
                if (value < 0) {
                    connected = false;
                    continue;
                }
                double x = left + graph_width * (frame.time_us - start_us) / span_us;
                double y = top + graph_height * (1 - double.min (1, value / maximum));
                if (!connected || frame.break_before || frame.time_us - previous_us > maximum_gap_us) {
                    context.move_to (x, y);
                    // A short segment makes the first isolated valid sample visible.
                    context.line_to (x + 0.5, y);
                } else {
                    if (fill) {
                        context.stroke ();
                        context.save ();
                        var color = get_style_context ().get_color ();
                        context.set_source_rgba (color.red, color.green, color.blue, 0.12);
                        context.move_to (previous_x, top + graph_height);
                        context.line_to (previous_x, previous_y);
                        context.line_to (x, y);
                        context.line_to (x, top + graph_height);
                        context.close_path ();
                        context.fill ();
                        context.restore ();
                        context.move_to (previous_x, previous_y);
                    }
                    context.line_to (x, y);
                }
                previous_x = x;
                previous_y = y;
                connected = true;
                previous_us = frame.time_us;
            }
            context.stroke ();
        }
    }
}
