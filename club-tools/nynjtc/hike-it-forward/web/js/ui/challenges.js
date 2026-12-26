// Screen 4, Challenges (SPEC.md): Hikes and Trail work; hikes filter by trail, trail work in its six sections.
// Each tile shows its name and its line. The choice lives in the address (`#/challenges?kind=work`,
// `?trail=LP`), so Back returns to the same list and the chips are plain links.

import { challengesByKind, challengesByTrail, sectionGroups, trailLabel } from '../content.js';
import { href } from '../router.js';
import { SECTION_COLOURS, SECTION_ICONS } from '../tiles.js';
import { h, icon } from './dom.js';
import { appBar, kindIcon, sectionHead, tileGrid } from './parts.js';

// "All trails" plus the three, in the order every screen lists them. The filter is an exact match: "AT" shows the
// hikes whose place is on the AT, and the "any of the three" hikes show under All trails only (content.js
// challengesByTrail's default; which reading volunteers expect is @unvalidated, nobody has asked one).
const TRAIL_FILTERS = [null, 'AT', 'LP', 'HT'];

function segmented(kind, content) {
  const n = (k) => challengesByKind(content, k).length;
  const seg = (k, label) =>
    h(
      'a',
      { href: href('challenges', null, k === 'work' ? { kind: 'work' } : {}), 'aria-current': kind === k ? 'page' : null },
      kindIcon(k),
      `${label} `,
      h('span', { class: 'seg-n' }, String(n(k))),
    );
  return h('nav', { class: 'seg', 'aria-label': 'Hikes or trail work' }, seg('hike', 'Hikes'), seg('work', 'Trail work'));
}

function trailChips(trail) {
  return h(
    'nav',
    { class: 'chips', 'aria-label': 'Which trail' },
    TRAIL_FILTERS.map((t) =>
      h(
        'a',
        {
          class: ['chip', t && `t-${t.toLowerCase()}`],
          href: href('challenges', null, t ? { trail: t } : {}),
          'aria-current': (trail ?? null) === t ? 'true' : null,
        },
        (trail ?? null) === t ? icon('check-fat', { cls: 'chip-check' }) : null,
        t ? h('i', { class: 'blaze', 'aria-hidden': 'true' }) : null,
        t ? trailLabel(t) : 'All trails',
      ),
    ),
  );
}

function hikes(state, trail) {
  const list = trail
    ? challengesByTrail(state.content, trail, { kind: 'hike' })
    : challengesByKind(state.content, 'hike');
  return [
    trailChips(trail),
    h('h2', { class: 'sr-only' }, trail ? `Hikes on the ${trailLabel(trail, { long: true })}` : 'All hikes'),
    tileGrid(list, state.progress.done),
  ];
}

function work(state) {
  return sectionGroups(state.content).map((g) =>
    h(
      'section',
      { class: 'tsection', 'aria-labelledby': `sec-${g.key}` },
      Object.assign(
        sectionHead(g.title, g.challenges.length, { iconName: SECTION_ICONS[g.key], colour: SECTION_COLOURS[g.key] }),
        { id: `sec-${g.key}` },
      ),
      tileGrid(g.challenges, state.progress.done),
    ),
  );
}

export function render({ state, route, onChange }) {
  const kind = route.query.kind === 'work' ? 'work' : 'hike';
  const trail = ['AT', 'LP', 'HT'].includes(route.query.trail) ? route.query.trail : null;
  const total = state.content.challenges.length;
  const build = () =>
    h('div', { class: 'body list-body' }, segmented(kind, state.content), kind === 'work' ? work(state) : hikes(state, trail));
  let body = build();
  const el = h('div', { class: 'screen' }, appBar({ title: 'Challenges', sub: `${total} in all` }), body);
  const off = onChange(() => {
    const next = build();
    body.replaceWith(next);
    body = next;
  });
  return { el, title: kind === 'work' ? 'Trail work challenges' : 'Hike challenges', cleanup: off };
}
