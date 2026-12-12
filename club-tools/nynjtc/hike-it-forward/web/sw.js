// The Hike It Forward service worker (SPEC.md, "Offline"). A module worker: js/offline.js registers it with
// {type: 'module'}, so it can share the outbox code with the page instead of keeping a second copy.
//
//   The app shell (pages, scripts, styles, content, trails): cache-first, refreshed in the background, so the
//   app opens with no signal and picks up a new deployment on the open after it lands.
//   The Sheet's `?a=events`: network-first, falling back to the last answer (Crew Call shows its `synced_at`).
//   The Sheet's `?a=me`: network only. A stale list would look current; the done store already keeps the last one.
//   POSTs (entries and photos): never touched; they go through queue.js, from the page or from here.
//   Photos from data/photos/: cache-first, refreshed in the background (a re-run of build_photos.py can change a
//   photo at the same address), kept across versions.
//   The pinned MapLibre build from its CDN: cache-first and never refreshed; a pinned version never changes.
//   Map tiles and everything else: the network, untouched. Tiles are not stored for offline use.
//
// Deploying: bump VERSION whenever the app's files change. A changed sw.js (or a changed module it imports) is
// what makes the browser install a new worker, which re-fetches the shell into a fresh cache and drops the old
// one. Without a bump, changed files still arrive, one open late, through the background refresh.

import { APPS_SCRIPT_URL, NOT_SET_UP } from './config.js';
import { iconNames, iconUrl, indexContent } from './js/content.js';
import { createApi } from './js/api.js';
import { createQueue, SYNC_TAG } from './js/queue.js';
import { openStore } from './js/store.js';
import { UI_ICONS } from './js/ui/dom.js';

const VERSION = '2027.0.1';
const SHELL_CACHE = `hif-shell-${VERSION}`;
const RUNTIME_CACHE = 'hif-runtime'; // photos and the CDN build, kept across versions
const API_CACHE = 'hif-api';

const SCOPE = new URL('./', self.location.href);
const at = (path) => new URL(path, SCOPE).href;

// The files this worker knows by name. The rest of the app (its screens, styles, fonts) is reported by the page
// after its first load (js/offline.js reportLoadedFiles) and cached then.
const SHELL = [
  './',
  './index.html',
  './manifest.webmanifest',
  './config.js',
  './js/api.js',
  './js/calendar.js',
  './js/content.js',
  './js/identity.js',
  './js/labels.js',
  './js/offline.js',
  './js/photos.js',
  './js/progress.js',
  './js/queue.js',
  './js/schedule.js',
  './js/store.js',
  // The screens (index.html, js/app.js and what it imports). The page reports them after its first load as well;
  // listing them here means a phone that closes the app before that report still opens it with no signal.
  './styles.css',
  './js/app.js',
  './js/router.js',
  './js/format.js',
  './js/tiles.js',
  './js/map-data.js',
  './js/map.js',
  './js/ui/dom.js',
  './js/ui/parts.js',
  './js/ui/welcome.js',
  './js/ui/season.js',
  './js/ui/map.js',
  './js/ui/challenges.js',
  './js/ui/challenge.js',
  './js/ui/schedule.js',
  './js/ui/log.js',
  './js/ui/celebrate.js',
  './js/ui/crew.js',
  './js/ui/prizes.js',
  './js/ui/install.js',
  './content/challenges.json',
  './content/labels.json',
  './content/episodes.json',
  './data/trails.json',
  './icons/app-192.png',
  './icons/app-icon.svg',
  './icons/apple-touch-icon.png',
].map(at);

// Pages served from the cached shell on a navigation, whatever their query (`?vid=…&sig=…`).
const SHELL_PAGES = new Set([at('./'), at('./index.html')]);

// Pinned builds on these hosts never change at a given URL, so the first copy is good forever. A URL without a
// version (`maplibre-gl@latest`, or none) is not cached: it can change under the same address.
const CDN_HOSTS = new Set(['unpkg.com', 'cdn.jsdelivr.net']);
const PINNED = /@\d+\.\d+\.\d+/;

// A page can report at most this many files to cache, so a confused page cannot fill the phone. Picked, with room
// to spare: the whole app is a few dozen files.
const MAX_REPORTED = 300;

async function addFresh(cache, url) {
  // `reload` skips the HTTP cache: a precache of a stale copy would outlive the deployment that replaced it.
  const res = await fetch(new Request(url, { cache: 'reload' }));
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  await cache.put(url, res);
}

async function precache() {
  const cache = await caches.open(SHELL_CACHE);
  const results = await Promise.allSettled(SHELL.map((u) => addFresh(cache, u)));
  results.forEach((r, i) => {
    // data/trails.json is generated and may be missing on a dev server; nothing here is fatal on its own.
    if (r.status === 'rejected') console.warn('Hike It Forward: not cached for offline:', SHELL[i], r.reason);
  });
  // The icons the screens draw (ui/dom.js UI_ICONS) and the trail-work icons challenges.json names, read from the
  // copy just cached. The UI icons are here, not only in app.js's warm-up fetch: that runs 3 s after the worker
  // takes control, and the review (2026-12-11) found the log form's icons (no-signal bar, chip ticks, camera)
  // blank offline when the network went within those seconds.
  const res = await cache.match(at('./content/challenges.json'));
  const named = res ? iconNames(indexContent({ challenges: await res.json() })) : [];
  const icons = [...new Set([...UI_ICONS, ...named])].map(iconUrl);
  await Promise.allSettled(icons.map((u) => addFresh(cache, u)));
  // Without the page itself nothing opens offline; fail the install so the previous worker keeps serving.
  if (!(await cache.match(at('./index.html'))) && !(await cache.match(at('./')))) {
    throw new Error('Hike It Forward: could not cache index.html');
  }
}

