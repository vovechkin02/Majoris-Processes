namespace Processes {
    /** Resolves desktop application identities and user names without trusting command text. */
    internal sealed class ApplicationCatalog : Object {
        /** Unambiguous executable basenames mapped to desktop entries. */
        private HashTable<string, AppInfo> applications = new HashTable<string, AppInfo> (
            str_hash, str_equal);
        /** Desktop entry IDs used to resolve systemd application scope names. */
        private HashTable<string, AppInfo> desktop_ids = new HashTable<string, AppInfo> (
            str_hash, str_equal);
        /** Executables shared by multiple desktop entries cannot identify an application. */
        private HashTable<string, bool> ambiguous = new HashTable<string, bool> (str_hash, str_equal);
        /** UID display names cached for the reader lifetime. */
        private HashTable<uint, string> users = new HashTable<uint, string> (direct_hash, direct_equal);
        /** Whether the desktop catalog has been loaded. */
        private bool initialized;

        /** Resolves a user name through NSS once, with numeric fallback. */
        public string user_name (uint uid) {
            var cached = users.lookup (uid);
            if (cached != null) {
                return cached;
            }
            var entry = Native.user_name (uid);
            var name = entry != null ? entry.make_valid () : uid.to_string ();
            if (users.size () >= 8192) {
                users.remove_all ();
            }
            users.insert (uid, name);
            return name;
        }

        /** Assigns desktop identity by executable, then by validated ancestor association. */
        public void classify (ProcessSnapshot snapshot) {
            if (!initialized) {
                load ();
            }
            snapshot.samples.foreach ((pid, sample) => {
                var app = from_scope (sample.cgroup);
                if (app == null && sample.executable != "") {
                    app = applications.lookup (Path.get_basename (sample.executable));
                }
                if (app != null) {
                    sample.app_id = app.get_id () ?? "";
                    sample.app_name = app.get_display_name ();
                    sample.app_icon = app.get_icon ();
                }
            });
            // A negative memo entry also terminates future walks through the same chain.
            var resolved = new HashTable<int, bool> (direct_hash, direct_equal);
            snapshot.samples.foreach ((pid, sample) => {
                if (sample.app_id != "" || resolved.contains (pid)) {
                    return;
                }
                var chain = new Queue<ProcessSample> ();
                ProcessSample? node = sample;
                while (node != null && node.record.uid == sample.record.uid &&
                    node.app_id == "" && !resolved.contains (node.record.identity.pid)) {
                    chain.push_tail (node);
                    node = snapshot.parent_of (node);
                }
                while (!chain.is_empty ()) {
                    var child = chain.pop_head ();
                    if (node != null && node.record.uid == sample.record.uid && node.app_id != "") {
                        child.app_id = node.app_id;
                        child.app_name = node.app_name;
                        child.app_icon = node.app_icon;
                    }
                    resolved.insert (child.record.identity.pid, true);
                }
            });
        }

        /** Resolves common systemd app scope/service names using exact desktop IDs. */
        private AppInfo? from_scope (string path) {
            foreach (var segment in path.split ("/")) {
                if (!segment.has_prefix ("app-")) {
                    continue;
                }
                var name = segment.substring (4);
                if (name.has_prefix ("gnome-")) {
                    name = name.substring (6);
                } else if (name.has_prefix ("flatpak-")) {
                    name = name.substring (8);
                }
                int boundary = -1;
                if (name.has_suffix (".scope")) {
                    boundary = name.last_index_of_char ('-');
                } else if (name.has_suffix (".service")) {
                    boundary = name.index_of_char ('@');
                }
                if (boundary > 0) {
                    var id = name.substring (0, boundary).replace ("\\x2d", "-");
                    var app = desktop_ids.lookup (id + ".desktop");
                    if (app != null) {
                        return app;
                    }
                }
            }
            return null;
        }

        /** Builds a conservative index, excluding ambiguous desktop launcher executables. */
        private void load () {
            initialized = true;
            foreach (var app in AppInfo.get_all ()) {
                if (!app.should_show () || app.get_id () == null) {
                    continue;
                }
                var id = app.get_id ();
                if (id != null) {
                    desktop_ids.insert (id, app);
                }
                var name = Path.get_basename (app.get_executable ());
                if (name == "" || ambiguous.contains (name)) {
                    continue;
                }
                if (applications.contains (name)) {
                    applications.remove (name);
                    ambiguous.insert (name, true);
                } else {
                    applications.insert (name, app);
                }
            }
        }
    }
}
