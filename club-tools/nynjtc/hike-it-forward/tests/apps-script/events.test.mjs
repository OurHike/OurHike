// Crew Call: countsForHint's keyword hints, mapApexEvent, syncEvents writing the Events tab from the events site,
// and GET a=events reading it back. Every event record here is invented: the one measured answer from the events
// site (2026-12-11) held no events, so the real field names are unknown (EVENT_FIELDS in Code.gs, @unvalidated).

import assert from 'node:assert/strict';
import { test } from 'node:test';

import { loadCodeGs, plain } from './harness.mjs';

const { ctx } = loadCodeGs();

test("countsForHint gives SPEC.md's keyword pairs, sorted, for invented titles", () => {
  const cases = [
    ['Lean-To Crew: West Mountain Shelter', ['W02', 'W11']],
    ['Leanto maintenance', ['W11']],
    ['Invasives Strike Force: Sterling Forest survey', ['W09']],
    ['Trail U: Chainsaw Safety Workshop', ['W01']],
    ['Trail University – Intro to Trail Maintenance', ['W01']],
    ['National Trails Day Workday at Bear Mountain', ['W02', 'W23']],
    ['Long Path South Trail Crew', ['W02']],
    ['West Hudson work day', ['W02']],
    ['Annual Meeting and Volunteer Picnic', []],
    ['Trail Use Survey at Harriman', []],
    ['', []],
  ];
  for (const [title, want] of cases) assert.deepEqual(plain(ctx.countsForHint(title)), want, title);
  assert.deepEqual(plain(ctx.countsForHint(undefined)), []);
});

test('mapApexEvent reads an invented Salesforce-shaped record into the a=events shape', () => {
  const ev = plain(
    ctx.mapApexEvent({
      Id: 'a0X5e00000AbCdE',
      Name: 'Invasives Strike Force Workday',
      StartDateTime: '2027-05-15T13:00:00.000Z',
      EndDateTime: '2027-05-15T19:00:00.000Z',
      Region__c: 'Hudson Highlands',
      Category__c: 'Trail Work',
      Registration_URL__c: 'https://events.nynjtc.org/s/event/a0X5e00000AbCdE',
    }),
  );
  assert.deepEqual(ev, {
    id: 'a0X5e00000AbCdE',
    title: 'Invasives Strike Force Workday',
    start: '2027-05-15T13:00:00.000Z',
    end: '2027-05-15T19:00:00.000Z',
    region: 'Hudson Highlands',
    category: 'Trail Work',
    url: 'https://events.nynjtc.org/s/event/a0X5e00000AbCdE',
    counts_for: ['W02', 'W09'],
  });
});

test('mapApexEvent leaves missing fields blank, turns epoch milliseconds into ISO, and links only http(s)', () => {
  const ev = plain(
    ctx.mapApexEvent({ name: 'Crew day', startDate: Date.UTC(2027, 5, 5, 13), url: 'javascript:alert(1)' }),
  );
  assert.equal(ev.title, 'Crew day');
  assert.equal(ev.start, '2027-06-05T13:00:00.000Z');
  assert.equal(ev.end, '');
  assert.equal(ev.region, '');
  assert.equal(ev.url, 'https://events.nynjtc.org/');
  assert.deepEqual(plain(ctx.mapApexEvent(null)).title, '');
});

const EVENTS = [
  { Id: 'e1', Name: 'Lean-To Crew workday', StartDateTime: '2027-05-08T13:00:00Z', Region__c: 'Harriman' },
  { Id: 'e2', Name: '=HYPERLINK("https://example.invalid","Trail U workshop")', StartDateTime: '2027-05-20T13:00:00Z' },
];

function synced(events = EVENTS, options = {}) {
  const gs = loadCodeGs({ fetch: { code: 200, body: JSON.stringify({ returnValue: events }) }, ...options });
  return { gs, count: gs.ctx.syncEvents() };
}

test("syncEvents fetches SPEC.md's events request and writes one Events row per event, raw JSON last", () => {
  const { gs, count } = synced();
  assert.equal(count, 2);
  assert.equal(
    gs.fetches[0].url,
    'https://events.nynjtc.org/webruntime/api/apex/execute?cacheable=true&classname=EventRegistrationController' +
      '&isContinuation=false&method=getPublishedFutureEvents&namespace=&params=%7B%7D&language=en-US&asGuest=true' +
      '&htmlEncode=false',
  );
  const sheet = gs.sheet('Events');
  assert.deepEqual(sheet.header(), ['id', 'title', 'start', 'end', 'region', 'category', 'url', 'counts_for', 'raw']);
  const rows = sheet.body();
  assert.equal(rows.length, 2);
  assert.deepEqual(rows[0].slice(0, 8), [
    'e1',
    'Lean-To Crew workday',
    '2027-05-08T13:00:00Z',
    '',
    'Harriman',
    '',
    'https://events.nynjtc.org/',
    'W02 W11',
  ]);
  assert.deepEqual(JSON.parse(rows[0][8]), EVENTS[0]);
  assert.equal(typeof rows[1][1], 'string', 'a title that looks like a formula is kept as words');
  assert.equal(gs.props.EVENTS_SYNCED_AT, '2027-05-01T16:00:00.000Z');
  assert.ok(gs.book.log.filter((l) => l.op === 'setValues').every((l) => l.locked));
});

