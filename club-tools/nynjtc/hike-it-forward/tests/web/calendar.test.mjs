// calendar.js: the calendar file It's a Date (W46) downloads, its Google Calendar links, and the four days step 1
// suggests. The file's rules are RFC 5545's (calendar.js quotes the sections); a file from the same builder also
// parsed with no errors in Python's icalendar 7.3.3 on 2026-12-12, which this suite does not repeat (no packages).

import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { LOG_HOURS_URL } from '../../web/config.js';
import {
  addDays,
  allSaturdays,
  checkDays,
  copyText,
  daysLine,
  EVENT_TITLE,
  escapeText,
  fold,
  fourDifferentMonths,
  googleLink,
  icsFile,
  pickWindow,
  REMINDERS,
  rowLabels,
  suggestDays,
  timeWords,
  triggerFor,
} from '../../web/js/calendar.js';

const SEASON = { opens: '2027-03-01', closes: '2027-10-01' };
const MIXED = [
  { date: '2027-03-27', time: null },
  { date: '2027-05-22', time: '09:00' },
  { date: '2027-07-10', time: null },
  { date: '2027-09-04', time: '15:00' },
];
const ALL_DAY = MIXED.map((d) => ({ ...d, time: null }));

let counter = 0;
const fixedIds = () => `id-${++counter}`;
const file = (days, opts = {}) => icsFile(days, { host: 'example.invalid', now: new Date('2027-03-03T15:00:00Z'), uid: fixedIds, ...opts });

/** The file's logical lines: folds undone (RFC 5545 §3.1: a CRLF followed by one space is removed). */
const unfolded = (text) => text.replace(/\r\n /g, '').split('\r\n').filter(Boolean);
/** The VEVENT blocks, each as its logical lines. */
function events(text) {
  const out = [];
  let cur = null;
  for (const line of unfolded(text)) {
    if (line === 'BEGIN:VEVENT') cur = [];
    else if (line === 'END:VEVENT') {
      out.push(cur);
      cur = null;
    } else if (cur) cur.push(line);
  }
  return out;
}
const prop = (lines, name) => lines.find((l) => l.startsWith(`${name}:`) || l.startsWith(`${name};`));

