// Screen 5, A challenge (SPEC.md): photo or icon, name, line, ask, note, its episodes, and the big button.
//
// The big button's visible words rotate through content/labels.json (labels.js nextLabel(): the "any" pool plus
// this challenge's kind, never the same twice running); its accessible name is always "Log this" (SPEC.md). The
// label picked here travels to the form in the address, so the celebration can show that label's own line.
//
// Episodes follow OurHike's podcast pattern: nothing contacts Spotify until ▶ is tapped, and ↓ opens the episode
// in a podcast app, outside this one.
//
// A challenge with `schedule` (It's a Date, W46) has no big button: its two steps (ui/schedule.js) take its place,
// because sending the days to a calendar is what logs it (SPEC.md, "It's a Date").

import { episodesFor, trailLabel } from '../content.js';
import { formatDay, kindTrailLine, spotifyEmbedUrl } from '../format.js';
import { ACCESSIBLE_NAME, nextLabel } from '../labels.js';
import { challengePlaces, stopPoints } from '../map-data.js';
import { href } from '../router.js';
import { h, icon, srOnly } from './dom.js';
import { appBar, challengeArt, creditLine, kindIcon, tintStyle, trailTag } from './parts.js';
import { scheduleBlock } from './schedule.js';

function lastDone(state, id) {
  return state.records
    .filter((r) => r.challenge_id === id)
    .sort((a, b) => String(b.done_on).localeCompare(String(a.done_on)))[0];
}

function episodeBlock(content, challenge) {
  const eps = episodesFor(content, challenge);
  if (!eps.length) return null;
  return h(
    'section',
    { class: 'listen', 'aria-labelledby': 'listen-h' },
    h('h2', { id: 'listen-h', class: 'listen-h' }, icon('headphones'), 'Listen on the way'),
    eps.map((ep) => {
      const embed = spotifyEmbedUrl(ep.spotify);
      const slot = h('div', { class: 'pod-slot' });
      const play = embed
        ? h(
            'button',
            {
              type: 'button',
              class: 'pod-ic play',
              'aria-expanded': 'false',
              'aria-label': `Play ${ep.title} here`,
              onclick: () => {
                const open = play.getAttribute('aria-expanded') === 'true';
                play.setAttribute('aria-expanded', String(!open));
                play.replaceChildren(icon(open ? 'play' : 'pause'));
                slot.replaceChildren(
                  open
                    ? ''
                    : h('iframe', {
                        src: embed,
                        title: `Spotify player: ${ep.title}`,
                        width: '100%',
                        height: '152',
                        loading: 'lazy',
                        allow: 'autoplay; clipboard-write; encrypted-media; fullscreen; picture-in-picture',
                        class: 'pod-frame',
                      }),
                );
              },
            },
            icon('play'),
          )
        : null;
      return h(
        'div',
        { class: 'pod' },
        h(
          'div',
          { class: 'pod-row' },
          h('div', { class: 'pod-meta' }, h('span', { class: 'pod-show' }, 'The Green Tunnel'), h('b', {}, ep.title), h('span', { class: 'pod-len' }, `${ep.min} min`)),
          h(
            'div',
            { class: 'pod-acts' },
            play,
            ep.apple
              ? h(
                  'a',
                  { class: 'pod-ic', href: ep.apple, target: '_blank', rel: 'noopener', 'aria-label': `Open ${ep.title} in your podcast app` },
                  icon('download-simple'),
                )
              : null,
          ),
        ),
        slot,
      );
    }),
    h('p', { class: 'listen-foot' }, '▶ plays here. ↓ opens it in your podcast app to download for no-signal stretches.'),
  );
}

/** The small map under "What to do": the challenge's diamond (or the Deli Blaze stops), drawn once it is on screen. */
function miniMap(state, challenge) {
  const hasSpot = Boolean(challenge.at);
  const stops = stopPoints({ challenges: [challenge] }, new Set(), 'all');
  if (!hasSpot && stops.features.length === 0) return { el: null, cleanup: () => {} };
  const box = h('div', { class: 'minimap-box' });
  const status = h('p', { class: 'map-status' }, 'Loading the map…');
  const link = h(
    'a',
    { class: 'minimap', href: href('map', null, { c: challenge.id }) },
    box,
    status,
    srOnly(`See ${challenge.name} on the big map`),
  );
  let map = null;
  let stopped = false;
  const draw = async () => {
    try {
      const { createMap, selectPlace, setLayerData } = await import('../map.js');
      const opts = hasSpot
        ? { center: [challenge.at.lon, challenge.at.lat], zoom: 11.5, interactive: false }
        : { bounds: boundsOfStops(stops), interactive: false, padding: 28 };
      const made = await createMap(box, opts);
      if (stopped) {
        made.map.remove();
        return;
      }
      map = made.map;
      setLayerData(map, {
        places: challengePlaces(state.content, state.progress.done, 'all'),
        stops,
      });
      selectPlace(map, challenge.id);
      status.remove();
    } catch (err) {
      console.info('Hike It Forward: no map here', err?.message ?? err);
      status.textContent = 'The map needs signal the first time it opens. Everything else here works without it.';
    }
  };
  const io = new IntersectionObserver((entries) => {
    if (entries.some((e) => e.isIntersecting)) {
      io.disconnect();
      draw();
    }
  });
  io.observe(link);
  return {
    el: link,
    cleanup: () => {
      stopped = true;
      io.disconnect();
      map?.remove();
    },
  };
}

