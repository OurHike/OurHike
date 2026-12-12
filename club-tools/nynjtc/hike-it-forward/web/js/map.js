// The maps: MapLibre GL JS from a pinned CDN build, OpenFreeMap's "liberty" basemap, and the three trails, the
// challenge diamonds, the Deli Blaze stops and the volunteer's trail-work spots drawn over it (SPEC.md, screen 3).
//
// Loaded only when a screen with a map opens: the library is about 1.1 MB (unpkg's file listing for 6.16.0,
// read 2026-12-11), and the Season screen should not wait for it.
//
// With no signal the basemap cannot load (web/README.md: tiles are not stored for offline use). The trails still
// draw, over a plain background, as long as MapLibre itself was cached on an earlier open (sw.js keeps a pinned
// CDN build forever) and web/data/trails.json was precached. If MapLibre was never loaded on this phone, the
// screens say the map needs signal the first time, and everything else keeps working.

import { COLOURS, mapImages, trailsBounds, trailsGeoJSON } from './map-data.js';

// Pinned to the version OurHike's own client builds with (client/package.json, maplibre-gl ^6.16.0, resolved to
// 6.16.0 in client/node_modules on 2026-12-11), so the two apps meet the same bugs. A pinned URL never changes,
// which is what lets sw.js cache it for good. The script and its stylesheet share the one version number.
export const MAPLIBRE_VERSION = '6.16.0';
export const MAPLIBRE_JS = `https://unpkg.com/maplibre-gl@${MAPLIBRE_VERSION}/dist/maplibre-gl.mjs`;
export const MAPLIBRE_CSS = `https://unpkg.com/maplibre-gl@${MAPLIBRE_VERSION}/dist/maplibre-gl.css`;
// The module build starts its web worker from this file beside it: maplibre-gl.mjs resolves `maplibre-gl-worker.mjs`
// against its own URL and adds `?v=<version>` (read in the 6.16.0 build, 2026-12-11), so this is the exact address
// it asks for and the one sw.js must hold. A map opened with no signal needs it cached too; app.js
// warmOfflineCache() fetches all three so sw.js keeps them before any map has opened.
export const MAPLIBRE_WORKER = `https://unpkg.com/maplibre-gl@${MAPLIBRE_VERSION}/dist/maplibre-gl-worker.mjs?v=${MAPLIBRE_VERSION}`;

export const BASEMAP_STYLE_URL = 'https://tiles.openfreemap.org/styles/liberty';

// Who drew what: OpenFreeMap's own wording for the basemap, and the trail lines' sources (tools/build_trails.py:
// the AT from OurHike's published data, the Long Path and Highlands Trail from the Trail Conference's layers).
export const TRAILS_CREDIT = 'Trails: Trail Conference, OurHike';
export const BASEMAP_CREDIT =
  '<a href="https://openfreemap.org" target="_blank" rel="noopener">OpenFreeMap</a> ' +
  '<a href="https://www.openmaptiles.org/" target="_blank" rel="noopener">© OpenMapTiles</a> ' +
  'Data from <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap contributors</a>';

/**
 * The map's credit line. When the basemap loads, its tile source brings OpenFreeMap's own credit (the TileJSON at
 * tiles.openfreemap.org/planet carries an `attribution`, read 2026-12-11), so only the trails are added; adding
 * the basemap's too printed it twice. With the plain background the basemap credit is added by hand, so it is
 * never missing whichever way the map drew.
 */
export function attributionFor(basemap) {
  return basemap ? TRAILS_CREDIT : `${BASEMAP_CREDIT} · ${TRAILS_CREDIT}`;
}

// How long to wait for the basemap's style before drawing the trails over a plain background instead. Picked
// (@unvalidated): long enough for a slow rural connection to fetch a 30 KB JSON file, short enough that a
// volunteer with no signal sees the trails within a few seconds rather than a blank box.
export const STYLE_TIMEOUT_MS = 6000;

// The background used when the basemap cannot load: the wireframes' map paper, so the trails read the same.
export const BLANK_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: 'paper', type: 'background', paint: { 'background-color': '#f7f3e9' } }],
};

// New York and New Jersey, for when trails.json is missing: tools/build_trails.py's NY_NJ_BOX.
const FALLBACK_BOUNDS = [
  [-75.3, 40.55],
  [-73.4, 43.3],
];

// How far around a tap to look for a diamond, in CSS pixels each way: a 32 px box. A fingertip's worth, picked
// (@unvalidated); what would settle it is watching volunteers tap diamonds on a phone at the region zoom.
export const TAP_SLOP_PX = 16;

const TRAILS_URL = new URL('../data/trails.json', import.meta.url);

let libPromise = null;
let trailsPromise = null;

/**
 * MapLibre's stylesheet, added to the page the first time a map opens rather than in index.html, so a screen with
 * no map never waits on the CDN. `crossorigin` makes it a CORS request, which sw.js can cache (it never stores an
 * opaque response).
 */
