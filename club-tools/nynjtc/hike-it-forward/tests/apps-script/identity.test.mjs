// The signed volunteer id (SPEC.md, "Identity"): hmacHex, safeEqual, and how doGet a=me treats a right, wrong or
// missing signature.

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { entry, loadCodeGs, OTHER_VID, SECRET, sign, VID } from './harness.mjs';

const APEX_SIGNER = join(
  dirname(fileURLToPath(import.meta.url)),
  '..',
  '..',
  'salesforce',
  'force-app',
  'main',
  'default',
  'classes',
  'HikeItForwardSign.cls',
);

// Invented secrets either side of SECRET_MIN_CHARS (32): the shape `openssl rand -hex 32` prints, cut short.
const HEX_32 = '0123456789abcdef'.repeat(2);
const HEX_31 = HEX_32.slice(0, 31);

test('hmacHex gives RFC 4231 test case 2 (key "Jefe") through the signed bytes Apps Script returns', () => {
  const gs = loadCodeGs();
  assert.equal(
    gs.ctx.hmacHex('what do ya want for nothing?', 'Jefe'),
    '5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843',
  );
});

test('hmacHex of a ContactId matches Node crypto, as 64 lower-case hex characters', () => {
  const gs = loadCodeGs();
  const hex = gs.ctx.hmacHex(VID, SECRET);
  assert.equal(hex, sign(VID));
  assert.match(hex, /^[0-9a-f]{64}$/);
});

test('safeEqual is true only for identical strings', () => {
  const { ctx } = loadCodeGs();
  const sig = sign(VID);
  assert.equal(ctx.safeEqual(sig, sig), true);
  assert.equal(ctx.safeEqual(sig, `${sig.slice(0, -1)}${sig.endsWith('0') ? '1' : '0'}`), false);
  assert.equal(ctx.safeEqual(sig, sig.slice(1)), false);
  assert.equal(ctx.safeEqual(sig, undefined), false);
  assert.equal(ctx.safeEqual(undefined, undefined), false);
});

test('a=me with the right signature answers as that volunteer, not demo', () => {
  const answer = loadCodeGs().get({ a: 'me', vid: VID, sig: sign(VID) });
  assert.equal(answer.ok, true);
  assert.equal(answer.demo, false);
  assert.deepEqual(answer.entries, []);
});

test('a=me accepts the signature in upper case: hex means the same in either case', () => {
  const answer = loadCodeGs().get({ a: 'me', vid: VID, sig: sign(VID).toUpperCase() });
  assert.equal(answer.ok, true);
});

test("a=me refuses one changed character, another volunteer's signature, or none, and does not retry", () => {
  const gs = loadCodeGs();
  const sig = sign(VID);
  const flipped = `${sig.slice(0, -1)}${sig.endsWith('0') ? '1' : '0'}`;
  for (const bad of [flipped, sign(OTHER_VID), sign(VID, 'another-secret'), '', undefined]) {
    const answer = gs.get({ a: 'me', vid: VID, sig: bad });
    assert.deepEqual(answer, { ok: false, error: 'bad_signature', retry: false }, `sig ${bad}`);
  }
});

test('a=me without a vid is demo mode: no entries, the season tally still there', () => {
  const answer = loadCodeGs().get({ a: 'me' });
  assert.equal(answer.ok, true);
  assert.equal(answer.demo, true);
  assert.deepEqual(answer.entries, []);
  assert.deepEqual(answer.tally, { done: 0, hikes: 0, work: 0, photos: 0 });
});

test('a signed request with no SECRET in Script Properties says not_configured and asks the phone to retry', () => {
  const answer = loadCodeGs({ props: { SECRET: undefined } }).get({ a: 'me', vid: VID, sig: sign(VID) });
  assert.deepEqual(answer, { ok: false, error: 'not_configured', retry: true });
});

test('a SECRET still set to REPLACE_ME, in any case, refuses even a signature made with it: not_configured', () => {
  // REPLACE_ME is printed in the public repository, so anybody could compute this signature.
  for (const placeholder of ['REPLACE_ME', 'replace_me', ' REPLACE_ME\n']) {
    const gs = loadCodeGs({ props: { SECRET: placeholder } });
    const forged = sign(VID, placeholder.trim());
    assert.deepEqual(gs.get({ a: 'me', vid: VID, sig: forged }), { ok: false, error: 'not_configured', retry: true });
  }
});

