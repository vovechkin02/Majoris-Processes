import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import {GraphModel} from './graph-model.js';

/** Stable presentation labels, aligned with Monitor1.GetSnapshot. */
export const METRICS = ['CPU', 'Memory', 'Busiest disk', 'Busiest network interface',
    'Busiest measured GPU'];

/** A reusable theme-colored graph actor for a panel or Majoris Dock item. */
export class ResourceGraph {
    /** Owns a bounded sample series and a drawing actor. */
    constructor() {
        this.actor = new St.DrawingArea({accessible_name: 'Processes resource graph'});
        this.actor.set_size(48, 20);
        this._model = new GraphModel();
        this._metric = 0;
        this._repaintId = this.actor.connect('repaint', () => this._paint());
    }

    /** Select a resource and redraw; each frame contains all five measurements. */
    select(metric) {
        this._metric = metric;
        this.actor.queue_repaint();
    }

    /** Append one unique fresh observation, or a gap when the provider is unavailable. */
    append(timestamp, values) {
        this._model.append(timestamp, values, GLib.get_monotonic_time());
        this.actor.queue_repaint();
    }

    /** Render discontinuous lines with automatic network scaling. */
    _paint() {
        const context = this.actor.get_context();
        const [width, height] = this.actor.get_surface_size();
        const color = this.actor.get_theme_node().get_foreground_color();
        const now = GLib.get_monotonic_time();
        const maximum = this._metric === 3 ? Math.max(1,
            ...this._model.samples.map(sample => sample.values[this._metric])) : 100;
        context.setSourceRGBA(color.red / 255, color.green / 255, color.blue / 255,
            color.alpha / 255);
        context.setLineWidth(1.5);
        let previous = null;
        for (const sample of this._model.samples) {
            const value = sample.values[this._metric];
            if (!Number.isFinite(value) || value < 0 || sample.timestamp < now - 60000000) {
                previous = null;
                continue;
            }
            const x = 1 + (width - 2) * (sample.timestamp - now + 60000000) / 60000000;
            const y = 1 + (height - 2) * (1 - Math.min(value / maximum, 1));
            if (previous === null || sample.timestamp - previous > 12000000) {
                context.moveTo(x, y);
                context.lineTo(x + 0.5, y);
            } else {
                context.lineTo(x, y);
            }
            previous = sample.timestamp;
        }
        context.stroke();
        context.$dispose();
    }

    /** Disconnect drawing callbacks and dispose the actor. */
    destroy() {
        this.actor.disconnect(this._repaintId);
        this.actor.destroy();
        this._model.clear();
    }
}

/** Queries the existing primary instance without auto-starting an application. */
export function readSnapshot(cancellable, callback) {
    Gio.DBus.session.call('com.majoris.processes', '/com/majoris/processes/Monitor',
        'com.majoris.processes.Monitor1', 'GetSnapshot', null,
        new GLib.VariantType('(xddddd)'), Gio.DBusCallFlags.NO_AUTO_START, 2000,
        cancellable, (connection, result) => {
            let values;
            try {
                values = connection.call_finish(result).deepUnpack();
            } catch (error) {
                values = [0, -1, -1, -1, -1, -1];
            }
            if (!cancellable.is_cancelled()) {
                callback(values);
            }
        });
}
