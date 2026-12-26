// Pieces more than one screen uses: the app bar, trail tags and emblems with their blaze marks, challenge tiles,
// the meters, the demo strip and the "N waiting to send" bar.

import { trailLabel } from '../content.js';
import { pips } from '../format.js';
import { href } from '../router.js';
import { photoCredit, tileFace, tintColours } from '../tiles.js';
import { h, icon, srOnly } from './dom.js';

const APP_ICON = new URL('../../icons/app-icon.svg', import.meta.url).href;

/**
 * The green bar at the top of a screen. Its title is the screen's one <h1>, which the app focuses after each
 * navigation so a screen reader starts at the new screen. `back` is the parent screen's hash; the app turns a tap
 * on it into history.back() when there is history inside the app to go back through.
 */
export function appBar({ title, sub = null, back = null }) {
  return h(
    'header',
    { class: 'abar' },
    back
      ? h('a', { class: 'ab-back', href: back, 'data-back': '', 'aria-label': 'Back' }, icon('caret-left'))
      : h('img', { class: 'ab-logo', src: APP_ICON, alt: '', width: 40, height: 40 }),
    h('div', { class: 'ab-t' }, h('h1', { tabindex: '-1' }, title), sub ? h('p', { class: 'ab-sub' }, sub) : null),
  );
}

/**
 * A trail's tag with its blaze (SPEC.md, "Trails by blaze"): the AT a dark green #03633d pill with its white blaze,
 * because a white blaze on a white pill disappears; the Long Path and Highlands light, with an aqua bar and a teal
 * diamond. Codes that are not one of the three (`ANY`, `ALL`, `TC`) get a plain tag in words.
 */
export function trailTag(code, { small = false } = {}) {
  const known = ['AT', 'LP', 'HT'].includes(code);
  return h(
    'span',
    { class: ['ttag', `t-${String(code).toLowerCase()}`, small && 'sm'] },
    known ? h('i', { class: 'blaze', 'aria-hidden': 'true' }) : null,
    trailLabel(code),
  );
}

/** The round (AT, Long Path) or diamond (Highlands) emblem the Season screen puts beside each trail's count. */
export function trailEmblem(code) {
  return h('span', { class: ['emb', `e-${code}`], 'aria-hidden': 'true' }, h('i'));
}

/** The kind's icon: a boot for hikes, an axe (the nearest Phosphor has to a Pulaski) for trail work. */
export function kindIcon(kind, opts) {
  return icon(kind === 'work' ? 'axe' : 'boot', opts);
}

/** The face of a tile or a large picture when there is no photo: an icon on the Tint wash, or "photo to come". */
export function plainArt(face, challenge, { large = false } = {}) {
  if (face.type === 'icon') {
    return h(
      'span',
      { class: 'art-face icon' },
      icon(face.icon, { cls: 'art-ic' }),
      face.icon2 ? icon(face.icon2, { cls: 'art-ic2' }) : null,
    );
  }
  return h(
    'span',
    { class: 'art-face to-come' },
    icon('boot', { cls: 'art-ic' }),
    h('span', { class: 'to-come-t', 'aria-hidden': large ? null : 'true' }, 'Photo to come'),
  );
}

/** A challenge's picture: its photo, falling back to plainArt() if the file does not load. */
export function challengeArt(challenge, { size = 'small' } = {}) {
  const face = tileFace(challenge, { size });
  const large = size === 'large';
  if (face.type !== 'photo') return plainArt(face, challenge, { large });
  const img = h('img', {
    src: face.src,
    alt: large && challenge.photo?.subject ? challenge.photo.subject : '',
    loading: large ? 'eager' : 'lazy',
    decoding: 'async',
    class: 'art-photo',
  });
  img.addEventListener('error', () => img.replaceWith(plainArt(face.fallback, challenge, { large })), { once: true });
  return img;
}

/** Inline CSS variables for a trail-work challenge's Tint colours. */
export function tintStyle(challenge) {
  const t = tintColours(challenge.section);
  return { '--c': t.c, '--d': t.d, '--p': t.p, '--m': t.m };
}

/**
 * A challenge tile: picture, kind badge, name and line (SPEC.md: a name is never shown without its line), its
 * trail, and a gold check when done. The whole tile is one link to the challenge.
 */
