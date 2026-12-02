namespace Processes {
    /** Owns single-instance activation, routing and opt-in desktop monitoring. */
    public sealed class Application : Adw.Application {
        /** Stable application, desktop and settings identifier. */
        public const string ID = "com.majoris.processes";
        /** Versioned child object on the application session bus. */
        private const string MONITOR_PATH = "/com/majoris/processes/Monitor";
        /** Preferences are available after application startup. */
        private Settings? settings;
        /** Shared sampler owned for the registered application lifetime. */
        private DesktopMonitor? monitor;
        /** Session bus registration identifier, zero when unavailable. */
        private uint monitor_registration;
        /** Whether background monitoring owns one GApplication hold. */
        private bool background_held;
        /** Settings signal identifier, disconnected during shutdown. */
        private ulong settings_handler;

        /** Registers command-line options for local validation and remote routing. */
        public Application () {
            Object (application_id: ID, flags: GLib.ApplicationFlags.HANDLES_COMMAND_LINE);
            add_main_option ("version", 0, OptionFlags.NONE, OptionArg.NONE,
                "Show the application version", null);
            add_main_option ("page", 0, OptionFlags.NONE, OptionArg.STRING,
                "Open a navigation page", "PAGE");
            add_main_option ("pid", 0, OptionFlags.NONE, OptionArg.STRING,
                "Inspect a running process in Details", "PID");
            add_main_option ("compact", 0, OptionFlags.NONE, OptionArg.NONE,
                "Open the compact performance monitor", null);
            add_main_option ("background", 0, OptionFlags.NONE, OptionArg.NONE,
                "Start monitoring only if enabled in Settings", null);
        }

        /** Handles version and validates routing locally before GTK registration. */
        public override int handle_local_options (VariantDict options) {
            if (options.contains ("version")) {
                stdout.printf ("Processes %s\n", VERSION);
                return 0;
            }
            string? failure = validate_options (options);
            if (failure != null) {
                stderr.printf ("Processes: %s\n", failure);
                return 2;
            }
            var source = SettingsSchemaSource.get_default ();
            if (source == null || source.lookup (ID, true) == null) {
                stderr.printf ("Processes: required GSettings schema is not installed.\n");
                return 1;
            }
            return -1;
        }

        /** Rejects ambiguous routes and invalid page or process identifiers. */
        private static string? validate_options (VariantDict options) {
            int routes = 0;
            foreach (var name in new string[] { "page", "pid", "compact", "background" }) {
                if (options.contains (name)) {
                    routes++;
                }
            }
            if (routes > 1) {
                return "Choose only one of --page, --pid, --compact and --background.";
            }
            var page = options.lookup_value ("page", new VariantType ("s"));
            if (page != null) {
                string[] pages = { "processes", "performance", "app-history", "startup-apps",
                    "users", "details", "services", "file-systems", "workloads",
                    "advanced-system", "settings" };
                if (!(page.get_string () in pages)) {
                    return "Unknown navigation page.";
                }
            }
            var pid = options.lookup_value ("pid", new VariantType ("s"));
            int number;
            if (pid != null && (!int.try_parse (pid.get_string (), out number) || number <= 0 ||
                number.to_string () != pid.get_string ())) {
                return "PID must be a positive decimal process identifier.";
            }
            return null;
        }

        /** Initializes actions, settings and the optional session-bus monitor export. */
        public override void startup () {
            base.startup ();
            settings = new Settings (ID);
            monitor = new DesktopMonitor (this, settings);
            add_route_action ("processes", "processes");
            add_route_action ("performance", "performance");
            add_route_action ("details", "details");
            var compact = new SimpleAction ("compact", null);
            compact.activate.connect (() => show_compact ());
            add_action (compact);
            var connection = get_dbus_connection ();
            if (connection != null) {
                try {
                    monitor_registration = connection.register_object<DesktopTelemetry> (
                        MONITOR_PATH, monitor);
                } catch (IOError error) {
                    warning ("Desktop monitor export unavailable: %s", error.message);
                }
            }
            settings_handler = settings.changed.connect ((key) => {
                if (key == "background-monitoring") {
                    synchronize_background ();
                } else if (key == "resource-notifications" &&
                    !settings.get_boolean ("resource-notifications")) {
                    monitor.clear_alerts ();
                }
            });
            synchronize_background ();
        }

        /** Routes desktop actions and notification activation to existing navigation pages. */
        private void add_route_action (string name, string page) {
            var action = new SimpleAction (name, null);
            action.activate.connect (() => {
                var window = get_main_window ();
                window.navigate_to (page);
                window.present ();
            });
            add_action (action);
        }

        /** Starts or releases background collection without opening a window. */
        private void synchronize_background () {
            bool enabled = settings.get_boolean ("background-monitoring");
            if (enabled && !background_held) {
                hold ();
                background_held = true;
            }
            monitor.set_background (enabled);
            if (!enabled && background_held) {
                background_held = false;
                release ();
            }
        }

        /** Processes both initial and forwarded CLI requests on the primary instance. */
        public override int command_line (ApplicationCommandLine command_line) {
            var options = command_line.get_options_dict ();
            string? failure = validate_options (options);
            if (failure != null) {
                command_line.printerr ("Processes: %s\n", failure);
                return 2;
            }
            if (options.contains ("background")) {
                return 0;
            }
            if (options.contains ("compact")) {
                show_compact ();
                return 0;
            }
            var pid = options.lookup_value ("pid", new VariantType ("s"));
            if (pid != null) {
                int number = int.parse (pid.get_string ());
                try {
                    string stat;
                    FileUtils.get_contents ("/proc/%d/stat".printf (number), out stat);
                    var sample = ProcfsReader.parse_stat (number, stat, 0);
                    if (sample == null) {
                        throw new IOError.INVALID_DATA ("Invalid process identity");
                    }
                    var window = get_main_window ();
                    window.inspect_process (sample.record.identity);
                    window.present ();
                    return 0;
                } catch (Error error) {
                    command_line.printerr ("Processes: cannot inspect PID %d: %s\n",
                        number, error.message);
                    return 1;
                }
            }
            var page = options.lookup_value ("page", new VariantType ("s"));
            if (page != null) {
                var window = get_main_window ();
                window.navigate_to (page.get_string ());
                window.present ();
            } else {
                activate ();
            }
            return 0;
        }

        /** Finds the main window even when a compact window is currently active. */
        private MainWindow get_main_window () {
            foreach (unowned Gtk.Window window in get_windows ()) {
                if (window is MainWindow) {
                    return (MainWindow) window;
                }
            }
            return new MainWindow (this, settings, monitor);
        }

        /** Presents the main window, preserving current navigation on repeated activation. */
        public override void activate () {
            get_main_window ().present ();
        }

        /** Opens or reuses the single independently closable compact window. */
        private void show_compact () {
            foreach (unowned Gtk.Window window in get_windows ()) {
                if (window is CompactWindow) {
                    window.present ();
                    return;
                }
            }
            new CompactWindow (this, monitor).present ();
        }

        /** Cancels background work and unregisters the read-only bus object. */
        public override void shutdown () {
            if (settings_handler != 0) {
                SignalHandler.disconnect (settings, settings_handler);
                settings_handler = 0;
            }
            monitor?.stop ();
            var connection = get_dbus_connection ();
            if (connection != null && monitor_registration != 0) {
                connection.unregister_object (monitor_registration);
                monitor_registration = 0;
            }
            base.shutdown ();
        }
    }
}
