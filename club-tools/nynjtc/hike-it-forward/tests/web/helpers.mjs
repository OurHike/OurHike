// Shared bits for the web/js tests: the real content files, and small fakes.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { indexContent } from '../../web/js/content.js';

const CONTENT_DIR = new URL('../../content/', import.meta.url);

export function readJson(name) {
  return JSON.parse(readFileSync(fileURLToPath(new URL(name, CONTENT_DIR)), 'utf8'));
}

/** The committed content, indexed the way the app indexes it. */
export function realContent() {
  return indexContent({
    challenges: readJson('challenges.json'),
    labels: readJson('labels.json'),
    episodes: readJson('episodes.json'),
  });
}

/**
 * A small invented season: the same tiers as the real file, and a handful of challenges with known trails, so
 * progress tests do not move when the organiser edits the list.
 */
export function tinyContent() {
  const hikes = [
    ['H01', 'AT'],
    ['H02', 'AT'],
    ['H03', 'AT'],
    ['H04', 'LP'],
    ['H05', 'LP'],
    ['H06', 'HT'],
    ['H07', 'ANY'],
    ['H08', 'ANY'],
    ['H09', 'ALL'],
  ].map(([id, trail]) => ({ id, kind: 'hike', name: `Hike ${id}`, line: 'Walk somewhere', trail }));
  const work = ['W01', 'W02', 'W03', 'W04', 'W05', 'W06'].map((id, i) => ({
    id,
    kind: 'work',
    name: `Work ${id}`,
    line: 'Do some work',
    trail: 'TC',
    section: i < 3 ? 'own' : 'crew',
  }));
  return indexContent({
    challenges: {
      season: { opens: '2027-03-01', closes: '2027-10-01' },
      tiers: {
        trail_legs: { hikes: 3, work: 3 },
        triple_crowner: { hikes: 5, work: 5, every_trail: ['AT', 'LP', 'HT'] },
      },
      trails: {},
      sections: { own: 'On your own section', crew: 'With a crew', privy: 'Shelters and privies' },
      challenges: [...hikes, ...work],
    },
  });
}

let n = 0;
/** Entries for challenge ids, one each, with optional trails: entries(['H01', 'H07:LP']). */
export function entries(specs) {
  return specs.map((spec) => {
    const [challenge_id, trail = null] = spec.split(':');
    n += 1;
    return { entry_id: `e${n}`, challenge_id, done_on: '2027-04-01', trail };
  });
}

/** A Storage-shaped object backed by a Map. */
export function fakeStorage(initial = {}) {
  const m = new Map(Object.entries(initial));
  return {
    getItem: (k) => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, String(v)),
    removeItem: (k) => m.delete(k),
    _map: m,
  };
}

/** A random() that returns the given values in turn, then repeats the last. */
export function sequence(...values) {
  let i = 0;
  return () => values[Math.min(i++, values.length - 1)];
}
