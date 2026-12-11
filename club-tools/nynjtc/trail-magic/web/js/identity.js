// Who is using the app: the volunteer's `vid` (their Salesforce ContactId) and `sig` (hex HMAC-SHA256 of it), from
// the link the volunteer dashboard opens (SPEC.md, "Identity"). Without both, the app is in demo mode: everything
// works, but what the volunteer logs goes to the Sheet's Demo tab and is never drawn.
//
// The app keeps the pair in localStorage so it keeps working when opened later without them. It does NOT strip
// them from the address bar, deliberately: an iPhone's home-screen app may not see the localStorage that Safari
// saw when the volunteer tapped the portal link (separate storage for home-screen apps is widely reported; nobody
// has checked it on a phone for this app, @unvalidated). If iOS adds the current page URL to the home screen, the
// pair travels inside it and the question does not matter. If iOS uses the manifest's `start_url` (which has no
// pair) and its storage is separate, the installed app opens in demo mode. What would settle it: on an iPhone,
// open a signed link in Safari, Add to Home Screen, open the home-screen icon, and see whether the demo banner
// shows. Until then the demo banner is what keeps that failure visible rather than silent.

const KEY = 'tm.identity';
const NAME_KEY = 'tm.name';

// sig is hex(HMAC-SHA256(...)): 32 bytes, so exactly 64 hex digits. Reasoned from SPEC.md, not a policy choice.
const SIG_RE = /^[0-9a-f]{64}$/i;
// A Salesforce record id is 15 or 18 letters and digits. Checked loosely here: the Apps Script recomputes the HMAC
// and refuses a mismatch, so this only keeps junk out of storage.
const VID_RE = /^[A-Za-z0-9]{15}([A-Za-z0-9]{3})?$/;

let memory = null; // used when localStorage is unavailable (disabled storage, some private modes)
let current; // undefined until first read

function defaultStorage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null; // accessing localStorage itself throws SecurityError when storage is blocked
  }
}

function readStored(storage) {
  if (storage) {
    try {
      const raw = storage.getItem(KEY);
      if (raw) {
        const v = JSON.parse(raw);
        if (isWellFormed(v)) return { vid: v.vid, sig: v.sig };
      }
      return null;
    } catch {
      // fall through to memory
    }
  }
  return memory;
}

function writeStored(storage, value) {
  memory = value;
  if (!storage) return;
  try {
    if (value) storage.setItem(KEY, JSON.stringify(value));
    else storage.removeItem(KEY);
  } catch {
    // quota or blocked storage: the in-memory copy still serves this session
  }
}

export function isWellFormed(v) {
  return Boolean(v && typeof v.vid === 'string' && typeof v.sig === 'string' && VID_RE.test(v.vid) && SIG_RE.test(v.sig));
}

/** `{vid, sig}` from a URL's query, or null if either is missing or malformed. Pure. */
export function readIdentityFromUrl(href) {
  let url;
  try {
    url = new URL(href);
  } catch {
    return null;
  }
  const v = { vid: url.searchParams.get('vid') ?? '', sig: (url.searchParams.get('sig') ?? '').toLowerCase() };
  return isWellFormed(v) ? v : null;
}

/**
 * True when a URL carries `vid` or `sig` but not a well-formed pair: a dashboard link that lost part of itself on
 * the way (cut short when copied, or mangled by a mail client). The app still runs in demo mode then, but says the
 * link is the problem instead of saying the volunteer "opened this outside the volunteer dashboard", which would be
 * false and would not tell them what to do. Pure.
 */
export function isBrokenLink(href) {
  let url;
  try {
    url = new URL(href);
  } catch {
    return false;
  }
  if (!url.searchParams.has('vid') && !url.searchParams.has('sig')) return false;
  return readIdentityFromUrl(href) === null;
}

/**
 * Call once at startup. A well-formed pair in the URL wins over a stored one (a shared phone opened from a
 * different volunteer's dashboard becomes theirs); otherwise the stored pair is used; otherwise demo mode.
 * Returns the identity in use, or null for demo mode.
 */
export function initIdentity({ href = globalThis.location?.href, storage = defaultStorage() } = {}) {
  const fromUrl = href ? readIdentityFromUrl(href) : null;
  if (fromUrl) {
    writeStored(storage, fromUrl);
    current = fromUrl;
  } else {
    current = readStored(storage);
  }
  return current;
}

/** The identity in use: `{vid, sig}`, or null in demo mode. */
export function getIdentity({ storage = defaultStorage() } = {}) {
  if (current === undefined) current = readStored(storage);
  return current;
}

/** True when there is no signed identity: entries go to the Demo tab and are never drawn. */
export function isDemo(opts) {
  return getIdentity(opts) === null;
}

/** Forget the stored identity (back to demo mode). For a "this is not me" escape hatch and for tests. */
export function forgetIdentity({ storage = defaultStorage() } = {}) {
  writeStored(storage, null);
  current = null;
}

/** What the volunteer asked to be called ("What should we call you?"). Kept on this phone only. */
export function getName({ storage = defaultStorage() } = {}) {
  try {
    return storage?.getItem(NAME_KEY) ?? '';
  } catch {
    return '';
  }
}

export function setName(name, { storage = defaultStorage() } = {}) {
  try {
    storage?.setItem(NAME_KEY, String(name ?? '').trim());
  } catch {
    // not worth failing the welcome screen over
  }
}

/** Test hook: forget the module's cached copy so the next call reads storage again. */
export function _resetForTests() {
  current = undefined;
  memory = null;
}
