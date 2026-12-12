// Screen 6, Log it (SPEC.md): when, where (a map spot), which trail, a line for the record, up to 3 photos with two
// consent ticks, and for trail work "Report the hours too": the volunteer portal's hours form, opened top-level
// (the portal refuses framing), and a Done tick. The send button always says "Log it".
//
// Saving is offline-first (queue.js): the entry and its photos go into the phone's store in one step and count at
// once; sending happens after, whenever there is signal. The entry_id is made when the form opens, so a second tap
// on "Log it", or a reload mid-send, can never log it twice.

import { LOG_HOURS_URL } from '../../config.js';
import { trailInSentence, trailLabel } from '../content.js';
import { dateLimits, formatLongDay, hoursPhrase, kindTrailLine } from '../format.js';
import { SEND_LABEL } from '../labels.js';
import { challengePlaces } from '../map-data.js';
import { MAX_PHOTOS, resizeToJpeg } from '../photos.js';
import { buildEntry, entryTrailRule, localDateIso, newEntryId } from '../queue.js';
import { href } from '../router.js';
import { h, icon, outLink, srOnly } from './dom.js';
import { appBar, trailTag } from './parts.js';

const HOURS_REPORTED_KEY = 'hoursReported';

// How close the "Where" map starts on a hike's own spot. Zoom 13 is about 2.8 km across a 390 px phone at 41.5° N
// (MapLibre's 512 px tiles: 40,075 km / 512 px at zoom 0, times cos 41.5°, over 2^13, is 7.2 m per pixel). Enough
// to see the trail and the nearest roads; whether it is the right zoom to place a pin by finger is @unvalidated.
const SPOT_ZOOM = 13;

/**
 * "Which trail", asked only where the answer counts (queue.js entryTrailRule): a hike on one trail says which and
 * asks nothing, an "any of the three" hike must pick one, "all three" asks nothing, and anything else may pick.
 * Returns `{el, value(), required, focusTarget}`.
 */
function trailField(challenge) {
  const rule = entryTrailRule(challenge.trail);
  if (rule.fixed) {
    return {
      el: h(
        'div',
        { class: 'field' },
        h('span', { class: 'f-label' }, 'Trail'),
        h('p', { class: 'fixed-trail' }, trailTag(rule.fixed), ` This one is on ${trailInSentence(rule.fixed)}.`),
      ),
      value: () => rule.fixed,
      required: false,
      focusTarget: null,
    };
  }
  if (!rule.choices.length) {
    return {
      el: h(
        'div',
        { class: 'field' },
        h('span', { class: 'f-label' }, 'Trail'),
        h('p', { class: 'fixed-trail' }, 'It counts for all three trails.'),
      ),
      value: () => null,
      required: false,
      focusTarget: null,
    };
  }
  const el = trailRadios(rule.choices, rule.required, challenge.kind);
  return {
    el,
    value: () => el.querySelector('input[name="trail"]:checked')?.value ?? null,
    required: rule.required,
    get focusTarget() {
      return el.querySelector('input[name="trail"]');
    },
  };
}

function trailRadios(choices, required, kind) {
  return h(
    'fieldset',
    { class: 'field chipset' },
    h(
      'legend',
      { class: 'f-label' },
      'Which trail',
      h('i', {}, required ? (kind === 'work' ? ' (pick the one you were on)' : ' (pick the one you hiked)') : ' (optional)'),
    ),
    h(
      'div',
      { class: 'chips' },
      choices.map((code) =>
        // The input comes first and the chip is its next sibling, so `input:checked + .chip` styles the choice
        // without :has() (Safari before 15.4 and Firefox before 121 lack it).
        h(
          'label',
          { class: 'chip-radio' },
          h('input', { type: 'radio', name: 'trail', value: code, required: required || null, class: 'sr-only' }),
          h(
            'span',
            { class: ['chip', `t-${code.toLowerCase()}`] },
            // An empty ring until chosen, then the check: the AT chip is dark green at rest (SPEC.md), so without
            // the ring an unchosen AT reads as chosen, and the volunteer is told to pick a trail they think they did.
            h('span', { class: 'chip-o', 'aria-hidden': 'true' }),
            icon('check-fat', { cls: 'chip-check' }),
            code !== 'TC' ? h('i', { class: 'blaze', 'aria-hidden': 'true' }) : null,
            // "Another trail" sends TC (queue.js ENTRY_TRAILS); trailLabel('TC') would say "Any trail".
            code === 'TC' ? 'Another trail' : trailLabel(code),
          ),
        ),
      ),
    ),
  );
}

