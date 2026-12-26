// The sentences and dates the screens print, kept out of the DOM code so they can be tested and so the word rules
// (SPEC.md, "Words the app uses, and never uses") live in one place: "challenge", never "card"; "counts for",
// never "earn"; "Long Path" and "Highlands Trail", never their codes; "Any trail" for `TC`.
//
// Pure: no DOM, no storage, no clock unless one is passed in.

import { trailLabel } from './content.js';
import { countWord } from './progress.js';

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

// Crew Call's events are the Trail Conference's, in New York and New Jersey, so their times are shown in that zone
// whatever zone the phone is in.
export const EVENT_TIME_ZONE = 'America/New_York';

export function cap(s) {
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
}

/** "one hike", "two hikes", "11 photos". */
export function counted(n, noun, plural = `${noun}s`) {
  return `${countWord(n)} ${n === 1 ? noun : plural}`;
}

/** Splits 'YYYY-MM-DD' into numbers, or null. Read as a calendar date, never through a time zone. */
function ymd(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso ?? ''));
  if (!m) return null;
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const check = new Date(Date.UTC(y, mo - 1, d));
  if (check.getUTCMonth() !== mo - 1 || check.getUTCDate() !== d) return null;
  return { y, mo, d, dow: check.getUTCDay() };
}

/**
 * 'YYYY-MM-DD' as the wireframes write it: "Sat, Mar 13, 2027". `{year: false}` gives "Sat, Mar 13". A date that
 * is not a real calendar date comes back as it was, so a bad value shows rather than turning into a wrong day.
 */
export function formatDay(iso, { year = true, weekday = true } = {}) {
  const p = ymd(iso);
  if (!p) return String(iso ?? '');
  const day = `${MONTHS[p.mo - 1]} ${p.d}`;
  return `${weekday ? `${DAYS[p.dow]}, ` : ''}${day}${year ? `, ${p.y}` : ''}`;
}

/** "March 1, 2027": for sentences about the season's ends. */
export function formatLongDay(iso) {
  const p = ymd(iso);
  if (!p) return String(iso ?? '');
  const LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
    'November', 'December'];
  return `${LONG[p.mo - 1]} ${p.d}, ${p.y}`;
}

/** "Mar 1 – Oct 1, 2027" for the season, from challenges.json's `season`. */
export function seasonSpan(season) {
  const a = ymd(season?.opens);
  const b = ymd(season?.closes);
  if (!a || !b) return '';
  const left = `${MONTHS[a.mo - 1]} ${a.d}${a.y === b.y ? '' : `, ${a.y}`}`;
  return `${left} – ${MONTHS[b.mo - 1]} ${b.d}, ${b.y}`;
}

/**
 * The date block on a Crew Call row: `{dow: 'SAT', mon: 'JUN', day: '6', time: '9:00 AM' | null, key}`.
 *   A date alone ('2027-06-06') is that calendar day; read through a time zone it would become the evening
 *   before in New York (apps-script/Code.gs makes the same point about its one-day grace).
 *   A date with a time is shown in EVENT_TIME_ZONE.
 * `key` is the 'YYYY-MM-DD' the event falls on, for sorting and grouping. Returns null for an unreadable start.
 */
export function eventWhen(start) {
  const s = String(start ?? '').trim();
  const dateOnly = ymd(s);
  if (dateOnly) {
    return { dow: DAYS[dateOnly.dow].toUpperCase(), mon: MONTHS[dateOnly.mo - 1].toUpperCase(), day: String(dateOnly.d), time: null, key: s };
  }
  const t = Date.parse(s);
  if (!Number.isFinite(t)) return null;
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-US', {
      timeZone: EVENT_TIME_ZONE,
      weekday: 'short',
      month: 'short',
      day: 'numeric',
      year: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
      hourCycle: 'h12',
    })
      .formatToParts(new Date(t))
      .map((p) => [p.type, p.value]),
  );
  const mo = MONTHS.indexOf(parts.month) + 1;
  const key = `${parts.year}-${String(mo).padStart(2, '0')}-${String(parts.day).padStart(2, '0')}`;
  return {
    dow: String(parts.weekday).toUpperCase(),
    mon: String(parts.month).toUpperCase(),
    day: String(parts.day),
    time: `${parts.hour}:${parts.minute} ${String(parts.dayPeriod).toUpperCase()}`,
    key,
  };
}

