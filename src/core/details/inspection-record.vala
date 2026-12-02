namespace Processes {
    /** One structured, plain-text property row; cells are owned by the immutable record. */
    internal sealed class InspectionRecord : Object {
        /** Column-aligned values; unavailable values use an em dash. */
        private string[] cells;

        /** Takes a row of already decoded and bounded display values. */
        public InspectionRecord (string[] values) {
            cells = values;
        }

        /** Replaces an accounting field before publishing the table to GTK. */
        public void set_cell (uint column, string value) {
            if (column < cells.length) {
                cells[column] = value;
            }
        }

        /** Returns a cell or an explicit unavailable marker for an incomplete row. */
        public string cell (uint column) {
            return column < cells.length ? cells[column] : "—";
        }
    }

    /** Transforms bounded inspection reports into typed, sortable table rows. */
    internal sealed class InspectionTable : Object {
        /** Column labels for the selected inspection section. */
        public string[] headings { get; private set; }
        /** All observed records, including those with missing fields. */
        public ListStore rows { get; private set; }
        /** Collection caveats retained independently from table rows. */
        public string warning { get; private set; default = ""; }

        /** Determines which sections have structured record semantics. */
        public static bool supports (uint section) {
            return section <= 6 || section == 8 || section == 9;
        }

        /** Decodes the chosen report, retaining notices and unknown fields. */
        public InspectionTable (uint section, string text) {
            rows = new ListStore (typeof (InspectionRecord));
            switch (section) {
                case 2:
                    headings = { "TID", "State", "CPU ticks", "Nice", "CPU", "Wait channel",
                        "Name", "Start ticks", "CPU (one core) %", "Policy", "RT priority" };
                    parse_tabs (text, 10);
                    break;
                case 3:
                    headings = { "FD", "Target" };
                    parse_tabs (text, 2);
                    break;
                case 4:
                    headings = { "Address range", "Permissions", "Offset", "Device", "Inode",
                        "Path", "RSS (kB)", "PSS (kB)", "Private clean (kB)", "Private dirty (kB)" };
                    parse_maps (text);
                    break;
                case 5:
                    headings = { "Protocol", "Local endpoint", "Remote endpoint", "State", "Inode" };
                    parse_tabs (text, 5);
                    break;
                case 8:
                    headings = { "Limit", "Soft", "Hard", "Units" };
                    parse_limits (text);
                    break;
                default:
                    headings = { "Field", "Value" };
                    parse_fields (text);
                    break;
            }
        }

        /** Preserves every nonempty report line, including free-form command and kernel text. */
        private void parse_fields (string text) {
            foreach (var line in text.split ("\n")) {
                if (line == "") {
                    continue;
                }
                int separator = line.index_of (": ");
                if (separator > 0) {
                    rows.append (new InspectionRecord (new string[] {
                        line.substring (0, separator), line.substring (separator + 2) }));
                } else {
                    rows.append (new InspectionRecord (new string[] { "Text", line }));
                }
            }
        }

        /** Keeps bounded collection warnings visible when converting to table form. */
        private void note (string line) {
            if (warning.length < 1024) {
                warning += (warning == "" ? "" : " · ") + line;
            }
        }

        /** Parses tab-delimited rows, preserving tabs in the final descriptor target. */
        private void parse_tabs (string text, int count) {
            var lines = text.split ("\n");
            for (int index = 1; index < lines.length; index++) {
                var line = lines[index];
                if (line == "") {
                    continue;
                }
                if (line.has_prefix ("[")) {
                    note (line);
                    continue;
                }
                var fields = line.split ("\t", count);
                if (fields.length >= 2) {
                    if (count == 10) {
                        // Preserve the existing CPU-rate column and accept older eight-field reports.
                        string[] values = {};
                        for (int column = 0; column < 8; column++) {
                            values += column < fields.length ? fields[column] : "—";
                        }
                        values += "—";
                        values += fields.length > 8 ? fields[8] : "—";
                        values += fields.length > 9 ? fields[9] : "—";
                        rows.append (new InspectionRecord (values));
                    } else {
                        rows.append (new InspectionRecord (fields));
                    }
                }
            }
        }

        /** Merges maps and smaps records by address; optional accounting stays unavailable. */
        private void parse_maps (string text) {
            var regions = new HashTable<string, InspectionRecord> (str_hash, str_equal);
            try {
                var header = new Regex ("^([0-9a-f]+-[0-9a-f]+)\\s+(\\S+)\\s+(\\S+)\\s+(\\S+)\\s+(\\d+)\\s*(.*)$");
                var metric = new Regex ("^(Rss|Pss|Private_Clean|Private_Dirty):\\s+(\\d+)\\s+kB$");
                InspectionRecord? current = null;
                foreach (var line in text.split ("\n")) {
                    MatchInfo match;
                    if (header.match (line, 0, out match)) {
                        var address = match.fetch (1);
                        var key = line.strip ();
                        current = regions.lookup (key);
                        if (current == null) {
                            if (rows.get_n_items () >= 4096) {
                                note ("[Mapping entry limit reached]");
                                break;
                            }
                            string[] cells = { address, match.fetch (2), match.fetch (3), match.fetch (4),
                                match.fetch (5), match.fetch (6), "—", "—", "—", "—" };
                            current = new InspectionRecord (cells);
                            regions.insert (key, current);
                            rows.append (current);
                        }
                    } else if (current != null && metric.match (line, 0, out match)) {
                        string[] keys = { "Rss", "Pss", "Private_Clean", "Private_Dirty" };
                        for (uint index = 0; index < keys.length; index++) {
                            if (keys[index] == match.fetch (1)) {
                                current.set_cell (index + 6, match.fetch (2));
                            }
                        }
                    } else if (line.has_prefix ("[") || line.has_prefix ("Unavailable")) {
                        note (line);
                        current = null;
                    }
                }
            } catch (RegexError error) {
                note ("Mapping format could not be decoded");
            }
        }

        /** Parses kernel limit rows from the numeric or unlimited soft/hard columns. */
        private void parse_limits (string text) {
            try {
                var pattern = new Regex ("^(.*?)\\s+(\\d+|unlimited)\\s+(\\d+|unlimited)\\s*(.*)$");
                foreach (var line in text.split ("\n")) {
                    MatchInfo match;
                    if (pattern.match (line, 0, out match)) {
                        rows.append (new InspectionRecord (new string[] { match.fetch (1),
                            match.fetch (2), match.fetch (3), match.fetch (4) }));
                    } else if (line.has_prefix ("Unavailable") || line.has_prefix ("[")) {
                        note (line);
                    }
                }
            } catch (RegexError error) {
                note ("Resource limit format could not be decoded");
            }
        }

        /** Adds interval CPU utilization only for matching thread start ticks. */
        public void apply_thread_rates (InspectionTable previous, double seconds) {
            long ticks = Native.clock_ticks ();
            if (seconds <= 0 || ticks <= 0) {
                return;
            }
            var old_rows = new HashTable<string, InspectionRecord> (str_hash, str_equal);
            for (uint index = 0; index < previous.rows.get_n_items (); index++) {
                var row = (InspectionRecord) previous.rows.get_item (index);
                old_rows.insert (row.cell (0) + ":" + row.cell (7), row);
            }
            for (uint index = 0; index < rows.get_n_items (); index++) {
                var row = (InspectionRecord) rows.get_item (index);
                var old = old_rows.lookup (row.cell (0) + ":" + row.cell (7));
                uint64 before = 0;
                uint64 after = 0;
                if (old != null && row.cell (7) != "—" &&
                    uint64.try_parse (old.cell (2), out before) &&
                    uint64.try_parse (row.cell (2), out after) && after >= before) {
                    string[] values = {};
                    for (uint column = 0; column < 8; column++) {
                        values += row.cell (column);
                    }
                    values += "%.1f".printf ((double) (after - before) / ticks / seconds * 100);
                    values += row.cell (9);
                    values += row.cell (10);
                    rows.splice (index, 1, { new InspectionRecord (values) });
                }
            }
        }
    }
}
