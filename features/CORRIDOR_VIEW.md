# OurHike — The Corridor View (Feature Design Draft v1)

Companion to [POI_VISIBILITY.md](POI_VISIBILITY.md) (which owns the map *above* this doc's seam),
[MAP_OPTIONS.md](MAP_OPTIONS.md), [VOLUNTEERING.md](VOLUNTEERING.md),
[SAYING_THANKS.md](SAYING_THANKS.md), [SOURCE_REGISTRY.md](SOURCE_REGISTRY.md),
[EVENTING.md](EVENTING.md) and [../OurHikeValues.md](../OurHikeValues.md) #1.

Answers [#532 — Decide what the zoomed-out map shows instead of pins: cluster counts, or the
waypoint lanes](https://github.com/OurHike/OurHike/issues/532), and answers it with neither.

---

## The first map a hiker ever sees is an empty line

> **Partly fixed, 2026-08-15 (#603).** The dot rank drew all the way down
> (`POI_DOT_MIN_ZOOM = 0`), so the opening view carried a stipple of every waypoint on the trail
> rather than nothing, and the legend's sentence was corrected to match. **The club sections this
> doc argues for are still the subject it is missing** — dots are texture, not a subject, and
> nothing below answers itself. `CORRIDOR_BOUNDS` is untouched and the section below stands.
>
> **And answered, 2026-08-27 (#1135 — Decide what the opening map draws: every mapped trail, and
> no waypoints below the seam).** The subject this doc argued for having since arrived — the
> thirty clubs (#594), the highlights (#595) — the maintainer inverted #603's stopgap: the view
> below the seam is now **every organization's trails and no waypoints**. The A.T. draws with the
> whole network around it (a 255 KB overview of all 7,670 line-miles,
> `pipeline/export_nearby_trails.py`'s `write_overview`), and the dot rank stops at the pin seam
> with the pins. `features/mockups/opening-map.html` is the drawn record of the options and the
> measurements behind that call.
>
> **And narrowed, 2026-09-08 ([#1292](https://github.com/OurHike/OurHike/issues/1292) — Below
> the seam the map draws marks that read as waypoints; the opening camera should draw trail
> lines only).** The boundary ticks and the highlight marks (#858) came off the canvas: on the
> whole-corridor camera, with the line itself seconds late
> ([#1291](https://github.com/OurHike/OurHike/issues/1291)), they read as a chain of waypoints
> along the trail. Below the seam the map now draws trail lines only — the A.T., the network
> sketch, the unattributed grey runs, closure tape — and no point mark of any kind; ATC notices,
> serious warnings, workdays and dispute marks all start at the seam too. The highlight data, the
> sheet and the tap path stay in the code, reachable from no mark: whether highlights get a band
> above the seam or are retired is still the maintainer's to decide.

>
> **And reopened, 2026-09-18 ([#1585](https://github.com/OurHike/OurHike/issues/1585) — A
> hundred-mile resupply carry fits a phone at z8, and the map draws no waypoint until z9).**
> The dot rank is back at `POI_DOT_MIN_ZOOM = 0`, so this view carries the stipple again
> alongside the trails, the clubs and the highlights — and the pin seam moved to **7.5**, so
> this view now owns z0–z7.5 rather than z0–z8. What changed since #1135 is that its own
> objection had been answered by #1135 itself: the network's waypoints are drawn onto lines
> this view draws now, because it carries every organization's trails. What decided it is a
> safety rule rather than a density one — the maintainer's *"Don't auto hide the POIs ever"* —
> and the honest cost is the one #603's docstring already stated: "below the seam the map is a
> complete map of something else" is softer while a stipple of places is on it.

`CORRIDOR_BOUNDS` in [`App.tsx`](../client/src/App.tsx):240 opens the app on the whole 2,197-mile
corridor, which lands at **z4.87** on a phone — `fitBounds` over `[[-84.73, 34.2], [-68.3, 46.34]]`
on a 390 × 700 canvas with `FIT_PADDING = 24`, Web Mercator, measured 2026-08-19 (#598). It is
**width**-limited, which is why it is not tighter, and 55% of that screen carries nothing: the
corridor's trace occupies y 197–505 of 700 px. This doc said "near z4" until the number was taken. `POI_MIN_ZOOM = 9` means no waypoints. So the opening
screen is a thin line down fourteen states with nothing on it, and the legend says *Nothing on
this part of the map yet — pan or zoom out to see more*, which is false in both halves.

Every previous answer to this took the same shape: find something to draw **in place of the
waypoints that were deleted**. Count bubbles that expand on tap; the elevation ribbon's waypoint
lanes driven from the viewport instead of the GPS fix. Both are written up in
[POI_VISIBILITY.md](POI_VISIBILITY.md)'s history, and #532 exists to choose between them.

**Neither is what a zoomed-out map is for.** A hiker at a kitchen table looking at fourteen states
is not asking *how many privies are in Virginia*. A line of bubbles reading 312, 289, 410 down a
uniformly dense trail answers a question nobody has. The corridor view has a subject of its own,
and the waypoints are not it.

## The seam

[POI_VISIBILITY.md](POI_VISIBILITY.md) owns the number — **`POI_PIN_MIN_ZOOM = 9`**, chosen on one
criterion: a day's hike is 16–24 miles, the planning window is twice that so the day has ground
around it, and a phone map covers 50.9 miles at z9. Below it, this doc. Above it, that one.

**So this view owns z0–z8**, which on a phone runs from the whole corridor at about z4 down to a
screen holding roughly 57 × 102 miles — four days of walking. That is the range in which somebody
is choosing *where to go* rather than looking at where they are, which is the right span for a
screen about exploring.

**It was z12, then z10, before settling here on 2026-08-13**, and the corrections all ran the same
way: each earlier number handed this view more of the map than it should have had, on a criterion
that turned out to be about pin comfort rather than about what a hiker is doing.
[POI_VISIBILITY.md](POI_VISIBILITY.md)'s seam section records them.

The property that makes the split honest, and it is the whole reason this is a separate doc:
**below the seam the map is not an incomplete map of places. It is a complete map of something
else.** All thirty club sections, all of the stretches. Nothing sampled, nothing dropped, nothing
needing a caption that admits it. There is no visibility problem down here because visibility is
not the subject.

---

## What it carries

### 1. The thirty clubs — built 2026-08-13 ([#594](https://github.com/OurHike/OurHike/issues/594))

The A.T. is maintained by thirty clubs. Below the seam the trail draws as thirty named
stretches rather than one line, and tapping one says who looks after it — a question this app
already cares about in three other places ([VOLUNTEERING.md](VOLUNTEERING.md),
[SAYING_THANKS.md](SAYING_THANKS.md), the backend's `Club` and `MaintainerAssignment` models)
and has never been able to answer on the map.

**The source is not the one this section originally named**, and the change is worth recording
because the obvious layer was the worse one. This doc said to export `trail_club_sections` —
thirty polygons, registered since 2026-07-25 and read by nothing. Checking upstream first
turned up that **`centerline` already carries the club on every one of its 3,025 features**, in
`Trail_Club`, `Acronym` and `Reg_Acro`:

| | `centerline` | `trail_club_sections` |
|---|---|---|
| last edited | **2026-08-04** | 2024-08-15 |
| attribution sits on | the trail line → **exact mile ranges** | polygons → derived by point-in-polygon |
| already fetched | yes, and already exported | fetched, read by nothing |

**Both dates in that table are now published rather than measured by hand.** They were read
off the FeatureServer once, for this table, and lived only here and in a docstring — so the
club sheet could say *"Who maintains it: the ATC's trail centerline"* and could not finish the
sentence. `export_club_sections.py` now reads each layer's `dataLastEditDate` out of the raw
manifest `fetch_all.py` already writes, and publishes it under `source_edited`, keyed by layer.
A layer whose lookup failed upstream is absent rather than null, and a release that carries no
dates at all — every one before this — still renders the undated sentence rather than a gap.

So `export_club_sections.py` uses the centerline for **which stretch belongs to whom**, and the
polygon layer for **how a club's name is spelled** and its region. Fresh source decides the
fact; stale source decides only the wording. That split is what keeps ATC's two misspellings
(`Potomac Appalachain Trail Club`, `New York - New Jersey Trail Conference`) off a hiker's
screen while the attribution stays nine days old rather than two years.

**7 miles of trail have no club, and the app says so.** Those miles publish as
**unattributed** rather than being backfilled from the older polygons: a stretch the fresh
source cannot name should say so, not borrow a two-year-old answer and present it as current.
It was 40 miles until 2026-12-29, when 54 centerline features carrying a digit string turned
out to carry ATC's own code for the club, and `lib/club_sections.py` began decoding them.
The published stretches tile the trail exactly, Springer to Katahdin, so "not recorded" is
visibly different from "no trail here".

The measured output: **30 clubs, 2,197.5 miles tiled with no seams or overlaps** — GATC's 78
miles in Georgia at one end, MATC's 263 at the other, Randolph Mountain Club's 2.5 in the
Whites, and 7.0 miles unattributed across 12 runs (measured
2026-12-29 on ATC's live layers).

### 2. Stretches worth going to

The second half, and the one that makes the corridor view a thing to *explore* rather than a thing
to read: named stretches of trail — Roan Highlands, Franconia Ridge, McAfee Knob, Grayson
Highlands, Mahoosuc Notch — each with a mile range, a length, an ascent, a Naismith time, and a
reason it is named.

**The numbers cost nothing.** `export_elevation.py` already ships ~141,000 samples at 25 m
(0.87 MB gzipped, offline), `elevationGain.ts` computes confirmed ascent over any window with the
3 m dead band that keeps DEM noise out, and `naismith.ts` turns distance plus ascent into a
duration. A stretch is two mileposts; everything else is derived from artifacts already on the
phone.

**The list is the hard part, and "popular" is three different questions.**

---

## "Popular" is three questions, and the app should answer all three separately

The ask was *popular hikes*. The word hides three claims with completely different evidence behind
them, and the failure mode is blending them into one number that means none of them — which is
the same failure as the count that read zero.

So: **one record type, three bases, and the app never says "popular" flatly.** It says what it
knows and where it came from.

| basis | what it actually claims | evidence | when it ships |
|---|---|---|---|
| `named` | This stretch is well known | A curated in-repo list, each entry with a citation | v1 |
| `published` | ATC lists this as a hike | ATC's own day-hike material and the `communities` layer, through the pipeline | when the source is registered |
| `visited` | Hikers using this app sent something from here | Counted from reports, photos and thanks that already carry a mile | fills in over time; ships empty |

### `named` — curated, cited, and the only one that works on day one

Twenty or thirty entries in the repository, each carrying a source. Not a ranking, not a score: a
list of stretches that a reasonable person would agree are known, with the reason attached. It is
editorial, it says so, and it is the honest way to have something on the screen before there is
any data.

Cheap to be wrong about and cheap to fix, which is the argument for starting here rather than
waiting for either of the other two.

### `published` — ATC's, not ours

ATC publishes day-hike material and `communities` is already source [7] in `sources.json`. An
entry sourced this way is attributable to ATC rather than to us, which is strictly better than
`named` for the same stretch, and the two coexist: the same stretch can carry both bases, and the
stronger one is what the app cites.

This is ordinary [SOURCE_REGISTRY.md](SOURCE_REGISTRY.md) work — register the source, record its
freshness, publish with attribution — and it is not blocked on anything.

### `visited` — real, and it must not come from analytics

> **Built 2026-08-20 (#598), and by a third route this section did not consider.** The maintainer's
> rule: a stretch counts as walked when **two GPS fixes fall in it no more than half a mile apart**.
> As first specified that ran through event tracking, which is what rule 2 below forbids in as many
> words — so what shipped runs **on the phone, about the phone's own fixes**, and uploads nothing
> (`client/src/lib/walkedMiles.ts`).
>
> The half-mile gate is the mechanism: further apart than that and the pair could be a car, a
> shuttle, a hitch, or the app having been shut for a day, and claiming the ground between them
> would be a statement about somebody's legs that nothing observed.
>
> What is kept on the device is the **answer** — mile intervals, merged — and never the evidence: no
> coordinates, no timestamps, no ordering, so it cannot be replayed into a route down the corridor
> the way a fix log can. It says *"you have walked 12.4 mi of this section"* on the club sheet.
>
> **This is not the popularity count this section is about**, and does not become it. A number
> across hikers still needs everything below, and now also needs an explicit, dated decision about
> rule 2 — which has not been taken. The k = 25 floor, the coarse grain and the labelling rule all
> still stand for the day it is.

This is the one that could go badly, so the rule is worth stating before the feature is:

**Never from the eventing pipe.** [EVENTING.md](EVENTING.md)'s rule 2 is *"No geography, ever. No
coordinates, no mile, no segment id, no POI id, no region"*, and it is not a preference — it is
the finding [#252](https://github.com/OurHike/OurHike/issues/252) already paid for, that a stable
identifier next to a trail position and a time is a hiker's route down the corridor, recoverable
with `curl`. A popularity metric built on analytics is a machine for producing exactly that pair.

*2026-10-27: rule 2 was reversed for usage events (#1902, [EVENTING.md](EVENTING.md) §0). Every usage event now carries the phone's fix, sealed so no server can read it, plus a readable 0.1° square and a club. **This section's answer does not change with it.** Nobody has decided that a visited count may be built from those rows, and a count built from them would still be a popularity metric built on analytics. That decision is #596's to take, explicitly, not this note's to imply.*

**From the records that already exist, instead**, which is [EVENTING.md](EVENTING.md) §4's own
rule — *do not instrument what the server already knows*. A report carries a mile
([`report.py`](../backend/app/models/report.py):134) because a blowdown with no location is
useless; photos and thanks carry one for the same reason. These are things a hiker **chose to
publish**. Counting them is not new collection, and it survives an opt-out and a dropped queue,
which an event stream does not.

Three constraints on the output, and the first is borrowed rather than invented:

- **No published cell below k = 25**, [EVENTING.md](EVENTING.md) §6's suppression floor, applied
  at the query layer so the slice nobody thought about is covered too. A count of three is a
  description of three people.
- **Coarse grain.** A stretch, never a point and never a POI. The whole hazard is precision.
- **Labelled as what it is.** This measures *where hikers using this app sent something*, not
  where people hike. It is biased toward where the app has users, toward the kind of terrain that
  generates reports, and it lags. The app says the former; it must never imply the latter.

And it ships empty. On day one every stretch is `named`, and that is fine — a feature that fills
in as the app is used is a feature that improves without anybody shipping anything, which is rare
enough to be worth designing for.

### The rule that holds the three together

**No blended score.** No weighting `named` against `visited` into a single number, no sort order
that implies a ranking across bases. The three answer different questions and a hiker reading
"popular" deserves to know which one they are being told. `OurHikeValues.md` #1's warning about
prescriptive gamification is the same instinct pointed at a different feature: a leaderboard of
trail sections is exactly the thing that tells people there is a right way to hike.

---

## What this is instead of

#532 asked for a decision between two options and this is a refusal of both, so the reasons
belong here rather than in a commit message.

**Not cluster bubbles (#532 Option A).** They are a density map of a uniformly dense trail; they
break the tap path, since `poiTaps.ts` resolves to a `poi_id` that cluster features do not carry
and `getClusterExpansionZoom` is async; and they re-cluster on every zoom, so a group tapped at z5
and at z7 is two different things wearing one appearance. The deeper objection is the one at the
top of this doc: they answer *how many waypoints are hidden here*, which is only a question if
you have accepted hiding them. [POI_VISIBILITY.md](POI_VISIBILITY.md) stops hiding them.

**Not the waypoint lanes driven from the viewport (#532 Option B).** The lanes are good and the
idea was the strongest thing in the old design — but a 2,197-mile window collapses them into a
handful of pills reading in the hundreds, and it puts a second, differently-derived window beside
the elevation ribbon's when [../WIREFRAMES.md](../WIREFRAMES.md) §1.3–1.4's whole point is that
the two agree about what stretch they are showing. The lanes stay what they are.

**Not a trip planner.** [HIKE_PLANNING.md](HIKE_PLANNING.md) and [SEGMENTS.md](SEGMENTS.md) own
planning and are v2. This is a map that shows what is out there; the moment it starts holding a
route someone is building, it is that feature and should be built there.

---

## Data model

Two published artifacts, both small, both offline-first like everything else here.

**Club sections.** The exported `trail_club_sections` geometry plus, per club, its name, its mile
range, and the source date it came from. Thirty features. The backend already holds `Club` and
`MaintainerAssignment` for the *authoritative* answer used when a thanks is resolved
([`maintainerLookup.ts`](../client/src/lib/maintainerLookup.ts) is the client's half); this is the
map's copy for drawing and for working offline, and where the two disagree the backend is right.

**Stretches — renamed `Highlight`, 2026-08-19 (#598).** The word `stretch` belongs to the ~50-mile
offline download unit `pipeline/cut_cells.py` cuts (#552, decided 2026-08-25, after this doc was
written), and the maintainer's call is that nothing else reuses it. Two further decisions taken with
it: a **Highlight is its own entity**, not a property of a trail, and it **may cross trails** — so
the mile range moves down a level into an ordered list of legs, since a mile only means something
relative to one trail ([NEARBY_TRAILS.md](NEARBY_TRAILS.md): switching trails swaps the mile frame).
`naismith.ts` already exports `naismithMinutes` separately for exactly this, so legs sum unrounded
and the ≈ happens once. The `named` list is seeded **one per maintaining club, about thirty** — not
per state, which is meaningless where the trail hopscotches between them, and clubs are the unit
that maps to volunteering.

```
Highlight
  id                  stable, minted once - referenceable across trails
  name
  legs: [ { trail_id, start_mile, end_mile } ]   ordered; one for a simple highlight
```

The shape this doc originally gave, kept for the record:

```
Stretch
  id                  stable, minted in the pipeline - a stretch is referenceable
  name
  start_mile, end_mile
  bases: [ named | published | visited ]   - one or more, never blended
  citation per basis                       - who says so, and when
  visited_count                            - suppressed below k=25, absent otherwise
```

Length, ascent, descent and Naismith time are **not** stored. They are derived on the phone from
the elevation profile it already has, which keeps one number in one place and means a better
profile improves every stretch without a republish.

No new preference keys.

---

## Open questions (for you, not decided here)

- ~~**Thirty clubs or thirty-five.**~~ **Answered 2026-08-13 — thirty, and the two sources never
  disagreed.** `AT_ClubMap`'s 35 points are 35 *label* points for the same 30 clubs: four clubs
  maintain discontiguous trail and get a point each, and one appears under both a correct and a
  typo'd spelling (`Outdoor Club of Virginina Tech`). Randolph Mountain Club has its own polygon
  in the 30-layer, so [`pipeline/SOURCE_SURVEY.md`](../pipeline/SOURCE_SURVEY.md)'s claim that it
  was "folded elsewhere" was wrong; that entry is corrected, and §3e there is the full finding.
  The question turned out to matter less than it looked, because neither layer supplies the
  attribution now — the centerline does.
- **How many `named` stretches, and who writes them.** Twenty is a screen; two hundred is a
  gazetteer and a maintenance burden. And an editorial list in a repository is a thing somebody
  has to own.
- **Whether a club section is tappable below the seam only.** Above the seam it would be a
  polygon over a map a hiker is navigating by, which is clutter; but "who maintains where I am
  standing" is a good question at any zoom, and the status strip or the attribution line may be
  the better home for it there.
- **Whether `visited` should count *downloads* too.** A map package downloaded from R2 is a
  server-side record ([EVENTING.md](EVENTING.md) §4 lists it), it is geographic by construction,
  and it is arguably a better signal of intent than a report is — a hiker downloads a sheet before
  going, and reports only if something is wrong. It is also the one that most needs the k floor.
- **What the corridor view does with a hiker who has a GPS fix.** Opening on the whole trail is
  right for planning at home and wrong for someone standing on it. `cameraMemory.ts` already
  decides this; the corridor view should not re-decide it.
- **Whether this is v1.** #532 is labelled `research` and deliberately did not assume its build
  falls inside v1. The club sections are cheap enough to argue for; the `visited` basis plainly is
  not, and ships empty regardless.
