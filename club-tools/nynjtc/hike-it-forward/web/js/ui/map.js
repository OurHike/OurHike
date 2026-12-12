// Screen 3, Map (SPEC.md): the three trails in their blaze colours, challenge places as diamonds (hollow = to do,
// filled = done), the Deli Blaze stops as small points, and the filters All · Hikes · Mine. Tapping a diamond
// raises the challenge in a sheet at the bottom. `#/map?c=H03` opens with that challenge chosen.
//
// On a wide screen (app.js WIDE_QUERY) the same map is kept open beside the lists, as the approved desktop wireframe
// draws it: render() with `embedded: true` makes that copy, and its `focus(id)` moves it to the challenge the lists
// are showing. The Map tab's column there is renderPanel(): the hikes that have a place on the map.

import { formatDay, kindTrailLine } from '../format.js';
import { placedChallenges } from '../content.js';
import { FILTERS, challengePlaces, labelPoint, shrinkBounds, stopPoints, trailsBounds, workSpots } from '../map-data.js';
import { href } from '../router.js';
import { h, icon, outLink } from './dom.js';
import { appBar, challengeArt, kindIcon, sectionHead, tileGrid, tintStyle, trailEmblem } from './parts.js';

const PILL_NAMES = { AT: 'Appalachian Trail', LP: 'Long Path', HT: 'Highlands Trail' };

// A place opened from a challenge (`?c=`) starts at zoom 11: about 11 km across a 390 px phone at 41.5° N (7.2 m
// per pixel at zoom 13, ui/log.js, times 4 for two zooms out). Enough to see the place, its trail and the roads
// around it. Reasoned from the tile maths, not tried on a phone.
const FOCUS_ZOOM = 11;

/**
 * "Open in Maps" hands the spot to the phone's own maps app (Google's documented Maps URL, which opens the app
 * where there is one). It shows the place and leaves the route to the volunteer: most challenge spots are
 * summits, falls and shelters, not trailheads, and driving directions to a summit point can pick the wrong road.
 * The wireframe called this button "Directions"; the name changed with what it does.
 */
export function mapsUrl(lat, lon) {
  return `https://www.google.com/maps/search/?api=1&query=${lat.toFixed(5)}%2C${lon.toFixed(5)}`;
}

function legend() {
  return h(
    'ul',
    { class: 'mleg', 'aria-label': 'Map key' },
    h('li', {}, h('i', { class: 'dia-k' }), 'to do'),
    h('li', {}, h('i', { class: 'dia-k on' }), 'done'),
    h('li', {}, h('i', { class: 'wp-k' }), 'your work'),
    h('li', {}, h('i', { class: 'deli-k' }), 'Deli Blaze stop'),
  );
}

function sheetFor(hit, state, onClose, { embedded = false } = {}) {
  const close = h('button', { type: 'button', class: 'bs-x', 'aria-label': 'Close', onclick: onClose }, icon('x-circle'));
  // Beside the column (wide layout) the map stays on screen after "Open", so the sheet goes once the link has been
  // followed; the column now shows the challenge. Later, not at once: a link taken out of the page during its own
  // click is not followed.
  const openAttrs = (id) => ({
    class: 'btn primary',
    href: href('challenge', id),
    onclick: embedded ? () => setTimeout(onClose, 0) : null,
  });
  const { content } = state;
  if (hit.layer === 'stops') {
    const c = content.byId.get(hit.properties.challenge);
    const [lon, lat] = hit.coordinates;
    return h(
      'section',
      { class: 'bsheet', 'aria-labelledby': 'bs-h' },
      close,
      h(
        'div',
        { class: 'bs-txt' },
        h('p', { class: 'bs-k' }, icon('fork-knife'), 'Deli Blaze stop'),
        h('h2', { id: 'bs-h', tabindex: '-1' }, hit.properties.name),
        h('p', {}, [hit.properties.town, hit.properties.state].filter(Boolean).join(', ')),
        c ? h('p', { class: 'muted' }, `Eat here and it counts for ${c.name}.`) : null,
      ),
      h(
        'div',
        { class: 'bs-act' },
        c ? h('a', openAttrs(c.id), 'Open') : null,
        outLink(mapsUrl(lat, lon), 'Open in Maps', { class: 'btn ghost' }),
      ),
      hit.properties.url ? h('p', { class: 'bs-more' }, outLink(hit.properties.url, 'Their website')) : null,
    );
  }
  const c = content.byId.get(hit.properties.id);
  if (!c) return null;
  const [lon, lat] = hit.coordinates;
  const work = c.kind === 'work';
  return h(
    'section',
    { class: 'bsheet', 'aria-labelledby': 'bs-h' },
    close,
    h(
      'div',
      { class: 'bs-row' },
      h('div', { class: ['bs-art', work && 'work'], style: work ? tintStyle(c) : null }, challengeArt(c)),
      h(
        'div',
        { class: 'bs-txt' },
        h('p', { class: ['bs-k', work && 'work'] }, kindIcon(c.kind), kindTrailLine(c, { long: false })),
        h('h2', { id: 'bs-h', tabindex: '-1' }, c.name),
        h('p', {}, c.line),
        hit.layer === 'spots' && hit.properties.done_on
          ? h('p', { class: 'muted' }, `You logged it here, ${formatDay(hit.properties.done_on)}.`)
          : c.quip
            ? h('p', { class: 'quip' }, c.quip)
            : null,
      ),
    ),
    h(
      'div',
      { class: 'bs-act' },
      h('a', openAttrs(c.id), 'Open'),
      outLink(mapsUrl(lat, lon), 'Open in Maps', { class: 'btn ghost' }),
    ),
  );
}

