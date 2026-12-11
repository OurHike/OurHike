# The Google Sheet and its web app

`Code.gs` is the Apps Script behind the challenge's Google Sheet: it takes entries and photos from the app, answers
"what have I done" and "what's on at Crew Call", and copies the Trail Conference's upcoming events into the Sheet
every 6 hours. [`../SPEC.md`](../SPEC.md) is the contract it implements (requests, tabs, identity). This page is how
to set it up, and what `Code.gs` decides that SPEC.md leaves open.

The organiser owns all of it: the Sheet, the script, the photo folder and the secret. Nothing here needs the Trail
Conference's help.

## Set it up

You need a Google account (the organiser's), and the same secret the Salesforce component will use
([`../salesforce/README.md`](../salesforce/README.md)). Make one with `openssl rand -hex 32` and keep it out of email
and out of this repository. That command prints 64 characters; both the script and Salesforce refuse a secret shorter
than 32, because anyone holding one volunteer's link can test guesses at the secret offline, and a short one takes
fewer guesses to find.

1. **Create the Sheet.** In Google Drive: New → Google Sheets. Name it, for example, "Trail Magic Challenge 2027".
2. **Paste the code.** In the Sheet: Extensions → Apps Script. Replace everything in the editor's `Code.gs` with
   this folder's `Code.gs`. Then Project Settings (the gear) → tick "Show 'appsscript.json' manifest file in
   editor", go back to the Editor, open `appsscript.json` and replace it with this folder's `appsscript.json`.
   Save.
3. **Make the photo folder.** In Google Drive, make a folder for volunteers' photos. Open it; its id is the last
   part of the address, after `/folders/`.
4. **Set the two Script Properties.** Project Settings → Script Properties → Add script property:
   - `SECRET`: the secret from above, exactly as Salesforce has it.
   - `PHOTO_FOLDER_ID`: the folder id from step 3.
5. **Create the tabs.** In the editor, pick `ensureTabs` from the function menu and press Run. Google asks you to
   allow the script to see this Sheet, your Drive and the web; allow it. The Sheet now has seven tabs: Volunteers,
   Entries, Photos, Summary, Drawing, Events and Demo.
6. **Deploy it as a web app.** Deploy → New deployment → the gear → Web app. Set **Execute as: Me** and **Who has
   access: Anyone**, then Deploy. Copy the web app URL (it ends in `/exec`): that is the address the app sends to
   (see `../web/` for where it goes).
7. **Add the 6-hour timer.** Triggers (the clock, on the left) → Add Trigger. Function: `syncEvents`. Deployment:
   Head. Event source: Time-driven. Type: Hour timer. Interval: Every 6 hours. Save. Then run `syncEvents` once by
   hand from the editor so the Events tab is not empty until the first tick.
8. **Tell the Trail Conference about the events feed.** `syncEvents` reads the same public request the Trail
   Conference's events page makes; it is not a documented API and could change without notice. Before the season
   relies on it, tell the Trail Conference's web or Salesforce admin that this script reads it every 6 hours.

Give staff **view** access to the Sheet (Share → Viewer), not edit: an editor of the Sheet is an editor of its
script, and can read `SECRET` in Script Properties.

## Changing the code

- **After changing the challenge list, a challenge's trail, or the season** in `content/challenges.json`,
  regenerate the list of challenge ids the script accepts and each one's trail, from this folder's parent:

  ```
  node apps-script/gen-ids.mjs           # rewrites the block between BEGIN GENERATED and END GENERATED
  node apps-script/gen-ids.mjs --check   # changes nothing; fails if the block is out of date
  ```

  The tests run the same check, so a challenge added without regenerating fails CI.
- **After pasting a new `Code.gs`**, the web app keeps running the old one until you publish a new version: Deploy
  → Manage deployments → the pencil → Version: New version → Deploy. This keeps the same URL. A *new deployment*
  would give a new URL, and every installed app would still be sending to the old one.

## Rules for the Sheet

- Rows are written and read **by column position**. Add your own columns to the right of the script's, but never
  move, rename or delete the script's columns.
- **Keep formulas off Volunteers, Entries, Photos and Demo**; build them on Summary. The script adds each row after
  the last row with anything in it, and a formula that fills a column down (an `ARRAYFORMULA`, or one copied to
  the bottom) counts as something, so new entries would land below it, far from the others. This is how Google
  describes `appendRow` and what people report of it; nobody has tried it on this Sheet.
- **Summary** is yours: the script never writes it. Build it from Entries with formulas, for example one row per
  `vid` with `COUNTUNIQUEIFS` of `challenge_id` by `kind`. These are the tiers the prizes turn on, so check the
  formulas against a few volunteers' rows by hand.
- **Drawing** is yours too: freeze the eligible names into it before each drawing, in the columns
  `../tools/draw.py` reads.
- **Volunteers** gets a row the first time a volunteer logs anything, with `display name` left blank: the app never
  sends a name. Fill names in from Salesforce before a drawing.
- **Demo** holds entries from people trying the app without the dashboard link. They are never drawn. Clear it
  whenever you like.

## What Code.gs decides that SPEC.md leaves open

These are this file's choices. The app has to match them; if one changes, change both.

**Every answer is JSON**, `{ok: true, ...}` or `{ok: false, error, retry}`. `retry: true` means "keep it queued on
the phone and send it again later"; `retry: false` means sending it again will get the same answer.

| `error` | Means | `retry` |
|---|---|---|
| `bad_json` | the body is not a JSON object | no |
| `unknown_action` | `a` is not `me`, `events`, `log` or `photo` | no |
| `bad_signature` | `sig` is not the HMAC of `vid` | no |
| `not_configured` | `SECRET` or `PHOTO_FOLDER_ID` is missing from Script Properties, or `SECRET` still says `REPLACE_ME` or is shorter than 32 characters (spaces around it not counted) | yes |
| `bad_entry`, `bad_entry_id` | no entry object, or an `entry_id` that is not 8–64 letters, digits or hyphens | no |
| `unknown_challenge` | `challenge_id` is not one of the 101 | no |
| `bad_date` | `done_on` is not a real `YYYY-MM-DD` day | no |
| `outside_season` | `done_on` is outside `SEASON` (March 1 to October 1, 2027; both days count) | no |
| `bad_trail` | for an `ALL` or `TC` challenge, `trail` is not empty and not one of `AT LP HT ANY ALL TC` (any case). Never for a challenge on one trail or an `ANY` challenge: see below | no |
| `bad_location` | only one of `lat`/`lon`, or one out of range | no |
| `bad_hours`, `bad_photo_count` | `hours` below 0 or not a number; `photo_count` not a whole number 0–3 | no |
| `bad_photo_number`, `bad_mime` | a photo numbered other than 1, 2 or 3, or not sent as `image/jpeg` | no |
| `bad_photo_data`, `photo_too_large` | not a JPEG, or over 2,000,000 characters of base64 | no |
| `unknown_entry` | a photo whose entry is not in the Sheet yet: send the entry first | yes |
| `busy` | another request held the lock for 30 s | yes |
| `server_error` | anything else went wrong; the detail is in the script's Executions log | yes |

**Which trail an entry is written with** depends on the challenge's own `trail` in `content/challenges.json`,
which `gen-ids.mjs` copies into `Code.gs` as `CHALLENGE_TRAILS`:

- **`AT`, `LP` or `HT`**: the challenge's place is on that trail, so Entries gets that trail whatever the entry sent,
  and nothing else is recorded. Writing what was sent would let an AT-only hike logged as HT count toward a hike on
  each of the three trails (Triple Crowner). It is never refused: a refusal would drop the volunteer's real entry
  from their phone's queue over a slip in the app.
- **`ANY`** (any one of the three; the volunteer says which): `AT`, `LP` or `HT`, in any case, is written as sent.
  Anything else, empty included, is written as empty: the entry is kept and the challenge counts as done, but the hike
  counts toward no trail. It is never refused: today's form will not send one without a pick, but a queued entry
  can be sent days later by an older copy of the app, and `bad_trail` is never retried, so a refusal would drop a
  real entry for good.
- **`ALL` and `TC`**: empty or any of the six codes, written as sent.

**`a=me`** answers `{ok, demo, entries, tally}`. `tally` is the whole season's, never one person's:
`{done, hikes, work, photos}`, where `done` counts each volunteer's challenge once however often it was logged, and
`photos` counts rows in Photos. Without a `vid` it answers `demo: true` and no entries.

**Demo mode** (no `vid`): entries go to Demo and skip the season check, so the app can be tried before March 1.
Photos are answered `{ok: true, demo: true, file_id: ""}` but **not stored**: the web app is open to anyone, and
without a signature the script cannot tell a volunteer from a stranger. For the same reason Demo stops at
`DEMO_MAX_ROWS` (5,000) rows: past that, a demo entry is answered `{ok: true, duplicate: false, kept: false}` and
not written, so nobody can fill the spreadsheet with unsigned entries and stop real ones landing. Clearing Demo
makes room again.

**Photos** are numbered `n` = 1, 2, 3. A canvas `data:image/jpeg;base64,` prefix is accepted. The phone should send
an entry before its photos, and drop an entry's photos if the entry itself was refused.

**`a=events`** hides an event a day after its end (or its start, when it has no end), and leaves out any event
without a title or a readable time. A link that is not `http(s)` becomes `https://events.nynjtc.org/`.

## Before launch: what nobody has checked yet

Each of these is marked `@unvalidated` in `Code.gs`. A throwaway copy of the Sheet and a test deployment settle all
of them in an afternoon.

- **The events feed's field names.** The only answer measured (2026-12-11) held no events, so `EVENT_FIELDS` is a
  guess at what an event record calls its title, times, region and link. After the first sync that finds events,
  read the Events tab's `raw` column and correct `EVENT_FIELDS` to match.
- **The "counts for" hints.** Keyword matches on event titles (`COUNTS_FOR_KEYWORDS`); most titles name the crew,
  not the task. Read a month of real titles against them.
- **Request size.** SPEC.md: send bodies of 1–25 MB to the test deployment to find where it refuses.
- **The lock.** Send a few dozen entries at once and check none is lost or doubled.
- **Text stays text.** Log an entry whose note starts with `=` and one whose `entry_id` is all digits with leading
  zeros; both should show in Entries exactly as sent. The tests prove `Code.gs` writes them with Sheets' leading
  apostrophe; only a real Sheet proves Sheets honours it from a script.
- **The manifest's permissions** (`oauthScopes`: this Sheet only, Drive, and outside requests) were read off
  Google's documentation, not deployed. If step 5 or 6 fails with a permission error, that list is the cause.

## Tests

From this folder's parent: `node --test "tests/apps-script/**/*.test.mjs"` (Node 22, no packages). The tests load
`Code.gs` into a `node:vm` context with fake Sheets, Drive, lock and fetch services
(`tests/apps-script/harness.mjs`), on invented data, with no network.
