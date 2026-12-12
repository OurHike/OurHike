import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  boundsOf,
  challengePlaces,
  diamondImage,
  labelPoint,
  mapImages,
  shrinkBounds,
  stopPoints,
  trailsBounds,
  trailsGeoJSON,
  workSpots,
} from '../../web/js/map-data.js';
import { BLANK_STYLE, attributionFor, basemapStyle } from '../../web/js/map.js';
import { realContent } from './helpers.mjs';

const content = realContent();

// An invented trails.json: two pieces of "AT", one of "LP", none of "HT".
const TRAILS = {
  AT: [
    [
      [-74.5, 41.0],
      [-74.4, 41.1],
    ],
    [
      [-74.2, 41.2],
      [-74.1, 41.3],
      [-74.0, 41.4],
      [-73.9, 41.5],
      [-73.8, 41.6],
    ],
  ],
  LP: [
    [
      [-74.3, 41.0],
      [-74.3, 42.0],
    ],
  ],
  HT: [],
};

describe('map-data.js trails', () => {
  it('makes one MultiLineString per trail that has lines, tagged with its code', () => {
    const fc = trailsGeoJSON(TRAILS);
    assert.deepEqual(
      fc.features.map((f) => [f.properties.trail, f.geometry.type, f.geometry.coordinates.length]),
      [
        ['AT', 'MultiLineString', 2],
        ['LP', 'MultiLineString', 1],
      ],
    );
  });

  it('bounds every point of every trail, and is null with no lines', () => {
    assert.deepEqual(trailsBounds(TRAILS), [
      [-74.5, 41.0],
      [-73.8, 42.0],
    ]);
    assert.equal(trailsBounds({}), null);
    assert.equal(boundsOf([]), null);
  });

  it('shrinks bounds by a fraction on each side', () => {
    assert.deepEqual(
      shrinkBounds(
        [
          [0, 0],
          [10, 20],
        ],
        0.2,
      ),
      [
        [2, 4],
        [8, 16],
      ],
    );
  });
});

describe('map-data.js labelPoint(): where a trail name pill sits', () => {
  it('with nothing to avoid, is the middle vertex of the longest piece', () => {
    assert.deepEqual(labelPoint(TRAILS.AT), [-74.0, 41.4]);
  });

  it('moves to the vertex farthest from the diamonds', () => {
    assert.deepEqual(labelPoint(TRAILS.AT, { avoid: [[-73.8, 41.6]] }), [-74.5, 41.0]);
  });

  it('stays inside `within`, and falls back to the middle vertex when no vertex is inside', () => {
    const within = [
      [-74.15, 41.25],
      [-73.85, 41.55],
    ];
    assert.deepEqual(labelPoint(TRAILS.AT, { avoid: [[-73.8, 41.6]], within }), [-74.1, 41.3]);
    const nowhere = [
      [0, 0],
      [1, 1],
    ];
    assert.deepEqual(labelPoint(TRAILS.AT, { avoid: [[-73.8, 41.6]], within: nowhere }), [-74.0, 41.4]);
  });

  it('is null for a trail with no lines', () => {
    assert.equal(labelPoint([]), null);
  });
});

