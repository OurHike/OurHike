# Hike It Forward

A thank-you challenge for New York–New Jersey Trail Conference volunteers, March 1 to October 1, 2027 (#2102).
Volunteers pick from 102 challenges: 56 hikes to places on the Appalachian Trail, the Long Path and the Highlands
Trail, and 46 kinds of trail work on any Trail Conference trail. Three of each is **Trail Legs**; five of each,
with a hike on all three trails, is **Triple Crowner**. Finishers go into a random prize drawing; there is no
leaderboard. Every trail-work challenge sends the volunteer to the portal's own hours form, which is the point.
One of them, **It's a Date**, has the volunteer put four trail-work days on their own calendar from the app
([SPEC.md](SPEC.md), "It's a Date").

[SPEC.md](SPEC.md) is the contract the parts are built against: the words the app uses, the data, the web app's
API, identity and the tests. Read it before changing anything.

## The parts, and who runs them

| Part | Folder | Run by |
|---|---|---|
| The app volunteers install (a PWA) | `web/` | the organiser, as a static site |
| The Google Sheet and its web app | `apps-script/` | the organiser's Google account; staff get read access |
| The link on the volunteer dashboard | `salesforce/` | the Trail Conference's Salesforce admin: **the one ask** |
| Trail lines, photos, the prize drawing | `tools/` | the organiser, from a laptop |

Each folder's README has its own steps. [`salesforce/README.md`](salesforce/README.md) is written for the Trail
Conference's admin.

## Building the app's data

```
cd club-tools/nynjtc/hike-it-forward
pip install -r requirements-dev.txt
python tools/build_trails.py     # the three trails' lines, into web/data/trails.json
python tools/build_photos.py     # challenge photos and their credits, into web/data/photos/
```

Both write only to `web/data/`, which is gitignored: the trail lines are other organisations' data and the photos
carry per-photo licences, so neither is ever committed (`.github/tests/test_no_committed_data.py`).

## Tests

```
python -m ruff check . && python -m ruff format --check .
python -m pytest -q
node --test "tests/web/**/*.test.mjs" "tests/apps-script/**/*.test.mjs"
```

CI runs the same commands in `.github/workflows/club-tools-tests.yml`, job `hike-it-forward`.

## The drawing

After October 1, export the Sheet's Drawing tab as CSV into `exports/` (gitignored), announce a seed phrase before
the draw, then:

```
python tools/draw.py exports/drawing.csv --seed "the announced phrase"
```

Anyone with the same CSV and phrase gets the same winners.
