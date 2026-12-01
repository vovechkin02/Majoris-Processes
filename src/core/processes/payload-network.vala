namespace Processes {
    /** One cumulative socket payload observation from an optional administrator-run provider. */
    internal sealed class PayloadNetwork : Object {
        /** Provider generation; restarting or losing records invalidates deltas. */
        public string generation { get; private set; }
        /** Provider monotonic timestamp in microseconds, independent of the GUI scan. */
        public int64 time_us { get; private set; }
        /** Observed received socket payload bytes. */
        public int64 received { get; private set; }
        /** Observed sent socket payload bytes. */
        public int64 sent { get; private set; }

        /** Stores already validated counters for the owning process lifetime. */
        public PayloadNetwork (string generation, int64 time_us, int64 received, int64 sent) {
            this.generation = generation;
            this.time_us = time_us;
            this.received = received;
            this.sent = sent;
        }

        /** Computes a rate only across distinct, compatible provider samples. */
        public double rate (PayloadNetwork? old) {
            if (old == null || old.generation != generation || time_us <= old.time_us ||
                time_us - old.time_us > 30000000 || received < old.received || sent < old.sent) {
                return -1;
            }
            return ((double) (received - old.received) + (double) (sent - old.sent)) *
                1000000.0 / (time_us - old.time_us);
        }
    }

    /** Adapts the shared snapshot validator without granting the GUI tracing permissions. */
    internal sealed class PayloadNetworkReader : Object {
        /** Reads optional observations only for the current user and matching PID lifetimes. */
        public static void collect (ProcessSnapshot snapshot, Cancellable request) throws Error {
            uint uid = Native.current_uid ();
            if (!FileUtils.test ("/run/majoris-processes-network/" + uid.to_string (),
                FileTest.EXISTS)) {
                return;
            }
            try {
                var text = HistoryClient.run ("pid-network", 0, request);
                parse (snapshot, text, uid, get_monotonic_time ());
            } catch (Error error) {
                request.set_error_if_cancelled ();
            }
        }

        /** Associates validated wire records with exact visible process lifetimes. */
        internal static void parse (ProcessSnapshot snapshot, string text, uint uid, int64 now) {
            if (text.length > 2097152) {
                return;
            }
            var lines = text.split ("\n");
            var header = lines[0].split ("\t");
            int64 timestamp = 0;
            if (header.length != 3 || header[0] != "payload-v1" || header[1].length != 32 ||
                !int64.try_parse (header[2], out timestamp) || timestamp < 0 || timestamp > now ||
                now - timestamp > 12000000 || lines.length > 16386) {
                return;
            }
            foreach (var line in lines) {
                var fields = line.split ("\t");
                int pid = 0;
                uint64 start = 0;
                int64 received = 0;
                int64 sent = 0;
                if (fields.length != 4 || !int.try_parse (fields[0], out pid) ||
                    !uint64.try_parse (fields[1], out start) ||
                    !int64.try_parse (fields[2], out received) || received < 0 ||
                    !int64.try_parse (fields[3], out sent) || sent < 0) {
                    continue;
                }
                var sample = snapshot.samples.lookup (pid);
                if (sample != null && sample.record.uid == uid &&
                    sample.record.identity.start_time_ticks == start) {
                    sample.payload = new PayloadNetwork (header[1], timestamp, received, sent);
                }
            }
        }
    }
}
