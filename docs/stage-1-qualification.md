# Stage 1 qualification — 0.1.0

## Results

| Check | Result |
|---|---|
| Source contract tests | Passed: three Python unittest cases |
| Declaration documentation coverage | Passed: 54/54 declarations recognized by the checker |
| Python syntax compilation | Passed (`compileall` for tests and tools) |
| XML syntax and resource path consistency | Passed as part of the source contract tests |
| Meson configure and native compilation | Not run: Meson, valac, and GTK/libadwaita development packages unavailable |
| GResource and GSettings schema compilation | Not run: GLib development tools unavailable |
| Native process model cases | Not run: build toolchain unavailable |
| CLI integration | Not run: executable not compiled |
| GTK template, activation and preference integration | Not run: executable not compiled |
| Staged installation and launcher validation | Not run: build and desktop validation tools unavailable |
| Majoris Theme / Wayland visual qualification | Not run: native Majoris session unavailable |
| Debian packaging | Not applicable at this stage; scheduled for Stage 12 |

The editing environment is Debian 13. Attempts to acquire the missing development
packages failed because DNS resolution of the Debian package servers was unavailable.
No native execution, successful build, installed result, or performance measurement
is claimed.

The Vala documentation checker tokenizes comments and string literals before scanning
the explicit declaration modifiers used in this repository and the entry point.
Python declarations are checked with `ast`. This is not a full Vala parser or a
substitute for semantic Valadoc review. Compile and validate the documentation with
the native Vala toolchain in the target environment before release.

## Reproduction on Debian 13

Install prerequisites as documented in the README, then run:

```sh
meson setup build --prefix=/usr
meson compile -C build
meson test -C build --print-errorlogs
meson test -C build --list
DESTDIR="$PWD/staging" meson install -C build
desktop-file-validate data/com.majoris.processes.desktop
```

Require these exact Meson test names and passing results (no skips for release):

- Process identity and metadata
- Desktop metadata and navigation contract
- Declaration documentation coverage
- Command-line version and argument handling
- Window navigation and preference persistence

Launch the staged application with its staged schema directory after compiling the
schemas there. Inspect the native application in a Majoris session (light and dark
appearance, sidebar navigation, keyboard access, reopening and normal/maximized
window state). Verify resource and launcher installation paths and ensure repeated
launch requests target the existing instance. Native compilation and execution must
pass before starting release qualification; static checks alone are not sufficient.
