/** Number of host measurements in the Monitor1 response. */
const METRIC_COUNT = 5;
/** Monotonic sample validity window, in microseconds. */
const MAX_AGE_US = 20000000;
/** Displayed history duration, in microseconds. */
const HISTORY_US = 60000000;
/** Maximum retained observations at the five-second cadence. */
const MAX_SAMPLES = 13;

/** Tests the wire observation before using it for labels or graph data. */
export function isFresh(timestamp, values, now) {
    return Number.isSafeInteger(timestamp) && timestamp > 0 && timestamp <= now &&
        now - timestamp <= MAX_AGE_US && Array.isArray(values) &&
        values.length === METRIC_COUNT && values.every((value, index) =>
            Number.isFinite(value) && (value === -1 ||
                (value >= 0 && (index === 3 || value <= 100))));
}

/** Holds bounded, chronological resource observations independently of the shell actor. */
export class GraphModel {
    /** Initializes a graph with no observations. */
    constructor() {
        this.samples = [];
    }

    /** Appends a fresh sample or missing-data gap; never duplicates an observation. */
    append(timestamp, values, now) {
        const valid = isFresh(timestamp, values, now);
        this.samples = this.samples.filter(sample => sample.timestamp >= now - HISTORY_US);
        const last = this.samples.at(-1);
        if (valid && last && timestamp <= last.timestamp) {
            return;
        }
        this.samples.push({timestamp: valid ? timestamp : now,
            values: valid ? [...values] : Array(METRIC_COUNT).fill(-1)});
        if (this.samples.length > MAX_SAMPLES) {
            this.samples.shift();
        }
    }

    /** Clears the retained history when the graph is disposed. */
    clear() {
        this.samples = [];
    }
}
