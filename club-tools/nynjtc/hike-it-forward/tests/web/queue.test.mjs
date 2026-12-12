import assert from 'node:assert/strict';
import { beforeEach, describe, it } from 'node:test';

import { ApiError } from '../../web/js/api.js';
import {
  BACKOFF_BASE_MS,
  BACKOFF_MAX_MS,
  backoffMs,
  buildEntry,
  createQueue,
  localDateIso,
  newEntryId,
  pullMine,
  webLock,
} from '../../web/js/queue.js';
import { createMemoryStore, mergeServerEntries } from '../../web/js/store.js';

const ME = { vid: '0035e00000AbCdEFGH', sig: 'a'.repeat(64) };
const photo = (byte) => new Blob([new Uint8Array([byte, byte, byte])], { type: 'image/jpeg' });

/**
 * A fake Apps Script. `plan` is a list of what each next call does: 'network' (no answer), 'busy' (ok:false,
 * retry:true), 'refuse' (bad_signature, retry:false), 'too-large' (photo_too_large, retry:false), or undefined
 * (success). Records every call, and dedupes entries by entry_id the way the script does.
 */
function fakeApi() {
  const api = {
    calls: [],
    landed: new Map(), // entry_id → entry
    photos: new Map(), // `${entry_id}#${n}` → bytes
    plan: [],
    async log(entry, identity) {
      api.calls.push({ a: 'log', entry_id: entry.entry_id, identity });
      api.next();
      const duplicate = api.landed.has(entry.entry_id);
      if (!duplicate) api.landed.set(entry.entry_id, entry);
      return { ok: true, duplicate };
    },
    async photo({ entry_id, n, blob }, identity) {
      api.calls.push({ a: 'photo', entry_id, n, identity });
      api.next();
      api.photos.set(`${entry_id}#${n}`, new Uint8Array(await blob.arrayBuffer()));
      return { ok: true, file_id: `f-${entry_id}-${n}` };
    },
    async me() {
      return { ok: true, entries: [...api.landed.values()], tally: { blowdowns: 3 } };
    },
    next() {
      const what = api.plan.shift();
      if (what === 'network') throw new ApiError('Could not reach the Sheet', { network: true });
      if (what === 'busy') throw new ApiError('busy', { refused: true, code: 'busy', retry: true });
      if (what === 'refuse') {
        throw new ApiError('bad_signature', { refused: true, code: 'bad_signature', retry: false });
      }
      if (what === 'too-large') {
        throw new ApiError('photo_too_large', { refused: true, code: 'photo_too_large', retry: false });
      }
    },
  };
  return api;
}

const noLock = (_name, fn) => fn();

let clock;
let store;
let api;
let queue;
let changes;

beforeEach(() => {
  clock = 1_000_000;
  store = createMemoryStore();
  api = fakeApi();
  changes = 0;
  queue = createQueue({ store, api, now: () => clock, lock: noLock, onChange: () => changes++ });
});

const entry = (challenge_id, extra = {}) =>
  buildEntry({ challenge_id, done_on: '2027-04-01', trail: 'AT', ...extra }, { crypto: globalThis.crypto });

describe('queue.js enqueue()', () => {
  it('counts the entry as done on the phone at once, before anything is sent', async () => {
    const e = entry('H01');
    await queue.enqueue({ entry: e, identity: ME });
    const done = await store.allDone();
    assert.equal(done.length, 1);
    assert.equal(done[0].challenge_id, 'H01');
    assert.equal(done[0].vid, ME.vid);
    assert.equal(done[0].sent, false);
    assert.equal(await queue.waitingCount(), 1);
    assert.equal(api.calls.length, 0);
  });

  it('ignores the same entry_id a second time (a double tap on "Log it")', async () => {
    const e = entry('H01');
    assert.equal((await queue.enqueue({ entry: e, identity: ME })).created, true);
    assert.equal((await queue.enqueue({ entry: e, identity: ME })).created, false);
    assert.equal(await queue.waitingCount(), 1);
    assert.equal((await store.allDone()).length, 1);
    assert.equal(changes, 1);
  });

  it('refuses a fourth photo (SPEC.md: up to 3)', async () => {
    await assert.rejects(
      queue.enqueue({ entry: entry('H01'), photos: [photo(1), photo(2), photo(3), photo(4)] }),
      RangeError,
    );
    assert.equal(await queue.waitingCount(), 0);
  });

  it('records a demo-mode entry with no vid, so it never counts toward a signed-in season', async () => {
    await queue.enqueue({ entry: entry('H01'), identity: null });
    assert.equal((await store.allDone())[0].vid, null);
    assert.equal((await store.allOutbox())[0].identity, null);
  });
});

