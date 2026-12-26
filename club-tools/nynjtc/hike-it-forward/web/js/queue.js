// The outbox (SPEC.md, "Offline"): what a volunteer logs is saved on the phone first and sent when it can be.
//
//   enqueue()  saves the entry, its done record and its photos in one go, and does nothing else; the entry
//              counts on the Season screen from that moment, signal or not.
//   flush()    sends what is waiting, oldest first: each entry once, then its photos one per request (SPEC.md:
//              one photo per request). An entry leaves the outbox only when the entry and every photo are sent.
//   waitingCount()  how many entries still have something to send: the "N waiting to send" bar.
//
// Idempotent by entry_id: the id is made on the phone when the form opens, enqueue() ignores an id it already
// has, and the Apps Script skips an entry_id already in Entries, so an entry sent twice (an answer lost to a
// timeout, the page and the service worker both sending) lands once. Photos are sent as (entry_id, n), n = 1, 2,
// 3, and can be sent twice the same way; Code.gs answers `duplicate: true` with the existing file for an
// (entry_id, n) it already has (read in its source, 2026-12-11; not yet run against a real Drive).
//
// Failures. The script answers a failure `{ok: false, error, retry}` (apps-script/README.md). Anything worth
// retrying (no signal, `busy`, `server_error`, a timeout) stays in the outbox and waits backoffMs(attempts)
// before the next automatic try; opening the app, coming back online, or a Background Sync event tries again at
// once (`force`), because each is fresh evidence the network may be back. Nothing is dropped for failing.
// An entry the script refuses with `retry: false` (a bad signature, a date outside the season) would get the
// same answer forever, so it stops being sent, is no longer counted as waiting, and is listed by refused() for
// the volunteer to see; its done record is marked refused so it stops counting on the Season screen. Only
// discard() removes it. A photo refused that way is skipped and noted; the entry it belongs to has landed.

import { MAX_PHOTOS } from './photos.js';

export const LOCK_NAME = 'hike-it-forward-outbox';
export const SYNC_TAG = 'flush-outbox';

// Picked, not measured (@unvalidated): the first retry 30 s after a failure, doubling to at most 30 min. Short
// enough that a volunteer back in signal with the app open sees the bar clear within a minute or two; long
// enough that a script answering `busy` is not asked again every few seconds for hours. Nothing about this
// deployment's failure modes has been observed yet.
export const BACKOFF_BASE_MS = 30_000;
export const BACKOFF_MAX_MS = 30 * 60_000;

// What the log form's "Which trail" can send. "Another trail" sends `TC` (any Trail Conference trail): Code.gs
// accepts an empty trail or one of AT LP HT ANY ALL TC for an ALL or TC challenge, and refuses anything else there
// as `bad_trail`.
export const ENTRY_TRAILS = ['AT', 'LP', 'HT', 'TC'];

/**
 * What the log form asks about the trail, by the challenge's own `trail` (SPEC.md, the `trail` field and the
 * Apps Script's rules, which Code.gs validateEntry() applies):
 *   AT, LP, HT  nothing to ask. The Sheet writes the challenge's own trail whatever is sent, so a choice would be
 *               one the volunteer makes and nobody keeps. `fixed` is sent.
 *   ANY         one of the three, required. Code.gs would keep an entry without one, but with an empty trail,
 *               which counts toward no trail: asking is the only way the hike counts toward a hike on each trail.
 *   ALL         nothing to ask: it counts for all three (progress.js hikeTrails). Nothing is sent.
 *   TC, other   optional: one of the three or "Another trail" (`TC`).
 * Returns `{fixed, choices, required}`.
 */
export function entryTrailRule(challengeTrail) {
  if (['AT', 'LP', 'HT'].includes(challengeTrail)) return { fixed: challengeTrail, choices: [], required: false };
  if (challengeTrail === 'ANY') return { fixed: null, choices: ['AT', 'LP', 'HT'], required: true };
  if (challengeTrail === 'ALL') return { fixed: null, choices: [], required: false };
  return { fixed: null, choices: [...ENTRY_TRAILS], required: false };
}

const LOCKED = Symbol('locked');

/** Milliseconds to wait after the `attempts`-th failure. */
export function backoffMs(attempts) {
  const n = Math.max(1, attempts);
  return Math.min(BACKOFF_MAX_MS, BACKOFF_BASE_MS * 2 ** (n - 1));
}

/** A new entry_id: a random UUID (36 characters of hex and hyphens, inside Code.gs's 8–64). */
export function newEntryId(cryptoImpl = globalThis.crypto) {
  if (cryptoImpl?.randomUUID) return cryptoImpl.randomUUID();
  // randomUUID needs a secure context; the app is served over HTTPS, but a phone on a LAN dev server is not.
  const b = cryptoImpl.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, '0')).join('');
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