self.addEventListener('install', (event) => {
  event.waitUntil(precache().then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      const old = names.filter((n) => n.startsWith('hif-shell-') && n !== SHELL_CACHE);
      await Promise.all(old.map((n) => caches.delete(n)));
      await self.clients.claim();
    })(),
  );
});

// ---------------------------------------------------------------------------------------------------------------
// Fetch

async function refresh(cache, request) {
  try {
    const res = await fetch(request, { cache: 'no-cache' });
    if (res.ok) await cache.put(request, res.clone());
    return res;
  } catch {
    return null;
  }
}

async function cacheFirstRefresh(event, cacheName) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(event.request);
  if (cached) {
    event.waitUntil(refresh(cache, event.request));
    return cached;
  }
  const res = await refresh(cache, event.request);
  return res ?? Response.error();
}

async function shellPage(event) {
  const cache = await caches.open(SHELL_CACHE);
  const key = (await cache.match(at('./index.html'))) ? at('./index.html') : at('./');
  const cached = await cache.match(key);
  if (cached) {
    event.waitUntil(refresh(cache, key));
    return cached;
  }
  return fetch(event.request);
}

async function networkFirst(request, cacheName) {
  const cache = await caches.open(cacheName);
  try {
    const res = await fetch(request);
    if (res.ok) await cache.put(request, res.clone());
    return res;
  } catch (err) {
    const cached = await cache.match(request);
    if (cached) return cached;
    throw err;
  }
}

async function cacheForever(request, cacheName) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request);
  if (cached) return cached;
  const res = await fetch(request);
  // An opaque response (a cross-origin file fetched without CORS) is never stored: it cannot be checked for
  // success, and Chrome charges each one against the storage quota at a padded size far above its real one
  // (from memory, not rechecked here).
  if (res.ok && res.type !== 'opaque') await cache.put(request, res.clone());
  return res;
}

function isApi(url) {
  return !NOT_SET_UP && url.href.startsWith(APPS_SCRIPT_URL);
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);

  if (isApi(url)) {
    if (url.searchParams.get('a') === 'events') event.respondWith(networkFirst(req, API_CACHE));
    return;
  }

  if (url.origin === SCOPE.origin && url.pathname.startsWith(SCOPE.pathname)) {
    if (req.mode === 'navigate') {
      const page = new URL(url.pathname, url.origin).href;
      if (SHELL_PAGES.has(page)) event.respondWith(shellPage(event));
      else event.respondWith(networkFirst(req, SHELL_CACHE));
      return;
    }
    if (url.pathname.startsWith(`${SCOPE.pathname}data/photos/`)) {
      event.respondWith(cacheFirstRefresh(event, RUNTIME_CACHE));
      return;
    }
    event.respondWith(cacheFirstRefresh(event, SHELL_CACHE));
    return;
  }

  if (CDN_HOSTS.has(url.hostname) && PINNED.test(url.pathname)) {
    event.respondWith(cacheForever(req, RUNTIME_CACHE));
  }
});

// ---------------------------------------------------------------------------------------------------------------
// Messages from the page

async function cacheReported(urls) {
  const cache = await caches.open(SHELL_CACHE);
  const wanted = urls
    .slice(0, MAX_REPORTED)
    .map((u) => {
      try {
        return new URL(u);
      } catch {
        return null;
      }
    })
    .filter((u) => u && u.origin === SCOPE.origin && u.pathname.startsWith(SCOPE.pathname))
    .filter((u) => !u.pathname.startsWith(`${SCOPE.pathname}data/photos/`))
    .map((u) => u.href);
  await Promise.allSettled(
    wanted.map(async (u) => {
      if (!(await cache.match(u))) await addFresh(cache, u);
    }),
  );
}

self.addEventListener('message', (event) => {
  if (event.data?.type === 'precache' && Array.isArray(event.data.urls)) {
    event.waitUntil(cacheReported(event.data.urls));
  }
});

// ---------------------------------------------------------------------------------------------------------------
// Background Sync

async function tellPages(message) {
  const pages = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
  for (const page of pages) page.postMessage(message);
}

async function flushFromWorker() {
  const store = await openStore();
  try {
    const queue = createQueue({ store, api: createApi() });
    const result = await queue.flush({ force: true });
    await tellPages({ type: 'outbox-changed', result });
    // Rejecting asks the browser to fire the sync again later. Only when this run tried and failed: a run
    // skipped because the page was already sending has nothing to retry.
    if (!result.skipped && result.failed > 0 && result.waiting > 0) {
      throw new Error(`Hike It Forward: ${result.waiting} still waiting to send (${result.lastError})`);
    }
  } finally {
    store.close();
  }
}

self.addEventListener('sync', (event) => {
  if (event.tag === SYNC_TAG) event.waitUntil(flushFromWorker());
});
