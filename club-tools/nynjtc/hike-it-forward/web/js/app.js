// The Hike It Forward app: starts the data layer, keeps the volunteer's season in one state object, and draws the
// screen the URL's hash names (router.js) into <main>. Screens live in ui/, one module each; each exports
// render(ctx) → {el, title, cleanup?}.
//
// Start-up order matters for offline use: identity first (it reads the URL), then the content (nothing shows
// without it), then the store and the outbox, which sends anything waiting from an earlier open (SPEC.md,
// "Offline": entries are sent "on app open").

import { NOT_SET_UP } from '../config.js';
import { createApi } from './api.js';
import { iconUrl, loadContent } from './content.js';
import { getIdentity, getName, initIdentity, isBrokenLink } from './identity.js';
import { connectOutbox, registerServiceWorker, reportLoadedFiles } from './offline.js';
import { forVolunteer, seasonProgress } from './progress.js';
import { createQueue, pullMine } from './queue.js';
import { parentOf, parseHash, showsTabBar, TABS, tabFor } from './router.js';
import { openStoreOrMemory } from './store.js';
import { h, icon, srOnly, UI_ICONS } from './ui/dom.js';
import { demoStrip } from './ui/parts.js';
import * as celebrate from './ui/celebrate.js';
import * as challenge from './ui/challenge.js';
import * as challenges from './ui/challenges.js';
import * as crew from './ui/crew.js';
import * as install from './ui/install.js';
import * as log from './ui/log.js';
import * as mapScreen from './ui/map.js';
import * as prizes from './ui/prizes.js';
import * as season from './ui/season.js';
import * as welcome from './ui/welcome.js';
import { WELCOMED_KEY } from './ui/welcome.js';

const SCREENS = { welcome, season, map: mapScreen, challenges, challenge, log, celebrate, crew, prizes, install };

// The wide layout (styles.css, the same breakpoint): the tabs move to a bar along the top and the map stays open
// on the left with the screen beside it, as the approved desktop wireframe draws it. 1024 px is where a 640 px
// column (a phone screen and a half: three tiles across at about 200 px) still leaves the map 384 px or more;
// picked from that arithmetic, not from watching anybody use it (@unvalidated).
export const WIDE_QUERY = '(min-width: 1024px)';
// The screens the map sits beside. The welcome, the log form and the celebration are one task each and keep the
// whole width, as they keep the whole phone (router.js showsTabBar).
const SIDE_ROUTES = new Set(['season', 'map', 'challenges', 'challenge', 'crew', 'prizes', 'install']);
const wideQuery = globalThis.matchMedia?.(WIDE_QUERY) ?? { matches: false, addEventListener() {} };
let side = null; // the map screen kept open beside the lists (ui/map.js render with embedded: true)

const listeners = new Set();

/**
 * Everything the screens read. `records` are the volunteer's done records (store.js), already filtered to this
 * volunteer and to entries the Sheet has not refused (progress.js forVolunteer); `progress` is seasonProgress()
 * of them. `spots` maps entry_id → {challenge_id, lat, lon, done_on}: where a trail-work entry was logged on this
 * phone, for the map's "your work" points (the done records do not keep a position).
 */
export const state = {
  content: null,
  identity: null,
  demo: true,
  brokenLink: false, // demo mode because the dashboard link arrived without a well-formed vid and sig
  name: '',
  store: null,
  api: null,
  queue: null,
  outbox: null,
  records: [],
  progress: null,
  waiting: [],
  refused: [],
  tally: null,
  spots: {},
  online: globalThis.navigator?.onLine ?? true,
  notSetUp: NOT_SET_UP,
  installPrompt: null,
};

