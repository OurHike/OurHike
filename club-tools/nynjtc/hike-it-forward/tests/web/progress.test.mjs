import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  countWord,
  forVolunteer,
  hikeTrails,
  nextStep,
  recentlyDone,
  seasonProgress,
  seasonState,
  trailRuleSentence,
} from '../../web/js/progress.js';
import { entries, tinyContent } from './helpers.mjs';

const content = tinyContent();
const season = (specs) => seasonProgress(entries(specs), content);

describe('progress.js hikeTrails(): which trails a done hike counts for', () => {
  it('a hike placed on the AT counts for the AT even if the entry says Long Path', () => {
    assert.deepEqual(hikeTrails({ trail: 'AT' }, 'LP'), ['AT']);
  });

  it('an ALL hike ("15 miles per trail") counts for all three trails', () => {
    assert.deepEqual(hikeTrails({ trail: 'ALL' }, null), ['AT', 'LP', 'HT']);
  });

  it('an ANY hike counts for the trail picked when logging, and "Another trail" for none', () => {
    assert.deepEqual(hikeTrails({ trail: 'ANY' }, 'HT'), ['HT']);
    assert.deepEqual(hikeTrails({ trail: 'ANY' }, 'OTHER'), []);
    assert.deepEqual(hikeTrails({ trail: 'ANY' }, null), []);
  });
});

describe('progress.js seasonProgress() counts and tiers', () => {
  it('counts nothing for no entries', () => {
    const p = season([]);
    assert.equal(p.hikes, 0);
    assert.equal(p.work, 0);
    assert.equal(p.trailLegs, false);
    assert.equal(p.tripleCrowner, false);
    assert.deepEqual(p.missingTrails, ['AT', 'LP', 'HT']);
  });

  it('counts a challenge logged twice once toward the tiers', () => {
    const p = season(['H01', 'H01', 'W01', 'W01']);
    assert.equal(p.hikes, 1);
    assert.equal(p.work, 1);
  });

  it('gives Trail Legs at exactly three hikes and three trail work, not before', () => {
    assert.equal(season(['H01', 'H02', 'W01', 'W02', 'W03']).trailLegs, false);
    assert.equal(season(['H01', 'H02', 'H03', 'W01', 'W02', 'W03']).trailLegs, true);
  });

  it('withholds Triple Crowner at five and five while one trail has no hike', () => {
    const p = season(['H01', 'H02', 'H03', 'H04', 'H05', 'W01', 'W02', 'W03', 'W04', 'W05']);
    assert.equal(p.hikes, 5);
    assert.equal(p.tripleCrowner, false);
    assert.deepEqual(p.missingTrails, ['HT']);
  });

  it('gives Triple Crowner at five and five with a hike on the AT, the Long Path and the Highlands Trail', () => {
    const p = season(['H01', 'H02', 'H03', 'H04', 'H06', 'W01', 'W02', 'W03', 'W04', 'W05']);
    assert.equal(p.tripleCrowner, true);
    assert.equal(p.everyTrail, true);
  });

  it('lets an ANY hike logged on the Highlands Trail meet that trail', () => {
    const p = season(['H01', 'H04', 'H07:HT']);
    assert.deepEqual(p.trailsHiked, { AT: 1, LP: 1, HT: 1 });
    assert.equal(p.everyTrail, true);
  });

  it('lets the ALL hike alone meet all three trails', () => {
    assert.deepEqual(season(['H09']).trailsHiked, { AT: 1, LP: 1, HT: 1 });
  });

  it('counts an ANY hike logged on two trails for both trails, but once toward hikes', () => {
    const p = season(['H07:AT', 'H07:LP']);
    assert.equal(p.hikes, 1);
    assert.deepEqual(p.trailsHiked, { AT: 1, LP: 1, HT: 0 });
  });

  it('never counts trail work toward a trail', () => {
    assert.deepEqual(season(['W01:AT']).trailsHiked, { AT: 0, LP: 0, HT: 0 });
  });

  it('skips an entry for a challenge the list no longer has, and reports it in unknown', () => {
    const p = season(['H01', 'H77']);
    assert.equal(p.hikes, 1);
    assert.deepEqual(p.unknown, ['H77']);
  });

  it('reads the thresholds from content.tiers, so the organiser can change them without code', () => {
    const easier = { ...content, tiers: { ...content.tiers, trail_legs: { hikes: 1, work: 1 } } };
    assert.equal(seasonProgress(entries(['H01', 'W01']), easier).trailLegs, true);
  });
});

