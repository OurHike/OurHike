// What the map draws, as plain data: GeoJSON for the trails, the challenge places, the Deli Blaze stops and the
// volunteer's own trail-work spots, and the pixels of the diamond images the map's symbol layers use. map.js hands
// these to MapLibre; nothing here touches the DOM or MapLibre, so the tests run it in Node.
//
// Colours are SPEC.md's "Trails by blaze" (the organiser's pick, 2026-12-11): the AT white #fffdf7 on a dark casing
// #26302b, the Long Path aqua #0d8f96 (OurHike's client/src/lib/blaze.ts), the Highlands Trail teal #0b7f86 with
// diamonds along the line. A challenge place is a larger diamond, hollow while to do and filled when done.

import { TRAIL_CODES, placedChallenges } from './content.js';

export const COLOURS = {
  at: '#fffdf7',
  casing: '#26302b',
  lp: '#0d8f96',
  ht: '#0b7f86',
  // The to-do diamond's paper and the done diamond's amber are the wireframes' (OurHike's map palette,
  // --oh-paper and --oh-yel); the stroke is its stone. Telling the two diamonds apart on a phone in sun is
  // @unvalidated: the wireframes' notes ask for exactly that check on a real phone.
  todo: '#fffdf7',
  done: '#d69a2d',
  stroke: '#2b2620',
  selectedHalo: 'rgba(214,154,45,0.45)',
  work: '#c1611a',
  deli: '#cc5500',
};

export const FILTERS = [
  { key: 'all', label: 'All' },
  { key: 'hikes', label: 'Hikes' },
  { key: 'mine', label: 'Mine' },
];

/** web/data/trails.json (`{AT: [line…], LP: […], HT: […]}`, each line `[[lon, lat], …]`) as one feature per trail. */
export function trailsGeoJSON(trails) {
  return {
    type: 'FeatureCollection',
    features: TRAIL_CODES.filter((t) => Array.isArray(trails?.[t]) && trails[t].length > 0).map((t) => ({
      type: 'Feature',
      properties: { trail: t },
      geometry: { type: 'MultiLineString', coordinates: trails[t] },
    })),
  };
}

/** [[west, south], [east, north]] around every coordinate given (lines, or points as [[lon, lat]]), or null. */
export function boundsOf(coordinateLists) {
  let w = Infinity;
  let s = Infinity;
  let e = -Infinity;
  let n = -Infinity;
  for (const list of coordinateLists) {
    for (const [lon, lat] of list) {
      if (!Number.isFinite(lon) || !Number.isFinite(lat)) continue;
      w = Math.min(w, lon);
      e = Math.max(e, lon);
      s = Math.min(s, lat);
      n = Math.max(n, lat);
    }
  }
  return Number.isFinite(w) ? [[w, s], [e, n]] : null;
}

/** The bounds of all three trails, or null when trails.json had no lines. */
export function trailsBounds(trails) {
  return boundsOf(TRAIL_CODES.flatMap((t) => trails?.[t] ?? []));
}

// Length of a line in degrees, with longitude shrunk by cos(latitude) so east-west and north-south compare fairly.
// Good enough to pick "the longest piece" of a trail; not a distance anybody reads.
function roughLength(line) {
  let total = 0;
  for (let i = 1; i < line.length; i++) {
    const [x0, y0] = line[i - 1];
    const [x1, y1] = line[i];
    const k = Math.cos(((y0 + y1) / 2) * (Math.PI / 180));
    total += Math.hypot((x1 - x0) * k, y1 - y0);
  }
  return total;
}

/**
 * Where a trail's name pill sits, so it covers as little as possible: of the trail's own vertices that lie inside
 * `within` ([[w, s], [e, n]], usually the middle of the first view), the one farthest from every point in `avoid`
 * (the diamonds, and the pills already placed). Derived from the data, so a pill can never float off its trail
 * after trails.json is rebuilt; the wireframes placed theirs by hand. With nothing to avoid, or no vertex inside
 * `within`, it is the middle vertex of the trail's longest piece. Distances are rough (longitude shrunk by
 * cos(latitude)); good enough to find open space, not a distance anybody reads.
 */
