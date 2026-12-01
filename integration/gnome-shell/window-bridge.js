import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {matchingWindows, restartCandidate, startTicks} from './window-model.js';

/** Session-local compositor contract. No arbitrary command, signal, or window ID is accepted. */
const INTERFACE = `<node><interface name="com.majoris.processes.Windows1">
  <method name="ListWindows"><arg type="a(isss)" direction="out"/></method>
  <method name="Activate"><arg type="i" direction="in"/><arg type="s" direction="in"/>
    <arg type="s" direction="out"/></method>
  <method name="Restart"><arg type="i" direction="in"/><arg type="s" direction="in"/>
    <arg type="s" direction="out"/></method>
</interface></node>`;

/** Reads a live procfs identity, distinguishing absence from an unreadable file. */
function readIdentity(pid) {
    try {
        const [, contents] = GLib.file_get_contents(`/proc/${pid}/stat`);
        return {ticks: startTicks(new TextDecoder().decode(contents), pid), absent: false};
    } catch (error) {
        return {ticks: null, absent: error.matches?.(GLib.FileError, GLib.FileError.NOENT) === true};
    }
}

/** Owns compositor observations and one bounded, cooperative restart operation. */
export class WindowBridge {
    /** Exports the bridge on the existing Shell bus connection. */
    constructor() {
        this._object = Gio.DBusExportedObject.wrapJSObject(INTERFACE, this);
        this._object.export(Gio.DBus.session, '/com/majoris/processes/Windows');
        this._request = new Gio.Cancellable();
        this._pending = null;
        this._active = true;
    }

    /** Collects current managed windows, using Shell's actual application association. */
    _records() {
        const tracker = Shell.WindowTracker.get_default();
        const records = [];
        const identities = new Map();
        for (const actor of global.get_window_actors().slice(0, 2048)) {
            const window = actor.meta_window;
            const pid = window.get_pid();
            if (pid <= 0 || window.is_override_redirect() || window.is_remote()) {
                continue;
            }
            if (!identities.has(pid)) {
                identities.set(pid, readIdentity(pid));
            }
            const {ticks} = identities.get(pid);
            if (ticks === null) {
                continue;
            }
            const app = tracker.get_window_app(window);
            const appId = app?.get_id() ?? '';
            const status = typeof window.is_alive === 'boolean' ?
                (window.is_alive ? 'responsive' : 'unresponsive') : 'unknown';
            records.push({window, pid, ticks, app, appId, status,
                launchable: !!app?.get_app_info(), appWindowCount: app?.get_windows().length ?? 0});
        }
        return records;
    }

    /** Returns compositor-reported liveness, never inferred from CPU or kernel state. */
    ListWindowsAsync(_params, invocation) {
        try {
            const rows = this._records().map(({pid, ticks, appId, status}) =>
                [pid, ticks, appId, status]);
            invocation.return_value(new GLib.Variant('(a(isss))', [rows]));
        } catch (error) {
            this._fail(invocation, error.message);
        }
    }

    /** Checks the unique sender against the primary Processes bus owner asynchronously. */
    _authorize(invocation, callback) {
        Gio.DBus.session.call('org.freedesktop.DBus', '/org/freedesktop/DBus',
            'org.freedesktop.DBus', 'GetNameOwner', new GLib.Variant('(s)',
                ['com.majoris.processes']), new GLib.VariantType('(s)'),
            Gio.DBusCallFlags.NO_AUTO_START, 2000, this._request, (connection, result) => {
                try {
                    const [owner] = connection.call_finish(result).deepUnpack();
                    if (!this._active || Main.sessionMode.isLocked || owner !== invocation.get_sender()) {
                        throw new Error('Only the active Processes instance may request this action.');
                    }
                    callback();
                } catch (error) {
                    this._fail(invocation, error.message);
                }
            });
    }