describe('calendar.js icsFile(): one file holding all four days', () => {
  it('holds one VEVENT per day, four for four days, inside one VCALENDAR with VERSION and PRODID', () => {
    const text = file(MIXED);
    assert.equal(events(text).length, 4);
    const lines = unfolded(text);
    assert.equal(lines[0], 'BEGIN:VCALENDAR');
    assert.equal(lines.at(-1), 'END:VCALENDAR');
    assert.ok(lines.includes('VERSION:2.0'));
    assert.ok(lines.some((l) => l.startsWith('PRODID:')));
  });

  it('ends every line with CRLF and has no bare CR or LF anywhere', () => {
    const text = file(MIXED);
    assert.ok(text.endsWith('\r\n'));
    assert.equal(text.replace(/\r\n/g, '').match(/[\r\n]/), null);
  });

  it('keeps every line to 75 octets or fewer, counting UTF-8 bytes, and folds rather than cuts', () => {
    const text = file(MIXED);
    for (const line of text.split('\r\n')) assert.ok(Buffer.byteLength(line, 'utf8') <= 75, `${Buffer.byteLength(line)}: ${line}`);
    assert.ok(text.includes('\r\n '), 'the DESCRIPTION is longer than 75 octets, so the file should hold a fold');
    // Unfolded, the description is whole again.
    assert.ok(unfolded(text).some((l) => l.endsWith(`report your hours: ${LOG_HOURS_URL}`)));
  });

  it('fold() never splits a character: a 2-byte é near the 75th octet moves whole to the next line', () => {
    const line = `DESCRIPTION:${'a'.repeat(62)}é and more words after it`;
    const [first, second] = fold(line).split('\r\n');
    assert.equal(Buffer.byteLength(first, 'utf8'), 74, 'one octet short of 75, because é needs two');
    assert.ok(second.startsWith(' é'));
    assert.equal(fold(line).replace(/\r\n /g, ''), line);
  });

  it('escapes backslash, semicolon, comma and newline in text (RFC 5545 §3.3.11)', () => {
    assert.equal(escapeText('a\\b;c,d\ne'), 'a\\\\b\\;c\\,d\\ne');
    // The real description has a comma after "Afterwards", so the file must carry it escaped.
    assert.ok(unfolded(file(ALL_DAY)).some((l) => l.includes('Afterwards\\, report your hours')));
  });

  it('writes an all-day day as VALUE=DATE with DTEND the day after (the non-inclusive end), and no VTIMEZONE', () => {
    const text = file(ALL_DAY);
    const [first] = events(text);
    assert.equal(prop(first, 'DTSTART'), 'DTSTART;VALUE=DATE:20270327');
    assert.equal(prop(first, 'DTEND'), 'DTEND;VALUE=DATE:20270328');
    assert.ok(!text.includes('BEGIN:VTIMEZONE'));
  });

  it('carries DTEND across a month end for an all-day day on the 31st (Jul 31 → Aug 1)', () => {
    const [ev] = events(file([{ date: '2027-07-31', time: null }]));
    assert.equal(prop(ev, 'DTEND'), 'DTEND;VALUE=DATE:20270801');
  });

  it('writes a timed day in America/New_York, four hours long, with the one VTIMEZONE that TZID needs', () => {
    const text = file(MIXED);
    const second = events(text)[1];
    assert.equal(prop(second, 'DTSTART'), 'DTSTART;TZID=America/New_York:20270522T090000');
    assert.equal(prop(second, 'DTEND'), 'DTEND;TZID=America/New_York:20270522T130000');
    assert.equal(text.match(/BEGIN:VTIMEZONE/g).length, 1);
    assert.ok(unfolded(text).includes('TZID:America/New_York'));
  });

  it('titles every day "Trail work day (Hike It Forward)" and puts the hours link in its description and URL', () => {
    for (const ev of events(file(MIXED))) {
      assert.equal(prop(ev, 'SUMMARY'), `SUMMARY:${escapeText(EVENT_TITLE)}`);
      assert.match(prop(ev, 'DESCRIPTION'), /volunteer\.nynjtc\.org\/log-hours$/);
      assert.equal(prop(ev, 'URL'), `URL:${LOG_HOURS_URL}`);
    }
  });

  it('gives every day a UID of its own, ending in the host, and a fresh set on every download', () => {
    const a = icsFile(MIXED, { host: 'example.invalid' });
    const b = icsFile(MIXED, { host: 'example.invalid' });
    const uids = (t) => events(t).map((ev) => prop(ev, 'UID'));
    assert.equal(new Set(uids(a)).size, 4);
    assert.ok(uids(a).every((u) => u.endsWith('@example.invalid')));
    assert.deepEqual(
      uids(a).filter((u) => uids(b).includes(u)),
      [],
    );
  });

  it('sets the two reminders on every day: 9:00 AM a week before and 6:00 PM the evening before', () => {
    for (const ev of events(file(MIXED))) {
      const lines = ev.join('\n');
      assert.equal((lines.match(/BEGIN:VALARM/g) ?? []).length, 2);
      assert.equal((lines.match(/ACTION:DISPLAY/g) ?? []).length, 2);
    }
    const [allDay, nineAm] = events(file(MIXED));
    assert.deepEqual(allDay.filter((l) => l.startsWith('TRIGGER:')), ['TRIGGER:-P6DT15H', 'TRIGGER:-PT6H']);
    assert.deepEqual(nineAm.filter((l) => l.startsWith('TRIGGER:')), ['TRIGGER:-P7D', 'TRIGGER:-PT15H']);
  });

  it('triggerFor() counts back from the start: a 3:00 PM start is -P7DT6H and -PT21H', () => {
    assert.equal(triggerFor('15:00', REMINDERS[0]), '-P7DT6H');
    assert.equal(triggerFor('15:00', REMINDERS[1]), '-PT21H');
    assert.equal(triggerFor('18:00', { daysBefore: 0, at: '18:00' }), 'PT0M');
  });
});