function hoursField() {
  const input = h('input', {
    id: 'log-hours',
    name: 'hours',
    type: 'number',
    inputmode: 'decimal',
    min: '0',
    max: '24',
    step: '0.5',
    placeholder: '–',
  });
  const nudge = (d) => {
    const v = Number(input.value || 0) + d;
    input.value = v <= 0 ? '' : String(Math.min(24, v));
    input.dispatchEvent(new Event('input', { bubbles: true }));
  };
  return {
    input,
    el: h(
      'div',
      { class: 'field' },
      h('label', { class: 'f-label', for: 'log-hours' }, 'How many hours ', h('i', {}, '(optional)')),
      h(
        'div',
        { class: 'stepper' },
        h('button', { type: 'button', 'aria-label': 'Half an hour less', onclick: () => nudge(-0.5) }, icon('minus-circle')),
        input,
        h('button', { type: 'button', 'aria-label': 'Half an hour more', onclick: () => nudge(0.5) }, icon('plus-circle')),
      ),
    ),
  };
}

/** The "Where" map: a fixed pin in the middle, the map moves under it. Optional; nothing is sent until it moves. */
function whereField(state, challenge) {
  let spot = null;
  let map = null;
  let stopped = false;
  const box = h('div', { class: 'pick-map' });
  const pin = h('span', { class: 'droppin', 'aria-hidden': 'true' }, icon('map-pin'));
  const hint = h(
    'span',
    { class: 'pickhint', 'aria-hidden': 'true' },
    challenge.kind === 'work' ? 'Drag the map to where you did the work' : 'Drag the map to move the pin',
  );
  const status = h('p', { class: 'pick-status', role: 'status' });
  const clear = h('button', { type: 'button', class: 'linkish', hidden: true, onclick: () => setSpot(null) }, 'Leave the spot out');
  const wrap = h('div', { class: 'pickwrap unset' }, box, pin, hint);

  function setSpot(lngLat) {
    spot = lngLat ? { lat: lngLat.lat, lon: lngLat.lng ?? lngLat.lon } : null;
    wrap.classList.toggle('unset', !spot);
    clear.hidden = !spot;
    status.textContent = spot
      ? 'Spot set. It goes with your entry, so the map can show where you were.'
      : 'No spot yet. It is optional: drag the map to put the pin where you were, or leave it out.';
  }
  setSpot(null);

  const locate = h(
    'button',
    {
      type: 'button',
      class: 'btn ghost small',
      onclick: () => {
        if (!navigator.geolocation) {
          status.textContent = 'This browser cannot tell the app where you are.';
          return;
        }
        status.textContent = 'Finding where you are…';
        navigator.geolocation.getCurrentPosition(
          (pos) => {
            const ll = { lat: pos.coords.latitude, lng: pos.coords.longitude };
            map?.jumpTo({ center: [ll.lng, ll.lat], zoom: Math.max(map.getZoom(), SPOT_ZOOM) });
            setSpot(ll);
          },
          (err) => {
            status.textContent =
              err.code === err.PERMISSION_DENIED
                ? 'The phone said no to sharing where you are. You can drag the map instead.'
                : 'The phone could not find where you are just now. You can drag the map instead.';
          },
          { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 },
        );
      },
    },
    icon('crosshair'),
    'Use where I am',
  );

  (async () => {
    try {
      const { createMap, setLayerData } = await import('../map.js');
      const opts = challenge.at ? { center: [challenge.at.lon, challenge.at.lat], zoom: SPOT_ZOOM } : {};
      const made = await createMap(box, opts);
      if (stopped) {
        made.map.remove();
        return;
      }
      map = made.map;
      setLayerData(map, { places: challengePlaces(state.content, state.progress.done, 'all') });
      let moved = false;
      map.on('movestart', (e) => {
        if (e.originalEvent) moved = true;
      });
      map.on('moveend', () => {
        if (moved) setSpot(map.getCenter());
        moved = false;
      });
      map.on('click', (e) => {
        map.easeTo({ center: e.lngLat });
        setSpot(e.lngLat);
      });
    } catch (err) {
      console.info('Hike It Forward: no map on the form', err?.message ?? err);
      wrap.classList.add('nomap');
      hint.textContent = 'The map needs signal the first time it opens. You can log without a spot, or use where you are.';
    }
  })();

  return {
    get spot() {
      return spot;
    },
    el: h(
      'div',
      { class: 'field' },
      h('span', { class: 'f-label', id: 'where-label' }, 'Where ', h('i', {}, '(optional)')),
      wrap,
      h('div', { class: 'pick-actions' }, locate, clear),
      status,
    ),
    cleanup: () => {
      stopped = true;
      map?.remove();
    },
  };
}

