// Screen 7, Celebration (SPEC.md): the label's matching line, the challenge, the new counts, and "Thank you for
// every mile, and every minute." The tile turns over once and leaves drift down; neither moves for anyone whose
// phone asks for reduced motion (styles.css).

import { trailLabel } from '../content.js';
import { formatDay, kindCountSentence, waitingSummary } from '../format.js';
import { celebrationFor } from '../labels.js';
import { nextStep } from '../progress.js';
import { href } from '../router.js';
import { h, icon } from './dom.js';
import { challengeArt, kindIcon, tintStyle } from './parts.js';

// The leaves: left %, top %, turn, colour. Kept where the words are not: down the sides beside the turned-over
// tile, a few above the first line, a couple at the foot. The colours are the welcome's mint, orange and gold.
const LEAVES = [
  [3, 14, 20, '#7fd3a8'], [94, 12, -30, '#ff9a4d'], [5, 24, 60, '#dcce87'], [92, 22, 15, '#7fd3a8'],
  [2, 33, -45, '#ff9a4d'], [95, 31, 40, '#dcce87'], [6, 42, 80, '#dcce87'], [91, 40, -60, '#dcce87'],
  [3, 51, 25, '#7fd3a8'], [94, 50, -20, '#7fd3a8'], [22, 1, -10, '#dcce87'], [76, 1.5, 70, '#ff9a4d'],
  [48, 0.5, 35, '#7fd3a8'], [8, 97, 10, '#ff9a4d'], [90, 96, 55, '#7fd3a8'], [60, 98, -75, '#dcce87'],
];

export function render({ state, route, onChange }) {
  const { content } = state;
  const record = state.records.find((r) => r.entry_id === route.id);
  const c = content.byId.get(record?.challenge_id);
  if (!record || !c) {
    // A celebration opened cold (a reload after the entry was discarded, or a stale link): nothing to celebrate.
    const el = h(
      'div',
      { class: 'screen celebrate' },
      h('div', { class: 'cel-inner' }, h('h1', { tabindex: '-1', class: 'cel-h' }, 'Logged.'), h('a', { class: 'btn light block', href: href('season') }, 'Back to your season')),
    );
    return { el, title: 'Logged' };
  }
  const work = c.kind === 'work';
  const line = celebrationFor(content.labels, route.query.label) ?? 'Logged. Nicely done.';
  const p = state.progress;
  // Saved on the phone, and maybe not sent yet: the outbox tries the moment the entry is saved, so this line can
  // change while the screen is open. It follows the outbox rather than guessing.
  const waitingSlot = h('div', { role: 'status' });
  const drawWaiting = () => {
    const waiting = state.waiting.some((i) => i.entry_id === record.entry_id);
    const summary = waiting ? waitingSummary([{ entry: { challenge_id: c.id } }], content, { notSetUp: state.notSetUp }) : null;
    waitingSlot.replaceChildren(summary ? h('p', { class: 'cel-waiting' }, icon('wifi-slash'), summary.detail) : '');
  };
  drawWaiting();
  const trailWords = record.trail === 'TC' ? 'Another trail' : record.trail ? trailLabel(record.trail, { long: true }) : null;
  const meta = [formatDay(record.done_on, { weekday: false }), trailWords].filter(Boolean).join(' · ');

  const el = h(
    'div',
    { class: ['screen', 'celebrate', work ? 'work' : 'hike'] },
    h('div', { class: 'confetti', 'aria-hidden': 'true' }, LEAVES.map(([l, t, r, col]) => h('i', { style: { left: `${l}%`, top: `${t}%`, '--r': `${r}deg`, background: col } }))),
    h(
      'div',
      { class: 'cel-inner' },
      h('p', { class: 'cel-kicker' }, icon('sparkle'), h('span', {}, line), icon('sparkle')),
      h(
        'div',
        { class: 'flip' },
        h(
          'div',
          { class: ['postcard', work && 'work'], style: work ? tintStyle(c) : null },
          h('span', { class: 'pc-corner tl', 'aria-hidden': 'true' }, kindIcon(c.kind)),
          h('span', { class: 'pc-seal', 'aria-hidden': 'true' }, icon('check-fat')),
          h('div', { class: 'pc-photo' }, challengeArt(c, { size: 'large' })),
          h('p', { class: 'pc-name' }, c.name),
          h('p', { class: 'pc-line' }, c.line),
          c.quip ? h('p', { class: 'pc-quip' }, c.quip) : null,
          h('p', { class: 'pc-meta' }, meta),
        ),
      ),
      h('h1', { class: 'cel-h', tabindex: '-1' }, "It's yours."),
      h('p', { class: 'cel-p' }, `${kindCountSentence(p, c.kind)} ${nextStep(p)}`),
      h('p', { class: 'cel-thanks' }, 'Thank you for every mile, and every minute.'),
      h(
        'p',
        { class: 'cel-meters' },
        h('span', { class: 'hike' }, kindIcon('hike'), `${p.hikes}`, h('span', { class: 'sr-only' }, p.hikes === 1 ? ' hike' : ' hikes')),
        h('span', { class: 'work' }, kindIcon('work'), `${p.work}`, h('span', { class: 'sr-only' }, ' trail work')),
      ),
      waitingSlot,
      state.demo ? h('p', { class: 'cel-waiting' }, icon('flag'), 'Demo trail: this one is for trying it out and is not entered in the drawing.') : null,
      h('a', { class: 'btn light block', href: href('map', null, c.at ? { c: c.id } : {}) }, 'Back to the map'),
      h('a', { class: 'btn ghostlight block', href: href('challenges', null, work ? { kind: 'work' } : {}) }, 'See all challenges'),
    ),
  );
  return { el, title: `${c.name}: logged`, cleanup: onChange(drawWaiting) };
}
