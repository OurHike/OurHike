# Stealth Site Screener

A local Streamlit tool for the Appalachian Trail Conservancy (ATC). It reads an export of FarOut comments, flags
the ones that point hikers to stealth (unsanctioned) campsites, and lets one reviewer correct the result and
download a hide list for ATC. Issue #2092 is where it came into this repository.

**Nothing it reads or writes is committed.** The export is uploaded on step 1 and held in memory; labels, saved
column mappings and every download stay in the gitignored folders listed in `.gitignore`. A commit here is a permanent publication, and ATC's campsite
index holds the user-created site locations that `pipeline/SOURCE_SURVEY.md` §3b says must not be published.

## Run

On your own computer (Python 3.11 or newer):

```bash
cd club-tools/atc/streamlit
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py                                    # http://localhost:8501, localhost only
```

A clean clone is all it needs: everything else is downloaded on the first start, which takes about 13 seconds
here (measured 2026-12-10 from an empty cache; steps 1 and 2 work meanwhile). A slower connection takes longer,
and the window the app was started from prints each download's time, part by part. Later starts check for
updates in seconds and work offline on the saved copies.

## What it downloads, and when it updates

Into `cache/` beside `app.py` (or `$SCREENER_CACHE`). The sidebar's **DATA** block shows each one, with a word
beside its dot: green is up to date; amber is working from less than a fresh check (a saved copy, ATC's rules page
unreachable, or that page changed since the rules were placed); red is not loaded, not placed or failed; grey is
waiting for the trail data or still working (`data_cache.py` sets each).

| Sidebar row | From | Downloaded again when |
|---|---|---|
| OurHike trail data | data.ourhike.org, UA: trail, miles, shelters, campsites, clubs, elevation | a file's SHA-256 in `latest.json` changes |
| ATC land managers | ATC's `AT_Lands` layer (`ADMIN`), and Census TIGERweb state outlines | ATC's layer reports a new edit date; placed again from the saved parcels, with no download, when OurHike publishes a new release |
| ATC camping rules | ATC's camping-regulations page, checked against `research/atc_camping_rules.json` | every start: a row whose Camping words or Area changed reads "Rule not confirmed" until the rules file is updated. Rows are matched by their position in ATC's table (`atc_rules.row_key`), so a row ATC adds or removes turns every later row of that table to "Rule not confirmed" as well |
| ATC campsite index | ATC's Campsite Sustainability Index | ATC's layer reports a new edit date, or OurHike publishes a new release |

Only allowlisted fields are requested from ATC's layers; fields that can name a person are never asked for
(`at_lands.FIELDS`, `csi.FIELDS`).

## The four steps, and the rules page

1. **Upload & map** an export (CSV, Excel, or a shared Google Sheet), or several at once: FarOut's files, or a zip of
   them, are read as one export (`atc_export.read_bundle`) with a per-file summary, each comment keeps its file, and
   step 3 gains a File filter and the CSVs a `source_file` column (#2095). Google Sheets are added one link at a
   time, each named by its Google title and removable, and are read together with the files (#2098).
2. **Data checks**: what will be skipped and why, and the mile scale fitted for this export (below).
3. **Review flags**: the flagged comments with the camping rule, land manager, club and nearest CSI site at each
   one, filters, a map and a mile strip. Ticks and unticks are the reviewer's corrections.
4. **Improve classifier**: how the rules score against the labels: the reviewer's corrections, plus every flag kept
   in a hide list they downloaded (#2097), since corrections alone are only the disagreements and score 0%.

**How it works** (the last item) explains the classifier's checks, with diagrams.

**Camping rules** (under the steps) shows ATC's 72 rows placed on the whole trail. Where rows overlap the
strictest wins, as ATC's page asks. The maintainer's rulings (Maine's treeline at 3,500 ft, Pennsylvania's game
lands, the White Mountain National Forest) are kept in the rules file beside ATC's own reading. Each span's ends
are stored as points on the trail, so a renumbered trail keeps them on the same ground. Review happens outside
the app, on the page's CSV download.

## How an export is placed on the trail

Nothing is fitted by hand. For each export, `app_support.fit_mile_scale` pairs the export's own Shelter and
Campsite waypoints (their FarOut miles) with OurHike's shelters and campsites of the same kind, and the pairs are
the anchors of a piecewise scale between FarOut's miles and OurHike's. Step 2 says how many anchors it found and
how far apart the two scales sit between them. On the sample export (New Jersey to Massachusetts) it finds 38
anchors, FarOut sitting −0.50 to +0.17 mi from OurHike. With fewer than two the miles are read as they are.

OurHike's shelters and campsites near the export's stretch are also the official sites the classifier measures
from (`Reference.sites_near`).

## Timings

`perf/e2e_timings.py --upload <export>` starts the app, drives one review in Chromium three times and writes a
table of how long each click takes, in the browser and on the server, to `out/e2e_timings.md`. On the sample
export (2026-12-10) every click in the review takes 0.13–0.32 s once the server has run once; the first step 3
of a fresh server takes about 1.2 s and the map 0.65–0.85 s. `SCREENER_TIMING=1 streamlit run app.py` prints
each rerun's time by section.

## Files

| File | What it is |
|---|---|
| `app.py` | The Streamlit script: the sidebar, the four steps and the rules page |
| `data_cache.py` | The four downloads, their update checks and the sidebar's status for each |
| `at_lands.py` | ATC's land managers placed on every 0.1 mi of the trail |
| `atc_rules.py` | ATC's camping-regulation rows: reading the page, placing the rows, precedence, re-anchoring |
| `csi.py` | ATC's Campsite Sustainability Index: the CSI site near a comment ("near", never "is") |
| `classifier.py`, `atc_export.py` | Reading the export and the text rules that flag a comment |
| `app_support.py`, `geo.py`, `look.py` | The run-time reference (official sites, the mile scale), the trail line, and the look |
| `run_classifier.py`, `evaluate.py` | The same pipeline from the command line, and scoring it against a labels file |
| `review_table/`, `rules_table/` | The two HTML table components; all outside text is written as text, never HTML |
| `research/atc_camping_rules.json` | Where each of ATC's rows applies and what its words decide: judgement only, no ATC prose |
| `tests/` | `pip install -r requirements-dev.txt` (pytest and ruff are only there), then `python -m pytest tests`, on invented data; CI runs them (`.github/workflows/club-tools-tests.yml`), as does `scripts/test.sh` |
| `perf/e2e_timings.py`, `perf/make_synthetic_export.py` | The end-to-end timing run above, and an invented export to run it on |
| `how_it_works/` | The "How it works" page: the classifier's checks in order with their trigger words, where a spot is placed, how the data comes together |
| `.claude/skills/screener-look/` | The look's design notes and `shoot.py`, which photographs each step |

## Not done yet

- **A better mile scale is measured but not applied.** User-created sites in ATC's campsite index whose names
  carry a FarOut mile are a second set of anchors. Added to the shelters, they cut the scale's error on held-out
  sites (5-fold, the sample export, 2026-12-10) from a median of 0.073 mi and a 90th percentile of 0.39 to 0.047
  and 0.22, which changes which comments sit within 0.1 mi of a CSI site. Left for a decision: it moves CSI
  matches the maintainer chose the method for.
- Lint is errors only (`ruff.toml`); the folder has no format check yet.
