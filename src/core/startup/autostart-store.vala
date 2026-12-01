namespace Processes {
    /** Resolves XDG autostart precedence and writes only current-user overrides. */
    internal sealed class AutostartStore : Object {
        /** Desktop file group required by the freedesktop specification. */
        private const string GROUP = "Desktop Entry";
        /** Limits individual entry reads to one MiB. */
        private const size_t MAX_BYTES = 1048576;
        /** Limits enumeration work and retained entries. */
        private const uint MAX_FILES = 4096;
        /** User directory followed by system directories in precedence order. */
        private string[] directories;
        /** Desktop identifiers used by OnlyShowIn and NotShowIn. */
        private string[] desktops;

        /** Accepts explicit paths for isolated tests, otherwise uses the XDG environment. */
        public AutostartStore (string? user_dir = null, string[]? system_dirs = null,
                               string? desktop = null) {
            var config_home = Environment.get_user_config_dir ();
            if (!Path.is_absolute (config_home)) {
                config_home = Path.build_filename (Environment.get_home_dir (), ".config");
            }
            directories = { user_dir ?? Path.build_filename (config_home, "autostart") };
            if (system_dirs == null) {
                foreach (var dir in Environment.get_system_config_dirs ()) {
                    if (Path.is_absolute (dir)) {
                        directories += Path.build_filename (dir, "autostart");
                    }
                }
            } else {
                foreach (var dir in system_dirs) {
                    if (Path.is_absolute (dir)) {
                        directories += dir;
                    }
                }
            }
            var current_desktop = desktop ?? Environment.get_variable ("XDG_CURRENT_DESKTOP") ?? "";
            desktops = current_desktop.split (":");
        }

        /** Loads a bounded regular file and checks that its ETag did not change during reading. */
        private string read_entry (File file, Cancellable request, out string etag) throws Error {
            var before = file.query_info ("standard::type,etag::value", FileQueryInfoFlags.NONE,
                request);
            if (before.get_file_type () != FileType.REGULAR) {
                throw new IOError.INVALID_DATA ("Not a regular desktop file");
            }
            var stream = file.read (request);
            var data = new StringBuilder ();
            size_t remaining = MAX_BYTES;
            while (remaining > 0) {
                var block = stream.read_bytes (remaining > 16384 ? 16384 : remaining, request);
                unowned uint8[]? bytes = block.get_data ();
                if (bytes == null || bytes.length == 0) {
                    break;
                }
                foreach (var byte_value in bytes) {
                    if (byte_value == 0) {
                        throw new IOError.INVALID_DATA ("Desktop entry contains a NUL byte");
                    }
                    data.append_c ((char) byte_value);
                }
                remaining -= bytes.length;
            }
            if (remaining == 0 && stream.read_bytes (1, request).get_size () > 0) {
                throw new IOError.NO_SPACE ("Desktop entry exceeds the size limit");
            }
            stream.close (request);
            var after = file.query_info ("etag::value", FileQueryInfoFlags.NONE, request);
            etag = after.get_etag () ?? "";
            if (etag == "" || etag != before.get_etag ()) {
                throw new IOError.BUSY ("Desktop entry changed during reading");
            }
            var text = data.str;
            if (!text.validate ()) {
                throw new IOError.INVALID_DATA ("Desktop entry is not UTF-8");
            }
            return text;
        }

        /** Reads an optional key while retaining strict parsing for control flags. */
        private static string text (KeyFile keys, string key) throws Error {
            return keys.has_key (GROUP, key) ? keys.get_string (GROUP, key) : "";
        }

        /** Interprets a missing boolean as the caller's documented default. */
        private static bool flag (KeyFile keys, string key, bool fallback) throws Error {
            return keys.has_key (GROUP, key) ? keys.get_boolean (GROUP, key) : fallback;
        }

        /** Tests exact desktop identifiers, without substring or case-insensitive matching. */
        private bool matches_desktop (string[] allowed) {
            foreach (var name in desktops) {
                if (name != "" && name in allowed) {
                    return true;
                }
            }
            return false;
        }

        /** Parses a desktop entry without launching it or interpreting its command as shell code. */
        public void decode (StartupRecord record) throws Error {
            var keys = new KeyFile ();
            keys.load_from_data (record.contents, record.contents.length,
                KeyFileFlags.KEEP_COMMENTS | KeyFileFlags.KEEP_TRANSLATIONS);
            record.disabled = flag (keys, "Hidden", false) ||
                !flag (keys, "X-GNOME-Autostart-enabled", true);
            record.command = text (keys, "Exec");
            record.publisher = text (keys, "X-Majoris-Publisher");
            if (keys.has_key (GROUP, "Name")) {
                record.name = keys.get_locale_string (GROUP, "Name", null);
            }
            if (record.disabled) {
                record.status = "Disabled";
            } else if (text (keys, "Type") != "Application" || record.command == "") {
                record.status = "Invalid or unsupported entry";
                return;
            } else if (keys.has_key (GROUP, "OnlyShowIn") &&
                keys.has_key (GROUP, "NotShowIn")) {
                record.status = "Conflicting desktop restrictions";
                return;
            } else if ((keys.has_key (GROUP, "OnlyShowIn") && !matches_desktop (
                keys.get_string_list (GROUP, "OnlyShowIn"))) ||
                (keys.has_key (GROUP, "NotShowIn") && matches_desktop (
                keys.get_string_list (GROUP, "NotShowIn")))) {
                record.status = "Other desktop";
            } else if (text (keys, "TryExec") != "" &&
                resolve_executable (text (keys, "TryExec")) == null) {
                record.status = "Executable unavailable";
            } else if (text (keys, "AutostartCondition") != "" ||
                text (keys, "X-GNOME-Autostart-Phase") != "" ||
                flag (keys, "X-systemd-skip", false)) {
                record.status = "Enabled (desktop-dependent)";
            } else {
                record.status = "Enabled";
            }
            record.valid = true;
        }

        /** Resolves a program name or absolute executable; rejects directories and relative paths. */
        public static string? resolve_executable (string program) {
            if (program == "" || (!Path.is_absolute (program) && program.contains ("/"))) {
                return null;
            }
            string? path = Path.is_absolute (program) ? program :
                Environment.find_program_in_path (program);
            if (path == null || !FileUtils.test (path, FileTest.IS_REGULAR) ||
                !FileUtils.test (path, FileTest.IS_EXECUTABLE)) {
                return null;
            }
            return path;
        }

        /** Returns a best-effort executable location from the first Exec token only. */
        public static string? executable (string command) {
            try {
                string[] argv;
                Shell.parse_argv (command, out argv);
                if (argv.length > 0 && !argv[0].contains ("%")) {
                    return resolve_executable (argv[0]);
                }
            } catch (Error error) {
                return null;
            }
            return null;
        }

        /** Validates filename boundaries before constructing a user-local destination. */
        private static bool safe_id (string id) {
            return id.has_suffix (".desktop") && id.length > 8 && id.length <= 255 &&
                id.validate () && !id.contains ("/") && !id.has_prefix (".");
        }

        /** Enumerates effective entries; malformed higher-priority files still mask lower ones. */
        public StartupSnapshot collect (Cancellable request) throws Error {
            var result = new StartupSnapshot ();
            var seen = new HashTable<string, StartupRecord> (str_hash, str_equal);
            uint visited = 0;
            for (uint index = 0; index < directories.length; index++) {
                request.set_error_if_cancelled ();
                var directory = File.new_for_path (directories[index]);
                try {
                    var entries = directory.enumerate_children ("standard::name",
                        FileQueryInfoFlags.NOFOLLOW_SYMLINKS, request);
                    FileInfo? info;
                    while ((info = entries.next_file (request)) != null) {
                        if (++visited > MAX_FILES) {
                            throw new IOError.NO_SPACE (
                                "Autostart inventory exceeds the entry limit");
                        }
                        var id = info.get_name ();
                        if (!safe_id (id)) {
                            continue;
                        }
                        var existing = seen.lookup (id);
                        if (existing != null) {
                            if (existing.path != directory.get_child (id).get_path ()) {
                                existing.has_fallback = true;
                            }
                            continue;
                        }
                        var record = new StartupRecord (id);
                        var file = directory.get_child (id);
                        record.path = file.get_path ();
                        record.user_local = index == 0;
                        seen.insert (id, record);
                        result.records.append (record);
                        try {
                            string etag;
                            record.contents = read_entry (file, request, out etag);
                            record.etag = etag;
                            record.digest = Checksum.compute_for_string (ChecksumType.SHA256,
                                record.contents);
                            decode (record);
                        } catch (Error error) {
                            request.set_error_if_cancelled ();
                            record.status = "Unreadable or invalid";
                            result.warn (id + ": " + error.message);
                        }
                    }
                    entries.close (request);
                } catch (IOError.NOT_FOUND error) {
                    // Absent XDG directories are normal.
                    continue;
                } catch (Error error) {
                    request.set_error_if_cancelled ();
                    // Never expose lower-precedence entries when a higher directory is unreadable.
                    throw error;
                }
            }
            return result;
        }

        /** Ensures a mutation still refers to the same effective file and contents. */
        private StartupRecord revalidate (StartupRecord target, Cancellable request) throws Error {
            var inventory = collect (request);
            for (uint index = 0; index < inventory.records.get_n_items (); index++) {
                var record = (StartupRecord) inventory.records.get_item (index);
                if (record.id == target.id && record.path == target.path &&
                    record.digest != "" && record.digest == target.digest &&
                    record.etag == target.etag) {
                    return record;
                }
            }
            throw new IOError.BUSY ("Startup configuration changed; refresh and try again");
        }

        /** Builds the destination under a real user autostart directory, never a system path. */
        private File destination (string id, Cancellable request) throws Error {
            if (!safe_id (id) || !Path.is_absolute (directories[0])) {
                throw new IOError.INVALID_ARGUMENT ("Invalid autostart destination");
            }
            var directory = File.new_for_path (directories[0]);
            try {
                directory.make_directory_with_parents (request);
            } catch (IOError.EXISTS error) {
                // The existing directory is checked below without following a final symlink.
            }
            var info = directory.query_info ("standard::type", FileQueryInfoFlags.NOFOLLOW_SYMLINKS,
                request);
            if (info.get_file_type () != FileType.DIRECTORY) {
                throw new IOError.PERMISSION_DENIED ("Autostart directory is not a real directory");
            }
            return directory.get_child (id);
        }

        /** Rejects symlink destinations before replacement or removal. */
        private void require_regular (File file, Cancellable request) throws Error {
            var info = file.query_info ("standard::type", FileQueryInfoFlags.NOFOLLOW_SYMLINKS,
                request);
            if (info.get_file_type () != FileType.REGULAR) {
                throw new IOError.PERMISSION_DENIED ("Only regular user files can be changed");
            }
        }

        /** Saves an existing file by ETag, or publishes a new file without replacing a raced entry. */
        private void write (File file, string contents, string? etag, Cancellable request)
            throws Error {
            if (contents.length > MAX_BYTES) {
                throw new IOError.NO_SPACE ("Desktop entry exceeds the size limit");
            }
            if (etag != null) {
                require_regular (file, request);
                string? new_etag;
                file.replace_contents (contents.data, etag, false,
                    FileCreateFlags.PRIVATE | FileCreateFlags.REPLACE_DESTINATION,
                    out new_etag, request);
                return;
            }
            var parent = file.get_parent ();
            if (parent == null) {
                throw new IOError.INVALID_ARGUMENT ("Autostart destination has no parent");
            }
            var temporary = parent.get_child (".processes-" + Uuid.string_random ());
            var stream = temporary.create (FileCreateFlags.PRIVATE, request);
            try {
                size_t written;
                stream.write_all (contents.data, out written, request);
                stream.close (request);
                temporary.move (file, FileCopyFlags.NOFOLLOW_SYMLINKS, request, null);
            } finally {
                try {
                    stream.close (null);
                    temporary.delete (null);
                } catch (IOError.NOT_FOUND error) {
                    // Successful publication already removed the temporary path.
                } catch (Error error) {
                    warning ("Autostart temporary file cleanup failed: %s", error.message);
                }
            }
        }

        /** Creates or edits a desktop entry, preserving unrelated existing keys and translations. */
        public void save (StartupRecord? target, string name, string command, Cancellable request)
            throws Error {
            if (name.strip () == "" || command.strip () == "" || name.length > 1024 ||
                command.length > 16384 || name.contains ("\n") || command.contains ("\n") ||
                executable (command) == null) {
                throw new IOError.INVALID_ARGUMENT (
                    "Enter a name and a valid installed executable command");
            }
            var keys = new KeyFile ();
            string id = "processes-" + Uuid.string_random () + ".desktop";
            string? etag = null;
            if (target != null) {
                var current = revalidate (target, request);
                if (!current.valid) {
                    throw new IOError.INVALID_DATA ("Cannot edit an invalid entry");
                }
                id = current.id;
                keys.load_from_data (current.contents, current.contents.length,
                    KeyFileFlags.KEEP_COMMENTS | KeyFileFlags.KEEP_TRANSLATIONS);
                etag = current.user_local ? current.etag : null;
            }
            keys.set_string (GROUP, "Type", "Application");
            keys.set_string (GROUP, "Name", name.strip ());
            keys.set_string (GROUP, "Exec", command.strip ());
            // Preserve the semantics of explicitly D-Bus-activated existing desktop entries.
            write (destination (id, request), keys.to_data (), etag, request);
        }

        /** Changes the user's effective enablement, preserving all other desktop-entry keys. */
        public void set_enabled (StartupRecord target, bool enabled, Cancellable request)
            throws Error {
            var current = revalidate (target, request);
            if (!current.valid) {
                throw new IOError.INVALID_DATA ("Cannot change an invalid entry");
            }
            var keys = new KeyFile ();
            keys.load_from_data (current.contents, current.contents.length,
                KeyFileFlags.KEEP_COMMENTS | KeyFileFlags.KEEP_TRANSLATIONS);
            if (enabled && (text (keys, "Type") != "Application" || text (keys, "Exec") == "")) {
                throw new IOError.INVALID_DATA (
                    "Remove the hidden override to restore its original entry");
            }
            keys.set_boolean (GROUP, "Hidden", !enabled);
            if (keys.has_key (GROUP, "X-GNOME-Autostart-enabled")) {
                keys.set_boolean (GROUP, "X-GNOME-Autostart-enabled", enabled);
            }
            write (destination (current.id, request), keys.to_data (),
                current.user_local ? current.etag : null, request);
        }

        /** Removes only a verified user-local file; a lower-priority entry may become effective. */
        public void remove (StartupRecord target, Cancellable request) throws Error {
            var current = revalidate (target, request);
            if (!current.user_local) {
                throw new IOError.PERMISSION_DENIED ("System-wide entries cannot be removed");
            }
            var file = destination (current.id, request);
            require_regular (file, request);
            file.delete (request);
        }
    }
}
