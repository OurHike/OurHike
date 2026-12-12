// The page's half of working offline: register the service worker, and keep the outbox moving (SPEC.md,
// "Offline": entries "are sent on `online`, on app open, and through Background Sync where the browser has it").
//
// Background Sync is Chrome and Samsung Internet on Android (caniuse, 2026-12-11), not iOS Safari, so it is only
// ever an extra: the page also sends on open, when it comes back to the foreground, when the browser says it is
// online again, and on a timer while the app is open. The words a volunteer reads promise only what every phone
// does: "Saved on this phone. It sends the next time you open the app with signal."

import { SYNC_TAG } from './queue.js';

const SW_URL = new URL('../sw.js', import.meta.url);
const SCOPE_URL = new URL('../', import.meta.url);

/**
 * Register web/sw.js as a module service worker. Module service workers are Chrome 91+, Safari 15+, Firefox 147+
 * (MDN browser-compat-data `api.ServiceWorker.ecmascript_modules`, read 2026-12-11). Where registration fails,
 * the app still works with signal; it just does not open offline. Resolves to the registration, or null.
 */
export async function registerServiceWorker({ navigator: nav = globalThis.navigator } = {}) {
  if (!nav?.serviceWorker) return null;
  try {
    return await nav.serviceWorker.register(SW_URL, { type: 'module', scope: SCOPE_URL.pathname });
  } catch (err) {
    console.warn('Hike It Forward: service worker not registered; the app will not open offline.', err);
    return null;
  }
}

/**
 * Tell the service worker every same-origin file this page loaded, so it caches them for the next offline open.
 * sw.js precaches the files it knows by name (this data layer, the content, the trails); this catches the rest
 * of the app (its own modules, styles, fonts, icons) without a list that has to be kept in step by hand.
 * Call once after the page has loaded.
 */
export async function reportLoadedFiles({
  navigator: nav = globalThis.navigator,
  performance: perf = globalThis.performance,
  location: loc = globalThis.location,
} = {}) {
  const reg = await nav?.serviceWorker?.getRegistration?.(SCOPE_URL.href);
  const worker = reg?.active ?? reg?.waiting ?? reg?.installing;
  if (!worker || !perf?.getEntriesByType) return 0;
  const urls = perf
    .getEntriesByType('resource')
    .map((e) => e.name)
    .filter((u) => {
      try {
        const url = new URL(u);
        return url.origin === loc.origin && url.pathname.startsWith(SCOPE_URL.pathname);
      } catch {
        return false;
      }
    });
  worker.postMessage({ type: 'precache', urls });
  return urls.length;
}

/** Ask for a Background Sync, where the browser has it. Resolves true if one was registered. */
export async function requestBackgroundSync({ navigator: nav = globalThis.navigator } = {}) {
  try {
    // getRegistration(), not `ready`: `ready` never resolves on a page with no service worker.
    const reg = await nav?.serviceWorker?.getRegistration?.(SCOPE_URL.href);
    if (!reg?.sync?.register) return false;
    await reg.sync.register(SYNC_TAG);
    return true;
  } catch {
    return false; // permission denied, or sync disabled by the user: the other triggers still apply
  }
}

/**
 * Keep `queue` (queue.js) moving while the page is open. Sends once now (the app just opened), then on 'online',
 * on coming back to the foreground, when the earliest backed-off entry is due, and when the service worker says
 * it sent something. `onChange(result)` is called after each send attempt and after each new entry, so the
 * "N waiting to send" bar can update. Returns `{ log, flushNow, stop }`; `log(args)` is queue.enqueue(args)
 * followed by a send attempt, and resolves as soon as the entry is saved, before anything is sent.
 */
export function connectOutbox(
  queue,
  {
    onChange = () => {},
    window: w = globalThis.window,
    document: d = globalThis.document,
    navigator: nav = globalThis.navigator,
    now = Date.now,
  } = {},
) {
  let timer = null;
  let stopped = false;

  async function schedule() {
    clearTimeout(timer);
    if (stopped) return;
    const at = await queue.nextRetryAt();
    if (at === null) return;
    // At least 1 s apart, so an item due "now" after a failure cannot spin.
    timer = setTimeout(() => run(false), Math.max(1000, at - now()));
  }

  async function run(force) {
    if (stopped) return null;
    const result = await queue.flush({ force });
    onChange(result);
    if (result.waiting > 0) {
      if (!result.skipped) await requestBackgroundSync({ navigator: nav });
      await schedule();
    }
    return result;
  }

  const onOnline = () => run(true);
  const onVisible = () => {
    if (d.visibilityState === 'visible') run(true);
  };
  const onMessage = (event) => {
    if (event.data?.type === 'outbox-changed') onChange(event.data.result ?? null);
  };

  w?.addEventListener('online', onOnline);
  d?.addEventListener('visibilitychange', onVisible);
  nav?.serviceWorker?.addEventListener('message', onMessage);
  run(true);

  return {
    async log(args) {
      const saved = await queue.enqueue(args);
      onChange(null);
      run(true);
      return saved;
    },
    flushNow: () => run(true),
    stop() {
      stopped = true;
      clearTimeout(timer);
      w?.removeEventListener('online', onOnline);
      d?.removeEventListener('visibilitychange', onVisible);
      nav?.serviceWorker?.removeEventListener('message', onMessage);
    },
  };
}
