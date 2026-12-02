namespace Processes {
    /** Owns the compact numeric presentation of one immutable workload observation. */
    internal sealed class WorkloadSummary : Object {
        /** Index in the owning immutable JSON page. */
        public uint index { get; private set; }
        /** Canonical path used for navigation and hierarchy ordering. */
        public string path { get; private set; }
        /** Boot and cgroup directory identity used for selection restoration. */
        public string identity { get; private set; }
        /** Observed descendants on this page, without synthetic management targets. */
        public ListStore children { get; private set; default = new ListStore (typeof (WorkloadSummary)); }
        /** Raw CPU, memory, tasks and I/O measurements; negative means unavailable. */
        private double[] values;

        /** Copies bounded summary fields without retaining borrowed JSON nodes. */
        public WorkloadSummary (Json.Object row, uint index) {
            this.index = index;
            path = row.get_string_member ("path");
            identity = row.get_string_member ("identity");
            string[] fields = { "cpu_percent_one_core", "memory.current", "pids.current",
                "read_bytes_per_second", "write_bytes_per_second" };
            values = new double[fields.length];
            for (uint slot = 0; slot < fields.length; slot++) {
                values[slot] = row.has_member (fields[slot]) && !row.get_null_member (fields[slot]) ?
                    row.get_double_member (fields[slot]) : -1;
            }
        }

        /** Combines path and observed lifetime for expansion restoration. */
        public string key () {
            return "%d:%s%s".printf (path.length, path, identity);
        }

        /** Sorts paths hierarchically or descending by numeric resource, unknowns last. */
        public int compare (WorkloadSummary other, uint order) {
            if (order > 0 && order <= values.length) {
                double a = values[order - 1];
                double b = other.values[order - 1];
                if (a != b) {
                    return a < b ? 1 : -1;
                }
            }
            return strcmp (path, other.path);
        }

        /** Displays full paths and concise numeric summaries without markup. */
        public string cell (uint column) {
            if (column == 0) {
                return path;
            }
            double value = values[column - 1];
            if (value < 0) {
                return "—";
            }
            if (column == 1) {
                return "%.1f%%".printf (value);
            }
            if (column == 3) {
                return "%.0f".printf (value);
            }
            return "%.1f MiB%s".printf (value / 1048576.0, column > 3 ? "/s" : "");
        }
    }
}