/** Up to three photos, shrunk on the phone (photos.js), each with a remove button, and the two consent ticks. */
function photoField() {
  const photos = []; // {blob, url}
  const list = h('div', { class: 'pups' });
  const msg = h('p', { class: 'pnote', role: 'status' });
  const fileInput = h('input', { id: 'log-photo', type: 'file', accept: 'image/*', multiple: true, class: 'sr-only' });
  const addLabel = h('label', { class: 'pu add', for: 'log-photo' }, icon('camera-plus'), h('small', {}, 'Add'), srOnly(' a photo'));
  const share = h('input', { type: 'checkbox', name: 'consent-share' });
  const people = h('input', { type: 'checkbox', name: 'consent-people' });
  const consent = h(
    'div',
    { class: 'consent', hidden: true },
    h('label', { class: 'tick' }, share, h('span', {}, 'The Trail Conference may share my photos, credited to me')),
    h('label', { class: 'tick' }, people, h('span', {}, 'Anyone recognizable in them said OK')),
    // Re-encoding through a canvas writes a fresh JPEG without the camera's EXIF, GPS included: measured in Chrome
    // by the photo research (2026-12-11); iOS Safari is @unvalidated (photos.js says what would settle it).
    h('p', { class: 'pnote' }, 'Location data is stripped on your phone before the photos are sent.'),
  );

  function draw() {
    list.replaceChildren(
      ...photos.map((p, i) =>
        h(
          'span',
          { class: 'pu' },
          h('img', { src: p.url, alt: `Photo ${i + 1}` }),
          h(
            'button',
            {
              type: 'button',
              class: 'pu-x',
              'aria-label': `Remove photo ${i + 1}`,
              onclick: () => {
                URL.revokeObjectURL(p.url);
                photos.splice(i, 1);
                draw();
              },
            },
            icon('x-circle'),
          ),
        ),
      ),
      photos.length < MAX_PHOTOS ? addLabel : '',
    );
    consent.hidden = photos.length === 0;
  }

  fileInput.addEventListener('change', async () => {
    const files = [...fileInput.files].slice(0, MAX_PHOTOS - photos.length);
    fileInput.value = '';
    if (!files.length) return;
    msg.textContent = files.length === 1 ? 'Getting the photo ready…' : 'Getting the photos ready…';
    let failed = 0;
    for (const file of files) {
      try {
        const blob = await resizeToJpeg(file);
        photos.push({ blob, url: URL.createObjectURL(blob) });
      } catch (err) {
        console.warn('Hike It Forward: photo not read', err);
        failed += 1;
      }
      draw();
    }
    msg.textContent = failed ? 'One of those could not be read as a photo. Try another.' : '';
  });

  draw();
  return {
    get blobs() {
      return photos.map((p) => p.blob);
    },
    get consented() {
      return share.checked && people.checked;
    },
    firstTick: share,
    el: h(
      'div',
      { class: 'field' },
      h('span', { class: 'f-label' }, 'Photos ', h('i', {}, `(optional, up to ${MAX_PHOTOS})`)),
      // The input sits just before the photos so `#log-photo:focus-visible + .pups` can ring the Add tile.
      fileInput,
      list,
      msg,
      consent,
    ),
    cleanup: () => photos.forEach((p) => URL.revokeObjectURL(p.url)),
  };
}

