// schedule.js: when It's a Date (W46) logs itself. The maintainer's decision (poll 2026-12-12) is that sending the
// days to a calendar is the logging: a file row on its click, Google on the last day's link, "Or copy the four
// dates" on its click. Also: the entry it logs is one Code.gs takes, the days stay on the phone, and the W46
// content is what the screens and the Sheet expect.

import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { loadCodeGs, plain, sign, VID } from '../apps-script/harness.mjs';
import { renderBlock } from '../../apps-script/gen-ids.mjs';
import { iconNames } from '../../web/js/content.js';
import { celebrationFor } from '../../web/js/labels.js';
import {
  createScheduler,
  dayKey,
  loggedDays,
  readSchedule,
  SCHEDULE_KEY,
  SCHEDULE_LABEL,
  scheduleEntry,
  seasonBlock,
} from '../../web/js/schedule.js';
import { fakeStorage, readJson, realContent } from './helpers.mjs';

const content = realContent();
const W46 = content.byId.get('W46');
const SEASON = content.season;
let n = 0;
const ids = () => `0000000${++n}-0000-4000-8000-000000000000`.slice(-36);

/** A scheduler for W46 with a fake phone: `logged` collects every entry it saves to the outbox. */
function make({ today = '2027-03-03', demo = false, storage = fakeStorage(), counted = () => true } = {}) {
  const logged = [];
  const sched = createScheduler({
    challenge: W46,
    season: SEASON,
    today,
    demo,
    storage,
    isCounted: counted,
    log: async (entry) => {
      logged.push(entry);
    },
    newId: ids,
  });
  return { sched, logged, storage };
}

describe('schedule.js: a file row (Apple Calendar, Outlook, Any other calendar)', () => {
  it('logs W46 on the click that downloads the file, dated today, with the four days in the note', async () => {
    const { sched, logged } = make();
    const result = await sched.send('file');
    assert.equal(result.why, 'logged');
    assert.equal(logged.length, 1);
    assert.deepEqual(logged[0], {
      entry_id: result.logged,
      challenge_id: 'W46',
      done_on: '2027-03-03',
      trail: null,
      note: 'My four days: Sat, Mar 27 · Sat, May 22 · Sat, Jul 10 · Sat, Sep 4',
    });
  });

  it('logs once: the same days sent again, to the same or another calendar, log nothing new', async () => {
    const { sched, logged } = make();
    await sched.send('file');
    assert.equal((await sched.send('file')).why, 'already');
    assert.equal((await sched.send('copy')).why, 'already');
    assert.equal(logged.length, 1);
    assert.equal(sched.alreadyLogged, true);
  });

  it('logs once when two taps land before the first has finished saving', async () => {
    const { sched, logged } = make();
    const [a, b] = await Promise.all([sched.send('file'), sched.send('file')]);
    assert.deepEqual([a.why, b.why], ['logged', 'already']);
    assert.equal(logged.length, 1);
  });

  it('logs a new entry when a day is changed and the days are sent again, as re-logging any challenge does', async () => {
    const { sched, logged } = make();
    await sched.send('file');
    sched.setDay(1, { date: '2027-06-05', time: '09:00' });
    assert.equal((await sched.send('file')).why, 'logged');
    assert.equal(logged.length, 2);
    assert.match(logged[1].note, /Sat, Jun 5 9:00 AM/);
  });

  it('logs again when the earlier entry is not this volunteer’s any more (logged in demo mode, or refused)', async () => {
    const storage = fakeStorage();
    await make({ storage, demo: true }).sched.send('file');
    const { sched, logged } = make({ storage, counted: () => false });
    assert.equal((await sched.send('file')).why, 'logged');
    assert.equal(logged.length, 1);
  });

  it('logs nothing while a day is blank or two days are the same', async () => {
    const { sched, logged } = make();
    sched.setDay(3, { date: '' });
    assert.equal((await sched.send('file')).why, 'not-ready');
    sched.setDay(3, { date: '2027-03-27' });
    assert.equal(sched.problem(), 'repeat');
    assert.equal((await sched.send('copy')).why, 'not-ready');
    assert.equal(logged.length, 0);
  });
});

