// What It's a Date (W46) puts on a volunteer's calendar, and the four days it suggests (SPEC.md, "It's a Date").
// Pure: no DOM, no storage, no clock unless one is passed in, so tests/web/calendar.test.mjs runs it in Node.
//
// One calendar file (.ics, RFC 5545) holds all four days. Apple Calendar, Outlook and "Any other calendar" all get
// that file. A Google Calendar link holds one day, so Google gets four links, one per day:
//   - Read 2026-12-12 in the community reference github.com/InteractionDesignFoundation/add-event-to-calendar-docs
//     (services/google.md): a link takes one title, one start and one end, and nothing there describes a way to put
//     more than one event in a link. Its `recur` parameter makes a regular repeat, not four chosen days.
//   - Google Calendar Help ("Import events to Google Calendar", read 2026-12-12) imports a file "on a computer",
//     which is why Google gets links on a phone rather than the file.
// Outlook gets the file, not a link. Measured 2026-12-12, signed out, in headless Chromium posing as a computer, an
// iPhone and an Android phone: outlook.live.com's add-event link ended on a Microsoft marketing page and
// outlook.office.com's on a sign-in page; a 2020 report says saving such an event fails on iOS and Android
// (techcommunity.microsoft.com, discussion 2013844, read 2026-12-12).

import { LOG_HOURS_URL } from '../config.js';
import { formatDay } from './format.js';

export const EVENT_TITLE = 'Trail work day (Hike It Forward)';
export const ICS_FILE_NAME = 'hike-it-forward-trail-days.ics';
export const TIME_ZONE = 'America/New_York';

// A day with a start time goes in as this many hours. Picked when the screens were drawn (2026-12-12),
// @unvalidated: nobody has asked maintainers how long a visit to their section runs. The volunteer can stretch it in
// their own calendar, and step 1 says so.
export const TIMED_HOURS = 4;
// The start times step 1 offers, 7 AM to 3 PM, so a four-hour day ends by 7 PM. Picked, like TIMED_HOURS.
export const TIME_CHOICES = ['07:00', '08:00', '09:00', '10:00', '11:00', '12:00', '13:00', '14:00', '15:00'];

const pad = (n) => String(n).padStart(2, '0');
const compact = (iso) => iso.replaceAll('-', ''); // '2027-03-27' → '20270327'
const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

/** 'YYYY-MM-DD' `n` days after `iso`, counted on the calendar (UTC arithmetic, so no time zone can shift it). */
export function addDays(iso, n) {
  const [y, m, d] = iso.split('-').map(Number);
  const t = new Date(Date.UTC(y, m - 1, d + n));
  return `${t.getUTCFullYear()}-${pad(t.getUTCMonth() + 1)}-${pad(t.getUTCDate())}`;
}

const weekday = (iso) => new Date(`${iso}T12:00:00Z`).getUTCDay(); // 0 Sunday … 6 Saturday

/** 'HH:MM' TIMED_HOURS after `time`. TIME_CHOICES end at 15:00, so this never passes midnight. */
export function endTime(time) {
  const [h, m] = time.split(':').map(Number);
  return `${pad(h + TIMED_HOURS)}:${pad(m)}`;
}

/** "9:00 AM" from "09:00"; "All day" for a day with no time. */
export function timeWords(time) {
  if (!time) return 'All day';
  const [h, m] = time.split(':').map(Number);
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return `${h12}:${pad(m)} ${h < 12 ? 'AM' : 'PM'}`;
}

/** One day as a short line: "Sat, Mar 27" or "Sat, May 22 9:00 AM". */
export function dayWords(day) {
  return `${formatDay(day.date, { year: false })}${day.time ? ` ${timeWords(day.time)}` : ''}`;
}

/** The days in one line, for the entry's note and the screens: "Sat, Mar 27 · Sat, May 22 9:00 AM · …". */
export function daysLine(days) {
  return days.map(dayWords).join(' · ');
}

/** What each calendar entry says under its title: which day of how many, and where to report the hours. */
export function eventNotes(i, n) {
  return `Day ${i} of the ${n} you picked for Hike It Forward. Afterwards, report your hours: ${LOG_HOURS_URL}`;
}

/**
 * What "Or copy the four dates" puts on the clipboard: a title line, one line per day with its year and hours,
 * and the hours link, so it reads on its own when pasted into a calendar or a note.
 */
