namespace Processes {
    /** Identifies one Linux process lifetime, rather than a reusable PID alone. */
    public sealed class ProcessIdentity : Object {
        /** Positive Linux process identifier. */
        public int pid { get; private set; }

        /** Start time in kernel clock ticks since boot, as reported by procfs. */
        public uint64 start_time_ticks { get; private set; }

        /** Creates a process identity; a nonpositive PID raises INVALID_ARGUMENT. */
        public ProcessIdentity (int pid, uint64 start_time_ticks) throws IOError {
            if (pid <= 0) {
                throw new IOError.INVALID_ARGUMENT ("Process identifier must be positive");
            }

            this.pid = pid;
            this.start_time_ticks = start_time_ticks;
        }

        /** Returns whether both values refer to the same process lifetime in this boot. */
        public bool matches (ProcessIdentity other) {
            return pid == other.pid && start_time_ticks == other.start_time_ticks;
        }
    }
}