describe('calendar.js googleLink(): one Google Calendar link per day', () => {
  const link = (d, i = 1) => new URL(googleLink(d, i, 4));

  it('opens render?action=TEMPLATE with the title, the hours link in the details, and no "+" for a space', () => {
    const raw = googleLink(MIXED[0], 1, 4);
    assert.ok(raw.startsWith('https://calendar.google.com/calendar/render?action=TEMPLATE&'));
    assert.ok(!raw.includes('+'), 'encodeURIComponent writes a space as %20');
    const u = link(MIXED[0]);
    assert.equal(u.searchParams.get('text'), EVENT_TITLE);
    assert.equal(u.searchParams.get('details'), `Day 1 of the 4 you picked for Hike It Forward. Afterwards, report your hours: ${LOG_HOURS_URL}`);
  });

  it('gives an all-day day dates=YYYYMMDD/next day, with no time zone', () => {
    const u = link(MIXED[0]);
    assert.equal(u.searchParams.get('dates'), '20270327/20270328');
    assert.equal(u.searchParams.get('ctz'), null);
  });

  it('gives a timed day its four hours as local time, with ctz=America/New_York', () => {
    const u = link(MIXED[1], 2);
    assert.equal(u.searchParams.get('dates'), '20270522T090000/20270522T130000');
    assert.equal(u.searchParams.get('ctz'), 'America/New_York');
    assert.match(u.searchParams.get('details'), /^Day 2 of the 4/);
  });
});

describe('calendar.js suggestDays(): four Saturdays over what is left of the 2027 season', () => {
  it('from Wednesday March 3 suggests Mar 27, May 22, Jul 10 and Sep 4, all day, in four different months', () => {
    const days = suggestDays('2027-03-03', SEASON);
    assert.deepEqual(
      days.map((d) => d.date),
      ['2027-03-27', '2027-05-22', '2027-07-10', '2027-09-04'],
    );
    assert.ok(days.every((d) => d.time === null));
    assert.ok(allSaturdays(days));
    assert.equal(fourDifferentMonths(days), true);
  });

  it('before the season starts from its opening day, so January suggests the same four as March 3', () => {
    assert.deepEqual(suggestDays('2027-01-10', SEASON), suggestDays('2027-03-03', SEASON));
    assert.ok(suggestDays('2026-12-12', SEASON).every((d) => d.date >= SEASON.opens));
  });

  it('from August 20 the Saturdays left span two months, so the four are not in four different months', () => {
    const days = suggestDays('2027-08-20', SEASON);
    assert.deepEqual(
      days.map((d) => d.date),
      ['2027-08-21', '2027-09-04', '2027-09-11', '2027-09-25'],
    );
    assert.equal(fourDifferentMonths(days), false);
  });

  it('late in the season uses any day left, and returns fewer than four once fewer are left (Sep 28 to Oct 1)', () => {
    assert.deepEqual(
      suggestDays('2027-09-28', SEASON).map((d) => d.date),
      ['2027-09-29', '2027-09-30', '2027-10-01'],
    );
    assert.deepEqual(
      suggestDays('2027-09-29', SEASON).map((d) => d.date),
      ['2027-09-30', '2027-10-01'],
    );
    assert.deepEqual(
      suggestDays('2027-09-30', SEASON).map((d) => d.date),
      ['2027-10-01'],
    );
    assert.deepEqual(suggestDays('2027-10-01', SEASON), []);
  });

  it('on every day from Jan 1 to Oct 1, 2027 suggests only days from tomorrow (or March 1) to October 1, none twice', () => {
    for (let today = '2027-01-01'; today <= '2027-10-01'; today = addDays(today, 1)) {
      const dates = suggestDays(today, SEASON).map((d) => d.date);
      const from = addDays(today, 1) < SEASON.opens ? SEASON.opens : addDays(today, 1);
      assert.equal(new Set(dates).size, dates.length, `${today} repeats a day`);
      assert.ok(
        dates.every((d) => d >= from && d <= SEASON.closes),
        `${today} suggests ${dates.join(' ')}`,
      );
      assert.deepEqual([...dates].sort(), dates, `${today} out of order`);
    }
  });

  it('lands in four different months on every day through June 18 and on none from June 19 (the Time Well Spent line)', () => {
    let lastFour = null;
    let firstNot = null;
    for (let today = '2027-01-01'; today <= '2027-10-01'; today = addDays(today, 1)) {
      if (fourDifferentMonths(suggestDays(today, SEASON))) lastFour = today;
      else firstNot ??= today;
    }
    assert.equal(lastFour, '2027-06-18');
    assert.equal(firstNot, '2027-06-19');
  });
});

