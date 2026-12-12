// What the phone keeps between opens, in IndexedDB (SPEC.md, "Offline"):
//   done    one record per entry the volunteer has done, logged on this phone or fetched from the Sheet, so the
//           Season screen shows progress with no signal;
//   outbox  entries not yet fully sent (the entry itself, then each of its photos);
//   photos  the resized JPEG bytes waiting to send, one record per photo;
//   kv      small values (the season tally, the last events list).
//
// openStore() returns the IndexedDB store; createMemoryStore() returns one with the same methods that forgets
// everything on reload. The memory one is what the tests use, and the fallback when IndexedDB will not open;
// `durable` says which, so the UI never says "Saved on this phone" when it is not.
//
// Record shapes:
//   done    {entry_id, challenge_id, done_on, trail, vid, source: 'phone'|'server', logged_at, sent, refused?}
//   outbox  {entry_id, entry, identity, photo_count, photos_sent: [n], photos_refused: [{n, error}], log_sent,
//            refused: {error, at}|null, attempts, next_try_at, last_error, created_at}   (queue.js owns this)
//   photos  {entry_id, n, mime, bytes: ArrayBuffer}

const DB_NAME = 'hike-it-forward';
const DB_VERSION = 1;

/**
 * Merge the Sheet's entries for `vid` into `done` (a Map of entry_id → record; changed in place):
 *   an entry the Sheet has is stored as source 'server', replacing a phone record with the same entry_id;
 *   a 'server' record for `vid` that the Sheet no longer has is removed (the Sheet is what the drawing reads);
 *   a 'phone' record the Sheet does not have yet is kept: it may still be in the outbox.
 * Returns the ids removed. Pure, so both stores share it and it can be tested.
 */
export function mergeServerEntries(done, entries, vid, now = Date.now()) {
  const seen = new Set();
  for (const e of entries) {
    seen.add(e.entry_id);
    const prev = done.get(e.entry_id);
    done.set(e.entry_id, {
      entry_id: e.entry_id,
      challenge_id: e.challenge_id,
      done_on: e.done_on,
      trail: e.trail ?? null,
      vid,
      source: 'server',
      logged_at: prev?.logged_at ?? now,
      sent: true,
    });
  }
  const removed = [];
  for (const [id, rec] of done) {
    if (rec.source === 'server' && rec.vid === vid && !seen.has(id)) {
      done.delete(id);
      removed.push(id);
    }
  }
  return removed;
}

// ---------------------------------------------------------------------------------------------------------------
// In memory

export function createMemoryStore() {
  const done = new Map();
  const outbox = new Map();
  const photos = new Map(); // `${entry_id}#${n}` → {entry_id, n, mime, bytes}
  const kv = new Map();
  const key = (id, n) => `${id}#${n}`;
  const clone = (v) => (v === undefined ? undefined : structuredClone(v));

  return {
    durable: false,
    async saveLogged({ done: rec, outbox: item, photos: list = [] }) {
      if (outbox.has(item.entry_id) || done.has(rec.entry_id)) return false;
      const prepared = await Promise.all(list.map(preparePhoto(item.entry_id)));
      done.set(rec.entry_id, clone(rec));
      outbox.set(item.entry_id, clone(item));
      for (const p of prepared) photos.set(key(p.entry_id, p.n), p);
      return true;
    },
    async allDone() {
      return [...done.values()].map(clone);
    },
    async putDone(rec) {
      done.set(rec.entry_id, clone(rec));
    },
    async patchDone(entryId, patch) {
      const rec = done.get(entryId);
      if (rec) done.set(entryId, { ...rec, ...clone(patch) });
    },
    async deleteDone(entryId) {
      done.delete(entryId);
    },
    async mergeServerDone(entries, vid) {
      return mergeServerEntries(done, entries, vid);
    },
    async allOutbox() {
      return [...outbox.values()].map(clone);
    },
    async getOutbox(id) {
      return clone(outbox.get(id)) ?? null;
    },
    async putOutbox(item) {
      outbox.set(item.entry_id, clone(item));
    },
    async deleteOutbox(id) {
      outbox.delete(id);
    },
    async getPhoto(id, n) {
      const p = photos.get(key(id, n));
      return p ? new Blob([p.bytes], { type: p.mime }) : null;
    },
    async deletePhoto(id, n) {
      photos.delete(key(id, n));
    },
    async getValue(k) {
      return clone(kv.get(k));
    },
    async setValue(k, v) {
      kv.set(k, clone(v));
    },
  };
}

// Photos are kept as ArrayBuffer plus MIME type rather than as Blob. Blob-in-IndexedDB has a history of engine
// bugs (older WebKit refused it; from memory, not rechecked here), and an ArrayBuffer is a plain structured-clone
// value every engine stores. It costs one copy of a ~0.5 MB photo.
function preparePhoto(entryId) {
  return async ({ n, blob }) => ({
    entry_id: entryId,
    n,
    mime: blob.type || 'image/jpeg',
    bytes: await blob.arrayBuffer(),
  });
}

// ---------------------------------------------------------------------------------------------------------------
// IndexedDB