export function copyText(days) {
  const lines = days.map((d) => {
    const when = d.time ? `${timeWords(d.time)} to ${timeWords(endTime(d.time))}` : 'all day';
    return `${formatDay(d.date)}, ${when}`;
  });
  return [`Trail work days (Hike It Forward)`, ...lines, `Afterwards, report your hours: ${LOG_HOURS_URL}`].join('\n');
}

/**
 * One day's Google Calendar link, in the `render?action=TEMPLATE` form the community reference above documents.
 * Every value goes through encodeURIComponent, so a space is %20 rather than URLSearchParams' "+", which every
 * decoder reads the same way (reasoned). An all-day day is `dates=YYYYMMDD/YYYYMMDD` with the end the day after,
 * the same non-inclusive end as the file's DTEND. A timed day is local wall-clock time with `ctz` naming the zone,
 * so a phone set to another zone still puts it at the hour the volunteer picked in New York or New Jersey.
 */
export function googleLink(day, i, n) {
  const timed = Boolean(day.time);
  const dates = timed
    ? `${compact(day.date)}T${day.time.replace(':', '')}00/${compact(day.date)}T${endTime(day.time).replace(':', '')}00`
    : `${compact(day.date)}/${compact(addDays(day.date, 1))}`;
  const params = [
    ['action', 'TEMPLATE'],
    ['text', EVENT_TITLE],
    ['dates', dates],
    ['details', eventNotes(i, n)],
    ...(timed ? [['ctz', TIME_ZONE]] : []),
  ];
  return `https://calendar.google.com/calendar/render?${params.map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&')}`;
}

// ---------------------------------------------------------------------------------------------------------------
// The calendar file (RFC 5545, September 2009; the sections quoted below were read 2026-12-12)

/** TEXT escaping, RFC 5545 §3.3.11: backslash, semicolon and comma get a backslash; a newline is written \n. */
export function escapeText(s) {
  return String(s).replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\r?\n/g, '\\n');
}

const utf8 = new TextEncoder();

/**
 * Folding, RFC 5545 §3.1: "Lines of text SHOULD NOT be longer than 75 octets, excluding the line break." A long
 * line is cut into pieces of at most 75 octets, each piece after the first starting with one space (which counts
 * toward its 75). Counted in UTF-8 octets, and never inside a character, so a name with an accent cannot be split
 * into a broken byte.
 */
export function fold(line) {
  const out = [];
  let cur = '';
  let octets = 0;
  for (const ch of line) {
    const size = utf8.encode(ch).length;
    if (octets + size > 75) {
      out.push(cur);
      cur = ' ';
      octets = 1;
    }
    cur += ch;
    octets += size;
  }
  out.push(cur);
  return out.join('\r\n');
}

// America/New_York, with the United States' rules since 2007 (second Sunday in March, first Sunday in November).
// RFC 5545 §3.2.19: "An individual "VTIMEZONE" calendar component MUST be specified for each unique "TZID"
// parameter value specified in the iCalendar object." Only a file with a timed day carries it.
const VTIMEZONE = [
  'BEGIN:VTIMEZONE',
  `TZID:${TIME_ZONE}`,
  'BEGIN:DAYLIGHT',
  'TZOFFSETFROM:-0500',
  'TZOFFSETTO:-0400',
  'TZNAME:EDT',
  'DTSTART:20070311T020000',
  'RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU',
  'END:DAYLIGHT',
  'BEGIN:STANDARD',
  'TZOFFSETFROM:-0400',
  'TZOFFSETTO:-0500',
  'TZNAME:EST',
  'DTSTART:20071104T020000',
  'RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU',
  'END:STANDARD',
  'END:VTIMEZONE',
];

/**
 * The two reminders every day in the file carries: 9:00 AM a week before, and 6:00 PM the evening before, in the
 * day's own local time. Our pick (2026-12-12), @unvalidated twice over: nobody has asked volunteers which
 * reminders they want, and which calendar apps keep a reminder that arrives in a file has not been tried (Outlook
 * is reported to set "no reminder" on a file without one; a search snippet from Microsoft Q&A, not opened). A
 * Google link carries no reminder at all, and step 2 says so.
 */
export const REMINDERS = [
  { daysBefore: 7, at: '09:00', words: 'One week to your trail work day' },
  { daysBefore: 1, at: '18:00', words: 'Trail work tomorrow' },
];

