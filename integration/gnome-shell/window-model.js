/** Extracts the exact decimal start tick token without converting through a JS number. */
export function startTicks(stat, pid) {
    const end = stat.lastIndexOf(')');
    if (end < 0 || !stat.startsWith(`${pid} (`)) {
        return null;
    }
    const fields = stat.slice(end + 1).trim().split(/\s+/);
    return /^[0-9]+$/.test(fields[19] ?? '') ? fields[19] : null;
}

/** Selects windows of a single exact process lifetime, not guessed application names. */
export function matchingWindows(records, pid, ticks) {
    return records.filter(record => record.pid === pid && record.ticks === ticks);
}

/** Returns a candidate only when every application window shares one exact lifetime. */
export function restartCandidate(records, pid, ticks) {
    const matches = matchingWindows(records, pid, ticks);
    if (matches.length === 0 || matches.length > 16) {
        return null;
    }
    const record = matches[0];
    if (!record.appId.endsWith('.desktop') || record.appId === 'com.majoris.processes.desktop' ||
        !record.launchable || matches.some(item => item.appId !== record.appId ||
            !item.launchable || item.appWindowCount !== matches.length) ||
        new Set(matches.map(item => item.window ?? item)).size !== matches.length) {
        return null;
    }
    return record;
}
