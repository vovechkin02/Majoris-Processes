namespace Processes {
    /** One immutable report row, with negative values representing missing measurements. */
    internal sealed class HistoryRecord : Object {
        /** Stable application scope or executable identity. */
        public string id { get; private set; }
        /** Display name, never interpreted as a command. */
        public string name { get; private set; }
        /** CPU, runtime, RSS, I/O, GPU, energy, last observation, IP, and socket metrics. */
        private double[] values;

        /** Parses supported versioned history rows, rejecting malformed numeric values and field counts. */
        public HistoryRecord (string[] fields) throws IOError {
            if (fields.length != 11 && fields.length != 13 && fields.length != 15 && fields.length != 16) {
                throw new IOError.INVALID_DATA ("Invalid history row");
            }
            string? decoded_id = Uri.unescape_string (fields[0]);
            string? decoded_name = Uri.unescape_string (fields[1]);
            if (decoded_id == null || decoded_name == null || decoded_id == "" ||
                !decoded_id.validate () || !decoded_name.validate ()) {
                throw new IOError.INVALID_DATA ("Invalid history identity");
            }
            id = decoded_id;
            name = decoded_name;
            values = new double[14];
            for (int index = 0; index < values.length; index++) {
                var field = index + 2 < fields.length ? fields[index + 2] : "-";
                double number;
                if (field == "-" && ((index >= 4 && index <= 7) || index >= 9)) {
                    values[index] = -1;
                } else if (!double.try_parse (field, out number) ||
                           number < 0 || !(number <= 9.22e18) ||
                           (index == 8 && number > 253402214399.0)) {
                    throw new IOError.INVALID_DATA ("Invalid history measurement");
                } else {
                    values[index] = number;
                }
            }
        }

        /** Returns the unformatted metric for sorting; including observed application-unit traffic. */
        public double metric (uint column) {
            switch (column) {
                case 1:
                    return values[0];
                case 2:
                    return values[1];
                case 3:
                    return values[2];
                case 4:
                    return values[3];
                case 5:
                    return values[4];
                case 6:
                    return values[5];
                case 7:
                    return values[9];
                case 8:
                    return values[10];
                case 9:
                    return values[6];
                case 10:
                    return values[7];
                case 11:
                    return values[8];
                case 12:
                    return values[11];
                case 13:
                    return values[12];
                case 14:
                    return values[13];
                default:
                    return -1;
            }
        }

        /** Formats data in explicit units, without conflating missing readings and zero. */
        public string cell (uint column, bool decimal_units = true) {
            if (column == 0) {
                return name;
            }
            double value = metric (column);
            if (value < 0) {
                return "—";
            }
            if (column == 11) {
                var date = new DateTime.from_unix_local ((int64) value);
                return date.format ("%Y-%m-%d %H:%M");
            }
            if ((column >= 3 && column <= 8) || column == 12 || column == 13) {
                return format_size_full ((uint64) value, decimal_units ? FormatSizeFlags.DEFAULT :
                    FormatSizeFlags.IEC_UNITS);
            }
            if (column == 10) {
                return "%.2f J".printf (value);
            }
            return "%.2f s".printf (value);
        }
    }
}
