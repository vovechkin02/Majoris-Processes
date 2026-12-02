namespace Processes {
    /** Encodes versioned, flat headless snapshots with explicit missing measurements. */
    internal sealed class SnapshotOutput : Object {
        /** JSON builder owns the document until serialization completes. */
        private Json.Builder builder = new Json.Builder ();

        /** Starts the common envelope and opens the row array. */
        public SnapshotOutput (string kind, int64 timestamp_us, string warning = "") {
            builder.begin_object ();
            integer ("schema_version", 1);
            text ("kind", kind);
            integer ("monotonic_us", timestamp_us);
            integer ("observed_realtime_us", get_real_time ());
            text ("warning", warning);
            builder.set_member_name ("rows");
            builder.begin_array ();
        }

        /** Writes one valid UTF-8 field without interpreting markup or terminal escapes. */
        private void text (string key, string value) {
            builder.set_member_name (key);
            builder.add_string_value (value.make_valid ());
        }

        /** Writes an integer or null for an unavailable negative counter. */
        private void integer (string key, int64 value) {
            builder.set_member_name (key);
            if (value < 0) {
                builder.add_null_value ();
            } else {
                builder.add_int_value (value);
            }
        }

        /** Represents nonnegative finite measurements, never fabricated zero values. */
        private void number (string key, double value) {
            builder.set_member_name (key);
            if (!(value >= 0 && value <= double.MAX)) {
                builder.add_null_value ();
            } else {
                builder.add_double_value (value);
            }
        }

        /** Writes one process row without command-line arguments or environment values. */
        public void process (ProcessSample sample, bool shared = false) {
            builder.begin_object ();
            integer ("pid", sample.record.identity.pid);
            text ("start_time_ticks", sample.record.identity.start_time_ticks.to_string ());
            integer ("parent_pid", sample.record.parent_pid);
            integer ("uid", sample.record.uid);
            text ("user", sample.user);
            text ("name", sample.record.name);
            text ("state", sample.state);
            builder.set_member_name ("kernel_thread");
            builder.add_boolean_value (sample.kernel_thread);
            text ("cgroup", sample.cgroup);
            number ("cpu_percent", sample.cpu_percent);
            integer ("resident_bytes", sample.resident_bytes);
            number ("disk_bytes_per_second", sample.disk_rate);
            number ("socket_bytes_per_second", sample.payload_rate);
            number ("gpu_percent", sample.gpu_percent);
            number ("estimated_cpu_package_watts", sample.energy_watts);
            integer ("threads", sample.thread_count);
            if (shared) {
                presentation (sample);
            }
            builder.end_object ();
        }

        /** Exports display-only fields for the opt-in private process cache, never arguments or environment. */
        private void presentation (ProcessSample sample) {
            text ("app_id", sample.app_id);
            text ("app_name", sample.app_name);
            var themed = sample.app_icon as ThemedIcon;
            if (themed != null) {
                unowned string[] names = themed.get_names ();
                text ("app_icon", names.length > 0 ? names[0] : "");
            } else {
                text ("app_icon", "");
            }
            text ("executable", sample.executable);
            text ("package_name", sample.package_name);
            text ("architecture", sample.architecture);
            text ("affinity", sample.affinity);
            text ("context_switches", sample.context_switches);
            text ("gids", sample.gids);
            text ("capabilities", sample.capabilities);
            text ("seccomp", sample.seccomp);
            builder.set_member_name ("nice");
            builder.add_int_value (sample.nice_value);
            text ("cpu_ticks", sample.cpu_ticks.to_string ());
            integer ("policy", sample.policy);
            integer ("session_id", sample.session_id);
            integer ("user_ticks", sample.user_ticks);
            integer ("system_ticks", sample.system_ticks);
            integer ("last_cpu", sample.last_cpu);
            integer ("virtual_bytes", sample.virtual_bytes);
            integer ("peak_bytes", sample.peak_bytes);
            integer ("swap_bytes", sample.swap_bytes);
            integer ("read_bytes", sample.read_bytes);
            integer ("write_bytes", sample.write_bytes);
            integer ("read_calls", sample.read_calls);
            integer ("write_calls", sample.write_calls);
            integer ("nvml_memory", sample.nvml_memory);
            number ("accelerator_percent", sample.accelerator_percent);
            number ("drm_local_bytes", sample.drm.resident_bytes (true));
            number ("drm_system_bytes", sample.drm.resident_bytes (false));
            builder.set_member_name ("graphics_clients");
            builder.begin_object ();
            sample.graphics.copy_observations ().foreach ((key, value) => {
                number (key, (double) value);
            });
            builder.end_object ();
            if (sample.network_scope != null) {
                text ("scope_path", sample.network_scope.path);
                text ("scope_invocation", sample.network_scope.invocation);
                number ("scope_rate", sample.network_scope.rate);
            }
        }

        /** Writes one metric with its stable resource identity and units. */
        public void metric (PerformanceResource resource, PerformanceMetric metric) {
            builder.begin_object ();
            text ("resource", resource.id);
            text ("title", resource.title);
            text ("description", resource.description);
            text ("metric", metric.name);
            text ("unit", metric.unit);
            number ("value", metric.value);
            number ("maximum", metric.maximum > 0 ? metric.maximum : -1);
            builder.end_object ();
        }

        /** Writes a service record with explicit manager scope and qualified counters. */
        public void service (ServiceRecord record) {
            builder.begin_object ();
            text ("name", record.name);
            text ("scope", record.user_scope ? "user" : "system");
            text ("description", record.description);
            text ("state", record.active_state);
            text ("sub_state", record.sub_state);
            text ("startup", record.file_state);
            integer ("pid", record.main_pid > 0 ? (int64) record.main_pid : -1);
            number ("cpu_percent_one_core", record.cpu_percent);
            integer ("memory_bytes", record.memory_bytes <= (uint64) int64.MAX ?
                (int64) record.memory_bytes : -1);
            builder.end_object ();
        }

        /** Writes a login-manager row with coverage counts for partial measurements. */
        public void user (UserRecord record, string identity = "") {
            builder.begin_object ();
            integer ("uid", record.uid);
            text ("name", record.name);
            text ("session", record.session);
            text ("target", record.session == "" ? "uid:" + record.uid.to_string () :
                "session:" + record.session);
            text ("identity", identity);
            text ("description", record.description);
            text ("state", record.state);
            integer ("processes", record.accounted ? (int64) record.processes.length : -1);
            number ("cpu_percent", record.cpu_count > 0 ? record.cpu : -1);
            integer ("resident_bytes", record.memory_count > 0 && record.memory <= (uint64) int64.MAX ?
                (int64) record.memory : -1);
            number ("disk_bytes_per_second", record.disk_count > 0 ? record.disk : -1);
            integer ("cpu_observations", record.cpu_count);
            integer ("memory_observations", record.memory_count);
            integer ("disk_observations", record.disk_count);
            builder.end_object ();
        }

        /** Writes a startup entry without executing or exposing its original file contents. */
        public void startup (StartupRecord record, string identity) {
            builder.begin_object ();
            text ("target", record.id);
            text ("identity", identity);
            text ("name", record.name);
            text ("source", record.service == null ? "xdg" : "systemd-user");
            text ("path", record.path);
            text ("command", record.command);
            text ("status", record.status);
            text ("impact", record.impact ());
            text ("measurement", record.measurement);
            builder.set_member_name ("user_local");
            builder.add_boolean_value (record.user_local);
            builder.end_object ();
        }

        /** Writes a confirmed administrative request result without implying final state. */
        public void operation_result (string target, string action) {
            builder.begin_object ();
            text ("target", target);
            text ("action", action);
            text ("status", "request completed");
            builder.end_object ();
        }

        /** Writes explicitly requested process inspection text. */
        public void inspection (ProcessIdentity identity, string report) {
            builder.begin_object ();
            integer ("pid", identity.pid);
            text ("start_time_ticks", identity.start_time_ticks.to_string ());
            text ("report", report);
            builder.end_object ();
        }

        /** Writes the result of an observed-thread I/O priority operation. */
        public void scheduling_result (ProcessIdentity identity, string policy, string kind = "io-priority") {
            builder.begin_object ();
            integer ("pid", identity.pid);
            text ("start_time_ticks", identity.start_time_ticks.to_string ());
            text ("policy", policy);
            text ("status", kind == "io-priority" ? "observed thread I/O priority updated" :
                "observed thread scheduling updated");
            builder.end_object ();
        }

        /** Writes the result of a lifetime-checked, explicitly requested signal. */
        public void signal_result (ProcessIdentity identity, string action) {
            builder.begin_object ();
            integer ("pid", identity.pid);
            text ("start_time_ticks", identity.start_time_ticks.to_string ());
            text ("action", action);
            text ("status", "signal accepted");
            builder.end_object ();
        }

        /** Closes the envelope and serializes one JSON document. */
        public string finish (string? accounting_cursor = null, ProcessSnapshot? process_scan = null,
            bool shared = false) {
            builder.end_array ();
            if (accounting_cursor != null) {
                text ("accounting_cursor", accounting_cursor);
            }
            if (process_scan != null) {
                integer ("candidates", process_scan.candidates);
                integer ("logical_cpus", process_scan.logical_cpus);
                integer ("memory_total", (int64) process_scan.memory_total);
                integer ("memory_available", process_scan.memory_available);
                number ("host_cpu_percent", process_scan.cpu_percent);
                if (shared) {
                    integer ("presentation_version", 1);
                    builder.set_member_name ("graphics_limited");
                    builder.add_boolean_value (process_scan.graphics_limited);
                }
            }
            builder.end_object ();
            var generator = new Json.Generator ();
            generator.set_root (builder.get_root ());
            return generator.to_data (null);
        }
    }
}
