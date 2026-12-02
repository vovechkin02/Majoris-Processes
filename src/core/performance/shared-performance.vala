namespace Processes {
    /** Adapts validated personal-monitor JSON into presentation-only performance resources. */
    internal sealed class SharedPerformance : Object {
        /** Maximum age for an opt-in desktop reuse request. */
        private const int64 MAX_AGE_US = 45000000;

        /** Reads only cached data off the GTK main context; never starts another live sampler. */
        public static PerformanceSnapshot? read (Cancellable request) throws Error {
            Subprocess? child = null;
            try {
                string[] argv = { CLI_PATH, "performance", "--shared-only", "--format", "json" };
                child = new Subprocess.newv (argv, SubprocessFlags.STDOUT_PIPE |
                    SubprocessFlags.STDERR_SILENCE);
                string? output;
                string? failure;
                child.communicate_utf8 (null, request, out output, out failure);
                request.set_error_if_cancelled ();
                if (!child.get_successful () || output == null || output.length > 4194304) {
                    return null;
                }
                child = null;
                return decode (output, get_monotonic_time ());
            } catch (Error error) {
                if (child != null) {
                    child.force_exit ();
                    try {
                        child.wait (null);
                    } catch (Error wait_error) {
                        debug ("Unable to reap cache reader: %s", wait_error.message);
                    }
                }
                request.set_error_if_cancelled ();
                return null;
            }
        }

        /** Validates the read-only presentation envelope without building a raw rate baseline. */
        public static PerformanceSnapshot? decode (string output, int64 now) throws Error {
            var parser = new Json.Parser ();
            parser.load_from_data (output);
            var root = parser.get_root ();
            if (root == null || root.get_node_type () != Json.NodeType.OBJECT) {
                return null;
            }
            unowned Json.Object envelope = root.get_object ();
            if (!envelope.has_member ("schema_version") || envelope.get_int_member ("schema_version") != 1 ||
                !envelope.has_member ("kind") || envelope.get_string_member ("kind") != "performance" ||
                !envelope.has_member ("source") || envelope.get_string_member ("source") != "personal-monitor" ||
                !envelope.has_member ("monotonic_us") || !envelope.has_member ("rows")) {
                return null;
            }
            int64 stamp = envelope.get_int_member ("monotonic_us");
            if (stamp <= 0 || stamp > now || now - stamp > MAX_AGE_US) {
                return null;
            }
            unowned Json.Array rows = envelope.get_array_member ("rows");
            if (rows == null || rows.get_length () == 0 || rows.get_length () > 20000) {
                return null;
            }
            var result = new PerformanceSnapshot (stamp);
            result.shared = true;
            for (uint index = 0; index < rows.get_length (); index++) {
                unowned Json.Node node = rows.get_element (index);
                if (node.get_node_type () != Json.NodeType.OBJECT) {
                    return null;
                }
                unowned Json.Object item = node.get_object ();
                foreach (var key in new string[] { "resource", "title", "description", "metric", "unit" }) {
                    if (!item.has_member (key) || item.get_member (key).get_value_type () != typeof (string)) {
                        return null;
                    }
                }
                string id = item.get_string_member ("resource");
                var resource = result.find (id);
                if (resource == null) {
                    resource = new PerformanceResource (id, item.get_string_member ("title"));
                    resource.description = item.get_string_member ("description");
                    result.add (resource);
                }
                if (!item.has_member ("value") || !item.has_member ("maximum")) {
                    return null;
                }
                foreach (var key in new string[] { "value", "maximum" }) {
                    unowned Json.Node numeric = item.get_member (key);
                    if (!item.get_null_member (key) && numeric.get_value_type () != typeof (double) &&
                        numeric.get_value_type () != typeof (int64)) {
                        return null;
                    }
                }
                double value = item.get_null_member ("value") ? -1 : item.get_double_member ("value");
                double maximum = item.get_null_member ("maximum") ? 0 : item.get_double_member ("maximum");
                if (!(value >= -1 && value <= double.MAX && maximum >= 0 && maximum <= double.MAX)) {
                    return null;
                }
                resource.add (item.get_string_member ("metric"), item.get_string_member ("unit"), value, maximum);
            }
            return result;
        }
    }
}
