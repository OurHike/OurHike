# The Hike It Forward app (`web/`)

The app volunteers install: static HTML, CSS and ES modules, no framework and no build step beyond copying two
folders into place. [`../SPEC.md`](../SPEC.md) is the contract (screens, words, offline, photos, identity).

## What is where

| Path | What it is |
|---|---|
| `index.html`, `styles.css` | The page and its one stylesheet. System fonts; nothing to download |
| `js/app.js` | Starts everything, keeps the volunteer's season in one state object, draws the screen the address names |
| `js/router.js` | The addresses (`#/season`, `#/challenge/H03`, `#/log/H03?label=…`) and the tab bar's five tabs |
| `js/ui/` | One module per screen (welcome, season, map, challenges, challenge, log, celebrate, crew, prizes, install), `schedule.js` for It's a Date's two steps on its challenge screen, and `parts.js` for the pieces they share: tiles, trail tags, meters, the demo strip, the waiting bar |
| `js/format.js` | The sentences and dates the screens print, in SPEC.md's words |
| `js/tiles.js` | What a challenge's tile shows (photo, icon or "photo to come") and the trail-work Tint colours |
| `js/map.js`, `js/map-data.js` | MapLibre (pinned on unpkg), the OpenFreeMap basemap, and the trails, diamonds, Deli Blaze stops and work spots drawn over it |
| `config.js` | The deployment's settings: the Apps Script URL and the portal links. The only file that changes per deployment |
| `manifest.webmanifest` | Name, colours and icons for "Add to Home Screen" / Install |
| `sw.js` | The service worker: opens the app with no signal, and sends queued entries through Background Sync |
| `js/content.js` | Loads `content/` and looks challenges up by id, kind, section and trail |
| `js/identity.js` | The volunteer's `vid` and `sig` from the dashboard link; `isDemo()` |
| `js/store.js` | IndexedDB: done entries, the outbox, photo bytes |
| `js/queue.js` | The outbox: save first, send later, one photo per request, retry with backoff |
| `js/api.js` | The four requests to the Apps Script |
| `js/photos.js` | Shrinking photos to 1600 px JPEG and base64 |
| `js/labels.js` | The big button's rotating label and its celebration line |
| `js/progress.js` | Counts, Trail Legs, Triple Crowner, and the next-step sentence |
| `js/calendar.js` | It's a Date: the calendar file (`.ics`) with all four days, one Google Calendar link per day, and the suggested Saturdays |
| `js/schedule.js` | It's a Date: the days kept on the phone, and logging the challenge the moment they go to a calendar |
| `js/offline.js` | The page's half of offline: registers `sw.js`, keeps the outbox moving |
| `icons/` | Phosphor fill icons (MIT, `icons/LICENSE-phosphor.txt`) and the app icon |
| `content/` | **Not committed.** A copy of `../content/`, made at deploy (below). Ignored by `web/.gitignore` |
| `data/` | **Not committed.** Trail lines and photos built by `../tools/` |

## Run it on your computer

From `club-tools/nynjtc/hike-it-forward/`:

```
python tools/build_trails.py && python tools/build_photos.py   # web/data/, see ../README.md
ln -sfn ../content web/content                                 # or: cp -r content web/content
python -m http.server 8000 --directory web
```

Then open <http://localhost:8000/>. `localhost` counts as a secure origin, so the service worker and IndexedDB work
there; on any other address they need HTTPS. Without `?vid=…&sig=…` the app is in demo mode, which is the right
mode for trying it. While `config.js` still has the placeholder URL nothing is sent anywhere: entries stay in the
outbox and the app says it is not set up.

## Deploy it

Any static host that serves HTTPS will do. The site is the `web/` folder with two copies added:

1. `cp -r content web/content`: the app reads `content/challenges.json`, `labels.json` and `episodes.json` from
   beside itself (`js/content.js` resolves `../content/` from its own URL). The committed files live once, in
   `../content/`; `web/.gitignore` keeps the copy out of git.
2. `web/data/` from `tools/build_trails.py` and `tools/build_photos.py`.
3. In `config.js`, set `APPS_SCRIPT_URL` to the web app's `/exec` URL
   ([`../apps-script/README.md`](../apps-script/README.md), step 6).
