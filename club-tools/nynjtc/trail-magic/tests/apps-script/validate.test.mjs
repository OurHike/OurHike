// The pure helpers behind POST a=log: validateEntry, isCalendarDate, kindOf, shapeEntryRow and tallyRows, called
// directly with no fake service in the way.

import assert from 'node:assert/strict';
import { test } from 'node:test';

import { entry, loadCodeGs, plain } from './harness.mjs';

const gs = loadCodeGs();
const { ctx } = gs;
const check = (fields, options) => plain(ctx.validateEntry(entry(fields), options));
const error = (fields, options) => check(fields, options).error;

test('validateEntry returns the cleaned entry, with blanks for what was not sent', () => {
  assert.deepEqual(check({ trail: undefined }), {
    ok: true,
    entry: {
      entry_id: '3f2a9c1e-7b4d-4e8a-9c0f-1a2b3c4d5e6f',
      challenge_id: 'H02',
      done_on: '2027-05-01',
      trail: '',
      lat: '',
      lon: '',
      note: '',
      hours: '',
      photo_count: 0,
    },
  });
});

test('validateEntry refuses something that is not an entry object', () => {
  for (const bad of [null, undefined, 'H02', [entry()]]) {
    assert.equal(plain(ctx.validateEntry(bad)).error, 'bad_entry', String(bad));
  }
});

test('an entry_id must be 8 to 64 letters, digits or hyphens, since it ends up in a Drive file name', () => {
  assert.equal(error({ entry_id: 'abc' }), 'bad_entry_id');
  assert.equal(error({ entry_id: '../../etc/passwd' }), 'bad_entry_id');
  assert.equal(error({ entry_id: 'a'.repeat(65) }), 'bad_entry_id');
  assert.equal(error({ entry_id: 12345678 }), 'bad_entry_id');
  assert.equal(check({ entry_id: 'a'.repeat(64) }).ok, true);
});

test('every id in CHALLENGE_IDS is accepted and nothing else is', () => {
  const ids = plain(gs.run('CHALLENGE_IDS'));
  for (const challenge_id of ids) assert.equal(check({ challenge_id }).ok, true, challenge_id);
  for (const challenge_id of ['H00', 'H57', 'W46', 'X01', ' H02', '', 2]) {
    assert.equal(error({ challenge_id }), 'unknown_challenge', String(challenge_id));
  }
});

test('the season can be passed in, and both of its days are inside it', () => {
  const season = { opens: '2027-03-01', closes: '2027-03-02' };
  assert.equal(check({ done_on: '2027-03-02' }, { season }).ok, true);
  assert.equal(error({ done_on: '2027-03-03' }, { season }), 'outside_season');
  assert.equal(check({ done_on: '2027-03-03' }, { season, demo: true }).ok, true);
});

test('isCalendarDate takes only YYYY-MM-DD days that exist', () => {
  for (const good of ['2027-03-01', '2028-02-29', '2027-12-31']) assert.equal(ctx.isCalendarDate(good), true, good);
  for (const bad of ['2027-02-29', '2027-13-01', '2027-04-31', '2027-4-01', '2027-04-01T00:00', '', null, 20270401]) {
    assert.equal(ctx.isCalendarDate(bad), false, String(bad));
  }
});

test("a trail is one of SPEC.md's six codes in any case, or empty; anything else is refused", () => {
  assert.equal(check({ trail: 'lp' }).entry.trail, 'LP');
  assert.equal(check({ trail: ' Ht ' }).entry.trail, 'HT');
  for (const trail of ['AT', 'LP', 'HT', 'ANY', 'ALL', 'TC', '', null]) assert.equal(check({ trail }).ok, true);
  for (const trail of ['Long Path', 'SRT', 7, ['AT']]) assert.equal(error({ trail }), 'bad_trail', String(trail));
});

test('a location needs both numbers, in range; numeric strings are read as numbers', () => {
  assert.deepEqual(
    [check({ lat: 41.2, lon: -74.1 }).entry.lat, check({ lat: '41.2', lon: '-74.1' }).entry.lon],
    [41.2, -74.1],
  );
  for (const where of [
    { lat: 41.2 },
    { lon: -74.1 },
    { lat: 91, lon: 0 },
    { lat: 0, lon: 181 },
    { lat: 'abc', lon: 1 },
  ]) {
    assert.equal(error(where), 'bad_location', JSON.stringify(where));
  }
  assert.equal(error({ lat: true, lon: 1 }), 'bad_location');
});