export function addMapLibreCss(doc = globalThis.document) {
  if (!doc || doc.querySelector('link[data-maplibre]')) return;
  const link = doc.createElement('link');
  link.rel = 'stylesheet';
  link.href = MAPLIBRE_CSS;
  link.crossOrigin = 'anonymous';
  link.dataset.maplibre = '';
  doc.head.append(link);
}

/** The MapLibre module. Rejects when it cannot be fetched (no signal and never cached) or the browser refuses it. */
export function loadMapLibre() {
  addMapLibreCss();
  libPromise ??= import(MAPLIBRE_JS).catch((err) => {
    libPromise = null; // try again next time a map opens
    throw err;
  });
  return libPromise;
}

/** web/data/trails.json, or null when it is missing (the build not run): the map then has diamonds and no lines. */
export function loadTrails() {
  trailsPromise ??= fetch(TRAILS_URL)
    .then((res) => (res.ok ? res.json() : null))
    .catch(() => null)
    .then((t) => {
      if (!t) trailsPromise = null;
      return t;
    });
  return trailsPromise;
}

/** The basemap style JSON, or BLANK_STYLE when it does not arrive within STYLE_TIMEOUT_MS. */
export async function basemapStyle({ fetch: fetchImpl = globalThis.fetch, timeoutMs = STYLE_TIMEOUT_MS } = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetchImpl(BASEMAP_STYLE_URL, { signal: ctrl.signal });
    if (!res.ok) return { style: BLANK_STYLE, basemap: false };
    return { style: await res.json(), basemap: true };
  } catch {
    return { style: BLANK_STYLE, basemap: false };
  } finally {
    clearTimeout(timer);
  }
}

// Line widths in CSS pixels by zoom. At zoom 9.4 they are the wireframes' (AT 5 over 2.8, Long Path 4.6 over 2.8,
// Highlands 4.4 over 2.4); the other stops scale them so the lines stay thin at the region view and readable
// close in. Picked, not measured on a phone (@unvalidated).
const w = (z6, z10, z14) => ['interpolate', ['linear'], ['zoom'], 6, z6, 10, z10, 14, z14];

/** Adds the trail lines (casing under colour, Highlands diamonds along its line). Idempotent per map. */
export function addTrailLayers(map, trails) {
  if (!trails || map.getSource('trails')) return;
  map.addSource('trails', { type: 'geojson', data: trailsGeoJSON(trails) });
  const line = (id, trail, color, width, opacity = 1) =>
    map.addLayer({
      id,
      type: 'line',
      source: 'trails',
      filter: ['==', ['get', 'trail'], trail],
      layout: { 'line-join': 'round', 'line-cap': 'round' },
      paint: { 'line-color': color, 'line-width': width, 'line-opacity': opacity },
    });
  line('ht-casing', 'HT', COLOURS.casing, w(2.8, 4.6, 6.4), 0.35);
  line('ht-line', 'HT', COLOURS.ht, w(1.4, 2.6, 3.8));
  line('lp-casing', 'LP', COLOURS.casing, w(3, 4.8, 6.6), 0.35);
  line('lp-line', 'LP', COLOURS.lp, w(1.6, 3, 4.2));
  line('at-casing', 'AT', COLOURS.casing, w(3.4, 5.2, 7));
  line('at-line', 'AT', COLOURS.at, w(1.6, 3, 4.2));
  // The Highlands Trail is teal and the Long Path aqua, near-twins, so the Highlands Trail also gets its blaze, a
  // diamond, along the line (SPEC.md, "Trails by blaze"). Every 36 px: the wireframes drew one every 30 px at
  // zoom 9.4; a little wider here because these are drawn at every zoom. Picked (@unvalidated).
  map.addLayer({
    id: 'ht-blazes',
    type: 'symbol',
    source: 'trails',
    filter: ['==', ['get', 'trail'], 'HT'],
    layout: {
      'symbol-placement': 'line',
      'symbol-spacing': 36,
      'icon-image': 'ht-blaze',
      'icon-size': ['interpolate', ['linear'], ['zoom'], 6, 0.7, 10, 1, 14, 1.2],
      'icon-rotation-alignment': 'viewport',
      'icon-allow-overlap': true,
      'icon-ignore-placement': true,
    },
  });
}

