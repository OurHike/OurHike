// Screen 9, Prizes (SPEC.md): the two finish lines and the drawing, in plain words.
//
// The finish lines come from challenges.json's `tiers`. The prize counts are SPEC.md's draw.py: Triple Crowners
// first (3 grand prizes), then Trail Legs from everyone left (10 volunteer prizes, 5 staff prizes), one prize
// per person. What each prize is was a placeholder in the wireframes ("Prize names and contents are
// placeholders"), so this screen names none.

import { h, icon } from './dom.js';
import { appBar } from './parts.js';

export const PRIZE_COUNTS = { grand: 3, volunteer: 10, staff: 5 };

export function render({ state }) {
  const { tiers } = state.content;
  const legs = tiers.trail_legs;
  const crown = tiers.triple_crowner;
  const el = h(
    'div',
    { class: 'screen' },
    appBar({ title: 'Prizes', sub: 'Our thank-you, drawn at the fall celebration' }),
    h(
      'div',
      { class: 'body prizes' },
      h(
        'section',
        { class: 'tier crown', 'aria-labelledby': 'tier-crown' },
        h('span', { class: 'tier-badge', 'aria-hidden': 'true' }, icon('crown')),
        h('h2', { id: 'tier-crown' }, icon('sparkle'), `Triple Crowner · ${PRIZE_COUNTS.grand} grand prizes`),
        h('p', {}, `${crown.hikes} hikes + ${crown.work} trail work, with a hike on each of the three trails.`),
        h('p', { class: 'tier-more' }, 'Triple Crowners are drawn first. Anyone not drawn there is still in the Trail Legs drawing.'),
      ),
      h(
        'section',
        { class: 'tier legs', 'aria-labelledby': 'tier-legs' },
        h('span', { class: 'tier-badge', 'aria-hidden': 'true' }, icon('boot')),
        h('h2', { id: 'tier-legs' }, icon('sparkle'), `Trail Legs · ${PRIZE_COUNTS.volunteer} prizes`),
        h('p', {}, `${legs.hikes} hikes + ${legs.work} trail work. Everyone who gets there gets the patch.`),
      ),
      h(
        'section',
        { class: 'tier staff', 'aria-labelledby': 'tier-staff' },
        h('h2', { id: 'tier-staff' }, `Staff who maintain trail · ${PRIZE_COUNTS.staff} prizes`),
        h('p', {}, 'Same finish line, own drawing. Whether you count as a maintainer is your own call.'),
      ),
      h(
        'div',
        { class: 'rules' },
        h('h2', {}, 'The fine print, kept short'),
        h(
          'ul',
          {},
          h('li', {}, 'One prize per person. Triple Crowners are drawn first, then Trail Legs from everyone left.'),
          h('li', {}, "The honor system, like the ATC's. Saw work and rock moving follow the Conference's usual training."),
          h('li', {}, 'The draw is public, and anyone can check it was fair.'),
          h('li', {}, 'Entries made in the demo are never drawn.'),
        ),
      ),
    ),
  );
  return { el, title: 'Prizes' };
}
