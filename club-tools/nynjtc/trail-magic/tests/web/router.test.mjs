import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { TABS, href, parentOf, parseHash, showsTabBar, tabFor } from '../../web/js/router.js';
import { realContent } from './helpers.mjs';

describe('router.js parseHash(): the screen a hash names', () => {
  it('reads a screen with an id and a query', () => {
    assert.deepEqual(parseHash('#/challenge/H03?label=Bag%20it'), { name: 'challenge', id: 'H03', query: { label: 'Bag it' } });
  });

  it('reads a plain screen and its filters', () => {
    assert.deepEqual(parseHash('#/challenges?kind=work'), { name: 'challenges', id: null, query: { kind: 'work' } });
  });

  it('sends an empty hash to Season and marks it as a fallback', () => {
    assert.deepEqual(parseHash(''), { name: 'season', id: null, query: {}, fallback: true });
    assert.equal(parseHash(undefined).name, 'season');
  });

  it('sends an unknown screen, or a log form with no challenge id, to Season', () => {
    assert.equal(parseHash('#/leaderboard').fallback, true);
    assert.equal(parseHash('#/log').fallback, true);
  });

  it('keeps a malformed percent-escape as typed instead of throwing', () => {
    assert.equal(parseHash('#/challenge/H%E0').id, 'H%E0');
  });
});

describe('router.js href(): building a hash', () => {
  it('round-trips through parseHash()', () => {
    const h = href('log', 'W04', { label: 'Tools down' });
    assert.equal(h, '#/log/W04?label=Tools+down');
    assert.deepEqual(parseHash(h), { name: 'log', id: 'W04', query: { label: 'Tools down' } });
  });

  it('leaves out empty query values, so "#/map" has no stray "?"', () => {
    assert.equal(href('map', null, { c: '', d: null, e: undefined }), '#/map');
  });
});

describe('router.js tab bar', () => {
  it('lists the five tabs in the order SPEC.md gives: Season · Map · Challenges · Crew Call · Prizes', () => {
    assert.deepEqual(
      TABS.map((t) => t.label),
      ['Season', 'Map', 'Challenges', 'Crew Call', 'Prizes'],
    );
  });

  it('lights Challenges for a challenge page and Season for Install, and nothing for the log form', () => {
    assert.equal(tabFor(parseHash('#/challenge/H01')), 'challenges');
    assert.equal(tabFor(parseHash('#/install')), 'season');
    assert.equal(tabFor(parseHash('#/log/H01')), null);
  });

  it('hides the tab bar on the welcome, the log form and the celebration only', () => {
    const hidden = ['#/welcome', '#/log/H01', '#/celebrate/e1'].filter((h) => !showsTabBar(parseHash(h)));
    assert.equal(hidden.length, 3);
    assert.equal(showsTabBar(parseHash('#/map')), true);
  });
});

describe('router.js parentOf(): where Back goes from a link opened cold', () => {
  const content = realContent();

  it('goes from a trail-work challenge to the Trail work list, and from a hike to Hikes', () => {
    assert.equal(parentOf(parseHash('#/challenge/W04'), content), '#/challenges?kind=work');
    assert.equal(parentOf(parseHash('#/challenge/H03'), content), '#/challenges');
  });

  it('goes from the log form to its challenge', () => {
    assert.equal(parentOf(parseHash('#/log/H03'), content), '#/challenge/H03');
  });
});
