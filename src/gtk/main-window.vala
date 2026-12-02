namespace Processes {
    /** Owns navigation and preferences for one GTK window; delegates process sampling. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/main-window.ui")]
    public sealed class MainWindow : Adw.ApplicationWindow {
        /** The stack owns the canonical ordered list of navigable pages. */
        [GtkChild]
        private unowned Gtk.Stack page_stack;

        /** Hosts the live process page and its independent sampling lifecycle. */
        [GtkChild]
        private unowned Gtk.Box process_host;

        /** Hosts the live performance dashboard. */
        [GtkChild]
        private unowned Gtk.Box performance_host;

        /** Hosts persistent current-user application history. */
        [GtkChild]
        private unowned Gtk.Box history_host;

        /** Hosts the flat advanced process browser. */
        [GtkChild]
        private unowned Gtk.Box details_host;

        /** Hosts system and user service management. */
        [GtkChild]
        private unowned Gtk.Box services_host;

        /** Hosts startup configuration and impact observations. */
        [GtkChild]
        private unowned Gtk.Box startup_host;

        /** Hosts user and session management. */
        [GtkChild]
        private unowned Gtk.Box users_host;

        /** Hosts the mounted file system overview. */
        [GtkChild]
        private unowned Gtk.Box file_systems_host;

        /** Hosts workload accounting and systemd resource management. */
        [GtkChild]
        private unowned Gtk.Box workloads_host;

        /** Hosts advanced system and network observations. */
        [GtkChild]
        private unowned Gtk.Box advanced_system_host;

        /** Controls opt-in background sampling. */
        [GtkChild]
        private unowned Adw.SwitchRow background_monitoring;

        /** Controls sustained-resource notifications. */
        [GtkChild]
        private unowned Adw.SwitchRow resource_notifications;

        /** Controls compositor-assisted compact window placement. */
        [GtkChild]
        private unowned Adw.SwitchRow compact_above;

        /** Preference control for appearance. */
        [GtkChild]
        private unowned Adw.ComboRow appearance;
        /** Preference control for default grouping. */
        [GtkChild]
        private unowned Adw.ComboRow process_grouping;
        /** Preference control for default filter. */
        [GtkChild]
        private unowned Adw.ComboRow process_filter;
        /** Preference control for performance refresh. */
        [GtkChild]
        private unowned Adw.ComboRow performance_refresh;
        /** Preference control for graph history. */
        [GtkChild]
        private unowned Adw.ComboRow performance_history;
        /** Preference control for graph style. */
        [GtkChild]
        private unowned Adw.ComboRow graph_style;
        /** Preference control for paired measurements. */
        [GtkChild]
        private unowned Adw.SwitchRow paired_graphs;
        /** Preference control for resource preview graphs. */
        [GtkChild]
        private unowned Adw.SwitchRow resource_previews;
        /** Opt-in private performance cache reuse. */
        [GtkChild]
        private unowned Adw.SwitchRow shared_performance;
        /** Opt-in read-only flat process cache reuse. */
        [GtkChild]
        private unowned Adw.SwitchRow shared_processes;
        /** Preference control for resource usage shading. */
        [GtkChild]
        private unowned Adw.SwitchRow resource_heatmaps;
        /** Preference control for decimal memory and storage units. */
        [GtkChild]
        private unowned Adw.SwitchRow decimal_units;
        /** Preference control for network rates in bits per second. */
        [GtkChild]
        private unowned Adw.SwitchRow network_bits;
        /** Preference control for automatically measure local file systems. */
        [GtkChild]
        private unowned Adw.SwitchRow automatic_mount_capacity;
        /** Preference control for process refresh (seconds). */
        [GtkChild]
        private unowned Adw.SpinRow process_refresh;
        /** Preference control for custom performance refresh (seconds). */
        [GtkChild]
        private unowned Adw.SpinRow custom_refresh;
        /** Preference control for cpu alert threshold (%). */
        [GtkChild]
        private unowned Adw.SpinRow cpu_alert_threshold;
        /** Preference control for full memory pressure alert threshold (%). */
        [GtkChild]
        private unowned Adw.SpinRow memory_alert_threshold;

        /** Chooses per-core CPU display rather than host-normalized percentages. */
        [GtkChild]
        private unowned Adw.SwitchRow per_core_cpu;
        /** Chooses confirmation for unprivileged resume actions. */
        [GtkChild]
        private unowned Adw.SwitchRow confirm_resume;

        /** Supported shortcut choices, preserving externally configured custom bindings. */
        [GtkChild]
        private unowned Adw.ComboRow shortcut_preset;
        /** Opens the explicitly confirmed custom accelerator recorder. */
        [GtkChild]
        private unowned Gtk.Button record_shortcut;
        /** External shortcut preference connection owned by the window. */
        private ulong shortcut_handler;
        /** Suppresses writes while reading external shortcut changes. */
        private bool updating_shortcut;

        /** Holds the advanced process browser for external lifetime navigation. */
        private ProcessPage details;

        /** Displays the persisted initial-page preference, not the current page. */
        [GtkChild]
        private unowned Gtk.DropDown default_page;

        /** Reflects the selected navigation page in the header bar. */
        [GtkChild]
        private unowned Adw.WindowTitle page_title;

        /** Settings are injected so integration tests can isolate persistence. */
        private Settings settings;

        /** Handler owned by the window and disconnected when the window is disposed. */
        private ulong settings_handler;

        /** Creates navigation and restores window preferences without sampling the host. */
        internal MainWindow (Gtk.Application application, Settings settings,
            DesktopMonitor? monitor = null) {
            Object (application: application);
            this.settings = settings;
            set_default_size (settings.get_int ("window-width"),
                settings.get_int ("window-height"));
            if (settings.get_boolean ("window-maximized")) {
                maximize ();
            }

            var coordinator = monitor != null ? monitor.coordinator : new SnapshotCoordinator (true);
            var processes = new ProcessPage (false, settings, monitor, coordinator);
            details = new ProcessPage (true, settings, monitor, coordinator);
            process_host.append (processes);
            details_host.append (details);
            WeakRef owner = WeakRef (this);
            processes.inspect_requested.connect ((identity) => {
                var window = owner.get () as MainWindow;
                if (window != null) {
                    window.inspect_process (identity);
                }
            });
            performance_host.append (new PerformancePage (settings, coordinator));
            history_host.append (new HistoryPage (settings));
            file_systems_host.append (new FileSystemsPage (settings));
            var workloads = new WorkloadPage ();
            workloads_host.append (workloads);
            advanced_system_host.append (new SystemObservationPage ());
            workloads.processes_requested.connect ((path) => {
                var window = owner.get () as MainWindow;
                if (window != null) {
                    processes.focus_workload (path);
                    window.navigate_to ("processes");
                }
            });
            var services = new ServicePage ();
            services_host.append (services);
            workloads.service_requested.connect ((unit, path, user) => {
                var window = owner.get () as MainWindow;
                if (window != null) {
                    window.navigate_to ("services");
                    services.focus_workload (unit, path, user);
                }
            });
            services.workload_requested.connect ((path, user) => {
                var window = owner.get () as MainWindow;
                if (window != null) {
                    workloads.focus_service (path, user);
                    window.navigate_to ("workloads");
                }
            });
            services.inspect_requested.connect ((identity) => {
                var window = owner.get () as MainWindow;
                if (window != null) {
                    window.inspect_process (identity);
                }
            });
            processes.service_requested.connect ((record) => {
                var window = owner.get () as MainWindow;
                if (window != null) {
                    window.navigate_to ("services");
                    services.focus_service (record);
                }
            });
            details.service_requested.connect ((record) => {
                var window = owner.get () as MainWindow;
                if (window != null) {
                    window.navigate_to ("services");
                    services.focus_service (record);
                }
            });
            startup_host.append (new StartupPage ());
            var users = new UserPage (settings, coordinator);
            users_host.append (users);
            users.inspect_requested.connect ((identity) => {
                var window = owner.get () as MainWindow;
                if (window != null) {
                    window.inspect_process (identity);
                }
            });
            initialize_preferences ();
            settings.bind ("per-core-cpu", per_core_cpu, "active",
                SettingsBindFlags.DEFAULT);
            settings.bind ("confirm-resume", confirm_resume, "active",
                SettingsBindFlags.DEFAULT);
            settings.bind ("appearance", appearance, "selected",
                SettingsBindFlags.DEFAULT);
            settings.bind ("process-grouping", process_grouping, "selected",
                SettingsBindFlags.DEFAULT);
            settings.bind ("process-filter", process_filter, "selected",
                SettingsBindFlags.DEFAULT);
            settings.bind ("performance-refresh", performance_refresh, "selected",
                SettingsBindFlags.DEFAULT);
            settings.bind ("performance-history", performance_history, "selected",
                SettingsBindFlags.DEFAULT);
            settings.bind ("graph-style", graph_style, "selected",
                SettingsBindFlags.DEFAULT);
            settings.bind ("paired-graphs", paired_graphs, "active",
                SettingsBindFlags.DEFAULT);
            settings.bind ("resource-previews", resource_previews, "active",
                SettingsBindFlags.DEFAULT);
            settings.bind ("shared-performance", shared_performance, "active",
                SettingsBindFlags.DEFAULT);
            settings.bind ("shared-processes", shared_processes, "active",
                SettingsBindFlags.DEFAULT);
            settings.bind ("resource-heatmaps", resource_heatmaps, "active",
                SettingsBindFlags.DEFAULT);
            settings.bind ("decimal-units", decimal_units, "active",
                SettingsBindFlags.DEFAULT);
            settings.bind ("network-bits", network_bits, "active",
                SettingsBindFlags.DEFAULT);
            settings.bind ("automatic-mount-capacity", automatic_mount_capacity, "active",
                SettingsBindFlags.DEFAULT);
            process_refresh.value = settings.get_uint ("process-refresh");
            process_refresh.notify["value"].connect (() => {
                settings.set_uint ("process-refresh", (uint) process_refresh.value);
            });
            custom_refresh.value = settings.get_uint ("custom-refresh");
            custom_refresh.notify["value"].connect (() => {
                settings.set_uint ("custom-refresh", (uint) custom_refresh.value);
            });
            cpu_alert_threshold.value = settings.get_uint ("cpu-alert-threshold");
            cpu_alert_threshold.notify["value"].connect (() => {
                settings.set_uint ("cpu-alert-threshold", (uint) cpu_alert_threshold.value);
            });
            memory_alert_threshold.value = settings.get_uint ("memory-alert-threshold");
            memory_alert_threshold.notify["value"].connect (() => {
                settings.set_uint ("memory-alert-threshold", (uint) memory_alert_threshold.value);
            });
            appearance.notify["selected"].connect (apply_appearance);
            apply_appearance ();
            synchronize_shortcut ();
            shortcut_preset.notify["selected"].connect (save_shortcut);
            record_shortcut.clicked.connect (capture_shortcut);
            WeakRef shortcut_owner = WeakRef (this);
            shortcut_handler = settings.changed["open-processes-shortcut"].connect (() => {
                var window = shortcut_owner.get () as MainWindow;
                if (window != null) {
                    window.synchronize_shortcut ();
                }
            });
            settings.bind ("background-monitoring", background_monitoring, "active",
                SettingsBindFlags.DEFAULT);
            settings.bind ("resource-notifications", resource_notifications, "active",
                SettingsBindFlags.DEFAULT);
            settings.bind ("background-monitoring", resource_notifications, "sensitive",
                SettingsBindFlags.GET | SettingsBindFlags.NO_SENSITIVITY);
            settings.bind ("compact-above", compact_above, "active",
                SettingsBindFlags.DEFAULT);
            page_stack.notify["visible-child-name"].connect (update_title);
            if (!navigate_to (settings.get_string ("default-page"))) {
                navigate_to ("processes");
            }
            update_title ();
        }

        /** Reflects the stored keybinding without discarding custom accelerator arrays. */
        private void synchronize_shortcut () {
            updating_shortcut = true;
            var shortcuts = settings.get_strv ("open-processes-shortcut");
            if (shortcuts.length == 0) {
                shortcut_preset.selected = 2;
            } else if (shortcuts.length == 1 && shortcuts[0] == "<Control><Shift>Escape") {
                shortcut_preset.selected = 0;
            } else if (shortcuts.length == 1 && shortcuts[0] == "<Super><Shift>Escape") {
                shortcut_preset.selected = 1;
            } else {
                shortcut_preset.selected = 3;
            }
            shortcut_preset.sensitive = settings.is_writable ("open-processes-shortcut");
            record_shortcut.sensitive = shortcut_preset.sensitive;
            updating_shortcut = false;
        }

        /** Writes a supported shortcut choice, or restores the real custom state. */
        private void save_shortcut () {
            if (updating_shortcut) {
                return;
            }
            string[] shortcuts = {};
            switch (shortcut_preset.selected) {
                case 0:
                    shortcuts += "<Control><Shift>Escape";
                    break;
                case 1:
                    shortcuts += "<Super><Shift>Escape";
                    break;
                case 2:
                    break;
                default:
                    synchronize_shortcut ();
                    return;
            }
            if (!settings.set_strv ("open-processes-shortcut", shortcuts)) {
                synchronize_shortcut ();
            }
        }

        /** Captures a modified accelerator locally and writes it only after confirmation. */
        private void capture_shortcut () {
            var dialog = new Adw.MessageDialog (this, "Record shortcut",
                "Press a key combination with Ctrl, Alt or Super. Escape cancels.");
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("apply", "Apply");
            dialog.set_response_enabled ("apply", false);
            dialog.set_close_response ("cancel");
            string accelerator = "";
            var controller = new Gtk.EventControllerKey ();
            controller.set_propagation_phase (Gtk.PropagationPhase.CAPTURE);
            controller.key_pressed.connect ((keyval, keycode, state) => {
                if (keyval == Gdk.Key.Escape && state == 0) {
                    dialog.response ("cancel");
                    return true;
                }
                var modifiers = state & Gtk.accelerator_get_default_mod_mask ();
                if ((modifiers & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK |
                    Gdk.ModifierType.SUPER_MASK)) != 0 && Gtk.accelerator_valid (keyval, modifiers)) {
                    accelerator = Gtk.accelerator_name (keyval, modifiers);
                    dialog.body = Gtk.accelerator_get_label (keyval, modifiers) +
                        " · Availability depends on the desktop shell.";
                    dialog.set_response_enabled ("apply", true);
                }
                return modifiers != 0;
            });
            ((Gtk.Widget) dialog).add_controller (controller);
            dialog.response.connect ((response) => {
                if (response == "apply" && accelerator != "") {
                    settings.set_strv ("open-processes-shortcut", { accelerator });
                }
            });
            dialog.present ();
        }

        /** Applies the selected libadwaita color scheme without overriding the theme CSS. */
        private void apply_appearance () {
            Adw.ColorScheme scheme = Adw.ColorScheme.DEFAULT;
            if (appearance.selected == 1) {
                scheme = Adw.ColorScheme.FORCE_LIGHT;
            } else if (appearance.selected == 2) {
                scheme = Adw.ColorScheme.FORCE_DARK;
            }
            Adw.StyleManager.get_default ().color_scheme = scheme;
        }

        /** Routes a verified process lifetime to the advanced browser. */
        public void inspect_process (ProcessIdentity identity) {
            details.focus_process (identity);
            navigate_to ("details");
        }

        /** Selects a known page; returns false and leaves navigation unchanged otherwise. */
        public bool navigate_to (string id) {
            if (page_stack.get_child_by_name (id) == null) {
                return false;
            }

            page_stack.set_visible_child_name (id);
            return true;
        }

        /** Returns the stable identifier of the displayed page. */
        public string get_current_page () {
            return page_stack.get_visible_child_name () ?? "processes";
        }

        /** Saves a valid initial page and refreshes the preference control. */
        public bool set_default_page (string id) {
            if (page_stack.get_child_by_name (id) == null) {
                return false;
            }

            return settings.set_string ("default-page", id);
        }

        /** Builds the preference choices from the real navigation pages. */
        private void initialize_preferences () {
            var names = new Gtk.StringList (null);
            var pages = page_stack.get_pages ();
            for (uint index = 0; index < pages.get_n_items (); index++) {
                var page = (Gtk.StackPage) pages.get_item (index);
                names.append (page.title ?? "");
            }

            default_page.model = names;
            default_page.sensitive = settings.is_writable ("default-page");
            synchronize_default_page ();
            default_page.notify["selected"].connect (save_default_page);
            settings_handler = settings.changed["default-page"].connect (
                synchronize_default_page);
        }

        /** Synchronizes the dropdown with the persisted page, including external changes. */
        private void synchronize_default_page () {
            var pages = page_stack.get_pages ();
            var id = settings.get_string ("default-page");
            for (uint index = 0; index < pages.get_n_items (); index++) {
                var page = (Gtk.StackPage) pages.get_item (index);
                if (page.name == id) {
                    default_page.selected = index;
                    return;
                }
            }
        }

        /** Writes the selected page when it differs from the stored preference. */
        private void save_default_page () {
            var pages = page_stack.get_pages ();
            uint index = default_page.selected;
            if (index >= pages.get_n_items ()) {
                return;
            }

            var page = (Gtk.StackPage) pages.get_item (index);
            string? id = page.name;
            if (id != null && id != settings.get_string ("default-page")) {
                if (!set_default_page (id)) {
                    synchronize_default_page ();
                }
            }
        }

        /** Updates the header using the visible stack page's title. */
        private void update_title () {
            unowned Gtk.Widget? child = page_stack.get_visible_child ();
            if (child != null) {
                var page = page_stack.get_page (child);
                page_title.title = page.title ?? "Processes";
            }
        }

        /** Releases the external settings subscription before the widget tree is disposed. */
        public override void dispose () {
            if (shortcut_handler != 0) {
                SignalHandler.disconnect (settings, shortcut_handler);
                shortcut_handler = 0;
            }
            if (settings_handler != 0) {
                SignalHandler.disconnect (settings, settings_handler);
                settings_handler = 0;
            }

            base.dispose ();
        }

        /** Persists normal geometry and maximized state before allowing the window to close. */
        public override bool close_request () {
            bool maximized = is_maximized ();
            settings.set_boolean ("window-maximized", maximized);
            if (!maximized) {
                int width;
                int height;
                get_default_size (out width, out height);
                settings.set_int ("window-width", width.clamp (640, 8192));
                settings.set_int ("window-height", height.clamp (480, 8192));
            }

            return false;
        }
    }
}