/**
 * A reminder's TRIGGER, which RFC 5545 §3.8.6.3 counts back from the start of the event, so the same rule needs a
 * different offset for each start: an all-day day starts at 00:00 and gets -P6DT15H and -PT6H; a 9:00 AM start
 * gets -P7D and -PT15H. Days in a duration are calendar days, hours are exact (§3.3.6), so a reminder whose hours
 * span 2:00 AM on 2027-03-14, when the clocks go forward, rings an hour early. Worked through every day and start
 * time of the 2027 season (2026-12-12, by computing §3.3.6, not in any calendar app): a timed day on Sunday March
 * 14 gets its evening-before reminder at 5:00 PM; a 7:00 or 8:00 AM day gets its week-before one at 8:00 AM, on
 * Saturday March 20 if an app takes off the days before the hours, on Sunday March 14 if after (the RFC does not
 * say which order). An all-day day's hours run from 9:00 AM or 6:00 PM to midnight and never span 2:00 AM, so its
 * reminders do not move; the clocks go back on November 7, after the season. Left as is: two days, an hour early,
 * never late.
 */
export function triggerFor(startHHMM, { daysBefore, at }) {
  const mins = (t) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
  let m = mins(startHHMM) + daysBefore * 1440 - mins(at);
  const d = Math.floor(m / 1440);
  m -= d * 1440;
  const hh = Math.floor(m / 60);
  m -= hh * 60;
  const t = (hh ? `${hh}H` : '') + (m ? `${m}M` : '');
  if (!d && !t) return 'PT0M';
  return `-P${d ? `${d}D` : ''}${t ? `T${t}` : ''}`;
}

const freshUid = () =>
  globalThis.crypto?.randomUUID ? globalThis.crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;

/** DTSTAMP's UTC form: 20270303T150000Z. */
const stampOf = (now) => now.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');

/**
 * The file for Apple Calendar, Outlook and "Any other calendar": every day its own VEVENT, all in one VCALENDAR,
 * CRLF line ends, folded at 75 octets.
 *
 *   An all-day day is `DTSTART;VALUE=DATE` with DTEND the next day: RFC 5545 §3.6.1's own example sets DTEND a day
 *   past the last day "since the "DTEND" property specifies the non-inclusive end of the event".
 *   A timed day is TIMED_HOURS long, in America/New_York with its VTIMEZONE, rather than a "floating" time, so a
 *   phone visiting another zone still shows 9:00 AM as New York's 9:00 AM (the trails are all in New York and New
 *   Jersey).
 *   Every download gets fresh UIDs. RFC 5545 §3.8.4.7: "The "UID" itself MUST be a globally unique identifier." A
 *   2025 report says iPhone Safari's "Add All" does nothing for a file that updates events already added
 *   (developer.apple.com/forums/thread/772082, read 2026-12-12; one post, no replies), so reusing ids to move a
 *   changed day would most likely move nothing. Fresh ids mean changing a day and adding the file again leaves the
 *   first four in place to delete by hand: accepted until a real iPhone shows updates work (@unvalidated).
 *   No TRANSP: the default, OPAQUE, shows the day as busy, which a commitment should. No LOCATION: the app does not
 *   know where anyone's section is.
 *
 * `host` ends each UID; it defaults to the page's own host name. `now` is DTSTAMP, the moment of the download.
 */
export function icsFile(days, { now = new Date(), host = globalThis.location?.hostname || 'hikeitforward.invalid', uid = freshUid } = {}) {
  const n = days.length;
  const stamp = stampOf(now);
  const timed = days.some((d) => d.time);
  const lines = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//Hike It Forward//Trail work days//EN',
    'CALSCALE:GREGORIAN',
    'METHOD:PUBLISH',
    ...(timed ? VTIMEZONE : []),
  ];
  days.forEach((day, k) => {
    const i = k + 1;
    lines.push('BEGIN:VEVENT', `UID:${uid(i)}@${host}`, `DTSTAMP:${stamp}`);
    if (day.time) {
      lines.push(
        `DTSTART;TZID=${TIME_ZONE}:${compact(day.date)}T${day.time.replace(':', '')}00`,
        `DTEND;TZID=${TIME_ZONE}:${compact(day.date)}T${endTime(day.time).replace(':', '')}00`,
      );
    } else {
      lines.push(`DTSTART;VALUE=DATE:${compact(day.date)}`, `DTEND;VALUE=DATE:${compact(addDays(day.date, 1))}`);
    }
    lines.push(`SUMMARY:${escapeText(EVENT_TITLE)}`, `DESCRIPTION:${escapeText(eventNotes(i, n))}`, `URL:${LOG_HOURS_URL}`);
    for (const r of REMINDERS) {
      lines.push(
        'BEGIN:VALARM',
        'ACTION:DISPLAY',
        `DESCRIPTION:${escapeText(r.words)}`,
        `TRIGGER:${triggerFor(day.time ?? '00:00', r)}`,
        'END:VALARM',
      );
    }
    lines.push('END:VEVENT');
  });
  lines.push('END:VCALENDAR');
  return `${lines.map(fold).join('\r\n')}\r\n`;
}