function promisify(request) {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

function done(tx) {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error ?? new Error('IndexedDB transaction aborted'));
  });
}

function openDb(idb, name) {
  return new Promise((resolve, reject) => {
    const req = idb.open(name, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains('done')) db.createObjectStore('done', { keyPath: 'entry_id' });
      if (!db.objectStoreNames.contains('outbox')) db.createObjectStore('outbox', { keyPath: 'entry_id' });
      if (!db.objectStoreNames.contains('photos')) db.createObjectStore('photos', { keyPath: ['entry_id', 'n'] });
      if (!db.objectStoreNames.contains('kv')) db.createObjectStore('kv');
    };
    req.onsuccess = () => {
      const db = req.result;
      // Another tab (or the service worker) opening a newer version asks this one to let go.
      db.onversionchange = () => db.close();
      resolve(db);
    };
    req.onerror = () => reject(req.error);
    req.onblocked = () => reject(new Error('IndexedDB upgrade blocked by another open tab'));
  });
}

/**
 * Open the IndexedDB store. Rejects if IndexedDB is missing or refuses to open; openStoreOrMemory() is the
 * version that never rejects.
 */
export async function openStore({ name = DB_NAME, indexedDB: idb = globalThis.indexedDB } = {}) {
  if (!idb) throw new Error('IndexedDB is not available');
  const db = await openDb(idb, name);

  // Runs `fn` with a transaction and resolves when the transaction commits. `fn` must only queue IndexedDB
  // requests (and read their results in callbacks); its own return value is ignored.
  async function run(stores, mode, fn) {
    const tx = db.transaction(stores, mode);
    const finished = done(tx);
    fn(tx);
    await finished;
  }

  async function read(storeName, method, ...args) {
    const tx = db.transaction(storeName, 'readonly');
    return promisify(tx.objectStore(storeName)[method](...args));
  }

  async function write(storeName, method, ...args) {
    const tx = db.transaction(storeName, 'readwrite');
    tx.objectStore(storeName)[method](...args);
    await done(tx);
  }

  return {
    durable: true,

    /**
     * Save a newly logged entry in one transaction: its done record, its outbox item and its photos land
     * together or not at all. Returns false (and writes nothing) if that entry_id is already saved.
     */
    async saveLogged({ done: rec, outbox: item, photos: list = [] }) {
      // Blobs are read before the transaction opens: awaiting anything that is not an IndexedDB request inside
      // one lets it commit early.
      const prepared = await Promise.all(list.map(preparePhoto(item.entry_id)));
      let created = false;
      await run(['done', 'outbox', 'photos'], 'readwrite', (tx) => {
        const ob = tx.objectStore('outbox');
        const getReq = ob.get(item.entry_id);
        getReq.onsuccess = () => {
          if (getReq.result) return;
          const dGet = tx.objectStore('done').get(rec.entry_id);
          dGet.onsuccess = () => {
            if (dGet.result) return;
            created = true;
            tx.objectStore('done').put(rec);
            ob.put(item);
            for (const p of prepared) tx.objectStore('photos').put(p);
          };
        };
      });
      return created;
    },

    allDone: () => read('done', 'getAll'),
    putDone: (rec) => write('done', 'put', rec),
    /** Change some fields of one done record (`{sent: true}`, `{refused: 'bad_signature'}`); no-op if absent. */
    async patchDone(entryId, patch) {
      await run(['done'], 'readwrite', (tx) => {
        const s = tx.objectStore('done');
        const r = s.get(entryId);
        r.onsuccess = () => {
          if (r.result) s.put({ ...r.result, ...patch });
        };
      });
    },
    deleteDone: (id) => write('done', 'delete', id),
    async mergeServerDone(entries, vid) {
      let removed = [];
      await run(['done'], 'readwrite', (tx) => {
        const s = tx.objectStore('done');
        const r = s.getAll();
        r.onsuccess = () => {
          const map = new Map(r.result.map((rec) => [rec.entry_id, rec]));
          const before = new Map(map);
          removed = mergeServerEntries(map, entries, vid);
          for (const id of removed) s.delete(id);
          for (const [id, rec] of map) if (before.get(id) !== rec) s.put(rec);
        };
      });
      return removed;
    },

    allOutbox: () => read('outbox', 'getAll'),
    getOutbox: async (id) => (await read('outbox', 'get', id)) ?? null,
    putOutbox: (item) => write('outbox', 'put', item),
    deleteOutbox: (id) => write('outbox', 'delete', id),

    async getPhoto(id, n) {
      const p = await read('photos', 'get', [id, n]);
      return p ? new Blob([p.bytes], { type: p.mime }) : null;
    },
    deletePhoto: (id, n) => write('photos', 'delete', [id, n]),

    getValue: (k) => read('kv', 'get', k),
    setValue: (k, v) => write('kv', 'put', v, k),

    close: () => db.close(),
  };
}

/** openStore(), or the memory store if IndexedDB will not open. Check `store.durable` before promising anything. */
export async function openStoreOrMemory(opts) {
  try {
    return await openStore(opts);
  } catch {
    return createMemoryStore();
  }
}