/** YYYY-MM-DD in the phone's own time zone (a hike done at 9 p.m. is done that day, not the next UTC day). */
export function localDateIso(d = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

const round5 = (x) => Math.round(x * 1e5) / 1e5; // ~1 m at these latitudes: finer than a fingertip can place a pin

/**
 * An entry in the shape SPEC.md's `POST {a:"log"}` takes, checked. Optional fields that are empty are left out
 * rather than sent as zero: an entry with no hours says nothing about hours. `photo_count` is set by enqueue().
 */
export function buildEntry(
  { entry_id, challenge_id, done_on, trail = null, lat, lon, note, hours },
  { crypto: cryptoImpl = globalThis.crypto } = {},
) {
  if (!challenge_id) throw new TypeError('An entry needs a challenge_id');
  if (!/^\d{4}-\d{2}-\d{2}$/.test(done_on ?? '')) throw new TypeError(`done_on must be YYYY-MM-DD, not ${done_on}`);
  if (trail !== null && !ENTRY_TRAILS.includes(trail)) throw new TypeError(`Unknown trail ${trail}`);
  const entry = { entry_id: entry_id ?? newEntryId(cryptoImpl), challenge_id, done_on, trail };
  if (Number.isFinite(lat) && Number.isFinite(lon)) {
    entry.lat = round5(lat);
    entry.lon = round5(lon);
  }
  const text = typeof note === 'string' ? note.trim() : '';
  if (text) entry.note = text;
  if (Number.isFinite(hours) && hours > 0) entry.hours = hours;
  return entry;
}

/**
 * navigator.locks when the browser has it, so a page and the service worker never send the outbox at once.
 * `ifAvailable`: a second sender does not wait in line, it skips; the first is already sending everything.
 * Without Web Locks (older browsers) it just runs `fn`, and the Apps Script's entry_id check is the backstop.
 */
export function webLock(name, fn, locks = globalThis.navigator?.locks) {
  if (!locks?.request) return fn();
  return locks.request(name, { ifAvailable: true }, (held) => (held ? fn() : LOCKED));
}

const isPermanent = (err) => err?.refused === true && err.retry === false;
const reason = (err) => err?.code ?? err?.message ?? String(err);

/**
 * The outbox over a store (store.js) and an api (api.js). `now`, `lock` and `onChange` are injectable;
 * `onChange()` is called whenever the waiting count may have changed.
 */
export function createQueue({ store, api, now = Date.now, lock = webLock, onChange = () => {} }) {
  let inflight = null;

  async function enqueue({ entry, photos = [], identity = null }) {
    if (!entry?.entry_id) throw new TypeError('enqueue() needs an entry made by buildEntry()');
    if (photos.length > MAX_PHOTOS) throw new RangeError(`At most ${MAX_PHOTOS} photos`);
    const t = now();
    const photo_count = photos.length;
    const who = identity ? { vid: identity.vid, sig: identity.sig } : null;
    const created = await store.saveLogged({
      done: {
        entry_id: entry.entry_id,
        challenge_id: entry.challenge_id,
        done_on: entry.done_on,
        trail: entry.trail ?? null,
        vid: who?.vid ?? null,
        source: 'phone',
        logged_at: t,
        sent: false,
      },
      outbox: {
        entry_id: entry.entry_id,
        entry: { ...entry, photo_count },
        identity: who,
        photo_count,
        photos_sent: [],
        photos_refused: [],
        log_sent: false,
        refused: null,
        attempts: 0,
        next_try_at: 0,
        last_error: null,
        created_at: t,
      },
      photos: photos.map((blob, i) => ({ n: i + 1, blob })),
    });
    if (created) onChange();
    return { entry_id: entry.entry_id, created };
  }

  // Send one outbox item as far as it will go. Returns null when it has all landed, or the error that stopped it.
  async function sendOne(item) {
    try {
      if (!item.log_sent) {
        try {
          await api.log(item.entry, item.identity); // {ok, duplicate}: a duplicate is a success
        } catch (err) {
          if (!isPermanent(err)) throw err;
          item.refused = { error: reason(err), at: now() };
          item.last_error = reason(err);
          await store.putOutbox(item);
          await store.patchDone(item.entry_id, { refused: reason(err) });
          return err;
        }
        item.log_sent = true;
        await store.putOutbox(item);
        await store.patchDone(item.entry_id, { sent: true });
      }
      for (let n = 1; n <= item.photo_count; n++) {
        if (item.photos_sent.includes(n)) continue;
        const blob = await store.getPhoto(item.entry_id, n);
        if (blob) {
          try {
            await api.photo({ entry_id: item.entry_id, n, blob }, item.identity);
          } catch (err) {
            if (!isPermanent(err)) throw err;
            item.photos_refused = [...(item.photos_refused ?? []), { n, error: reason(err) }];
          }
        } else {
          // The bytes are gone from this phone (storage cleared under us): nothing is left to send.
          item.photos_refused = [...(item.photos_refused ?? []), { n, error: 'missing_on_phone' }];
        }
        item.photos_sent.push(n);
        await store.putOutbox(item);
        if (blob) await store.deletePhoto(item.entry_id, n);
      }
      await store.deleteOutbox(item.entry_id);
      return null;
    } catch (err) {
      item.attempts = (item.attempts ?? 0) + 1;
      item.next_try_at = now() + backoffMs(item.attempts);
      item.last_error = reason(err);
      await store.putOutbox(item);
      return err ?? new Error('Unknown failure');
    }
  }

  async function pending() {
    return (await store.allOutbox()).filter((i) => !i.refused).sort((a, b) => a.created_at - b.created_at);
  }

  async function flushOnce(force) {
    const items = await pending();
    let sent = 0;
    let failed = 0;
    let refused = 0;
    let network = false;
    let lastError = null;
    for (const item of items) {
      if (!force && (item.next_try_at ?? 0) > now()) continue;
      const err = await sendOne(item);
      if (!err) {
        sent += 1;
        continue;
      }
      lastError = reason(err);
      if (item.refused) {
        refused += 1;
        continue;
      }
      failed += 1;
      // With no answer at all (no signal), or no script to talk to, the rest would fail the same way: stop and
      // leave their attempt counts alone. A refusal is about one entry, so carry on with the others.
      if (err.network || err.notSetUp) {
        network = Boolean(err.network);
        break;
      }
    }
    return { sent, failed, refused, waiting: (await pending()).length, network, lastError, skipped: false };
  }

  /**
   * Send what is waiting. `force` ignores each item's backoff. One flush at a time per page, and (where the
   * browser has Web Locks) one at a time across the page and the service worker: a call made while another is
   * running gets that run's result, or `{skipped: true}` if the other run is in a different context.
   * Resolves to `{sent, failed, refused, waiting, network, lastError, skipped}`; never rejects for a send failure.
   */
  function flush({ force = false } = {}) {
    if (inflight) return inflight;
    inflight = (async () => {
      try {
        const r = await lock(LOCK_NAME, () => flushOnce(force));
        if (r === LOCKED) {
          const waiting = await waitingCount();
          return { sent: 0, failed: 0, refused: 0, waiting, network: false, lastError: null, skipped: true };
        }
        if (r.sent > 0 || r.failed > 0 || r.refused > 0) onChange();
        return r;
      } finally {
        inflight = null;
      }
    })();
    return inflight;
  }

  /** Outbox items still to send, oldest first (for "Shelter Skelter, logged with no signal"). */
  const waiting = () => pending();

  async function waitingCount() {
    return (await pending()).length;
  }

  /** Entries the Sheet refused for good, oldest first, each with `refused.error` (Code.gs's error code). */
  async function refused() {
    return (await store.allOutbox()).filter((i) => i.refused).sort((a, b) => a.created_at - b.created_at);
  }

  /** Remove an entry from the phone: its outbox item, its photos and its done record. For a refused entry. */
  async function discard(entryId) {
    const item = await store.getOutbox(entryId);
    for (let n = 1; n <= (item?.photo_count ?? 0); n++) await store.deletePhoto(entryId, n);
    await store.deleteOutbox(entryId);
    await store.deleteDone(entryId);
    onChange();
  }

  /** When the earliest backed-off item is due, as a time in ms, or null if nothing is waiting. */
  async function nextRetryAt() {
    const items = await pending();
    if (items.length === 0) return null;
    return Math.min(...items.map((i) => i.next_try_at ?? 0));
  }

  return { enqueue, flush, waiting, waitingCount, refused, discard, nextRetryAt };
}

/**
 * Fetch the volunteer's entries from the Sheet and merge them into the done store (store.js says how: the Sheet
 * wins for what it has; what the phone logged and the Sheet has not seen yet is kept), and keep the season-wide
 * tally in the store's `tally` value. In demo mode it asks for the tally only (`?a=me` with no vid answers no
 * entries) and merges nothing. Resolves to the `?a=me` answer; rejects with the ApiError when the fetch fails.
 */
export async function pullMine({ api, store, identity }) {
  const answer = await api.me(identity ?? null);
  if (identity) await store.mergeServerDone(answer.entries ?? [], identity.vid);
  if (answer.tally) await store.setValue('tally', answer.tally);
  return answer;
}
