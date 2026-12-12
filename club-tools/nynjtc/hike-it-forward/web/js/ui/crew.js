// Screen 8, Crew Call (SPEC.md): the Trail Conference's upcoming volunteer events from the Sheet's `?a=events`,
// each with "Counts for …" and "Register ↗"; an honest empty state when there are none.
//
// "Counts for" is the Sheet's keyword hint (apps-script/Code.gs COUNTS_FOR_KEYWORDS), @unvalidated: most event
// titles name the crew, not the task. The screen says it is a best guess rather than a promise.

import { EVENTS_PAGE_URL } from '../../config.js';
import { EVENT_FILTERS, countsForText, filterEvents, formatDay, upcomingEvents } from '../format.js';
import { localDateIso } from '../queue.js';
import { append, h, icon, outLink } from './dom.js';
import { appBar, tileGrid } from './parts.js';

// The challenges the empty state offers instead, the ones a volunteer can do alone with no event: the approved
// wireframe's three (Trash Panda, Eyes on the Trail, Time Well Spent).
const ON_YOUR_OWN = ['W14', 'W15', 'W19'];

function eventRow(ev, content) {
  const counts = countsForText(ev.counts_for, content);
  const sub = [ev.category, ev.region, ev.when.time].filter(Boolean).join(' · ');
  return h(
    'li',
    { class: 'ev' },
    h(
      'p',
      { class: 'evd', 'aria-hidden': 'true' },
      h('span', {}, ev.when.dow),
      h('b', {}, ev.when.mon),
      h('b', {}, ev.when.day),
    ),
    h(
      'div',
      { class: 'evb' },
      h('h3', {}, ev.title),
      h('p', { class: 'sr-only' }, formatDay(ev.when.key)),
      sub ? h('p', { class: 'evc' }, sub) : null,
      counts ? h('p', { class: 'eve' }, counts) : null,
    ),
    outLink(ev.url || EVENTS_PAGE_URL, 'Register', { class: 'evr', 'aria-label': `Register for ${ev.title} (opens in a new tab)` }),
  );
}

function emptyState(state, title, text) {
  const own = ON_YOUR_OWN.map((id) => state.content.byId.get(id)).filter(Boolean);
  return [
    h(
      'div',
      { class: 'empty' },
      icon('axe', { size: 34 }),
      h('h2', {}, title),
      h('p', {}, text),
      outLink(EVENTS_PAGE_URL, "See the Trail Conference's events", { class: 'btn ghost' }),
    ),
    own.length ? [h('h2', { class: 'h3' }, 'Meanwhile, on your own'), tileGrid(own, state.progress.done)] : null,
  ];
}

function syncedLine(answer) {
  const when = answer?.synced_at ? new Date(answer.synced_at) : null;
  const stamp = when && Number.isFinite(when.getTime())
    ? ` Last synced ${when.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}.`
    : '';
  return `Synced from events.nynjtc.org every 6 hours.${stamp} "Counts for" is a best guess from each event's title. Registering happens on the Trail Conference's own page.`;
}

export function render({ state, onChange }) {
  let filter = 'all';
  let answer = null; // {synced_at, events}
  let problem = null; // 'not-set-up' | 'offline' | 'error'
  let loading = true;
  const list = h('div', { class: 'crew-list' });

  function draw() {
    const events = upcomingEvents(answer?.events, localDateIso());
    const parts = [];
    if (loading && !answer) parts.push(h('p', { class: 'muted', role: 'status' }, 'Checking for events…'));
    if (problem === 'not-set-up' && !answer) {
      parts.push(
        emptyState(
          state,
          'Crew Call is not connected yet',
          'The app is not connected to the Trail Conference’s Sheet yet, so it cannot list events. They are all on events.nynjtc.org meanwhile.',
        ),
      );
    } else if (problem && !answer) {
      parts.push(
        emptyState(
          state,
          'No signal for Crew Call',
          'Crew Call checks the Trail Conference’s events when you have signal. Try again when you have some, or see them on events.nynjtc.org.',
        ),
      );
    } else if (answer && events.length === 0) {
      parts.push(
        emptyState(
          state,
          'No events posted yet',
          'The Trail Conference posts its workdays and workshops on events.nynjtc.org. They show up here within six hours, each with the challenges it counts for.',
        ),
      );
    } else if (answer) {
      const shown = filterEvents(events, filter);
      if (problem === 'offline') {
        parts.push(h('p', { class: 'notice' }, icon('wifi-slash'), 'No signal: this is the list from the last time Crew Call had some.'));
      }
      parts.push(
        h(
          'div',
          { class: 'chips', role: 'group', 'aria-label': 'Which events' },
          EVENT_FILTERS.map((f) =>
            h(
              'button',
              {
                type: 'button',
                class: 'chip',
                'aria-pressed': String(filter === f.key),
                onclick: () => {
                  filter = f.key;
                  draw();
                },
              },
              filter === f.key ? icon('check-fat', { cls: 'chip-check' }) : null,
              f.label,
            ),
          ),
        ),
        shown.length
          ? h('ul', { class: 'evs' }, shown.map((ev) => eventRow(ev, state.content)))
          : h('p', { class: 'empty-line' }, 'None of the events coming up are that kind. ', h('button', { type: 'button', class: 'linkish', onclick: () => { filter = 'all'; draw(); } }, 'Show them all')),
        h('p', { class: 'fine' }, syncedLine(answer)),
      );
    }
    list.replaceChildren();
    append(list, parts);
  }

  (async () => {
    answer = (await state.store.getValue('events')) ?? null;
    draw();
    try {
      const fresh = await state.api.events();
      answer = { synced_at: fresh.synced_at ?? null, events: fresh.events ?? [] };
      await state.store.setValue('events', answer);
      problem = null;
    } catch (err) {
      problem = err?.notSetUp ? 'not-set-up' : err?.network ? 'offline' : 'error';
    }
    loading = false;
    draw();
  })();

  const off = onChange(() => draw());
  const el = h(
    'div',
    { class: 'screen' },
    appBar({ title: 'Crew Call', sub: 'Trail Conference volunteer events, from events.nynjtc.org' }),
    h('div', { class: 'body' }, list),
  );
  return { el, title: 'Crew Call', cleanup: off };
}