describe('queue.js flush() sending', () => {
  it('sends the entry, then each photo in its own request, numbered from 1, then empties the outbox', async () => {
    const e = entry('H01');
    await queue.enqueue({ entry: e, photos: [photo(1), photo(2)], identity: ME });
    const r = await queue.flush();
    assert.deepEqual(
      api.calls.map((c) => [c.a, c.n ?? null]),
      [
        ['log', null],
        ['photo', 1],
        ['photo', 2],
      ],
    );
    assert.equal(api.landed.get(e.entry_id).photo_count, 2);
    assert.deepEqual([...api.photos.get(`${e.entry_id}#2`)], [2, 2, 2]);
    assert.deepEqual(r, { sent: 1, failed: 0, refused: 0, waiting: 0, network: false, lastError: null, skipped: false });
    assert.equal(await queue.waitingCount(), 0);
    assert.equal(await store.getPhoto(e.entry_id, 1), null, 'a sent photo is deleted from the phone');
    assert.equal((await store.allDone())[0].sent, true);
  });

  it('sends with the identity the entry was logged under, not whoever is signed in later', async () => {
    await queue.enqueue({ entry: entry('H01'), identity: ME });
    await queue.flush();
    assert.deepEqual(api.calls[0].identity, ME);
  });

  it('sends the oldest entry first', async () => {
    const a = entry('H01');
    const b = entry('H02');
    await queue.enqueue({ entry: a, identity: ME });
    clock += 10;
    await queue.enqueue({ entry: b, identity: ME });
    await queue.flush();
    assert.deepEqual(
      api.calls.map((c) => c.entry_id),
      [a.entry_id, b.entry_id],
    );
  });

  it('treats a "duplicate: true" answer as sent', async () => {
    const e = entry('H01');
    api.landed.set(e.entry_id, e);
    await queue.enqueue({ entry: e, identity: ME });
    assert.equal((await queue.flush()).sent, 1);
    assert.equal(await queue.waitingCount(), 0);
  });
});