test('a SECRET shorter than 32 characters refuses even a signature made with it: not_configured, retry', () => {
  // One volunteer's link is a vid and its signature: enough to test guesses at the secret offline, and a short
  // secret takes fewer guesses to find. Whoever finds it can sign as anyone.
  for (const short of [HEX_31, 'x', 'a-memorable-pass-phrase']) {
    const gs = loadCodeGs({ props: { SECRET: short } });
    const forged = sign(VID, short);
    assert.deepEqual(gs.get({ a: 'me', vid: VID, sig: forged }), { ok: false, error: 'not_configured', retry: true });
    assert.deepEqual(gs.post({ a: 'log', vid: VID, sig: forged, entry: entry() }), {
      ok: false,
      error: 'not_configured',
      retry: true,
    });
    assert.deepEqual(gs.book.log, [], `nothing written with SECRET ${JSON.stringify(short)}`);
    assert.equal(gs.get({ a: 'me' }).demo, true, 'demo mode still answers: it needs no SECRET');
  }
});

test('a SECRET of exactly 32 characters is long enough to verify a signature', () => {
  const answer = loadCodeGs({ props: { SECRET: HEX_32 } }).get({ a: 'me', vid: VID, sig: sign(VID, HEX_32) });
  assert.equal(answer.ok, true);
  assert.equal(answer.demo, false);
});

test("a SECRET's length is counted after trimming: 31 characters with spaces around them are still too short", () => {
  const padded = `   ${HEX_31}   \n`;
  assert.ok(padded.length > 32, 'precondition: long enough before trimming');
  const gs = loadCodeGs({ props: { SECRET: padded } });
  assert.deepEqual(gs.get({ a: 'me', vid: VID, sig: sign(VID, HEX_31) }), {
    ok: false,
    error: 'not_configured',
    retry: true,
  });
});

test('Code.gs and HikeItForwardSign.cls refuse a secret below the same number of characters, 32', () => {
  const apex = readFileSync(APEX_SIGNER, 'utf8').match(/Integer SECRET_MIN_CHARS = (\d+);/);
  assert.ok(apex, 'HikeItForwardSign.cls declares SECRET_MIN_CHARS');
  const gs = loadCodeGs();
  assert.equal(gs.run('SECRET_MIN_CHARS'), 32);
  assert.equal(Number(apex[1]), gs.run('SECRET_MIN_CHARS'));
});

test('no answer and no line in the execution log carries SECRET, whether it is long enough or too short', () => {
  for (const secret of [SECRET, HEX_31]) {
    const gs = loadCodeGs({ props: { SECRET: secret } });
    const answers = [
      gs.get({ a: 'me', vid: VID, sig: sign(VID, secret) }),
      gs.get({ a: 'me', vid: VID, sig: sign(OTHER_VID, secret) }),
      gs.post({ a: 'log', vid: VID, sig: sign(VID, secret), entry: entry() }),
    ];
    // A failure after the signature check: guard_ writes the exception's stack to the log.
    gs.ctx.SpreadsheetApp.getActiveSpreadsheet = () => {
      throw new Error('Service Spreadsheets timed out');
    };
    answers.push(gs.get({ a: 'me', vid: VID, sig: sign(VID, secret) }));
    const logged = JSON.stringify(gs.logs.map((line) => line.map(String)));
    if (secret === SECRET) assert.match(logged, /timed out/, 'precondition: the server_error path wrote to the log');
    assert.ok(!JSON.stringify(answers).includes(secret), `an answer carries the ${secret.length}-character SECRET`);
    assert.ok(!logged.includes(secret), `the log carries the ${secret.length}-character SECRET`);
  }
});

test('demo mode needs no SECRET: an unsigned a=me answers before the organiser has set one', () => {
  const answer = loadCodeGs({ props: { SECRET: undefined } }).get({ a: 'me' });
  assert.equal(answer.ok, true);
  assert.equal(answer.demo, true);
});

test('a SECRET pasted with a trailing newline still verifies: the property is trimmed', () => {
  const answer = loadCodeGs({ props: { SECRET: `${SECRET}\n` } }).get({ a: 'me', vid: VID, sig: sign(VID) });
  assert.equal(answer.ok, true);
  assert.equal(answer.demo, false);
});

test('doGet with no or an unknown a answers unknown_action as JSON', () => {
  const gs = loadCodeGs();
  assert.deepEqual(gs.get({}), { ok: false, error: 'unknown_action', retry: false });
  assert.deepEqual(gs.get({ a: 'drop_tables' }), { ok: false, error: 'unknown_action', retry: false });
  assert.equal(gs.ctx.doGet({ parameter: {} }).mimeType, 'application/json');
});