export function labelPoint(lines, { avoid = [], within = null } = {}) {
  let longest = null;
  let longestLen = -1;
  for (const line of lines ?? []) {
    if (!Array.isArray(line) || line.length === 0) continue;
    const len = roughLength(line);
    if (len > longestLen) {
      longest = line;
      longestLen = len;
    }
  }
  if (!longest) return null;
  const fallback = longest[Math.floor(longest.length / 2)];
  if (!avoid.length) return fallback;
  const inside = ([lon, lat]) =>
    !within || (lon >= within[0][0] && lon <= within[1][0] && lat >= within[0][1] && lat <= within[1][1]);
  let best = null;
  let bestGap = -1;
  for (const line of lines) {
    for (const v of line ?? []) {
      if (!inside(v)) continue;
      const k = Math.cos(v[1] * (Math.PI / 180));
      let gap = Infinity;
      for (const [x, y] of avoid) gap = Math.min(gap, Math.hypot((x - v[0]) * k, y - v[1]));
      if (gap > bestGap) {
        best = v;
        bestGap = gap;
      }
    }
  }
  return best ?? fallback;
}

/** `bounds` with `fraction` of its width and height taken off each side: shrink([[0,0],[10,10]], 0.2) → [[2,2],[8,8]]. */
export function shrinkBounds(bounds, fraction) {
  const [[w, s], [e, n]] = bounds;
  const dx = (e - w) * fraction;
  const dy = (n - s) * fraction;
  return [
    [w + dx, s + dy],
    [e - dx, n - dy],
  ];
}

/**
 * The challenge places for a map filter, as points with `{id, name, kind, done}`:
 *   all    every challenge with a map spot (`at`); every one of them is a hike today
 *   hikes  the hikes among them
 *   mine   only the ones done
 */
export function challengePlaces(content, done, filter = 'all') {
  const features = placedChallenges(content)
    .filter((c) => filter !== 'hikes' || c.kind === 'hike')
    .map((c) => ({ c, isDone: done.has(c.id) }))
    .filter(({ isDone }) => filter !== 'mine' || isDone)
    .map(({ c, isDone }) => ({
      type: 'Feature',
      id: c.id,
      properties: { id: c.id, name: c.name, kind: c.kind, done: isDone },
      geometry: { type: 'Point', coordinates: [c.at.lon, c.at.lat] },
    }));
  return { type: 'FeatureCollection', features };
}

/**
 * The Deli Blaze stops (SPEC.md: "H44 Deli Blaze only: verified food stops … shown as map points"), from any
 * challenge that carries `stops`. Under "Mine" they show only once their challenge is done.
 */
export function stopPoints(content, done, filter = 'all') {
  const features = [];
  for (const c of content.challenges) {
    if (!Array.isArray(c.stops)) continue;
    if (filter === 'mine' && !done.has(c.id)) continue;
    c.stops.forEach((s, i) => {
      if (!Number.isFinite(s.lat) || !Number.isFinite(s.lon)) return;
      features.push({
        type: 'Feature',
        id: `${c.id}-${i}`,
        properties: { challenge: c.id, name: s.name, town: s.town ?? '', state: s.state ?? '', url: s.url ?? '' },
        geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
      });
    });
  }
  return { type: 'FeatureCollection', features };
}

/**
 * The volunteer's own trail-work spots: where they said the work happened when they logged it. `spots` is the
 * map the app keeps in the store (`{entry_id: {challenge_id, lat, lon, done_on}}`); only entries still in `records`
 * (the volunteer's done records) are drawn, so a discarded entry's spot disappears with it. Hikes are left out:
 * their place is already the challenge's diamond.
 */
export function workSpots(spots, records, content, filter = 'all') {
  if (filter === 'hikes') return { type: 'FeatureCollection', features: [] };
  const live = new Set(records.map((r) => r.entry_id));
  const features = Object.entries(spots ?? {})
    .filter(([entryId, s]) => live.has(entryId) && Number.isFinite(s?.lat) && Number.isFinite(s?.lon))
    .map(([entryId, s]) => ({ entryId, s, c: content.byId.get(s.challenge_id) }))
    .filter(({ c }) => c?.kind === 'work')
    .map(({ entryId, s, c }) => ({
      type: 'Feature',
      id: entryId,
      properties: { entry_id: entryId, id: c.id, name: c.name, done_on: s.done_on ?? '' },
      geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
    }));
  return { type: 'FeatureCollection', features };
}