function boundsOfStops(stops) {
  const xs = stops.features.map((f) => f.geometry.coordinates);
  const lons = xs.map((c) => c[0]);
  const lats = xs.map((c) => c[1]);
  return [
    [Math.min(...lons), Math.min(...lats)],
    [Math.max(...lons), Math.max(...lats)],
  ];
}

export function render({ state, route, back, navigate, refresh }) {
  const { content } = state;
  const c = content.byId.get(route.id);
  if (!c) {
    const el = h(
      'div',
      { class: 'screen' },
      appBar({ title: 'Not found', back }),
      h('div', { class: 'body' }, h('p', {}, 'That challenge is not on this season’s list. ', h('a', { href: href('challenges') }, 'See all challenges.'))),
    );
    return { el, title: 'Not found' };
  }
  const work = c.kind === 'work';
  const done = lastDone(state, c.id);
  // Only a challenge with the big button picks a label: picking one also remembers it, to avoid it next time.
  const pick = c.schedule ? null : nextLabel(content.labels, c.kind);
  const mini = miniMap(state, c);
  const sched = c.schedule ? scheduleBlock({ state, challenge: c, navigate, refresh }) : null;

  const art = challengeArt(c, { size: 'large' });
  const credit = creditLine(c);
  // A photo that does not load (not built yet, or no signal before it was cached) falls back to the plain face; its
  // credit goes with it, so the screen never credits a photo it is not showing.
  if (art.tagName === 'IMG') art.addEventListener('error', () => credit?.remove(), { once: true });
  const big = h(
    'div',
    { class: ['big', work ? 'work' : 'hike', done && 'done'], style: work ? tintStyle(c) : null },
    h('div', { class: 'big-art' }, art),
    h('span', { class: 'big-kind' }, kindIcon(c.kind), work ? 'Trail work' : `Hikes · ${trailLabel(c.trail)}`),
    done ? h('span', { class: 'big-seal' }, icon('check-fat'), srOnly('Done')) : null,
    h(
      'div',
      { class: 'big-body' },
      h('h2', { class: 'big-name' }, c.name),
      h('p', { class: 'big-line' }, c.line),
      c.quip ? h('p', { class: 'quip' }, c.quip) : null,
      credit,
    ),
  );

  const el = h(
    'div',
    { class: 'screen' },
    appBar({ title: c.name, sub: kindTrailLine(c), back }),
    h(
      'div',
      { class: 'body challenge' },
      big,
      done
        ? h(
            'p',
            { class: 'done-line' },
            icon('check-fat'),
            sched
              ? `Done ${formatDay(done.done_on)}. Plans change: change a day and add them again, and it still counts once.`
              : `Done ${formatDay(done.done_on)}. Logging it again is fine; it still counts once.`,
          )
        : null,
      h('p', { class: 'what' }, h('b', {}, 'What to do. '), c.ask),
      sched?.el,
      !work && c.trail !== 'AT' && c.trail !== 'LP' && c.trail !== 'HT'
        ? h('p', { class: 'trail-note' }, trailTag(c.trail), ' ', c.trail === 'ALL' ? 'Counts for all three trails.' : 'Counts for the trail you pick when you log it.')
        : null,
      c.note ? h('div', { class: 'gtk', role: 'note' }, icon('info'), h('p', {}, h('b', {}, 'Good to know. '), c.note)) : null,
      mini.el,
      // `at_source` and `at_note` are not shown: SPEC.md keeps them "for whoever checks or moves the pin, not shown
      // in the app".
      episodeBlock(content, c),
      sched
        ? null
        : h(
            'a',
            {
              class: 'btn primary block bigbtn',
              href: href('log', c.id, { label: pick?.label }),
              'aria-label': ACCESSIBLE_NAME,
            },
            icon('sparkle'),
            h('span', { class: 'bigbtn-t' }, pick?.label ?? 'Log it'),
          ),
    ),
  );
  return { el, title: c.name, cleanup: mini.cleanup };
}