describe('calendar.js step 1 rows and checks', () => {
  it('names the rows by stretch of the season while every day falls in a different one', () => {
    assert.deepEqual(rowLabels(suggestDays('2027-03-03', SEASON)), ['Early spring', 'Late spring', 'Summer', 'Late summer']);
  });

  it('names them Day 1 to Day 4 once two would share a stretch, or a day is blank', () => {
    assert.deepEqual(rowLabels(suggestDays('2027-08-20', SEASON)), ['Day 1', 'Day 2', 'Day 3', 'Day 4']);
    const blank = [...MIXED.slice(0, 3), { date: '', time: null }];
    assert.deepEqual(rowLabels(blank), ['Day 1', 'Day 2', 'Day 3', 'Day 4']);
  });

  it('pickWindow() offers today (or March 1) to October 1, and counts the days left', () => {
    assert.deepEqual(pickWindow('2027-03-03', SEASON), { min: '2027-03-03', max: '2027-10-01', left: 213 });
    assert.deepEqual(pickWindow('2027-01-10', SEASON), { min: '2027-03-01', max: '2027-10-01', left: 215 });
    assert.equal(pickWindow('2027-09-29', SEASON).left, 3);
    assert.equal(pickWindow('2027-10-02', SEASON).left, 0);
  });

  it('checkDays() wants four picked, different days inside the window', () => {
    const range = pickWindow('2027-03-03', SEASON);
    assert.equal(checkDays(MIXED, range), null);
    assert.equal(checkDays([...MIXED.slice(0, 3), { date: '', time: null }], range), 'blank');
    assert.equal(checkDays([...MIXED.slice(0, 3), { date: '2027-03-27', time: '09:00' }], range), 'repeat');
    assert.equal(checkDays([...MIXED.slice(0, 3), { date: '2027-10-02', time: null }], range), 'outside');
    assert.equal(checkDays([{ date: '2027-03-02', time: null }, ...MIXED.slice(1)], range), 'outside');
  });
});

describe('calendar.js words', () => {
  it('timeWords() says "All day" or a 12-hour time', () => {
    assert.equal(timeWords(null), 'All day');
    assert.equal(timeWords('09:00'), '9:00 AM');
    assert.equal(timeWords('12:00'), '12:00 PM');
    assert.equal(timeWords('15:00'), '3:00 PM');
  });

  it('daysLine() lists the days for the entry note: "Sat, Mar 27 · Sat, May 22 9:00 AM · …"', () => {
    assert.equal(daysLine(MIXED), 'Sat, Mar 27 · Sat, May 22 9:00 AM · Sat, Jul 10 · Sat, Sep 4 3:00 PM');
  });

  it('copyText() gives a title, one line per day with its year and hours, and the hours link', () => {
    assert.equal(
      copyText(MIXED),
      [
        'Trail work days (Hike It Forward)',
        'Sat, Mar 27, 2027, all day',
        'Sat, May 22, 2027, 9:00 AM to 1:00 PM',
        'Sat, Jul 10, 2027, all day',
        'Sat, Sep 4, 2027, 3:00 PM to 7:00 PM',
        `Afterwards, report your hours: ${LOG_HOURS_URL}`,
      ].join('\n'),
    );
  });
});