describe('queue.js flush() failing and retrying', () => {
  it('keeps the entry with no signal, backs it off, and stops trying the rest this round', async () => {
    await queue.enqueue({ entry: entry('H01'), identity: ME });
    clock += 1;
    await queue.enqueue({ entry: entry('H02'), identity: ME });
    api.plan = ['network'];
    const r = await queue.flush();
    assert.equal(r.failed, 1);
    assert.equal(r.network, true);
    assert.equal(r.waiting, 2);
    assert.equal(api.calls.length, 1, 'the second entry is not tried once the first had no answer');
    const [first, second] = await queue.waiting();
    assert.equal(first.attempts, 1);
    assert.equal(first.next_try_at, clock + BACKOFF_BASE_MS);
    assert.equal(second.attempts, 0, 'an entry that was never tried keeps its count');
  });

  it('carries on with the next entry after a refusal, which is about one entry', async () => {
    await queue.enqueue({ entry: entry('H01'), identity: ME });
    clock += 1;
    await queue.enqueue({ entry: entry('H02'), identity: ME });
    api.plan = ['busy'];
    const r = await queue.flush();
    assert.equal(r.failed, 1);
    assert.equal(r.sent, 1);
    assert.equal(r.lastError, 'busy');
    assert.equal((await queue.waiting())[0].last_error, 'busy');
  });

  it('stops sending an entry the Sheet refuses with retry:false, and stops counting it as waiting or done', async () => {
    const e = entry('H01');
    await queue.enqueue({ entry: e, photos: [photo(1)], identity: ME });
    api.plan = ['refuse'];
    const r = await queue.flush();
    assert.equal(r.refused, 1);
    assert.equal(r.failed, 0);
    assert.equal(r.waiting, 0);
    assert.equal(await queue.waitingCount(), 0, 'not in the "N waiting to send" bar');
    const [gone] = await queue.refused();
    assert.equal(gone.refused.error, 'bad_signature');
    assert.equal((await store.allDone())[0].refused, 'bad_signature');
    api.calls = [];
    await queue.flush({ force: true });
    assert.equal(api.calls.length, 0, 'never sent again, even when forced');
    assert.ok(await store.getPhoto(e.entry_id, 1), 'its photo stays on the phone until discarded');
  });

  it('discard() removes a refused entry, its photos and its done record from the phone', async () => {
    const e = entry('H01');
    await queue.enqueue({ entry: e, photos: [photo(1), photo(2)], identity: ME });
    api.plan = ['refuse'];
    await queue.flush();
    await queue.discard(e.entry_id);
    assert.deepEqual(await queue.refused(), []);
    assert.deepEqual(await store.allDone(), []);
    assert.equal(await store.getPhoto(e.entry_id, 2), null);
  });

  it('skips a photo the Sheet refuses for good and still finishes the entry', async () => {
    const e = entry('H01');
    await queue.enqueue({ entry: e, photos: [photo(1), photo(2)], identity: ME });
    api.plan = [undefined, 'too-large'];
    const r = await queue.flush();
    assert.equal(r.sent, 1);
    assert.equal(await queue.waitingCount(), 0);
    assert.deepEqual([...api.photos.keys()], [`${e.entry_id}#2`]);
  });

  it('waits out the backoff on an ordinary flush, and ignores it when forced (app opened, back online)', async () => {
    await queue.enqueue({ entry: entry('H01'), identity: ME });
    api.plan = ['network'];
    await queue.flush();
    assert.equal((await queue.flush()).sent, 0, 'not due yet');
    assert.equal(api.calls.length, 1);
    assert.equal((await queue.flush({ force: true })).sent, 1);
  });

  it('retries on its own once the backoff has passed', async () => {
    await queue.enqueue({ entry: entry('H01'), identity: ME });
    api.plan = ['network'];
    await queue.flush();
    assert.equal(await queue.nextRetryAt(), clock + BACKOFF_BASE_MS);
    clock += BACKOFF_BASE_MS;
    assert.equal((await queue.flush()).sent, 1);
    assert.equal(await queue.nextRetryAt(), null);
  });

  it('resumes after a photo failure without sending the entry or the photos that landed again', async () => {
    const e = entry('H01');
    await queue.enqueue({ entry: e, photos: [photo(1), photo(2), photo(3)], identity: ME });
    api.plan = [undefined, undefined, 'network']; // log ok, photo 1 ok, photo 2 no answer
    const r1 = await queue.flush();
    assert.equal(r1.waiting, 1);
    const item = (await queue.waiting())[0];
    assert.equal(item.log_sent, true);
    assert.deepEqual(item.photos_sent, [1]);
    api.calls = [];
    await queue.flush({ force: true });
    assert.deepEqual(
      api.calls.map((c) => [c.a, c.n ?? null]),
      [
        ['photo', 2],
        ['photo', 3],
      ],
    );
    assert.equal(await queue.waitingCount(), 0);
  });

  it('never drops an entry that is worth retrying, however many times it fails', async () => {
    await queue.enqueue({ entry: entry('H01'), identity: ME });
    for (let i = 0; i < 40; i++) {
      api.plan = ['busy'];
      await queue.flush({ force: true });
    }
    assert.equal(await queue.waitingCount(), 1);
    assert.equal((await queue.waiting())[0].attempts, 40);
  });

  it('gives up on a photo whose bytes are gone from the phone, and says so, rather than retrying forever', async () => {
    const e = entry('H01');
    await queue.enqueue({ entry: e, photos: [photo(1), photo(2)], identity: ME });
    await store.deletePhoto(e.entry_id, 1);
    assert.equal((await queue.flush()).sent, 1);
    assert.deepEqual(
      api.calls.map((c) => [c.a, c.n ?? null]),
      [
        ['log', null],
        ['photo', 2],
      ],
    );
  });
});

describe('queue.js flush() concurrency', () => {
  it('returns the running flush to a second caller instead of sending twice', async () => {
    await queue.enqueue({ entry: entry('H01'), identity: ME });
    const [a, b] = await Promise.all([queue.flush(), queue.flush()]);
    assert.equal(a, b);
    assert.equal(api.calls.length, 1);
  });

  it('skips, sending nothing, when another context (the service worker) holds the Web Lock', async () => {
    const heldElsewhere = { request: (_name, opts, cb) => (assert.equal(opts.ifAvailable, true), cb(null)) };
    const q = createQueue({ store, api, now: () => clock, lock: (n, fn) => webLock(n, fn, heldElsewhere) });
    await q.enqueue({ entry: entry('H01'), identity: ME });
    const r = await q.flush();
    assert.equal(api.calls.length, 0);
    assert.equal(r.skipped, true);
    assert.equal(r.waiting, 1);
  });

  it('runs the send inside the Web Lock named hike-it-forward-outbox when it is free', async () => {
    const asked = [];
    const free = { request: (name, _opts, cb) => (asked.push(name), cb({ name })) };
    const q = createQueue({ store, api, now: () => clock, lock: (n, fn) => webLock(n, fn, free) });
    await q.enqueue({ entry: entry('H01'), identity: ME });
    assert.equal((await q.flush()).sent, 1);
    assert.deepEqual(asked, ['hike-it-forward-outbox']);
  });
});

