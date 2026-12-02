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
        public void process (ProcessSample sample) {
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
            builder.end_object ();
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
        public void user (UserRecord record) {
            builder.begin_object ();
            integer ("uid", record.uid);
            text ("name", record.name);
            text ("session", record.session);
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
        public string finish (string? accounting_cursor = null) {
            builder.end_array ();
            if (accounting_cursor != null) {
                text ("accounting_cursor", accounting_cursor);
            }
            builder.end_object ();
            var generator = new Json.Generator ();
            generator.set_root (builder.get_root ());
            return generator.to_data (null);
        }
    }
}
