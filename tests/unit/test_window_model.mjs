import assert from 'node:assert/strict';
import test from 'node:test';
import {startTicks, matchingWindows, restartCandidate} from '../../integration/gnome-shell/window-model.js';

/** Constructs a proc stat fixture whose comm may contain parentheses and spaces. */
function stat(pid, name, ticks) {
    return `${pid} (${name}) S ${Array(18).fill('0').join(' ')} ${ticks} 0`;
}

/** Models one observed installed application window. */
function record(overrides = {}) {
    return {pid: 42, ticks: '12345678901234567890', appId: 'com.example.App.desktop',
        launchable: true, appWindowCount: 1, ...overrides};
}

test('stat identity preserves exact ticks and rejects malformed or different PID records', () => {
    assert.equal(startTicks(stat(42, 'a ) name (x)', '12345678901234567890'), 42),
        '12345678901234567890');
    assert.equal(startTicks(stat(42, 'a', '12'), 43), null);
    assert.equal(startTicks('42 (a) S 1', 42), null);
    assert.equal(startTicks(stat(42, 'a', '-1'), 42), null);
});

test('window association excludes recycled PID and different process lifetimes', () => {
    const target = record();
    const others = [record({ticks: '99'}), record({pid: 43})];
    assert.deepEqual(matchingWindows([target, ...others], 42, target.ticks), [target]);
    assert.deepEqual(matchingWindows([target], 42, '99'), []);
});

test('restart rejects ambiguous windows, missing launchers and the manager itself', () => {
    const target = record();
    assert.equal(restartCandidate([target], 42, target.ticks), target);
    for (const rejected of [record({appWindowCount: 2}), record({launchable: false}),
        record({appId: 'window:42'}), record({appId: 'com.majoris.processes.desktop'})]) {
        assert.equal(restartCandidate([rejected], 42, target.ticks), null);
    }
    assert.equal(restartCandidate([target, target], 42, target.ticks), null);
    assert.equal(restartCandidate([target], 42, '0'), null);
    const first = record({appWindowCount: 2, window: {}});
    const second = record({appWindowCount: 2, window: {}});
    assert.equal(restartCandidate([first, second], 42, first.ticks), first);
    assert.equal(restartCandidate([first, {...second, pid: 43}], 42, first.ticks), null);
});
