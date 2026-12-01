namespace Processes.Tests {
    /** Verifies that a recycled PID is not the same process lifetime. */
    private void test_identity () {
        try {
            var original = new ProcessIdentity (42, 100);
            var same = new ProcessIdentity (42, 100);
            var recycled = new ProcessIdentity (42, 101);
            var other = new ProcessIdentity (43, 100);
            assert (original.matches (same));
            assert (!original.matches (recycled));
            assert (!original.matches (other));
        } catch (IOError error) {
            Test.message ("Unexpected identity error: %s", error.message);
            Test.fail ();
        }
    }

    /** Verifies that an invalid PID cannot enter the process model. */
    private void test_invalid_pid () {
        try {
            new ProcessIdentity (0, 10);
            Test.fail ();
        } catch (IOError.INVALID_ARGUMENT error) {
            assert (error.message.length > 0);
        } catch (IOError error) {
            Test.message ("Unexpected error: %s", error.message);
            Test.fail ();
        }
    }

    /** Verifies the snapshot's immutable metadata and full-width start time. */
    private void test_record () {
        try {
            var identity = new ProcessIdentity (42, uint64.MAX);
            var record = new ProcessRecord (identity, 1, "Example", 1000);
            assert (record.identity.matches (identity));
            assert (record.identity.start_time_ticks == uint64.MAX);
            assert (record.parent_pid == 1);
            assert (record.name == "Example");
            assert (record.uid == 1000);
        } catch (IOError error) {
            Test.message ("Unexpected record error: %s", error.message);
            Test.fail ();
        }
    }

    /** Verifies that invalid parent metadata is rejected rather than silently corrected. */
    private void test_invalid_parent () {
        try {
            var identity = new ProcessIdentity (42, 100);
            new ProcessRecord (identity, -1, "Example", 1000);
            Test.fail ();
        } catch (IOError.INVALID_ARGUMENT error) {
            assert (error.message.length > 0);
        } catch (IOError error) {
            Test.message ("Unexpected error: %s", error.message);
            Test.fail ();
        }
    }

    /** Registers deterministic model tests without accessing procfs. */
    public int main (string[] args) {
        Test.init (ref args);
        Test.add_func ("/process/identity/lifetime", test_identity);
        Test.add_func ("/process/identity/invalid-pid", test_invalid_pid);
        Test.add_func ("/process/record/metadata", test_record);
        Test.add_func ("/process/record/invalid-parent", test_invalid_parent);
        return Test.run ();
    }
}
