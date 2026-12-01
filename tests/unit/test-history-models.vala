namespace Processes.Tests {
    /** Parses a real protocol row with escaped identities and unavailable measurements. */
    private void test_report () {
        try {
            var report = new HistoryReport ("history-v1\t30\t1700000000\t0\tloaded%2Factive\n" +
                "app%3Aexample\tExample%20App\t5\t10\t100\t200\t-\t0\t3\t-\t1700000000\n");
            assert (report.retention == 30 && !report.truncated);
            assert (report.rows.get_n_items () == 1);
            var row = (HistoryRecord) report.rows.get_item (0);
            assert (row.id == "app:example" && row.name == "Example App");
            assert (row.metric (1) == 5 && row.metric (5) == -1 && row.metric (6) == 0);
            assert (row.metric (7) == -1 && row.metric (9) == 3 && row.metric (10) == -1);
        } catch (Error error) {
            Test.message ("Report parsing failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Parses unit traffic in a version-two report without changing version-one column mapping. */
    private void test_network_report () {
        try {
            var report = new HistoryReport ("history-v2\t30\t1700000000\t0\tloaded%2Factive\n" +
                "app%3Aexample\tExample\t5\t10\t100\t200\t-\t0\t3\t-\t1700000000\t40\t50\n");
            var row = (HistoryRecord) report.rows.get_item (0);
            assert (row.metric (7) == 40 && row.metric (8) == 50);
            assert (row.metric (9) == 3 && row.metric (11) == 1700000000);
        } catch (Error error) {
            Test.message ("Report parsing failed: %s", error.message);
            Test.fail ();
        }
    }

    /** Rejects an incompatible protocol or invalid counter rather than displaying zero. */
    private void test_invalid_report () {
        string[] cases = {
            "history-v5\t30\t0\t0\tunknown\n",
            "history-v1\t31\t0\t0\tunknown\n",
            "history-v1\t30\t0\t0\tunknown\napp%3Aa\tA\tNaN\t1\t1\t1\t-\t-\t-\t-\t1\n",
        };
        foreach (var text in cases) {
            try {
                new HistoryReport (text);
                Test.fail ();
            } catch (IOError.INVALID_DATA error) {
                // The malformed report was rejected by the protocol boundary.
            }
        }
    }

    /** Registers the headless history protocol cases. */
    public int main (string[] args) {
        Test.init (ref args);
        Test.add_func ("/history/protocol/valid", test_report);
        Test.add_func ("/history/protocol/network", test_network_report);
        Test.add_func ("/history/protocol/invalid", test_invalid_report);
        return Test.run ();
    }
}
