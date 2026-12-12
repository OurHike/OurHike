// It's a Date (W46): the four days kept on the phone, and the challenge logged the moment they go to a calendar
// (SPEC.md, "It's a Date"). Pure apart from the storage and the log function passed in, so
// tests/web/schedule.test.mjs drives it in Node; ui/schedule.js draws the two steps over it.
//
// When it counts is the maintainer's decision, by poll 2026-12-12, in their words: "When they click the calendar
// button for google/apple". So this challenge has no tick and no Log it form; sending the days is the logging:
//   A file row (Apple Calendar, Outlook, Any other calendar) logs on the click that downloads the file. The app
//   cannot see whether the file was then opened; the honour system takes the click as the volunteer's word, as it
//   takes every other entry.
//   Google logs when the last of the days' own links is opened, not the first. A Google link holds one day
//   (calendar.js), so counting on the first would end the challenge, and leave for the celebration, with three
//   days still to add (reasoned).
//   "Or copy the four dates" logs too. It is the fallback for a calendar none of the rows covers and for a phone
//   where none of them works; leaving it out would leave exactly those volunteers no way to finish (reasoned).
//
// Logging twice follows the rest of the app: a challenge counts once however many entries it has (progress.js
// seasonProgress; Code.gs tallyRows counts a volunteer's challenge once). On top of that, sending the same days
// again (a second calendar, a second download) logs nothing new, so the Sheet gets one row per set of days; a
// changed day sent again logs a new entry, which still counts once and shows staff the new days.
//
// The season. The entry is dated today, so it is logged only on a day the Log it form would accept today
// (format.js dateLimits: a signed volunteer from the season's opening day to its closing day, demo mode any day up
// to today), because Code.gs refuses a signed entry dated outside the season for good (`outside_season`). Before
// March 1 the days still go to the calendar and nothing is logged; the screen says so. That is this file's reading
// of the rules that already exist, not a decision anybody has made about It's a Date (@unvalidated: the
// maintainer's answer settles it).

import { checkDays, daysLine, pickWindow, suggestDays, TIME_CHOICES } from './calendar.js';
import { dateLimits } from './format.js';
import { countWord } from './progress.js';
import { buildEntry, newEntryId } from './queue.js';

/**
 * Where the days live on the phone (localStorage, beside the app's other `tm.` keys), as
 * `{days: [{date, time}], opened: [dayKey], logged: [{entry_id, key, days, how}]}`.
 */
export const SCHEDULE_KEY = (id) => `tm.schedule.${id}`;

// The celebration's line for this challenge, fixed rather than rotating: the rotating labels include lines such as
// "Lopped, dropped and done." and "Tools down, boots up." that claim the work is done, and on the day the days
// are scheduled none of it is. "The trail provides. So did you." is the one board 4 showed the maintainer
// (2026-12-12). It is a label in content/labels.json; if the organiser cuts it, the celebration falls back to its
// own "Logged. Nicely done."
export const SCHEDULE_LABEL = 'The trail provides';

// The ways step 2 sends the days: a file row, a Google link, or the copy button.
export const SEND_WAYS = ['file', 'google', 'copy'];

/** One day as a stable string: '2027-05-22|09:00', or '2027-03-27|' for an all-day day. */
export const dayKey = (d) => `${d.date}|${d.time ?? ''}`;
/** The days as one string, in row order. */
export const daysKey = (days) => days.map(dayKey).join(',');

const blankDay = () => ({ date: '', time: null });

function cleanDay(d) {
  return {
    date: typeof d?.date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(d.date) ? d.date : '',
    time: TIME_CHOICES.includes(d?.time) ? d.time : null,
  };
}

/** What the phone has kept for challenge `id`, cleaned; an empty record when nothing (or nothing readable) is kept. */
export function readSchedule(storage, id) {
  let raw = null;
  try {
    raw = JSON.parse(storage?.getItem(SCHEDULE_KEY(id)) ?? 'null');
  } catch {
    raw = null;
  }
  return {
    days: Array.isArray(raw?.days) ? raw.days.map(cleanDay) : null,
    opened: Array.isArray(raw?.opened) ? raw.opened.filter((k) => typeof k === 'string') : [],
    logged: Array.isArray(raw?.logged)
      ? raw.logged
          .filter((l) => typeof l?.entry_id === 'string' && Array.isArray(l.days))
          .map((l) => ({ entry_id: l.entry_id, key: String(l.key ?? ''), days: l.days.map(cleanDay), how: l.how ?? null }))
      : [],
  };
}