// ---------------------------------------------------------------------------------------------------------------
// The four days

/**
 * True when the days fall in at least four different months: what W19 Time Well Spent asks for ("Report hours in
 * four different months"), so the celebration mentions it only then.
 */
export function fourDifferentMonths(days) {
  return new Set(days.filter((d) => ISO_DAY.test(d.date ?? '')).map((d) => d.date.slice(0, 7))).size >= 4;
}

/**
 * The days step 1 suggests (variant B, the maintainer's pick by poll 2026-12-12): Saturdays from tomorrow, or from
 * the season's opening day if that is later, to its closing day, with `n` of them spread evenly and never the same
 * one twice. With fewer than `n` Saturdays left, any day in that span is used instead; with fewer than `n` days
 * left, fewer come back and the rest of the rows start blank.
 *
 * Saturdays, the even spread and ending on the closing day are our picks (2026-12-12), @unvalidated: nobody has
 * counted which day of the week maintainers go out. Early in the season the four land in four different months
 * (from 2027-03-03: Mar 27, May 22, Jul 10, Sep 4); tests/web/calendar.test.mjs runs every day of 2027's season and
 * finds that true through June 18 and false from June 19, which is why the Time Well Spent line checks
 * fourDifferentMonths() instead of assuming it.
 */
export function suggestDays(todayIso, season, n = 4) {
  const tomorrow = addDays(todayIso, 1);
  const start = tomorrow < season.opens ? season.opens : tomorrow;
  const span = [];
  for (let d = start; d <= season.closes; d = addDays(d, 1)) span.push(d);
  const saturdays = span.filter((d) => weekday(d) === 6);
  const pool = saturdays.length >= n ? saturdays : span;
  const picks = pool.length <= n ? [...pool] : Array.from({ length: n }, (_, i) => pool[Math.floor(((i + 0.5) * pool.length) / n)]);
  return picks.map((date) => ({ date, time: null }));
}

/** True when every day is a Saturday: step 1 then says "Four Saturdays". */
export function allSaturdays(days) {
  return days.length > 0 && days.every((d) => ISO_DAY.test(d.date ?? '') && weekday(d.date) === 6);
}

/** A row's name from its own month: Early spring (to April), Late spring (May), Summer (June to August), Late summer. */
export function stretchOf(iso) {
  const m = Number(iso.slice(5, 7));
  if (m <= 4) return 'Early spring';
  if (m === 5) return 'Late spring';
  if (m <= 8) return 'Summer';
  return 'Late summer';
}

/**
 * Step 1's row names: the four stretches of the season while every day is picked and each falls in a different
 * stretch, otherwise "Day 1" to "Day 4", so two rows are never both called "Summer".
 */
export function rowLabels(days) {
  const fallback = days.map((_, i) => `Day ${i + 1}`);
  if (!days.every((d) => ISO_DAY.test(d.date ?? ''))) return fallback;
  const names = days.map((d) => stretchOf(d.date));
  return new Set(names).size === names.length ? names : fallback;
}

/**
 * The window step 1's date boxes offer: from today, or the season's opening day if that is later, to its closing
 * day. `left` is how many days that is (0 once the season is over).
 */
export function pickWindow(todayIso, season) {
  const min = todayIso < season.opens ? season.opens : todayIso;
  const max = season.closes;
  let left = 0;
  for (let d = min; d <= max; d = addDays(d, 1)) left += 1;
  return { min, max, left };
}

/**
 * Why the days cannot go to a calendar yet, or null when they can: 'blank' (a day not picked), 'repeat' (the same
 * day twice), 'outside' (a day before `min` or after `max`, typed in by hand or kept from an earlier visit).
 */
export function checkDays(days, { min, max }) {
  if (!days.every((d) => ISO_DAY.test(d.date ?? ''))) return 'blank';
  if (new Set(days.map((d) => d.date)).size !== days.length) return 'repeat';
  if (days.some((d) => d.date < min || d.date > max)) return 'outside';
  return null;
}
