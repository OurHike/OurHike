import assert from 'node:assert/strict';
import { beforeEach, describe, it } from 'node:test';

import {
  _resetForTests,
  forgetIdentity,
  getIdentity,
  getName,
  initIdentity,
  isBrokenLink,
  isDemo,
  readIdentityFromUrl,
  setName,
} from '../../web/js/identity.js';
import { fakeStorage } from './helpers.mjs';

const VID = '0035e00000AbCdEFGH';
const SIG = 'c0ffee'.repeat(10) + 'beef';
const APP = 'https://hikeitforward.example.org/';

beforeEach(() => _resetForTests());

describe('identity.js isBrokenLink()', () => {
  it('is true for a link that carries vid or sig but not a well-formed pair (the review opened ?vid=003TEST&sig=abc)', () => {
    assert.equal(isBrokenLink(`${APP}?vid=003TEST&sig=abc`), true);
    assert.equal(isBrokenLink(`${APP}?vid=${VID}`), true);
    assert.equal(isBrokenLink(`${APP}?vid=${VID}&sig=${SIG.slice(0, 40)}`), true);
  });

  it('is false for a good pair, and for a link with neither (a plain demo open)', () => {
    assert.equal(isBrokenLink(`${APP}?vid=${VID}&sig=${SIG}`), false);
    assert.equal(isBrokenLink(APP), false);
    assert.equal(isBrokenLink(`${APP}#/season`), false);
    assert.equal(isBrokenLink('not a url'), false);
  });
});

describe('identity.js readIdentityFromUrl()', () => {
  it('reads vid and sig from the dashboard link', () => {
    assert.deepEqual(readIdentityFromUrl(`${APP}?vid=${VID}&sig=${SIG}`), { vid: VID, sig: SIG });
  });

  it('lower-cases the hex signature', () => {
    assert.equal(readIdentityFromUrl(`${APP}?vid=${VID}&sig=${SIG.toUpperCase()}`).sig, SIG);
  });

  it('returns null when either is missing', () => {
    assert.equal(readIdentityFromUrl(`${APP}?vid=${VID}`), null);
    assert.equal(readIdentityFromUrl(`${APP}?sig=${SIG}`), null);
    assert.equal(readIdentityFromUrl(APP), null);
  });

  it('returns null for a signature that is not 64 hex digits, or an id that is not 15 or 18 characters', () => {
    assert.equal(readIdentityFromUrl(`${APP}?vid=${VID}&sig=${SIG.slice(1)}`), null);
    assert.equal(readIdentityFromUrl(`${APP}?vid=${VID}&sig=${'z'.repeat(64)}`), null);
    assert.equal(readIdentityFromUrl(`${APP}?vid=003abc&sig=${SIG}`), null);
    assert.equal(readIdentityFromUrl(`${APP}?vid=${VID}<x>&sig=${SIG}`), null);
  });

  it('accepts a 15-character Salesforce id as well as an 18-character one', () => {
    assert.ok(readIdentityFromUrl(`${APP}?vid=${VID.slice(0, 15)}&sig=${SIG}`));
  });
});

describe('identity.js initIdentity() and isDemo()', () => {
  it('stores the pair on first open, so the app keeps it when opened again without one', () => {
    const storage = fakeStorage();
    initIdentity({ href: `${APP}?vid=${VID}&sig=${SIG}`, storage });
    _resetForTests();
    assert.deepEqual(initIdentity({ href: APP, storage }), { vid: VID, sig: SIG });
    assert.equal(isDemo({ storage }), false);
  });

  it('is demo mode with nothing in the URL and nothing stored', () => {
    const storage = fakeStorage();
    assert.equal(initIdentity({ href: APP, storage }), null);
    assert.equal(isDemo({ storage }), true);
  });

  it('lets a new pair in the URL replace a stored one (a shared phone, another volunteer)', () => {
    const storage = fakeStorage();
    initIdentity({ href: `${APP}?vid=${VID}&sig=${SIG}`, storage });
    const other = { vid: '0035e00000ZzZzZZZZ', sig: 'a'.repeat(64) };
    initIdentity({ href: `${APP}?vid=${other.vid}&sig=${other.sig}`, storage });
    assert.deepEqual(getIdentity({ storage }), other);
  });

  it('keeps the stored pair when the URL carries a malformed one', () => {
    const storage = fakeStorage();
    initIdentity({ href: `${APP}?vid=${VID}&sig=${SIG}`, storage });
    initIdentity({ href: `${APP}?vid=${VID}&sig=nope`, storage });
    assert.deepEqual(getIdentity({ storage }), { vid: VID, sig: SIG });
  });

  it('ignores stored junk rather than sending it', () => {
    const storage = fakeStorage({ 'tm.identity': '{"vid":"x","sig":"y"}' });
    assert.equal(initIdentity({ href: APP, storage }), null);
  });

  it('still works for the session when storage throws on every call', () => {
    const broken = {
      getItem() {
        throw new Error('SecurityError');
      },
      setItem() {
        throw new Error('QuotaExceededError');
      },
      removeItem() {},
    };
    assert.deepEqual(initIdentity({ href: `${APP}?vid=${VID}&sig=${SIG}`, storage: broken }), { vid: VID, sig: SIG });
    assert.equal(isDemo({ storage: broken }), false);
  });

  it('forgetIdentity() goes back to demo mode', () => {
    const storage = fakeStorage();
    initIdentity({ href: `${APP}?vid=${VID}&sig=${SIG}`, storage });
    forgetIdentity({ storage });
    assert.equal(isDemo({ storage }), true);
    _resetForTests();
    assert.equal(getIdentity({ storage }), null);
  });
});

describe('identity.js getName() and setName()', () => {
  it('keeps what the volunteer asked to be called, trimmed, on this phone', () => {
    const storage = fakeStorage();
    setName('  Sam  ', { storage });
    assert.equal(getName({ storage }), 'Sam');
  });
});
