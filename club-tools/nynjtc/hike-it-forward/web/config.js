// Deployment settings for the Hike It Forward app. The only file that changes between a test deployment and the
// real one. Nothing here is secret: it ships to every phone that opens the app.
//
// The HMAC key that signs volunteer links (SPEC.md, "Identity") is NOT set here and must never be: it lives in
// the Salesforce Custom Metadata record and in the Apps Script's Script Properties, never in this repository.

// The Apps Script web app's /exec URL, from Deploy > Manage deployments in the script editor. It looks like
// https://script.google.com/macros/s/<deployment id>/exec. While it is the placeholder below, the app still opens
// and logs entries on the phone, but nothing sends: api.js answers every call with a "not set up" error and the
// outbox keeps the entries until a real URL is deployed.
export const APPS_SCRIPT_URL = 'https://script.google.com/macros/s/REPLACE_WITH_DEPLOYMENT_ID/exec';

// The volunteer portal's hours form (SPEC.md, screen 6). Opened top-level, never framed: the portal refuses framing.
export const LOG_HOURS_URL = 'https://volunteer.nynjtc.org/log-hours';

// The Trail Conference's public events page, for Crew Call's "See the Trail Conference's events" link.
export const EVENTS_PAGE_URL = 'https://events.nynjtc.org/';

// True while APPS_SCRIPT_URL is still the placeholder. The UI can say "not set up yet" rather than "no signal".
export const NOT_SET_UP = APPS_SCRIPT_URL.includes('REPLACE_WITH_DEPLOYMENT_ID');
