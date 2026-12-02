namespace Processes.Tests {
    /** Constructs a deterministic process inventory without reading host procfs. */
    private ProcessSnapshot fixture (int count, int iteration) throws Error {
        var snapshot = new ProcessSnapshot (get_monotonic_time ());
        for (int pid = 1; pid <= count; pid++) {
            var identity = new ProcessIdentity (pid, (uint64) pid * 13);
            var record = new ProcessRecord (identity, pid > 1 ? pid - 1 : 0,
                "worker-%d".printf (pid % 123), (uint) (pid % 100));
            var sample = new ProcessSample (record);
            sample.cpu_percent = (pid * 13 + iteration) % 1000 / 100.0;
            sample.resident_bytes = (int64) pid * 4096;
            snapshot.samples.insert (pid, sample);
        }
        snapshot.candidates = (uint) count;
        return snapshot;
    }

    /** Measures the real model builder and flat-list reconciliation separately. */
    private void measure (int count) throws Error {
        var keys = new HashTable<string, bool> (str_hash, str_equal);
        var current = new ProcessViewModel (fixture (count, 0), "", 0, 4, false, keys)
            .build (ProcessViewModel.FLAT);
        var retained = current.get_item (0);
        int64 build_total_us = 0;
        int64 reconcile_total_us = 0;
        for (int round = 1; round <= 5; round++) {
            var sample = fixture (count, round);
            int64 started_us = get_monotonic_time ();
            var next = new ProcessViewModel (sample, "", 0, 4, false, keys)
                .build (ProcessViewModel.FLAT);
            int64 built_us = get_monotonic_time ();
            ProcessViewModel.reconcile_flat (current, next);
            build_total_us += built_us - started_us;
            reconcile_total_us += get_monotonic_time () - built_us;
            assert (current.get_n_items () == count && current.get_item (0) == retained);
        }
        stdout.printf ("processes=%d mean_build_ms=%.3f mean_reconcile_ms=%.3f\n",
            count, build_total_us / 5000.0, reconcile_total_us / 5000.0);
    }

    /** Runs representative desktop, workstation and large-server model profiles. */
    public int main (string[] args) {
        try {
            foreach (var count in new int[] { 500, 2000, 10000, 50000 }) {
                measure (count);
            }
            return 0;
        } catch (Error error) {
            stderr.printf ("Benchmark failed: %s\n", error.message);
            return 1;
        }
    }
}
