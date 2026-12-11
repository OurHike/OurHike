// The app's addresses. Every screen lives behind the URL's hash (`#/season`, `#/challenge/H03`), so the page itself
// is always index.html: the service worker serves that one file for any address, and a volunteer's `?vid=…&sig=…`
// stays in the query, untouched, whatever screen they are on.
//
// Pure: parseHash() and href() take and return strings, so the tests run them without a browser.

/** The five tabs, in the order the tab bar shows them (SPEC.md, "The PWA": Season · Map · Challenges · Crew Call · Prizes). */
export const TABS = [
  { route: 'season', label: 'Season', icon: 'mountains' },
  { route: 'map', label: 'Map', icon: 'map-trifold' },
  { route: 'challenges', label: 'Challenges', icon: 'list-checks' },
  { route: 'crew', label: 'Crew Call', icon: 'axe' },
  { route: 'prizes', label: 'Prizes', icon: 'gift' },
];

// Screens that take an id after their name: a challenge id, or (for the celebration) an entry id.
const WITH_ID = new Set(['challenge', 'log', 'celebrate']);
const PLAIN = new Set(['welcome', 'season', 'map', 'challenges', 'crew', 'prizes', 'install']);

/**
 * `#/challenge/H03?label=Bag%20it` → `{name: 'challenge', id: 'H03', query: {label: 'Bag it'}}`.
 * An empty or unknown hash, or a screen that needs an id and has none, is the Season screen, with `fallback: true`
 * so the app can tell "nothing asked for" from "Season asked for".
 */
export function parseHash(hash) {
  const raw = String(hash ?? '').replace(/^#\/?/, '');
  const q = raw.indexOf('?');
  const path = q === -1 ? raw : raw.slice(0, q);
  const query = Object.fromEntries(new URLSearchParams(q === -1 ? '' : raw.slice(q + 1)));
  const parts = path
    .split('/')
    .filter(Boolean)
    .map((p) => {
      try {
        return decodeURIComponent(p);
      } catch {
        return p;
      }
    });
  const [name = '', id = null] = parts;
  if (WITH_ID.has(name) && id) return { name, id, query };
  if (PLAIN.has(name)) return { name, id: null, query };
  return { name: 'season', id: null, query, fallback: true };
}

/** The hash for a screen: href('challenge', 'H03') → '#/challenge/H03'; empty query values are left out. */
export function href(name, id = null, query = {}) {
  const path = id ? `#/${name}/${encodeURIComponent(id)}` : `#/${name}`;
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v !== undefined && v !== null && v !== '') params.set(k, String(v));
  }
  const qs = params.toString();
  return qs ? `${path}?${qs}` : path;
}

/** Which tab is lit for a route: a challenge and its log form belong to Challenges, Install to Season. */
export function tabFor(route) {
  switch (route.name) {
    case 'challenge':
      return 'challenges';
    case 'install':
      return 'season';
    case 'log':
    case 'celebrate':
    case 'welcome':
      return null;
    default:
      return TABS.some((t) => t.route === route.name) ? route.name : null;
  }
}

/** The tab bar hides on the screens that are one task to finish: the welcome, the log form and the celebration. */
export function showsTabBar(route) {
  return !['welcome', 'log', 'celebrate'].includes(route.name);
}

/** Where a back arrow goes when there is no history inside the app to go back through (a link opened cold). */
export function parentOf(route, content) {
  if (route.name === 'log') return href('challenge', route.id);
  if (route.name === 'challenge') {
    const kind = content?.byId?.get(route.id)?.kind;
    return href('challenges', null, kind === 'work' ? { kind: 'work' } : {});
  }
  if (route.name === 'install') return href('season');
  return href('season');
}
