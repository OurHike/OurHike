import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  challengeById,
  challengesByKind,
  challengesBySection,
  challengesByTrail,
  episodesFor,
  iconNames,
  iconUrl,
  indexContent,
  loadContent,
  placedChallenges,
  sectionGroups,
  trailInSentence,
  trailLabel,
} from '../../web/js/content.js';
import { readJson, realContent, tinyContent } from './helpers.mjs';

describe('content.js indexContent() on the committed content/ files', () => {
  const content = realContent();

  it('indexes all 101 challenges by id, 56 hikes and 45 trail work (SPEC.md, "What it is")', () => {
    assert.equal(content.challenges.length, 101);
    assert.equal(content.byId.size, 101);
    assert.equal(challengesByKind(content, 'hike').length, 56);
    assert.equal(challengesByKind(content, 'work').length, 45);
  });

  it('puts every trail-work challenge in exactly one of the sections challenges.json lists', () => {
    const grouped = sectionGroups(content).flatMap((g) => g.challenges.map((c) => c.id));
    assert.equal(grouped.length, 45);
    assert.equal(new Set(grouped).size, 45);
  });

  it('keeps the six sections in the order challenges.json lists them, each with its title', () => {
    assert.deepEqual(
      sectionGroups(content).map((g) => [g.key, g.title]),
      Object.entries(readJson('challenges.json').sections),
    );
  });

  it('finds every episode title a challenge names in episodes.json', () => {
    for (const c of content.challenges) {
      assert.equal(episodesFor(content, c).length, (c.episodes ?? []).length, `${c.id} names a missing episode`);
    }
  });

  it('carries the Season screen tiers from challenges.json: Trail Legs 3 and 3, Triple Crowner 5 and 5 on AT, LP, HT', () => {
    assert.deepEqual(content.tiers.trail_legs, { hikes: 3, work: 3 });
    assert.deepEqual(content.tiers.triple_crowner, { hikes: 5, work: 5, every_trail: ['AT', 'LP', 'HT'] });
  });
});

describe('content.js indexContent() refusing bad input', () => {
  it('throws when two challenges share an id, because entries reference challenges by id', () => {
    const twice = { challenges: [{ id: 'H01', kind: 'hike' }, { id: 'H01', kind: 'hike' }] };
    assert.throws(() => indexContent({ challenges: twice }), /H01 appears twice/);
  });
});

describe('content.js lookups on the tiny invented season', () => {
  const content = tinyContent();

  it('challengeById() returns the challenge, or null for an id the list does not have', () => {
    assert.equal(challengeById(content, 'H04').trail, 'LP');
    assert.equal(challengeById(content, 'H99'), null);
  });

  it('challengesBySection() returns only trail work in that section, in file order', () => {
    assert.deepEqual(
      challengesBySection(content, 'crew').map((c) => c.id),
      ['W04', 'W05', 'W06'],
    );
  });

  it('sectionGroups() leaves out a section with no challenges (privy has none here)', () => {
    assert.deepEqual(
      sectionGroups(content).map((g) => g.key),
      ['own', 'crew'],
    );
  });

  it('challengesByTrail("LP") is an exact match by default: no ANY or ALL hikes', () => {
    assert.deepEqual(
      challengesByTrail(content, 'LP').map((c) => c.id),
      ['H04', 'H05'],
    );
  });

  it('challengesByTrail("LP", {wide: true, kind: "hike"}) adds the ANY and ALL hikes, and no trail work', () => {
    assert.deepEqual(
      challengesByTrail(content, 'LP', { wide: true, kind: 'hike' }).map((c) => c.id),
      ['H04', 'H05', 'H07', 'H08', 'H09'],
    );
  });

  it('challengesByTrail("TC") matches trail work on any Trail Conference trail, and wide does not widen it', () => {
    assert.equal(challengesByTrail(content, 'TC').length, 6);
    assert.equal(challengesByTrail(content, 'TC', { wide: true }).length, 6);
  });
});

describe('content.js placedChallenges() on the committed content', () => {
  it('returns only challenges with a numeric map spot, and leaves trail-wide hikes without a pin', () => {
    const content = realContent();
    const placed = placedChallenges(content);
    assert.ok(placed.length > 0);
    assert.ok(placed.every((c) => Number.isFinite(c.at.lat) && Number.isFinite(c.at.lon)));
    assert.ok(!placed.some((c) => c.id === 'H26'), 'H26 Paper Trail has no `at` and must get no pin');
  });
});

describe('content.js trail words a volunteer reads (SPEC.md word table)', () => {
  it('never shows LP or HT, and shows TC as "Any trail"', () => {
    for (const code of ['AT', 'LP', 'HT', 'ANY', 'ALL', 'TC']) {
      for (const long of [false, true]) {
        const text = trailLabel(code, { long });
        assert.doesNotMatch(text, /\b(LP|HT|TC)\b/, `${code} (${long ? 'long' : 'short'}) reads "${text}"`);
      }
    }
    assert.equal(trailLabel('TC'), 'Any trail');
    assert.equal(trailLabel('HT', { long: true }), 'Highlands Trail');
  });

  it('trailInSentence() says "the AT" and "the Highlands Trail"', () => {
    assert.equal(trailInSentence('AT'), 'the AT');
    assert.equal(trailInSentence('LP'), 'the Long Path');
    assert.equal(trailInSentence('HT'), 'the Highlands Trail');
  });
});

describe('content.js icons', () => {
  it('iconNames() lists every icon and icon2 once, and each has a file in web/icons/', async () => {
    const { existsSync } = await import('node:fs');
    const { fileURLToPath } = await import('node:url');
    const names = iconNames(realContent());
    assert.ok(names.length > 0);
    assert.equal(new Set(names).size, names.length);
    for (const name of names) {
      assert.ok(existsSync(fileURLToPath(iconUrl(name))), `web/icons/${name}-fill.svg is missing`);
    }
  });
});

describe('content.js loadContent() with a fake fetch', () => {
  const files = {
    'challenges.json': readJson('challenges.json'),
    'labels.json': readJson('labels.json'),
    'episodes.json': readJson('episodes.json'),
  };

  it('fetches the three files from web/content/ and indexes them', async () => {
    const asked = [];
    const fetch = async (url) => {
      asked.push(String(url));
      const name = String(url).split('/').at(-1);
      return { ok: true, status: 200, json: async () => files[name] };
    };
    const content = await loadContent({ fetch });
    assert.equal(content.challenges.length, 101);
    assert.equal(content.labels.length, readJson('labels.json').labels.length);
    assert.ok(asked.every((u) => u.includes('/web/content/')), asked.join(', '));
  });

  it('rejects, naming the file, when one of them is missing', async () => {
    const fetch = async (url) =>
      String(url).endsWith('labels.json')
        ? { ok: false, status: 404, json: async () => ({}) }
        : { ok: true, status: 200, json: async () => files[String(url).split('/').at(-1)] };
    await assert.rejects(loadContent({ fetch }), /labels\.json \(HTTP 404\)/);
  });
});