4. In `sw.js`, bump `VERSION` (for example `2027.0.1` → `2027.0.2`). A changed `sw.js` is what makes phones
   install the new version as a whole; without the bump, changed files still arrive, but one open later.

## Offline, and what the app promises about it

`sw.js` keeps the app shell, the content, the trails and every icon the screens use on the phone. It precaches the
files it knows by name; the rest of the app (screens, styles, fonts) is reported by the page after its first load
(`reportLoadedFiles()` in `js/offline.js`) and cached then, so there is no file list to keep in step by hand.
Shell files are served from the cache and refreshed in the background. `?a=events` is network-first with the last
answer as the fallback; `?a=me` is never served from the cache, because a stale list would look current. The
basemap (OpenFreeMap's style, tiles and fonts) is not stored, so with no signal the basemap does not load.

What a volunteer logs goes into IndexedDB first, in one transaction with its photos, and counts on the Season
screen from that moment. It is sent when the app opens, when it comes back to the foreground, when the phone says
it is online, on a backoff timer while the app is open, and through Background Sync where the browser has it
(Chrome and Samsung Internet on Android; not iOS). The app's words promise only what every phone does: "Saved on
this phone. It sends the next time you open the app with signal."

An entry the Sheet refuses for good (`retry: false`, such as `bad_signature` or `outside_season`) is not sent
again and is not counted as waiting or done; `queue.refused()` lists it so the app can show the volunteer, and
`queue.discard()` removes it.

## The app icon is a placeholder

`icons/app-icon.svg` (a gold Phosphor sparkle on Trail Conference green) and the three PNGs rendered from it
(`app-192.png`, `app-512.png`, `apple-touch-icon.png`) stand in until the Trail Conference supplies artwork.
Replace all four together, keeping the sizes; the 512 is also the maskable icon, so keep its artwork inside the
central 80% circle. The page should link the touch icon for iPhones:
`<link rel="apple-touch-icon" href="icons/apple-touch-icon.png">`.

## What nobody has checked yet

Each is marked `@unvalidated` where it lives.

- **Identity on an iPhone's home screen** (`js/identity.js`). If iOS gives the home-screen app storage separate
  from Safari's and opens the manifest's `start_url` (which carries no `vid`/`sig`), the installed app opens in
  demo mode and the volunteer's entries go to the Demo tab. The demo banner makes that visible, not silent. Settle
  it on a real iPhone: open a signed link in Safari, Add to Home Screen, open the icon, look for the banner.
  `start_url` cannot simply be dropped: Chrome's install check requires one that the manifest itself specifies
  (`installable_evaluator.cc`, `has_valid_specified_start_url`, read 2026-12-11).
- **GPS stripped from photos on iOS Safari** (`js/photos.js`). Measured in Chrome only.
- **Background Sync firing for real.** The `sync` handler was run in headless Chromium by dispatching the event
  through the DevTools protocol (2026-12-11): it sent the queued entry and photo and told the page. Nobody has
  seen Chrome on a phone fire it on its own after signal comes back.
- **The backoff (30 s doubling to 30 min) and the 90 s request timeout** (`js/queue.js`, `js/api.js`): picked.
- **A photo sent twice.** An answer lost to a timeout means the photo is sent again. `Code.gs` answers
  `duplicate: true` for an `(entry_id, n)` it already has, which keeps it to one file; that was read in its
  source, not run against a real Drive.
- **It's a Date on real phones.** Whether the calendar file strands the app installed on an iPhone's home screen
  (the first thing to try), whether an iPhone offers "Add All", Outlook on a phone, Android's calendar apps, Google
  signed in on a phone, and the reminder times: [`../SPEC.md`](../SPEC.md), "It's a Date", lists each and what it
  rests on.
- **Older Firefox.** Module service workers arrived in Firefox 147 (MDN browser-compat-data, read 2026-12-11).
  Before that, registration fails and the app works with signal only.

## The screens: choices worth knowing

- **The map needs signal once.** MapLibre comes from unpkg, pinned to 6.16.0 (the version OurHike's own client
  builds with); `sw.js` keeps that build for good once a map has opened. Until then a map shows "The map needs
  signal the first time it opens". With no signal later, the trails and diamonds still draw over a plain
  background, and the screen says the background map is missing. Checked 2026-12-11 in headless Chromium with the
  real service worker: first open with signal, then the network cut, then the Season, Map and Log it screens.
- **"Open in Maps", not "Directions".** The map's sheet hands a place to the phone's maps app (a Google Maps search
  URL) rather than asking for driving directions: most challenge spots are summits, falls and shelters, and
  directions to a summit point can pick the wrong road (`ui/map.js mapsUrl`).
- **A spot is sent only if the volunteer set one.** The Log it map starts on the challenge's place but sends no
  position until the map is moved, tapped, or "Use where I am" is used: an unset spot is left out, not guessed.
- **Photos need both ticks.** With a photo attached, "Log it" asks for both consent ticks before saving. The ticks
  are not sent to the Sheet (its entry has no field for them); the app's only guarantee is that it never sends a
  photo without them.
- **Words that came from the wireframes, not SPEC.md**: the welcome's "a patch in the mail", the Prizes screen's
  "Everyone who gets there gets the patch", and the staff drawing's wording. Prize names were placeholders in the
  wireframes and are left out.
- **The big button's name.** SPEC.md fixes its accessible name at "Log this" while its visible words rotate. That
  breaks WCAG 2.5.3 (Label in Name): someone using voice control who says the words they see ("Bag it") will not
  reach it. Following SPEC.md here is a decision for the organiser to revisit, not an oversight.
- **The map's diamonds are not reachable by keyboard.** Every one of them is also a tile on the Challenges screen,
  which is.
- **A wide screen keeps the map open.** From 1024 px (`app.js WIDE_QUERY`, the same breakpoint in `styles.css`)
  the tabs move to a green bar along the top and the map stays on the left with the screen in a 640 px column on
  the right, as the approved desktop wireframe draws it. Opening a challenge moves that map to it; the Map tab's
  column lists the hikes that have a diamond. The welcome, the log form and the celebration keep the whole width.
  Crossing the breakpoint (a tablet turned) moves the map in or out without redrawing the screen, so a half-filled
  log form keeps what was typed. The 1024 px is arithmetic (a 640 px column still leaves the map 384 px), not
  something anybody has watched a volunteer use (@unvalidated). On a wide screen the tab bar is still last in the
  page's order, as it is on a phone, so keyboard focus reaches it after the screen and the map.
- **"Which trail" is asked only where it counts** (`queue.js entryTrailRule`). A hike on one trail says which and
  asks nothing (the Sheet writes the challenge's own trail whatever is sent); an "any of the three" challenge must
  pick one of the three, because `Code.gs` refuses anything else as `bad_trail` for good; "all three" asks nothing;
  any other challenge may pick one of the three or "Another trail". Found in review (2026-12-11): the form used to
  let an "any of the three" hike go with no trail, celebrate it, and then lose it to that refusal.
  `tests/web/entry-trail.test.mjs` runs every value the form can send through `Code.gs`'s own `validateEntry`.
- **A dashboard link that arrives broken says so.** A `?vid=…&sig=…` that is not a well-formed pair (cut short when
  copied, say) still opens in demo mode, but the banner says the link looks cut short and to open Hike It Forward again
  from the dashboard, instead of "you opened this outside the volunteer dashboard" (`identity.js isBrokenLink`).
- **A refusal never prints the Sheet's code.** `format.js refusedReason` says what to do in words; the code stays on
  the element as `data-code` for whoever helps the volunteer look.
- **Where a diamond sits is not explained on the challenge.** `at_source` and `at_note` are for whoever checks or
  moves a pin (SPEC.md), so the challenge screen does not show them.

## Tests

From `club-tools/nynjtc/hike-it-forward/`: `node --test "tests/web/**/*.test.mjs"` (Node 22, no packages). They cover
the pure logic: content lookups, labels, progress and the next-step sentence, photo sizing and base64, It's a Date's
calendar file, Google links, suggested days and when it logs (`calendar.test.mjs`, `schedule.test.mjs`), the queue
against an in-memory store and a fake Apps Script, the API's request shapes, and identity; and for the screens,
the router, the sentences and dates, the tile faces and colours (with their WCAG contrast), the map's GeoJSON and
generated diamond images, the basemap fallback, the icon list, the banned words, `sw.js`'s file list and icon
precache, and the log form's trail choices against `Code.gs`'s `validateEntry` (which loads `../apps-script/Code.gs`
through `tests/apps-script/harness.mjs`).
IndexedDB, the canvas, MapLibre and the service worker need a browser and are not in the suite.