describe('schedule.js: Google Calendar, one link per day', () => {
  it('logs on the fourth day’s link and not before', async () => {
    const { sched, logged } = make();
    for (const i of [0, 1, 2]) {
      assert.equal((await sched.send('google', i)).why, 'more-links', `link ${i + 1}`);
      assert.equal(sched.isOpened(i), true);
    }
    assert.equal(logged.length, 0);
    const last = await sched.send('google', 3);
    assert.equal(last.why, 'logged');
    assert.equal(logged.length, 1);
  });

  it('counts each day once: opening the first day’s link four times logs nothing', async () => {
    const { sched, logged } = make();
    for (let k = 0; k < 4; k++) assert.equal((await sched.send('google', 0)).why, 'more-links');
    assert.equal(logged.length, 0);
  });

  it('wants a changed day’s link opened again, since the one opened before was for the old day', async () => {
    const { sched, logged } = make();
    for (const i of [0, 1, 2]) await sched.send('google', i);
    sched.setDay(2, { time: '10:00' });
    assert.equal(sched.isOpened(2), false);
    assert.equal((await sched.send('google', 3)).why, 'more-links');
    assert.equal((await sched.send('google', 2)).why, 'logged');
    assert.equal(logged.length, 1);
  });
});

describe('schedule.js: "Or copy the four dates"', () => {
  it('logs on the click, as the fallback for any calendar', async () => {
    const { sched, logged } = make();
    assert.equal((await sched.send('copy')).why, 'logged');
    assert.equal(logged.length, 1);
  });
});

describe('schedule.js: the season (the same rule as the Log it form, format.js dateLimits)', () => {
  it('logs nothing before March 1 for a signed volunteer, and says why; the days are still kept', async () => {
    const { sched, logged, storage } = make({ today: '2027-02-20' });
    assert.equal(seasonBlock(SEASON, '2027-02-20', false), 'before');
    assert.equal((await sched.send('file')).why, 'before');
    assert.equal(logged.length, 0);
    assert.equal(readSchedule(storage, 'W46').days.length, 4);
  });

  it('logs from the season’s opening day, March 1, and counts October 1 as inside the season', async () => {
    const { sched, logged } = make({ today: '2027-03-01' });
    assert.equal((await sched.send('copy')).why, 'logged');
    assert.equal(logged[0].done_on, '2027-03-01');
    assert.equal(seasonBlock(SEASON, '2027-10-01', false), null);
  });

  it('logs nothing after October 1 for a signed volunteer', () => {
    assert.equal(seasonBlock(SEASON, '2027-10-02', false), 'closed');
  });

  it('logs before the season in demo mode, which the Sheet keeps on its Demo tab and never draws', async () => {
    const { sched, logged } = make({ today: '2026-12-12', demo: true });
    assert.equal(seasonBlock(SEASON, '2026-12-12', true), null);
    assert.equal((await sched.send('file')).why, 'logged');
    assert.equal(logged[0].done_on, '2026-12-12');
  });
});

describe('schedule.js: the days kept on the phone', () => {
  it('starts from the suggested Saturdays, and a second visit shows the days as the volunteer left them', () => {
    const storage = fakeStorage();
    const first = make({ storage }).sched;
    assert.equal(first.suggested, true);
    first.setDay(0, { date: '2027-04-10', time: '08:00' });
    const again = make({ storage }).sched;
    assert.deepEqual(again.days[0], { date: '2027-04-10', time: '08:00' });
    assert.equal(again.suggested, false);
  });

  it('keeps, for each logged entry, the days it logged, for the celebration to list', async () => {
    const { sched, storage } = make();
    for (const i of [0, 1, 2]) await sched.send('google', i);
    const { logged } = await sched.send('google', 3);
    const kept = loggedDays(storage, 'W46', logged);
    assert.equal(kept.how, 'google');
    assert.deepEqual(
      kept.days.map((d) => d.date),
      ['2027-03-27', '2027-05-22', '2027-07-10', '2027-09-04'],
    );
    assert.equal(loggedDays(storage, 'W46', 'not-an-entry'), null);
  });

  it('reads a damaged or foreign value as nothing kept, and cleans a bad time out of a kept day', () => {
    assert.deepEqual(readSchedule(fakeStorage({ [SCHEDULE_KEY('W46')]: '{not json' }), 'W46'), { days: null, opened: [], logged: [] });
    const kept = fakeStorage({ [SCHEDULE_KEY('W46')]: JSON.stringify({ days: [{ date: '2027-04-10', time: '25:00' }] }) });
    assert.deepEqual(readSchedule(kept, 'W46').days, [{ date: '2027-04-10', time: null }]);
    assert.equal(dayKey({ date: '2027-04-10', time: null }), '2027-04-10|');
  });
});