function writeSchedule(storage, id, data) {
  try {
    storage?.setItem(SCHEDULE_KEY(id), JSON.stringify(data));
  } catch {
    // Storage blocked or full: the days are lost on the next open, and the entry, already in the outbox, is not.
  }
}

/** The days and how they were sent for one logged entry, or null: what the celebration lists. */
export function loggedDays(storage, id, entryId) {
  return readSchedule(storage, id).logged.find((l) => l.entry_id === entryId) ?? null;
}

/**
 * Why a send today would not be logged, or null when it would: 'before' the season opens or after it 'closed', for
 * a signed volunteer. Demo mode is never blocked, as on the Log it form.
 */
export function seasonBlock(season, today, demo) {
  const limits = dateLimits(season, today, demo);
  if (limits.blocked) return limits.blocked;
  if (limits.max && today > limits.max) return 'closed';
  return null;
}

/** The entry an It's a Date send logs: dated today, no trail, and the days written into the note for staff. */
export function scheduleEntry({ challenge, days, today, entryId }) {
  return buildEntry({
    entry_id: entryId,
    challenge_id: challenge.id,
    done_on: today,
    trail: null,
    note: `My ${countWord(days.length)} days: ${daysLine(days)}`,
  });
}

/**
 * The state behind the two steps for one visit to the challenge.
 *   storage    localStorage or a stand-in with getItem/setItem
 *   isCounted  (entry_id) → true while that entry is one of this volunteer's done records the Sheet has not
 *              refused (app.js state.records). A record logged in demo mode, or refused, does not stop a new one.
 *   log        async (entry) → saves it in the outbox (offline.js `log`); a rejection logs nothing here
 * send(way, dayIndex) resolves to `{logged: entry_id | null, why}`, `why` one of 'logged', 'not-ready',
 * 'more-links' (Google, some days' links not opened yet), 'already' (these days were logged before), 'before' or
 * 'closed' (the season). Sends run one after another, so two quick taps cannot log twice.
 */
export function createScheduler({ challenge, season, today, demo, storage, isCounted = () => true, log, newId = newEntryId }) {
  const n = challenge.schedule?.days ?? 4;
  const kept = readSchedule(storage, challenge.id);
  const suggested = suggestDays(today, season, n);
  while (suggested.length < n) suggested.push(blankDay());
  const days = kept.days?.length === n ? kept.days : suggested.map((d) => ({ ...d }));
  const opened = new Set(kept.opened);
  const logged = kept.logged;
  const range = pickWindow(today, season);
  let chain = Promise.resolve();

  const save = () => writeSchedule(storage, challenge.id, { days, opened: [...opened], logged });

  function problem() {
    return checkDays(days, range);
  }

  async function sendNow(way, dayIndex) {
    if (!SEND_WAYS.includes(way)) throw new TypeError(`Unknown way to send: ${way}`);
    if (problem()) return { logged: null, why: 'not-ready' };
    if (way === 'google') {
      opened.add(dayKey(days[dayIndex]));
      save();
      if (!days.every((d) => opened.has(dayKey(d)))) return { logged: null, why: 'more-links' };
    }
    const key = daysKey(days);
    if (logged.some((l) => l.key === key && isCounted(l.entry_id))) return { logged: null, why: 'already' };
    const block = seasonBlock(season, today, demo);
    if (block) {
      save();
      return { logged: null, why: block };
    }
    const entry = scheduleEntry({ challenge, days, today, entryId: newId() });
    await log(entry);
    logged.push({ entry_id: entry.entry_id, key, days: days.map((d) => ({ ...d })), how: way });
    save();
    return { logged: entry.entry_id, why: 'logged' };
  }

  return {
    n,
    days,
    /** The days the date boxes offer: `{min, max, left}` (calendar.js pickWindow). */
    range,
    /** True while the days are the ones step 1 suggested, unchanged. */
    get suggested() {
      return daysKey(days) === daysKey(suggested);
    },
    problem,
    /** Change one day ({date} or {time}) and keep the days on the phone. */
    setDay(i, patch) {
      days[i] = cleanDay({ ...days[i], ...patch });
      save();
    },
    /** True when this day's Google link has been opened (for its current date and time). */
    isOpened(i) {
      return opened.has(dayKey(days[i]));
    },
    /** True when these exact days have been logged already for this volunteer. */
    get alreadyLogged() {
      const key = daysKey(days);
      return logged.some((l) => l.key === key && isCounted(l.entry_id));
    },
    send(way, dayIndex = null) {
      const run = chain.then(() => sendNow(way, dayIndex));
      chain = run.catch(() => {});
      return run;
    },
  };
}
