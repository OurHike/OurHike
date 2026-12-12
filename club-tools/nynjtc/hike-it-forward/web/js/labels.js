// The big button's rotating label (SPEC.md, "Words the app uses"): picked at random from content/labels.json's
// "any" pool plus the challenge's own kind, never the same label twice in a row, and each label carries the line
// the celebration shows. The button's accessible name never rotates.

export const ACCESSIBLE_NAME = 'Log this';
export const SEND_LABEL = 'Log it';

const LAST_KEY = 'tm.lastLabel';

/** The labels a challenge of `kind` ("hike" or "work") can show: the "any" pool plus that kind's pool. */
export function labelPool(labels, kind) {
  return labels.filter((l) => l.pool === 'any' || l.pool === kind);
}

/**
 * Pick one label for a challenge of `kind`, avoiding `last` (the previous pick's text) when the pool has any
 * other choice. `random` returns a number in [0, 1), as Math.random does; tests pass their own.
 * Returns the label object `{label, celebration, pool}`, or null if the pool is empty.
 */
export function pickLabel(labels, kind, { last = null, random = Math.random } = {}) {
  const pool = labelPool(labels, kind);
  if (pool.length === 0) return null;
  const choices = pool.length > 1 ? pool.filter((l) => l.label !== last) : pool;
  const from = choices.length > 0 ? choices : pool;
  const i = Math.min(from.length - 1, Math.floor(random() * from.length));
  return from[i];
}

/** The celebration line that goes with a label's text, or null if no label has that text. */
export function celebrationFor(labels, labelText) {
  return labels.find((l) => l.label === labelText)?.celebration ?? null;
}

/** pickLabel() that remembers its pick in `storage` (localStorage by default), so the next call avoids it. */
export function nextLabel(labels, kind, { storage = safeLocalStorage(), random = Math.random } = {}) {
  let last = null;
  try {
    last = storage?.getItem(LAST_KEY) ?? null;
  } catch {
    // blocked storage: a repeat across page loads is harmless
  }
  const pick = pickLabel(labels, kind, { last, random });
  if (pick) {
    try {
      storage?.setItem(LAST_KEY, pick.label);
    } catch {
      // as above
    }
  }
  return pick;
}

function safeLocalStorage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}
