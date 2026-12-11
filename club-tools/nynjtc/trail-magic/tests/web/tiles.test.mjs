import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { SECTION_COLOURS, SECTION_ICONS, mix, photoCredit, photoPaths, plainFace, tileFace, tintColours } from '../../web/js/tiles.js';
import { realContent } from './helpers.mjs';

const content = realContent();

// WCAG 2.x relative luminance and contrast ratio, from the definition.
function luminance(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const lin = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}
const contrast = (a, b) => {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};

describe('tiles.js tileFace(): every challenge has a face', () => {
  it('gives each of the 101 challenges a photo, an icon or "photo to come"', () => {
    for (const c of content.challenges) {
      const face = tileFace(c);
      assert.ok(['photo', 'icon', 'to-come'].includes(face.type), c.id);
      if (face.type === 'photo') assert.ok(['icon', 'to-come'].includes(face.fallback.type), `${c.id} fallback`);
    }
  });

  it('points a photo at web/data/photos/<id>-sm.jpg for tiles and <id>.jpg for the large picture', () => {
    const c = content.byId.get('H03');
    assert.deepEqual(photoPaths(c), { small: 'data/photos/H03-sm.jpg', large: 'data/photos/H03.jpg' });
    assert.equal(tileFace(c, { size: 'large' }).src, 'data/photos/H03.jpg');
  });

  it('shows a hike with no photo as "photo to come" (H12 Slide Rule names none)', () => {
    assert.deepEqual(tileFace(content.byId.get('H12')), { type: 'to-come' });
  });

  it('shows trail work with no photo as its icon and its small second icon (W24 Creek Freak: fish, trash)', () => {
    assert.deepEqual(tileFace(content.byId.get('W24')), { type: 'icon', icon: 'fish', icon2: 'trash' });
  });

  it("falls back to a photo'd trail-work challenge's section icon if the photo does not load", () => {
    assert.deepEqual(plainFace(content.byId.get('W04')), { type: 'icon', icon: SECTION_ICONS.own, icon2: null });
  });
});

describe('tiles.js Tint colours', () => {
  it('mixes in sRGB: halfway from black to white is #808080', () => {
    assert.equal(mix('#000000', '#ffffff', 0.5), '#808080');
  });

  it('makes the wash pale and keeps the band the section colour', () => {
    const t = tintColours('own');
    assert.equal(t.c, SECTION_COLOURS.own);
    assert.ok(luminance(t.p) > 0.8, `wash ${t.p} should be pale`);
  });

  it('carries white text on every section band at 4.5:1 or better (WCAG 1.4.3, normal text)', () => {
    for (const [key, hex] of Object.entries(SECTION_COLOURS)) {
      assert.ok(contrast(hex, '#ffffff') >= 4.5, `${key} ${hex}: ${contrast(hex, '#ffffff').toFixed(2)}:1`);
    }
  });

  it('has a colour and an icon for every section challenges.json lists', () => {
    for (const key of Object.keys(content.sections)) {
      assert.ok(SECTION_COLOURS[key], key);
      assert.ok(SECTION_ICONS[key], key);
    }
  });
});

describe('tiles.js photoCredit()', () => {
  it('names the photographer and what it shows', () => {
    assert.equal(photoCredit(content.byId.get('H03')), 'Photo: ATC · West Mountain Shelter');
  });

  it('does not repeat a licence the credit already states', () => {
    assert.equal(photoCredit(content.byId.get('H44')), 'Photo: Zeete (Wikimedia Commons, CC BY-SA 3.0)');
  });

  it('is empty for a challenge with no photo', () => {
    assert.equal(photoCredit(content.byId.get('H12')), '');
  });
});
