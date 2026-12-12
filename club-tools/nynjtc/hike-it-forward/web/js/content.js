// The authored content: challenges.json, labels.json and episodes.json (SPEC.md, "Content").
//
// The files are committed once, in ../content/ at the tool's root. The deployed app serves a copy of that folder
// as web/content/ (web/README.md says how), so this module looks for them next to web/, resolved from this file's
// own URL rather than the page's, so it finds them from any page and from the service worker alike.
//
// Everything below loadContent() is pure: it takes the object loadContent() returns (or one built by
// indexContent() from plain JSON, which is what the tests do) and never touches the network.

export const CONTENT_URL = new URL('../content/', import.meta.url);
export const CONTENT_FILES = ['challenges.json', 'labels.json', 'episodes.json'];

// The three long trails a hike can be on, in the order every screen lists them.
export const TRAIL_CODES = ['AT', 'LP', 'HT'];

// What a volunteer reads for each `trail` code. SPEC.md's word table: never "LP" or "HT" in text, and `TC` is
// "Any trail". The short forms are the chips on the wireframes (2026-12-11): "AT · Long Path · Highlands".
const TRAIL_SHORT = {
  AT: 'AT',
  LP: 'Long Path',
  HT: 'Highlands',
  ANY: 'Any of the three',
  ALL: 'All three',
  TC: 'Any trail',
};
const TRAIL_LONG = {
  AT: 'Appalachian Trail',
  LP: 'Long Path',
  HT: 'Highlands Trail',
  ANY: 'Any of the three trails',
  ALL: 'All three trails',
  TC: 'Any trail',
};

/**
 * Fetch the three content files and index them. Rejects if any file is missing or is not JSON: the app has
 * nothing to show without its challenges, and a half-loaded list would be worse than an error.
 */
export async function loadContent({ base = CONTENT_URL, fetch: fetchImpl = globalThis.fetch } = {}) {
  const [challenges, labels, episodes] = await Promise.all(
    CONTENT_FILES.map(async (name) => {
      const url = new URL(name, base);
      const res = await fetchImpl(url);
      if (!res.ok) throw new Error(`Could not load ${name} (HTTP ${res.status})`);
      return res.json();
    }),
  );
  return indexContent({ challenges, labels, episodes });
}

/** Build the content object from the three parsed files. */
export function indexContent({ challenges, labels = { labels: [] }, episodes = { episodes: {} } }) {
  const list = challenges.challenges ?? [];
  const byId = new Map();
  for (const c of list) {
    if (byId.has(c.id)) throw new Error(`Challenge id ${c.id} appears twice in challenges.json`);
    byId.set(c.id, c);
  }
  return {
    season: challenges.season,
    tiers: challenges.tiers,
    trails: challenges.trails ?? {},
    sections: challenges.sections ?? {},
    challenges: list,
    labels: labels.labels ?? [],
    episodes: episodes.episodes ?? {},
    byId,
  };
}

export function challengeById(content, id) {
  return content.byId.get(id) ?? null;
}

/** `kind` is "hike" or "work". Keeps the file's order, which is the order the organiser wrote them in. */
export function challengesByKind(content, kind) {
  return content.challenges.filter((c) => c.kind === kind);
}

/** Trail-work challenges in one section (`own`, `crew`, `privy`, `plants`, `people`, `learn`). */
export function challengesBySection(content, section) {
  return content.challenges.filter((c) => c.kind === 'work' && c.section === section);
}

/**
 * Trail work grouped the way the Challenges screen shows it: one group per section, in the order
 * challenges.json lists `sections`, each with its title. A section with no challenges is left out.
 */
export function sectionGroups(content) {
  return Object.entries(content.sections)
    .map(([key, title]) => ({ key, title, challenges: challengesBySection(content, key) }))
    .filter((g) => g.challenges.length > 0);
}

/**
 * Challenges on one trail code. By default only an exact match: asking for "LP" gives the hikes whose place is on
 * the Long Path, not the ones that can be done on any of the three. `wide: true` adds those: `ANY` and `ALL`
 * challenges match each of AT, LP and HT, and `TC` (any Trail Conference trail) matches them too. Which one the
 * Hikes filter wants is the UI's call; nobody has asked a volunteer.
 * `kind` narrows to hikes or trail work.
 */
export function challengesByTrail(content, trail, { kind, wide = false } = {}) {
  return content.challenges.filter((c) => {
    if (kind && c.kind !== kind) return false;
    if (c.trail === trail) return true;
    if (!wide || !TRAIL_CODES.includes(trail)) return false;
    return c.trail === 'ANY' || c.trail === 'ALL' || c.trail === 'TC';
  });
}

/** Hikes with a map spot (`at`): the diamonds on the Map screen. Trail-wide hikes have none and get no pin. */
export function placedChallenges(content) {
  return content.challenges.filter((c) => c.at && Number.isFinite(c.at.lat) && Number.isFinite(c.at.lon));
}

/** What a volunteer reads for a trail code. Unknown codes come back as they are, so a typo shows rather than hides. */
export function trailLabel(code, { long = false } = {}) {
  return (long ? TRAIL_LONG : TRAIL_SHORT)[code] ?? code;
}

/** "the AT", "the Long Path", "the Highlands Trail": for sentences such as "a hike on the Long Path". */
export function trailInSentence(code) {
  return code === 'AT' ? 'the AT' : `the ${TRAIL_LONG[code] ?? code}`;
}

/** A challenge's episodes with their links and lengths, skipping any title episodes.json does not have. */
export function episodesFor(content, challenge) {
  return (challenge.episodes ?? [])
    .filter((title) => content.episodes[title])
    .map((title) => ({ title, ...content.episodes[title] }));
}

/** Every Phosphor icon name challenges.json uses (`icon` and `icon2`), sorted, each once. */
export function iconNames(content) {
  const names = new Set();
  for (const c of content.challenges) {
    if (c.icon) names.add(c.icon);
    if (c.icon2) names.add(c.icon2);
  }
  return [...names].sort();
}

/** The file for a Phosphor fill icon in web/icons/, as a URL resolved from this module. */
export function iconUrl(name) {
  return new URL(`../icons/${name}-fill.svg`, import.meta.url).href;
}
