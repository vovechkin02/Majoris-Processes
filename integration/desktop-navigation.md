# Cross-application navigation contracts

Processes delegates file and disk operations to existing applications. It does not
implement file browsing, disk modification, or arbitrary external commands.

## Majoris Files

For a running `com.majoris.files` session-bus owner, implement the standard
`org.freedesktop.FileManager1` interface at `/org/freedesktop/FileManager1`.
`ShowItems(as uris, s startup_id)` selects the requested existing item(s), and
`ShowFolders(as uris, s startup_id)` opens the requested folder(s). Both return
no values. An empty startup ID is valid. Follow the
[FileManager1 specification](https://www.freedesktop.org/wiki/Specifications/file-manager-interface/).
Processes sends one absolute local file URI. The receiver must independently validate
the URI and apply normal user permissions. No privileged action is requested.

If the preferred running owner/interface is absent, Processes calls the standard
`org.freedesktop.FileManager1` bus name, which may activate the registered file manager.
If that interface is absent, the GTK FileLauncher opens the directory instead.
A timeout or other ambiguous failure is reported rather than retrying a navigation
request that may have been accepted. Majoris Files must implement the interface to
receive the preferred request; the separate Files repository is not changed here.

## Majoris Disks — proposed Navigation1 provider

- Destination: `com.majoris.disks` (existing running session-bus application).
- Object path: `/com/majoris/disks/Navigation`.
- Interface: `com.majoris.disks.Navigation1`.
- Method: `ShowDevice(s device_path, s major_minor)`; returns `()` on acceptance.

Processes resolves the current `/sys/dev/block/<major>:<minor>/uevent` device path
before dispatch. The provider must re-resolve the pair and reject missing or mismatched
block devices, select the corresponding UDisks2 device or partition, and present its
window. A successful reply means navigation accepted, not disk manipulation. Never
perform mount, format, partition or privileged operations through this method.

If the owner or method is missing, Processes launches the installed Majoris Disks
(or GNOME Disks fallback) desktop entry without a device argument and tells the user
to select the device. It does not guess a private command line. If the method returns
an error or times out, Processes reports it instead of trying another action. This
archive implements the Processes client only; the receiver must be implemented in
Majoris Disks. It deliberately uses `NO_AUTO_START` for the optional custom interface.
