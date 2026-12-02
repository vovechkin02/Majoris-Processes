namespace Processes {
    /** Read-only, versioned session-bus contract for desktop resource displays. */
    [DBus (name = "com.majoris.processes.Monitor1")]
    internal interface DesktopTelemetry : Object {
        /** Returns monotonic microseconds and five measurements; -1 means unavailable. */
        public abstract void get_snapshot (out int64 timestamp_us, out double cpu,
            out double memory, out double disk, out double network, out double gpu)
            throws DBusError, IOError;
    }

    /** Owns a shared, cancellable sampler for compact and desktop monitoring consumers. */
    internal sealed class DesktopMonitor : Object, DesktopTelemetry {
        /** Refresh interval for background and compact consumers. */
        private const uint INTERVAL_SECONDS = 5;
        /** Maximum age of a sample exposed to desktop consumers. */
        private const int64 MAX_AGE_US = 20000000;
        /** Published or invalidated on the GTK main context. */
        public signal void changed ();
        /** Numeric graph history, confined to the main context. */
        public PerformanceHistory history { get; private set; default = new PerformanceHistory (); }
        /** Latest reduced observation; null when no valid sample exists. */
        public PerformanceSnapshot? latest { get; private set; }
        /** Application preferences shared with the Settings page. */
        private Settings settings;
        /** Application-owned coordinator shared with mapped monitoring pages. */
        public SnapshotCoordinator coordinator {
            get; private set; default = new SnapshotCoordinator (true);
        }
        /** Previous full observation for rate calculations. */
        private PerformanceSnapshot? baseline;
        /** Cancellable owned until the active worker completes. */
        private Cancellable? request;
        /** Periodic source, removed when no consumer remains. */
        private uint timer_id;
        /** Generation rejects completion from an obsolete monitoring session. */
        private uint generation;
        /** Whether the persistent background consumer is enabled. */
        private bool background;
        /** Number of mapped compact windows. */
        private uint consumers;
        /** Tracks notification IDs actually published by this monitor. */
        private bool cpu_notice;
        /** Tracks whether a memory notification needs withdrawal. */
        private bool pressure_notice;
        /** New personal persistent incidents, excluding legacy CPU and pressure notices. */
        private HistoryNotifications persistent_alerts;
        /** Sustained CPU alert episode. */
        private ResourceAlert cpu_alert = new ResourceAlert ();
        /** Sustained full memory-pressure alert episode. */
        private ResourceAlert pressure_alert = new ResourceAlert ();

        /** Creates a dormant monitor; no collection begins before a consumer requests it. */
        public DesktopMonitor (Gtk.Application application, Settings settings) {
            this.settings = settings;
            persistent_alerts = new HistoryNotifications (application);
        }

        /** Updates the background consumer and synchronizes collection demand. */
        public void set_background (bool enabled) {
            background = enabled;
            if (!enabled) {
                persistent_alerts.stop ();
                clear_alerts ();
            }
            synchronize ();
        }

        /** Registers one visible compact window. */
        public void acquire () {
            consumers++;
            synchronize ();
        }

        /** Releases a compact window and stops sampling if nobody else needs it. */
        public void release () {
            if (consumers > 0) {
                consumers--;
            }
            synchronize ();
        }

        /** Stops timers and invalidates all in-flight observations during shutdown. */
        public void stop () {
            generation++;
            persistent_alerts.stop ();
            if (timer_id != 0) {
                Source.remove (timer_id);
                timer_id = 0;
            }
            request?.cancel ();
            baseline = null;
            latest = null;
            history.clear ();
            clear_alerts ();
            changed ();
        }

        /** Exposes only fresh host-level metrics, never process identities or commands. */
        public void get_snapshot (out int64 timestamp_us, out double cpu, out double memory,
            out double disk, out double network, out double gpu) throws DBusError, IOError {
            var sample = latest;
            timestamp_us = 0;
            cpu = memory = disk = network = gpu = -1;
            if (sample == null || get_monotonic_time () - sample.time_us > MAX_AGE_US) {
                return;
            }
            var resource = sample.find (DesktopSummary.RESOURCE);
            if (resource == null) {
                return;
            }
            timestamp_us = sample.time_us;
            cpu = resource.metrics.get (0).value;
            memory = resource.metrics.get (1).value;
            disk = resource.metrics.get (2).value;
            network = resource.metrics.get (3).value;
            gpu = resource.metrics.get (4).value;
        }

        /** Runs exactly one periodic source while there is demand. */
        private void synchronize () {
            if (!background && consumers == 0) {
                stop ();
            } else if (timer_id == 0) {
                timer_id = Timeout.add_seconds (INTERVAL_SECONDS, () => {
                    if (latest != null && get_monotonic_time () - latest.time_us > MAX_AGE_US) {
                        latest = null;
                        baseline = null;
                        clear_alerts ();
                        changed ();
                    }
                    refresh ();
                    return Source.CONTINUE;
                });
                refresh ();
            }
        }

        /** Schedules one worker and publishes only observations from the active generation. */
        private void refresh () {
            if (timer_id == 0 || request != null) {
                return;
            }
            var active = new Cancellable ();
            request = active;
            uint current_generation = generation;
            var previous = baseline;
            new Thread<void*> ("desktop-monitor", () => {
                PerformanceSnapshot? result = null;
                try {
                    result = coordinator.collect_performance (active, true);
                } catch (Error error) {
                    if (!active.is_cancelled ()) {
                        debug ("Desktop monitoring failed: %s", error.message);
                    }
                }
                Idle.add (() => {
                    request = null;
                    if (current_generation == generation && !active.is_cancelled ()) {
                        if (result != null && get_monotonic_time () - result.time_us > MAX_AGE_US) {
                            result = null;
                        }
                        baseline = result;
                        if (result != null) {
                            if (previous != null && result.time_us - previous.time_us > 15000000) {
                                clear_alerts ();
                            }
                            var summary = DesktopSummary.summarize (result);
                            latest = summary;
                            history.append (summary);
                            evaluate_alerts (result);
                        } else {
                            latest = null;
                            clear_alerts ();
                        }
                        changed ();
                    } else if (timer_id != 0) {
                        refresh ();
                    }
                    return Source.REMOVE;
                });
                return null;
            });
        }

        /** Sends one notification per sustained incident only with background opt-in. */
        private void evaluate_alerts (PerformanceSnapshot source) {
            if (!background || !settings.get_boolean ("resource-notifications")) {
                persistent_alerts.stop ();
                clear_alerts ();
                return;
            }
            persistent_alerts.poll ();
            double cpu_threshold = settings.get_uint ("cpu-alert-threshold");
            double memory_threshold = settings.get_uint ("memory-alert-threshold");
            double cpu = DesktopSummary.metric (source.find ("cpu"), "Utilization");
            double cpu_recovery = double.max (0, cpu_threshold - 10);
            if (cpu_alert.observe (cpu, cpu_threshold, cpu_recovery)) {
                send_alert ("cpu-pressure", "High CPU usage",
                    "CPU usage reached %.0f%% in three consecutive observations.".printf (
                        cpu_threshold));
                cpu_notice = true;
            } else if (cpu_notice && cpu >= 0 && cpu <= cpu_recovery) {
                persistent_alerts.withdraw ("cpu-pressure");
                cpu_notice = false;
            }
            double pressure = DesktopSummary.metric (source.find ("pressure:memory"),
                "Full average (10 s)");
            double pressure_recovery = double.max (0, memory_threshold - 5);
            if (pressure_alert.observe (pressure, memory_threshold, pressure_recovery)) {
                send_alert ("memory-pressure", "Severe memory pressure",
                    "Full memory stall pressure reached %.0f%% in three consecutive observations."
                        .printf (memory_threshold));
                pressure_notice = true;
            } else if (pressure_notice && pressure >= 0 && pressure <= pressure_recovery) {
                persistent_alerts.withdraw ("memory-pressure");
                pressure_notice = false;
            }
        }

        /** Publishes a desktop notification linked to the Performance action. */
        private void send_alert (string id, string title, string body) {
            persistent_alerts.publish (id, title, body);
        }

        /** Clears alert state and withdraws notices when collection is disabled. */
        public void clear_alerts () {
            cpu_alert.reset ();
            pressure_alert.reset ();
            if (cpu_notice) {
                persistent_alerts.withdraw ("cpu-pressure");
                cpu_notice = false;
            }
            if (pressure_notice) {
                persistent_alerts.withdraw ("memory-pressure");
                pressure_notice = false;
            }
        }
    }
}