/** Call `fn(state)` whenever the season, the outbox or the connection changes. Returns an unsubscribe function. */
export function onChange(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function emit() {
  for (const fn of listeners) {
    try {
      fn(state);
    } catch (err) {
      console.error('Hike It Forward: a screen failed to update', err);
    }
  }
}

/** Re-read the store and the outbox, recount the season, and tell the screens. */
export async function refresh() {
  const { store, queue, content } = state;
  if (!store) return;
  const all = await store.allDone();
  state.records = forVolunteer(all, state.identity?.vid ?? null);
  state.progress = seasonProgress(state.records, content);
  state.waiting = await queue.waiting();
  state.refused = await queue.refused();
  state.tally = (await store.getValue('tally')) ?? null;
  state.spots = (await store.getValue('spots')) ?? {};
  emit();
}

/** The set of challenge ids done (a fresh empty set before the first refresh). */
export function doneSet() {
  return state.progress?.done ?? new Set();
}

// ---------------------------------------------------------------------------------------------------------------
// Navigation

const main = () => document.getElementById('main');
let current = null;
let currentIndex = 0;
let lastIndex = Number.isInteger(history.state?.tm) ? history.state.tm : 0;
const scrollAt = new Map();

/** Go to a hash. `replace` swaps the current history entry (used after logging, so Back skips the form). */
export function navigate(hash, { replace = false } = {}) {
  if (replace) location.replace(hash);
  else location.hash = hash;
}

function tabBar(route) {
  const nav = document.getElementById('tabs');
  const lit = tabFor(route);
  nav.hidden = !showsTabBar(route);
  document.body.classList.toggle('tabs-off', nav.hidden);
  nav.replaceChildren(
    // The wide layout's top bar carries the challenge's name; on a phone each screen's own bar does (styles.css).
    h(
      'span',
      { class: 'tab-brand', 'aria-hidden': 'true' },
      h('img', { src: 'icons/app-icon.svg', alt: '', width: 36, height: 36 }),
      'Hike It Forward',
    ),
    h(
      'ul',
      {},
      TABS.map((t) =>
        h(
          'li',
          {},
          h(
            'a',
            { href: `#/${t.route}`, 'aria-current': lit === t.route ? 'page' : null },
            icon(t.icon, { cls: 'tab-ic' }),
            h('span', {}, t.label),
            t.route === 'season' && state.waiting.length > 0
              ? h('span', { class: 'tab-dot' }, srOnly(` (${state.waiting.length} waiting to send)`))
              : null,
          ),
        ),
      ),
    ),
  );
}

function render() {
  const route = parseHash(location.hash);
  // Number each history entry the first time it is shown, so Back can tell an in-app step from a cold open, and
  // so a list scrolled down is where the volunteer left it when they come back to it.
  scrollAt.set(currentIndex, window.scrollY);
  const revisit = Number.isInteger(history.state?.tm);
  if (!revisit) {
    lastIndex += 1;
    history.replaceState({ ...(history.state ?? {}), tm: lastIndex }, '');
  }
  currentIndex = history.state.tm;

  current?.cleanup?.();
  const screen = SCREENS[route.name] ?? season;
  const wide = wideQuery.matches;
  const ctx = { state, route, navigate, onChange, refresh, doneSet, back: parentOf(route, state.content) };
  let view;
  try {
    // On a wide screen the map is already open beside the column, so the Map tab's column lists what is on it.
    view = wide && route.name === 'map' ? mapScreen.renderPanel(ctx) : screen.render(ctx);
  } catch (err) {
    console.error(err);
    view = { el: errorPanel('This screen could not open.', String(err?.message ?? err)), title: 'Something went wrong' };
  }
  current = view;
  const el = view.el;
  if (state.demo && !['welcome', 'celebrate'].includes(route.name)) {
    const bar = el.querySelector(':scope > .abar');
    if (bar) bar.after(demoStrip({ brokenLink: state.brokenLink }));
    else el.prepend(demoStrip({ brokenLink: state.brokenLink }));
  }
  main().replaceChildren(el);
  main().dataset.screen = route.name;
  tabBar(route);
  sideMap(route, wide);
  document.title = `${view.title} · Hike It Forward`;
  window.scrollTo(0, revisit ? (scrollAt.get(currentIndex) ?? 0) : 0);
  // Move focus to the new screen's heading, so a screen reader announces it and Tab starts from the top of it.
  if (lastIndex > 1 || revisit) el.querySelector('h1')?.focus({ preventScroll: true });
}

/** Open, move or put away the map beside the column, for the wide layout. */
function sideMap(route, wide) {
  const aside = document.getElementById('side');
  const shown = wide && SIDE_ROUTES.has(route.name);
  document.body.classList.toggle('wide', wide);
  document.body.classList.toggle('with-side', shown);
  if (!aside) return;
  if (!wide && side) {
    side.cleanup?.();
    side = null;
    aside.replaceChildren();
  }
  if (shown && !side) {
    const route0 = { name: 'map', id: null, query: {} };
    side = mapScreen.render({ state, route: route0, navigate, onChange, refresh, doneSet, embedded: true });
    aside.replaceChildren(side.el);
  }
  aside.hidden = !shown;
  if (!shown) return;
  if (route.name === 'map') side.focus(route.query.c ?? null, { sheet: true });
  else if (route.name === 'challenge') side.focus(route.id);
}

function onBackClick(event) {
  const link = event.target.closest?.('a[data-back]');
  if (!link) return;
  if (currentIndex > 1) {
    event.preventDefault();
    history.back();
  }
}

function errorPanel(title, detail) {
  return h(
    'div',
    { class: 'screen' },
    h('div', { class: 'body' }, h('div', { class: 'empty' }, icon('warning', { size: 34 }), h('h1', { tabindex: '-1' }, title), h('p', {}, detail))),
  );
}

// ---------------------------------------------------------------------------------------------------------------
// Start

async function start() {
  // Chrome can offer to install as soon as the page loads, before the content below has arrived; listen first.
  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault(); // keep the browser's own banner away; the Install screen offers it instead
    state.installPrompt = event;
    emit();
  });
  window.addEventListener('appinstalled', () => {
    state.installPrompt = null;
    emit();
  });
  state.identity = initIdentity();
  state.demo = state.identity === null;
  state.brokenLink = state.demo && isBrokenLink(location.href);
  state.name = getName();
  const swReady = registerServiceWorker();

  try {
    state.content = await loadContent();
  } catch (err) {
    console.error(err);
    main().replaceChildren(
      errorPanel(
        'The challenges did not load.',
        'With no signal, the app opens only after it has been opened once with signal. Try again when you have some.',
      ),
    );
    return;
  }

  state.store = await openStoreOrMemory();
  state.api = createApi();
  state.queue = createQueue({ store: state.store, api: state.api });
  await refresh();
  state.outbox = connectOutbox(state.queue, { onChange: () => refresh() });

  window.addEventListener('hashchange', render);
  // Crossing the breakpoint (a window resized, a tablet turned) moves the map in or out beside the screen. Only the
  // Map tab is drawn again, because its column differs between the layouts; any other screen stays as it is, so a
  // half-filled log form keeps its words and photos (re-rendering it would also give it a new entry_id).
  wideQuery.addEventListener('change', () => {
    const route = parseHash(location.hash);
    if (route.name === 'map') render();
    else sideMap(route, wideQuery.matches);
  });
  document.addEventListener('click', onBackClick);
  window.addEventListener('online', () => {
    state.online = true;
    emit();
  });
  window.addEventListener('offline', () => {
    state.online = false;
    emit();
  });

  if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
  let welcomed = false;
  try {
    welcomed = localStorage.getItem(WELCOMED_KEY) === '1';
  } catch {
    welcomed = true; // with storage blocked the welcome would show on every open; once is enough
  }
  // The first open goes to the welcome; replacing the hash fires 'hashchange', which draws it.
  if (!location.hash && !welcomed) location.replace('#/welcome');
  else render();

  // The Sheet's copy of this volunteer's entries and the season-wide tally. Not awaited: the screens already show
  // what this phone knows, and update when this lands.
  if (!NOT_SET_UP && state.online) {
    pullMine({ api: state.api, store: state.store, identity: getIdentity() })
      .then(refresh)
      .catch((err) => console.info('Hike It Forward: could not reach the Sheet for the season tally', err?.message ?? err));
  }

  await swReady;
  if (document.readyState === 'complete') reportLoadedFiles();
  else window.addEventListener('load', () => reportLoadedFiles(), { once: true });
  warmOfflineCache();
}

/**
 * Fetch, once, the files a screen loads only when it first needs them: the UI icons, the map module, and the pinned
 * MapLibre build (module, worker and stylesheet). sw.js keeps every same-origin file and every pinned CDN file that
 * passes through it, so after this they open with no signal even if no map was drawn with signal (the review,
 * 2026-12-11, found the log form's map failing offline with "Worker failed to load" when the volunteer went out of
 * signal before any map had finished). CORS requests, because sw.js never stores an opaque response. Only once the
 * worker controls the page, and only with signal; nothing waits on it.
 */
function warmOfflineCache() {
  const run = () => {
    if (!navigator.serviceWorker?.controller || !state.online) return;
    for (const name of UI_ICONS) fetch(iconUrl(name)).catch(() => {});
    import('./map.js')
      .then((m) => Promise.all([m.MAPLIBRE_JS, m.MAPLIBRE_WORKER, m.MAPLIBRE_CSS].map((u) => fetch(u, { mode: 'cors' }))))
      .catch(() => {});
  };
  if (navigator.serviceWorker?.controller) setTimeout(run, 3000);
  else navigator.serviceWorker?.addEventListener('controllerchange', () => setTimeout(run, 3000), { once: true });
}

start();