describe('progress.js nextStep(): the Season screen sentence', () => {
  it('says how to start when nothing is done', () => {
    assert.equal(
      nextStep(season([])),
      'Pick any challenge to start. Three hikes and three trail-work challenges get you your Trail Legs.',
    );
  });

  it('counts down both kinds to Trail Legs, saying "more" only for a kind already started', () => {
    assert.equal(nextStep(season(['H01'])), 'Two more hikes and three trail-work challenges get you your Trail Legs.');
  });

  it('uses "gets" for a single thing left', () => {
    assert.equal(
      nextStep(season(['H01', 'H02', 'H03', 'W01', 'W02'])),
      'One more trail-work challenge gets you your Trail Legs.',
    );
  });

  it('matches the wireframe once Trail Legs is done and one trail-work challenge is left (frame 11)', () => {
    assert.equal(
      nextStep(season(['H01', 'H02', 'H04', 'H06', 'H07:AT', 'W01', 'W02', 'W03', 'W04'])),
      'You have your Trail Legs. One more trail-work challenge makes you a Triple Crowner.',
    );
  });

  it('names the missing trail when the hike count is already met', () => {
    assert.equal(
      nextStep(season(['H01', 'H02', 'H03', 'H04', 'H05', 'W01', 'W02', 'W03', 'W04', 'W05'])),
      'You have your Trail Legs. A hike on the Highlands Trail makes you a Triple Crowner.',
    );
  });

  it('asks for hikes on two missing trails as exactly the hikes needed', () => {
    assert.equal(
      nextStep(season(['H01', 'H02', 'H03', 'W01', 'W02', 'W03', 'W04', 'W05'])),
      'You have your Trail Legs. Hikes on the Long Path and the Highlands Trail make you a Triple Crowner.',
    );
  });

  it('asks for more hikes than missing trails with "one on" the missing trail', () => {
    assert.equal(
      nextStep(season(['H01', 'H02', 'H04', 'W01', 'W02', 'W03'])),
      'You have your Trail Legs. Two more hikes, one on the Highlands Trail, and two more trail-work challenges make you a Triple Crowner.',
    );
  });

  it('thanks a Triple Crowner and promises no prize (demo entries are never drawn)', () => {
    const s = nextStep(season(['H01', 'H02', 'H03', 'H04', 'H06', 'W01', 'W02', 'W03', 'W04', 'W05']));
    assert.equal(s, 'You are a Triple Crowner. Thank you for every mile, and every minute.');
  });

  it('never uses a word SPEC.md says a volunteer must not read', () => {
    const banned = /\b(card|cards|deck|suit|earn|earns|earned|unearned|submit|LP|HT|TC)\b/i;
    const cases = [[], ['H01'], ['H01', 'H02', 'H03', 'W01', 'W02', 'W03'], ['H09', 'H01', 'W01', 'W02', 'W03']];
    for (const c of cases) {
      const p = season(c);
      assert.doesNotMatch(nextStep(p), banned, c.join(','));
      assert.doesNotMatch(trailRuleSentence(p), banned, c.join(','));
    }
  });
});

describe('progress.js trailRuleSentence()', () => {
  it('says the trail part of Triple Crowner is done when all three are hiked', () => {
    assert.equal(
      trailRuleSentence(season(['H09'])),
      'A hike on all three trails: that part of Triple Crowner is done.',
    );
  });

  it('names the trails with no hike yet', () => {
    assert.equal(trailRuleSentence(season(['H01'])), 'No hike on the Long Path or the Highlands Trail yet.');
  });
});

describe('progress.js forVolunteer()', () => {
  it('keeps only records logged as that vid, and treats a missing vid as demo', () => {
    const records = [
      { entry_id: 'a', vid: '0035e00000AbCdEFGH' },
      { entry_id: 'b', vid: null },
      { entry_id: 'c' },
    ];
    assert.deepEqual(
      forVolunteer(records, '0035e00000AbCdEFGH').map((r) => r.entry_id),
      ['a'],
    );
    assert.deepEqual(
      forVolunteer(records, null).map((r) => r.entry_id),
      ['b', 'c'],
    );
  });
});

describe('progress.js forVolunteer() and refusals', () => {
  it('drops a record the Sheet refused for good, which will never count there either', () => {
    const records = [
      { entry_id: 'a', vid: null },
      { entry_id: 'b', vid: null, refused: 'outside_season' },
    ];
    assert.deepEqual(
      forVolunteer(records, null).map((r) => r.entry_id),
      ['a'],
    );
  });
});

describe('progress.js recentlyDone()', () => {
  it('lists the newest done challenges first, each once, at most n', () => {
    const es = [
      { entry_id: '1', challenge_id: 'H01', done_on: '2027-04-01', logged_at: 1 },
      { entry_id: '2', challenge_id: 'H04', done_on: '2027-05-01', logged_at: 2 },
      { entry_id: '3', challenge_id: 'W01', done_on: '2027-05-01', logged_at: 3 },
      { entry_id: '4', challenge_id: 'H01', done_on: '2027-03-15', logged_at: 4 },
      { entry_id: '5', challenge_id: 'H99', done_on: '2027-06-01', logged_at: 5 },
    ];
    assert.deepEqual(
      recentlyDone(es, content, 3).map((r) => r.challenge.id),
      ['W01', 'H04', 'H01'],
    );
  });
});

describe('progress.js countWord() and seasonState()', () => {
  it('spells one to ten and uses digits above', () => {
    assert.equal(countWord(1), 'one');
    assert.equal(countWord(10), 'ten');
    assert.equal(countWord(11), '11');
  });

  it('puts March 1 and October 1 inside the 2027 season, and the days either side outside', () => {
    const s = { opens: '2027-03-01', closes: '2027-10-01' };
    assert.equal(seasonState('2027-02-28', s), 'before');
    assert.equal(seasonState('2027-03-01', s), 'open');
    assert.equal(seasonState('2027-10-01', s), 'open');
    assert.equal(seasonState('2027-10-02', s), 'closed');
  });
});
