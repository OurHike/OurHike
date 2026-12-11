import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  countsForText,
  dateLimits,
  eventWhen,
  filterEvents,
  formatDay,
  formatLongDay,
  hoursPhrase,
  kindCountSentence,
  kindTrailLine,
  nameList,
  pips,
  refusedReason,
  seasonSpan,
  seasonTitle,
  spotifyEmbedUrl,
  tallyItems,
  upcomingEvents,
  waitingSummary,
} from '../../web/js/format.js';
import { seasonProgress } from '../../web/js/progress.js';
import { entries, realContent, tinyContent } from './helpers.mjs';

const content = realContent();
const SEASON = { opens: '2027-03-01', closes: '2027-10-01' };

describe('format.js dates', () => {
  it('writes a day the way the wireframes do: "Sat, Mar 13, 2027"', () => {
    assert.equal(formatDay('2027-03-13'), 'Sat, Mar 13, 2027');
    assert.equal(formatDay('2027-03-13', { year: false }), 'Sat, Mar 13');
    assert.equal(formatDay('2027-03-13', { weekday: false }), 'Mar 13, 2027');
  });

  it('shows a date that is not a calendar day as it was, rather than rolling it into a wrong one', () => {
    assert.equal(formatDay('2027-02-30'), '2027-02-30');
    assert.equal(formatDay('soon'), 'soon');
  });

  it('writes the season as "Mar 1 – Oct 1, 2027" and its first day as "March 1, 2027"', () => {
    assert.equal(seasonSpan(SEASON), 'Mar 1 – Oct 1, 2027');
    assert.equal(formatLongDay(SEASON.opens), 'March 1, 2027');
  });
});

describe('format.js eventWhen(): the date block on a Crew Call row', () => {
  it('reads a date-only start as that calendar day, not the evening before in New York', () => {
    assert.deepEqual(eventWhen('2027-06-05'), { dow: 'SAT', mon: 'JUN', day: '5', time: null, key: '2027-06-05' });
  });

  it('shows a timestamp in New York time: 13:00 UTC on June 5 is 9:00 AM there', () => {
    assert.deepEqual(eventWhen('2027-06-05T13:00:00Z'), { dow: 'SAT', mon: 'JUN', day: '5', time: '9:00 AM', key: '2027-06-05' });
  });

  it('puts a late-evening UTC time on the New York day it falls on', () => {
    assert.equal(eventWhen('2027-06-06T02:30:00Z').key, '2027-06-05');
  });

  it('answers null for a start it cannot read', () => {
    assert.equal(eventWhen('next Saturday'), null);
    assert.equal(eventWhen(''), null);
  });
});

describe('format.js Crew Call lists', () => {
  const events = [
    { id: 'b', title: 'Later', start: '2027-06-07', counts_for: ['W02'] },
    { id: 'a', title: 'Sooner', start: '2027-06-05', counts_for: ['W11', 'W02'] },
    { id: 'p', title: 'Past', start: '2027-06-01', counts_for: [] },
    { id: 'x', title: 'Unreadable', start: 'tbd', counts_for: [] },
  ];

  it('keeps events from today on, soonest first, and drops unreadable starts', () => {
    assert.deepEqual(upcomingEvents(events, '2027-06-05').map((e) => e.id), ['a', 'b']);
  });

  it('filters by the challenge an event counts for: Shelters & privies is W11 Privy Council', () => {
    const up = upcomingEvents(events, '2027-06-01');
    assert.deepEqual(filterEvents(up, 'shelters').map((e) => e.id), ['a']);
    assert.equal(filterEvents(up, 'all').length, 3);
  });

  it('names what an event counts for, by challenge name, skipping ids not in the content', () => {
    assert.equal(countsForText(['W02', 'W23', 'W99'], content), "Counts for Crew Cut · Party Like It's Trails Day");
    assert.equal(countsForText([], content), '');
  });
});

