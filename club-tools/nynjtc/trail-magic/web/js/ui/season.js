// Screen 2, Season (SPEC.md): the "N waiting to send" bar, the two meters, the next useful step, a hike on each
// trail, recently done, a Crew Call teaser, and the season-wide tally of things done (never people).

import { localDateIso } from '../queue.js';
import {
  countsForText,
  formatDay,
  formatLongDay,
  refusedReason,
  seasonTitle,
  tallyItems,
  upcomingEvents,
  waitingSummary,
} from '../format.js';
import { nextStep, recentlyDone, seasonState, trailRuleSentence } from '../progress.js';
import { href } from '../router.js';
import { h, icon } from './dom.js';
import { appBar, meter, tile, trailEmblem, waitingBar } from './parts.js';

const TRAIL_WORDS = { AT: 'on the AT', LP: 'on the Long Path', HT: 'on the Highlands' };

function seasonNotice(content, demo) {
  const today = localDateIso();
  const when = seasonState(today, content.season);
  if (when === 'before') {
    return h(
      'p',
      { class: 'notice' },
      icon('calendar-dots'),
      demo
        ? `The season opens ${formatLongDay(content.season.opens)}. Until then, try anything here: it is all practice.`
        : `The season opens ${formatLongDay(content.season.opens)}. Until then, look around and plan your first hike.`,
    );
  }
  if (when === 'closed') {
    return h('p', { class: 'notice' }, icon('calendar-dots'), `The season ended ${formatLongDay(content.season.closes)}. Thank you for every mile, and every minute.`);
  }
  return null;
}

function refusedBlock(state) {
  if (!state.refused.length) return null;
  return h(
    'div',
    { class: 'refused', role: 'status' },
    icon('warning'),
    h(
      'div',
      {},
      h('b', {}, state.refused.length === 1 ? '1 entry the Sheet turned down' : `${state.refused.length} entries the Sheet turned down`),
      h(
        'ul',
        {},
        state.refused.map((item) => {
          const c = state.content.byId.get(item.entry?.challenge_id);
          return h(
            'li',
            {},
            h('span', {}, `${c?.name ?? 'A challenge'}, ${formatDay(item.entry?.done_on, { year: false })}. `),
            h('span', { 'data-code': item.refused?.error ?? null }, refusedReason(item.refused?.error, state.content.season)),
            ' ',
            h(
              'button',
              {
                type: 'button',
                class: 'linkish',
                onclick: async () => {
                  await state.queue.discard(item.entry_id);
                },
              },
              'Remove it from this phone',
            ),
          );
        }),
      ),
    ),
  );
}

async function crewTeaser(state) {
  const cached = await state.store.getValue('events');
  const next = upcomingEvents(cached?.events, localDateIso())[0];
  const counts = next ? countsForText(next.counts_for, state.content) : '';
  const line = next
    ? `Next: ${next.title}, ${next.when.mon.charAt(0)}${next.when.mon.slice(1).toLowerCase()} ${next.when.day}.${counts ? ` ${counts}.` : ''}`
    : 'Trail Conference workdays and workshops, each with the challenges it counts for.';
  return h(
    'a',
    { class: 'crew-teaser', href: href('crew') },
    h('span', { class: 'ct-ic' }, icon('axe')),
    h('span', {}, h('b', {}, 'Crew Call'), h('span', { class: 'muted' }, line)),
  );
}

function body(state) {
  const { content, progress } = state;
  const p = progress;
  const recent = recentlyDone(state.records, content, 3);
  const tally = tallyItems(state.tally);
  const teaserSlot = h('div', { class: 'teaser-slot' });
  crewTeaser(state).then((el) => teaserSlot.replaceChildren(el));

  return h(
    'div',
    { class: 'body season' },
    seasonNotice(content, state.demo),
    waitingBar(waitingSummary(state.waiting, content, { notSetUp: state.notSetUp })),
    refusedBlock(state),
    h('div', { class: 'meters' }, meter('hike', p.hikes, content.tiers), meter('work', p.work, content.tiers)),
    h('div', { class: 'next' }, icon('sparkle'), h('p', {}, nextStep(p))),
    h(
      'div',
      { class: 'trails3' },
      h('h2', { class: 'sr-only' }, 'Hikes on each trail'),
      h(
        'ul',
        {},
        ['AT', 'LP', 'HT'].map((t) => h('li', { class: 't3' }, trailEmblem(t), h('b', {}, String(p.trailsHiked[t])), h('span', {}, TRAIL_WORDS[t]))),
      ),
      h('p', { class: ['t3-note', p.everyTrail && 'ok'] }, p.everyTrail ? icon('check-fat') : null, trailRuleSentence(p)),
    ),
    h('h2', { class: 'h3' }, 'Lately'),
    recent.length
      ? h('div', { class: 'grid3 lately' }, recent.map(({ challenge }) => tile(challenge, { done: true })))
      : h('p', { class: 'empty-line' }, 'Nothing done yet. ', h('a', { href: href('challenges') }, 'Pick any challenge to start.')),
    teaserSlot,
    tally.length
      ? [
          h('h2', { class: 'h3' }, 'This season, everyone'),
          h('ul', { class: 'tally' }, tally.map((t) => h('li', {}, h('b', {}, t.n.toLocaleString('en-US')), h('span', {}, t.label)))),
          h('p', { class: 'fine' }, 'It counts things, never people: there is no leaderboard.'),
        ]
      : null,
    h(
      'p',
      { class: 'season-links' },
      h('a', { href: href('install') }, icon('device-mobile'), 'Put it on your phone'),
      h('a', { href: href('welcome') }, icon('info'), 'About the challenge'),
    ),
  );
}

export function render(ctx) {
  const { state, onChange } = ctx;
  const bar = appBar({ title: seasonTitle(state.name), sub: 'Trail Magic Challenge' });
  let content = body(state);
  const el = h('div', { class: 'screen' }, bar, content);
  const off = onChange(() => {
    const next = body(state);
    content.replaceWith(next);
    content = next;
  });
  return { el, title: 'Season', cleanup: off };
}
