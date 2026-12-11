// The signed volunteer id (SPEC.md, "Identity"): hmacHex, safeEqual, and how doGet a=me treats a right, wrong or
// missing signature.

import assert from 'node:assert/strict';
import { test } from 'node:test';

import { loadCodeGs, OTHER_VID, SECRET, sign, VID } from './harness.mjs';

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
