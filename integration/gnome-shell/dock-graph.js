import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {ResourceGraph, METRICS, readSnapshot} from './graph.js';
import {isFresh} from './graph-model.js';

/** Concrete binding for a shell-owned Processes Dock item; no private Dash patching. */
export class DockGraphBinding {
    /** Attaches a graph to a host actor and follows its map and settings lifecycle. */
    constructor(host, settings, onSample = null) {
        this._host = host;
        this._settings = settings;
        this._onSample = onSample;
        this._graph = new ResourceGraph();
        this._request = null;
        this._timer = 0;
        this._destroyed = false;
        this._host.add_child(this._graph.actor);
        this._mapId = host.connect('notify::mapped', () => this._synchronize());
        this._destroyId = host.connect('destroy', () => this.destroy());
        this._settingsId = settings.connect('changed::desktop-monitor-metric',
            () => this._select());
        this._select();
        this._synchronize();
    }

    /** Selects a persisted metric without starting or waking the monitor application. */
    _select() {
        this._metric = Math.min(METRICS.length - 1,
            this._settings.get_uint('desktop-monitor-metric'));
        this._graph.select(this._metric);
        this._graph.actor.accessible_name = `${METRICS[this._metric]}: unavailable`;
        this._onSample?.(METRICS[this._metric], 'unavailable', false);
    }

    /** Collects only while mapped; exactly one request may be in flight. */
    _synchronize() {
        if (!this._host.mapped) {
            this._stop();
        } else if (this._timer === 0) {
            this._poll();
            this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 5, () => {
                this._poll();
                return GLib.SOURCE_CONTINUE;
            });
        }
    }

    /** Updates the graph and accessibility label using a fresh, bounded sample. */
    _poll() {
        if (this._request !== null || this._destroyed) {
            return;
        }
        const request = new Gio.Cancellable();
        this._request = request;
        readSnapshot(request, ([timestamp, ...values]) => {
            if (this._request !== request) {
                return;
            }
            this._request = null;
            this._graph.append(timestamp, values);
            const fresh = isFresh(timestamp, values, GLib.get_monotonic_time());
            const value = fresh ? values[this._metric] : -1;
            const label = value < 0 ? 'unavailable' : this._metric === 3 ?
                `${(value / 1024).toFixed(1)} KiB/s` : `${value.toFixed(0)}%`;
            this._graph.actor.accessible_name = `${METRICS[this._metric]}: ${label}`;
            this._onSample?.(METRICS[this._metric], label, value >= 0);
        });
    }

    /** Cancels unmapped or disposed sampling and invalidates any in-flight response. */
    _stop() {
        if (this._timer !== 0) {
            GLib.Source.remove(this._timer);
            this._timer = 0;
        }
        this._request?.cancel();
        this._request = null;
    }

    /** Releases the graph and all subscriptions; safe after a host destroy signal. */
    destroy() {
        if (this._destroyed) {
            return;
        }
        this._destroyed = true;
        this._stop();
        this._settings.disconnect(this._settingsId);
        this._host.disconnect(this._mapId);
        this._host.disconnect(this._destroyId);
        this._graph.destroy();
    }
}
