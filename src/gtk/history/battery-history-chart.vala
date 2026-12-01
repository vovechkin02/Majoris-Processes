namespace Processes {
    /** A retained battery sample with independently optional charge and signed power. */
    internal sealed class BatteryPoint : Object {
        /** UTC epoch seconds. */
        public int64 time { get; private set; }
        /** Stable power-supply name. */
        public string name { get; private set; }
        /** Charge percentage, or negative when unavailable. */
        public double charge { get; private set; }
        /** Signed power in watts, with negative values indicating discharge. */
        public double power { get; private set; }
        /** True when the signed power observation is available. */
        public bool has_power { get; private set; }

        /** Stores one validated, noninterpolated observation. */
        public BatteryPoint (int64 time, string name, double charge, double power, bool has_power) {
            this.time = time;
            this.name = name;
            this.charge = charge;
            this.power = power;
            this.has_power = has_power;
        }
    }

    /** Renders retained battery charge and signed power with gaps and explicit axis units. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/battery-history-chart.ui")]
    internal sealed class BatteryHistoryChart : Gtk.Box {
        /** Device selector. */
        [GtkChild]
        private unowned Gtk.DropDown battery;
        /** Charge or power selector. */
        [GtkChild]
        private unowned Gtk.DropDown metric;
        /** Theme-colored chart surface. */
        [GtkChild]
        private unowned Gtk.DrawingArea plot;
        /** Accessible scale and observation summary. */
        [GtkChild]
        private unowned Gtk.Label summary;
        /** Bounded observations owned by the chart. */
        private GenericArray<BatteryPoint> points = new GenericArray<BatteryPoint> ();
        /** Stable list of observed batteries. */
        private Gtk.StringList names = new Gtk.StringList (null);
        /** Whether the database report was limited. */
        private bool truncated;

        /** Validates retained observations and connects the selection and drawing callbacks. */
        public BatteryHistoryChart (string text) {
            var lines = text.split ("\n");
            truncated = lines[0] == "battery-v1\t1";
            if (lines[0] == "battery-v1\t0" || truncated) {
                foreach (var line in lines) {
                    var fields = line.split ("\t");
                    int64 time = 0;
                    double charge;
                    double power;
                    if (fields.length != 4 || !int64.try_parse (fields[0], out time) ||
                        time < 0 || time > 253402214399L || points.length >= 2048) {
                        continue;
                    }
                    var name = Uri.unescape_string (fields[1]);
                    if (name == null || name == "" || !name.validate ()) {
                        continue;
                    }
                    if (!double.try_parse (fields[2], out charge) ||
                        !(charge >= 0 && charge <= 100)) {
                        charge = -1;
                    }
                    bool has_power = double.try_parse (fields[3], out power) &&
                        power >= -1000000 && power <= 1000000;
                    bool found = false;
                    for (uint index = 0; index < names.get_n_items (); index++) {
                        found = found || names.get_string (index) == name;
                    }
                    if (!found) {
                        names.append (name);
                    }
                    points.add (new BatteryPoint (time, name, charge, power, has_power));
                }
            }
            battery.model = names;
            battery.selected = 0;
            battery.notify["selected"].connect (refresh);
            metric.notify["selected"].connect (refresh);
            WeakRef owner = WeakRef (this);
            plot.set_draw_func ((area, context, width, height) => {
                var chart = owner.get () as BatteryHistoryChart;
                if (chart != null) {
                    chart.draw_series (context, width, height);
                }
            });
            refresh ();
        }

        /** Reports the selected device and observed time bounds without interpolation. */
        private void refresh () {
            var name = names.get_string (battery.selected);
            int64 first = int64.MAX;
            int64 last = 0;
            uint count = 0;
            double maximum = 1;
            foreach (var point in points) {
                if (point.name == name) {
                    first = int64.min (first, point.time);
                    last = int64.max (last, point.time);
                    count++;
                    if (point.has_power) {
                        maximum = double.max (maximum, point.power < 0 ? -point.power :
                            point.power);
                    }
                }
            }
            if (count == 0) {
                summary.label = "No retained battery observations.";
            } else {
                var start = new DateTime.from_unix_local (first);
                var end = new DateTime.from_unix_local (last);
                summary.label = "%u observations · %s – %s · %s%s".printf (count,
                    start.format ("%Y-%m-%d %H:%M"), end.format ("%Y-%m-%d %H:%M"),
                    metric.selected == 0 ? "0–100%" :
                        "Scale ±%.1f W; charging + / discharging −".printf (maximum),
                    truncated ? " · Limited report" : "");
            }
            plot.queue_draw ();
        }

        /** Draws timestamp-spaced observations; missing or separated buckets break the line. */
        private void draw_series (Cairo.Context context, int width, int height) {
            var name = names.get_string (battery.selected);
            bool charge = metric.selected == 0;
            int64 first = int64.MAX;
            int64 last = 0;
            double maximum = charge ? 100 : 1;
            foreach (var point in points) {
                if (point.name == name) {
                    first = int64.min (first, point.time);
                    last = int64.max (last, point.time);
                    if (!charge && point.has_power) {
                        maximum = double.max (maximum, point.power < 0 ? -point.power : point.power);
                    }
                }
            }
            if (last < first || width < 2 || height < 2) {
                return;
            }
            var color = plot.get_style_context ().get_color ();
            context.set_source_rgba (color.red, color.green, color.blue, 0.2);
            context.set_line_width (1);
            for (int index = 0; index <= 4; index++) {
                double y = 1 + (height - 2) * index / 4.0;
                context.move_to (1, y);
                context.line_to (width - 1, y);
            }
            context.stroke ();
            context.set_source_rgba (color.red, color.green, color.blue, 0.9);
            context.set_line_width (2);
            int64 previous = 0;
            bool connected = false;
            foreach (var point in points) {
                if (point.name != name) {
                    continue;
                }
                if ((charge && point.charge < 0) || (!charge && !point.has_power)) {
                    connected = false;
                    continue;
                }
                double x = 1 + (width - 2) * (point.time - first) /
                    (double) int64.max (1, last - first);
                double fraction = charge ? point.charge / maximum :
                    (point.power / maximum + 1) / 2;
                double y = 1 + (height - 2) * (1 - fraction);
                if (!connected || point.time / 300 - previous / 300 > 1) {
                    context.move_to (x, y);
                    context.line_to (x + 0.5, y);
                } else {
                    context.line_to (x, y);
                }
                previous = point.time;
                connected = true;
            }
            context.stroke ();
        }
    }
}