describe('map-data.js points', () => {
  const done = new Set(['H01', 'H44']);

  it('places every challenge with a map spot, hollow or filled by whether it is done', () => {
    const fc = challengePlaces(content, done, 'all');
    const withSpot = content.challenges.filter((c) => c.at).length;
    assert.equal(fc.features.length, withSpot);
    const h01 = fc.features.find((f) => f.properties.id === 'H01');
    assert.equal(h01.properties.done, true);
    assert.deepEqual(h01.geometry.coordinates, [content.byId.get('H01').at.lon, content.byId.get('H01').at.lat]);
  });

  it('shows only the done ones under "Mine"', () => {
    assert.deepEqual(challengePlaces(content, done, 'mine').features.map((f) => f.properties.id), ['H01']);
  });

  it("draws the Deli Blaze stops, and under \"Mine\" only once Deli Blaze is done", () => {
    assert.equal(stopPoints(content, new Set(), 'all').features.length, content.byId.get('H44').stops.length);
    assert.equal(stopPoints(content, new Set(), 'mine').features.length, 0);
    assert.equal(stopPoints(content, done, 'mine').features.length, content.byId.get('H44').stops.length);
  });

  it("draws a trail-work spot only while its entry is still one of the volunteer's records", () => {
    const spots = {
      e1: { challenge_id: 'W04', lat: 41.2, lon: -74.1, done_on: '2027-03-13' },
      e2: { challenge_id: 'W04', lat: 41.3, lon: -74.2, done_on: '2027-03-14' },
      e3: { challenge_id: 'H03', lat: 41.3, lon: -74.2, done_on: '2027-03-14' },
    };
    const records = [{ entry_id: 'e1' }, { entry_id: 'e3' }];
    assert.deepEqual(workSpots(spots, records, content, 'all').features.map((f) => f.id), ['e1']);
    assert.equal(workSpots(spots, records, content, 'hikes').features.length, 0);
  });
});

describe('map-data.js diamondImage(): the map symbols, drawn in code', () => {
  const at = (img, x, y) => Array.from(img.data.slice((y * img.width + x) * 4, (y * img.width + x) * 4 + 4));

  it('is square, sized by the pixel ratio', () => {
    const img = diamondImage({ size: 10, fill: '#ff0000', pixelRatio: 2 });
    assert.equal(img.width, 20);
    assert.equal(img.data.length, 20 * 20 * 4);
  });

  it('fills the middle, leaves the corners clear, and strokes the edge', () => {
    const img = diamondImage({ size: 20, fill: '#ffffff', stroke: '#000000', strokeWidth: 2 });
    assert.deepEqual(at(img, 10, 10), [255, 255, 255, 255]);
    assert.equal(at(img, 0, 0)[3], 0);
    const edge = at(img, 10, 1); // just inside the top tip
    assert.ok(edge[0] < 60 && edge[3] > 200, `edge pixel ${edge}`);
  });

  it('adds a halo outside the diamond for the selected state', () => {
    const plain = diamondImage({ size: 20, fill: '#ffffff' });
    const ringed = diamondImage({ size: 20, fill: '#ffffff', halo: 'rgba(214,154,45,0.45)', haloWidth: 5 });
    assert.ok(ringed.width > plain.width);
    const c = ringed.width / 2;
    const ring = at(ringed, Math.floor(c), 2); // above the tip, inside the halo
    assert.ok(ring[3] > 0 && ring[3] < 255, `halo pixel ${ring}`);
  });

  it('makes the five images the map layers name', () => {
    assert.deepEqual(Object.keys(mapImages(1)).sort(), ['dia-done', 'dia-done-selected', 'dia-todo', 'dia-todo-selected', 'ht-blaze']);
  });
});

describe('map.js basemap and credit', () => {
  it('uses the basemap style when it arrives', async () => {
    const style = { version: 8, sources: {}, layers: [] };
    const got = await basemapStyle({ fetch: async () => ({ ok: true, json: async () => style }) });
    assert.deepEqual(got, { style, basemap: true });
  });

  it('falls back to the plain background when the style fails or never comes', async () => {
    assert.deepEqual(await basemapStyle({ fetch: async () => { throw new TypeError('offline'); } }), { style: BLANK_STYLE, basemap: false });
    const never = (url, { signal }) => new Promise((_, reject) => signal.addEventListener('abort', () => reject(new Error('aborted'))));
    assert.deepEqual(await basemapStyle({ fetch: never, timeoutMs: 20 }), { style: BLANK_STYLE, basemap: false });
  });

  it("credits OpenStreetMap and OpenFreeMap itself only when the basemap's own credit is absent", () => {
    assert.doesNotMatch(attributionFor(true), /OpenStreetMap/);
    assert.match(attributionFor(false), /OpenStreetMap/);
    assert.match(attributionFor(false), /OpenFreeMap/);
    assert.match(attributionFor(true), /Trail Conference/);
  });
});
