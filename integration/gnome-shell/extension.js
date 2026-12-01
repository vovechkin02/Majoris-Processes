import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {METRICS} from './graph.js';
import {DockGraphBinding} from './dock-graph.js';
import {WindowBridge} from './window-bridge.js';

/** Optional GNOME 48 integration; independent of the Majoris Dock implementation. */
export default class ProcessesMonitorExtension extends Extension {
    /** Registers the shortcut, panel graph, settings subscriptions and one poll source. */
    enable() {
        this._settings = this.getSettings('com.majoris.processes');
        this._above = new Set();
        this._windowBridge = new WindowBridge();
        this._panel = new PanelMenu.Button(0.0, 'Processes monitor', false);
        const box = new St.BoxLayout({style_class: 'panel-status-menu-box'});
        this._label = new St.Label({text: '—', y_align: Clutter.ActorAlign.CENTER});
        this._graph = new DockGraphBinding(box, this._settings, (metric, label, known) => {
            this._label.set_text(known ? label : '—');
            this._panel.accessible_name = `${metric}: ${label}`;
        });
        box.add_child(this._label);
        this._panel.add_child(box);
        for (const [label, args] of [['Processes', ['--page', 'processes']],
            ['Performance', ['--page', 'performance']], ['Details', ['--page', 'details']],
            ['Compact monitor', ['--compact']]]) {
            this._panel.menu.addAction(label, () => this._launch(args));
        }
        this._panel.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        const graphMenu = new PopupMenu.PopupSubMenuMenuItem('Graph resource');
        METRICS.forEach((metric, index) => graphMenu.menu.addAction(metric,
            () => this._settings.set_uint('desktop-monitor-metric', index)));
        this._panel.menu.addMenuItem(graphMenu);
        this._toggle = new PopupMenu.PopupSwitchMenuItem('Background monitoring',
            this._settings.get_boolean('background-monitoring'));
        this._toggle.connect('toggled', (_item, enabled) =>
            this._settings.set_boolean('background-monitoring', enabled));
        this._panel.menu.addMenuItem(this._toggle);
        this._settingsIds = [
            this._settings.connect('changed::background-monitoring', () => this._background()),
            this._settings.connect('changed::compact-above', () => this._updateAbove()),
        ];
        Main.panel.addToStatusArea('processes-monitor', this._panel);
        this._shortcut = false;
        try {
            Main.wm.addKeybinding('open-processes-shortcut', this._settings,
                Meta.KeyBindingFlags.NONE, Shell.ActionMode.NORMAL,
                () => this._launch(['--page', 'processes']));
            this._shortcut = true;
        } catch (error) {
            console.warn(`Processes shortcut unavailable: ${error.message}`);
        }
        this._background();
        this._updateAbove();
        this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 5, () => {
            this._updateAbove();
            return GLib.SOURCE_CONTINUE;
        });
    }

    /** Starts a fixed application route without shell interpretation. */
    _launch(args) {
        try {
            Gio.Subprocess.new(['majoris-processes', ...args], Gio.SubprocessFlags.NONE);
        } catch (error) {
            Main.notifyError('Processes', error.message);
        }
    }

    /** Starts the application in background mode only after explicit opt-in. */
    _background() {
        const enabled = this._settings.get_boolean('background-monitoring');
        this._toggle.setToggleState(enabled);
        if (enabled) {
            this._launch(['--background']);
        }
    }

    /** Applies above-window state only to the app's uniquely identified compact windows. */
    _updateAbove() {
        const windows = global.get_window_actors().map(actor => actor.meta_window);
        const enabled = this._settings.get_boolean('compact-above');
        for (const window of this._above) {
            if (!windows.includes(window)) {
                this._above.delete(window);
            } else if (!enabled || !this._isCompact(window)) {
                window.unmake_above();
                this._above.delete(window);
            }
        }
        if (!enabled) {
            return;
        }
        for (const window of windows) {
            if (this._isCompact(window) && !window.is_above()) {
                window.make_above();
                this._above.add(window);
            }
        }
    }

    /** Identifies the compact window without modifying other application windows. */
    _isCompact(window) {
        return window.get_gtk_application_id() === 'com.majoris.processes' &&
            window.get_title() === 'Processes — Compact Monitor';
    }

    /** Releases every owned subscription, shortcut, window state and actor. */
    disable() {
        if (this._timer) {
            GLib.Source.remove(this._timer);
            this._timer = 0;
        }
        if (this._shortcut) {
            Main.wm.removeKeybinding('open-processes-shortcut');
        }
        for (const id of this._settingsIds) {
            this._settings.disconnect(id);
        }
        const windows = global.get_window_actors().map(actor => actor.meta_window);
        for (const window of this._above) {
            if (windows.includes(window)) {
                window.unmake_above();
            }
        }
        this._above.clear();
        this._windowBridge.destroy();
        this._windowBridge = null;
        this._graph.destroy();
        this._panel.destroy();
        this._graph = null;
        this._panel = null;
        this._settings = null;
    }
}