function hoursStep(dateInput, hoursInput, reported) {
  const sentence = h('span', {});
  const update = () => {
    const hrs = hoursInput.value === '' ? null : Number(hoursInput.value);
    const time = dayOrToday(dateInput.value);
    sentence.textContent = `${hoursPhrase(hrs, time)}. Reporting them in the volunteer portal counts toward `;
  };
  dateInput.addEventListener('input', update);
  hoursInput.addEventListener('input', update);
  update();
  return h(
    'div',
    { class: 'hours-step' },
    icon('clock', { cls: 'hs-ic' }),
    h(
      'div',
      {},
      h('h2', { class: 'hs-h' }, 'Report the hours too'),
      h('p', {}, sentence, h('i', {}, 'Time Well Spent'), '.'),
      h(
        'div',
        { class: 'hs-row' },
        outLink(LOG_HOURS_URL, 'Report in the portal', { class: 'btn hours' }),
        h('label', { class: 'tick' }, reported, h('span', {}, 'Done', srOnly(': I reported these hours in the portal'))),
      ),
    ),
  );
}

// A date field holds '' while it is being edited; fall back to today so the sentence never says "on undefined".
const dayOrToday = (v) => (/^\d{4}-\d{2}-\d{2}$/.test(v) ? v : localDateIso());

