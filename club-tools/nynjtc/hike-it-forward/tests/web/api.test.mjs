import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { ApiError, createApi } from '../../web/js/api.js';

const URL_ = 'https://script.google.com/macros/s/TEST/exec';
const ME = { vid: '0035e00000AbCdEFGH', sig: 'b'.repeat(64) };

/** A fetch that records each request and answers with `reply(request)`: {status, json} or a thrown error. */
function fakeFetch(reply = () => ({ json: { ok: true } })) {
  const requests = [];
  const fetch = async (url, init) => {
    const req = { url: String(url), method: init.method, headers: init.headers ?? {}, body: init.body, init };
    requests.push(req);
    const r = await reply(req);
    return {
      ok: (r.status ?? 200) < 400,
      status: r.status ?? 200,
      json: async () => {
        if (r.text !== undefined) throw new SyntaxError('Unexpected token <');
        return r.json;
      },
    };
  };
  fetch.requests = requests;
  return fetch;
}

describe('api.js POSTs (SPEC.md: text/plain JSON, so no CORS preflight)', () => {
  it('log() posts {a:"log", vid, sig, entry} as text/plain;charset=utf-8', async () => {
    const fetch = fakeFetch(() => ({ json: { ok: true, duplicate: false } }));
    const api = createApi({ url: URL_, fetch, notSetUp: false });
    const entry = { entry_id: 'e1', challenge_id: 'H01', done_on: '2027-04-01', trail: 'AT', photo_count: 0 };
    assert.deepEqual(await api.log(entry, ME), { ok: true, duplicate: false });
    const [req] = fetch.requests;
    assert.equal(req.url, URL_);
    assert.equal(req.method, 'POST');
    assert.equal(req.headers['Content-Type'], 'text/plain;charset=utf-8');
    assert.deepEqual(JSON.parse(req.body), { a: 'log', entry, vid: ME.vid, sig: ME.sig });
  });

  it('log() in demo mode sends no vid or sig, and says demo', async () => {
    const fetch = fakeFetch();
    await createApi({ url: URL_, fetch, notSetUp: false }).log({ entry_id: 'e1' }, null);
    const body = JSON.parse(fetch.requests[0].body);
    assert.equal(body.vid, undefined);
    assert.equal(body.sig, undefined);
    assert.equal(body.demo, true);
  });

  it('photo() posts one photo as base64 JPEG with its entry_id and number', async () => {
    const fetch = fakeFetch(() => ({ json: { ok: true, file_id: 'f1' } }));
    const api = createApi({ url: URL_, fetch, notSetUp: false });
    const blob = new Blob([new Uint8Array([0xff, 0xd8, 0xff])], { type: 'image/jpeg' });
    await api.photo({ entry_id: 'e1', n: 2, blob }, ME);
    assert.deepEqual(JSON.parse(fetch.requests[0].body), {
      a: 'photo',
      entry_id: 'e1',
      n: 2,
      mime: 'image/jpeg',
      data_b64: '/9j/',
      vid: ME.vid,
      sig: ME.sig,
    });
  });
});

describe('api.js GETs', () => {
  it('me() asks ?a=me with vid and sig', async () => {
    const fetch = fakeFetch(() => ({ json: { ok: true, entries: [], tally: {} } }));
    await createApi({ url: URL_, fetch, notSetUp: false }).me(ME);
    const u = new URL(fetch.requests[0].url);
    assert.equal(u.searchParams.get('a'), 'me');
    assert.equal(u.searchParams.get('vid'), ME.vid);
    assert.equal(u.searchParams.get('sig'), ME.sig);
    assert.equal(fetch.requests[0].method, 'GET');
  });

  it('me(null) asks ?a=me alone, for the demo-mode tally', async () => {
    const fetch = fakeFetch(() => ({ json: { ok: true, demo: true, entries: [], tally: { done: 4 } } }));
    const answer = await createApi({ url: URL_, fetch, notSetUp: false }).me(null);
    assert.equal(new URL(fetch.requests[0].url).search, '?a=me');
    assert.deepEqual(answer.tally, { done: 4 });
  });

  it('events() asks ?a=events', async () => {
    const fetch = fakeFetch(() => ({ json: { ok: true, synced_at: 'x', events: [] } }));
    await createApi({ url: URL_, fetch, notSetUp: false }).events();
    assert.equal(new URL(fetch.requests[0].url).search, '?a=events');
  });
});

describe('api.js failures become ApiError with what the queue needs to decide', () => {
  const call = (reply) => createApi({ url: URL_, fetch: fakeFetch(reply), notSetUp: false }).log({}, ME);

  it('no answer at all is network: true, worth retrying', async () => {
    const err = await call(() => {
      throw new TypeError('Failed to fetch');
    }).catch((e) => e);
    assert.ok(err instanceof ApiError);
    assert.equal(err.network, true);
    assert.equal(err.retry, true);
  });

  it('{ok:false, error, retry:false} from Code.gs is refused, carries the code, and is not worth retrying', async () => {
    const err = await call(() => ({ json: { ok: false, error: 'bad_signature', retry: false } })).catch((e) => e);
    assert.equal(err.refused, true);
    assert.equal(err.code, 'bad_signature');
    assert.equal(err.retry, false);
  });

  it('{ok:false, error:"busy", retry:true} is refused but worth retrying', async () => {
    const err = await call(() => ({ json: { ok: false, error: 'busy', retry: true } })).catch((e) => e);
    assert.equal(err.refused, true);
    assert.equal(err.retry, true);
  });

  it('a refusal with no retry flag at all is treated as worth retrying, never as final', async () => {
    const err = await call(() => ({ json: { ok: false } })).catch((e) => e);
    assert.equal(err.retry, true);
  });

  it('an HTML error page (not JSON) is worth retrying', async () => {
    const err = await call(() => ({ text: '<html>Service invoked too many times</html>' })).catch((e) => e);
    assert.equal(err.network, false);
    assert.equal(err.retry, true);
  });

  it('an HTTP 500 is worth retrying', async () => {
    const err = await call(() => ({ status: 500, json: {} })).catch((e) => e);
    assert.equal(err.status, 500);
    assert.equal(err.retry, true);
  });

  it('a request that never answers is cut off after timeoutMs and reported as network', async () => {
    const hang = (_url, init) =>
      new Promise((_resolve, reject) => init.signal.addEventListener('abort', () => reject(new Error('aborted'))));
    const api = createApi({ url: URL_, fetch: hang, notSetUp: false, timeoutMs: 20 });
    const err = await api.events().catch((e) => e);
    assert.equal(err.network, true);
    assert.match(err.message, /too long/);
  });

  it('sends nothing while config.js still has the placeholder URL, and says so', async () => {
    const fetch = fakeFetch();
    const err = await createApi({ fetch }).log({}, ME).catch((e) => e);
    assert.equal(err.notSetUp, true);
    assert.equal(fetch.requests.length, 0);
  });
});
