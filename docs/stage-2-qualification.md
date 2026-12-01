# Stage 2 qualification — 0.2.0

## Scope and actual checks

| Area | Result |
|---|---|
| Native C helper and bridge | Compiled with GCC `-std=gnu11 -Wall -Wextra -Werror` |
| Native integration | 5 cases passed using disposable child processes |
| Source contract tests | 5 cases passed |
| Documentation coverage | Source checker passed for Vala, Python and focused C declarations |
| XML and Python syntax | Parsed successfully |
| Archive integrity | Verified after packaging |
| Meson configuration and Vala compilation | Not run: toolchain unavailable |
| Vala headless process model and sampling tests | Not run: compiler unavailable |
| CLI and GTK integration | Not run: compiler/GTK development environment unavailable |
| Installed Polkit authorization | Not run: no installed authentication agent/policy |
| Large-process-count profiling | Not run |

The container is Debian 13 but has no Meson, valac, GLib development headers or GTK4 /
libadwaita development files. An apt update retry could not resolve the package mirror.
Native C compilation and execution were possible because GCC and libc headers exist.
This is an implementation archive, not a fully qualified release. The original project
had no license; none has been assigned without the owner's approval.

## Implemented Stage 2 behavior

- Procfs enumeration, real UID/name, state, executable and bounded arguments, CPU and
  I/O deltas, memory RSS, nice and affinity; process lifetime validation.
- Application groups, background/system categories, process tree, flat view, search,
  four scope filters, multi-selection, configurable and reorderable columns, sorting.
- Confirmed terminate, force-stop, suspend, resume and observed process-tree termination
  with pidfd; optional permission-denied authorization through a restricted helper.
- Main-thread priority and CPU affinity changes; efficiency mode uses SCHED_IDLE and
  can request SCHED_OTHER restoration, which may be denied by the kernel.
- Unprivileged run-new-task, open executable directory, basic process information.
- Worker sampling, cancel/generation guard, no fabricated resource measurements.

## Remaining limitations and planned dependencies

- GPU, per-process network and energy columns show unavailable until Stages 4 and 9
  and their Linux accounting providers are implemented. CPU/memory totals are live;
  other host utilization headers, chart views and resource heat-map styling depend
  on the later performance work and shared theme.
- Application grouping is a best-effort Linux desktop/cgroup heuristic. GUI
  responsiveness detection, switch-to-window and safe application restart require
  desktop-shell integration (Stage 11). Package identification, advanced process
  properties and service navigation belong to Stages 5 and 6.
- Main-thread scheduling changes are not atomic with lifetime validation, are not
  elevated and are not whole-thread-group operations. The kernel does not expose
  equivalent pidfd-based scheduling setters. Signal actions do use pidfds and never
  fall back to `kill(pid)`; observed descendants may exit or spawn new children.
- App and category RSS sums are not unique memory; CPU and I/O deltas use the actual
  sampled counters; unavailable and partial readings remain explicit. The application
  does not attempt to derive per-process network bytes from `/proc/net`.
- Selection and visible expansion state are restored on refresh; persistence of
  process column preferences and graph settings is scheduled for later work. GTK
  refresh smoothness and scroll continuity must be tested on the real desktop.

## Reproduce checks on Debian 13

```sh
sudo apt install build-essential meson ninja-build valac libglib2.0-dev \
  libgtk-4-dev libadwaita-1-dev python3 xvfb xauth dbus-daemon polkitd pkexec
meson setup build --prefix=/usr
meson compile -C build
meson test -C build --print-errorlogs
GSETTINGS_SCHEMA_DIR="$PWD/build/data" ./build/src/majoris-processes
```

After successful build, install to a trusted root-owned system prefix and verify
Polkit denial/cancellation/authorization with disposable test processes under a
separate user, not real system services. Verify that the GUI stays unprivileged,
that the helper refuses invalid operations, and that canceled authorization does
not signal a process. Do not treat a skipped GUI test or untested administrator
path as a pass.

The independent native tests can also run without GTK or Meson:

```sh
cc -Wall -Wextra -Werror -std=gnu11 native/process-native.c \
  native/process-action-helper.c -o /tmp/processes-action-test
cc -shared -fPIC -Wall -Wextra -Werror -std=gnu11 native/process-native.c \
  -o /tmp/libprocesses-native-test.so
python3 tests/integration/test_native_actions.py /tmp/processes-action-test \
  /tmp/libprocesses-native-test.so
python3 tests/unit/test_source_contract.py
python3 tools/check_documentation.py
```
