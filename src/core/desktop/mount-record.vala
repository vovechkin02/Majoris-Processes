namespace Processes {
    /** Represents one mount in the current process mount namespace. */
    internal sealed class MountRecord : Object {
        /** Kernel mount identifier, unique while this mount remains present. */
        public string id { get; private set; }
        /** Kernel major:minor pair; virtual file systems may have no block device. */
        public string device_number { get; private set; }
        /** Decoded source name or device path. */
        public string source { get; private set; }
        /** Decoded absolute mount path. */
        public string path { get; private set; }
        /** Kernel file system type. */
        public string kind { get; private set; }
        /** Mount option state; independent of underlying superblock permissions. */
        public bool read_only { get; private set; }
        /** Whether this entry is normally hidden from the storage overview. */
        public bool hidden { get; private set; }

        /** Total bytes, or -1 when no validated observation exists. */
        public double total_bytes { get; private set; default = -1; }
        /** Used bytes from the filesystem provider. */
        public double used_bytes { get; private set; default = -1; }
        /** Bytes available to the caller as reported by GIO. */
        public double available_bytes { get; private set; default = -1; }

        /** Wall-clock time of the last successful capacity query, zero when never measured. */
        public int64 measured_at { get; private set; }

        /** Retains a previous observation only after the caller verifies mount identity. */
        public void restore_capacity (MountRecord previous) {
            if (!matches (previous)) {
                return;
            }
            total_bytes = previous.total_bytes;
            used_bytes = previous.used_bytes;
            available_bytes = previous.available_bytes;
            measured_at = previous.measured_at;
        }

        /** Restricts automatic I/O to known local filesystem implementations. */
        public bool supports_automatic_capacity () {
            string[] local = { "ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "vfat",
                "exfat", "ntfs3", "jfs", "nilfs2", "reiserfs", "bcachefs", "tmpfs" };
            return kind in local && !hidden;
        }

        /** Stores one filesystem observation without confusing absent attributes with zero. */
        public void update_capacity (FileInfo info) {
            measured_at = get_real_time () / 1000000;
            total_bytes = info.has_attribute ("filesystem::size") ?
                (double) info.get_attribute_uint64 ("filesystem::size") : -1;
            used_bytes = info.has_attribute ("filesystem::used") ?
                (double) info.get_attribute_uint64 ("filesystem::used") : -1;
            available_bytes = info.has_attribute ("filesystem::free") ?
                (double) info.get_attribute_uint64 ("filesystem::free") : -1;
        }

        /** Returns total unallocated bytes only for a valid total and used pair. */
        public double free_bytes () {
            return total_bytes >= 0 && used_bytes >= 0 && used_bytes <= total_bytes ?
                total_bytes - used_bytes : -1;
        }

        /** Returns normalized usage, or -1 for missing and inconsistent values. */
        public double usage_fraction () {
            return total_bytes > 0 && free_bytes () >= 0 ? used_bytes / total_bytes : -1;
        }

        /** Constructs one immutable mount record from validated fields. */
        private MountRecord (string id, string device_number, string source, string path,
            string kind, bool read_only) {
            this.id = id;
            this.device_number = device_number;
            this.source = source;
            this.path = path;
            this.kind = kind;
            this.read_only = read_only;
            string[] hidden_types = { "proc", "sysfs", "devpts", "cgroup", "cgroup2", "tmpfs",
                "devtmpfs", "securityfs", "debugfs", "tracefs", "pstore", "mqueue", "hugetlbfs",
                "configfs", "fusectl", "bpf", "autofs", "binfmt_misc", "nsfs", "rpc_pipefs" };
            hidden = kind in hidden_types;
        }

        /** Decodes only the four octal escapes defined for mountinfo fields. */
        internal static string decode (string value) {
            return value.replace ("\\040", " ").replace ("\\011", "\t")
                .replace ("\\012", "\n").replace ("\\134", "\\");
        }

        /** Parses mountinfo around its optional-field separator, rejecting malformed records. */
        public static MountRecord? parse (string line) {
            var separator = line.index_of (" - ");
            if (separator < 0) {
                return null;
            }
            var left = line.substring (0, separator).split (" ");
            var right = line.substring (separator + 3).split (" ");
            int mount_id = 0;
            var pair = left.length > 2 ? left[2].split (":") : new string[0];
            uint major_number = 0;
            uint minor_number = 0;
            if (left.length < 6 || right.length < 3 ||
                !int.try_parse (left[0], out mount_id) || mount_id <= 0 || pair.length != 2 ||
                !uint.try_parse (pair[0], out major_number) ||
                !uint.try_parse (pair[1], out minor_number) || right[0] == "") {
                return null;
            }
            var path = decode (left[4]);
            if (!Path.is_absolute (path)) {
                return null;
            }
            return new MountRecord (left[0], "%u:%u".printf (major_number, minor_number),
                decode (right[1]), path, right[0], "ro" in left[5].split (","));
        }

        /** Checks a mount's identity again before measuring or opening it. */
        public bool matches (MountRecord other) {
            return id == other.id && path == other.path && device_number == other.device_number &&
                kind == other.kind && source == other.source;
        }

        /** Reads the current kernel mount table without touching mounted file systems. */
        public static GenericArray<MountRecord> read_all () throws Error {
            string text;
            FileUtils.get_contents ("/proc/self/mountinfo", out text);
            var records = new GenericArray<MountRecord> ();
            foreach (var line in text.split ("\n")) {
                var record = parse (line);
                if (record != null) {
                    records.add (record);
                }
                if (records.length >= 8192) {
                    throw new IOError.NO_SPACE ("Mount table exceeds the supported record limit");
                }
            }
            return records;
        }

        /** Returns whether the selected mount still occupies the same mount path. */
        public bool is_current () throws Error {
            var records = read_all ();
            MountRecord? visible = null;
            for (uint index = 0; index < records.length; index++) {
                var record = records.get (index);
                if (record.path == path) {
                    // Conservatively reject stacked mount points instead of measuring the wrong mount.
                    if (visible != null) {
                        return false;
                    }
                    visible = record;
                }
            }
            return visible != null && matches (visible);
        }

        /** Resolves a local block device from the kernel's sysfs major:minor identity. */
        public string? block_device () {
            return resolve_block_device (device_number);
        }

        /** Resolves only the kernel-reported device name; never interpolates a shell command. */
        public static string? resolve_block_device (string number) {
            var pair = number.split (":");
            uint major_number = 0;
            uint minor_number = 0;
            if (pair.length != 2 || !uint.try_parse (pair[0], out major_number) ||
                !uint.try_parse (pair[1], out minor_number)) {
                return null;
            }
            try {
                string text;
                FileUtils.get_contents ("/sys/dev/block/%u:%u/uevent".printf (
                    major_number, minor_number), out text);
                foreach (var line in text.split ("\n")) {
                    if (line.has_prefix ("DEVNAME=")) {
                        var name = line.substring (8);
                        if (name != "" && !name.contains ("/") && name != "." && name != "..") {
                            var device = "/dev/" + name;
                            return FileUtils.test (device, FileTest.EXISTS) ? device : null;
                        }
                    }
                }
            } catch (FileError error) {
                return null;
            }
            return null;
        }
    }
}
