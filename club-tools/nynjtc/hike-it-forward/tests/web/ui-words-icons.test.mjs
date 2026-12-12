// Two checks on the screens' source that a reviewer would otherwise do by eye:
//   every icon the screens draw is in ui/dom.js UI_ICONS (so app.js caches it for offline) and is a file in
//   web/icons/, and every file there is used;
//   no sentence the screens print uses a word SPEC.md's table bans ("card", "deck", "earn", "Submit", the trail
//   codes LP/HT/TC, "Hike Hard"). Run in a browser too (the screenshot pass reads each screen's text); this one
//   catches it in a second without one.
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { describe, it } from 'node:test';
import { fileURLToPath } from 'node:url';

import { iconNames } from '../../web/js/content.js';
import { TABS } from '../../web/js/router.js';
import { SECTION_ICONS } from '../../web/js/tiles.js';
import { UI_ICONS } from '../../web/js/ui/dom.js';
import { realContent } from './helpers.mjs';

const WEB = new URL('../../web/', import.meta.url);
const read = (rel) => readFileSync(fileURLToPath(new URL(rel, WEB)), 'utf8');
const UI_FILES = [
  'js/app.js',
  'js/format.js',
  // It's a Date's words: the calendar entries' title and notes, the copied text, the entry's note.
  'js/calendar.js',
  'js/schedule.js',
  ...readdirSync(fileURLToPath(new URL('js/ui/', WEB)))
    .filter((f) => f.endsWith('.js'))
    .map((f) => `js/ui/${f}`),
];
const ICON_FILES = readdirSync(fileURLToPath(new URL('icons/', WEB)))
  .filter((f) => f.endsWith('-fill.svg'))
  .map((f) => f.replace(/-fill\.svg$/, ''));

/** Source with // and /* *\/ comments removed (a `//` after a colon, as in a URL, is kept). */
function code(src) {
  return src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:'"`])\/\/.*$/gm, '$1');
}

/** The string literals in a source file, roughly: enough to find sentences, not a JavaScript parser. */
function literals(src) {
  const out = [];
  const re = /'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`/g;
  for (const m of code(src).matchAll(re)) out.push(m[1] ?? m[2] ?? m[3]);
  return out;
}

describe('screens: icons', () => {
  it('lists in UI_ICONS every icon a screen names', () => {
    const named = new Set([...TABS.map((t) => t.icon), ...Object.values(SECTION_ICONS)]);
    for (const f of UI_FILES) for (const m of code(read(f)).matchAll(/icon\('([a-z0-9-]+)'/g)) named.add(m[1]);
    const missing = [...named].filter((n) => !UI_ICONS.includes(n));
    assert.deepEqual(missing, []);
  });

  it('has a file in web/icons/ for every UI icon and every icon challenges.json names', () => {
    const wanted = new Set([...UI_ICONS, ...iconNames(realContent())]);
    assert.deepEqual([...wanted].filter((n) => !ICON_FILES.includes(n)), []);
  });

  it('keeps no icon file that nothing uses', () => {
    const wanted = new Set([...UI_ICONS, ...iconNames(realContent())]);
    assert.deepEqual(ICON_FILES.filter((n) => !wanted.has(n)), []);
  });
});

describe('screens: words (SPEC.md, "Words the app uses, and never uses")', () => {
  // Sentence-like literals only (they contain a space), so codes such as 'LP' and attribute values such as
  // type: 'submit' are not read as words a volunteer sees.
  const BANNED = [/\bcards?\b/i, /\bdeck\b/i, /\bsuits?\b/i, /\bearn(s|ed|ing)?\b/i, /\bunearned\b/i, /\bsubmit\b/i, /\bLP\b/, /\bHT\b/, /\bTC\b/, /Hike Hard/i];

  for (const f of [...UI_FILES, 'index.html']) {
    it(`${f} prints none of the banned words`, () => {
      const src = read(f);
      const texts = f.endsWith('.html') ? [src.replace(/<[^>]+>/g, ' ')] : literals(src).filter((s) => s.includes(' '));
      const hits = texts.flatMap((t) => BANNED.filter((re) => re.test(t)).map((re) => `${re} in "${t.slice(0, 80)}"`));
      assert.deepEqual(hits, []);
    });
  }

  it('gives the big button the accessible name "Log this" and the form button the words "Log it"', () => {
    const challenge = read('js/ui/challenge.js');
    const log = read('js/ui/log.js');
    assert.match(challenge, /'aria-label': ACCESSIBLE_NAME/);
    assert.match(log, /SEND_LABEL\)/);
  });
});