test('a later sync with fewer events leaves none of the earlier rows behind', () => {
  const { gs } = synced();
  gs.ctx.UrlFetchApp.fetch = () => ({
    getResponseCode: () => 200,
    getContentText: () => JSON.stringify({ returnValue: [EVENTS[0]] }),
  });
  assert.equal(gs.ctx.syncEvents(), 1);
  assert.deepEqual(
    gs
      .sheet('Events')
      .body()
      .map((r) => r[0]),
    ['e1'],
  );
  assert.equal(gs.get({ a: 'events' }).events.length, 1);
});

test('syncEvents throws and leaves the Events tab as it was on an HTTP error, non-JSON or no event list', () => {
  for (const [answer, message] of [
    [{ code: 503, body: 'Service Unavailable' }, /HTTP 503/],
    [{ code: 200, body: '<html>maintenance</html>' }, /did not answer JSON/],
    [{ code: 200, body: JSON.stringify({ returnValue: { events: [] } }) }, /no event list/],
    [{ code: 200, body: 'null' }, /no event list/],
  ]) {
    const { gs } = synced();
    gs.ctx.UrlFetchApp.fetch = () => ({ getResponseCode: () => answer.code, getContentText: () => answer.body });
    assert.throws(() => gs.ctx.syncEvents(), message);
    assert.equal(gs.sheet('Events').body().length, 2);
    assert.equal(gs.props.EVENTS_SYNCED_AT, '2027-05-01T16:00:00.000Z');
  }
});

test('syncEvents throws when the lock stays busy, and leaves the tab and synced_at as they were', () => {
  const { gs } = synced();
  gs.setNow('2027-05-02T16:00:00Z');
  gs.lock.busy = true;
  assert.throws(() => gs.ctx.syncEvents(), /held the lock/);
  assert.equal(gs.sheet('Events').body().length, 2);
  assert.equal(gs.props.EVENTS_SYNCED_AT, '2027-05-01T16:00:00.000Z');
});

test("an event's raw JSON longer than a cell holds is cut to fit Sheets' 50,000 characters", () => {
  const { gs } = synced([{ Id: 'big', Name: 'Crew day', StartDateTime: '2027-05-08T13:00:00Z', x: 'y'.repeat(60000) }]);
  const raw = gs.sheet('Events').body()[0][8];
  assert.equal(raw.length, 49999);
  assert.ok(raw.startsWith('{"Id":"big"'));
});

test('an empty event list is a real answer: the tab is emptied, and a=events says so honestly', () => {
  const { gs } = synced();
  gs.ctx.UrlFetchApp.fetch = () => ({ getResponseCode: () => 200, getContentText: () => '{"returnValue":[]}' });
  assert.equal(gs.ctx.syncEvents(), 0);
  assert.deepEqual(gs.get({ a: 'events' }), { ok: true, synced_at: '2027-05-01T16:00:00.000Z', events: [] });
});

test('a=events returns the synced events in the shape SPEC.md gives', () => {
  const { gs } = synced();
  const answer = gs.get({ a: 'events' });
  assert.equal(answer.ok, true);
  assert.equal(answer.synced_at, '2027-05-01T16:00:00.000Z');
  assert.deepEqual(answer.events[0], {
    id: 'e1',
    title: 'Lean-To Crew workday',
    start: '2027-05-08T13:00:00Z',
    end: '',
    region: 'Harriman',
    category: '',
    url: 'https://events.nynjtc.org/',
    counts_for: ['W02', 'W11'],
  });
});

test('a=events hides ended events, keeps one that started today, and leaves out any without a title or a date', () => {
  const { gs } = synced([
    { Id: 'past', Name: 'Spring crew', StartDateTime: '2027-04-20T13:00:00Z' },
    { Id: 'ended', Name: 'Two-day crew', StartDateTime: '2027-04-29T13:00:00Z', EndDateTime: '2027-04-30T15:00:00Z' },
    { Id: 'today', Name: 'Morning crew', StartDate: '2027-05-01' },
    {
      Id: 'running',
      Name: 'Week-long crew',
      StartDateTime: '2027-04-26T13:00:00Z',
      EndDateTime: '2027-05-02T20:00:00Z',
    },
    { Id: 'untitled', StartDateTime: '2027-06-01T13:00:00Z' },
    { Id: 'undated', Name: 'Some day' },
  ]);
  gs.setNow('2027-05-01T20:00:00Z');
  assert.deepEqual(
    gs.get({ a: 'events' }).events.map((e) => e.id),
    ['today', 'running'],
  );
});

test('a=events before any sync answers an empty list with synced_at null', () => {
  assert.deepEqual(loadCodeGs().get({ a: 'events' }), { ok: true, synced_at: null, events: [] });
});

test('a url the organiser retyped into the tab is checked again before it reaches the app', () => {
  const { gs } = synced();
  gs.sheet('Events').put(1, 6, "'javascript:alert(1)");
  assert.equal(gs.get({ a: 'events' }).events[0].url, 'https://events.nynjtc.org/');
});
