// Screen 1, Welcome (SPEC.md): the thank-you, the three steps, "What should we call you?" and "Count me in".
// The words are the approved wireframe's (2026-12-11). Shown on the first open, and from the Season screen's
// "About the challenge" link after that.

import { setName } from '../identity.js';
import { cap, seasonSpan } from '../format.js';
import { countWord as word } from '../progress.js';
import { href } from '../router.js';
import { h, icon } from './dom.js';
import { demoStrip } from './parts.js';

export const WELCOMED_KEY = 'tm.welcomed';

function heroArt() {
  // Two tiles over the hills: a boot for hikes, an axe for trail work. Decorative.
  const tileArt = (cls, iconName, label) =>
    h('span', { class: ['hero-tile', cls] }, icon(iconName, { cls: 'hero-ic' }), h('span', {}, label));
  return h(
    'div',
    { class: 'hero-art', 'aria-hidden': 'true' },
    h('span', { class: 'hills' }),
    h('span', { class: 'spark s1' }, icon('sparkle')),
    h('span', { class: 'spark s2' }, icon('sparkle')),
    h('span', { class: 'spark s3' }, icon('sparkle')),
    tileArt('t-hike', 'boot', 'Hikes'),
    tileArt('t-work', 'axe', 'Trail work'),
  );
}

export function render({ state, navigate }) {
  const { tiers, season } = state.content;
  const legs = tiers.trail_legs;
  const crown = tiers.triple_crowner;
  const same = legs.hikes === legs.work && crown.hikes === crown.work;
  const nameInput = h('input', {
    id: 'welcome-name',
    type: 'text',
    name: 'name',
    autocomplete: 'given-name',
    maxlength: '40',
    value: state.name,
  });

  function onSubmit(event) {
    event.preventDefault();
    const name = nameInput.value.trim();
    setName(name);
    state.name = name;
    try {
      localStorage.setItem(WELCOMED_KEY, '1');
    } catch {
      // storage blocked: the welcome shows again next time, which is harmless
    }
    navigate(href('season'), { replace: true });
  }

  const el = h(
    'div',
    { class: 'screen welcome' },
    h(
      'div',
      { class: 'wl-hero' },
      state.demo ? demoStrip({ full: true, brokenLink: state.brokenLink }) : null,
      heroArt(),
      h('h1', { tabindex: '-1' }, 'Hikes. Trail work.', h('span', {}, 'Make some trail magic.')),
    ),
    h(
      'form',
      { class: 'body wl-body', onsubmit: onSubmit },
      h(
        'p',
        { class: 'thanks' },
        h('b', {}, 'Thank you.'),
        ' The Trail Conference is grateful for every minute you put into the trail. This season is our way of saying so: the best of the AT, the Long Path and the Highlands Trail, and prizes that make your next hike a little easier.',
      ),
      h(
        'ol',
        { class: 'wl-steps' },
        h('li', {}, h('b', {}, 'Do some of each:'), ' hikes to places on the three long trails, and the work that keeps them open.'),
        // The patch is the approved wireframe's promise, not SPEC.md's; the organiser owns it.
        h(
          'li',
          {},
          h('b', {}, same ? `${cap(word(legs.hikes))} of each gets you your Trail Legs:` : 'Trail Legs:'),
          ' a patch in the mail, and a ticket for 10 prizes.',
        ),
        h(
          'li',
          {},
          h('b', {}, same ? `${cap(word(crown.hikes))} of each, on all three trails, makes you a Triple Crowner:` : 'Triple Crowner:'),
          ' a ticket for the 3 grand prizes too.',
        ),
      ),
      h('label', { class: 'field', for: 'welcome-name' }, h('span', { class: 'f-label' }, 'What should we call you?')),
      nameInput,
      h('p', { class: 'hint' }, 'Kept on this phone only, for the top of your Season screen.'),
      h('button', { type: 'submit', class: 'btn primary block' }, state.demo ? 'Count me in' : "Let's go"),
      h('p', { class: 'fine' }, `Season ${seasonSpan(season)}. The honor system, like the ATC's Summer Bucket List.`),
    ),
  );
  return { el, title: 'Welcome' };
}