export function tile(challenge, { done = false, note = null } = {}) {
  const work = challenge.kind === 'work';
  return h(
    'a',
    {
      class: ['tile', work ? 'work' : 'hike', done && 'done'],
      href: href('challenge', challenge.id),
      style: work ? tintStyle(challenge) : null,
    },
    h(
      'span',
      { class: 'tile-art' },
      challengeArt(challenge),
      challenge.episodes?.length
        ? h('span', { class: 'tile-listen' }, icon('headphones'), srOnly('Has a podcast episode. '))
        : null,
    ),
    // Hikes carry the boot in the corner (the wireframes); trail work's Tint tiles carry none (the approved board).
    !work ? h('span', { class: 'tile-badge', 'aria-hidden': 'true' }, kindIcon(challenge.kind)) : null,
    done ? h('span', { class: 'tile-seal' }, icon('check-fat'), srOnly('Done. ')) : null,
    h(
      'span',
      { class: 'tile-plate' },
      h('span', { class: 'tile-name' }, challenge.name),
      h('span', { class: 'tile-line' }, challenge.line),
      note ? h('span', { class: 'tile-note' }, note) : null,
      !work ? h('span', { class: 'tile-foot' }, trailTag(challenge.trail, { small: true })) : null,
    ),
  );
}

/** A grid of tiles, three across on a phone. */
export function tileGrid(challenges, done, opts = {}) {
  return h('div', { class: 'grid3', ...opts }, challenges.map((c) => tile(c, { done: done.has(c.id) })));
}

/**
 * One of the Season screen's two meters: the count, five pips with a gold mark after the Trail Legs number, and
 * the two finish lines under them. The numbers come from challenges.json's `tiers`.
 */
export function meter(kind, n, tiers) {
  const legs = kind === 'work' ? tiers.trail_legs.work : tiers.trail_legs.hikes;
  const crown = kind === 'work' ? tiers.triple_crowner.work : tiers.triple_crowner.hikes;
  const label = kind === 'work' ? 'Trail work' : 'Hikes';
  const noun = kind === 'work' ? (n === 1 ? 'trail-work challenge' : 'trail-work challenges') : n === 1 ? 'hike' : 'hikes';
  return h(
    'div',
    { class: ['meter', kind] },
    h('p', { class: 'm-h' }, kindIcon(kind), label),
    h('p', { class: 'm-n' }, String(n), srOnly(` ${noun} done`)),
    h(
      'div',
      { class: 'pips', 'aria-hidden': 'true', style: { '--legs': legs } },
      pips(n, crown).map((on, i) => h('i', { class: [on && 'on', i === legs - 1 && 'legs'] })),
    ),
    h('p', { class: 'm-k' }, h('span', {}, `Trail Legs ${legs}`), h('span', {}, `Triple Crowner ${crown}`)),
  );
}

/**
 * The demo-mode banner (SPEC.md, "Identity": "a banner says so"), in the welcome wireframe's words. `full` is the
 * welcome screen's version; every other screen carries the short one, so a volunteer whose home-screen app lost
 * their link (identity.js, @unvalidated on iPhone) sees it on whatever screen they open. `brokenLink` (identity.js
 * isBrokenLink) is a dashboard link that arrived without a well-formed vid and sig: the banner says so and what to
 * do, rather than claiming the app was opened outside the dashboard.
 */
export function demoStrip({ full = false, brokenLink = false } = {}) {
  let text;
  if (brokenLink) {
    text = full
      ? 'Your link from the volunteer dashboard looks cut short, so anything you log here is for trying it out and is not entered in the drawing. Open Hike It Forward again from your dashboard.'
      : 'Your dashboard link looks cut short: open Hike It Forward again from your volunteer dashboard to be entered in the drawing.';
  } else {
    text = full
      ? 'You opened this outside the volunteer dashboard, so anything you log here is for trying it out and is not entered in the drawing.'
      : 'Anything you log here is for trying it out and is not entered in the drawing.';
  }
  return h(
    'div',
    { class: ['demo-strip', full && 'full'], role: 'note' },
    icon('flag'),
    h('p', {}, h('b', {}, 'Demo trail. '), text),
  );
}

/** The dark "N waiting to send" bar, from format.js waitingSummary(). */
export function waitingBar(summary) {
  if (!summary) return null;
  return h(
    'div',
    { class: 'waiting', role: 'status' },
    icon('wifi-slash'),
    h('div', {}, h('b', {}, summary.title), h('span', {}, summary.detail)),
  );
}

/** "Photo: ATC · West Mountain Shelter" under a large photo. */
export function creditLine(challenge) {
  const text = photoCredit(challenge);
  return text ? h('p', { class: 'credit' }, text) : null;
}

/** A section heading with a count on the right ("On your own section · 9"). */
export function sectionHead(title, n, { iconName = null, colour = null, level = 'h2' } = {}) {
  return h(
    level,
    { class: 'tsec' },
    iconName ? h('span', { class: 'tsec-dot', style: colour ? { background: colour } : null }, icon(iconName)) : null,
    h('span', { class: 'tsec-t' }, title),
    n !== null && n !== undefined ? h('span', { class: 'tsec-n' }, srOnly(', '), String(n), srOnly(' challenges')) : null,
  );
}
