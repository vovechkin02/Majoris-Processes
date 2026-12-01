namespace Processes {
    /** Resolves local Debian executable ownership in bounded batches on collection workers. */
    internal sealed class PackageCatalog : Object {
        /** Maximum newly queried paths per refresh. */
        private const uint BATCH_SIZE = 64;
        /** Cached exact path ownership, including negative results. */
        private HashTable<string, string> owners = new HashTable<string, string> (str_hash, str_equal);
        /** Deadline for clearing ownership results after package updates. */
        private int64 expires_us;

        /** Rejects glob syntax, control characters, deleted files and nonlocal paths. */
        public static bool valid_path (string path) {
            return Path.is_absolute (path) && path.length <= 4096 &&
                !path.contains ("*") && !path.contains ("?") && !path.contains ("[") &&
                !path.contains ("\\") && !path.contains ("\n") && !path.contains ("\r") &&
                !path.contains ("\t") &&
                !path.has_suffix (" (deleted)");
        }

        /** Runs an exact-path batch, retaining only unambiguous package ownership lines. */
        public void resolve (string[] paths, Cancellable request) throws Error {
            if (get_monotonic_time () >= expires_us || owners.size () > 4096) {
                owners.remove_all ();
                expires_us = get_monotonic_time () + 60000000;
            }
            string[] args = { "/usr/bin/dpkg-query", "-S", "--" };
            var requested = new HashTable<string, bool> (str_hash, str_equal);
            foreach (var path in paths) {
                if (valid_path (path) && !owners.contains (path) && !requested.contains (path)) {
                    requested.insert (path, true);
                    args += path;
                    if (requested.size () >= BATCH_SIZE) {
                        break;
                    }
                }
            }
            if (requested.size () == 0) {
                return;
            }
            bool successful;
            var output = run_query (args, 1048576, request, out successful);
            requested.foreach ((path, unused) => {
                owners.insert (path, "");
            });
            if (output == "") {
                return;
            }
            var ambiguous = new HashTable<string, bool> (str_hash, str_equal);
            foreach (var line in output.split ("\n")) {
                int separator = line.index_of (": ");
                if (separator <= 0) {
                    continue;
                }
                var package = line.substring (0, separator);
                var path = line.substring (separator + 2);
                if (!requested.contains (path)) {
                    continue;
                }
                if (!valid_package (package)) {
                    ambiguous.insert (path, true);
                    continue;
                }
                var previous = owners.lookup (path);
                if (previous != null && previous != "" && previous != package) {
                    ambiguous.insert (path, true);
                }
                owners.insert (path, package);
            }
            ambiguous.foreach ((path, unused) => {
                owners.insert (path, "");
            });
        }

        /** Recognizes one Debian package identifier, optionally architecture-qualified. */
        private static bool valid_package (string package) {
            return Regex.match_simple ("^[a-z0-9][a-z0-9+.-]*(?::[a-z0-9-]+)?$", package);
        }

        /** Returns exact observed ownership, never guessing from the executable name. */
        public string lookup (string path) {
            return owners.lookup (path) ?? "";
        }

        /** Returns Debian's installed Maintainer field, not a verified software publisher. */
        public static string maintainer (string package, Cancellable request) throws Error {
            if (!valid_package (package)) {
                return "";
            }
            string[] args = { "/usr/bin/dpkg-query", "-W", "-f=${Maintainer}", "--", package };
            bool successful;
            var output = run_query (args, 4096, request, out successful);
            return successful ? output.strip () : "";
        }

        /** Reads bounded dpkg output without a shell; cancels and reaps interrupted children. */
        private static string run_query (string[] args, int maximum, Cancellable request,
            out bool successful) throws Error {
            successful = false;
            request.set_error_if_cancelled ();
            var launcher = new SubprocessLauncher (SubprocessFlags.STDOUT_PIPE |
                SubprocessFlags.STDERR_SILENCE);
            launcher.setenv ("LC_ALL", "C", true);
            launcher.unsetenv ("DPKG_ADMINDIR");
            launcher.unsetenv ("DPKG_ROOT");
            var child = launcher.spawnv (args);
            var text = new StringBuilder ();
            bool finished = false;
            try {
                var stream = child.get_stdout_pipe ();
                int remaining = maximum;
                while (remaining > 0) {
                    var block = stream.read_bytes (int.min (remaining, 8192), request);
                    unowned uint8[]? bytes = block.get_data ();
                    if (bytes == null || bytes.length == 0) {
                        child.wait (request);
                        finished = true;
                        successful = child.get_successful ();
                        return text.str.make_valid ();
                    }
                    foreach (var byte_value in bytes) {
                        if (byte_value == 0) {
                            throw new IOError.INVALID_DATA ("Invalid package query output");
                        }
                        text.append_c ((char) byte_value);
                    }
                    remaining -= bytes.length;
                }
                throw new IOError.NO_SPACE ("Package query output exceeded its limit");
            } finally {
                if (!finished) {
                    child.force_exit ();
                    try {
                        child.wait (null);
                    } catch (Error error) {
                        warning ("Unable to reap package query: %s", error.message);
                    }
                }
            }
        }

        /** Restricts host package attribution to processes sharing the host mount and root view. */
        public static bool local_process (string path) {
            try {
                return FileUtils.read_link (path + "/ns/mnt") ==
                    FileUtils.read_link ("/proc/self/ns/mnt") &&
                    FileUtils.read_link (path + "/root") == "/";
            } catch (FileError error) {
                return false;
            }
        }
    }
}