export function render({ state, route, onChange, embedded = false }) {
  let filter = 'all';
  // A focus asked for before the map has loaded: {id, sheet}. `?c=` is the first one.
  let pending = route.query.c ? { id: route.query.c, sheet: true } : null;
  let map = null;
  let lib = null;
  let mapMod = null; // ../map.js, once loaded
  let stopped = false;
  const markers = [];
  const box = h('div', { class: 'mainmap' });
  const status = h('p', { class: 'map-status', role: 'status' }, 'Loading the map…');
  const sheetSlot = h('div', { class: 'sheet-slot' });
  const chipButtons = FILTERS.map((f) =>
    h(
      'button',
      {
        type: 'button',
        class: 'chip',
        'aria-pressed': String(f.key === filter),
        onclick: () => {
          filter = f.key;
          chipButtons.forEach((b, i) => {
            const on = FILTERS[i].key === filter;
            b.setAttribute('aria-pressed', String(on));
            b.querySelector('.chip-check')?.remove();
            if (on) b.prepend(icon('check-fat', { cls: 'chip-check' }));
          });
          update();
        },
      },
      f.key === filter ? icon('check-fat', { cls: 'chip-check' }) : null,
      f.key === 'hikes' ? kindIcon('hike') : f.key === 'mine' ? kindIcon('work') : null,
      f.label,
    ),
  );

  function update() {
    if (!map) return;
    const done = state.progress.done;
    mapMod.setLayerData(map, {
      places: challengePlaces(state.content, done, filter),
      stops: stopPoints(state.content, done, filter),
      spots: workSpots(state.spots, state.records, state.content, filter),
    });
  }

  function closeSheet() {
    sheetSlot.replaceChildren();
    if (map) mapMod.selectPlace(map, null);
  }

  function openSheet(hit, { focus = true } = {}) {
    const sheet = sheetFor(hit, state, closeSheet, { embedded });
    if (!sheet) return;
    sheetSlot.replaceChildren(sheet);
    if (focus) sheet.querySelector('h2')?.focus({ preventScroll: true });
    mapMod.selectPlace(map, hit.layer === 'places' ? hit.properties.id : null);
  }

  /**
   * Show challenge `id` (null: nothing chosen). With `sheet`, its sheet opens too; without, its diamond is ringed
   * and the map moves to it, which is what the wide layout does while the column beside it shows that challenge.
   * A challenge with no place (a trail-wide hike, or trail work) leaves the map where it is.
   */
  function focusOn({ id, sheet }) {
    const c = id ? state.content.byId.get(id) : null;
    if (!c?.at) {
      closeSheet();
      return;
    }
    map.easeTo({ center: [c.at.lon, c.at.lat], zoom: Math.max(map.getZoom(), FOCUS_ZOOM) });
    if (sheet) {
      const hit = { layer: 'places', properties: { id: c.id }, coordinates: [c.at.lon, c.at.lat] };
      openSheet(hit, { focus: !embedded });
    } else {
      sheetSlot.replaceChildren();
      mapMod.selectPlace(map, c.id);
    }
  }

  const onKey = (e) => {
    if (e.key === 'Escape' && sheetSlot.firstChild) closeSheet();
  };
  document.addEventListener('keydown', onKey);

  (async () => {
    try {
      const m = await import('../map.js');
      mapMod = m;
      const focus = pending?.id ? state.content.byId.get(pending.id) : null;
      const made = await m.createMap(box, focus?.at ? { center: [focus.at.lon, focus.at.lat], zoom: FOCUS_ZOOM } : {});
      if (stopped) {
        made.map.remove();
        return;
      }
      ({ map, lib } = made);
      map.addControl(new lib.NavigationControl({ showCompass: false }), 'top-right');
      map.addControl(new lib.GeolocateControl({ positionOptions: { enableHighAccuracy: true }, trackUserLocation: false }), 'top-right');
      // The pills keep to the middle 60% of the first view, away from the diamonds and from each other.
      const avoid = challengePlaces(state.content, new Set(), 'all').features.map((f) => f.geometry.coordinates);
      const tb = trailsBounds(made.trails);
      const within = tb ? shrinkBounds(tb, 0.2) : null;
      for (const code of ['AT', 'LP', 'HT']) {
        const at = labelPoint(made.trails?.[code], { avoid, within });
        if (!at) continue;
        avoid.push(at);
        const pill = h('span', { class: 'ohpill', 'aria-hidden': 'true' }, trailEmblem(code), PILL_NAMES[code]);
        markers.push(new lib.Marker({ element: pill, anchor: 'center' }).setLngLat(at).addTo(map));
      }
      update();
      map.on('click', (e) => {
        const hit = m.featureAt(map, e.point);
        if (hit) openSheet(hit);
        else closeSheet();
      });
      map.on('mousemove', (e) => {
        map.getCanvas().style.cursor = m.featureAt(map, e.point) ? 'pointer' : '';
      });
      status.textContent = made.basemap ? '' : 'No signal for the background map: the trails and places are still here.';
      status.hidden = made.basemap;
      if (pending) focusOn(pending);
      pending = null;
    } catch (err) {
      console.info('Hike It Forward: no map', err?.message ?? err);
      status.textContent = 'The map needs signal the first time it opens. Everything else in the app works without it.';
    }
  })();

  const off = onChange(update);
  const el = h(
    embedded ? 'section' : 'div',
    { class: ['screen', 'map-screen', embedded && 'side-map'], 'aria-labelledby': embedded ? 'side-map-h' : null },
    embedded
      ? h('h2', { id: 'side-map-h', class: 'sr-only' }, 'The map')
      : appBar({ title: 'The map', sub: 'AT · Long Path · Highlands Trail' }),
    h(
      'div',
      { class: 'mapbody' },
      box,
      h('div', { class: 'mchips chips', role: 'group', 'aria-label': 'Show on the map' }, chipButtons),
      status,
      legend(),
      sheetSlot,
    ),
  );
  return {
    el,
    title: 'Map',
    focus(id, { sheet = false } = {}) {
      if (map) focusOn({ id, sheet });
      else pending = { id, sheet };
    },
    cleanup: () => {
      stopped = true;
      off();
      document.removeEventListener('keydown', onKey);
      markers.forEach((mk) => mk.remove());
      map?.remove();
    },
  };
}

/**
 * The Map tab's column on a wide screen, beside the map app.js keeps open there: what the diamonds are, and the
 * hikes that have one, as tiles. The hikes with no one place (anywhere along a trail) are on the Challenges tab.
 */
export function renderPanel({ state, onChange }) {
  const build = () => {
    const placed = placedChallenges(state.content);
    return h(
      'div',
      { class: 'body map-panel' },
      h(
        'p',
        { class: 'map-intro' },
        'Each diamond is a hike with one place to go: hollow is to do, filled is done. Pick one on the map to see it. ',
        'Hikes you can do anywhere along a trail have no diamond; they are on ',
        h('a', { href: href('challenges') }, 'Challenges'),
        '.',
      ),
      sectionHead('Hikes with a place on the map', placed.length),
      tileGrid(placed, state.progress.done),
    );
  };
  let body = build();
  const el = h('div', { class: 'screen' }, appBar({ title: 'The map', sub: 'AT · Long Path · Highlands Trail' }), body);
  const off = onChange(() => {
    const next = build();
    body.replaceWith(next);
    body = next;
  });
  return { el, title: 'Map', cleanup: off };
}