/** Adds the images, sources and layers for diamonds, stops and work spots, empty; fill them with setLayerData(). */
export function addPlaceLayers(map) {
  if (map.getSource('places')) return;
  const ratio = Math.min(3, Math.max(1, Math.round(globalThis.devicePixelRatio || 1)));
  for (const [name, img] of Object.entries(mapImages(ratio))) {
    if (!map.hasImage(name)) map.addImage(name, img, { pixelRatio: ratio });
  }
  const empty = { type: 'FeatureCollection', features: [] };
  map.addSource('places', { type: 'geojson', data: empty });
  map.addSource('stops', { type: 'geojson', data: empty });
  map.addSource('spots', { type: 'geojson', data: empty });

  map.addLayer({
    id: 'stops',
    type: 'circle',
    source: 'stops',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 6, 3, 12, 5.5],
      'circle-color': COLOURS.todo,
      'circle-stroke-color': COLOURS.deli,
      'circle-stroke-width': 2,
    },
  });
  map.addLayer({
    id: 'spots',
    type: 'circle',
    source: 'spots',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 6, 5.5, 12, 8],
      'circle-color': COLOURS.work,
      'circle-stroke-color': COLOURS.todo,
      'circle-stroke-width': 2,
    },
  });
  const size = ['interpolate', ['linear'], ['zoom'], 6, 0.8, 10, 1, 14, 1.15];
  map.addLayer({
    id: 'places',
    type: 'symbol',
    source: 'places',
    layout: {
      'icon-image': ['case', ['get', 'done'], 'dia-done', 'dia-todo'],
      'icon-size': size,
      'icon-allow-overlap': true,
      'symbol-sort-key': ['case', ['get', 'done'], 1, 0],
    },
  });
  map.addLayer({
    id: 'places-selected',
    type: 'symbol',
    source: 'places',
    filter: ['==', ['get', 'id'], ''],
    layout: {
      'icon-image': ['case', ['get', 'done'], 'dia-done-selected', 'dia-todo-selected'],
      'icon-size': size,
      'icon-allow-overlap': true,
      'icon-ignore-placement': true,
    },
  });
}

/** Replace what the place layers show: `{places, stops, spots}`, each a FeatureCollection (map-data.js). */
export function setLayerData(map, { places, stops, spots }) {
  if (places) map.getSource('places')?.setData(places);
  if (stops) map.getSource('stops')?.setData(stops);
  if (spots) map.getSource('spots')?.setData(spots);
}

/** Ring the diamond for a challenge id (or none, with null). */
export function selectPlace(map, id) {
  if (map.getLayer('places-selected')) map.setFilter('places-selected', ['==', ['get', 'id'], id ?? '']);
}

/**
 * The feature nearest a tap, from the place, stop and spot layers: `{layer, properties, coordinates}` or null.
 * Diamonds win over stops and spots when both are under the finger.
 */
export function featureAt(map, point) {
  const box = [
    [point.x - TAP_SLOP_PX, point.y - TAP_SLOP_PX],
    [point.x + TAP_SLOP_PX, point.y + TAP_SLOP_PX],
  ];
  const layers = ['places', 'spots', 'stops'].filter((l) => map.getLayer(l));
  const hits = map.queryRenderedFeatures(box, { layers });
  if (hits.length === 0) return null;
  const rank = { places: 0, spots: 1, stops: 2 };
  hits.sort((a, b) => {
    const r = rank[a.layer.id] - rank[b.layer.id];
    if (r) return r;
    const pa = map.project(a.geometry.coordinates);
    const pb = map.project(b.geometry.coordinates);
    return Math.hypot(pa.x - point.x, pa.y - point.y) - Math.hypot(pb.x - point.x, pb.y - point.y);
  });
  const f = hits[0];
  return { layer: f.layer.id, properties: f.properties, coordinates: f.geometry.coordinates };
}

/**
 * Make a map in `container`. Resolves to `{map, lib, trails, basemap}` once the style has loaded and the trails and
 * place layers are on it. Rejects (with the reason) when MapLibre cannot load or the browser cannot draw a map
 * (no WebGL); callers show their "needs signal" message then.
 *   center/zoom  where to start; otherwise the trails' bounds
 *   interactive  false for a picture of a map (the challenge page's)
 */
export async function createMap(container, { center = null, zoom = null, bounds = null, interactive = true, padding = 24 } = {}) {
  const [lib, trails, { style, basemap }] = await Promise.all([loadMapLibre(), loadTrails(), basemapStyle()]);
  const start = center ? { center, zoom: zoom ?? 11 } : { bounds: bounds ?? trailsBounds(trails) ?? FALLBACK_BOUNDS, fitBoundsOptions: { padding } };
  const map = new lib.Map({
    container,
    style,
    ...start,
    interactive,
    // Added after load instead (below), so it can start collapsed.
    attributionControl: false,
    // North stays up: these maps are for finding a place, and a rotated map is one more way to get turned around.
    dragRotate: false,
    pitchWithRotate: false,
    maxPitch: 0,
  });
  if (interactive) map.touchZoomRotate.disableRotation();
  // A tile, sprite or font failing is not fatal (the map draws without it), so errors are only logged.
  map.on('error', (e) => console.warn('Hike It Forward map:', e?.error?.message ?? e));
  await new Promise((resolve, reject) => {
    if (map.loaded()) resolve();
    else map.once('load', resolve);
    setTimeout(() => reject(new Error('The map did not finish loading')), 20000);
  });
  addTrailLayers(map, trails);
  addPlaceLayers(map);
  // MapLibre opens a compact credit expanded, and on a phone it covers the map key and most of a small map. It is
  // added here, after load, and closed at once; the (i) button opens it.
  map.addControl(new lib.AttributionControl({ compact: true, customAttribution: attributionFor(basemap) }), 'bottom-right');
  container.querySelector('.maplibregl-ctrl-attrib')?.classList.remove('maplibregl-compact-show');
  return { map, lib, trails, basemap };
}