describe('queue.js backoffMs()', () => {
  it('doubles from 30 s and stops at 30 min', () => {
    assert.equal(backoffMs(1), BACKOFF_BASE_MS);
    assert.equal(backoffMs(2), 2 * BACKOFF_BASE_MS);
    assert.equal(backoffMs(3), 4 * BACKOFF_BASE_MS);
    assert.equal(backoffMs(50), BACKOFF_MAX_MS);
  });
});

describe('queue.js buildEntry()', () => {
  it('makes an entry in the shape SPEC.md\'s POST {a:"log"} takes, with a UUID entry_id', () => {
    const e = buildEntry(
      { challenge_id: 'W04', done_on: '2027-03-13', trail: 'TC', lat: 41.123456789, lon: -74.1, note: '  Tread repair ', hours: 4.5 },
      { crypto: globalThis.crypto },
    );
    assert.match(e.entry_id, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    assert.deepEqual(
      { ...e, entry_id: 'x' },
      { entry_id: 'x', challenge_id: 'W04', done_on: '2027-03-13', trail: 'TC', lat: 41.12346, lon: -74.1, note: 'Tread repair', hours: 4.5 },
    );
  });

  it('leaves out empty optional fields rather than sending zero or blank', () => {
    const e = buildEntry({ challenge_id: 'H01', done_on: '2027-04-01', note: '   ', hours: 0, lat: NaN, lon: 1 });
    assert.deepEqual(Object.keys(e).sort(), ['challenge_id', 'done_on', 'entry_id', 'trail']);
    assert.equal(e.trail, null);
  });

  it('refuses a date that is not YYYY-MM-DD and a trail Code.gs would refuse as bad_trail', () => {
    assert.throws(() => buildEntry({ challenge_id: 'H01', done_on: '4/1/2027' }), /YYYY-MM-DD/);
    assert.throws(() => buildEntry({ challenge_id: 'H01', done_on: '2027-04-01', trail: 'OTHER' }), /Unknown trail/);
  });

  it('keeps an entry_id it is given, so a retried form keeps its id', () => {
    assert.equal(buildEntry({ entry_id: 'fixed', challenge_id: 'H01', done_on: '2027-04-01' }).entry_id, 'fixed');
  });
});

describe('queue.js newEntryId() and localDateIso()', () => {
  it('falls back to getRandomValues when randomUUID is missing (not a secure context)', () => {
    const id = newEntryId({ getRandomValues: (a) => a.fill(0xab) });
    assert.match(id, /^abababab-abab-4bab-abab-abababababab$/);
  });

  it('gives the phone’s own calendar date, not the UTC one', () => {
    assert.equal(localDateIso(new Date(2027, 2, 13, 23, 30)), '2027-03-13');
  });
});

describe('store.js mergeServerEntries() and queue.js pullMine()', () => {
  it('adds the Sheet’s entries, keeps a phone entry the Sheet has not seen, and drops one the Sheet removed', () => {
    const done = new Map([
      ['phone-1', { entry_id: 'phone-1', challenge_id: 'H01', vid: ME.vid, source: 'phone' }],
      ['gone', { entry_id: 'gone', challenge_id: 'H02', vid: ME.vid, source: 'server' }],
      ['other', { entry_id: 'other', challenge_id: 'H03', vid: 'someone-else', source: 'server' }],
    ]);
    const removed = mergeServerEntries(done, [{ entry_id: 'new', challenge_id: 'W01', done_on: '2027-05-01', trail: null }], ME.vid);
    assert.deepEqual(removed, ['gone']);
    assert.deepEqual([...done.keys()].sort(), ['new', 'other', 'phone-1']);
    assert.equal(done.get('new').source, 'server');
  });

  it('pullMine() merges what the Sheet has and keeps its tally, after the queue has sent', async () => {
    const e = entry('H01');
    await queue.enqueue({ entry: e, identity: ME });
    await queue.flush();
    await pullMine({ api, store, identity: ME });
    const done = await store.allDone();
    assert.equal(done.length, 1);
    assert.equal(done[0].source, 'server');
    assert.deepEqual(await store.getValue('tally'), { blowdowns: 3 });
  });

  it('pullMine() in demo mode keeps the season tally and merges no entries', async () => {
    api.landed.set('someone', { entry_id: 'someone', challenge_id: 'H02', done_on: '2027-04-01' });
    await pullMine({ api, store, identity: null });
    assert.deepEqual(await store.allDone(), []);
    assert.deepEqual(await store.getValue('tally'), { blowdowns: 3 });
  });
});