export function render({ state, route, back, navigate, refresh }) {
  const { content } = state;
  const c = content.byId.get(route.id);
  if (!c) {
    return {
      el: h('div', { class: 'screen' }, appBar({ title: 'Not found', back }), h('div', { class: 'body' }, h('p', {}, 'That challenge is not on this season’s list.'))),
      title: 'Not found',
    };
  }
  const work = c.kind === 'work';
  const entryId = newEntryId();
  const label = route.query.label ?? null;
  const today = localDateIso();
  const limits = dateLimits(content.season, today, state.demo);

  const dateInput = h('input', {
    id: 'log-when',
    name: 'when',
    type: 'date',
    required: true,
    value: limits.blocked ? '' : today,
    min: limits.min,
    max: limits.max,
  });
  const where = whereField(state, c);
  const trailChoice = trailField(c);
  const hours = work ? hoursField() : null;
  const note = h('input', { id: 'log-note', name: 'note', type: 'text', maxlength: '1000', autocomplete: 'off' });
  const photos = photoField();
  const reported = h('input', { type: 'checkbox', name: 'hours-reported' });
  const errors = h('div', { class: 'form-errors', role: 'alert' });
  const sendBtn = h('button', { type: 'submit', class: 'btn primary block', disabled: Boolean(limits.blocked) }, icon('sparkle'), SEND_LABEL);
  const offline = h('p', { class: 'offline', role: 'status', hidden: state.online });
  // Said before anything is saved, so it says what will happen: SPEC.md's promise, "Saved on this phone. It sends the
  // next time you open the app with signal.", belongs to the moment after "Log it" (the celebration and Season say it).
  offline.append(icon('wifi-slash'), 'No signal. Log it anyway: it is saved on this phone and sends the next time you open the app with signal.');
  const onOnline = () => (offline.hidden = true);
  const onOffline = () => (offline.hidden = false);
  window.addEventListener('online', onOnline);
  window.addEventListener('offline', onOffline);

  async function onSubmit(event) {
    event.preventDefault();
    const problems = [];
    const done_on = dateInput.value;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(done_on)) problems.push({ field: dateInput, text: 'Pick the day you did it.' });
    else if ((limits.min && done_on < limits.min) || (limits.max && done_on > limits.max)) {
      problems.push({
        field: dateInput,
        text: state.demo ? 'Pick a day that is not in the future.' : `Pick a day in the season, from ${formatLongDay(content.season.opens)} to today.`,
      });
    }
    if (trailChoice.required && !trailChoice.value()) {
      problems.push({
        field: trailChoice.focusTarget,
        text: work ? 'Pick the trail you did it on.' : 'Pick the trail you hiked it on: it counts toward a hike on each trail.',
      });
    }
    const blobs = photos.blobs;
    if (blobs.length && !photos.consented) {
      problems.push({ field: photos.firstTick, text: 'Tick both boxes about your photos, or remove the photos.' });
    }
    if (problems.length) {
      errors.replaceChildren(h('ul', {}, problems.map((p) => h('li', {}, p.text))));
      problems[0].field.focus();
      return;
    }
    errors.replaceChildren();
    sendBtn.disabled = true;
    const trail = trailChoice.value();
    const hrs = hours && hours.input.value !== '' ? Number(hours.input.value) : undefined;
    const spot = where.spot;
    try {
      const entry = buildEntry({
        entry_id: entryId,
        challenge_id: c.id,
        done_on,
        trail,
        lat: spot?.lat,
        lon: spot?.lon,
        note: note.value,
        hours: hrs,
      });
      await state.outbox.log({ entry, photos: blobs, identity: state.identity });
      if (spot) {
        const spots = (await state.store.getValue('spots')) ?? {};
        spots[entryId] = { challenge_id: c.id, lat: entry.lat, lon: entry.lon, done_on };
        await state.store.setValue('spots', spots);
      }
      if (work && reported.checked) {
        const rep = (await state.store.getValue(HOURS_REPORTED_KEY)) ?? {};
        rep[entryId] = true;
        await state.store.setValue(HOURS_REPORTED_KEY, rep);
      }
      await refresh();
      navigate(href('celebrate', entryId, { label }), { replace: true });
    } catch (err) {
      console.error(err);
      sendBtn.disabled = false;
      errors.replaceChildren(h('p', {}, `That did not save on this phone (${err?.message ?? err}). Try once more.`));
    }
  }

  const blockedNote =
    limits.blocked === 'before'
      ? h('p', { class: 'notice' }, icon('calendar-dots'), `The season opens ${formatLongDay(content.season.opens)}. Entries from before then do not count, so logging opens that day.`)
      : null;

  const form = h(
    'form',
    { class: 'body log', novalidate: true, onsubmit: onSubmit },
    offline,
    blockedNote,
    h('div', { class: 'field' }, h('label', { class: 'f-label', for: 'log-when' }, 'When'), dateInput),
    where.el,
    trailChoice.el,
    hours?.el,
    h(
      'div',
      { class: 'field' },
      h('label', { class: 'f-label', for: 'log-note' }, 'A line for the record ', h('i', {}, '(optional)')),
      note,
    ),
    photos.el,
    work ? hoursStep(dateInput, hours.input, reported) : null,
    errors,
    sendBtn,
    h(
      'p',
      { class: 'fine' },
      state.demo
        ? 'Demo trail: saved to the Sheet’s demo tab, which is never drawn.'
        : 'Saved to the Trail Conference’s challenge Sheet with your volunteer ID.',
      state.store.durable ? '' : ' This browser is not keeping data between visits, so keep the app open until it sends.',
    ),
  );

  // A message about a mistake goes as soon as the volunteer changes something; "Log it" checks again.
  form.addEventListener('change', () => errors.replaceChildren());

  const el = h('div', { class: 'screen' }, appBar({ title: `Log it: ${c.name}`, sub: kindTrailLine(c, { long: false }), back }), form);
  return {
    el,
    title: `Log it: ${c.name}`,
    cleanup: () => {
      where.cleanup();
      photos.cleanup();
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
    },
  };
}
