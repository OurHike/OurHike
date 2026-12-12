// What a challenge's tile shows, before any DOM: a photo, a trail-work icon, or a plain "photo to come" face
// (SPEC.md, `photo`: "No photo → the trail-work icon, or a plain 'photo to come' face for a hike"), and the
// colours of the trail-work "Tint" style the organiser picked (2026-12-11): a pale wash of the section's colour,
// the icon in full colour, a solid name band in the section's colour. Photos share the band.
//
// Pure, so the tests can check every challenge in content/challenges.json gets a face.

// The six section colours, from the approved Tint board (the wireframe build's poster palette, 2026-12-11). Each
// carries white text on its name band at 4.5:1 or better; the lightest, `plants` #3f7d3a, is 5.0:1 (the WCAG
// formula, run by tests/web/tiles.test.mjs; not measured on a phone in sun).
export const SECTION_COLOURS = {
  own: '#03633d',
  crew: '#b04a00',
  privy: '#6b4f2a',
  plants: '#3f7d3a',
  people: '#3d5f80',
  learn: '#5a4878',
};

// The Phosphor icon in front of each section's heading, from the same board.
export const SECTION_ICONS = {
  own: 'signpost',
  crew: 'hard-hat',
  privy: 'house-line',
  plants: 'plant',
  people: 'users-three',
  learn: 'book-open',
};

// A trail-work challenge with neither a photo nor an icon of its own (none today) falls back to its section's icon.
const FALLBACK_COLOUR = SECTION_COLOURS.own;

function parseHex(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(hex ?? ''));
  if (!m) throw new TypeError(`Not a #rrggbb colour: ${hex}`);
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function toHex(rgb) {
  return `#${rgb.map((v) => Math.round(Math.min(255, Math.max(0, v))).toString(16).padStart(2, '0')).join('')}`;
}

/** `a` moved `t` of the way toward `b`, channel by channel in sRGB: mix('#000000', '#ffffff', 0.5) → '#808080'. */
export function mix(a, b, t) {
  const x = parseHex(a);
  const y = parseHex(b);
  return toHex(x.map((v, i) => v + (y[i] - v) * t));
}

/**
 * The four colours of a Tint tile for a section, the same arithmetic as the board that was approved:
 *   c  the section colour (icon, name band)      d  c 22% toward black (pressed and done edges)
 *   p  c 88% toward white (the pale wash)        m  c 25% toward white (the small second icon)
 */
export function tintColours(section) {
  const c = SECTION_COLOURS[section] ?? FALLBACK_COLOUR;
  return { c, d: mix(c, '#000000', 0.22), p: mix(c, '#ffffff', 0.88), m: mix(c, '#ffffff', 0.25) };
}

/**
 * Where a challenge's photo would be, relative to index.html, or null when challenges.json names none.
 * tools/build_photos.py writes `<id>.jpg` (800×600) and `<id>-sm.jpg` (400×300) into web/data/photos/
 * (SPEC.md, "Tools"). The file can still be missing (the build not run, or a download that failed), so the
 * screens keep the face below as the fallback when the image does not load.
 */
export function photoPaths(challenge) {
  if (!challenge?.photo) return null;
  return { small: `data/photos/${challenge.id}-sm.jpg`, large: `data/photos/${challenge.id}.jpg` };
}

/** The face a tile shows when it has no photo, or when its photo fails to load. */
export function plainFace(challenge) {
  if (challenge.kind === 'work') {
    return {
      type: 'icon',
      icon: challenge.icon ?? SECTION_ICONS[challenge.section] ?? 'sparkle',
      icon2: challenge.icon ? (challenge.icon2 ?? null) : null,
    };
  }
  return { type: 'to-come' };
}

/**
 * The tile's face: `{type: 'photo', src, fallback}` when a photo is named, else plainFace().
 * `size` is 'small' (tiles) or 'large' (the challenge page and the celebration).
 */
export function tileFace(challenge, { size = 'small' } = {}) {
  const paths = photoPaths(challenge);
  const fallback = plainFace(challenge);
  if (paths) return { type: 'photo', src: paths[size], fallback };
  return fallback;
}

/**
 * "Photo: ATC · West Mountain Shelter". Every photo carries its credit (SPEC.md, `photo`: "always `credit` and
 * `licence`"); the licence is added when the credit does not already say it.
 */
export function photoCredit(challenge) {
  const p = challenge?.photo;
  if (!p?.credit) return '';
  const licence = p.licence && !String(p.credit).includes(p.licence) && !String(p.licence).includes(p.credit)
    ? ` (${p.licence})`
    : '';
  return `Photo: ${p.credit}${licence}${p.subject ? ` · ${p.subject}` : ''}`;
}
