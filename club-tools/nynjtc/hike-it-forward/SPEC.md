# Hike It Forward: build spec

The contract every part of this tool is built against (#2102). The decisions behind it were made with the
organiser on 2026-12-11; the wireframes and the one-page proposal live with the organiser, not in this repository.
Where a number below was measured, it says when and against what; where it was picked, it says so.

## What it is, in one paragraph

A thank-you challenge for New York–New Jersey Trail Conference volunteers, March 1 to October 1, 2027. A
volunteer picks **challenges** from a list of 101: 56 **hikes** to places on the Appalachian Trail, the Long
Path and the Highlands Trail, and 45 **trail-work** challenges on any Trail Conference trail. Three of each is
**Trail Legs**; five of each, with a hike on all three trails, is **Triple Crowner**. Finishers are entered in a
random prize drawing. There is no leaderboard. Trail-work challenges send volunteers to the volunteer portal's own
hours form, because getting hours reported there is the point.

## The name

**Hike It Forward**, chosen by the organiser on 2026-12-12 over Trail Magic Challenge (the working name until
then), Volunteer Magic and Volunteer Prestige. The welcome headline says "Hike it forward."; the volunteer half of
the challenge rides in the words around the name rather than in it (the manifest's `description`, the dashboard
card's "Hikes and trail work, March 1 to October 1"). The home-screen name (`short_name` and
`apple-mobile-web-app-title`) is **Hike Forward**, because the full name was cut to "Hike It For…" at an icon
label's width in a browser mock-up. `@unvalidated`: whether 12 characters sit under an icon uncut has not been
tried on an iPhone or an Android phone, which is what would settle it. "Trail magic" stays in the challenge list
where it means what hikers leave for each other ("Magic, the ATC Way").

## Words the app uses, and never uses

The organiser's rule (2026-12-11): **no jargon in anything a volunteer reads.**

| Say | Never say |
|---|---|
| challenge, challenges | card, cards, deck, suit |
| hike, trail work | Hike Hard, Work Hard |
| counts for | earns, earn it |
| Any trail | TC trail, Any TC trail |
| Appalachian Trail / AT, Long Path, Highlands Trail | LP, HT (in text a volunteer reads) |
| Log it (the form's send button) | Submit |
| done, to do | earned, unearned |

The big button on a challenge rotates through the labels in `content/labels.json` (random, from the "any" pool
plus the challenge's own kind) and the celebration shows that label's matching line. Its accessible name is
always "Log this". The form's send button always says "Log it".

## Layout

```
club-tools/nynjtc/hike-it-forward/
  SPEC.md            this file
  README.md          what it is, how to run, build and deploy each part
  content/           authored text, committed: challenges.json, labels.json, episodes.json
  web/               the PWA (static files); web/data/ is generated and gitignored
  apps-script/       Code.gs and appsscript.json for the Google Sheet's web app
  salesforce/        the dashboard component the Trail Conference installs (LWC + Apex)
  tools/             build_trails.py, build_photos.py, draw.py (Python 3.13+)
  tests/             pytest for tools/; node --test for web/js and apps-script logic
```

Nothing fetched or generated is committed: trail lines, photos and Sheet exports stay in gitignored folders
(`.gitignore` lists them). `.github/tests/test_no_committed_data.py` is the backstop.

## Content (`content/challenges.json`)

`challenges[]`, each:

| Field | Type | Notes |
|---|---|---|
| `id` | string | `H01`…`H56` hikes, `W01`…`W45` trail work. Stable: entries reference it |
| `kind` | `"hike"` \| `"work"` | |
| `name` | string | punny; never shown without `line` |
| `line` | string | what you do, ≤ 6 words, verb first |
| `ask` | string | the full sentence |
| `quip` | string | |
| `trail` | `AT` `LP` `HT` `ANY` `ALL` `TC` | `ANY` = any one of the three; `ALL` = all three; `TC` = any Trail Conference trail (shown as "Any trail") |
| `section` | string | trail-work only: `own` `crew` `privy` `plants` `people` `learn` (titles in `sections`) |
| `at` | `{lat, lon}` | optional map spot for a hike; absent means no pin (trail-wide challenges) |
| `at_source`, `at_note` | string | where `at` came from (a URL, usually an OpenStreetMap node or way) and what exactly it marks; for whoever checks or moves the pin, not shown in the app |
| `note` | string | optional safety or access note, shown on the challenge |
| `episodes` | string[] | optional Green Tunnel episode titles (keys of `episodes.json`) |
| `photo` | object | optional; `source` is `ourhike-r2` (`key` under `https://data.ourhike.org/environments/ua/`), `nynjtc.org` (`url`) or `wikimedia` (`page`); always `credit` and `licence`; optional `crop`, `[left, top, right, bottom]` as fractions of the image, where its subject is off-centre or a face must be left out. No photo → the trail-work icon, or a plain "photo to come" face for a hike |
| `icon`, `icon2` | string | trail-work without a photo: a Phosphor (MIT) fill icon name, and an optional small second one |
| `stops` | object[] | H44 Deli Blaze only: verified food stops `{name, town, state, lat, lon, url}` shown as map points |

Top level also carries `season`, `tiers`, `trails` (name, blaze, colour) and `sections`.

## Identity

The volunteer dashboard's component (Salesforce) links to the app as `APP_URL/?vid=<ContactId>&sig=<hex>` where
`sig = hex(HMAC-SHA256(key = SECRET, message = ContactId))`. The app stores `vid` and `sig` on first open
(localStorage) so the installed app keeps working away from the portal. The Apps Script recomputes the HMAC and
refuses a mismatch. There is no expiry: this is an honour-system challenge, and the signature exists so a volunteer
cannot be entered as someone else by typing an ID, not to defend against a determined attacker. Without `vid`/`sig`
the app runs in **demo mode**: everything works, entries go to the Demo tab and are never drawn, and a banner says
so.

`SECRET` lives in Apex (a protected Custom Metadata record) and in the script's Script Properties, never in git.

## The Apps Script web app (`apps-script/Code.gs`)

Deployed "Execute as: me" (the organiser's account), "Who has access: Anyone". Reached from the PWA with `fetch`.
POSTs send `Content-Type: text/plain;charset=utf-8` with a JSON body, so the browser sends no preflight (the
script parses `e.postData.contents`). Every response is JSON via `ContentService`.

| Request | Body / query | Answer |
|---|---|---|
| `GET ?a=me&vid&sig` | | `{ok, entries:[{entry_id, challenge_id, done_on, trail}], tally:{...}}` |
| `GET ?a=events` | | `{ok, synced_at, events:[{id,title,start,end,region,category,url,counts_for:[ids]}]}` |
| `POST {a:"log", vid, sig, entry}` | `entry = {entry_id, challenge_id, done_on (YYYY-MM-DD), trail, lat?, lon?, note?, hours?, photo_count}` | `{ok, duplicate:bool}` |
| `POST {a:"photo", vid, sig, entry_id, n, mime:"image/jpeg", data_b64}` | one photo per request, ≤ ~1 MB of base64 | `{ok, file_id}` |

- `entry_id` is made on the phone (a UUID), so an entry sent twice lands once: the script skips an `entry_id`
  already in Entries.
- An entry's `trail` is written as the challenge's own for an `AT`, `LP` or `HT` challenge, whatever was sent; an `ANY`
  challenge's entry keeps `AT`, `LP` or `HT` and is written with an empty trail otherwise, never refused; `ALL` and
  `TC` keep what was sent.
- Appending to a tab happens inside `LockService.getScriptLock()` (wait up to 30 s). A community benchmark found rows
  lost at 2 concurrent submissions without a lock (Tanaike, 2021); nobody has measured this deployment (@unvalidated).
- Photos are written to Drive **outside** the lock, into a folder named in Script Properties, as
  `<challenge_id>_<entry_id>_<n>.jpg`; the Photos tab gets one row per file with its Drive id.
- Apps Script documents no request-size limit for `doPost` (checked 2026-12-11); the community figure is 50 MB.
  The app sends ~0.3–0.7 MB per photo, measured on 1600 px JPEGs at quality 0.8. A throwaway deployment test of
  1–25 MB bodies settles it before launch (@unvalidated).

Tabs: `Volunteers` (vid, first seen, display name), `Entries` (received, vid, entry_id, challenge_id, kind, trail,
done_on, lat, lon, note, hours, photo_count, source), `Photos` (entry_id, n, file_id, received), `Summary`
(formulas only), `Drawing` (frozen eligible names per drawing), `Events` (rewritten by the timer), `Demo`
(demo entries, never drawn).

**Crew Call sync.** A time-driven trigger every 6 hours GETs
`https://events.nynjtc.org/webruntime/api/apex/execute?cacheable=true&classname=EventRegistrationController&isContinuation=false&method=getPublishedFutureEvents&namespace=&params=%7B%7D&language=en-US&asGuest=true&htmlEncode=false`
(the same public request the Trail Conference's events page makes; measured 2026-12-11: no login, HTTP 200,
`{"returnValue":[],...}`). It writes the events to the Events tab, keeping the raw JSON in a column, and adds a
`counts_for` hint from keywords (Lean-To → W11, Invasives Strike Force → W09, Trail U/workshop → W01, National
Trails Day → W23, any workday → W02). The hint is @unvalidated: most titles name the crew, not the task. It is not
a documented API, so the README says to tell the Trail Conference before relying on it.

## The PWA (`web/`)

Static HTML, CSS and ES modules; no framework, no build step beyond copying `web/data/`. MapLibre GL JS from a
pinned CDN version; basemap from OpenFreeMap; trail lines from `web/data/trails.json` (built by
`tools/build_trails.py`).

Screens (tabs: **Season · Map · Challenges · Crew Call · Prizes**):

1. **Welcome / demo**: the thank-you ("The Trail Conference is grateful for every minute you put into the trail"),
   three steps, "Count me in".
2. **Season**: hikes and trail-work meters (Trail Legs 3, Triple Crowner 5), the next useful step, a hike on each
   trail, recently done, a Crew Call teaser, a season-wide tally of things done (never people). A **"N waiting to
   send"** bar while anything is queued.
3. **Map**: the three trails in their blaze colours (below), challenge places as diamonds (hollow = to do, filled =
   done), Deli Blaze stops as small points, filters All · Hikes · Mine.
4. **Challenges**: Hikes and Trail work tabs. Hikes filter by trail. Trail work in the six sections. Each shows its
   name and its line.
5. **A challenge**: photo or icon, name, line, ask, note, its episodes (OurHike's pattern: nothing contacts Spotify
   until a tap; ▶ plays inline, ↓ opens the episode elsewhere), the rotating big button.
6. **Log it**: when, where (map spot), which trail, a line for the record, up to 3 photos with two consent ticks
   ("The Trail Conference may share my photos, credited to me"; "Anyone recognizable in them said OK"). Trail work
   adds **Report the hours too**: a link to `https://volunteer.nynjtc.org/log-hours`, opened top-level (the portal
   refuses framing), and a Done tick.
7. **Celebration**: the label's matching line, the challenge, the new counts, "Thank you for every mile, and every
   minute."
8. **Crew Call**: upcoming events from `?a=events`, each with "Counts for …" and "Register ↗"; an honest empty state.
9. **Prizes**: the two finish lines and the drawing, in plain words.
10. **Install it**: iPhone (Share → Add to Home Screen, in Safari), Android (Install), computer.

**Trails by blaze** (organiser's pick, 2026-12-11): AT white `#fffdf7` on a dark casing `#26302b`; Long Path aqua
`#0d8f96` (OurHike's `client/src/lib/blaze.ts`); Highlands Trail teal `#0b7f86` with diamonds along the line,
because aqua and teal are near-twins. Trail chips: the AT chip is dark green `#03633d` with its white blaze; the
Long Path and Highlands chips stay light with their blaze mark.

**Offline.** A service worker caches the app shell, content and trails. Entries and photo blobs are queued in
IndexedDB and sent on `online`, on app open, and through Background Sync where the browser has it (Chrome and
Samsung on Android, per caniuse 2026-12-11; not iOS Safari). The words promise only what every phone does: "Saved
on this phone. It sends the next time you open the app with signal."

**Photos.** `<input type="file" accept="image/*">`, drawn to a canvas at ≤ 1600 px on the long side and exported
as JPEG at quality 0.8. Re-encoding drops EXIF, including GPS (measured in Chrome by the photo research,
2026-12-11; iOS Safari untested, @unvalidated).

## Salesforce (`salesforce/`)

An SFDX source folder: Lightning Web Component `hikeItForwardCard`, a small card for the volunteer dashboard with
**links** to the app (not a frame: a link needs no Trusted URL and works in Salesforce's mobile app, which makes the
ask of the Trail Conference as small as it can be), and Apex class `HikeItForwardSign`
(`@AuraEnabled getLaunchUrl()` returns `APP_URL/?vid=<ContactId>&sig=<hex>` for the running user, or
null for a user without a Contact), with its test class. It is deliberately not `cacheable=true`: nothing found says
a browser-cached answer is dropped when one volunteer signs out and another signs in on a shared computer, and if it
is not, the second volunteer would get the first one's signed link (@unvalidated; the `Cache-Control` and `Vary`
headers on that call in the real site would settle it). Volunteers reach the class through Apex class access on the
volunteer profile, one setting for every volunteer (`salesforce/README.md` step 3); a permission set would need
assigning to each volunteer, which is more work for the Trail Conference, not less (reasoned). `SECRET` and `APP_URL` come from a protected Custom
Metadata type `Hike_It_Forward_Setting__mdt`; the committed record holds the placeholder `REPLACE_ME`, which the class
refuses to sign with. `salesforce/README.md` is the install sheet: the one ask of the Trail Conference.

## Tools (`tools/`)

- `build_trails.py`: AT from OurHike's R2 `trails.geojson`, Long Path and Highlands Trail from the Trail
  Conference's ArcGIS layers (`Long_Path_2023`, `NYNJTC_HighlandsTrail2021sections`, FeatureServer/0,
  `f=geojson`); clipped to New York and New Jersey, simplified, written to `web/data/trails.json`.
- `build_photos.py`: for each challenge `photo`, downloads it (User-Agent `ourhike-club-tools/0.1` for
  data.ourhike.org), centre-crops to 4:3, writes `web/data/photos/<id>.jpg` (800×600) and `<id>-sm.jpg` (400×300),
  and `web/data/credits.json`.
- `draw.py`: reads the Drawing tab as CSV, seeds Python's `random.Random` with a phrase announced before the draw,
  draws Triple Crowners first (3 grand prizes), then Trail Legs from everyone left (10 volunteer prizes, 5 staff
  prizes), one prize per person, and prints the winners so anyone can re-run it.

## Tests

- `tests/` pytest for the three tools, on invented fixtures; no network.
- `node --test` for the pure logic in `web/js/` (queue, label rotation, progress and tier maths, photo sizing
  maths) and in `apps-script/` (HMAC check, duplicate skipping, row shaping, event keyword hints) with fake
  `SpreadsheetApp`/`Utilities` objects.
- `.github/workflows/club-tools-tests.yml` gains a `hike-it-forward` job running both, scoped to this folder.
