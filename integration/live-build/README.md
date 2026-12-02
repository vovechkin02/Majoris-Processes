# Majoris ISO integration

Processes uses the local binary package facility in Debian live-build. The actual
Majoris ISO builder repository was not supplied, so this integration is a
standalone staging adapter, not a modification of the existing builder hooks.
It does not remove GNOME System Monitor or any desktop dependencies.

Build and qualify the application on Debian 13 first (see
[release engineering](../../docs/release-engineering.md)). After the owner has
approved licensing and the build has passed the release gates, stage the trusted
binary packages into the configured ISO builder tree (core plus desktop for a consumer ISO):

```sh
python3 -B tools/stage_iso.py /path/to/majoris-processes-core_0.29.0_amd64.deb \
    /path/to/majoris-iso-builder --architecture amd64 --sha256 TRUSTED_CORE_SHA256
python3 -B tools/stage_iso.py /path/to/majoris-processes_0.29.0_amd64.deb \
    /path/to/majoris-iso-builder --architecture amd64 --sha256 TRUSTED_DESKTOP_SHA256
```

Replace each `TRUSTED_*_SHA256` with its respective digest recorded by the trusted build, not a
checksum obtained from the same untrusted download. The tool validates package
name, version, architecture, required paths, privilege modes and configured
service paths, then places the artifact in `config/packages.chroot/`. Existing
conflicting Processes packages are rejected. It does not build the ISO, enable
services or write the user's system settings.

Run the normal Majoris ISO builder after staging. No network clone or custom
root chroot build hook is needed. The Debian Live Manual describes this local
package workflow: <https://live-team.pages.debian.net/live-manual/html/live-manual/customizing-package-installation.en.html>.

After the ISO is built, boot it in both supported BIOS and UEFI configurations.
Verify `dpkg-query -W majoris-processes`, `majoris-processes --version`, the Home
menu entry, application launch, schema and resource behavior, package integrity,
optional shell activation, and opt-in history and background monitoring defaults.
Use `python3 -B tools/check_package.py --root / --package majoris-processes-core
--package majoris-processes` (as one command) from a checkout for installed payload
checks. For headless images, stage core and CLI, with the optional system monitor
and accounting packages only if needed. Test shortcut conflicts and direct Files/Disks navigation against
the receiving implementations. On installed systems, repeat launch and opt-in
checks after reboot. Preserve GNOME System Monitor until the replacement is
qualified; never purge GNOME session packages as part of installing Processes.