describe('format.js waitingSummary(): the "N waiting to send" bar', () => {
  const item = (id) => ({ entry: { challenge_id: id } });

  it('is null when nothing waits', () => {
    assert.equal(waitingSummary([], content), null);
  });

  it('names the one entry and promises only "the next time you open the app with signal"', () => {
    assert.deepEqual(waitingSummary([item('H03')], content), {
      title: '1 waiting to send',
      detail: 'Shelter Skelter, saved on this phone. It sends the next time you open the app with signal.',
    });
  });

  it('shortens a long list to two names and a count', () => {
    const s = waitingSummary([item('H03'), item('W04'), item('H01')], content);
    assert.equal(s.title, '3 waiting to send');
    assert.match(s.detail, /^Shelter Skelter, Timber! and 1 more, saved on this phone\. They send/);
  });

  it('says the app is not connected, rather than blaming the signal, while config.js has the placeholder', () => {
    assert.match(waitingSummary([item('H03')], content, { notSetUp: true }).detail, /not connected to the Trail Conference's Sheet yet/);
  });
});

describe('format.js smaller sentences', () => {
  it('lists names as a sentence does', () => {
    assert.equal(nameList(['A']), 'A');
    assert.equal(nameList(['A', 'B']), 'A and B');
    assert.equal(nameList(['A', 'B', 'C', 'D']), 'A, B and 2 more');
  });

  it('writes the hours step: hours as given, or "Your hours" when none were given', () => {
    assert.equal(hoursPhrase(4.5, '2027-03-13'), '4.5 hours on Sat, Mar 13');
    assert.equal(hoursPhrase(1, '2027-03-13'), '1 hour on Sat, Mar 13');
    assert.equal(hoursPhrase(null, '2027-03-13'), 'Your hours on Sat, Mar 13');
  });

  it('never prints a trail code a volunteer would not know: LP is "Long Path", TC is "Any trail"', () => {
    assert.equal(kindTrailLine(content.byId.get('H12')), 'Hikes · Long Path');
    assert.equal(kindTrailLine(content.byId.get('W04')), 'Trail work · Any trail');
    assert.equal(kindTrailLine(content.byId.get('H16'), { long: false }), 'Hikes · Highlands');
  });

  it("explains a refusal in the volunteer's words, and never prints the Sheet's code", () => {
    assert.equal(refusedReason('outside_season', SEASON), 'Its date is outside the season (Mar 1 – Oct 1, 2027).');
    assert.match(refusedReason('bad_signature', SEASON), /volunteer dashboard/);
    assert.match(refusedReason('bad_trail', SEASON), /which of the three trails/);
    // A code is never shown: it is jargon (SPEC.md, "Words the app uses").
    for (const code of ['weird', 'bad_photo_count', 'bad_json', null]) {
      const text = refusedReason(code, SEASON);
      assert.match(text, /^The Sheet could not take it\./);
      if (code) assert.ok(!text.includes(code), text);
    }
  });

  it('turns the tally into things done, never people, and nothing when there is no tally', () => {
    assert.deepEqual(tallyItems({ done: 9, hikes: 5, work: 1, photos: 3 }), [
      { n: 5, label: 'hikes' },
      { n: 1, label: 'trail-work challenge' },
      { n: 3, label: 'photos shared' },
    ]);
    assert.deepEqual(tallyItems(null), []);
  });

  it('fills the pips up to five and stays full past five', () => {
    assert.deepEqual(pips(2), [true, true, false, false, false]);
    assert.deepEqual(pips(9), [true, true, true, true, true]);
  });

  it('starts the celebration with the count of the kind just logged', () => {
    const p = seasonProgress(entries(['H01', 'H02', 'W01']), tinyContent());
    assert.equal(kindCountSentence(p, 'hike'), 'Two hikes.');
    assert.equal(kindCountSentence(p, 'work'), 'One trail-work challenge.');
  });

  it('titles the Season screen with the name the volunteer gave, or "Your season"', () => {
    assert.equal(seasonTitle('Sam'), "Sam's season");
    assert.equal(seasonTitle('  '), 'Your season');
  });

  it('embeds only a Spotify episode link, so nothing else becomes an iframe', () => {
    assert.equal(
      spotifyEmbedUrl('https://open.spotify.com/episode/1oBjrCLKfkJTYVeBq2mnzP'),
      'https://open.spotify.com/embed/episode/1oBjrCLKfkJTYVeBq2mnzP',
    );
    assert.equal(spotifyEmbedUrl('https://example.com/episode/abc'), null);
    assert.equal(spotifyEmbedUrl('https://open.spotify.com/show/abc'), null);
  });
});

describe('format.js dateLimits(): the days the Log it form offers', () => {
  it('offers a signed volunteer the season up to today', () => {
    assert.deepEqual(dateLimits(SEASON, '2027-05-10', false), { min: '2027-03-01', max: '2027-05-10', blocked: null });
  });

  it('stops at the last day once the season has closed', () => {
    assert.deepEqual(dateLimits(SEASON, '2027-11-02', false), { min: '2027-03-01', max: '2027-10-01', blocked: null });
  });

  it('blocks a signed volunteer before the season opens, since the Sheet refuses those dates for good', () => {
    assert.equal(dateLimits(SEASON, '2026-12-11', false).blocked, 'before');
  });

  it('lets demo mode log any day up to today, as the Sheet skips the season check for demo entries', () => {
    assert.deepEqual(dateLimits(SEASON, '2026-12-11', true), { min: null, max: '2026-12-11', blocked: null });
  });
});
