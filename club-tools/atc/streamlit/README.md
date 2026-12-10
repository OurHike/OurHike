# Stealth Site Screener

A local Streamlit tool for the Appalachian Trail Conservancy (ATC). It reads an export of FarOut comments, flags
the ones that point hikers to stealth (unsanctioned) campsites, and lets one reviewer correct the result and
download a hide list for ATC. Issue #2092 is where it came into this repository.

**Nothing it reads or writes is committed.** The export, labels, classifier output and every download stay in
the gitignored folders listed in `.gitignore`. A commit here is a permanent publication, and ATC's campsite
index holds the user-created site locations that `pipeline/SOURCE_SURVEY.md` §3b says must not be published.

## Run

On your own computer (Python 3.11 or newer):

```bash
cd club-tools/atc/streamlit
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py                                    # http://localhost:8501, localhost only
```

The first start needs the internet for about three minutes (measured 2026-12-10: 183 s from an empty cache);
later starts check for updates in seconds and work offline on the saved copies.

## What it downloads, and when it updates

Into `cache/` beside `app.py` (or `$SCREENER_CACHE`). The sidebar's **DATA** block shows each one: green is up
to date, amber is a saved copy, red is not loaded.

| Sidebar row | From | Downloaded again when |
|---|---|---|
| OurHike trail data | data.ourhike.org, UA: trail, miles, shelters, campsites, clubs, elevation | a file's SHA-256 in `latest.json` changes |
| ATC land managers | ATC's `AT_Lands` layer (`ADMIN`), and Census TIGERweb state outlines | ATC's layer reports a new edit date |
| ATC camping rules | ATC's camping-regulations page, checked against `research/atc_camping_rules.json` | every start: a reworded row reads "Rule not confirmed" until the rules file is updated |
| ATC campsite index | ATC's Campsite Sustainability Index | ATC's layer reports a new edit date |

Only allowlisted fields are requested from ATC's layers; fields that can name a person are never asked for
(`at_lands.FIELDS`, `csi.FIELDS`).

## The four steps, and the rules page

1. **Upload & map** an export (CSV, Excel, or a shared Google Sheet).
2. **Data checks**: what will be skipped and why.
3. **Review flags**: the flagged comments with the camping rule, land manager, club and nearest CSI site at each
   one, filters, a map and a mile strip. Ticks and unticks are the reviewer's corrections.
4. **Improve classifier**: how the rules score against the labels.

**Camping rules** (under the steps) shows ATC's 72 rows placed on the whole trail. Where rows overlap the
strictest wins, as ATC's page asks. The maintainer's rulings (Maine's treeline at 3,500 ft, Pennsylvania's game
lands, the White Mountain National Forest) are kept in the rules file beside ATC's own reading. Each span's ends
are stored as points on the trail, so a renumbered trail keeps them on the same ground. Review happens outside
the app, on the page's CSV download.

## Files

| File | What it is |
|---|---|
| `app.py` | The Streamlit script: the sidebar, the four steps and the rules page |
| `data_cache.py` | The four downloads, their update checks and the sidebar's status for each |
| `at_lands.py` | ATC's land managers placed on every 0.1 mi of the trail |
| `atc_rules.py` | ATC's camping-regulation rows: reading the page, placing the rows, precedence, re-anchoring |
| `csi.py` | ATC's Campsite Sustainability Index: the CSI site near a comment ("near", never "is") |
| `classifier.py`, `atc_export.py`, `evaluate.py` | Reading the export and the text rules that flag a comment |
| `app_support.py`, `geo.py`, `look.py` | Reference data, the trail and its mile scale, and the look |
| `review_table/`, `rules_table/` | The two HTML table components; all outside text is written as text, never HTML |
| `research/atc_camping_rules.json` | Where each of ATC's rows applies and what its words decide: judgement only, no ATC prose |
| `tests/` | `python -m pytest tests` |
| `.claude/skills/screener-look/` | The look's design notes and `shoot.py`, which photographs each step |

## Not done yet

- The official-site list and the FarOut-to-OurHike mile scale are still read from a local `reference/`
  folder fitted on one export (New Jersey to Massachusetts). They are to be fitted at run time from whichever
  export is loaded, so any section of the trail works.
- The test suite is not yet in CI or `scripts/test.sh`, and there is no synthetic export fixture yet.