function rgba(colour) {
  const hex = /^#([0-9a-f]{6})$/i.exec(colour);
  if (hex) {
    const n = parseInt(hex[1], 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255, 255];
  }
  const m = /^rgba?\(([^)]+)\)$/i.exec(colour);
  if (m) {
    const [r, g, b, a = '1'] = m[1].split(',').map((v) => v.trim());
    return [Number(r), Number(g), Number(b), Math.round(Number(a) * 255)];
  }
  throw new TypeError(`Unknown colour ${colour}`);
}

// Porter-Duff "over" for one premultiplied pixel.
function over(dst, src, coverage) {
  const a = (src[3] / 255) * coverage;
  for (let i = 0; i < 3; i++) dst[i] = src[i] * a + dst[i] * (1 - a);
  dst[3] = a + dst[3] * (1 - a);
}

/**
 * A diamond (a square turned 45°) as RGBA pixels, for map.addImage(): `{width, height, data}`. Drawn in code so
 * the map needs no sprite file and the Highlands Trail's blaze, the challenge diamonds and the selected ring all
 * come from one function.
 *   size         the diamond's width in CSS pixels, tip to tip
 *   fill         its colour
 *   stroke       outline colour and `strokeWidth` (CSS pixels), drawn inside the size
 *   halo         an optional ring `haloWidth` wide outside the outline (the selected state)
 *   pixelRatio   device pixels per CSS pixel; pass the same number to addImage
 * Edges are anti-aliased by 4×4 supersampling.
 */
export function diamondImage({
  size,
  fill,
  stroke = null,
  strokeWidth = 0,
  halo = null,
  haloWidth = 0,
  pixelRatio = 1,
}) {
  const pad = halo ? haloWidth : 0;
  const box = Math.ceil((size + 2 * pad) * pixelRatio);
  const centre = box / 2;
  const r = (size / 2) * pixelRatio; // centre to tip, in device pixels
  const sw = strokeWidth * pixelRatio * Math.SQRT2; // stroke measured across the edge, in |x|+|y| units
  const hw = haloWidth * pixelRatio * Math.SQRT2;
  const cFill = rgba(fill);
  const cStroke = stroke ? rgba(stroke) : null;
  const cHalo = halo ? rgba(halo) : null;
  const data = new Uint8ClampedArray(box * box * 4);
  const S = 4;
  for (let y = 0; y < box; y++) {
    for (let x = 0; x < box; x++) {
      let nHalo = 0;
      let nStroke = 0;
      let nFill = 0;
      for (let sy = 0; sy < S; sy++) {
        for (let sx = 0; sx < S; sx++) {
          const d = Math.abs(x + (sx + 0.5) / S - centre) + Math.abs(y + (sy + 0.5) / S - centre);
          if (d <= r - sw) nFill++;
          else if (d <= r && cStroke) nStroke++;
          else if (d <= r) nFill++;
          else if (cHalo && d <= r + hw) nHalo++;
        }
      }
      const px = [0, 0, 0, 0];
      if (nHalo) over(px, cHalo, nHalo / (S * S));
      if (nStroke) over(px, cStroke, nStroke / (S * S));
      if (nFill) over(px, cFill, nFill / (S * S));
      const i = (y * box + x) * 4;
      // Un-premultiply for ImageData's straight alpha.
      const a = px[3];
      data[i] = a ? px[0] / a : 0;
      data[i + 1] = a ? px[1] / a : 0;
      data[i + 2] = a ? px[2] / a : 0;
      data[i + 3] = a * 255;
    }
  }
  return { width: box, height: box, data };
}

/** The images the map's symbol layers use, by name, at one pixel ratio. */
export function mapImages(pixelRatio = 1) {
  const dia = (fill, size, extra = {}) =>
    diamondImage({ size, fill, stroke: COLOURS.stroke, strokeWidth: 2, pixelRatio, ...extra });
  const ring = { halo: COLOURS.selectedHalo, haloWidth: 5 };
  return {
    // The Highlands Trail's own blaze along its line: small, teal, a thin white edge so it reads on the teal line.
    'ht-blaze': diamondImage({ size: 9, fill: COLOURS.ht, stroke: '#ffffff', strokeWidth: 1.2, pixelRatio }),
    'dia-todo': dia(COLOURS.todo, 17),
    'dia-done': dia(COLOURS.done, 17),
    'dia-todo-selected': dia(COLOURS.todo, 23, ring),
    'dia-done-selected': dia(COLOURS.done, 23, ring),
  };
}
