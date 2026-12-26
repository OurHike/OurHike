"""Write the dbt base and staging models of every club notice source the extract declares.

    python generate_notice_models.py           # write every file below
    python generate_notice_models.py --check   # exit 1, naming each file, where what is on disk differs

One base and staging model per source, generated from its reader's shape,
each keyed and deduped. Its output is not committed:
every place that parses the dbt project runs it first, through
generate_dbt.py, so a source registered in extract/ is staged by the next run.
tests/test_generated_notice_models.py fails when the tree on disk is not what
it writes.

WHAT IT READS, and nothing else: the extract's own declarations
(extract/_contract.py's discover(), every `closures` and `warnings` resource of
every club folder and _shared/ folder), each resource's sources.json row
(its `id_field`, title and notes), and two reviewed seeds:
dbt/seeds/notice_source_fields.csv, which names an ArcGIS layer's title,
status, date and link fields (the one reader whose fields differ per layer),
or for a title or a category carries words in single quotes where the
layer's field holds only a code (LITERAL_ROLES), and records the layer's own
name as its service publishes it (`layer_title`, staged as a constant), and
nothing else. Every
other reader's shape is its own, fixed in READERS below from the module that
lands it. So a new FeedNotices, PageNotice or WordpressPosts source is staged
by re-running this, with nothing to edit.

ONE EXCEPTION TO A FIXED SHAPE: a source whose rows carry its status in
fields of the site's own, beyond the reader's shape. The Great Allegheny
Passage's trail alerts are WordPress posts whose status and visibility are
Advanced Custom Fields, in the post's `acf` object (its sources.json notes,
read 2026-10-09), and the maintainer chose to read them (poll of
2026-10-11). Such a source has a notice_source_fields.csv row
too, naming each of those fields as READERS names one (`acf.$.status`), and
a role its row names replaces the reader's for that source alone (_roles());
every role it leaves empty keeps the reader's.
tests/test_generated_notice_models.py holds every field such a row names to
the source's fixture rows, whose field names are the live ones.

WHAT IT WRITES, per notice source (club folder C, raw table raw_C__K):
- models/staging/C/notices/base/base_C__K.sql: every column, keyed and
  deduped, the geometry cast; nothing filtered or joined. The
  raw table is read through notice_raw_table(), which reads an empty table
  of the same key columns where the raw table does not exist, because a
  conditions leg withdraws an unreadable table (extract/_warehouse.py) and
  takes on ten new tables a run (extract/_run.py's NEW_TABLES_PER_LEG_RUN):
  one missing table must not stop every club's closures from building.
- models/staging/C/notices/stg_C__K.sql: the notice shape every club notice
  shares (int_closures__club_notices_unioned), read by name out of the row's
  JSON so that a field the layer renames reads as null rather than failing
  the build. Only facts cross: the id, title, category, status, the dates,
  the link, a place name and the source's own geometry. Prose stays in base
  and int_warnings__notice_wording_unioned collects it so a
  test can tell if any of it reaches a mart. TWO PROSE FIELDS CROSS, AND
  ONLY TO BE READ (PROSE_ROLES): a source whose notice_source_fields.csv row
  names a `narrative` stages it, because a closure is read by its
  own words and IDPR's orders say what they bar only there, and one that
  names a `season` stages it, because COTREX states the period its closures
  recur in only there. Neither is ever a
  fact (_fact_columns()), so the wording union still collects them and the
  leak test still fails a mart that carries one; int_closures__club_notices
  reads them and passes them on to nothing.
- the three YAML files beside them, and per club its sources block. Each
  source's freshness reads the extract's run log
  (macros/last_read_or_confirmed_at.sql: when the extract last read it or
  confirmed it unchanged, never `_loaded_at`, which a FRESH check leaves at
  the last load) and errors after FRESHNESS_HOURS for its cadence, 24 hours
  for an hourly source; one that reaches no hiker only warns.
  The one monthly notice source warns and errors after make_dbt_staging.py's
  MONTHLY_FRESHNESS_DAYS, as every monthly source does.
  Each the notices legs read is tagged NOTICES_JOB_TAG, which
  publish-conditions.yml's freshness step selects after it has published, and
  a PDF notice is tagged PDF_NOTICE_TAG as well, which CI's two freshness
  commands leave out (is_pdf_notice()).
- Elementary's checks, each at warn and tagged
  `elementary_check`, which build_marts.py runs after the writers in CI's
  fixture build (on a pull request, only those its change reaches, decision
  111) and, for the hourly lane, in a run of their own after its build has
  published (HOURLY_LANE_CHECKS; check-conditions.yml):
  every raw table's from make_dbt_staging.py's raw_table_checks(). No staging
  model carries Elementary's event freshness any more: how long since a club
  last edited a notice is no measure of whether OurHike read it (decision
  203; make_dbt_staging.py's raw_table_checks() says what it flagged).
And once: dbt/seeds/notice_readers.csv (every closures and warnings resource,
hand-staged ones included: its key, club, type, reader, listing and raw
table), and the two unions, int_closures__club_notices_unioned and
int_warnings__notice_wording_unioned.

WHAT IT SKIPS: a raw table a hand-written sources block already declares
(ATC's, NYNJTC's, NYS Parks' closures, OurHike's own, NWS's): those have
their own models, which the closures family reads branch by branch.

A STEWARD'S OWN AREAS ARE NOT NOTICES. dbt/seeds/notice_steward_areas.csv
names, for a notice source whose points sit inside its steward's own areas,
the layer of those areas: int_closures__club_notices' rule 4 places such a
point by the one area it lies inside (the maintainer's poll of
2026-10-11: "a status point inside exactly one of its steward's own areas
takes that area"). Each such layer is a closures or warnings resource of the
steward's own folder, so that a notices leg reads it and the hourly build
that places the points holds it (area_sources() says why), but it is no
notice: it joins neither union nor the readers seed. It gets a base model
keyed `area_key`, always a table, and a staging model in the areas shape
(render_area_stg(): the key, the layer's own id and its own outline), in its
club's notices/ folder beside the notices, and one more union,
int_closures__steward_areas_unioned, which int_closures__steward_areas reads.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# The four shapes the published docs site may not carry (WKT with a number,
# GeoJSON coordinates, a lat/lon value, a decimal pair): a registry note
# quoted into a model's comment or description is published there.
from check_docs_site import SHAPES as DOCS_SITE_SHAPES

# Elementary's checks on a raw table, the freshness every source reads from the run log, and how a registry note
# is quoted: one home for both generators.
from make_dbt_staging import LOADED_AT_QUERY, MONTHLY_FRESHNESS_DAYS, raw_table_checks, registry_words

PIPELINE_DIR = Path(__file__).resolve().parent
DBT_DIR = PIPELINE_DIR / "dbt"
STAGING_DIR = DBT_DIR / "models" / "staging"
CLOSURES_DIR = DBT_DIR / "models" / "intermediate" / "closures"
WARNINGS_DIR = DBT_DIR / "models" / "intermediate" / "warnings"
SEEDS_DIR = DBT_DIR / "seeds"
FIELDS_SEED = SEEDS_DIR / "notice_source_fields.csv"
READERS_SEED = SEEDS_DIR / "notice_readers.csv"
#: THE ISSUER OF A COMPILED LAYER'S ROWS (rule 21): where a publisher compiles other agencies' orders and
#: each row names the agency that issued it, the field that names it, staged as `issuer` on that source alone (a
#: source with no row stages no such column, which the unions read as null). int_closures__club_notices shows the
#: label this seed gives a coded value, and the phone's sheet reads "<issuer> order, via <publisher>".
ISSUERS_SEED = SEEDS_DIR / "notice_issuers.csv"
#: Where each club folder's organization type is recorded (stewards_kinds()).
TRAIL_ORGS = PIPELINE_DIR / "reference" / "trail_orgs.json"
#: trail_orgs.json's `type`s that are a club: an organization of hikers that
#: maintains its trails. Every other type there (federal, state_agency,
#: state_clearinghouse, and county_agency since 2026-10-11, for Maricopa County
#: Parks) is an agency, and so is a notice folder trail_orgs.json
#: has no row for: the folder contract makes a club folder of every
#: trail_orgs.json row but its umbrellas, route-only trails and aggregators
#: (the dlt skill, "The folder contract"), so a folder outside it is one of
#: extract/_shared/'s land managers, ma_dcr and nifc among them (measured
#: 2026-10-04: 19 such notice folders, every one under extract/_shared/).
CLUB_TYPES = frozenset({"at_club", "land_trust", "nht_org", "nst_org", "regional_nonprofit"})
UNION_MODEL = CLOSURES_DIR / "int_closures__club_notices_unioned.sql"
UNION_YML = CLOSURES_DIR / "_closures__club_notices_unioned.yml"
#: The reviewed link from a notice source to its steward's own areas layer (the module docstring, A STEWARD'S OWN
#: AREAS ARE NOT NOTICES), and the union of every such layer's staged areas.
AREAS_SEED = SEEDS_DIR / "notice_steward_areas.csv"
AREAS_UNION_MODEL = CLOSURES_DIR / "int_closures__steward_areas_unioned.sql"
AREAS_UNION_YML = CLOSURES_DIR / "_closures__steward_areas_unioned.yml"
WORDING_MODEL = WARNINGS_DIR / "int_warnings__notice_wording_unioned.sql"
WORDING_YML = WARNINGS_DIR / "_warnings__notice_wording_unioned.yml"
#: The region box each generated notice source's closed and alert areas are held to (render_regions()).
REGIONS_MACRO = DBT_DIR / "macros" / "generated_notice_regions.sql"
#: The widest box macros/lands_outside_its_region.sql draws that still catches a swapped United States point, as
#: make_dbt_staging.py's DEFAULT_REGION is for the generated layers. Before it a notice source fell to the macro's
#: `eastern`: soak run 525 (publish-conditions.yml 37216623795), the first to read real club notices, failed
#: closures_areas_land_in_the_region_their_source_publishes_in on 148 closures and the warnings' test on 22, from
#: clubs west of lon -90 among the 163 that pass the gate (Reasoned: which sources, the log did not say).
#: @unvalidated as a fit: a source's narrowest box is what its areas' vertices on a live build show.
NOTICE_REGION = "us_and_territories"
#: Branches per part of each union. Measured 2026-10-04 on 3df39f10's fixtures: the wording union's 264
#: branches as one query stalled on DuckDB 1.5.4, the build dbt 2.0.6's ADBC driver bundles (a dbt build that
#: finished neither union in 20 minutes; in Python, 258 branches stalled on 1 run in 3 and 264 on 1 in 1,
#: while 250 ran 3 of 3 and 230, 180 and 100 ran 4 of 4, each in about a second). DuckDB 1.5.5 ran all 264, 8
#: runs of 8, and so did 1.5.4 on one thread. So each union is built in parts of at most this many branches,
#: each its own table, and the named union reads the parts. 64 is a quarter of where the stalls began: one
#: 64-source wording part ran 10 of 10 on 1.5.4, and dbt built the ten parts and both unions 3 times of 3, in
#: about 35 s each. @unvalidated as a bound, not a cause found: what settles it is the driver's DuckDB moving
#: past 1.5.4.
UNION_PART_SIZE = 64
NOTICE_TYPES = ("closures", "warnings")
#: Written on the first line of every file this writes, so the next run knows its own output from a person's.
MARKER = "GENERATED by pipeline/generate_notice_models.py"
#: The roles a notice's fields fill, in the staged column order. `link` and `locality` are text as the source states them.
#: `site_type` is the source's own field naming what kind of place a row is (USFS's recreation sites' markeractivity:
#: Campground Camping, Trailhead, Day Hiking), which the site rule reads (the maintainer's poll of
#: 2026-10-15) and which never replaces the category a row shows. `season` is the source's own words
#: for a period its closures recur in every year (COTREX's Closure_Period, 'December 1 - April 30'), which
#: int_closures__club_notices' rule 1 reads once a row's own end has passed.
ROLES = (
    "title",
    "category",
    "status",
    "starts",
    "ends",
    "rescinded",
    "edited",
    "link",
    "locality",
    "narrative",
    "site_type",
    "season",
)
DATE_ROLES = frozenset({"starts", "ends", "rescinded", "edited"})
#: THE TWO ROLES THAT ARE PROSE, NOT FACTS. `narrative`: the source's own wording of what a notice bars, which
#: seeds/notice_words.csv reads (the maintainer's poll of 2026-10-14, "Do by their own words").
#: IDPR's emergency route closures say that an order bars motorized use alone, or every use, only in their Narrative
#: (read live 2026-10-14: 4 of the 5 motorized-only orders say so nowhere else). `season`: the source's own words for
#: the period a closure recurs in, which COTREX writes as a sentence as often as a range ('December 1 - April 15. May
#: be extended to April 30', read live 2026-10-15). int_closures__club_notices reads both and outputs none of either;
#: _fact_columns() leaves them out, so int_warnings__notice_wording_unioned still collects them as wording and
#: int_warnings__wording_leaks still holds a source whose mart rows carry one.
PROSE_ROLES = frozenset({"narrative", "season"})
#: The roles notice_source_fields.csv may fill with words of its own, written in single quotes, where a layer's only
#: field for the role holds a code a hiker cannot read: the maintainer's poll of 2026-10-06 titles CPW's
#: conflict areas so, where ACTIVITYCO reads BBHCA or MLHCA. Every row of the layer carries the same words. A status,
#: a date, a link or a place is the source's own or nothing: words OurHike supplied there would be a claim in the
#: source's voice that the source never made.
LITERAL_ROLES = frozenset({"title", "category"})
#: ArcGIS's server row ids. Never one of these alone, so the geometry joins them in the key.
SERVER_ROW_IDS = frozenset({"objectid", "objectid_1", "fid", "oid"})
#: THE SOURCES WHOSE BASE MODEL IS A TABLE, where every other one is a view. Each holds large polygons and keys them
#: by their full text (geometry_key), and a view computes that key again for every test and union that reads it. The
#: unique tests on the keys of three of them were three of hourly UA run 538's five slowest nodes: 24.44 s (BAER),
#: 22.86 s (Utah FFSL) and 21.56 s (R04's forest orders), read from that run's log in the review of PR #1805 — dlt →
#: dbt re-platform as one go/no-go change, 2026-10-05. NIFC's current perimeters, the fourth, held 112 rows and
#: 134,230 vertices that day (the same review). As a table the key is computed once a build. The fixtures' rows are too
#: small to show a saving (the four base and staging models and their 16 tests, one thread, summed to 2.50 to 2.94 s as
#: views and 2.67 to 2.97 s as tables, three runs each, measured 2026-10-05). On real polygons, hourly UA run 566
#: (publish-conditions.yml 37423237517, 2026-10-06) built the three tables in 16.75, 18.66 and 17.58 s and ran their
#: base models' unique and not_null tests in under 0.1 s each, where run 538's six took 14.88 to 24.44 s each (Measured
#: from the two logs). @unvalidated as a saving on the build step's own time, which was 182 s in both runs: dbt runs
#: these nodes beside others, so node time saved need not shorten the step.
TABLE_BASES = frozenset(
    {"usfs_baer_assessments", "usfs_r04_forest_orders", "nifc_wfigs_current_perimeters", "utah_ffsl_fire_restrictions"}
)
#: HOW LONG A NOTICE SOURCE MAY GO UNREAD BEFORE dbt's SOURCE FRESHNESS WARNS, AND THEN ERRORS, in hours, by cadence:
#: the maintainer's poll of 2026-10-07, "Red after 24h. But this should be Red in the data source
#: freshness feature of dbt. Not blocking a datasource pipeline". Unread means neither read nor confirmed unchanged,
#: which macros/last_read_or_confirmed_at.sql measures from the extract's run log, because a FRESH check leaves
#: `_loaded_at` at the last load.
#: - hourly: 24 to error is the maintainer's number. 12 to warn is half of it, @unvalidated as a useful early signal:
#:   at the notices job's declared 4 hours (extract-notices.yml's cron) it is about three runs in a row that neither
#:   read nor confirmed the source, past the one or two the extract's own warning already names. But #1346 — Every
#:   cron in this repository fires about five times a day, whatever it declares, so how often a healthy source
#:   passes 12 hours is what a few weeks of publish-conditions.yml's freshness step would show.
#: - daily: each is 24 more, Reasoned. extract/_run.py's due() leaves a daily resource out until its last good check
#:   is DUE_AFTER["daily"] (24 h) old, and a run that leaves it out writes no row, so a healthy daily source is up to
#:   a day and a notices run past its last row by design; its 24 hours unread then count from when it fell due.
#: A source whose sources.json row says reaches_hikers false warns at these hours too, and errors only after
#: UNSHIPPED_ERROR_DAYS: extract/_run.py's quiet_refusals() keeps its refusal from failing the extract run, and nothing
#: a hiker sees waits on it. tests/test_notice_source_freshness.py holds the daily row to the hourly one plus
#: DUE_AFTER, and the conditions job's hand-written sources to these.
FRESHNESS_HOURS = {"hourly": (12, 24), "daily": (36, 48)}
#: WHEN A NOTICE SOURCE NO HIKER SEES (sources.json's reaches_hikers false) TURNS RED, in days. Every test has both a warning and an
#: error threshold (the maintainer, 2026-10-15), so these sources warn first and then error. A week is long enough not to redden the
#: hourly run for a host's bad day on a source nobody is shown, and short enough that a reader that stopped working
#: shows red within the week, before the source is reviewed into shipping. @unvalidated: settled by how often a
#: healthy unshipped source passes a week unread, from publish-conditions.yml's freshness step over a month.
UNSHIPPED_ERROR_DAYS = 7
#: NWS's active alerts, which the hourly conditions leg reads (nws/_nws__sources.yml, hand-written): red after 2 hours
#: unread, the maintainer's poll of 2026-10-07 ("Both, NWS red after 2 h"), and a warning at half that,
#: as FRESHNESS_HOURS grades its own. A severe thunderstorm warning mostly lasts under 4 hours (Reasoned).
NWS_FRESHNESS_HOURS = (1, 2)
#: The tag publish-conditions.yml's freshness step selects the notices job's sources by: every generated source the
#: notices legs read (extract/_run.py's job_of()), whose run log reaches the hourly warehouse only with a served copy.
NOTICES_JOB_TAG = "notices_job"
#: The tag CI's two `dbt source freshness` commands leave out with `--exclude tag:pdf_notice` (pipeline-tests.yml's dbt
#: job and scripts/test.sh's dbt suite): every PDF notice (is_pdf_notice()). Fixture mode lands no PDF, so in CI each
#: would read as never read and turn red. Production measures them like any other notice source: the notices job
#: installs requirements-extract.txt, which pins pypdf, and publish-conditions.yml's freshness step selects
#: tag:notices_job with no exclude. Until 2026-10-09 a PDF notice carried no freshness instead, and dbt 2.0.6 leaves a
#: source with no thresholds out of `source freshness` without a word (measured that day: publish-conditions.yml's
#: selection measured 295 sources and none of the four PDFs, tests/test_dbt_notice_source_freshness_runs.py), so a
#: PDF the extract stopped reading kept publishing its last table and nothing turned red.
PDF_NOTICE_TAG = "pdf_notice"


@dataclass(frozen=True)
class Reader:
    """How one extract reader's rows are staged: its key columns, its roles and whether it lands a geometry.

    `roles` maps a role to the raw column (dlt's lowercased name) or `column.$path` for a value inside a
    JSON column; an ArcGIS layer's come from the fields seed instead. `listing` is `window` for a reader
    whose answer is the newest items rather than the whole list (extract/_notices.py's FeedNotices).
    `category_holds` says what its category holds, `status` or `reason`, as the fields seed's column of the
    same name does for a layer (seeds/_notices__seeds.yml has the standard: never a class code).
    `geometry_in_key` joins the geometry to `key` for a reader whose source gives two different places the same key
    columns, as _uses_geometry_in_key() already does for a layer keyed on a server row id.
    """

    name: str
    spatial: bool
    listing: str = "full"
    key: tuple[str, ...] = ()
    roles: dict = field(default_factory=dict)
    lists: frozenset = frozenset()
    why: str = ""
    category_holds: str = ""
    geometry_in_key: bool = False


#: Every reader a closures or warnings resource may use, by class name. A resource of a class not here stops
#: the generator, so a new reader is staged on purpose. Each shape is the reader's own column_hints().
READERS = {
    "ArcgisLayer": Reader(
        "arcgis_layer",
        spatial=True,
        why="extract/_kinds.py's ArcgisLayer: every field the layer lists but its person fields, and a GeoJSON geometry",
    ),
    "FeedNotices": Reader(
        "feed_notices",
        spatial=False,
        listing="window",
        key=("item_id",),
        roles={"title": "title", "category": "categories", "starts": "published", "edited": "updated", "link": "link"},
        lists=frozenset({"categories"}),
        why="extract/_notices.py's FEED_COLUMNS: an RSS or Atom item's id, title, link, its own dates and categories",
        category_holds="status",
    ),
    "PageNotice": Reader(
        "page_notice",
        spatial=False,
        key=("url",),
        roles={"title": "title", "edited": "date", "link": "url"},
        why="extract/_notices.py's PAGE_COLUMNS: one notice a page, its title, its own stated date and the link",
    ),
    "WordpressPosts": Reader(
        "wordpress_posts",
        spatial=False,
        key=("id",),
        roles={"title": "title.$.rendered", "edited": "modified_gmt", "link": "link"},
        why="extract/_kinds.py's WordpressPosts: a post as WordPress serves it, `content` and `excerpt` left in base",
    ),
    "NpsAlerts": Reader(
        "nps_alerts",
        spatial=False,
        key=("id",),
        roles={"title": "title", "category": "category", "edited": "lastindexeddate", "link": "url", "locality": "parkcode"},
        why="extract/_json_apis.py's NPS_ALERT_TEXT; `description` is NPS's wording and stays in base",
        category_holds="status",
    ),
    "NpsRoadEvents": Reader(
        "nps_road_events",
        spatial=True,
        key=("id",),
        roles={
            "title": "core_details.$.name",
            "category": "core_details.$.event_type",
            "status": "vehicle_impact",
            "starts": "start_date",
            "ends": "end_date",
            "edited": "core_details.$.update_date",
            "locality": "data_source_organization",
        },
        why="extract/_json_apis.py's NpsRoadEvents: a WZDx 4.1 event with its line",
        category_holds="status",
    ),
    "DcnrParkAdvisories": Reader(
        "dcnr_park_advisories",
        spatial=False,
        key=("advisory_key",),
        roles={"status": "isalert", "locality": "park_id"},
        why="extract/_json_apis.py's DcnrParkAdvisories: an advisory is {IsAlert, Message} and nothing else, so it has no title",
    ),
    "UsgsElevatedVolcanoes": Reader(
        "usgs_elevated_volcanoes",
        spatial=False,
        key=("vnum",),
        roles={
            "title": "volcano_name",
            "category": "alert_level",
            "status": "color_code",
            "edited": "sent_utc",
            "link": "notice_url",
            "locality": "obs_abbr",
        },
        why="extract/_json_apis.py's USGS_VOLCANO_TEXT; `notice_data` is USGS's wording and stays in base",
        category_holds="status",
    ),
    "MediawikiAnnouncements": Reader(
        "mediawiki_announcements",
        spatial=False,
        key=("pageid",),
        roles={"title": "title", "edited": "touched", "link": "fullurl"},
        why="extract/_json_apis.py's MEDIAWIKI_PAGE_TEXT; `content` is the club's wikitext and stays in base",
    ),
    "SheetCsvSegments": Reader(
        "sheet_csv_segments",
        spatial=False,
        key=("table_title", "sect", "begin_mile", "end_mile"),
        roles={"title": "sect", "category": "table_title", "edited": "report_date", "locality": "ranger_district"},
        why="extract/_json_apis.py's SHEET_COLUMNS; `description` and `comments` are the club's wording and stay in base",
        category_holds="status",
    ),
    "MyMapsPlacemarks": Reader(
        "mymaps_placemarks",
        spatial=True,
        key=("folder", "name"),
        roles={"title": "name", "category": "folder"},
        why="extract/_json_apis.py's MyMapsPlacemarks; `description` is the map's own text and stays in base",
        category_holds="status",
        # A map's owner may give two lines in one folder one name, and FMST's did: two 'Road Detour' lines of different
        # lengths, which (folder, name) alone keyed as one row and duplicates_are_exact refused every hour (#2118,
        # read 2026-12-24). KML gives no placemark id, and `placemark_index` is a place in the file, not an identity.
        geometry_in_key=True,
    ),
}
#: Readers whose tables are not notices on their own: a WordPress site's place terms are a lookup the posts
#: resolve against (extract/_kinds.py's WordpressTerms), staged with their posts by hand where one is used.
NOT_NOTICES = frozenset({"WordpressTerms"})


def _normalize(name: str) -> str:
    """dlt's name for a column: sql_ci_v1, the convention .dlt/config.toml and extract/_run.py set."""
    from dlt.common.normalizers.naming.sql_ci_v1 import NamingConvention

    return NamingConvention().normalize_identifier(name)


def _column(spec: str) -> tuple[str, str | None]:
    """(the raw column, the JSON path inside it or None) for a role's field, `column` or `column.$path`."""
    column, _, path = spec.partition(".$")
    return _normalize(column), ("$" + path) if path else None


def _sql_string(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _literal(spec: str) -> str | None:
    """The words of a seed value written in single quotes (LITERAL_ROLES), or None where the value names a field."""
    if len(spec) >= 2 and spec.startswith("'") and spec.endswith("'"):
        return spec[1:-1]
    return None


def _registry() -> dict[str, dict]:
    return {row["key"]: row for row in json.loads((PIPELINE_DIR / "sources.json").read_text())["sources"]}


def _fields_seed() -> dict[str, dict]:
    with FIELDS_SEED.open(newline="") as handle:
        fields = {row["source_key"]: row for row in csv.DictReader(handle)}
    with ISSUERS_SEED.open(newline="") as handle:
        for row in csv.DictReader(handle):
            fields.setdefault(row["source_key"], {"source_key": row["source_key"]})["issuer"] = row["field"]
    return fields


def hand_staged_tables(root: Path = STAGING_DIR) -> set[str]:
    """Every raw table a sources block this generator did not write declares."""
    tables = set()
    for path in root.rglob("_*__sources.yml"):
        text = path.read_text()
        if MARKER in text.splitlines()[0]:
            continue
        for source in (yaml.safe_load(text) or {}).get("sources") or []:
            tables.update(table["name"] for table in source.get("tables") or [])
    return tables


@dataclass(frozen=True)
class NoticeSource:
    """One closures or warnings resource, as this generator stages it."""

    club: str
    type: str
    key: str
    table: str
    reader_class: str
    cadence: str
    hand_staged: bool
    entry: dict | None

    @property
    def reader(self) -> Reader:
        return READERS[self.reader_class]

    @property
    def stem(self) -> str:
        """The raw table's name without `raw_<club>__`: the models' second half."""
        return self.table.removeprefix(f"raw_{self.club}__")

    @property
    def base_model(self) -> str:
        return f"base_{self.club}__{self.stem}"

    @property
    def stg_model(self) -> str:
        return f"stg_{self.club}__{self.stem}"

    @property
    def folder(self) -> Path:
        return STAGING_DIR / self.club / "notices"


def area_layer_keys() -> set[str]:
    """Every layer seeds/notice_steward_areas.csv names as a steward's own areas: its `areas_source_key` column."""
    with AREAS_SEED.open(newline="") as handle:
        return {row["areas_source_key"] for row in csv.DictReader(handle)}


def notice_sources() -> list[NoticeSource]:
    """Every closures and warnings resource the extract declares, in discover()'s order, each table once, but a layer
    seeds/notice_steward_areas.csv names as a steward's own areas, which is no notice (area_sources())."""
    areas = area_layer_keys()
    return [source for source in _declared_sources() if source.key not in areas]


def area_sources() -> list[NoticeSource]:
    """Every layer seeds/notice_steward_areas.csv names as a steward's own areas, in discover()'s order.

    EACH RIDES A NOTICES LEG, because the build that places the notices is the
    hourly one, and its warehouse holds a conditions leg's tables and a
    notices leg's served copy, never the monthly store
    (publish-conditions.yml; review finding ARC-1 of PR #1805 — dlt → dbt
    re-platform as one go/no-go change, which the last test of
    tests/test_generated_notice_models.py holds for the notices). So the
    layer must be a resource of a closures.py or warnings.py, whose type
    puts it on the hourly lane, and its file may slow it to daily
    (extract/_run.py's DUE_AFTER), which still rides that lane. A seed row
    naming anything else stops this run, as does a layer that is not an
    ArcGIS layer (an area is a polygon with an id of its own) or one a hand
    written sources block stages.
    """
    keys = area_layer_keys()
    found = [source for source in _declared_sources() if source.key in keys]
    if missing := sorted(keys - {source.key for source in found}):
        raise SystemExit(
            f"{AREAS_SEED.relative_to(PIPELINE_DIR)} names {missing} as a steward's areas, which no closures.py or "
            "warnings.py declares: declare the layer in its steward's folder, so a notices leg reads it"
        )
    for source in found:
        if source.reader_class != "ArcgisLayer" or source.hand_staged:
            raise SystemExit(
                f"{source.key}: a steward's areas layer is a generated ArcGIS layer, and this is "
                f"{'hand-staged' if source.hand_staged else 'a ' + source.reader_class}"
            )
    return found


def _declared_sources() -> list[NoticeSource]:
    """Every closures and warnings resource the extract declares, in discover()'s order, each table once."""
    from extract._contract import all_resources, discover, discover_shared

    registry = _registry()
    hand = hand_staged_tables()
    found, seen = [], set()
    for resource in all_resources(discover() + discover_shared()):
        if resource.type not in NOTICE_TYPES or resource.table in seen:
            continue
        seen.add(resource.table)
        reader_class = type(resource).__name__
        if reader_class in NOT_NOTICES:
            continue
        is_hand = resource.table in hand
        if not is_hand and reader_class not in READERS:
            raise SystemExit(
                f"{resource.club}/{resource.type}.py's {resource.key} is a {reader_class}, which READERS has no shape for: "
                "add one, read off the reader's column_hints()"
            )
        found.append(
            NoticeSource(
                club=resource.club,
                type=resource.type,
                key=resource.key,
                table=resource.table,
                reader_class=reader_class,
                cadence=resource.cadence,
                hand_staged=is_hand,
                entry=registry.get(resource.key),
            )
        )
    return found


def _key_columns(source: NoticeSource) -> list[str]:
    """The raw columns the key is built from: the reader's own, or the sources.json row's measured `id_field`."""
    if source.reader.key:
        return list(source.reader.key)
    id_field = (source.entry or {}).get("id_field")
    if not id_field:
        raise SystemExit(f"{source.key}: an ArcGIS notice layer needs its measured `id_field` on its sources.json row")
    return [_normalize(id_field)]


def _uses_geometry_in_key(source: NoticeSource) -> bool:
    reader = source.reader
    return reader.spatial and (reader.geometry_in_key or any(column in SERVER_ROW_IDS for column in _key_columns(source)))


def _roles(source: NoticeSource, fields: dict[str, dict]) -> dict[str, str]:
    """Each role's field: an ArcGIS layer's from its seed row; another reader's from READERS, with the roles a seed
    row of the source's own names in their place (the module docstring's ONE EXCEPTION TO A FIXED SHAPE)."""
    row = fields.get(source.key)
    if source.reader_class != "ArcgisLayer":
        roles = dict(source.reader.roles)
        named = {role: row[role] for role in ROLES if row.get(role)} if row is not None else {}
        for role, spec in named.items():
            if _literal(spec) is not None and role not in LITERAL_ROLES:
                raise SystemExit(
                    f"{source.key}: its {role} is words in single quotes, which only a "
                    f"{' or a '.join(sorted(LITERAL_ROLES))} may be (LITERAL_ROLES): name the source's own field, "
                    "or leave it empty"
                )
        return {**roles, **named}
    if row is None:
        raise SystemExit(f"{source.key}: an ArcGIS notice layer needs a row in {FIELDS_SEED.relative_to(PIPELINE_DIR)}")
    roles = {role: row[role] for role in ROLES if row.get(role)}
    for role, spec in roles.items():
        if _literal(spec) is not None and role not in LITERAL_ROLES:
            raise SystemExit(
                f"{source.key}: its {role} is words in single quotes, which only a {' or a '.join(sorted(LITERAL_ROLES))} "
                "may be (LITERAL_ROLES): name the layer's own field, or leave it empty"
            )
    return roles


def _measured(source: NoticeSource) -> str:
    """The sentence of the row's notes that records the key's measurement, or what says nobody recorded one."""
    notes = (source.entry or {}).get("notes") or ""
    for sentence in re.split(r"(?<=\.)\s+", notes):
        if re.search(r"\b(distinct on|unique on)\b", sentence):
            return _publishable(registry_words(sentence.strip()))
    return "no count is recorded on its sources.json row"


def _publishable(sentence: str) -> str:
    """The sentence, or where the docs site would read part of it as a coordinate, only its clause naming the key.

    NPS's road events note reads "Each feature: LineString (78) or ...", which
    check_docs_site.py's WKT shape matches as it would a real geometry. The
    clause carrying the count is the part a reader needs, so that is kept.
    """
    if not any(shape.search(sentence) for shape in DOCS_SITE_SHAPES.values()):
        return sentence
    for clause in _clauses(sentence):
        if re.search(r"\b(distinct on|unique on)\b", clause):
            if not any(shape.search(clause) for shape in DOCS_SITE_SHAPES.values()):
                return clause.rstrip(".") + " (sources.json's notes, in part)"
    return "its sources.json row's notes record it, in words the docs site would read as a coordinate"


def _clauses(sentence: str) -> list[str]:
    """The sentence split at each comma or semicolon outside brackets."""
    clauses, depth, start = [], 0, 0
    for i, char in enumerate(sentence):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char in ",;" and depth == 0:
            clauses.append(sentence[start:i].strip())
            start = i + 1
    clauses.append(sentence[start:].strip())
    return clauses


def _wrap(text: str, width: int = 76, prefix: str = "-- ") -> list[str]:
    lines, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > width - len(prefix):
            lines.append(prefix + line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    if line:
        lines.append(prefix + line)
    return lines


def _title(source: NoticeSource) -> str:
    return (source.entry or {}).get("title") or source.key


def render_base(source: NoticeSource, area: bool = False) -> str:
    """A notice source's base model, or with `area` a steward's areas layer's: keyed `area_key`, and always a table,
    because its outlines are what every read of it parses (the module docstring, A STEWARD'S OWN AREAS ARE NOT
    NOTICES)."""
    keys = _key_columns(source)
    key_name = "area_key" if area else "notice_key"
    key_items = [f'"{_sql_string(source.key)}"'] + [f"'{column}'" for column in keys]
    if _uses_geometry_in_key(source):
        key_items.append("geometry_key('geom')")
    empty_columns = (["geometry"] if source.reader.spatial else []) + keys
    lines = [f"-- {MARKER}; do not edit by hand."]
    if source.key in TABLE_BASES or area:
        lines += ["{{ config(materialized='table') }}"]
    lines += ["--"]
    if area:
        lines += _wrap(
            f"{_title(source)} (sources.json `{source.key}`, landed by extract/{source.club}/{source.type}.py's "
            f"{source.reader_class}): a steward's own areas, which seeds/notice_steward_areas.csv names as the place of "
            "its notices' points (int_closures__club_notices' rule 4), not notices. Every row, keyed and deduped "
            ", with nothing filtered and nothing joined; the staging model beside it carries only the "
            "key, the layer's own id and its outline."
        )
    else:
        lines += _wrap(
            f"{_title(source)} (sources.json `{source.key}`, landed by extract/{source.club}/{source.type}.py's "
            f"{source.reader_class}): every row, keyed and deduped, with nothing filtered and nothing "
            "joined. Its words, prose included, stay here: the staging model beside it carries only facts."
        )
    lines.append("--")
    key_text = f"Key: {', '.join(keys)}"
    if source.reader.geometry_in_key:
        key_text += (
            " and the geometry, because the source gives different places the same values of the rest "
            f"(generate_notice_models.py's {source.reader_class} reader). A line its owner redraws reads as one notice "
            "removed and another added, which moves its dates and never its presence"
        )
    elif _uses_geometry_in_key(source):
        key_text += (
            ", a server row id, so the geometry joins it (never a server row id alone). A reload that "
            "mints the ids again reads as every notice removed and added, which moves a row's dates and never its "
            "presence. @unvalidated as the smallest set of current values: pipeline/spike_table_keys.py on the live "
            "layer settles it"
        )
    lines += _wrap(f"{key_text}. Measured: {_measured(source)}")
    lines.append("--")
    if area:
        lines += _wrap(
            "Read through notice_raw_table(): a table the notices leg has not loaded, or has withdrawn as unreadable, "
            "reads as no rows here, so every notice it would place keeps its own point rather than stopping every "
            "club's closures."
        )
        lines.append("--")
        lines += _wrap(
            "A table, not a view: every test and model that reads it would parse its outlines again, and a steward's "
            "areas are large polygons (FDEP's 179 park boundaries are 47,598,120 bytes of GeoJSON, read 2026-10-11)."
        )
    else:
        lines += _wrap(
            "Read through notice_raw_table(): a table a conditions leg has not loaded, or has withdrawn as unreadable, "
            "reads as no rows here rather than stopping every other club's closures."
        )
    if source.key in TABLE_BASES:
        lines.append("--")
        lines += _wrap(
            "A table, not a view: its key hashes large polygons, which a view would hash again for every test and "
            "union that reads it (generate_notice_models.py's TABLE_BASES says how slow, and what is not yet known)."
        )
    source_call = f"source({_sql_string(source.club)}, {_sql_string(source.table)})"
    if len(source_call) + 9 > MAX_LINE:
        source_call = f"source(\n            {_sql_string(source.club)},\n            {_sql_string(source.table)}\n        )"
    empty = ", ".join(_sql_string(column) for column in empty_columns)
    version_call = f"source({_sql_string(source.club)}, {_sql_string(source.table)})"
    if len(version_call) + 12 > MAX_LINE:
        version_call = (
            f"source(\n                {_sql_string(source.club)},\n                {_sql_string(source.table)}\n            )"
        )
    version = ["        {{ notice_row_version(", f"            {version_call}", "        ) }} as row_version"]
    if source.reader.spatial:
        select = [
            "    select",
            "        * exclude (geometry),",
            "        st_geomfromgeojson(cast(geometry as varchar)) as geom,",
            *version,
        ]
    else:
        select = ["    select", "        *,", *version]
    lines += ["with source as ("]
    lines += select
    lines += ["    from {{ notice_raw_table(", f"        {source_call},", f"        [{empty}]", "    ) }}", "),", ""]
    lines += ["keyed as (", "    select", "        {{ dbt_utils.generate_surrogate_key(["]
    lines += [f"            {item}," for item in key_items]
    lines += [f"        ]) }}}} as {key_name},", "        source.*", "    from source", "),", ""]
    if area:
        lines += [
            "-- How many different rows share each key. More than one is what",
            "-- duplicates_are_exact fails on, which only warns here:",
            "-- int_closures__steward_areas places nothing by such a key, so a point",
            "-- inside either outline keeps its own place.",
        ]
    else:
        lines += [
            "-- How many different rows share each key. More than one is what",
            "-- duplicates_are_exact fails on, which only warns for a club notice",
            "-- source: int_closures__gate holds the source instead, so one club's",
            "-- conflicting rows hold that club's notices and nothing else.",
        ]
    lines += [
        "renamed as (",
        "    select",
        "        keyed.*,",
        "        count(distinct keyed.row_version)",
        f"            over (partition by keyed.{key_name})",
        "            as key_versions",
        "    from keyed",
        ")",
        "",
    ]
    lines += ["{{ dbt_utils.deduplicate(", f"    relation='renamed', partition_by='{key_name}', order_by='_dlt_id'", ") }}"]
    return "\n".join(lines) + "\n"


def _field_call(spec: str, lists: frozenset) -> str:
    """macros/notices.sql's notice_field() for a role's field, as a Jinja call without its braces."""
    column, path = _column(spec)
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", column):
        raise SystemExit(f"{spec}: dlt names a column in lowercase letters, digits and underscores, so this is not one")
    arguments = [_sql_string(column)]
    if path:
        arguments.append(_sql_string(path))
    if column in lists:
        arguments.append("as_list=true")
    return f"notice_field({', '.join(arguments)})"


def _text_expression(spec: str, lists: frozenset) -> str:
    return "{{ " + _field_call(spec, lists) + " }}"


def _instant_expression(spec: str, lists: frozenset) -> str:
    return "{{ notice_instant(" + _field_call(spec, lists) + ") }}"


#: SQLFluff's LT05 limit, which every generated line keeps to (pipeline/.sqlfluff).
MAX_LINE = 80


def _column_lines(expression: str, name: str) -> list[str]:
    """One staged column, on one line where it fits and with its Jinja call split where it does not."""
    line = f"    {expression} as {name},"
    if len(line) <= MAX_LINE:
        return [line]
    inner = expression.removeprefix("{{ ").removesuffix(" }}")
    head, _, rest = inner.partition("(")
    return [f"    {{{{ {head}(", f"        {rest[:-1]}", f"    ) }}}} as {name},"]


def _layer_title_lines(title: str) -> list[str]:
    """The layer's own name (seeds/notice_source_fields.csv's `layer_title`) as a constant column, on one line where
    it fits; null where the seed records none. A schema fact about the source, the same on every row, which decision
    190 reads for whether the layer is named for closures or for a kind of site, and never a field of a row."""
    if not title:
        return ["    cast(null as varchar) as layer_title,"]
    line = f"    {_sql_string(title)} as layer_title,"
    if len(line) <= MAX_LINE:
        return [line]
    return ["    (", f"        {_sql_string(title)}", "    ) as layer_title,"]


def render_stg(source: NoticeSource, fields: dict[str, dict]) -> str:
    roles = _roles(source, fields)
    keys = _key_columns(source)
    lines = [f"-- {MARKER}; do not edit by hand.", "--"]
    lines += _wrap(
        f"{_title(source)} (sources.json `{source.key}`) in the shape every club notice shares "
        f"(int_closures__club_notices_unioned): renames and casts only. Each field is read by its own name out of "
        f"the row as JSON, so a field the source drops or renames reads as null rather than failing every club's "
        f"build. The reader's shape: {source.reader.why}."
    )
    if source.reader_class == "ArcgisLayer":
        lines += _wrap(
            "Its fields are the layer's own, named in seeds/notice_source_fields.csv from the field list the "
            "inventory of 2026-10-03 read; a role the layer has no field for is null, never filled in."
        )
    elif source.key in fields:
        own = [role for role in ROLES if fields[source.key].get(role)]
        lines += _wrap(
            f"Its {' and '.join(own)} {'is a field' if len(own) == 1 else 'are fields'} of the source's own beyond "
            "the reader's shape, named in seeds/notice_source_fields.csv (the generator's ONE EXCEPTION TO A FIXED "
            "SHAPE); every other role is the reader's."
        )
    worded = [role for role in ROLES if role in roles and _literal(roles[role]) is not None]
    if worded:
        lines += _wrap(
            f"Its {' and '.join(worded)} {'is' if len(worded) == 1 else 'are'} words the seed carries in single quotes, "
            "the same on every row, where the layer's own field holds only a code (LITERAL_ROLES in "
            "pipeline/generate_notice_models.py); the seed row's `why` says who chose them."
        )
    lines.append("--")
    lines += _wrap(
        "Only facts cross from base_: the source's id, title, category, status, dates, link, a place name, the "
        "kind of place it names a row (site_type) and its own geometry (and ORG_NOTICES.md section "
        "7). Classifying a status, holding back a "
        "rescinded order and placing a notice are int_closures__club_notices' work."
    )
    prose = [role for role in ROLES if role in PROSE_ROLES and role in roles]
    if prose:
        lines += _wrap(
            f"Its {' and '.join(prose)} {'crosses' if len(prose) == 1 else 'cross'} too, prose staged only to be "
            "read (PROSE_ROLES in pipeline/generate_notice_models.py): int_closures__club_notices reads a narrative "
            "for the shared words (seeds/notice_words.csv) and a season for rule 1's recurring period, and "
            "passes neither on to anything."
        )
    layer_title = fields.get(source.key, {}).get("layer_title") or ""
    if layer_title:
        lines += _wrap(
            f"Its layer's own name, {layer_title!r} (seeds/notice_source_fields.csv's layer_title, the name its "
            "service publishes), crosses as layer_title on every row: the closure rules read whether the layer is "
            "named for closures or for a kind of site."
        )
    lines += ["with base as (", "    select *", f"    from {{{{ ref({_sql_string(source.base_model)}) }}}}", "),", ""]
    lines += [
        "attributes as (",
        "    select * exclude (geom)" if source.reader.spatial else "    select *",
        "    from base",
        "),",
        "",
    ]
    # Unqualified throughout: `to_json(attributes)` names the row, which dbt
    # lint's RF03 reads as an unqualified reference, so the columns beside it
    # are unqualified too, the one consistent style it accepts.
    lines += [
        "fields as (",
        "    select",
        "        notice_key,",
        "        key_versions,",
        "        _loaded_at,",
        "        to_json(attributes) as row_json",
        "    from attributes",
        ")",
        "",
        "select",
        "    fields.notice_key,",
        f"    {_sql_string(source.key)} as source_key,",
        f"    {_sql_string(source.club)} as club,",
        f"    {_sql_string(source.type)} as notice_type,",
        f"    {_sql_string(source.reader.name)} as reader,",
        f"    {_sql_string(source.reader.listing)} as listing,",
    ]
    id_parts = [_text_expression(column, frozenset()) for column in keys]
    if source.reader.geometry_in_key:
        # int_closures__club_notices publishes `source_key:source_id` as notice_id, which must be as unique as the key.
        id_parts.append("{{ geometry_key('base.geom') }}")
    if len(id_parts) == 1:
        lines.append(f"    {id_parts[0]} as source_id,")
    else:
        lines.append("    concat_ws(")
        lines.append("        '|',")
        lines += [f"        {part}{',' if i < len(id_parts) - 1 else ''}" for i, part in enumerate(id_parts)]
        lines.append("    ) as source_id,")
    for role in ROLES:
        spec = roles.get(role)
        name = {"starts": "starts_at", "ends": "ends_at", "rescinded": "rescinded_at", "edited": "source_edited_at"}.get(
            role, "source_url" if role == "link" else role
        )
        if spec is None:
            cast = "timestamptz" if role in DATE_ROLES else "varchar"
            lines.append(f"    cast(null as {cast}) as {name},")
        elif _literal(spec) is not None:
            lines.append(f"    {_sql_string(_literal(spec))} as {name},")
        elif role in DATE_ROLES:
            lines += _column_lines(_instant_expression(spec, source.reader.lists), name)
        else:
            lines += _column_lines(_text_expression(spec, source.reader.lists), name)
    lines += _layer_title_lines(fields.get(source.key, {}).get("layer_title") or "")
    issuer = fields.get(source.key, {}).get("issuer")
    if issuer:
        lines += _column_lines(_text_expression(issuer, source.reader.lists), "issuer")
    if source.reader.spatial:
        lines += [
            "    case",
            "        when base.geom is not null and not st_isempty(base.geom)",
            "            then cast(",
            "                st_asgeojson(st_setcrs(base.geom, 'OGC:CRS84')) as varchar",
            "            )",
            "    end as geom_geojson,",
        ]
    else:
        lines.append("    cast(null as varchar) as geom_geojson,")
    lines += ["    fields.key_versions,", "    fields._loaded_at", "from fields"]
    if source.reader.spatial:
        lines.append("inner join base on fields.notice_key = base.notice_key")
    return "\n".join(lines) + "\n"


def _steward_area_links() -> list[dict]:
    with AREAS_SEED.open(newline="") as handle:
        return list(csv.DictReader(handle))


def render_area_stg(source: NoticeSource) -> str:
    """A steward's areas layer in the shape int_closures__steward_areas_unioned shares: its key, the layer's own id
    (its key columns, as a notice's `source_id` is) and its own outline, as GeoJSON text so a unit test can hold it."""
    keys = _key_columns(source)
    notices = sorted(row["source_key"] for row in _steward_area_links() if row["areas_source_key"] == source.key)
    lines = [f"-- {MARKER}; do not edit by hand.", "--"]
    lines += _wrap(
        f"{_title(source)} (sources.json `{source.key}`) in the shape every steward's areas layer shares "
        "(int_closures__steward_areas_unioned): renames and casts only. seeds/notice_steward_areas.csv names it as "
        f"the areas of {', '.join(notices)}, whose points int_closures__club_notices places by the one area each lies "
        "inside (its rule 4)."
    )
    lines.append("--")
    lines += _wrap(
        "Only the key, the layer's own id and its own outline cross from base_: the id is read by its own name out "
        "of the row as JSON, as a notice's fields are, so a field the layer renames reads as null rather than failing "
        "every club's build."
    )
    lines += ["with base as (", "    select *", f"    from {{{{ ref({_sql_string(source.base_model)}) }}}}", "),", ""]
    lines += ["attributes as (", "    select * exclude (geom)", "    from base", "),", ""]
    lines += [
        "fields as (",
        "    select",
        "        area_key,",
        "        key_versions,",
        "        _loaded_at,",
        "        to_json(attributes) as row_json",
        "    from attributes",
        ")",
        "",
        "select",
        "    fields.area_key,",
        f"    {_sql_string(source.key)} as source_key,",
        f"    {_sql_string(source.club)} as club,",
    ]
    id_parts = [_text_expression(column, frozenset()) for column in keys]
    if len(id_parts) == 1:
        lines.append(f"    {id_parts[0]} as area_id,")
    else:
        lines.append("    concat_ws(")
        lines.append("        '|',")
        lines += [f"        {part}{',' if i < len(id_parts) - 1 else ''}" for i, part in enumerate(id_parts)]
        lines.append("    ) as area_id,")
    lines += [
        "    case",
        "        when base.geom is not null and not st_isempty(base.geom)",
        "            then cast(",
        "                st_asgeojson(st_setcrs(base.geom, 'OGC:CRS84')) as varchar",
        "            )",
        "    end as geom_geojson,",
        "    fields.key_versions,",
        "    fields._loaded_at",
        "from fields",
        "inner join base on fields.area_key = base.area_key",
    ]
    return "\n".join(lines) + "\n"


def _duplicates_key(source: NoticeSource) -> list[str]:
    items = [_sql_string(source.key)] + _key_columns(source)
    if _uses_geometry_in_key(source):
        items.append("md5(st_astext(st_geomfromgeojson(cast(geometry as varchar))))")
    return items


def _dump(document: dict) -> str:
    return yaml.safe_dump(document, sort_keys=False, width=100, allow_unicode=True)


def is_pdf_notice(source: NoticeSource) -> bool:
    """A page notice read from a PDF: tagged PDF_NOTICE_TAG, because the fixture warehouse never holds its table.

    PageNotice reads a PDF through pypdf, which the pipeline and dbt jobs do not
    install, so fixture mode leaves these out (make_dbt_fixtures.py's note on the
    four PDFs). Measured from the run log, as every other notice source is
    (notice_freshness()), such a source reads null in CI, which dbt reads as
    stale, so CI's two `dbt source freshness` commands exclude the tag.
    Production measures it: the notices job installs pypdf.
    tests/test_generated_notice_models.py holds the tag to this list and the
    three commands to the tag. The gate still holds an absent one
    (int_closures__notice_tables).
    """
    return source.reader_class == "PageNotice" and str((source.entry or {}).get("url", "")).lower().endswith(".pdf")


def notice_freshness(source: NoticeSource) -> dict:
    """A notice source's dbt freshness by its cadence, a PDF notice's included, always with both thresholds:
    FRESHNESS_HOURS for the hourly and daily ones, and for a reaches_hikers false one the same warning and an
    error after UNSHIPPED_ERROR_DAYS; make_dbt_staging.py's MONTHLY_FRESHNESS_DAYS
    for the one monthly source, USFWS's hunt units (tests/test_generated_notice_models.py's ARC-1 test holds it the
    only one), as for every monthly source."""
    if source.cadence == "monthly":
        warn, error = MONTHLY_FRESHNESS_DAYS
        return {"warn_after": {"count": warn, "period": "day"}, "error_after": {"count": error, "period": "day"}}
    warn, error = FRESHNESS_HOURS[source.cadence]
    if (source.entry or {}).get("reaches_hikers") is False:
        return {"warn_after": {"count": warn, "period": "hour"}, "error_after": {"count": UNSHIPPED_ERROR_DAYS, "period": "day"}}
    return {"warn_after": {"count": warn, "period": "hour"}, "error_after": {"count": error, "period": "hour"}}


def _source_tags(source: NoticeSource) -> list[str]:
    """A notice source's tags: NOTICES_JOB_TAG on the notices legs' cadences, and PDF_NOTICE_TAG on a PDF notice."""
    tags = [NOTICES_JOB_TAG] if source.cadence in FRESHNESS_HOURS else []
    return tags + ([PDF_NOTICE_TAG] if is_pdf_notice(source) else [])


def render_sources_yml(club: str, sources: list[NoticeSource], areas: frozenset[str] = frozenset()) -> str:
    """The club's sources block: its notice sources and, beside them, any steward's areas layer (`areas`, by key),
    whose freshness reads the run log by its own cadence as a notice's does."""
    tables = []
    for source in sources:
        what = (
            " A steward's own areas, which place its notices' points (seeds/notice_steward_areas.csv), not notices."
            if source.key in areas
            else ""
        )
        table = {
            "name": source.table,
            "description": (
                f"{_title(source)} (sources.json `{source.key}`), landed by extract/{source.club}/{source.type}.py's "
                f"{source.reader_class}.{what} Key: {', '.join(_key_columns(source))}. {_measured(source)}"
            ),
            "config": {
                "meta": {"cadence": source.cadence},
                # The hourly lane's two cadences are the notices job's (extract/_run.py's job_of()): no generated
                # source is one of the conditions job's HOURLY_JOB_TABLES, which are all hand-staged.
                **({"tags": tags} if (tags := _source_tags(source)) else {}),
                "freshness": notice_freshness(source),
            },
            "data_tests": [
                # No severity of its own: the project's switch decides, and int_closures__gate
                # holds a conflicting source either way. The base model counts the different rows on each key
                # itself (`key_versions`, macros/notices.sql's notice_row_version(), the hash
                # duplicates_are_exact compares), and the gate holds a source with any key over one: its notices
                # are held, never published as one arbitrary copy. A failing test on a raw table skips every
                # model below it, which for a notice source is every club's closures and warnings and every
                # conditions file with them, so in production and UA the switch makes it a warning,
                # every other source still publishes, and build_marts.py reports it as an error, red after the
                # publish. In dev and CI it is an error that stops the build, so a fixture that trips it is fixed
                # before it merges.
                # tests/test_generated_notice_models.py holds the test and the hold together.
                {"duplicates_are_exact": {"arguments": {"key_columns": _duplicates_key(source)}}},
                # Elementary's checks on every raw table, from their one home.
                *raw_table_checks(),
            ],
        }
        tables.append(table)
    document = {
        "version": 2,
        "sources": [
            {
                "name": club,
                "description": (
                    f"The {club}/ extract folder's closures and warnings sources, landed as raw_{club}__<key> "
                    "and staged once each by a generated base model here."
                ),
                "schema": "raw",
                # Each table's freshness is its own (notice_freshness()), measured from the run log
                # (macros/last_read_or_confirmed_at.sql), never from `_loaded_at`.
                "config": {"loaded_at_query": LOADED_AT_QUERY, "meta": {"cadence": "hourly"}},
                "tables": tables,
            }
        ],
    }
    return f"# {MARKER}; do not edit by hand.\n" + _dump(document)


def render_base_yml(club: str, sources: list[NoticeSource], areas: frozenset[str] = frozenset()) -> str:
    models = [
        {
            "name": source.base_model,
            "description": (
                f"{_title(source)} (sources.json `{source.key}`), every row of {source.table}, keyed and deduped "
                ". "
                + (
                    "A steward's own areas, not notices: only the key, the id and the outline go further."
                    if source.key in areas
                    else "The source's own words stay here and go no further."
                )
            ),
            "columns": [
                {
                    "name": "area_key" if source.key in areas else "notice_key",
                    "description": f"The key: the registry key, then {', '.join(_key_columns(source))}"
                    + (" and the geometry." if _uses_geometry_in_key(source) else "."),
                    "data_tests": ["unique", "not_null"],
                }
            ],
        }
        for source in sources
    ]
    return f"# {MARKER}; do not edit by hand.\n" + _dump({"version": 2, "models": models})


def render_area_models_yml(areas: list[NoticeSource]) -> list[dict]:
    """The models YAML entries of a club's steward's areas staging models, which render_models_yml() appends."""
    return [
        {
            "name": source.stg_model,
            "description": (
                f"{_title(source)} (sources.json `{source.key}`) in the shape every steward's areas layer shares: "
                "the key, the layer's own id and its own outline (int_closures__steward_areas_unioned)."
            ),
            "columns": [
                {"name": "area_key", "description": "The base model's key.", "data_tests": ["unique", "not_null"]},
            ],
        }
        for source in areas
    ]


def render_models_yml(club: str, sources: list[NoticeSource], areas: list[NoticeSource] = ()) -> str:
    models = [
        {
            "name": source.stg_model,
            "description": (
                f"{_title(source)} (sources.json `{source.key}`) in the shared club-notice shape: facts and a "
                "link, never the source's paragraphs."
            ),
            "columns": [
                {"name": "notice_key", "description": "The base model's key.", "data_tests": ["unique", "not_null"]},
            ],
        }
        for source in sources
    ] + render_area_models_yml(list(areas))
    return f"# {MARKER}; do not edit by hand.\n" + _dump({"version": 2, "models": models})


def steward_kinds() -> dict[str, str]:
    """{club folder: `club` or `agency`}, for each folder trail_orgs.json has a row for (CLUB_TYPES says which)."""
    rows = json.loads(TRAIL_ORGS.read_text())["orgs"]
    return {row["slug"].replace("-", "_"): "club" if row["type"] in CLUB_TYPES else "agency" for row in rows}


def render_readers_seed(sources: list[NoticeSource]) -> str:
    """The seed's rows. `steward_kind` is the "clubs only" (the maintainer's poll, 2026-10-04): the
    phone's planned-hike panel shows a club's unplaced notice to a hike on that club's trails, and an agency's
    only where the notice is placed on or near the route (client/src/lib/plannedNotices.ts)."""
    kinds = steward_kinds()
    handle = io.StringIO()
    writer = csv.writer(handle, lineterminator="\n")
    writer.writerow(["source_key", "club", "notice_type", "reader", "listing", "raw_table", "staged_by", "steward_kind"])
    for source in sorted(sources, key=lambda s: s.table):
        reader = READERS.get(source.reader_class)
        writer.writerow(
            [
                source.key,
                source.club,
                source.type,
                reader.name if reader else _snake(source.reader_class),
                reader.listing if reader else "full",
                source.table,
                "hand" if source.hand_staged else source.stg_model,
                kinds.get(source.club, "agency"),
            ]
        )
    return handle.getvalue()


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _parts(sources: list[NoticeSource]) -> list[list[NoticeSource]]:
    """The generated sources in raw table order, cut into UNION_PART_SIZE branches a part."""
    staged = sorted((s for s in sources if not s.hand_staged), key=lambda s: s.table)
    return [staged[start : start + UNION_PART_SIZE] for start in range(0, len(staged), UNION_PART_SIZE)]


def _part_name(model: Path, number: int) -> str:
    """int_<family>__<name>_part_<n>_unioned for model int_<family>__<name>_unioned."""
    return model.stem.removesuffix("_unioned") + f"_part_{number}_unioned"


def _union_of_parts(model: Path, sources: list[NoticeSource], what: str) -> str:
    lines = [f"-- {MARKER}; do not edit by hand.", "{{ config(materialized='table') }}"]
    lines += _wrap(what)
    lines += _wrap(
        f"Read from its parts, each a table of at most {UNION_PART_SIZE} sources' branches "
        "(UNION_PART_SIZE in pipeline/generate_notice_models.py says why: one query of every branch stalled "
        "on the DuckDB that dbt 2.0.6 bundles)."
    )
    for index in range(len(_parts(sources))):
        if index:
            lines += ["", "union all by name", ""]
        lines += ["select *", f"from {{{{ ref({_sql_string(_part_name(model, index + 1))}) }}}}"]
    return "\n".join(lines) + "\n"


UNION_WHAT = (
    "Every generated club notice source's staged rows, one row each, by name, nothing filtered "
    "(phase C): the union int_closures__club_notices reads. One branch per stg_ model this "
    "generator writes, in raw table order; seeds/notice_readers.csv lists the same sources with their "
    "readers, and the hand-staged ones (ATC, NYNJTC, NYS Parks, OurHike, NWS) are int_closures__unioned's "
    "own branches."
)


def render_union(sources: list[NoticeSource]) -> str:
    return _union_of_parts(UNION_MODEL, sources, UNION_WHAT)


#: The areas shape's columns, as an empty union types them when the seed names no layer.
AREA_COLUMNS = (
    ("area_key", "varchar"),
    ("source_key", "varchar"),
    ("club", "varchar"),
    ("area_id", "varchar"),
    ("geom_geojson", "varchar"),
    ("key_versions", "bigint"),
    ("_loaded_at", "timestamptz"),
)


def render_areas_union(areas: list[NoticeSource]) -> str:
    """int_closures__steward_areas_unioned: every steward's areas layer's staged rows, by name, in raw table order.

    One part, unlike the notice unions: a steward's areas layer is one per notice source at most, so its branches are
    a handful, nowhere near UNION_PART_SIZE. With no layer named it is an empty relation of the same columns, so
    int_closures__steward_areas always has one to read.
    """
    lines = [f"-- {MARKER}; do not edit by hand.", "{{ config(materialized='table') }}"]
    lines += _wrap(
        "Every steward's areas layer seeds/notice_steward_areas.csv names, staged in the areas shape (the key, the "
        "layer's own id and its own outline), one row each, by name, nothing filtered: the union "
        "int_closures__steward_areas reads. One branch per stg_ model this generator writes for such a layer, in raw "
        "table order."
    )
    staged = sorted(areas, key=lambda s: s.table)
    if not staged:
        lines.append("select")
        lines += [
            f"    cast(null as {kind}) as {name}{',' if i < len(AREA_COLUMNS) - 1 else ''}"
            for i, (name, kind) in enumerate(AREA_COLUMNS)
        ]
        lines.append("where false")
    for index, source in enumerate(staged):
        if index:
            lines += ["", "union all by name", ""]
        lines += ["select *", f"from {{{{ ref({_sql_string(source.stg_model)}) }}}}"]
    return "\n".join(lines) + "\n"


def render_areas_union_yml() -> str:
    model = {
        "name": AREAS_UNION_MODEL.stem,
        "description": (
            "Every steward's areas layer seeds/notice_steward_areas.csv names, staged in the areas shape, by name, "
            "nothing filtered: one branch per stg_ model pipeline/generate_notice_models.py writes for such a layer. "
            "int_closures__steward_areas reads it."
        ),
        "columns": [
            {"name": "area_key", "description": "The staging model's key.", "data_tests": ["unique", "not_null"]},
            {"name": "source_key", "description": "The areas layer's sources.json key.", "data_tests": ["not_null"]},
        ],
    }
    return f"# {MARKER}; do not edit by hand.\n" + _dump({"version": 2, "models": [model]})


def render_union_part(part: list[NoticeSource], number: int, count: int) -> str:
    lines = [f"-- {MARKER}; do not edit by hand.", "{{ config(materialized='table') }}"]
    lines += _wrap(
        f"Part {number} of {count} of {UNION_MODEL.stem}: {len(part)} sources' staged rows, by name, in raw table "
        f"order, from {part[0].stg_model} to {part[-1].stg_model}."
    )
    for index, source in enumerate(part):
        if index:
            lines += ["", "union all by name", ""]
        lines += ["select *", f"from {{{{ ref({_sql_string(source.stg_model)}) }}}}"]
    return "\n".join(lines) + "\n"


def _fact_columns(source: NoticeSource, fields: dict[str, dict]) -> list[str]:
    """The raw columns whose values the staging model carries as facts: its key and its roles' fields, but a prose
    role's (PROSE_ROLES), which stays wording however it is staged."""
    columns = set(_key_columns(source))
    columns.update(
        _column(spec)[0] for role, spec in _roles(source, fields).items() if _literal(spec) is None and role not in PROSE_ROLES
    )
    issuer = fields.get(source.key, {}).get("issuer")
    if issuer:
        columns.add(_column(issuer)[0])
    return sorted(columns)


WORDING_WHAT = (
    "Every generated club notice source's own wording: each text value of a base model's "
    "columns that its staging model does not carry as a fact, that equals none of that row's facts, and "
    "that notice_is_wording() reads as wording rather than a short value. One row each. "
    "int_warnings__wording_leaks reads it, and its test fails the build when a closures or warnings row "
    "carries any of it: a source's paragraphs stay in the private raw store."
)


def render_wording(sources: list[NoticeSource]) -> str:
    return _union_of_parts(WORDING_MODEL, sources, WORDING_WHAT)


def render_wording_part(part: list[NoticeSource], number: int, count: int, fields: dict[str, dict]) -> str:
    lines = [f"-- {MARKER}; do not edit by hand.", "{{ config(materialized='table') }}"]
    lines += _wrap(
        f"Part {number} of {count} of {WORDING_MODEL.stem}: {len(part)} sources' wording, in raw table order, "
        f"from {part[0].base_model} to {part[-1].base_model}."
    )
    lines += _wrap(
        "Each branch is one base model's rows as JSON with the names of the columns its staging model carries as "
        "facts; the reading below the union is the same for every source."
    )
    staged = part
    lines.append("with rows_as_json as (")
    for index, source in enumerate(staged):
        if index:
            lines += ["", "    union all by name", ""]
        facts = ", ".join(_sql_string(column) for column in _fact_columns(source, fields))
        fact_line = f"        [{facts}] as fact_columns"
        if len(fact_line) > MAX_LINE:
            fact_line = (
                "        [\n"
                + ",\n".join(f"            {_sql_string(c)}" for c in _fact_columns(source, fields))
                + "\n        ] as fact_columns"
            )
        ref_call = f"{{{{ ref({_sql_string(source.base_model)}) }}}}"
        # A subquery on every branch, so `base` is an alias the query needs: dbt
        # lint's AL05 reads `from <ref> as base` with only `to_json(base)` after
        # it as an alias never used. The geometry is never wording, and a fire
        # perimeter's text would be serialised for nothing.
        columns = "select * exclude (geom)" if source.reader.spatial else "select *"
        from_lines = ["    from (", f"        {columns}", f"        from {ref_call}", "    ) as base"]
        from_lines = [line + "  -- noqa: LT05" if len(line) > MAX_LINE else line for line in from_lines]
        lines += [
            "    select",
            f"        {_sql_string(source.key)} as source_key,",
            # Unqualified, as render_stg's `fields` is: dbt lint's RF03.
            "        notice_key,",
            "        to_json(base) as row_json,",
            fact_line,
            *from_lines,
        ]
    lines += [
        "),",
        "",
        "-- Every text value of every row, once, and whether its column is one the",
        "-- staging model carries as a fact.",
        "values_read as (",
        "    select",
        "        rows_as_json.source_key,",
        "        rows_as_json.notice_key,",
        "        entry.key as column_name,",
        "        json_extract_string(entry.value, '$') as raw_text,",
        "        {{ notice_wording_text(\"json_extract_string(entry.value, '$')\") }}",
        "            as words,",
        "        list_contains(rows_as_json.fact_columns, entry.key) as is_fact",
        "    from rows_as_json",
        "    cross join json_each(rows_as_json.row_json) as entry",
        "    where",
        "        json_type(entry.value) = 'VARCHAR'",
        "        and entry.key not in (",
        "            'notice_key', '_loaded_at', '_dlt_id', '_dlt_load_id', 'geom'",
        "        )",
        "),",
        "",
        "-- Every fact the source's staging model carries, once, as words.",
        "facts as (",
        "    select distinct",
        "        source_key,",
        "        words",
        "    from values_read",
        "    where is_fact",
        "),",
        "",
        "-- A value one of its source's facts already holds, whole or inside a",
        "-- longer fact, is a fact, never wording: a description that is its title",
        "-- again, or a place's name a title names, in its own row or another. Such",
        "-- text reaches a file only as the fact that already holds it, so",
        "-- publishing it says nothing the facts do not. Read as an exact repeat",
        "-- only, this failed soak runs 525 to 527 on ma_dcr_park_alerts' facility",
        "-- names (publish-conditions.yml 37218044501 the last); read within a row,",
        "-- it failed run 530 (37235003315) on wi_dnr_park_closures, whose property",
        "-- name sits outside the facts of one row and inside two others' titles.",
        "-- Both sides are read as words, as the leak test reads them.",
        "judged as (",
        "    select",
        "        values_read.*,",
        "        exists(",
        "            select 1",
        "            from facts",
        "            where",
        "                facts.source_key = values_read.source_key",
        "                and contains(facts.words, values_read.words)",
        "        ) as repeats_a_fact",
        "    from values_read",
        ")",
        "",
        "select",
        "    {{ dbt_utils.generate_surrogate_key([",
        "        'judged.source_key', 'judged.notice_key', 'judged.column_name'",
        "    ]) }} as wording_key,",
        "    judged.source_key,",
        "    judged.notice_key,",
        "    judged.column_name,",
        "    judged.words as wording",
        "from judged",
        "where",
        "    not judged.is_fact",
        "    and not judged.repeats_a_fact",
        "    and {{ notice_is_wording('judged.words') }}",
    ]
    return "\n".join(lines) + "\n"


#: The source whose base model the wording union's unit test gives a row: one with a prose column of its own.
WORDING_TEST_SOURCE = "nps_alerts"


def render_union_yml(sources: list[NoticeSource]) -> str:
    columns = [
        {"name": "notice_key", "description": "The staging model's key.", "data_tests": ["unique", "not_null"]},
        {"name": "source_key", "description": "The source's sources.json key.", "data_tests": ["not_null"]},
    ]
    model = {
        "name": UNION_MODEL.stem,
        "description": (
            "Every generated club notice source's staged rows, by name, nothing filtered: one branch per stg_ model "
            "pipeline/generate_notice_models.py writes, read from its parts. int_closures__club_notices reads it."
        ),
        "columns": columns,
    }
    parts = _parts(sources)
    models = [model] + [
        {
            "name": _part_name(UNION_MODEL, number),
            "description": (
                f"Part {number} of {len(parts)} of {UNION_MODEL.stem}: {len(part)} sources' staged rows "
                f"({part[0].stg_model} to {part[-1].stg_model})."
            ),
            "columns": columns,
        }
        for number, part in enumerate(parts, start=1)
    ]
    return f"# {MARKER}; do not edit by hand.\n" + _dump({"version": 2, "models": models})


def render_wording_yml(sources: list[NoticeSource], fields: dict[str, dict]) -> str:
    columns = [
        {
            "name": "wording_key",
            "description": "The source, the base row's key and the column.",
            "data_tests": ["unique", "not_null"],
        },
        {"name": "wording", "description": "The value as words: tags cut, whitespace folded."},
    ]
    model = {
        "name": WORDING_MODEL.stem,
        "description": (
            "Every generated club notice source's own wording: each text value of a base model's "
            "columns that its staging model does not carry as a fact, one row each, read from its parts. "
            "int_warnings__wording_leaks reads it."
        ),
        "columns": columns,
    }
    parts = _parts(sources)
    models = [model] + [
        {
            "name": _part_name(WORDING_MODEL, number),
            "description": (
                f"Part {number} of {len(parts)} of {WORDING_MODEL.stem}: {len(part)} sources' wording "
                f"({part[0].base_model} to {part[-1].base_model})."
            ),
            "columns": columns,
        }
        for number, part in enumerate(parts, start=1)
    ]
    (tested,) = [number for number, part in enumerate(parts, start=1) if WORDING_TEST_SOURCE in {s.key for s in part}]
    given = []
    for source in parts[tested - 1]:
        if source.key == WORDING_TEST_SOURCE:
            # SQL rows, as every other branch here. An hourly warehouse with no served notices copy lands no raw
            # table for this source, so its base model has only notice_raw_table()'s key columns, and dict rows
            # naming title, description and category fail dbt's column check before a single test runs: the soak
            # run on ecc43d56 (publish-conditions.yml 37203308446) stopped there.
            given.append(
                {
                    "input": f"ref('{source.base_model}')",
                    "format": "sql",
                    "rows": (
                        "select 'k1' as notice_key, 'a1' as id, 'Fixture Trail closed' as title,"
                        " '<p>Fixture wording: the trail is closed beyond the second bridge for repairs.</p>'"
                        " as description, 'Park Closure' as category"
                        " union all select 'k2', 'a2', 'A fixture title that the description repeats',"
                        " 'A fixture title that the description repeats', 'Caution'"
                        " union all select 'k3', 'a3', 'Fixture', 'Too short.', 'Danger'"
                        " union all select 'k4', 'a4', 'An advisory is in effect for the Fixture Visitor Center"
                        " by the reservoir.', 'Fixture Visitor Center by the reservoir', 'Advisory'"
                        " union all select 'k5', 'a5', 'Closure at the Fixture Lake Scenic Waters Area today',"
                        " 'Too short.', 'Closure'"
                        " union all select 'k6', 'a6', 'Fixture', 'Fixture Lake Scenic Waters Area', 'Notice'"
                    ),
                }
            )
        else:
            # SQL rather than `rows: []`: dbt 2.0.6 types an empty dict mock by fetching the model's
            # schema, which fails on a GEOMETRY column (_warnings__intermediate.yml's note on base_nws__alerts).
            # A spatial branch reads `* exclude (geom)`, so its mock has a `geom` to exclude.
            columns = "cast(null as varchar) as notice_key"
            if source.reader.spatial:
                columns += ", cast(null as varchar) as geom"
            given.append(
                {
                    "input": f"ref('{source.base_model}')",
                    "format": "sql",
                    "rows": f"select {columns} where false",
                }
            )
    if not any(" union all " in g["rows"] for g in given):
        raise SystemExit(f"{WORDING_TEST_SOURCE} is not a generated notice source, so the wording unit test has no row")
    unit = {
        "name": "int_warnings__notice_wording_unioned_collects_a_sources_paragraph_and_never_its_facts",
        "description": (
            "Generated with the model. A notice's description is its source's wording, read as words; its title, "
            "id and category are facts and are not; a description that repeats the title is a fact too, and so "
            "is one the title holds inside a longer sentence (a facility's name its title names), in its own row "
            "or another row's title (a property's name); one shorter than notice_is_wording()'s threshold is not "
            "wording. Every other source's base model in the part is given no rows."
        ),
        "model": _part_name(WORDING_MODEL, tested),
        "given": given,
        "expect": {
            "rows": [
                {
                    "source_key": WORDING_TEST_SOURCE,
                    "column_name": "description",
                    "wording": "Fixture wording: the trail is closed beyond the second bridge for repairs.",
                }
            ]
        },
    }
    return f"# {MARKER}; do not edit by hand.\n" + _dump({"version": 2, "models": models, "unit_tests": [unit]})


def hand_set_regions() -> set[str]:
    """The source keys macros/lands_outside_its_region.sql's own `regions` map lists: a box somebody set by hand."""
    text = (DBT_DIR / "macros" / "lands_outside_its_region.sql").read_text()
    block = re.search(r"\{%-?\s*set regions = \{(.*?)\}\s*-?%\}", text, re.S)
    return set(re.findall(r"'([a-z0-9_]+)':", block.group(1))) if block else set()


def render_regions(sources: list[NoticeSource]) -> str:
    """macros/generated_notice_regions.sql: NOTICE_REGION for every generated notice source no hand map lists."""
    by_hand = hand_set_regions()
    keys = sorted({source.key for source in sources if not source.hand_staged and source.key not in by_hand})
    cases = "\n".join(f"    when {{{{ column }}}} = '{key}' then '{NOTICE_REGION}'" for key in keys)
    return (
        "{#- GENERATED by pipeline/generate_notice_models.py; do not edit by hand. -#}\n"
        "{#-\n"
        "    The region box each club notice source pipeline/generate_notice_models.py\n"
        "    stages holds its closed and alert areas to, as CASE branches on its key\n"
        f"    for macros/lands_outside_its_region.sql: {NOTICE_REGION}, the widest box\n"
        "    that still catches a swapped United States point (the generator's\n"
        "    NOTICE_REGION says why and what would narrow it). SQL rather than a\n"
        "    returned dict, so SQLFluff's jinja templater renders it as dbt does.\n"
        "-#}\n"
        "{% macro generated_notice_region_cases(column) -%}\n" + cases + "\n{%- endmacro %}\n"
    )


def render_all() -> dict[Path, str]:
    """{path: text} for every file this generator owns."""
    sources = notice_sources()
    areas = area_sources()
    area_keys = frozenset(source.key for source in areas)
    fields = _fields_seed()
    files: dict[Path, str] = {}
    by_club: dict[str, list[NoticeSource]] = {}
    areas_by_club: dict[str, list[NoticeSource]] = {}
    for source in sources:
        if source.hand_staged:
            continue
        by_club.setdefault(source.club, []).append(source)
        files[source.folder / "base" / f"{source.base_model}.sql"] = render_base(source)
        files[source.folder / f"{source.stg_model}.sql"] = render_stg(source, fields)
    for source in areas:
        areas_by_club.setdefault(source.club, []).append(source)
        files[source.folder / "base" / f"{source.base_model}.sql"] = render_base(source, area=True)
        files[source.folder / f"{source.stg_model}.sql"] = render_area_stg(source)
    for club in dict.fromkeys([*by_club, *areas_by_club]):
        club_sources, club_areas = by_club.get(club, []), areas_by_club.get(club, [])
        folder = STAGING_DIR / club / "notices"
        files[folder / f"_{club}_notices__sources.yml"] = render_sources_yml(club, club_sources + club_areas, area_keys)
        files[folder / "base" / f"_{club}_notices__base.yml"] = render_base_yml(club, club_sources + club_areas, area_keys)
        files[folder / f"_{club}_notices__models.yml"] = render_models_yml(club, club_sources, club_areas)
    files[READERS_SEED] = render_readers_seed(sources)
    files[UNION_MODEL] = render_union(sources)
    files[UNION_YML] = render_union_yml(sources)
    files[AREAS_UNION_MODEL] = render_areas_union(areas)
    files[AREAS_UNION_YML] = render_areas_union_yml()
    files[WORDING_MODEL] = render_wording(sources)
    files[WORDING_YML] = render_wording_yml(sources, fields)
    files[REGIONS_MACRO] = render_regions(sources)
    parts = _parts(sources)
    for number, part in enumerate(parts, start=1):
        files[CLOSURES_DIR / f"{_part_name(UNION_MODEL, number)}.sql"] = render_union_part(part, number, len(parts))
        files[WARNINGS_DIR / f"{_part_name(WORDING_MODEL, number)}.sql"] = render_wording_part(part, number, len(parts), fields)
    return files


def owned_on_disk() -> set[Path]:
    """Every file on disk this generator wrote: under a staging folder's notices/, its unions and their parts, the
    readers seed and the regions macro."""
    found = {path for path in STAGING_DIR.glob("*/notices/**/*") if path.is_file()}
    found |= set(CLOSURES_DIR.glob(f"{UNION_MODEL.stem.removesuffix('_unioned')}_part_*_unioned.sql"))
    found |= set(WARNINGS_DIR.glob(f"{WORDING_MODEL.stem.removesuffix('_unioned')}_part_*_unioned.sql"))
    owned = (
        READERS_SEED,
        UNION_MODEL,
        UNION_YML,
        WORDING_MODEL,
        WORDING_YML,
        REGIONS_MACRO,
        AREAS_UNION_MODEL,
        AREAS_UNION_YML,
    )
    return found | {path for path in owned if path.exists()}


def differences(files: dict[Path, str]) -> list[str]:
    problems = []
    for path, text in sorted(files.items()):
        if not path.exists():
            problems.append(f"missing: {path.relative_to(PIPELINE_DIR)}")
        elif path.read_text() != text:
            problems.append(f"differs: {path.relative_to(PIPELINE_DIR)}")
    for path in sorted(owned_on_disk() - set(files)):
        problems.append(f"no longer written: {path.relative_to(PIPELINE_DIR)}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 where a file on disk is not what this writes")
    args = parser.parse_args(argv)
    files = render_all()
    if args.check:
        problems = differences(files)
        for problem in problems:
            print(problem)
        return 1 if problems else 0
    for path in owned_on_disk() - set(files):
        path.unlink()
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists() or path.read_text() != text:
            path.write_text(text)
    print(f"{len(files)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
