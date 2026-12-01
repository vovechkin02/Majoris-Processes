namespace Processes {
    /** Adapts desktop file-manager and storage application launch interfaces. */
    internal sealed class DesktopLauncher : Object {
        /** Returns true only for a missing bus owner, interface, object or method. */
        private static bool unavailable (Error error) {
            return error is DBusError.SERVICE_UNKNOWN || error is DBusError.NAME_HAS_NO_OWNER ||
                error is DBusError.UNKNOWN_METHOD || error is DBusError.UNKNOWN_OBJECT ||
                error is DBusError.UNKNOWN_INTERFACE;
        }

        /** Calls FileManager1 at a fixed destination; absence permits a standard fallback. */
        private static async bool file_manager (DBusConnection bus, string destination,
            string method, File file, DBusCallFlags flags) throws Error {
            try {
                Variant[] arguments = { new Variant.strv ({ file.get_uri () }),
                    new Variant.string ("") };
                yield bus.call (destination, "/org/freedesktop/FileManager1",
                    "org.freedesktop.FileManager1", method, new Variant.tuple (arguments),
                    new VariantType ("()"), flags, 2000, null);
                return true;
            } catch (Error error) {
                if (!unavailable (error)) {
                    throw error;
                }
                return false;
            }
        }

        /** Prefers a running Majoris Files implementing FileManager1; otherwise uses the default. */
        private static async bool show_file (File file, string method) throws Error {
            var bus = yield Bus.get (BusType.SESSION);
            if (yield file_manager (bus, "com.majoris.files", method, file,
                DBusCallFlags.NO_AUTO_START)) {
                return true;
            }
            return yield file_manager (bus, "org.freedesktop.FileManager1", method, file,
                DBusCallFlags.NONE);
        }

        /** Requests file selection; never retries a potentially accepted timed-out request. */
        public static async void reveal_file (Gtk.Window? parent, string path) {
            var file = File.new_for_path (path);
            try {
                if (yield show_file (file, "ShowItems")) {
                    return;
                }
                var folder = file.get_parent ();
                if (folder != null) {
                    var launcher = new Gtk.FileLauncher (folder);
                    yield launcher.launch (parent, null);
                }
            } catch (Error error) {
                show_error (parent, error.message);
            }
        }

        /** Opens a folder in a compatible file manager, with a standard launcher fallback. */
        public static async void open_folder (Gtk.Window? parent, string path) {
            var file = File.new_for_path (path);
            try {
                if (!(yield show_file (file, "ShowFolders"))) {
                    var launcher = new Gtk.FileLauncher (file);
                    yield launcher.launch (parent, null);
                }
            } catch (Error error) {
                show_error (parent, error.message);
            }
        }

        /** Shows an asynchronous navigation error as plain text. */
        private static void show_error (Gtk.Window? parent, string message) {
            var dialog = new Adw.MessageDialog (parent, "File navigation unavailable", message);
            dialog.modal = true;
            dialog.destroy_with_parent = true;
            dialog.add_response ("close", "Close");
            dialog.close_response = "close";
            dialog.present ();
        }

        /** Requests direct device navigation from the versioned Disks contract when implemented. */
        public static async string open_disks (string device, string device_number) throws Error {
            if (MountRecord.resolve_block_device (device_number) != device) {
                throw new IOError.NOT_FOUND ("Selected block device changed");
            }
            try {
                var bus = yield Bus.get (BusType.SESSION);
                yield bus.call ("com.majoris.disks", "/com/majoris/disks/Navigation",
                    "com.majoris.disks.Navigation1", "ShowDevice",
                    new Variant ("(ss)", device, device_number), new VariantType ("()"),
                    DBusCallFlags.NO_AUTO_START, 2000, null);
                return "Device navigation accepted by Disks.";
            } catch (Error error) {
                if (!unavailable (error)) {
                    throw error;
                }
            }
            AppInfo? majoris = null;
            AppInfo? gnome = null;
            foreach (var app in AppInfo.get_all ()) {
                var id = app.get_id ();
                if (id == "com.majoris.disks.desktop") {
                    majoris = app;
                } else if (id == "org.gnome.DiskUtility.desktop") {
                    gnome = app;
                }
            }
            if (majoris != null) {
                majoris.launch (null, null);
                return "Opened Disks. Select the device there; direct navigation is unavailable.";
            }
            if (gnome != null) {
                gnome.launch (null, null);
                return "Opened GNOME Disks. Select the device there.";
            }
            throw new IOError.NOT_FOUND ("No supported disk management application is installed");
        }
    }
}
