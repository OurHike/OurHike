import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  ENCODE_PLAN,
  PHOTO_MAX_B64,
  PHOTO_MAX_SIDE,
  PHOTO_QUALITY,
  SHEET_MAX_B64,
  base64Length,
  blobToBase64,
  bytesToBase64,
  fitWithin,
} from '../../web/js/photos.js';

describe('photos.js fitWithin(): the size a photo is redrawn at', () => {
  it('shrinks a 4032×3024 phone photo to 1600×1200, keeping 4:3', () => {
    assert.deepEqual(fitWithin(4032, 3024), { width: 1600, height: 1200, scale: 1600 / 4032 });
  });

  it('shrinks a portrait photo by its long side, which is its height', () => {
    const r = fitWithin(3024, 4032);
    assert.equal(r.height, 1600);
    assert.equal(r.width, 1200);
  });

  it('never enlarges a photo already inside 1600 px', () => {
    assert.deepEqual(fitWithin(800, 600), { width: 800, height: 600, scale: 1 });
  });

  it('leaves a photo exactly 1600 px long alone', () => {
    assert.equal(fitWithin(1600, 900).scale, 1);
  });

  it('keeps a very thin panorama at least 1 px tall', () => {
    const r = fitWithin(20000, 3);
    assert.equal(r.width, 1600);
    assert.equal(r.height, 1);
  });

  it('rounds to whole pixels', () => {
    const r = fitWithin(3000, 2001);
    assert.equal(r.width, 1600);
    assert.equal(r.height, 1067); // 2001 × 1600/3000 = 1067.2
  });

  it('throws on a photo with no size, rather than drawing a 0×0 canvas', () => {
    assert.throws(() => fitWithin(0, 100), RangeError);
    assert.throws(() => fitWithin(NaN, 100), RangeError);
  });

  it('honours a smaller max for the step-down plan', () => {
    assert.equal(fitWithin(4032, 3024, 1200).width, 1200);
  });
});

describe('photos.js settings match SPEC.md', () => {
  it('starts at 1600 px and quality 0.8, and only steps down after that', () => {
    assert.equal(PHOTO_MAX_SIDE, 1600);
    assert.equal(PHOTO_QUALITY, 0.8);
    assert.deepEqual(ENCODE_PLAN[0], { max: 1600, quality: 0.8 });
    for (let i = 1; i < ENCODE_PLAN.length; i++) {
      assert.ok(ENCODE_PLAN[i].max <= ENCODE_PLAN[i - 1].max && ENCODE_PLAN[i].quality <= ENCODE_PLAN[i - 1].quality);
    }
  });
});

describe('photos.js base64', () => {
  it('base64Length() is 4 characters per 3 bytes, padded', () => {
    assert.equal(base64Length(0), 0);
    assert.equal(base64Length(1), 4);
    assert.equal(base64Length(3), 4);
    assert.equal(base64Length(4), 8);
    assert.equal(base64Length(750_000), 1_000_000);
  });

  it('keeps the soft target under the Sheet’s hard photo_too_large limit', () => {
    assert.ok(PHOTO_MAX_B64 < SHEET_MAX_B64);
  });

  it('a 750,000-byte JPEG is the largest that fits the ~1 MB base64 target', () => {
    assert.ok(base64Length(750_000) <= PHOTO_MAX_B64);
    assert.ok(base64Length(750_003) > PHOTO_MAX_B64);
  });

  it('bytesToBase64() matches Node’s own encoder on every byte value', () => {
    const bytes = new Uint8Array(256).map((_, i) => i);
    assert.equal(bytesToBase64(bytes), Buffer.from(bytes).toString('base64'));
  });

  it('bytesToBase64() handles more than one 32 KB chunk without dropping a byte', () => {
    const bytes = new Uint8Array(100_001).map((_, i) => (i * 31) & 0xff);
    const b64 = bytesToBase64(bytes);
    assert.equal(b64, Buffer.from(bytes).toString('base64'));
    assert.equal(b64.length, base64Length(bytes.length));
  });

  it('blobToBase64() encodes a Blob’s bytes with no data: prefix', async () => {
    const blob = new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xe0])], { type: 'image/jpeg' });
    assert.equal(await blobToBase64(blob), '/9j/4A==');
  });
});