/** "Hikes · Appalachian Trail", "Trail work · Any trail": the line under a challenge's name in the app bar. */
export function kindTrailLine(challenge, { long = true } = {}) {
  const kind = challenge.kind === 'work' ? 'Trail work' : 'Hikes';
  return `${kind} · ${trailLabel(challenge.trail, { long })}`;
}

/**
 * The "Report the hours too" sentence for trail work: "4.5 hours on Sat, Mar 13" when the volunteer gave hours,
 * "Your hours on Sat, Mar 13" when they did not. Hours are shown as given, never rounded: the portal is where the
 * number that counts is entered.
 */
export function hoursPhrase(hours, iso) {
  const day = formatDay(iso, { year: false });
  if (Number.isFinite(hours) && hours > 0) return `${hours} ${hours === 1 ? 'hour' : 'hours'} on ${day}`;
  return `Your hours on ${day}`;
}

/** Names joined the way a sentence lists them: "A", "A and B", "A, B and 2 more". */
export function nameList(names, max = 2) {
  if (names.length <= max) {
    return names.length <= 1 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;
  }
  return `${names.slice(0, max).join(', ')} and ${names.length - max} more`;
}

/**
 * The "N waiting to send" bar (SPEC.md, screen 2) for queue.waiting()'s items. Promises only what every phone does:
 * "It sends the next time you open the app with signal" (SPEC.md, "Offline"). While config.js still has the
 * placeholder address there is nowhere to send to, and the bar says that instead of blaming the signal.
 * Returns null when nothing is waiting.
 */
export function waitingSummary(items, content, { notSetUp = false } = {}) {
  if (!items?.length) return null;
  const names = items.map((i) => content.byId.get(i.entry?.challenge_id ?? i.challenge_id)?.name ?? 'A challenge');
  const one = items.length === 1;
  const title = `${items.length} waiting to send`;
  const saved = `${nameList(names)}, saved on this phone.`;
  const detail = notSetUp
    ? `${saved} The app is not connected to the Trail Conference's Sheet yet, so ${one ? 'it stays' : 'they stay'} here for now.`
    : `${saved} ${one ? 'It sends' : 'They send'} the next time you open the app with signal.`;
  return { title, detail };
}

/**
 * Why the Sheet turned an entry down for good (queue.refused()), in words a volunteer can act on. The codes are
 * Code.gs's `fail_()` codes with `retry: false`. A code is never printed: `bad_trail` in a sentence is exactly the
 * jargon SPEC.md's word table keeps from volunteers. season.js keeps it on the element (`data-code`) for whoever
 * helps the volunteer look.
 */
export function refusedReason(code, season) {
  switch (code) {
    case 'outside_season':
      return `Its date is outside the season (${seasonSpan(season)}).`;
    case 'bad_signature':
    case 'bad_vid':
      return 'The Sheet did not recognise your link. Open Hike It Forward again from your volunteer dashboard.';
    case 'unknown_challenge':
      return 'That challenge is not on the Sheet’s list.';
    case 'bad_trail':
      return 'It did not say which of the three trails you were on. Log it again and pick one.';
    case 'bad_date':
      return 'Its date could not be read. Log it again.';
    case 'bad_hours':
      return 'Its hours could not be read. Log it again.';
    case 'bad_location':
      return 'Its map spot could not be read. Log it again, with another spot or none.';
    default:
      return 'The Sheet could not take it. Log it again, and tell the Trail Conference if it happens twice.';
  }
}

/** "Counts for Party Like It's Trails Day · Crew Cut" from an event's `counts_for` ids; ids not in the content are skipped. */
export function countsForText(ids, content) {
  const names = (ids ?? []).map((id) => content.byId.get(id)?.name).filter(Boolean);
  return names.length ? `Counts for ${names.join(' · ')}` : '';
}

/**
 * The season-wide tally (`?a=me`'s `tally`: `{done, hikes, work, photos}`, apps-script/README.md) as the Season
 * screen's three numbers. Things done, never people (SPEC.md, screen 2). An empty list when there is no tally yet.
 */