describe('schedule.js: the entry it logs, against Code.gs', () => {
  const entry = scheduleEntry({
    challenge: W46,
    days: [
      { date: '2027-03-27', time: null },
      { date: '2027-05-22', time: '09:00' },
      { date: '2027-07-10', time: null },
      { date: '2027-09-04', time: '15:00' },
    ],
    today: '2027-03-03',
    entryId: '3f2a9c1e-7b4d-4e8a-9c0f-1a2b3c4d5e6f',
  });

  it('is one validateEntry takes, with an empty trail and the note kept whole', () => {
    const { ctx } = loadCodeGs();
    const answer = plain(ctx.validateEntry({ ...entry, photo_count: 0 }));
    assert.equal(answer.ok, true);
    assert.equal(answer.entry.trail, '');
    assert.equal(answer.entry.note, 'My four days: Sat, Mar 27 · Sat, May 22 9:00 AM · Sat, Jul 10 · Sat, Sep 4 3:00 PM');
  });

  it('lands in Entries as trail work, with the four days in its note for staff to read', () => {
    const gs = loadCodeGs({ now: '2027-03-03T15:00:00Z' });
    assert.deepEqual(gs.post({ a: 'log', vid: VID, sig: sign(VID), entry: { ...entry, photo_count: 0 } }), { ok: true, duplicate: false });
    const sheet = gs.sheet('Entries');
    const row = Object.fromEntries(sheet.header().map((h, i) => [h, sheet.body()[0][i]]));
    assert.equal(row.challenge_id, 'W46');
    assert.equal(row.kind, 'work');
    assert.equal(row.done_on, '2027-03-03');
    assert.match(row.note, /^My four days: Sat, Mar 27 · /);
  });
});

describe('content: W46 It’s a Date', () => {
  it('is trail work on any Trail Conference trail, in the "own" section right after W03 The Four Seasons', () => {
    assert.equal(W46.kind, 'work');
    assert.equal(W46.trail, 'TC');
    assert.equal(W46.section, 'own');
    const own = content.challenges.filter((c) => c.section === 'own').map((c) => c.id);
    assert.equal(own[own.indexOf('W03') + 1], 'W46');
  });

  it('carries the words the maintainer picked (poll 2026-12-12), and schedule.days 4', () => {
    assert.equal(W46.name, "It's a Date");
    assert.equal(W46.line, 'Schedule four trail-work days today');
    assert.equal(W46.quip, 'The trail asked first. Say yes four times.');
    assert.deepEqual(W46.schedule, { days: 4 });
  });

  it('draws the calendar icon with the small tree, both in web/icons/', () => {
    assert.equal(W46.icon, 'calendar-dots');
    assert.equal(W46.icon2, 'tree');
    assert.ok(iconNames(content).includes('calendar-dots') && iconNames(content).includes('tree'));
  });

  it('is accepted by gen-ids.mjs, and Code.gs takes W46 as a challenge id', () => {
    assert.match(renderBlock(readJson('challenges.json')), /'W46'/);
    assert.ok(plain(loadCodeGs().run('CHALLENGE_IDS')).includes('W46'));
  });

  it('celebrates with "The trail provides. So did you.", a label content/labels.json still has', () => {
    assert.equal(celebrationFor(content.labels, SCHEDULE_LABEL), 'The trail provides. So did you.');
  });
});
