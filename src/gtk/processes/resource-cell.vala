namespace Processes {
    /** Renders a numeric cell with theme-derived, intensity-based resource shading. */
    internal sealed class ResourceCell : Gtk.Box {
        /** Visible measurement text remains available to assistive technology. */
        private Gtk.Label label;
        /** The transparent drawing overlay paints a theme-derived intensity. */
        private Gtk.DrawingArea shading;
        /** Current normalized resource usage; negative means no meaningful scale. */
        private double fraction = -1;

        /** Creates a reusable cell without application-specific CSS or colors. */
        public ResourceCell () {
            Object ();
            label = new Gtk.Label (null);
            label.xalign = 1;
            label.ellipsize = Pango.EllipsizeMode.END;
            var overlay = new Gtk.Overlay ();
            overlay.hexpand = true;
            overlay.child = label;
            shading = new Gtk.DrawingArea ();
            shading.can_target = false;
            overlay.add_overlay (shading);
            append (overlay);
            WeakRef owner = WeakRef (this);
            shading.set_draw_func ((area, context, width, height) => {
                var cell = owner.get () as ResourceCell;
                if (cell != null) {
                    cell.draw_shading (context, width, height);
                }
            });
        }

        /** Updates recycled text and intensity, clearing unknown or disabled observations. */
        public void update_value (string text, double value, bool enabled, string scale) {
            label.label = text;
            fraction = enabled && value >= 0 ? value.clamp (0, 1) : -1;
            tooltip_text = text + (value < 0 ? " · Unavailable scale" : " · " + scale);
            shading.queue_draw ();
        }

        /** Uses the current theme accent if available, otherwise its foreground color. */
        private void draw_shading (Cairo.Context context, int width, int height) {
            if (fraction <= 0) {
                return;
            }
            var style = get_style_context ();
            Gdk.RGBA color;
            if (!style.lookup_color ("accent_bg_color", out color)) {
                color = style.get_color ();
            }
            context.set_source_rgba (color.red, color.green, color.blue, 0.24 * fraction);
            context.rectangle (0, 0, width, height);
            context.fill ();
        }
    }
}
