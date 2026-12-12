// Talking to the Google Sheet through its Apps Script web app (SPEC.md, "The Apps Script web app").
//
// POSTs send a JSON body as `text/plain;charset=utf-8`, which is a "simple" request: the browser sends no CORS
// preflight, which Apps Script cannot answer. The script reads `e.postData.contents`. Every answer is JSON with an
// `ok` field; Apps Script answers through a redirect to script.googleusercontent.com, which fetch follows.
//
// Every failure is an ApiError, with `network: true` when the request never got an answer (no signal, a timeout,
// or a deployment that is not open to "Anyone", which the browser reports the same way) and `refused: true` when
// the script answered `ok: false`. The script's answer `{ok: false, error, retry}` (apps-script/README.md, "What
// Code.gs decides") carries `error` as `code` and `retry` as `retry`: `retry: false` means sending it again gets
// the same answer. Anything that is not a clear `retry: false` from the script is worth trying again.
//
// Identity is passed per call rather than read here, because the service worker sends queued entries too and
// cannot read localStorage: each outbox item carries the identity it was logged under. `null` means demo mode: the
// request carries no vid or sig, and `demo: true`, and the script files it on the Demo tab.

import { APPS_SCRIPT_URL, NOT_SET_UP } from '../config.js';
import { blobToBase64 } from './photos.js';

// Long enough for the script's own 30 s lock wait (SPEC.md) plus a ~0.7 MB photo on a weak rural signal. Picked,
// not measured (@unvalidated): too short and a slow upload that would have landed is cut off and sent again later;
// too long and a dead connection holds the "sending" state. What would settle it: upload times from a phone at a
// trailhead, which nobody has.
export const REQUEST_TIMEOUT_MS = 90_000;

export class ApiError extends Error {
  constructor(
    message,
    { network = false, refused = false, notSetUp = false, code = null, retry = true, status = null, body = null, cause } = {},
  ) {
    super(message, cause ? { cause } : undefined);
    this.name = 'ApiError';
    this.network = network;
    this.refused = refused;
    this.notSetUp = notSetUp;
    this.code = code;
    this.retry = retry;
    this.status = status;
    this.body = body;
  }
}

function withIdentity(body, identity) {
  return identity ? { ...body, vid: identity.vid, sig: identity.sig } : { ...body, demo: true };
}

/**
 * The client. `fetch` and `url` are injectable for tests. Methods:
 *   me(identity)                       GET  ?a=me&vid&sig   → {ok, demo, entries, tally}
 *                                      (identity null: GET ?a=me alone, which answers demo: true, the tally and no
 *                                      entries)
 *   events()                           GET  ?a=events       → {ok, synced_at, events}
 *   log(entry, identity)               POST {a:"log", …}    → {ok, duplicate}
 *   photo({entry_id, n, blob}, identity) POST {a:"photo", …} → {ok, file_id}
 */
export function createApi({
  url = APPS_SCRIPT_URL,
  fetch: fetchImpl = globalThis.fetch,
  timeoutMs = REQUEST_TIMEOUT_MS,
  notSetUp = url === APPS_SCRIPT_URL && NOT_SET_UP,
} = {}) {
  async function call(target, init = {}) {
    if (notSetUp) {
      throw new ApiError('The app is not connected to the Sheet yet: APPS_SCRIPT_URL in config.js is a placeholder', {
        notSetUp: true,
      });
    }
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      let res;
      try {
        res = await fetchImpl(target, { ...init, signal: ctrl.signal, redirect: 'follow' });
      } catch (err) {
        const timedOut = ctrl.signal.aborted;
        throw new ApiError(timedOut ? 'The Sheet took too long to answer' : 'Could not reach the Sheet', {
          network: true,
          cause: err,
        });
      }
      if (!res.ok) throw new ApiError(`The Sheet answered HTTP ${res.status}`, { status: res.status });
      let body;
      try {
        body = await res.json();
      } catch (err) {
        // Apps Script answers some failures (quota, a broken deployment) with an HTML page.
        throw new ApiError('The Sheet answered with something that is not JSON', { status: res.status, cause: err });
      }
      if (!body || body.ok !== true) {
        throw new ApiError(body?.error ? String(body.error) : 'The Sheet refused the request', {
          refused: true,
          code: body?.error ? String(body.error) : null,
          retry: body?.retry !== false,
          status: res.status,
          body,
        });
      }
      return body;
    } finally {
      clearTimeout(timer);
    }
  }

  function get(params) {
    const target = new URL(url);
    for (const [k, v] of Object.entries(params)) target.searchParams.set(k, v);
    return call(target.href, { method: 'GET' });
  }

  function post(body) {
    return call(url, {
      method: 'POST',
      headers: { 'Content-Type': 'text/plain;charset=utf-8' },
      body: JSON.stringify(body),
    });
  }

  return {
    async me(identity) {
      return get(identity ? { a: 'me', vid: identity.vid, sig: identity.sig } : { a: 'me' });
    },
    async events() {
      return get({ a: 'events' });
    },
    async log(entry, identity) {
      return post(withIdentity({ a: 'log', entry }, identity));
    },
    async photo({ entry_id, n, blob }, identity) {
      const data_b64 = await blobToBase64(blob);
      return post(withIdentity({ a: 'photo', entry_id, n, mime: 'image/jpeg', data_b64 }, identity));
    },
  };
}