test('hours, when sent, are a number of zero or more', () => {
  assert.equal(check({ hours: 2.5 }).entry.hours, 2.5);
  assert.equal(check({ hours: '3' }).entry.hours, 3);
  assert.equal(check({ hours: 0 }).entry.hours, 0);
  for (const hours of [-1, 'a few', true]) assert.equal(error({ hours }), 'bad_hours', String(hours));
});

test('photo_count is a whole number from 0 to 3, and 0 when not sent', () => {
  assert.equal(check({ photo_count: undefined }).entry.photo_count, 0);
  assert.equal(check({ photo_count: 3 }).entry.photo_count, 3);
  for (const photo_count of [4, -1, 1.5, 'two']) {
    assert.equal(error({ photo_count }), 'bad_photo_count', String(photo_count));
  }
});

test('a note is trimmed, and one over 1,000 characters is cut to 1,000 ending in "…"', () => {
  assert.equal(check({ note: '  Saw a bear.  ' }).entry.note, 'Saw a bear.');
  const long = check({ note: 'x'.repeat(5000) }).entry.note;
  assert.equal(long.length, 1000);
  assert.ok(long.endsWith('…'));
  assert.equal(check({ note: 42 }).entry.note, '');
});

test('a long note of emoji is cut between characters, never through the middle of one', () => {
  const note = check({ note: '🥾'.repeat(1500) }).entry.note;
  const chars = Array.from(note);
  assert.equal(chars.length, 1000);
  assert.equal(chars.at(-1), '…');
  assert.ok(chars.slice(0, -1).every((c) => c === '🥾'));
  assert.equal(note.isWellFormed(), true, 'no lone surrogate left by the cut');
});

test("kindOf reads hike or work from the id's letter", () => {
  assert.deepEqual([ctx.kindOf('H44'), ctx.kindOf('W11'), ctx.kindOf('Z01'), ctx.kindOf('')], ['hike', 'work', '', '']);
});

test('shapeEntryRow puts each field under its ENTRY_HEADERS column, text marked as text', () => {
  const headers = plain(gs.run('ENTRY_HEADERS'));
  assert.deepEqual(headers, [
    'received',
    'vid',
    'entry_id',
    'challenge_id',
    'kind',
    'trail',
    'done_on',
    'lat',
    'lon',
    'note',
    'hours',
    'photo_count',
    'source',
  ]);
  const cleaned = ctx.validateEntry(
    entry({ challenge_id: 'W31', trail: 'tc', lat: 41, lon: -74, hours: 2, note: 'Leaves in' }),
  ).entry;
  const received = new Date('2027-05-01T12:00:00Z');
  const row = ctx.shapeEntryRow(cleaned, { vid: 'VID1', received, source: 'app' });
  assert.equal(row.length, headers.length);
  const cells = Object.fromEntries(headers.map((h, i) => [h, row[i]]));
  assert.equal(cells.received, received);
  assert.deepEqual(
    { ...cells, received: 'checked above' },
    {
      received: 'checked above',
      vid: "'VID1",
      entry_id: "'3f2a9c1e-7b4d-4e8a-9c0f-1a2b3c4d5e6f",
      challenge_id: "'W31",
      kind: "'work",
      trail: "'TC",
      done_on: "'2027-05-01",
      lat: 41,
      lon: -74,
      note: "'Leaves in",
      hours: 2,
      photo_count: 0,
      source: "'app",
    },
  );
});

test("shapeEntryRow leaves a demo row's vid empty rather than writing a lone apostrophe", () => {
  const row = ctx.shapeEntryRow(ctx.validateEntry(entry()).entry, { vid: '', received: new Date(), source: 'app' });
  assert.equal(row[1], '');
});

test('tallyRows counts challenges done, once per volunteer and challenge, split into hikes and work', () => {
  const r = (vid, challenge_id, kind) => ['', vid, 'id', challenge_id, kind];
  const rows = [r('a', 'H01', 'hike'), r('a', 'H01', 'hike'), r('b', 'H01', 'hike'), r('a', 'W02', 'work')];
  assert.deepEqual(plain(ctx.tallyRows(rows)), { done: 3, hikes: 2, work: 1 });
  assert.deepEqual(plain(ctx.tallyRows([])), { done: 0, hikes: 0, work: 0 });
});
