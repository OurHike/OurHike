// A volunteer's season, counted from their done entries: hikes and trail work done, the trails they have hiked,
// Trail Legs and Triple Crowner, and the one sentence that says what to do next (SPEC.md, "What it is" and
// screen 2). Pure: every function takes plain entries and the object content.js builds.
//
// The rules, from challenges.json's `tiers` (so the organiser can change a number without touching code):
//   Trail Legs      `trail_legs.hikes` hikes and `trail_legs.work` trail-work challenges (3 and 3 today);
//   Triple Crowner  `triple_crowner.hikes` and `.work` (5 and 5), and a hike on every trail in `every_trail`.
// A challenge counts once however many times it is logged: "three of each" means three different challenges.
// A challenge is done as soon as one entry for it exists. Several ask for repeats ("Join two trail crew workdays",
// "Report hours in four different months"); the honour system leaves the counting to the volunteer, who logs it
// once when it is all done. That reading is this file's, not the organiser's (@unvalidated).

import { TRAIL_CODES, trailInSentence } from './content.js';

/**
 * The trails a done hike counts for, toward "a hike on every trail".
 *   A hike whose place is on one trail (AT, LP, HT) counts for that trail, whatever the entry says: the place is
 *   on that trail, so a mis-tapped "which trail" should not move it.
 *   `ALL` ("Hike 15 miles per trail") counts for all three: it cannot be done without hiking each.
 *   `ANY` (and anything else) counts for the trail the volunteer picked when logging, if it is one of the three;
 *   "Another trail" (sent as `TC`) counts for none.
 */
export function hikeTrails(challenge, entryTrail) {
  if (TRAIL_CODES.includes(challenge.trail)) return [challenge.trail];
  if (challenge.trail === 'ALL') return [...TRAIL_CODES];
  if (TRAIL_CODES.includes(entryTrail)) return [entryTrail];
  return [];
}

/**
 * The done records that count for `vid` (null for demo mode): logged as that volunteer, so demo entries never
 * count toward a real season, and not refused by the Sheet, which will never count them either.
 */
export function forVolunteer(records, vid) {
  const want = vid ?? null;
  return records.filter((r) => (r.vid ?? null) === want && !r.refused);
}

/**
 * Count a season. `entries` are `{entry_id, challenge_id, done_on, trail}`; ids that are not in the content
 * (a challenge withdrawn after it was logged) are skipped and listed in `unknown`.
 */
export function seasonProgress(entries, content) {
  const tiers = content.tiers;
  const doneById = new Map();
  const unknown = [];
  for (const e of entries) {
    const challenge = content.byId.get(e.challenge_id);
    if (!challenge) {
      unknown.push(e.challenge_id);
      continue;
    }
    if (!doneById.has(challenge.id)) doneById.set(challenge.id, { challenge, entries: [] });
    doneById.get(challenge.id).entries.push(e);
  }

  let hikes = 0;
  let work = 0;
  const trailsHiked = Object.fromEntries(TRAIL_CODES.map((t) => [t, 0]));
  for (const { challenge, entries: es } of doneById.values()) {
    if (challenge.kind === 'hike') {
      hikes += 1;
      // A hike logged twice on two trails (an ANY hike, once on the AT and once on the Long Path) counts for both:
      // the volunteer did hike both. It still counts once toward `hikes`.
      const trails = new Set(es.flatMap((e) => hikeTrails(challenge, e.trail)));
      for (const t of trails) trailsHiked[t] += 1;
    } else if (challenge.kind === 'work') {
      work += 1;
    }
  }

  const everyTrailRule = tiers.triple_crowner.every_trail ?? TRAIL_CODES;
  const missingTrails = everyTrailRule.filter((t) => !(trailsHiked[t] > 0));
  const trailLegs = hikes >= tiers.trail_legs.hikes && work >= tiers.trail_legs.work;
  const tripleCrowner =
    hikes >= tiers.triple_crowner.hikes && work >= tiers.triple_crowner.work && missingTrails.length === 0;

  return {
    hikes,
    work,
    done: new Set(doneById.keys()),
    trailsHiked,
    missingTrails,
    everyTrail: missingTrails.length === 0,
    trailLegs,
    tripleCrowner,
    tiers,
    unknown,
  };
}

const WORDS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten'];

/** "one" … "ten", digits above ten. */
export function countWord(n) {
  return WORDS[n] ?? String(n);
}

