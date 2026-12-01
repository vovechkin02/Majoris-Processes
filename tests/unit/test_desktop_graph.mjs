import assert from 'node:assert/strict';
import {test} from 'node:test';
import {GraphModel, isFresh} from '../../integration/gnome-shell/graph-model.js';

/** Rejects stale, future, malformed and unsupported numeric observations. */
test('desktop snapshot validates metric ranges and time', () => {
    const values = [0, 47, 100, 2000000, -1];
    assert.equal(isFresh(100000000, values, 105000000), true);
    assert.equal(isFresh(100000000, values, 125000000), false);
    assert.equal(isFresh(100000000, values, 95000000), false);
    assert.equal(isFresh(100000000, [0, 100, 101, 0, 0], 100000000), false);
    assert.equal(isFresh(100000000, [0, 100, 0, NaN, 0], 100000000), false);
    assert.equal(isFresh(100000000, [0, 0], 100000000), false);
});

/** Deduplicates repeated samples, copies values and represents failure as a gap. */
test('desktop graph isolates observations and missing samples', () => {
    const graph = new GraphModel();
    const values = [20, 40, 60, 80, 100];
    graph.append(100000000, values, 100000000);
    values[0] = 99;
    graph.append(100000000, values, 105000000);
    assert.equal(graph.samples.length, 1);
    assert.equal(graph.samples[0].values[0], 20);
    graph.append(0, [], 110000000);
    assert.deepEqual(graph.samples[1].values, [-1, -1, -1, -1, -1]);
    graph.append(105000000, values, 115000000);
    assert.equal(graph.samples.length, 2);
});

/** Bounded history expires by monotonic time and count. */
test('desktop graph history expires and clears', () => {
    const graph = new GraphModel();
    for (let index = 1; index <= 100; index++) {
        const timestamp = index * 5000000;
        graph.append(timestamp, [1, 2, 3, 4, 5], timestamp);
    }
    assert.equal(graph.samples.length, 13);
    assert.equal(graph.samples[0].timestamp, 440000000);
    graph.append(0, [], 570000000);
    assert.equal(graph.samples.length, 1);
    graph.clear();
    assert.equal(graph.samples.length, 0);
});
