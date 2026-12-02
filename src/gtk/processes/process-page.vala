namespace Processes {
    /** Presents the live process browser and owns its bounded sampling lifecycle. */
    [GtkTemplate (ui = "/com/majoris/processes/ui/process-page.ui")]
    internal sealed class ProcessPage : Gtk.Box {
        /** Preferences shared with the containing window. */
        private Settings settings;
        /** External preference subscription, disconnected on disposal. */
        private ulong preference_handler;
        /** Requests navigation to the Details view for this exact process lifetime. */
        public signal void inspect_requested (ProcessIdentity identity);
        /** Requests navigation to a verified systemd service. */
        public signal void service_requested (ServiceRecord record);
        /** True for the advanced flat browser. */
        private bool advanced;
        /** Lifetime to select when the next scan becomes available. */
        private ProcessIdentity? pending_focus;
        /** Text filter applied to the current snapshot. */
        [GtkChild]
        private unowned Gtk.SearchEntry search;
        /** Selects application groups, parent-child tree or flat list. */
        [GtkChild]
        private unowned Gtk.DropDown grouping;
        /** Selects all, own, active or selected processes. */
        [GtkChild]
        private unowned Gtk.DropDown filter;
        /** Selects the sibling sort key. */
        [GtkChild]
        private unowned Gtk.DropDown sort_column;
        /** Reverses the chosen sort direction. */
        [GtkChild]
        private unowned Gtk.ToggleButton descending;
        /** Hosts optional columns. */
        [GtkChild]
        private unowned Gtk.MenuButton columns_button;
        /** Hosts the process action menu. */
        [GtkChild]
        private unowned Gtk.MenuButton actions_button;
        /** Virtualized process tree view. */
        [GtkChild]
        private unowned Gtk.ColumnView process_view;
        /** Reports data state, counts and partial operation results. */
        [GtkChild]
        private unowned Gtk.Label summary;
        /** GTK presentation, owned by this page. */
        private ProcessTable table;
        /** Optional application-owned desktop sampler, acquired only while mapped. */
        private DesktopMonitor? monitor;
        /** Signal connection paired with the visible sampler lease. */
        private ulong monitor_handler;
        /** Application-owned shared process observation coordinator. */
        private SnapshotCoordinator coordinator;
        /** Kernel operations and authorization adapter. */
        private ProcessActions actions = new ProcessActions ();
        /** Last successfully published sample. Accessed only on the GTK context. */
        private ProcessSnapshot? snapshot;
        /** Explicit live mode lasts until the user resumes sharing or leaves the page. */
        private bool live_mode;
        /** Bypasses the coordinator's short live reuse window after an explicit refresh. */
        private bool force_next_live;
        /** Blocks target actions until an explicitly requested fresh live scan completes. */
        private bool live_refresh_pending;
        /** Active scan cancellation, if present. */
        private Cancellable? scan_request;
        /** Sampling timer, removed whenever the page is unmapped. */
        private uint timer_id;
        /** Earliest automatic refresh after load-sensitive backoff; explicit requests bypass it. */
        private int64 next_automatic_us;
        /** Generation invalidated on unmap. */
        private uint generation;
        /** Prevents concurrent process action batches. */
        private bool action_busy;
        /** Distinguishes an action status from a periodic scan status. */
        private string action_status = "";

        /** Connects the template and constructs the reusable table and action group. */
        public ProcessPage (bool advanced = false, Settings? settings = null,
            DesktopMonitor? monitor = null, SnapshotCoordinator? coordinator = null) {
            Object ();
            this.monitor = monitor;
            this.coordinator = coordinator ?? new SnapshotCoordinator (true);
            this.settings = settings ?? new Settings ("com.majoris.processes");
            this.advanced = advanced;
            table = new ProcessTable (process_view, columns_button, advanced, this.settings);
            sort_column.model = new Gtk.StringList (ProcessViewModel.sort_names (advanced));
            if (advanced) {
                grouping.selected = ProcessViewModel.FLAT;
                grouping.visible = false;
                sort_column.selected = 4;
            }
            process_view.activate.connect ((position) => {
                var sample = table.sample_at (position);
                if (sample != null) {
                    present_properties (sample);
                }
            });
            search.search_changed.connect (rebuild);
            grouping.notify["selected"].connect (rebuild);
            filter.notify["selected"].connect (rebuild);
            sort_column.notify["selected"].connect (rebuild);
            descending.toggled.connect (rebuild);
            if (!advanced) {
                grouping.selected = this.settings.get_uint ("process-grouping");
            }
            filter.selected = this.settings.get_uint ("process-filter");
            WeakRef owner = WeakRef (this);
            preference_handler = this.settings.changed.connect ((key) => {
                var page = owner.get () as ProcessPage;
                if (page != null) {
                    page.preference_changed (key);
                }
            });
            initialize_actions ();
        }

        /** Applies the preferences that affect the current process view. */
        private void preference_changed (string key) {
            switch (key) {
                case "shared-processes":
                    live_mode = !settings.get_boolean ("shared-processes");
                    live_refresh_pending = false;
                    force_next_live = false;
                    scan_request?.cancel ();
                    refresh ();
                    break;
                case "process-refresh":
                    schedule_timer ();
                    break;
                case "process-grouping":
                    if (!advanced) {
                        grouping.selected = settings.get_uint (key);
                    }
                    break;
                case "process-filter":
                    filter.selected = settings.get_uint (key);
                    break;
                case "per-core-cpu":
                case "resource-heatmaps":
                case "decimal-units":
                case "network-bits":
                    rebuild ();
                    break;
            }
        }

        /** Selects a requested lifetime on the next fresh Details scan. */
        public void focus_process (ProcessIdentity identity) {
            pending_focus = null;
            filter.selected = 0;
            search.text = "";
            pending_focus = identity;
            refresh_live ();
        }

        /** Filters to an observed cgroup subtree without interpreting PIDs as action targets. */
        public void focus_workload (string path) {
            pending_focus = null;
            filter.selected = 0;
            grouping.selected = ProcessViewModel.CGROUPS;
            search.text = "cgroup:" + path;
            refresh ();
        }

        /** Starts sampling only while the actual Processes page is visible. */
        public override void map () {
            base.map ();
            generation++;
            if (monitor != null) {
                monitor_handler = monitor.changed.connect (() => {
                    table.update_host_summary (monitor.latest);
                });
                monitor.acquire ();
                table.update_host_summary (monitor.latest);
            }
            refresh ();
            schedule_timer ();
        }

        /** Replaces the sampling timer without starting another active worker. */
        private void schedule_timer () {
            next_automatic_us = 0;
            if (timer_id != 0) {
                Source.remove (timer_id);
                timer_id = 0;
            }
            if (get_mapped ()) {
                timer_id = Timeout.add_seconds (settings.get_uint ("process-refresh"), () => {
                    if (snapshot != null && snapshot.shared &&
                        get_monotonic_time () - snapshot.time_us > 45000000) {
                        summary.label = "Cached process observation is stale; waiting for a fresh scan. " +
                            "Actions require live observations.";
                    }
                    if (get_monotonic_time () >= next_automatic_us) {
                        refresh ();
                    }
                    return Source.CONTINUE;
                });
            }
        }

        /** Stops periodic work and invalidates in-flight scans before hiding the page. */
        public override void unmap () {
            generation++;
            live_mode = false;
            force_next_live = false;
            live_refresh_pending = false;
            if (timer_id != 0) {
                Source.remove (timer_id);
                timer_id = 0;
            }
            scan_request?.cancel ();
            if (monitor != null && monitor_handler != 0) {
                SignalHandler.disconnect (monitor, monitor_handler);
                monitor_handler = 0;
                monitor.release ();
            }
            table.save_layout ();
            base.unmap ();
        }

        /** Disconnects external preference notifications on widget destruction. */
        public override void dispose () {
            if (preference_handler != 0) {
                SignalHandler.disconnect (settings, preference_handler);
                preference_handler = 0;
            }
            base.dispose ();
        }

        /** Switches to live observations without automatically replaying a cached action. */
        private void refresh_live () {
            if (live_refresh_pending && scan_request != null) {
                return;
            }
            live_mode = true;
            live_refresh_pending = true;
            force_next_live = true;
            scan_request?.cancel ();
            summary.label = "Collecting live process details; select targets again after refresh…";
            refresh ();
        }

        /** Runs a procfs scan off the main context and publishes its result through an idle. */
        private void refresh () {
            if (!get_mapped () || scan_request != null) {
                return;
            }
            var request = new Cancellable ();
            scan_request = request;
            uint requested_generation = generation;
            int64 started_us = get_monotonic_time ();
            int64 baseline_max_us = 2 * (int64) settings.get_uint ("process-refresh") * 1000000 +
                30000000;
            bool reuse = settings.get_boolean ("shared-processes") && !live_mode && pending_focus == null;
            bool force_live = force_next_live;
            force_next_live = false;
            new Thread<void*> ("process-sampler", () => {
                ProcessSnapshot? result = null;
                string failure = "";
                try {
                    if (reuse) {
                        result = SharedProcesses.read (request);
                    }
                    if (result == null) {
                        result = coordinator.collect_processes (request, baseline_max_us, force_live);
                    }
                } catch (Error error) {
                    failure = error.message;
                }
                Idle.add (() => {
                    scan_request = null;
                    if (request.is_cancelled () && get_mapped ()) {
                        refresh ();
                        return Source.REMOVE;
                    }
                    if (requested_generation == generation && !request.is_cancelled () &&
                        get_mapped ()) {
                        int64 elapsed_us = get_monotonic_time () - started_us;
                        next_automatic_us = get_monotonic_time () +
                            int64.min (30000000, 2 * elapsed_us);
                        if (result != null && result.shared &&
                            (live_mode || pending_focus != null ||
                             !settings.get_boolean ("shared-processes"))) {
                            refresh ();
                            return Source.REMOVE;
                        }
                        live_refresh_pending = false;
                        if (result != null) {
                            if (result.shared && snapshot != null && snapshot.shared &&
                                snapshot.time_us == result.time_us) {
                                update_summary (snapshot);
                            } else {
                                snapshot = result;
                                rebuild ();
                            }
                        } else {
                            snapshot = null;
                            actions_button.sensitive = true;
                            summary.label = "Process scan failed: " + failure;
                            var empty = new ProcessSnapshot (get_monotonic_time ());
                            table.replace (new ListStore (typeof (ProcessRow)),
                                new HashTable<string, bool> (str_hash, str_equal), empty);
                        }
                    }
                    return Source.REMOVE;
                });
                return null;
            });
        }

        /** Rebuilds from the latest scan, preserving selected lifetimes and expansion. */
        private void rebuild () {
            var current = snapshot;
            if (current == null) {
                return;
            }
            var keys = table.selected_keys ();
            string focus_status = "";
            if (pending_focus != null && get_mapped ()) {
                var target = current.samples.lookup (pending_focus.pid);
                keys.remove_all ();
                if (target != null && target.record.identity.matches (pending_focus)) {
                    keys.insert (target.key (), true);
                } else {
                    focus_status = " · Requested process no longer available";
                }
                pending_focus = null;
            }
            var model = new ProcessViewModel (current, search.text, filter.selected,
                ProcessViewModel.sort_key (sort_column.selected, advanced), descending.active, keys);
            table.replace (model.build (grouping.selected), keys, current,
                grouping.selected == ProcessViewModel.FLAT);
            actions_button.sensitive = true;
            update_summary (current, focus_status);
        }

        /** Updates freshness without reconciling an unchanged immutable inventory. */
        private void update_summary (ProcessSnapshot current, string focus_status = "") {
            summary.label = "%u of %u observed PIDs validated · — unavailable · ≥ partial total".printf (
                current.samples.size (), current.candidates) +
                (current.shared ? " · Cached read-only (%.0fs old%s; %u source rows; no live window/arguments)".printf (
                    (get_monotonic_time () - current.time_us) / 1000000.0,
                    get_monotonic_time () - current.time_us > 45000000 ? ", stale" : "",
                    current.shared_rows) : "") +
                (current.shared_incomplete ? " · Incomplete inventory; group totals are partial" : "") +
                (current.graphics_limited ? " · Graphics descriptor budget reached" : "") + focus_status +
                (action_status == "" ? "" : " · " + action_status);
        }

        /** Creates explicit actions; the menu never accepts executable text as an operation. */
        private void initialize_actions () {
            var group = new SimpleActionGroup ();
            var menu = new Menu ();
            add_action (group, menu, "end", "End task");
            add_action (group, menu, "force", "Force stop");
            add_action (group, menu, "tree", "End process tree");
            add_action (group, menu, "suspend", "Suspend");
            add_action (group, menu, "resume", "Resume");
            add_action (group, menu, "priority", "Change priority…");
            add_action (group, menu, "affinity", "Set CPU affinity…");
            add_action (group, menu, "io-priority", "Set I/O priority…");
            add_action (group, menu, "scheduler", "Set scheduling policy…");
            add_action (group, menu, "efficient", "Enable Efficiency Mode…");
            add_action (group, menu, "normal", "Disable Efficiency Mode…");
            add_action (group, menu, "activate-window", "Switch to application");
            add_action (group, menu, "restart-window", "Restart application…");
            add_action (group, menu, "inhibitors", "Sleep inhibitors…");
            add_action (group, menu, "location", "Open executable location");
            add_action (group, menu, "info", "Properties…");
            add_action (group, menu, "service", "Go to associated service");
            add_action (group, menu, "diagnostics", "Process diagnostics…");
            add_action (group, menu, "system-diagnostics", "System diagnostics / open files…");
            if (!advanced) {
                add_action (group, menu, "details", "Go to Details");
            }
            add_action (group, menu, "run", "Run new task…");
            add_action (group, menu, "refresh", "Refresh live for actions");
            add_action (group, menu, "resume-shared", "Resume shared observations");
            insert_action_group ("process", group);
            actions_button.menu_model = menu;
        }

        /** Registers an action with a weak owner to avoid an action-group reference cycle. */
        private void add_action (SimpleActionGroup group, Menu menu, string id, string label) {
            var action = new SimpleAction (id, null);
            WeakRef owner = WeakRef (this);
            action.activate.connect ((parameter) => {
                var page = owner.get () as ProcessPage;
                if (page != null) {
                    page.on_action (id);
                }
            });
            group.add_action (action);
            menu.append (label, "process." + id);
        }

        /** Dispatches only internal action identifiers from the page's fixed action menu. */
        private void on_action (string id) {
            if ((snapshot == null || snapshot.shared || live_refresh_pending) && id != "refresh" && id != "resume-shared" &&
                id != "run" && id != "system-diagnostics" && id != "inhibitors") {
                refresh_live ();
                notify_user ("Cached observations cannot authorize actions. A live refresh was requested; " +
                    "review the refreshed selection and repeat the operation.");
                return;
            }
            switch (id) {
                case "end":
                    confirm_signal ("End selected tasks", ProcessActions.TERMINATE, false);
                    break;
                case "force":
                    confirm_signal ("Force stop selected tasks", ProcessActions.FORCE_STOP, false);
                    break;
                case "tree":
                    confirm_signal ("End selected process trees", ProcessActions.TERMINATE, true);
                    break;
                case "suspend":
                    confirm_signal ("Suspend selected tasks", ProcessActions.SUSPEND, false);
                    break;
                case "resume":
                    confirm_signal ("Resume selected tasks", ProcessActions.RESUME, false);
                    break;
                case "priority":
                    edit_scheduler (0);
                    break;
                case "affinity":
                    edit_scheduler (1);
                    break;
                case "scheduler":
                    edit_scheduler (5);
                    break;
                case "io-priority":
                    edit_scheduler (4);
                    break;
                case "efficient":
                    edit_scheduler (2);
                    break;
                case "normal":
                    edit_scheduler (3);
                    break;
                case "activate-window":
                    window_action (false);
                    break;
                case "restart-window":
                    window_action (true);
                    break;
                case "inhibitors":
                    show_inhibitors.begin ();
                    break;
                case "location":
                    open_location ();
                    break;
                case "service":
                    go_to_service ();
                    break;
                case "info":
                    show_information ();
                    break;
                case "diagnostics":
                    var sample = require_single ();
                    if (sample != null) {
                        new DiagnosticsWindow (get_root () as Gtk.Window,
                            sample.record.identity).present ();
                    }
                    break;
                case "system-diagnostics":
                    new DiagnosticsWindow (get_root () as Gtk.Window).present ();
                    break;
                case "details":
                    go_to_details ();
                    break;
                case "run":
                    run_task ();
                    break;
                case "refresh":
                    refresh_live ();
                    break;
                case "resume-shared":
                    live_mode = false;
                    force_next_live = false;
                    live_refresh_pending = false;
                    scan_request?.cancel ();
                    refresh ();
                    break;
            }
        }

        /** Shows a confirmation with frozen lifetime targets and an explicit authorization choice. */
        private void confirm_signal (string title, int operation, bool descendants) {
            var current = snapshot;
            if (current == null || current.shared || live_refresh_pending || action_busy) {
                return;
            }
            var targets = actions.targets (current, table.selected_keys (), descendants);
            if (targets.length == 0) {
                notify_user ("Select a process or application group first.");
                return;
            }
            if (operation == ProcessActions.RESUME && !settings.get_boolean ("confirm-resume")) {
                apply_signals.begin (targets, operation, false);
                return;
            }
            var message = "%d observed process(es) will receive this operation. ".printf (
                targets.length) + "Unsaved work may be lost or system functionality interrupted.";
            if (descendants) {
                message += " Only descendants visible in this snapshot are included.";
            }
            var preview = new StringBuilder (message);
            for (int index = 0; index < int.min (targets.length, 8); index++) {
                var target = targets[index];
                var sample = current.samples.lookup (target.pid);
                if (sample != null) {
                    preview.append_printf ("\n%s (PID %d)", sample.record.name, target.pid);
                }
            }
            if (targets.length > 8) {
                preview.append_printf ("\n…and %d more", targets.length - 8);
            }
            message = preview.str;
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, title, message);
            var authorize = new Gtk.CheckButton.with_label (
                "Request administrator authorization if permission is denied");
            dialog.extra_child = authorize;
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("apply", "Continue");
            dialog.set_response_appearance ("apply", Adw.ResponseAppearance.DESTRUCTIVE);
            dialog.default_response = "cancel";
            dialog.close_response = "cancel";
            dialog.response.connect ((response) => {
                if (response == "apply" && !action_busy) {
                    apply_signals.begin (targets, operation, authorize.active);
                }
            });
            dialog.present ();
        }

        /** Executes a confirmed batch sequentially and reports every failed target. */
        private async void apply_signals (ProcessIdentity[] targets, int operation, bool authorize) {
            action_busy = true;
            uint succeeded = 0;
            uint failed = 0;
            var errors = new StringBuilder ();
            foreach (var target in targets) {
                if (!get_mapped ()) {
                    break;
                }
                var error = yield actions.signal_target (target, operation, authorize);
                if (error == null) {
                    succeeded++;
                } else {
                    failed++;
                    if (failed <= 10) {
                        errors.append_printf ("PID %d: %s\n", target.pid, error);
                    }
                }
            }
            action_busy = false;
            uint skipped = (uint) targets.length - succeeded - failed;
            action_status = "%u succeeded, %u failed, %u skipped".printf (
                succeeded, failed, skipped);
            rebuild ();
            if (failed > 0 && get_mapped ()) {
                notify_user (action_status + "\n" + errors.str);
            }
            refresh ();
        }

        /** Returns one selected lifetime or explains why the action cannot be performed. */
        private ProcessSample? require_single () {
            var current = snapshot;
            if (current == null || current.shared || live_refresh_pending || action_busy) {
                return null;
            }
            var sample = table.single_sample (current);
            if (sample == null) {
                notify_user ("Select exactly one process for this action.");
            }
            return sample;
        }

        /** Prompts for a validated numeric scheduling operation on observed threads. */
        private void edit_scheduler (int operation) {
            var sample = require_single ();
            if (sample == null) {
                return;
            }
            var identity = sample.record.identity;
            var titles = new string[] { "Change priority", "Set CPU affinity",
                "Enable Efficiency Mode", "Disable Efficiency Mode", "Set I/O priority", "Set scheduling policy" };
            var message = "PID %d · %s\nApplies to observed threads, not future threads. ".printf (
                identity.pid, sample.record.name) +
                "Linux numeric-PID scheduling APIs cannot guarantee atomic lifetime validation. " +
                "Changes are not atomic; failure may leave earlier threads modified. No escalation.";
            if (operation == 5) {
                message += "\nObserved leader policy: " + sample.scheduling_policy_text () +
                    ". Restore normal also affects observed ordinary threads; requires matching credentials.";
            }
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, titles[operation],
                message);
            var entry = new Gtk.Entry ();
            var policies = new Gtk.DropDown.from_strings ({ "Normal", "Batch", "Idle",
                "Restore normal (including real-time threads)" });
            if (operation == 5) {
                dialog.extra_child = policies;
            }
            if (operation < 2) {
                entry.text = operation == 0 ? sample.nice_value.to_string () : sample.affinity;
                entry.placeholder_text = operation == 0 ? "Nice value (-20 to 19)" :
                    "CPU list (e.g. 0,2-4)";
                dialog.extra_child = entry;
            }
            if (operation == 4) {
                entry.placeholder_text = "default, idle, or best-effort level 0–7";
                entry.text = "4";
                dialog.extra_child = entry;
            }
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("apply", "Apply");
            dialog.default_response = "cancel";
            dialog.close_response = "cancel";
            dialog.response.connect ((response) => {
                if (response != "apply") {
                    return;
                }
                if (action_busy) {
                    return;
                }
                int value = 0;
                var text = entry.text.strip ();
                if (operation == 0 && (!int.try_parse (text, out value) ||
                    value < -20 || value > 19)) {
                    notify_user ("Enter a nice value from -20 to 19.");
                    return;
                }
                int io_class = 0;
                if (operation == 4) {
                    if (text == "idle") {
                        io_class = 3;
                    } else if (text != "default") {
                        io_class = 2;
                        if (!int.try_parse (text, out value) || value < 0 || value > 7) {
                            notify_user ("Enter default, idle, or a level from 0 to 7.");
                            return;
                        }
                    }
                }
                int[] policy_values = { 0, 3, 5, 0 };
                if (operation == 5 && policies.selected >= policy_values.length) {
                    return;
                }
                int policy = operation == 5 ? policy_values[policies.selected] : 0;
                bool restore = operation == 5 && policies.selected == 3;
                action_busy = true;
                new Thread<void*> ("thread-scheduling", () => {
                    int result;
                    if (operation == 0) {
                        result = Native.set_nice (identity.pid, identity.start_time_ticks, value);
                    } else if (operation == 1) {
                        result = Native.set_affinity (identity.pid, identity.start_time_ticks, text);
                    } else if (operation == 5) {
                        result = restore ? Native.set_realtime (identity.pid, identity.start_time_ticks, 0, 0) :
                            Native.set_scheduler (identity.pid, identity.start_time_ticks, policy);
                    } else if (operation == 4) {
                        result = Native.set_io_priority (identity.pid,
                            identity.start_time_ticks, io_class, value);
                    } else {
                        result = Native.set_efficiency (identity.pid, identity.start_time_ticks,
                            operation == 2 ? 1 : 0);
                    }
                    Idle.add (() => {
                        action_busy = false;
                        action_status = result == 0 ? "Observed thread scheduling updated" :
                            "Not fully applied; earlier threads may have changed: " + strerror (result);
                        if (result != 0 && get_mapped ()) {
                            notify_user (action_status);
                        }
                        refresh ();
                        return Source.REMOVE;
                    });
                    return null;
                });
            });
            dialog.present ();
        }

        /** Selects one observed window lifetime, including an application group with one window-owning process. */
        private ProcessSample? window_target () {
            var current = snapshot;
            if (current == null || current.shared || live_refresh_pending || action_busy) {
                return null;
            }
            ProcessSample? target = null;
            var keys = table.selected_keys ();
            foreach (var candidate in current.samples.get_values ()) {
                if (!keys.contains (candidate.key ()) || !candidate.has_window ||
                    candidate.record.uid != Native.current_uid ()) {
                    continue;
                }
                if (target != null) {
                    return null;
                }
                target = candidate;
            }
            return target;
        }

        /** Activates or confirms a cooperative restart of one selected window owner. */
        private void window_action (bool restart) {
            var sample = window_target ();
            if (sample == null) {
                notify_user ("Select one current-user window owner. Enable the optional shell " +
                    "integration if window observations are unavailable.");
                return;
            }
            var identity = sample.record.identity;
            if (!restart) {
                perform_window_action.begin (identity, false);
                return;
            }
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, "Restart application?",
                "Request normal close for " + sample.record.name + " (PID " +
                identity.pid.to_string () + "). Unsaved work may be affected. All application " +
                "windows must be responsive, closable Wayland windows owned by this process. If it does not exit, " +
                "it will not be force-stopped or relaunched.");
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("restart", "Restart");
            dialog.set_response_appearance ("restart", Adw.ResponseAppearance.DESTRUCTIVE);
            dialog.default_response = "cancel";
            dialog.close_response = "cancel";
            dialog.response.connect ((response) => {
                if (response == "restart" && !action_busy) {
                    perform_window_action.begin (identity, true);
                }
            });
            dialog.present ();
        }

        /** Reports compositor results and never falls back to killing or replaying arguments. */
        private async void perform_window_action (ProcessIdentity identity, bool restart) {
            action_busy = true;
            try {
                action_status = yield WindowClient.perform (identity, restart);
            } catch (Error error) {
                action_status = "Window action unavailable: " + error.message;
            }
            action_busy = false;
            if (get_mapped ()) {
                rebuild ();
                refresh ();
            }
        }

        /** Reads current inhibitor records on demand, without attempting to remove them. */
        private async void show_inhibitors () {
            if (action_busy) {
                return;
            }
            action_busy = true;
            var report = yield SleepInhibitors.read ();
            action_busy = false;
            if (get_mapped ()) {
                new InhibitorWindow (get_root () as Gtk.Window, report).present ();
            }
        }

        /** Opens the executable's parent directory through the desktop file manager. */
        private void open_location () {
            var sample = require_single ();
            if (sample == null) {
                return;
            }
            if (sample.executable == "" || !Path.is_absolute (sample.executable)) {
                notify_user ("The executable location is unavailable.");
                return;
            }
            DesktopLauncher.reveal_file.begin (get_root () as Gtk.Window, sample.executable);
        }

        /** Resolves the user manager first for own processes, then the system manager. */
        private void go_to_service () {
            var sample = require_single ();
            if (sample == null) {
                return;
            }
            var identity = sample.record.identity;
            bool own = sample.record.uid == Native.current_uid ();
            action_busy = true;
            new Thread<void*> ("process-service", () => {
                ServiceRecord? record = null;
                string failure = "No associated service could be verified.";
                foreach (var user_scope in new bool[] { true, false }) {
                    if (user_scope && !own) {
                        continue;
                    }
                    try {
                        var request = new Cancellable ();
                        record = new SystemdClient (user_scope, request)
                            .service_for_process (identity, request);
                        break;
                    } catch (Error error) {
                        failure = error.message;
                    }
                }
                Idle.add (() => {
                    action_busy = false;
                    if (get_mapped ()) {
                        if (record != null) {
                            service_requested (record);
                        } else {
                            notify_user (failure);
                        }
                    }
                    return Source.REMOVE;
                });
                return null;
            });
        }

        /** Requests the advanced browser for a single selected process lifetime. */
        private void go_to_details () {
            var sample = require_single ();
            if (sample != null) {
                inspect_requested (sample.record.identity);
            }
        }

        /** Opens properties for exactly one selected process lifetime. */
        private void show_information () {
            var sample = require_single ();
            if (sample != null) {
                present_properties (sample);
            }
        }

        /** Opens a transient inspector; sensitive sections are loaded only on demand. */
        private void present_properties (ProcessSample sample) {
            if (snapshot == null || snapshot.shared || live_refresh_pending) {
                refresh_live ();
                notify_user ("Review the refreshed live process before opening properties.");
                return;
            }
            var window = new ProcessProperties (get_root () as Gtk.Window,
                sample.record.identity, sample.record.name);
            window.present ();
        }

        /** Launches an explicitly entered command as the logged-in user, without a shell. */
        private void run_task () {
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, "Run new task",
                "Enter an executable and arguments. Shell operators are not interpreted.");
            var entry = new Gtk.Entry ();
            entry.placeholder_text = "Executable and arguments";
            dialog.extra_child = entry;
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            dialog.add_response ("cancel", "Cancel");
            dialog.add_response ("run", "Run");
            dialog.default_response = "run";
            dialog.close_response = "cancel";
            dialog.response.connect ((response) => {
                if (response != "run") {
                    return;
                }
                try {
                    string[] argv;
                    Shell.parse_argv (entry.text, out argv);
                    new Subprocess.newv (argv, SubprocessFlags.NONE);
                    action_status = "Task launched";
                    refresh ();
                } catch (Error error) {
                    notify_user (error.message);
                }
            });
            dialog.present ();
        }

        /** Presents plain-text feedback without interpreting process-provided markup. */
        private void notify_user (string message) {
            var dialog = new Adw.MessageDialog (get_root () as Gtk.Window, "Processes", message);
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            dialog.add_response ("close", "Close");
            dialog.close_response = "close";
            dialog.present ();
        }
    }
}