export function tallyItems(tally) {
  if (!tally || typeof tally !== 'object') return [];
  const items = [];
  if (Number.isFinite(tally.hikes)) items.push({ n: tally.hikes, label: tally.hikes === 1 ? 'hike' : 'hikes' });
  if (Number.isFinite(tally.work)) {
    items.push({ n: tally.work, label: tally.work === 1 ? 'trail-work challenge' : 'trail-work challenges' });
  }
  if (Number.isFinite(tally.photos)) items.push({ n: tally.photos, label: tally.photos === 1 ? 'photo shared' : 'photos shared' });
  return items;
}

/** "Seven hikes." / "One trail-work challenge.": the first words on the celebration, for the kind just logged. */
export function kindCountSentence(progress, kind) {
  return kind === 'work'
    ? `${cap(counted(progress.work, 'trail-work challenge'))}.`
    : `${cap(counted(progress.hikes, 'hike'))}.`;
}

/**
 * The five pips under a meter: the first `n` filled. Five because Triple Crowner is five of each
 * (challenges.json `tiers`); past five the row stays full and the number above it keeps counting.
 */
export function pips(n, max = 5) {
  return Array.from({ length: max }, (_, i) => i < n);
}

/** "Sam's season", or "Your season" when the volunteer has not said what to call them. */
export function seasonTitle(name) {
  const n = String(name ?? '').trim();
  return n ? `${n}'s season` : 'Your season';
}

/**
 * Crew Call's events from today on, soonest first, each with its `when` (eventWhen()). Events whose start cannot
 * be read are left out (Code.gs already drops those; this is the second line). `today` is 'YYYY-MM-DD'.
 */
export function upcomingEvents(events, today) {
  return (events ?? [])
    .map((e) => ({ ...e, when: eventWhen(e.start) }))
    .filter((e) => e.when && e.when.key >= today)
    .sort((a, b) => a.when.key.localeCompare(b.when.key) || String(a.start).localeCompare(String(b.start)));
}

// Crew Call's filter chips, by the challenge an event counts for. The Events tab's `category` field is a guess at
// the feed's field names (apps-script/README.md, @unvalidated), while `counts_for` is always there, so the chips
// read that: W02 Crew Cut is any workday, W11 Privy Council a shelter crew, W09 Strike Force invasives, W01 Trail U
// Alum a workshop (Code.gs COUNTS_FOR_KEYWORDS).
export const EVENT_FILTERS = [
  { key: 'all', label: 'All', id: null },
  { key: 'workdays', label: 'Trail workdays', id: 'W02' },
  { key: 'shelters', label: 'Shelters & privies', id: 'W11' },
  { key: 'invasives', label: 'Invasives', id: 'W09' },
  { key: 'workshops', label: 'Workshops', id: 'W01' },
];

/** The events one chip shows. */
export function filterEvents(events, key) {
  const f = EVENT_FILTERS.find((x) => x.key === key);
  if (!f?.id) return events;
  return events.filter((e) => (e.counts_for ?? []).includes(f.id));
}

/**
 * Spotify's embeddable player for an episode link: open.spotify.com/episode/<id> → open.spotify.com/embed/episode/<id>.
 * Null for anything else, so a link that is not a Spotify episode never becomes an iframe.
 */
export function spotifyEmbedUrl(url) {
  const m = /^https:\/\/open\.spotify\.com\/episode\/([A-Za-z0-9]+)(?:[?#].*)?$/.exec(String(url ?? ''));
  return m ? `https://open.spotify.com/embed/episode/${m[1]}` : null;
}

/**
 * The "When" field's limits on the Log it form: `{min, max, blocked}`, all 'YYYY-MM-DD' or null.
 *   A signed volunteer: from the season's first day to today or its last day, whichever is earlier. Code.gs
 *   refuses a `done_on` outside the season, for good (`outside_season`), so the form never offers one. Before the
 *   season opens there is no day to offer, and `blocked` is 'before'.
 *   Demo mode: any day up to today. Code.gs skips the season check for demo entries (apps-script/README.md), so
 *   the challenge can be tried in December.
 */
export function dateLimits(season, today, demo) {
  if (demo) return { min: null, max: today, blocked: null };
  if (today < season.opens) return { min: season.opens, max: season.opens, blocked: 'before' };
  return { min: season.opens, max: today < season.closes ? today : season.closes, blocked: null };
}
