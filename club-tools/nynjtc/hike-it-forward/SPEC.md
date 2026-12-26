# Hike It Forward: build spec

The contract every part of this tool is built against (#2102). The decisions behind it were made with the
organiser on 2026-12-11; the wireframes and the one-page proposal live with the organiser, not in this repository.
Where a number below was measured, it says when and against what; where it was picked, it says so.

## What it is, in one paragraph

A thank-you challenge for New York–New Jersey Trail Conference volunteers, March 1 to October 1, 2027. A
volunteer picks **challenges** from a list of 102: 56 **hikes** to places on the Appalachian Trail, the Long
Path and the Highlands Trail, and 46 **trail-work** challenges on any Trail Conference trail. Three of each is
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
| `id` | string | `H01`…`H56` hikes, `W01`…`W46` trail work. Stable: entries reference it |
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
| `schedule` | object | W46 It's a Date only: `{days: 4}`. Replaces the big button with "pick the days" and "add them to your calendar" (below, "It's a Date") |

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
   until a tap; ▶ plays inline, ↓ opens the episode elsewhere), the rotating big button. It's a Date has its two
   steps instead of the button (below).
6. **Log it**: when, where (map spot), which trail, a line for the record, up to 3 photos with two consent ticks
   ("The Trail Conference may share my photos, credited to me"; "Anyone recognizable in them said OK"). Trail work
   adds **Report the hours too**: a link to `https://volunteer.nynjtc.org/log-hours`, opened top-level (the portal
   refuses framing), and a Done tick.
7. **Celebration**: the label's matching line, the challenge, the new counts, "Thank you for every mile, and every
   minute." After It's a Date, an "On your calendar" panel lists the days.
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

## It's a Date (W46)

A trail-work challenge that is a commitment device: the volunteer picks four days to work on their trail and puts
them on their own calendar from the app. Asked for by the organiser on 2026-12-12; everything in this list was
decided **by poll 2026-12-12**, from four boards of mock-ups of this app with the challenge added, except where a
line says it is our reading.

- **The challenge.** Name **It's a Date**, line "Schedule four trail-work days today", quip "The trail asked first.
  Say yes four times." W46 (the next free id), trail work, trail `TC` ("Any trail"), in "On your own section" right
  after W03 The Four Seasons, which it sets up. Icon `calendar-dots` with a small `tree` as `icon2`. Its
  `schedule: {days: 4}` field is what turns on the steps below.
- **Picking the days** (variant B). The app suggests four Saturdays spread evenly over what is left of the season,
  and any of them can be changed. Each day is "All day" or a start time; a day with a time goes in as four hours.
  Suggestions run from tomorrow, or from March 1 before the season, to October 1, and never repeat a day. The rows
  are named Early spring, Late spring, Summer and Late summer while each day falls in a different one of those, and
  Day 1 to Day 4 otherwise.
- **The calendars.** Four rows, then "Or copy the four dates" under them, always:
  Apple Calendar ("iPhone, iPad or Mac"), Google Calendar, Outlook ("A file with all four days") and Any other
  calendar ("The same file"). Apple Calendar, Outlook and Any other calendar download **one** `.ics` file holding all
  four days. Google (variant G1) opens into one link per day, with the line "Opens Google Calendar. Needs signal, and
  you must already be signed in to Google there."; in the app installed on an iPhone's home screen
  (`navigator.standalone`) it offers "Copy the four dates" instead. **No brand logos**: every row has an icon from
  the app's own set (Apple's guidelines forbid its logo on a web site without a licence; Google's and Microsoft's
  rules were not checked). Every calendar entry is titled "Trail work day (Hike It Forward)" and its description ends
  with the hours link, `https://volunteer.nynjtc.org/log-hours`.
