namespace Processes {
    /** Immutable process metadata snapshot, independent of GTK and live sampling. */
    public sealed class ProcessRecord : Object {
        /** Lifetime identity; consumers must revalidate it before performing actions. */
        public ProcessIdentity identity { get; private set; }

        /** Parent process identifier; zero identifies no visible parent. */
        public int parent_pid { get; private set; }

        /** Human-readable name, without any command-line interpretation. */
        public string name { get; private set; }

        /** Real user ID as reported by Linux. */
        public uint uid { get; private set; }

        /** Creates a snapshot; a negative parent PID raises INVALID_ARGUMENT. */
        public ProcessRecord (ProcessIdentity identity, int parent_pid, string name, uint uid)
            throws IOError {
            if (parent_pid < 0) {
                throw new IOError.INVALID_ARGUMENT ("Parent identifier cannot be negative");
            }

            this.identity = identity;
            this.parent_pid = parent_pid;
            this.name = name;
            this.uid = uid;
        }
    }
}