    /** Activates an existing window of exactly the selected lifetime. */
    ActivateAsync([pid, ticks], invocation) {
        this._authorize(invocation, () => {
            const matches = matchingWindows(this._records(), pid, ticks);
            if (matches.length === 0) {
                throw new Error('No current window matches the selected process.');
            }
            const target = matches.find(record => record.window.has_focus()) ?? matches[0];
            if (readIdentity(pid).ticks !== ticks) {
                throw new Error('Selected process changed.');
            }
            Main.activateWindow(target.window, global.get_current_time());
            this._reply(invocation, 'Window activation requested.');
        });
    }

    /** Requests normal close, then relaunches only after the old app and lifetime exit. */
    RestartAsync([pid, ticks], invocation) {
        this._authorize(invocation, () => {
            if (this._pending !== null) {
                throw new Error('Another restart is pending.');
            }
            const records = this._records();
            const candidate = restartCandidate(records, pid, ticks);
            const targets = matchingWindows(records, pid, ticks);
            if (candidate === null || readIdentity(pid).ticks !== ticks ||
                targets.some(item => !item.window.can_close() || item.window.is_alive !== true ||
                    item.window.get_client_type() !== Meta.WindowClientType.WAYLAND)) {
                throw new Error('Restart requires all application windows to be responsive, closable Wayland windows of one process.');
            }
            const deadline = GLib.get_monotonic_time() + 10000000;
            // A vanished requesting application must not cause a later relaunch.
            const watch = Gio.bus_watch_name_on_connection(Gio.DBus.session,
                invocation.get_sender(), Gio.BusNameWatcherFlags.NONE, null, () => {
                    if (this._pending?.invocation === invocation) {
                        GLib.Source.remove(this._pending.source);
                        this._finishPending();
                        this._fail(invocation, 'Processes disconnected; not relaunched.');
                    }
                });
            try {
                for (const target of targets) {
                    if (readIdentity(pid).ticks !== ticks) {
                        break;
                    }
                    target.window.delete(global.get_current_time());
                }
            } catch (error) {
                Gio.bus_unwatch_name(watch);
                throw error;
            }
            const source = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 250, () => {
                try {
                    if (GLib.get_monotonic_time() >= deadline) {
                        throw new Error('Application did not exit in time; not relaunched or forced closed.');
                    }
                    if (Main.sessionMode.isLocked) {
                        throw new Error('Session locked; not relaunched.');
                    }
                    const identity = readIdentity(pid);
                    if ((identity.absent || (identity.ticks !== null && identity.ticks !== ticks)) &&
                        candidate.app.get_windows().length === 0 &&
                        candidate.app.get_state() === Shell.AppState.STOPPED) {
                        const app = Shell.AppSystem.get_default().lookup_app(candidate.appId);
                        if (!app || !app.get_app_info() || app.get_state() !== Shell.AppState.STOPPED) {
                            throw new Error('Application changed or is already running; not relaunched.');
                        }
                        app.activate();
                        this._reply(invocation, 'Old application exited; relaunch requested.');
                    } else {
                        return GLib.SOURCE_CONTINUE;
                    }
                } catch (error) {
                    this._fail(invocation, error.message);
                }
                this._finishPending();
                return GLib.SOURCE_REMOVE;
            });
            this._pending = {source, invocation, watch};
        });
    }

    /** Releases the caller watch at the end of a pending restart. */
    _finishPending() {
        if (this._pending !== null) {
            Gio.bus_unwatch_name(this._pending.watch);
            this._pending = null;
        }
    }

    /** Completes an accepted asynchronous operation with a plain-text result. */
    _reply(invocation, message) {
        invocation.return_value(new GLib.Variant('(s)', [message]));
    }

    /** Reports failure without retrying or substituting a destructive operation. */
    _fail(invocation, message) {
        invocation.return_dbus_error('com.majoris.processes.Windows1.Unavailable', message);
    }

    /** Stops pending operations and unexports the interface; never relaunches on unload. */
    destroy() {
        this._active = false;
        this._request.cancel();
        if (this._pending !== null) {
            GLib.Source.remove(this._pending.source);
            this._fail(this._pending.invocation, 'Window integration disabled; not relaunched.');
            this._finishPending();
        }
        this._object.unexport();
    }
}