- **When it counts.** The organiser's words: "When they click the calendar button for google/apple". There is no
  tick and no Log it form for this challenge, and no rotating big button. It is logged, dated today, the moment the
  days go to a calendar: a file row on the click that downloads the file; Google when the fourth day's link is
  opened, not the first, because counting on the first would end the challenge with three days still to add
  (reasoned); and "Or copy the four dates" on its click, because it is the fallback for every calendar the rows do
  not cover, and without it those volunteers could not finish (reasoned). The entry goes through the same outbox as
  every other (offline queue, then the Apps Script), with the days in its `note` ("My four days: Sat, Mar 27 · Sat,
  May 22 9:00 AM · …") so staff can see the planned work days in Entries. Then the usual celebration, with the fixed
  line "The trail provides. So did you." (some rotating lines, such as "Tools down, boots up.", claim work that has
  not happened yet) and an **On your calendar** panel listing the days. Its sentence about W19 Time Well Spent appears
  only when the four days fall in four different months.
- **Logging twice** follows every other challenge: it counts once however many entries it has (`progress.js`;
  Code.gs `tallyRows`). The same days sent again (a second calendar, a second download) log nothing new; a changed
  day sent again logs a new entry, which still counts once and shows staff the new days.
- **Before the season opens** (our reading of the rules that exist, waiting on the organiser, @unvalidated). The
  entry is dated today, so a send is logged only on a day the Log it form would accept today (`format.js
  dateLimits`): a signed volunteer from March 1 to October 1, demo mode any day. Before March 1 the days still go to
  the calendar and nothing is logged, and the screen says so: "The season opens March 1, 2027, and nothing logged
  before then counts. Put your days on your calendar now; from March 1, 2027, tap “Or copy the four dates” and it
  counts, without adding them twice." The reason is Code.gs: it refuses a signed entry dated outside the season for
  good (`outside_season`, `retry: false`). Dating the entry March 1 instead would be a new rule (an entry dated in
  the future), which nothing else in the app does.
- **On the phone.** localStorage `tm.schedule.W46` keeps the days (so coming back shows them), which days' Google
  links were opened, and, for each entry logged, the days it logged (what the celebration lists).

**Formats, and what each was read or measured against**

| What | Format | Read or measured |
|---|---|---|
| The file (`web/js/calendar.js icsFile`) | RFC 5545: one VCALENDAR (VERSION 2.0, PRODID, METHOD:PUBLISH), one VEVENT per day. All day: `DTSTART;VALUE=DATE` with `DTEND` the next day. Timed: `TZID=America/New_York` and one VTIMEZONE (the US rules since 2007). CRLF line ends; lines folded at 75 octets, counted in UTF-8; TEXT escaped (`\\ \; \, \n`); a fresh `UID` per event on every download, `<uuid>@<host>`; `DTSTAMP`; `URL`; two `VALARM`s (`ACTION:DISPLAY`) | RFC 5545 §3.1, §3.2.19, §3.3.11, §3.6.1, §3.8.4.7 and §3.8.6.3, read 2026-12-12. Parsed 2026-12-12 by Python's icalendar 7.3.3: 0 errors, four events, alarms at 9:00 AM a week before and 6:00 PM the evening before for all-day and timed days alike (on the files' days, none near the clocks changing on March 14; below). `tests/web/calendar.test.mjs` checks the shape on every run |
| A Google link (`googleLink`) | `https://calendar.google.com/calendar/render?action=TEMPLATE&text=…&dates=…&details=…`, plus `ctz=America/New_York` for a timed day; every value through `encodeURIComponent`; one day per link | Read 2026-12-12 in the community reference add-event-to-calendar-docs (Interaction Design Foundation, on GitHub): one title, one start and one end per link. Measured 2026-12-12, signed out, in headless Chromium: as a computer the link ended on Google's sign-in page with the event still in the address; as an iPhone and as an Android phone, on a Google Workspace product page with the day gone |
| Outlook | the file, not a link | Measured the same way, 2026-12-12: outlook.live.com's add-event link ended on a Microsoft marketing page and outlook.office.com's on a sign-in page, as a computer and as both phones. A 2020 report says saving such an event fails on iOS and Android (techcommunity.microsoft.com, discussion 2013844) |
| Google and a file | links, not the file | Google Calendar Help, "Import events to Google Calendar" (read 2026-12-12): a file is imported "on a computer" |
| The suggestions (`suggestDays`) | four Saturdays, else any days, evenly spread | Measured by `tests/web/calendar.test.mjs` on every day from Jan 1 to Oct 1, 2027: always from tomorrow (or March 1) to October 1, never a day twice; in four different months on every day through June 18 and on none from June 19 |

**What nobody has checked yet** (each is `@unvalidated` where it lives in `web/js/`):

- **Whether a download strands the app installed on an iPhone's home screen.** WebKit bugs 231892, 236943 and 290847
  (filed 2021, 2022 and 2025; read for the mock-up, 2026-12-12) report that any download link can leave a home-screen
  app stuck until it is force-quit. Apple Calendar, Outlook and Any other calendar are download links, and a
  calendar file has not been tried. **This is the first thing to try on a real iPhone.** If it strands the app, the
  installed app on an iPhone should lead with "Or copy the four dates" for every calendar.
- **Whether an iPhone offers "Add All" for the file**, from Safari and from the installed app. A 2025 report says
  Add All does nothing for events already added (developer.apple.com/forums/thread/772082, one post, no replies),
  which is why every download gets fresh ids: changing a day and adding the file again leaves the old entries to
  delete by hand.
- **Outlook on a phone**: whether the file reaches Outlook's calendar on iOS or Android.
- **Android's calendar apps**: whether Google Calendar or Samsung Calendar opens the downloaded file.
- **Google signed in, on a phone**: the links were only measured signed out. On the iPhone home-screen app, "may
  open signed out" is inferred from a 2019 article about iOS 12.2 (firt.dev), not tried.
- **The reminder times**, 9:00 AM a week before and 6:00 PM the evening before: our pick, and nobody has checked
  which calendar apps keep reminders that arrive in a file. A Google link carries none. Around the night the clocks
  go forward, 2027-03-14, a timed day's reminder can ring an hour early (a day on March 14 gets 5:00 PM the evening
  before; a 7:00 or 8:00 AM day on March 14 or 20 gets 8:00 AM the week before). That was worked out from RFC 5545
  §3.3.6 for every day and start time of the season, not seen in a calendar app; `calendar.js triggerFor` says how.
  Python's icalendar 7.3.3 does not show it: run 2026-12-12 on a 3:00 PM day on March 14, it put the evening-before
  reminder at 6:00 PM, counting the hours on the clock face.
- **Saturdays, the even spread, and four hours for a timed day**: our picks for the mock-up.
- **Counting before March 1**, above: our reading, for the organiser to confirm or change.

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
  maths, It's a Date's calendar file, Google links, suggested days and when it counts) and in `apps-script/` (HMAC
  check, duplicate skipping, row shaping, event keyword hints) with fake `SpreadsheetApp`/`Utilities` objects.
- `.github/workflows/club-tools-tests.yml` gains a `hike-it-forward` job running both, scoped to this folder.