function cap(s) {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** "the AT", "the AT and the Long Path", "the AT, the Long Path and the Highlands Trail". */
function trailList(codes) {
  const names = codes.map(trailInSentence);
  if (names.length <= 1) return names.join('');
  return `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;
}

// Each phrase knows whether it is plural, so the sentence can say "makes" or "make".
function countPhrase(n, noun, more) {
  return { text: `${countWord(n)} ${more ? 'more ' : ''}${noun}${n === 1 ? '' : 's'}`, plural: n !== 1 };
}

function hikesWithTrails(needed, missing) {
  if (missing.length === 0) return countPhrase(needed, 'hike', true);
  if (needed === missing.length) {
    return missing.length === 1
      ? { text: `a hike on ${trailList(missing)}`, plural: false }
      : { text: `hikes on ${trailList(missing)}`, plural: true };
  }
  const which = missing.length === 1 ? `one on ${trailList(missing)}` : `one each on ${trailList(missing)}`;
  return { text: `${countWord(needed)} more hikes, ${which},`, plural: true };
}

function sentence(phrases, singular, plural, rest) {
  const isPlural = phrases.length > 1 || phrases[0].plural;
  const subject = phrases.map((p) => p.text).join(' and ');
  // A phrase ending in a comma ("…, one on the Long Path,") already closes its aside before the verb.
  return `${cap(subject)} ${isPlural ? plural : singular} ${rest}`;
}

/**
 * The next useful step, in plain words (SPEC.md's word table: "counts for", "done", never "earn").
 *   nothing done      "Pick any challenge to start. Three hikes and three trail-work challenges get you your
 *                      Trail Legs."
 *   before Trail Legs "Two more hikes and one trail-work challenge get you your Trail Legs."
 *   Trail Legs        "You have your Trail Legs. One more trail-work challenge makes you a Triple Crowner."
 *                     "You have your Trail Legs. A hike on the Long Path makes you a Triple Crowner."
 *   Triple Crowner    "You are a Triple Crowner. Thank you for every mile, and every minute."
 * It names what is missing and never promises a prize: whether an entry is in the drawing is the Sheet's call
 * (demo entries never are), not this sentence's.
 */
export function nextStep(p) {
  const tl = p.tiers.trail_legs;
  const tc = p.tiers.triple_crowner;
  if (p.tripleCrowner) return 'You are a Triple Crowner. Thank you for every mile, and every minute.';
  if (p.hikes === 0 && p.work === 0) {
    const h = countPhrase(tl.hikes, 'hike', false);
    const w = countPhrase(tl.work, 'trail-work challenge', false);
    return `Pick any challenge to start. ${sentence([h, w], 'gets', 'get', 'you your Trail Legs.')}`;
  }
  if (!p.trailLegs) {
    const phrases = [];
    const h = Math.max(0, tl.hikes - p.hikes);
    const w = Math.max(0, tl.work - p.work);
    if (h > 0) phrases.push(countPhrase(h, 'hike', p.hikes > 0));
    if (w > 0) phrases.push(countPhrase(w, 'trail-work challenge', p.work > 0));
    return sentence(phrases, 'gets', 'get', 'you your Trail Legs.');
  }
  const phrases = [];
  const hNeed = Math.max(0, tc.hikes - p.hikes, p.missingTrails.length);
  const wNeed = Math.max(0, tc.work - p.work);
  if (hNeed > 0) phrases.push(hikesWithTrails(hNeed, p.missingTrails));
  if (wNeed > 0) phrases.push(countPhrase(wNeed, 'trail-work challenge', true));
  return `You have your Trail Legs. ${sentence(phrases, 'makes', 'make', 'you a Triple Crowner.')}`;
}

/** The line under the three trail counts on the Season screen. */
export function trailRuleSentence(p) {
  if (p.everyTrail) return 'A hike on all three trails: that part of Triple Crowner is done.';
  return `No hike on ${trailList(p.missingTrails).replace(/ and /, ' or ')} yet.`;
}

/**
 * The most recent `n` done challenges, newest first, each once: `[{challenge, entry}]`. Ordered by `done_on`,
 * then by `logged_at` (when the phone saved it) for entries done the same day.
 */
export function recentlyDone(entries, content, n = 3) {
  const sorted = [...entries].sort(
    (a, b) =>
      String(b.done_on ?? '').localeCompare(String(a.done_on ?? '')) || (b.logged_at ?? 0) - (a.logged_at ?? 0),
  );
  const seen = new Set();
  const out = [];
  for (const entry of sorted) {
    const challenge = content.byId.get(entry.challenge_id);
    if (!challenge || seen.has(challenge.id)) continue;
    seen.add(challenge.id);
    out.push({ challenge, entry });
    if (out.length === n) break;
  }
  return out;
}

/**
 * "before", "open" or "closed" for a YYYY-MM-DD date against challenges.json's `season`. Both March 1 and
 * October 1 are in, matching apps-script/Code.gs, which refuses a `done_on` outside them as `outside_season`.
 * SPEC.md says only "March 1 to October 1"; counting October 1 in is the two parts' reading, not the organiser's
 * (@unvalidated).
 */
export function seasonState(todayIso, season) {
  if (todayIso < season.opens) return 'before';
  if (todayIso > season.closes) return 'closed';
  return 'open';
}
