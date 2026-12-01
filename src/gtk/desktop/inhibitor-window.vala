namespace Processes {
    /** Displays a read-only point-in-time report of sleep and idle inhibitors. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/inhibitor-window.ui")]
    internal sealed class InhibitorWindow : Adw.Window {
        /** Selectable plain-text report, without interpreting provider markup. */
        [GtkChild]
        private unowned Gtk.TextView report_view;

        /** Initializes the report and ties the window to the originating application window. */
        public InhibitorWindow (Gtk.Window? parent, string report) {
            Object (transient_for: parent, modal: true, destroy_with_parent: true);
            report_view.buffer.text = report;
        }
    }
}
