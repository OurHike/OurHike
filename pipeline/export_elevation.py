"""Export a dense along-the-trail elevation profile from USGS 3DEP 1/3
arc-second (~10m) DEM tiles, read REMOTELY (see fetch_elevation.py - nothing
is downloaded; the tiles are Cloud-Optimized GeoTIFFs and only the blocks the
trail crosses are fetched), sampled every
SAMPLE_INTERVAL_METERS along the REAL centerline geometry - not just at the
existing 4,395 half-mile markers (data/raw/half_mile_points_from_springer.
geojson, README.md: ~2 points/mile). ROADMAP.md's elevation line names the
exact reason this exists: sparse half-mile-marker sampling under-counts real
gain/loss, the same failure mode other hiking apps' sparse sampling has.

Pipeline, mirroring patterns already established elsewhere in this repo:
1. Merge the real centerline.geojson's 3,025 raw segments via
   ST_LineMerge(ST_Union_Agg(...)) - the same DuckDB spatial primitives
   spike_corridor.py/export_poi.py/export_trails.py already use. Real-data
   gotcha (confirmed 2026-07-28): this does NOT collapse to one connected
   LineString - it merges into 558 separate pieces (114 of them under ~10m
   long), because real segment endpoints don't always touch exactly.
2. Since centerline.geojson carries no explicit trail-sequence field,
   ordered_oriented_parts() first puts those disconnected pieces into a
   rough south-to-north order using a straight Springer->Katahdin axis, and
   then - because #652 measured that approximation misplacing 18 stretches
   by more than ten miles - calibrate_parts_to_markers() re-orders,
   re-orients and re-scales every piece against ATC's own
   half_mile_points_from_springer `Measure` field, the one trail-sequence
   field the source data has. distance_mi is therefore ATC's own NOBO mile
   scale, held to it by a held-out accuracy gate (require_marker_agreement)
   on every run. See ORDERING.md for the measurements behind both halves.
3. Each ordered piece is reprojected to EPSG:5070 (NAD83 / Conus Albers -
   meters, the same CONUS-wide equal-distance choice spike_corridor.py/
   export_poi.py/export_trails.py already use) so shapely's .interpolate()
   walks real distance, not degrees - and so always_xy := true is needed on
   both transform legs (see README.md's "Gotcha hit and fixed" note:
   without it ST_Transform silently swaps lat/lon instead of erroring).
4. sample_points_along_parts() walks the ordered, reprojected pieces end to
   end, placing one sample point every SAMPLE_INTERVAL_METERS of cumulative
   distance. Known limitation: where two pieces are genuinely disconnected,
   the interval carries straight across that gap as if the pieces touched,
   rather than adding the real (unmeasured) gap distance - a bounded
   approximation worth naming plainly, not a crash risk.
   measure_cross_part_gaps() quantifies (never corrects) that same gap
   distance - main() logs the total and largest single gap so the size of
   the approximation is visible run-over-run, not just described in prose
   here.

   **Every sample records the piece it came from, and the first sample of
   each piece is written with `part_start: true` (#559).** Naming the seam
   is not decoration: because the distance axis carries straight across it,
   the step from the last sample of one piece into the first of the next
   looks exactly like terrain to anything reading elevations alone, and
   summing those steps put ~36,800 ft of climbing that nobody did into the
   published total - the largest a single +2,588 ft "step" across 25 m of
   ground. lib/elevation_gain.py and client/src/lib/elevationGain.ts both
   break their runs on it. A profile written before this existed carries no
   markers and is measured as it always was, which is the only honest
   reading of a file that does not say where its seams are.

   The ORDERING of the pieces was a separate, open problem (#652) until the
   marker calibration above closed it - ORDERING.md records what the source
   geometry actually looks like, why the graph-walking fixes failed, and
   why calibrating to ATC's markers is the one that worked. Marking the
   seams is independent of it and stays correct regardless.
5. Each sample point is reprojected back to lon/lat and looked up against
   the indexed DEM tiles via ElevationSampler, which reads each tile in the
   tile's OWN grid - the points are moved into the tile's CRS rather than the
   tile being warped into theirs, and only the blocks those points land in
   are read. See that class's docstring for the measurement that ended the
   WarpedVRT version of this step (#1287) and for what the new resampling
   costs. A point no indexed tile covers - a real DEM coverage gap - gets a
   null elevation, not a crash; it's kept in the output (not dropped) so the
   distance axis a client-side chart draws from stays continuous. main()
   counts what fraction of a run's points land null so a coverage
   regression is visible in elevation_manifest.json, not just noticed by
   eye.

Output: a compact JSON array of {distance_mi, elevation_ft} records, sorted
by distance (guaranteed by construction), to data/processed/
elevation_profile.json, with a SHA256 content hash and DEM-null-coverage
counts (null_elevation_count, null_elevation_pct) in data/processed/
elevation_manifest.json - matching export_trails.py's flat single-artifact
manifest shape (this module has exactly one output artifact, unlike
export_poi.py's per-poi_type or export_trails.py's geojson+fgb pair).

Intentionally manual-only (see TESTING.md): a full corridor run streams from
110 remote DEM tiles and takes roughly 25 minutes, mirroring
fetch_topo_quads.py + spike_raster_mosaic.py's own real-data verification
being a documented manual procedure, not a pytest case.
"""

import json
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

import duckdb
import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.windows import Window
from shapely import wkt as shapely_wkt
from shapely.geometry import LineString, MultiLineString, Point
from shapely.strtree import STRtree

from lib.elevation_gain import (
    DEFAULT_THRESHOLD_FT,
    DEFAULT_THRESHOLD_M,
    cumulative_gain_over_gaps,
    raw_cumulative_gain,
)
from lib.freshness_state import edition_key, elevation_marker
from lib.hashing import sha256_file
from lib.manifest_paths import to_manifest_path

ROOT = Path(__file__).parent
CENTERLINE_PATH = ROOT / "data" / "raw" / "centerline.geojson"
MARKERS_PATH = ROOT / "data" / "raw" / "half_mile_points_from_springer.geojson"
ELEVATION_INDEX_PATH = ROOT / "data" / "raw" / "elevation" / "tile_index.json"
OUT_PATH = ROOT / "data" / "processed" / "elevation_profile.json"
MANIFEST_PATH = ROOT / "data" / "processed" / "elevation_manifest.json"

# Same CRS choice as spike_corridor.py/export_poi.py/export_trails.py, for
# the same reason: EPSG:5070 (NAD83 / Conus Albers) is equal-area, meters,
# and appropriate for a CONUS-spanning distance calculation.
GEOGRAPHIC_CRS = "EPSG:4326"
PROJECTED_CRS = "EPSG:5070"

METERS_PER_MILE = 1609.344
METERS_PER_FOOT = 0.3048

# 50m intervals -> ~32.2 points/mile, vs. the real half-mile markers' ~2
# points/mile (README.md: 4,395 markers / 2,190 miles) - a >15x density
# increase. Chosen at 25m (tightened from 50m on 2026-07-29) - roughly
# 2.5x the source DEM's ~10m posting, which is about as dense as sampling
# can usefully get.
#
# There is a real ceiling here, and it is worth stating because "more
# samples" sounds strictly better and is not. Cumulative ascent sums every
# |delta elevation| along the line, so it accumulates EVERYTHING: DEM noise,
# vegetation artifacts, and the fact that the centerline sits a few metres
# from the real tread. Sample far below the DEM's own resolution and those
# errors compound into fake climbing - which is why hiking apps disagree so
# wildly on "total gain" for the same trail. Since that figure feeds the
# Naismith time estimate directly, an inflated one is not a cosmetic
# problem.
#
# 25m is dense enough to catch switchbacks and steep pitches the old 50m
# spacing smoothed over (the under-counting ROADMAP.md's elevation line
# exists to fix), while staying above the noise floor. Going finer would
# need a finer DEM, and see fetch_elevation.py's DATASET note for why 1m is
# the wrong answer there - not least that it has no coverage at all at the
# northern terminus.
#
# Cost: ~140,000 records for the full 2,190 miles, ~6MB of compact JSON and
# ~1MB gzipped - still trivial next to the 314MB background archive.
SAMPLE_INTERVAL_METERS = 25

# data/raw/half_mile_points_from_springer.geojson's real feature count
# (README.md's source table) - the sparse baseline this module exists to
# beat, referenced here (not just in comments) so main()'s own log output
# and the test suite can't silently drift apart from that real number.
HALF_MILE_MARKER_COUNT = 4395

# Real approximate trailhead coordinates (Springer Mountain, GA - the AT's
# southern terminus; Katahdin/Baxter Peak, ME - the northern terminus), used
# only as a rough south-to-north "trail axis" to order/orient the
# centerline's real disconnected segments (see ordered_oriented_parts) - not
# for anything requiring geodetic precision.
SPRINGER_LONLAT = (-84.1942, 34.6272)
KATAHDIN_LONLAT = (-68.9214, 45.9044)


def load_merged_trail_line(con: duckdb.DuckDBPyConnection, centerline_path: Path):
    """Read every real centerline.geojson feature (3,025 segments, one per
    maintaining-club-edited stretch - see README.md's source table) and
    merge touching segments into as few connected pieces as possible via
    ST_LineMerge(ST_Union_Agg(...)) - the same DuckDB spatial primitives
    spike_corridor.py/export_poi.py/export_trails.py already use elsewhere
    in this pipeline. See module docstring for the real gotcha this doesn't
    fully collapse to one LineString (558 pieces on the real data) - not a
    bug here, a real property of the raw source geometry."""
    con.execute(f"CREATE OR REPLACE TABLE _centerline AS SELECT * FROM ST_Read('{centerline_path.as_posix()}')")
    wkt = con.execute("SELECT ST_AsText(ST_LineMerge(ST_Union_Agg(geom))) FROM _centerline").fetchone()[0]
    return shapely_wkt.loads(wkt)


def _trail_axis_projection(lon: float, lat: float) -> float:
    """A rough scalar 'position along a straight Springer->Katahdin axis'
    for a (lon, lat) point - used only to order/orient centerline pieces
    south-to-north (see ordered_oriented_parts), never as a real distance
    measurement (the actual trail isn't straight - real cumulative distance
    comes from sample_points_along_parts' EPSG:5070 interpolation)."""
    dx = KATAHDIN_LONLAT[0] - SPRINGER_LONLAT[0]
    dy = KATAHDIN_LONLAT[1] - SPRINGER_LONLAT[1]
    return (lon - SPRINGER_LONLAT[0]) * dx + (lat - SPRINGER_LONLAT[1]) * dy


def ordered_oriented_parts(merged_geom) -> list[LineString]:
    """Turn load_merged_trail_line's output (a LineString, or - for the real
    data - a MultiLineString of disconnected pieces) into an ordered list of
    LineStrings running south-to-north: each piece is reversed if its own
    raw coordinates run north-to-south, then all pieces are sorted by their
    (now-consistent) starting point's _trail_axis_projection.

    This is only the pre-calibration pass now: #652 measured this
    approximation misplacing 18 stretches by more than ten miles (the AT's
    real north-south switchbacks are exactly what a straight-axis sort
    cannot see), so calibrate_parts_to_markers() re-orders, re-orients and
    re-scales its output against ATC's half-mile `Measure` field before
    anything downstream reads a mile. It is kept because pieces the markers
    cannot orient (fewer than two markers snapped) keep the orientation
    this gives them."""
    if isinstance(merged_geom, LineString):
        parts = [merged_geom]
    elif isinstance(merged_geom, MultiLineString):
        parts = list(merged_geom.geoms)
    else:
        raise TypeError(f"expected a (Multi)LineString from ST_LineMerge, got {type(merged_geom).__name__}")

    oriented = []
    for part in parts:
        coords = list(part.coords)
        if _trail_axis_projection(*coords[0]) > _trail_axis_projection(*coords[-1]):
            coords = coords[::-1]
        oriented.append(LineString(coords))
    oriented.sort(key=lambda line: _trail_axis_projection(*line.coords[0]))
    return oriented


def reproject_lines_to_meters(con: duckdb.DuckDBPyConnection, lines: list[LineString]) -> list[LineString]:
    """Bulk-reproject every ordered/oriented WGS84 piece to EPSG:5070 in one
    round trip rather than one query per piece. always_xy := true on both
    transform legs - see README.md's "Gotcha hit and fixed" note: without it
    ST_Transform silently swaps lat/lon instead of erroring.

    Loads via con.register() on a dict of numpy arrays, not con.executemany()
    - a real gotcha found while building this module (2026-07-28):
    executemany() measured ~13s for ~10,000 rows in this environment (~1.3ms/
    row of pure per-statement overhead), while registering the same data as
    a queryable relation and reading it back in one query measured ~0.01s -
    a >1000x difference that matters once a run means tens of thousands of
    rows, not the few hundred/thousand export_poi.py's/export_trails.py's
    own executemany() calls handle."""
    idx = np.arange(len(lines))
    wkts = np.array([line.wkt for line in lines], dtype=object)
    con.register("_parts_src", {"idx": idx, "wkt": wkts})
    try:
        rows = con.execute(f"""
            SELECT idx, ST_AsText(ST_Transform(ST_GeomFromText(wkt), '{GEOGRAPHIC_CRS}', '{PROJECTED_CRS}', always_xy := true))
            FROM _parts_src ORDER BY idx
        """).fetchall()
    finally:
        con.unregister("_parts_src")
    return [shapely_wkt.loads(wkt) for _, wkt in rows]


# --- Marker calibration of the mile axis (#652) --------------------------
#
# The centerline carries no trail-sequence field, but ATC publishes one in
# the only form the source data has: half_mile_points_from_springer's
# `Measure` - 4,395 points, each stamped with ATC's own NOBO mile. Measured
# 2026-08-18 against the live layers, the markers sit ON the centerline
# (p99 marker->nearest-piece distance 0.0 m, max 3.4 m), so snapping each
# marker to its piece is unambiguous, and 100 m is ~30x the worst real
# offset - wide enough to survive upstream jitter, narrow enough that a
# marker cannot land on the wrong piece except where two pieces genuinely
# overlap, where either is as good.
MARKER_SNAP_MAX_M = 100.0


class CalibratedPart(NamedTuple):
    """One centerline piece, oriented so ATC's mile increases along it, plus
    the marker control points that map distance-along to ATC's mile scale.

    `alongs_mi`/`miles` are parallel arrays: along-distance (miles) of each
    snapped marker on `line`, and ATC's `Measure` there. mile_at() linearly
    interpolates between them and extrapolates past the ends at unit slope -
    so between markers the piece's own geometric spacing is preserved (the
    warp is bounded by the geometry-vs-wheel disagreement over one half-mile
    gap), and a piece's already-correct interior is shifted, never
    reshaped."""

    line: LineString
    alongs_mi: np.ndarray
    miles: np.ndarray

    def mile_at(self, along_m):
        along_mi = np.asarray(along_m, dtype=float) / METERS_PER_MILE
        if len(self.alongs_mi) == 1:
            out = self.miles[0] + (along_mi - self.alongs_mi[0])
        else:
            out = np.interp(along_mi, self.alongs_mi, self.miles)
            lo, hi = self.alongs_mi[0], self.alongs_mi[-1]
            out = np.where(along_mi < lo, self.miles[0] + (along_mi - lo), out)
            out = np.where(along_mi > hi, self.miles[-1] + (along_mi - hi), out)
        return float(out) if np.isscalar(along_m) or np.ndim(along_m) == 0 else out

    @property
    def start_mile(self) -> float:
        return self.mile_at(0.0)


def load_half_mile_markers(con: duckdb.DuckDBPyConnection, markers_path: Path) -> tuple[list[Point], np.ndarray]:
    """ATC's half-mile markers as EPSG:5070 points plus their `Measure`
    miles. Loud when the file is missing or empty rather than degrading to
    the uncalibrated axis: an axis that silently loses its calibration is
    #652 coming back with nothing logging that it did.

    A marker with no `Measure` is refused too. It reads as NaN, and
    _calibrated_part's running max carries a NaN into every later mile of its
    piece (#1811 section 4). stg_atc__half_mile_markers' not_null test stops
    the dbt build on the same row. ATC's layer has never held one: 0 of 4,395
    markers, measured 2026-10-02."""
    if not markers_path.exists():
        raise FileNotFoundError(
            f"{markers_path} is missing - the mile axis is calibrated against ATC's "
            "half-mile markers (#652) and cannot be built without them. "
            "fetch_all.py fetches the layer."
        )
    features = json.loads(markers_path.read_text())["features"]
    if not features:
        raise ValueError(f"{markers_path} has no features - refusing to build an uncalibrated mile axis (#652).")
    unmeasured = [f["properties"].get("Point_ID") for f in features if f["properties"].get("Measure") is None]
    if unmeasured:
        raise ValueError(
            f"{len(unmeasured)} of {len(features)} half-mile markers in {markers_path} have no Measure "
            f"(Point_ID {', '.join(str(point_id) for point_id in unmeasured[:5])}) - refusing to build "
            "a mile axis from them, because one turns every later mile of its piece into NaN (#1811)."
        )
    idx = np.arange(len(features))
    xs = np.array([f["geometry"]["coordinates"][0] for f in features])
    ys = np.array([f["geometry"]["coordinates"][1] for f in features])
    miles = np.array([f["properties"]["Measure"] for f in features], dtype=float)
    con.register("_markers_src", {"idx": idx, "x": xs, "y": ys})
    try:
        rows = con.execute(f"""
            SELECT idx, ST_X(g), ST_Y(g) FROM (
                SELECT idx, ST_Transform(ST_Point(x, y), '{GEOGRAPHIC_CRS}', '{PROJECTED_CRS}', always_xy := true) AS g
                FROM _markers_src
            ) ORDER BY idx
        """).fetchall()
    finally:
        con.unregister("_markers_src")
    return [Point(x, y) for _, x, y in rows], miles


def _snap_markers_to_parts(
    parts_meters: list[LineString], marker_points: list[Point], marker_miles: np.ndarray
) -> dict[int, list[tuple[float, float]]]:
    """part index -> [(along_m, mile)] for every marker within
    MARKER_SNAP_MAX_M of that part, along-sorted."""
    tree = STRtree(parts_meters)
    snapped: dict[int, list[tuple[float, float]]] = {}
    for point, mile in zip(marker_points, marker_miles):
        index = int(tree.nearest(point))
        part = parts_meters[index]
        if part.distance(point) <= MARKER_SNAP_MAX_M:
            snapped.setdefault(index, []).append((part.project(point), mile))
    for pairs in snapped.values():
        pairs.sort()
    return snapped


def _calibrated_part(line: LineString, pairs: list[tuple[float, float]]) -> tuple[CalibratedPart, bool]:
    """Calibrate one piece from its along-sorted (along_m, mile) pairs.
    Returns the calibrated part and whether the line was reversed.

    With two or more markers the piece is oriented by them - reversed when
    mile falls as along grows - which is what catches the 33 real switchback
    pieces the straight-axis heuristic mis-orients (measured 2026-08-18).
    With one marker the incoming orientation is kept: one point carries no
    direction. Marker miles are made monotone with a running max before
    interpolation; the jitter this absorbs is small (anchor-spread p95
    median 60 m per piece, same measurement)."""
    alongs = np.array([a for a, _ in pairs], dtype=float)
    miles = np.array([m for _, m in pairs], dtype=float)
    reversed_ = len(pairs) >= 2 and np.polyfit(alongs, miles, 1)[0] < 0
    if reversed_:
        line = LineString(list(line.coords)[::-1])
        alongs = line.length - alongs
        order = np.argsort(alongs)
        alongs, miles = alongs[order], miles[order]
    miles = np.maximum.accumulate(miles)
    return CalibratedPart(line, alongs / METERS_PER_MILE, miles), reversed_


def calibrate_parts_to_markers(
    parts_meters: list[LineString], marker_points: list[Point], marker_miles: np.ndarray
) -> list[CalibratedPart]:
    """Order, orient, and scale every piece by ATC's own mile field (#652).

    This replaces the straight Springer->Katahdin projection as the thing
    that decides trail order. What it changes and what it leaves alone,
    which is the shape the fix was asked for in: pieces already in the right
    relative order keep that order and keep their internal geometric
    spacing - a correct piece's miles change only by the offset that brings
    them onto ATC's scale. The 18 stretches the projection had more than ten
    miles out of place land where ATC says they are.

    Pieces no marker snapped to - 182 of 558 on the real data, 7.5 mi in
    total, none longer than 0.43 mi - are anchored from the nearest marker
    outright: mile error there is bounded by the marker spacing plus the
    piece's own length, a fraction of a mile on a fraction of a percent of
    the trail, against the median 7.7 mi the uncalibrated axis measured."""
    snapped = _snap_markers_to_parts(parts_meters, marker_points, marker_miles)
    marker_tree = STRtree(marker_points)
    calibrated = []
    for index, line in enumerate(parts_meters):
        pairs = snapped.get(index)
        if not pairs:
            nearest = int(marker_tree.nearest(line))
            pairs = [(line.project(marker_points[nearest]), float(marker_miles[nearest]))]
        calibrated.append(_calibrated_part(line, pairs)[0])
    calibrated.sort(key=lambda cal: cal.start_mile)
    return calibrated


def measure_marker_agreement(parts_meters: list[LineString], marker_points: list[Point], marker_miles: np.ndarray) -> dict:
    """How accurately the calibrated axis reproduces ATC's miles, measured
    honestly: each piece is calibrated from its even-indexed markers only
    and scored on the odd-indexed ones it never saw. Scoring the fit on its
    own control points would measure nothing - interpolation passes through
    them by construction.

    Returns holdout count and median/p95/max absolute error in miles.
    Reference figures from the real data (2026-08-18): median 0.003 mi,
    p95 0.055 mi, max 0.497 mi over 2,022 held-out markers - against the
    uncalibrated axis's median 7.7 mi and max 101.8 mi (#652)."""
    snapped = _snap_markers_to_parts(parts_meters, marker_points, marker_miles)
    errors = []
    for index, pairs in snapped.items():
        if len(pairs) < 4:
            continue
        fitted, reversed_ = _calibrated_part(parts_meters[index], pairs[::2])
        for along_m, mile in pairs[1::2]:
            oriented_along = fitted.line.length - along_m if reversed_ else along_m
            errors.append(abs(fitted.mile_at(oriented_along) - mile))
    scored = len(errors)
    errors = np.array(errors) if errors else np.array([0.0])
    return {
        "holdout_marker_count": scored,
        "holdout_median_mi": float(np.median(errors)),
        "holdout_p95_mi": float(np.percentile(errors, 95)),
        "holdout_max_mi": float(errors.max()),
    }


# The gate on measure_marker_agreement's holdout error. Reasoned from the
# 2026-08-18 real-data measurement above, with 4-15x headroom over what was
# observed so upstream data drift does not flap the build - while staying
# 15x under the smallest error the uncalibrated fault produced at median,
# so a return of #652 cannot pass.
MARKER_HOLDOUT_MAX_MEDIAN_MI = 0.05
MARKER_HOLDOUT_MAX_P95_MI = 0.25
MARKER_HOLDOUT_MAX_MI = 1.0


def require_marker_agreement(agreement: dict) -> None:
    """The accuracy gate: refuse to publish an axis that stopped agreeing
    with ATC's own miles. A quietly-degraded calibration is the one failure
    mode worse than the fault it fixed, because this time the code would
    claim to be calibrated.

    An axis that held nothing out clears every bar with three errors of 0.0,
    so it passes with a loud line rather than a refusal: the same answer as
    int_trail_lines__mile_axis_holdout_warns_when_it_scored_nothing gives in
    production and UA (the maintainer's choice there, 2026-10-15)."""
    if agreement["holdout_marker_count"] == 0:
        print(
            "WARNING: no piece of the centerline has the four half-mile markers it takes to hold one out, "
            "so nothing scored this mile axis against ATC's miles (#1811)."
        )
    breaches = []
    if agreement["holdout_median_mi"] > MARKER_HOLDOUT_MAX_MEDIAN_MI:
        breaches.append(f"median {agreement['holdout_median_mi']:.3f} mi > {MARKER_HOLDOUT_MAX_MEDIAN_MI}")
    if agreement["holdout_p95_mi"] > MARKER_HOLDOUT_MAX_P95_MI:
        breaches.append(f"p95 {agreement['holdout_p95_mi']:.3f} mi > {MARKER_HOLDOUT_MAX_P95_MI}")
    if agreement["holdout_max_mi"] > MARKER_HOLDOUT_MAX_MI:
        breaches.append(f"max {agreement['holdout_max_mi']:.3f} mi > {MARKER_HOLDOUT_MAX_MI}")
    if breaches:
        raise SystemExit(
            "Mile axis no longer agrees with ATC's half-mile markers on held-out points: "
            + "; ".join(breaches)
            + ". Refusing to publish a mis-calibrated axis (#652). Inspect the fetched "
            "centerline and half_mile_points_from_springer layers for upstream changes."
        )


def gated_axis(
    parts_meters: list[LineString], marker_points: list[Point], marker_miles: np.ndarray
) -> tuple[list[CalibratedPart], dict]:
    """The calibrated axis and its held-out agreement, or a refusal.

    The one door to the axis, so no exporter publishes an A.T. mile off a
    calibration nobody scored. Until #1811 only export_elevation.py ran the
    gate, and publish-vector-data.yml skips that step when include_elevation
    is off, while the POI, spur and vertex miles off the same axis still
    published. int_trail_lines__mile_axis_holdout sits upstream of every A.T.
    mile in the same way."""
    agreement = measure_marker_agreement(parts_meters, marker_points, marker_miles)
    require_marker_agreement(agreement)
    return calibrate_parts_to_markers(parts_meters, marker_points, marker_miles), agreement


def calibrated_trail_axis(con: duckdb.DuckDBPyConnection, centerline_path: Path, markers_path: Path) -> list[CalibratedPart]:
    """The one mile axis everything shares (#652, #753): merge the
    centerline, orient/order/scale it by ATC's half-mile markers, and refuse
    it if it no longer agrees with them (gated_axis). export_poi's POI mile,
    export_spurs' junction mile and export_trails' vertex miles come off this
    function, and the elevation profile's distance_mi off the same two calls,
    which is what makes them one measurement."""
    merged = load_merged_trail_line(con, centerline_path)
    parts_meters = reproject_lines_to_meters(con, ordered_oriented_parts(merged))
    marker_points, marker_miles = load_half_mile_markers(con, markers_path)
    return gated_axis(parts_meters, marker_points, marker_miles)[0]


def sample_points_along_parts(parts_meters: list[LineString], interval_m: float) -> list[tuple[float, Point, int]]:
    """Walk every ordered piece (already reprojected to meters) end to end,
    placing one sample point every interval_m of cumulative distance via
    shapely's .interpolate() - the actual dense along-the-line sampling this
    module exists for, in place of the existing 4,395 sparse half-mile
    markers. See module docstring for the known cross-gap limitation. Robust
    to a degenerate (zero-length) piece - it just contributes no points and
    no distance, rather than looping forever or crashing.

    Each sample carries the index of the piece it came from, and that is the
    whole of #559's fix. The distance axis carries straight across the gap
    between two pieces as though they touched, so the step between the last
    sample of one and the first of the next looks exactly like terrain to
    anything reading elevations alone - which is how ~36,800 ft of phantom
    climb ended up in the published gain. The walk is the only place that
    knows where the seams are, so it is the only place that can say.
    """
    samples: list[tuple[float, Point, int]] = []
    cumulative_before = 0.0
    pending = 0.0
    for index, part in enumerate(parts_meters):
        length = part.length
        d = pending
        while d <= length:
            samples.append((cumulative_before + d, part.interpolate(d), index))
            d += interval_m
        pending = d - length
        cumulative_before += length
    return samples


def reproject_points_to_wgs84(
    con: duckdb.DuckDBPyConnection, samples_meters: list[tuple[float, Point]]
) -> list[tuple[float, float]]:
    """Bulk-reproject every sampled point back to lon/lat (EPSG:4326) - the
    CRS the tile index states its footprints in, and the one ElevationSampler
    transforms out of into each tile's own grid - in one round trip rather
    than one query per point.
    See reproject_lines_to_meters' docstring for why this registers a dict
    of numpy arrays instead of using con.executemany() - the same >1000x
    real performance gap applies here, and matters more: a full corridor run
    means tens of thousands of points, not hundreds of trail pieces."""
    idx = np.arange(len(samples_meters))
    xs = np.array([pt.x for _, pt, _part in samples_meters])
    ys = np.array([pt.y for _, pt, _part in samples_meters])
    con.register("_sample_points_src", {"idx": idx, "x": xs, "y": ys})
    try:
        rows = con.execute(f"""
            SELECT idx, ST_X(geom), ST_Y(geom) FROM (
                SELECT idx, ST_Transform(ST_Point(x, y), '{PROJECTED_CRS}', '{GEOGRAPHIC_CRS}', always_xy := true) AS geom
                FROM _sample_points_src
            ) ORDER BY idx
        """).fetchall()
    finally:
        con.unregister("_sample_points_src")
    return [(lon, lat) for _, lon, lat in rows]


def index_elevation_tiles(index_path: Path) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Read fetch_elevation.py's tile index and return (source, bounds) pairs
    ready for ElevationSampler.

    The "source" is a `/vsicurl/` URL, not a local file. Nothing is
    downloaded: 3DEP tiles are Cloud-Optimized GeoTIFFs, so rasterio reads
    them in place over HTTP and pulls only the 512x512 blocks the trail
    actually crosses. Measured on real centerline points, that is ~10 ms per
    sample - roughly 25 minutes for the whole corridor, against ~24 GB and a
    lot longer to fetch whole 1-degree tiles and read a thin line through
    them. See fetch_elevation.py's module docstring for the full reasoning,
    including why 1m DEM was rejected.

    Bounds come from the index rather than by opening each tile: opening 110
    remote rasters just to read their headers would cost a round trip each,
    and TNM already gave us the footprint.
    """
    entries = json.loads(index_path.read_text())
    return [(_gdal_source(entry["url"]), tuple(entry["bounds"])) for entry in entries]


def _gdal_source(url: str) -> str | Path:
    """`/vsicurl/`-prefix a remote URL so GDAL range-reads it; hand a local
    entry back as a real Path.

    The Path matters on Windows: given the string "C:/tmp/x.tif" GDAL parses
    "C:" as a URL scheme and fails with a port-number error. A Path object is
    never URL-parsed. Keeping this conditional rather than always prefixing is
    also what lets tests point the sampler at local fixture rasters.
    """
    return f"/vsicurl/{url}" if url.startswith(("http://", "https://")) else Path(url)


def _bounds_contains_point(bounds: tuple[float, float, float, float], lon: float, lat: float) -> bool:
    xmin, ymin, xmax, ymax = bounds
    return xmin <= lon <= xmax and ymin <= lat <= ymax


# --- Reading the DEM ------------------------------------------------------
#
# GDAL configuration for reading a Cloud-Optimized GeoTIFF over HTTP. Nothing
# else in pipeline/ set a GDAL option before this (grepped 2026-09-08: zero
# hits), so these are new, and each is here for a named reason rather than
# because a tuning post listed it. Every one of them is documented GDAL
# behaviour rather than anything measured here - what was measured is the
# block reading below, not these:
#
#   GDAL_DISABLE_READDIR_ON_OPEN=EMPTY_DIR - without it GDAL lists the
#     containing "directory" on every /vsicurl/ open, hunting for sidecars
#     (.aux.xml, .ovr, .msk). Against an S3 prefix that is an extra request
#     per open, and this sampler opens one handle per tile per run.
#   CPL_VSIL_CURL_ALLOWED_EXTENSIONS=.tif - the other half of the same thing:
#     /vsicurl refuses to reach for any other extension locally, instead of
#     asking the bucket about files 3DEP does not publish.
#   GDAL_HTTP_MERGE_CONSECUTIVE_RANGES=YES, GDAL_HTTP_MULTIRANGE=YES - the
#     blocks a trail crosses inside one tile are frequently adjacent, and
#     these let GDAL ask for a run of them in one HTTP range request.
#   VSI_CACHE=TRUE with VSI_CACHE_SIZE - a per-file-handle read cache, so two
#     sample points landing in the same block do not fetch it twice. 4 MB is
#     four 512x512 float32 blocks (512*512*4 = 1 MiB each), enough for the
#     handful a single tile's points touch at once and small enough that the
#     buffer is not itself the memory problem. The handle is closed as soon as
#     that tile's points are read (see _read_tile) so these do not accumulate
#     across an index of hundreds of tiles.
GDAL_READ_OPTIONS = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    "GDAL_HTTP_MULTIRANGE": "YES",
    "VSI_CACHE": "TRUE",
    "VSI_CACHE_SIZE": 4_000_000,
}

# How many tiles one sample_many reads at once.
#
# What this parallelises is waiting, not arithmetic: a /vsicurl read spends
# nearly all of its time on an HTTP round trip, and GDAL releases the GIL
# across that wait and across block decompression, so threads overlap where
# processes would only add copies of the point list. Each worker opens its own
# dataset because rasterio datasets are not safe to share between threads -
# which costs nothing here, since the sampler already opened one handle per
# tile.
#
# 8 is picked, not derived - `@unvalidated`. What would settle it is one real
# export timed at 1, 4, 8 and 16 workers against the USGS bucket, which needs
# the network this sandbox does not have. Modest on purpose: the bucket is
# somebody else's, and a sampler that opens sixty connections to it is a
# neighbour nobody asked for.
DEFAULT_TILE_WORKERS = 8

# The shared per-point sample cache, written beside the tile index it was
# sampled against (see ElevationSampler.for_index for why "beside" rather than
# a fixed path). data/raw/elevation/ is already carried between runs by
# publish-vector-data.yml's FETCH_OUTPUTS as a whole directory, so this needs
# no cache-list change - checked against that file 2026-09-08.
#
# WHAT IT COSTS, since a cache that is itself a problem is worth naming before
# somebody finds it. One entry is a key of about 36 characters, each point
# keyed exactly (SAMPLE_CACHE_KEYS has the measurement), a
# value of up to 17 digits and three separators - call it 60 bytes of JSON.
# Run #88 sampled 138,695 points for the A.T. profile (measured, 2026-09-08),
# so that half is about 8 MB (Reasoned: the count times 60 bytes). The
# junction-graph half is `sum(round(length_m / 25) + 1)` over 468,743 edges,
# and **nobody has computed it** - `@unvalidated`. The first real run settles
# it in two ways at once: the sampler's own log line prints the point count,
# and the file is there to measure. If it turns out to be hundreds of
# megabytes, the answer is a shape that can be appended to rather than a
# policy for throwing points away - a cache that forgets is a cache that
# re-reads, which is the thing this exists to stop.
SAMPLE_CACHE_NAME = "samples.json"
SAMPLE_CACHE_PATH = ELEVATION_INDEX_PATH.parent / SAMPLE_CACHE_NAME

# What a samples.json key is, written into the file as its `keys` field: the
# point itself (the maintainer, 2026-10-09). Each
# coordinate is written as Python's repr writes a double, the shortest text
# that reads back to that same double, so two points share a key only when
# they are one point, and a lookup can only ever answer the point that was
# asked. (0.0 and -0.0 are one point under two keys, which costs a read and
# never a wrong answer.)
#
# WHAT IT REPLACED. A point was once keyed to 6 decimals, and a
# key held the pixel of the first point asked under it and gave it to every
# later one, on the argument that two points under one key lie within ~0.11 m.
# But the read is nearest-neighbour, so a point answered from a key its
# neighbour wrote across a 3DEP pixel edge takes the next pixel's value: the
# step between two pixels ~10 m apart, not the ground's rise across 0.11 m.
# Monthly run 30 (refresh-reference.yml 37772454847) answered all 22,000,918
# of its points from a cache earlier runs wrote, and 133 samples on 123
# junction-graph edges carried the neighbouring pixel's value, up to 19 ft on
# one sample and 15 ft on one edge's gain, in both directions (Measured
# 2026-10-08 by reading those samples cold); its parity, today's exporters on
# a cold cache, answered 304 graph points from keys the A.T. profile had asked
# (its log). Commit 38467bc7 made step_dem_sampling.py re-read every point
# whose 6-decimal key could hold another pixel. Under this key no point can be
# answered for another, so that re-read is gone and the dbt lane reads through
# this cache under the same rule as every exporter.
#
# WHAT IT COSTS. A point that differs from another only in the last bits of a
# double is now read on its own. Measured 2026-10-09 in this sandbox on 3,000
# synthetic pairs of edges meeting at a vertex given at 6 decimals, sampled by
# export_network_elevation.edge_sample_points: both edges sampled the shared
# vertex as the same double at all 3,000, and the 198,272 points asked held
# 195,272 keys under either rule, so no read was added. Synthetic lines, not
# the real graph. The keys are longer: 35.6 characters on those points against
# 20.0, about 16 more bytes an entry in the file and in memory. And slower to
# make: 1.05 us a point against 0.54 on 200,000 random points the same day,
# which over run 30's 22,000,918 is about 11 s (Reasoned from that rate).
#
# A FILE FROM BEFORE NEVER ANSWERS. An old key can equal a new one:
# "-84.150001,34.650001" is the 6-decimal key every point within half a
# millionth of a degree of that one was stored under, and that one point's
# exact key as well. So _load_sample_cache reads a file only when its `keys`
# is this value, every file written under the old keys carries none and is
# discarded whole, and the first run after it reads every point from the
# tiles, as the first run after a re-fly does.
SAMPLE_CACHE_KEYS = "exact"


def _cache_key(lon: float, lat: float) -> str:
    """The sample cache's key for a point: its own lon then lat, each as repr
    writes the double (SAMPLE_CACHE_KEYS), in the argument order the sampler
    takes. float() first, so a numpy double is keyed as the Python float it
    equals, never as "np.float64(...)". (fetch_trail_water.py's EPQS cache
    keys lat-first at 6 decimals; they are different files and neither reads
    the other.)"""
    return f"{float(lon)!r},{float(lat)!r}"


def _is_a_stored_sample(value) -> bool:
    """Whether a value read back out of the cache file can be an elevation at
    all: a null, or a finite real number. Nothing else.

    THE FINITENESS IS THE WHOLE POINT, and it is the raster read's own guard
    standing at the second door. `json.loads` reads the bare tokens `NaN` and
    `Infinity` back as floats without complaining, so a file carrying one
    would hand `sample_many` a value `_read_tile` refuses at the tile - and
    `build_profile` would divide it by METERS_PER_FOOT, round it, and put it
    in elevation_profile.json, where `json.dumps` writes it back out as the
    same bare token and `JSON.parse` on the phone rejects the entire profile
    (#659 - a literal NaN in the profile artifact takes the client down).
    Checked in this sandbox 2026-09-09 against a hand-written cache file: both
    tokens were served as elevations and both reached the published record.
    This cache is the one path a value takes into that artifact without
    passing through the tile read, so it carries the tile read's guard.

    NOTHING HAS WRITTEN SUCH A FILE, and this is not a sighting. The writer
    here cannot produce one, because every value it stores came through that
    guard. It is the same reasoning that widened the guard in `_read_tile`
    from NaN to every non-finite float: a JSON round trip that can produce one
    can produce the other, and unlike that one this round trip outlives the
    run that made it - the file sits in data/raw/elevation/ across runs, and
    across whatever code wrote it last.

    A bool is refused deliberately. `True` is an instance of `int` in Python
    and would otherwise be served as an elevation of one metre.
    """
    if value is None:
        return True
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _load_sample_cache(path: Path, marker: str | None) -> dict[str, float | None]:
    """The stored samples, or {} when they cannot be trusted for this index.

    THE WHOLE CACHE IS DISCARDED RATHER THAN MERGED when the marker moves. The
    marker is lib/freshness_state.py's `elevation_marker` - the sorted, joined
    set of per-cell editions the index pins - so a difference means the index
    is not the one this file was sampled against. Merging would keep serving a
    moved cell's old elevations from the entries that happen to be in the
    file, which is the one failure this cache could cause that a hiker would
    feel: a profile that is confidently wrong about ground that has been
    re-surveyed. Re-reading everything costs a run; keeping a stale sample
    costs trust in the number.

    WHAT MOVES THE MARKER IS THE SET AND NOT ONLY THE EDITIONS, which is worth
    saying plainly because "the cache survives everything except a re-fly" is
    the reading the sentence above invites and is wrong. `elevation_marker`
    joins one key per indexed cell, so adding or dropping a cell moves it too
    (checked directly, 2026-09-09: adding a second entry changed the marker
    with neither cell's `last_modified` touched). fetch_elevation.py rebuilds
    the index from the corridor and the network extent on every run, so the
    first run after a trail system is registered - the #1311 event itself,
    where the index went from ~110 cells to 473 - discards the whole file and
    re-reads every point. That is the cautious direction and it is deliberate:
    a per-cell cache that survived the set changing would have to know which
    cell each point was answered from, which is exactly the bookkeeping
    `_sources_with_no_pinned_edition` shows costs a pass over the candidates.
    What it is not is free, and a run that reads everything after an index
    grew is that, not a bug.

    A `None` marker is refused for the same reason. It means the index is not
    there to be keyed against, and a cache nothing can invalidate must not
    serve a safety path.

    A FILE KEYED UNDER ANOTHER RULE IS DISCARDED WHOLE TOO: its `keys` must be
    SAMPLE_CACHE_KEYS. Every file written under the old keys keyed a point to
    6 decimals and carries no `keys`, and one of its keys can be the exact key
    of a point it was never read at (SAMPLE_CACHE_KEYS says how), so not one
    entry of it is served.

    WHAT THIS GUARD CANNOT SEE is a marker that is present and edition-blind:
    a cell whose HEAD failed contributes a constant to it, so the marker holds
    still while that cell's ground moves. That is handled where the entries
    are still visible, in _sources_with_no_pinned_edition, and not here - a
    marker string cannot tell you which of its parts pinned anything.

    An unreadable or unexpected file is treated as no cache at all rather than
    raising: this is an optimisation, and a corrupt optimisation should cost
    a slow run, never the export. "Unexpected" includes a single value that
    could not be an elevation (see _is_a_stored_sample) - and the whole file
    goes, not that entry, for the same reason a moved marker takes the whole
    file: one impossible value means nothing here wrote it, and there is no
    argument for trusting the rest of what that producer left.
    """
    if marker is None or not path.exists():
        return {}
    try:
        stored = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(stored, dict) or stored.get("keys") != SAMPLE_CACHE_KEYS or stored.get("marker") != marker:
        return {}
    samples = stored.get("samples")
    if not isinstance(samples, dict) or not all(_is_a_stored_sample(value) for value in samples.values()):
        return {}
    return samples


def _write_sample_cache(path: Path, marker: str | None, samples: dict[str, float | None]) -> None:
    """Write the cache atomically - the same temp-file-then-replace idiom
    fetch_trail_water.py's `_write_elevation_cache` uses, for the same reason:
    a run killed partway through (which is exactly what #1287 was) must leave
    the previous cache intact rather than a half-written file the next run
    would refuse to parse. `keys` says which rule the keys were written under,
    so a later rule can refuse this file (_load_sample_cache)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"keys": SAMPLE_CACHE_KEYS, "marker": marker, "samples": samples}))
    tmp.replace(path)


def _sources_with_no_pinned_edition(index_path: Path) -> frozenset[str | Path]:
    """The indexed tiles whose edition the marker CANNOT pin, as the sampler
    names them (`_gdal_source`), so their samples can be kept out of the file.

    THIS IS THE ONE HOLE IN "A CHANGED MARKER DISCARDS THE CACHE", and it is
    a hole a documented, tolerated failure opens. `elevation_marker` is built
    from `edition_key`, which answers `n35w084:<Last-Modified>` for a stamped
    cell and, for a `current/` filename with no `last_modified`, falls back to
    `USGS_13_n35w084.tif:` - a constant that says nothing about which edition
    is behind that URL. fetch_elevation.stamp_last_modified() leaves exactly
    that when a HEAD fails, and promises there that "a network problem costs
    freshness detail and never the elevation profile". Cache those cells'
    samples and the promise stops being true: two runs whose HEAD for one cell
    failed both times share a marker, and USGS re-flying that cell between
    them is served from the file. Reproduced in this sandbox 2026-09-09 - the
    tile's pixels changed from 515 m to 901 m and the second run published
    515 m - which is why this exists rather than a paragraph saying it is
    unlikely.

    Scoped to the cells rather than the whole file on purpose. Refusing the
    entire cache because one of 473 HEADs flaked would put the two per-edge
    steps back on the full re-read that #1287 - "Export the climb along each
    graph edge" hangs indefinitely, reproducibly, on the UA publish - was
    killed by, to protect points that cell never touched.
    """
    entries = json.loads(Path(index_path).read_text())
    return frozenset(
        _gdal_source(entry["url"])
        for entry in entries
        # Truthy after the colon means the key carries an edition: a
        # Last-Modified, or the dated filename form 3DEP used before #550.
        # Empty means edition_key had nothing to pin it with.
        if not edition_key(entry["url"], entry.get("last_modified")).rsplit(":", 1)[-1]
    )


class ElevationSampler:
    """Samples elevation at arbitrary (lon, lat) points from the indexed
    DEM tiles (local paths or remote /vsicurl/ URLs - see
    index_elevation_tiles).

    HOW IT READS, AND WHY THAT CHANGED (#1287 - Export the climb along each
    graph edge hangs indefinitely, reproducibly, on the UA publish)

    This class used to open one WarpedVRT per tile, reprojecting the whole
    tile into EPSG:4326, and read a single window spanning the bounding box of
    every point that tile covered. For the A.T. that box is a thin diagonal
    ribbon and the cost is invisible. For a nationwide junction graph it is
    the tile.

    Measured from a sandbox against two real USGS tiles, 2026-09-08/09. Both
    are 10812x10812 float32, EPSG:4269, LZW, internally tiled in 512x512
    blocks with overviews [2,4,8,16,32]; what differs is the SHAPE of the 400
    points asked of each, and the shape is the whole finding:

                                       warped bbox        touched blocks
      n46w069, spread across the tile   38.6 s  94.5 Mpx   0.01 s  39 blocks
      n35w084, a thin line in a corner   0.4 s   1.2 Mpx   0.00 s   5 blocks

    The first row is the junction graph's shape, the second the A.T.'s. That
    asymmetry is why the A.T. profile still finished in 5:00 on the run whose
    per-edge climb step was killed at the job timeout having printed nothing
    (runs #91/#92, 2026-09-08; the 5:00 is that run's own "Export elevation
    profile" step): the step was not hung, it was reading tiles whole, across
    a graph that had gone from 37,134 edges to 468,743.

    An EARLIER probe of the same kind, the one issue #1311 - "The vector build
    went from 20 to 108 minutes in twelve days" - was written from, put 400
    diagonal points across n35w084 and timed the warped bbox read at 65.1 s
    against under 0.1 s for the 39 blocks they land in. Both probes are kept
    because they disagree by 1.7x on the same question, which is the size of
    the noise a single sandbox timing carries; what neither of them is is a
    measurement of the runner.

    So the points are moved into the tile's grid rather than the tile into
    theirs: each tile's points are transformed from EPSG:4326 into that tile's
    own CRS, mapped to row/col through the tile's transform, grouped by the
    tile's own block shape, and read one block at a time - so the bytes
    fetched are proportional to the ground actually touched.

    WHAT THAT COSTS, SAID PLAINLY. It is a different resampling: nearest
    neighbour in the source grid, where the WarpedVRT read nearest neighbour
    in a reprojected grid. Two measurements, and neither is a proof of
    equivalence:

    - Across the three real-tile probes above, the two readings disagree by at
      most **2.34 m** (the earlier n35w084 diagonal; the later pair measured
      1.30 m on n35w084 and 0.00 m on n46w069, 2026-09-08/09).
      lib/elevation_gain.py's dead band is 3.0 m, so those particular
      disagreements sit inside the band the gain sum already discards - which
      is a fact about three probes on two tiles, not about the corridor.
    - On a synthetic 1200x1200 EPSG:32617 fixture whose surface is a pair of
      sines - about 1.62 m of relief per 24x28 m pixel, so a one-pixel shift
      shows up instead of hiding in a plane - 400 points along a diagonal
      disagree by a median of 0.000 m, p95 1.57 m and **max 3.09 m** (measured
      in this sandbox, 2026-09-08). Over the dead band, on one point.

    So the honest general sentence is NOT "inside the band". It is that the
    difference is a sub-pixel shift, and its size is the local slope times
    that shift: bounded by the band where the ground is gentle, and not where
    it is steep.

    What a hiker actually reads is the SUM, and on that same synthetic walk
    the cumulative ascent moves 2,201.6 ft -> 2,193.3 ft: 8.3 ft, 0.38%, and
    DOWNWARD, which is the less conservative direction - a smaller climb is a
    shorter Naismith estimate. One walk over one synthetic surface is not a
    bias, and the sign is as likely to belong to this fixture as to the
    change. **Which way it moves on the real corridor is unmeasured**, and it
    is the first thing to check when this next runs for real:
    elevation_manifest.json already publishes `cumulative_gain_ft` and
    `cumulative_gain_raw_ft`, so the run after this lands can be diffed
    against the run before it without instrumenting anything.

    "Mosaics" tiles only when more than one covers the same point (a rare
    overlap at a LiDAR-project boundary): takes the first covering tile's
    reading unless it's nodata, in which case it falls through to the next
    covering tile - the same "first" strategy rasterio.merge() uses by
    default, just resolved per point instead of materializing a merged
    array.

    Returns None for a point no indexed tile covers - a real DEM coverage
    gap (a stretch of trail the 1/3 arc-second dataset has no tile for) -
    instead of raising, so a gap in source coverage degrades the profile
    gracefully rather than crashing the whole export. (Docstrings here
    used to say "1m tiles"; this pipeline reads the ~10m dataset - see
    the module docstring and fetch_elevation.py's DATASET note.)

    Every point sampled is remembered for the sampler's lifetime, and - when
    built through `for_index` - across runs on disk. See sample_many.
    """

    def __init__(
        self,
        tile_index: list[tuple[str | Path, tuple[float, float, float, float]]],
        *,
        cache_path: Path | None = None,
        cache_marker: str | None = None,
        unpinned_sources: frozenset[str | Path] | None = None,
        max_workers: int = DEFAULT_TILE_WORKERS,
    ):
        self._tile_index = tile_index
        self._max_workers = max(1, max_workers)
        self._cache_path = Path(cache_path) if cache_path is not None else None
        self._cache_marker = cache_marker
        self._cache: dict[str, float | None] = (
            _load_sample_cache(self._cache_path, cache_marker) if self._cache_path is not None else {}
        )
        # Tiles the marker cannot pin an edition for, and the keys that touched
        # one. Both are usually empty; see _sources_with_no_pinned_edition for
        # what fills them and why those keys never reach the file.
        self._unpinned_sources = frozenset(unpinned_sources or ())
        self._volatile_keys: set[str] = set()
        self._cache_dirty = False
        self._cache_hits = 0
        self._points_read = 0
        self._repeat_points = 0
        # Datasets a worker has open right now. close() is a backstop for the
        # run that raises mid-read; the normal path closes each in _read_tile.
        self._open_datasets: list = []
        self._open_lock = threading.Lock()
        # pyproj Transformers are not documented as safe to share across
        # threads, so the cache is per thread rather than per sampler. It is
        # still a cache worth having: a run touches one or two distinct tile
        # CRSs (3DEP's are EPSG:4269) against hundreds of tiles.
        self._local = threading.local()

    @classmethod
    def for_index(cls, index_path: Path, *, cache: bool = True, **kwargs) -> "ElevationSampler":
        """The sampler the three elevation exporters build.

        WHY A FACTORY. export_elevation.py, export_network_elevation.py and
        export_network_profile.py all sample DEM points, and the last two
        sample the SAME points at the same interval - `edge_sample_points` is
        shared between them precisely so the card and the chart describe one
        walk. Which means the second of them to run re-read every point the
        first had just read. The cache is what stops that, and it is wired in
        here rather than in each exporter so all three key it identically; a
        cache two callers key differently is a cache that silently answers one
        of them with the other's ground.

        THE CACHE LIVES BESIDE THE INDEX rather than at a fixed path, and that
        is load-bearing twice over. In the pipeline it resolves to
        SAMPLE_CACHE_PATH, inside the directory FETCH_OUTPUTS already carries
        between runs. In a test it resolves inside whatever tmp directory the
        fixture index was written to, so a suite cannot write samples into the
        real data tree - the same hazard conftest.py's `no_real_trail_water`
        fixture exists for, solved by where the file is rather than by
        remembering to patch it.

        `cache=False` for a caller that wants the reads and not the file.
        """
        index_path = Path(index_path)
        return cls(
            index_elevation_tiles(index_path),
            cache_path=index_path.parent / SAMPLE_CACHE_NAME if cache else None,
            cache_marker=elevation_marker(index_path) if cache else None,
            unpinned_sources=_sources_with_no_pinned_edition(index_path) if cache else None,
            **kwargs,
        )

    def _covering_tiles(self, lon: float, lat: float):
        for path, bounds in self._tile_index:
            if _bounds_contains_point(bounds, lon, lat):
                yield path

    def _transformer_to(self, crs) -> Transformer:
        """A cached lon/lat -> tile-CRS transformer, one per thread per CRS.

        always_xy because every coordinate on this side is (lon, lat) and
        pyproj's authority-order default would swap them - the same note
        build_trail_graph.py and export_network_elevation.py carry, and the
        same gotcha README.md records ST_Transform having hit.

        A tile already in EPSG:4326 goes through this too, where it is a
        no-op. One code path is worth more than the branch it would save:
        the branch would be the thing that is wrong on the first tile
        somebody indexes in a CRS nobody here anticipated.
        """
        cache = getattr(self._local, "transformers", None)
        if cache is None:
            cache = self._local.transformers = {}
        key = crs.to_wkt()
        if key not in cache:
            cache[key] = Transformer.from_crs(GEOGRAPHIC_CRS, key, always_xy=True)
        return cache[key]

    @contextmanager
    def _opened(self, path: str | Path):
        """One dataset, registered while it is open so close() can still reach
        it if the block below does not finish."""
        with rasterio.Env(**GDAL_READ_OPTIONS):
            dataset = rasterio.open(path)
            with self._open_lock:
                self._open_datasets.append(dataset)
            try:
                yield dataset
            finally:
                with self._open_lock:
                    if dataset in self._open_datasets:
                        self._open_datasets.remove(dataset)
                dataset.close()

    def _read_tile(self, tile_path: str | Path, indices: list[int], points: list[tuple[float, float]]) -> list[float | None]:
        """One tile's points, read block by block out of the tile's own grid.

        Returns one value per entry of `indices`, with None where this tile
        covers the point but holds no real data there - the caller turns that
        into a fall-through to the next covering tile.

        NOTHING IS KEPT. A block is read, the points inside it are taken, and
        the array is dropped; the dataset is closed when the tile is done.
        Holding block arrays would be the same mistake in a smaller shape -
        the junction graph touches enough of a nationwide index that a dict of
        block arrays is gigabytes, and the VSI cache above already covers the
        case this would help with (two points in one block).

        The rasterio.Env `_opened` enters is entered HERE, on the worker's
        own thread, rather than once around the whole run: rasterio's
        environment is thread-local, so a pool worker would otherwise read
        with GDAL's defaults - the directory listing per open that
        GDAL_READ_OPTIONS exists to stop - and nothing would say so.
        """
        with self._opened(tile_path) as src:
            lons = np.array([points[i][0] for i in indices], dtype=float)
            lats = np.array([points[i][1] for i in indices], dtype=float)
            xs, ys = self._transformer_to(src.crs).transform(lons, lats)

            cols_f, rows_f = ~src.transform * (xs, ys)
            # A point that came back from the transformer as inf or NaN has no
            # position in this grid, so it is left as None and falls through
            # to the next covering tile like any other hole - not clamped to
            # an edge pixel, because a coordinate with no position has no
            # nearest pixel either.
            #
            # NOTHING HAS PRODUCED ONE. pyproj 3.7.2 clamped rather than
            # answering inf on every out-of-domain case tried here on
            # 2026-09-08 - a Web Mercator pole, a UTM zone's antipode - so
            # this guard is against a shape that is documented as possible and
            # has not been seen. It is kept because of what it costs to be
            # wrong: the scalar `int(col_f)` this replaced would have RAISED
            # on a non-finite, and the vectorised cast would instead index
            # some arbitrary pixel and publish it as an elevation. A crash
            # would be better than that, and an honest gap is better than
            # both. tests/test_export_elevation.py reaches it by handing the
            # sampler a transformer that answers NaN.
            placed = np.isfinite(cols_f) & np.isfinite(rows_f)
            # Clamped rather than dropped, which is the behaviour this
            # inherits: coverage is decided by the index's bounds, and a point
            # that lands a fraction of a pixel outside the raster after
            # reprojection reads its edge pixel instead of becoming a gap.
            cols = np.clip(np.floor(np.where(placed, cols_f, 0.0)), 0, src.width - 1).astype(np.int64)
            rows = np.clip(np.floor(np.where(placed, rows_f, 0.0)), 0, src.height - 1).astype(np.int64)

            # block_shapes[0] is band 1's. A real 3DEP tile is internally
            # tiled 512x512 (measured on n35w084, 2026-09-08); a GeoTIFF
            # written without tiling reports a strip - full width by however
            # many rows - and grouping by that is still correct, because a
            # strip is what GDAL has to decompress to reach any pixel in it.
            # The tiny fixtures this suite builds report one block covering
            # the whole raster, so they take a single read.
            block_h, block_w = src.block_shapes[0]
            blocks: dict[tuple[int, int], list[int]] = {}
            for j in range(len(indices)):
                if not placed[j]:
                    continue
                blocks.setdefault((int(rows[j]) // block_h, int(cols[j]) // block_w), []).append(j)

            nodata = src.nodata
            values: list[float | None] = [None] * len(indices)
            for (block_row, block_col), members in blocks.items():
                row_off = block_row * block_h
                col_off = block_col * block_w
                window = Window(
                    col_off,
                    row_off,
                    min(block_w, src.width - col_off),
                    min(block_h, src.height - row_off),
                )
                data = src.read(1, window=window)
                for j in members:
                    value = float(data[int(rows[j]) - row_off, int(cols[j]) - col_off])
                    # Non-finite is checked unconditionally, not just when it
                    # is the declared nodata: `value == nodata` is always False
                    # for NaN, so a NaN-nodata tile used to pass its NaNs
                    # through as "real" elevations - and json.dumps then emits
                    # a literal NaN that JSON.parse rejects, taking the whole
                    # profile down client-side on one upstream re-encode
                    # (#659). A NaN sample is never a real elevation, whatever
                    # the tile's metadata says.
                    #
                    # `isfinite` rather than #659's `isnan`, which is a widening
                    # this review made: json.dumps writes a float32 +/-inf as
                    # the bare token `Infinity`, which JSON.parse rejects in
                    # exactly the same way and for exactly the same reason, and
                    # a re-encode that can produce one can produce the other.
                    # No tile here has held one - the guard is the #659 lesson
                    # applied to the other two non-finite floats, not a second
                    # sighting.
                    if not math.isfinite(value) or (nodata is not None and value == nodata):
                        continue
                    values[j] = value
            return values

    def _read_points(self, points: list[tuple[float, float]]) -> tuple[list[float | None], set[int]]:
        """Read every one of these points from the tiles, with no cache in
        front of it.

        Answers the values, and the indices of the points that must not be
        written to the file - the ones at least one of whose covering tiles has
        no pinned edition (see _sources_with_no_pinned_edition). It is decided
        here because this is where the covering tiles are already in hand, and
        it is "any covering tile" rather than "the tile that answered" because
        a hole an unpinned tile has today it may not have after a re-fly: the
        answer that fell THROUGH such a tile is as edition-dependent as one
        that came from it.

        Points are grouped by their first covering tile and the groups are
        read in parallel; a point whose tile has no data there is re-queued
        against its NEXT covering tile and the whole thing goes round again.
        That re-queue is the mosaic rule, and it stays here in the calling
        thread - the workers only ever read, so nothing about the fall-through
        order depends on which worker finished first.

        THE GROUPING LOOP IS LINEAR IN TILES AND WAS LOOKED AT. It asks every
        indexed tile about every point, which used to be ~110 corridor cells
        and is 473 once the index covers the network. Measured in this sandbox
        2026-09-08 against a synthetic 473-entry index: 100,000 points cost
        5.2 s, so ~52 s per million. Real but not the fault this function was
        rewritten for - the tile reads it feeds were hours - and the cache in
        sample_many keeps a re-run from paying it at all, because a cached
        point never reaches here. Left alone rather than indexed, because a
        spatial index would have to reproduce the candidate ORDER exactly
        (first covering tile wins, and that is the mosaic rule) for a minute
        that is already the small half of the run.
        """
        results: list[float | None] = [None] * len(points)
        by_tile: dict[str | Path, list[int]] = {}
        remaining_candidates: dict[int, list[str | Path]] = {}
        volatile: set[int] = set()
        for i, (lon, lat) in enumerate(points):
            candidates = list(self._covering_tiles(lon, lat))
            # Guarded on the set being non-empty, which is the ordinary case:
            # every cell stamped, nothing to check, no cost added to a loop
            # this docstring already calls out as the linear one.
            if self._unpinned_sources and any(candidate in self._unpinned_sources for candidate in candidates):
                volatile.add(i)
            if not candidates:
                continue  # real DEM coverage gap - stays None
            remaining_candidates[i] = candidates[1:]
            by_tile.setdefault(candidates[0], []).append(i)

        while by_tile:
            batches = list(by_tile.items())
            by_tile = {}
            with ThreadPoolExecutor(max_workers=min(self._max_workers, len(batches))) as pool:
                read = pool.map(lambda batch: self._read_tile(batch[0], batch[1], points), batches)
                for (_tile_path, indices), values in zip(batches, read):
                    for i, value in zip(indices, values):
                        if value is None:
                            # This tile covers the point but has no real data
                            # there - fall through to the next covering tile,
                            # if any (the "mosaic if needed" case), instead of
                            # leaving it None.
                            next_candidates = remaining_candidates.get(i, [])
                            if next_candidates:
                                by_tile.setdefault(next_candidates[0], []).append(i)
                                remaining_candidates[i] = next_candidates[1:]
                            continue
                        results[i] = value
        return results, volatile

    def sample(self, lon: float, lat: float) -> float | None:
        """Single-point convenience wrapper around sample_many() - same
        first-valid-tile precedence, just for one point at a time."""
        return self.sample_many([(lon, lat)])[0]

    def sample_many(self, points: list[tuple[float, float]]) -> list[float | None]:
        """Batched point sampling, through the per-point cache.

        Each point is keyed by its own exact lon/lat (_cache_key), so an
        answer is only ever the DEM's at the point asked. A key
        already known - from this run, or from the cache file the last run
        left beside the tile index - costs nothing at all: no open, no range
        request, no block read. Only the keys nobody has answered yet reach
        _read_points, and each of those is read once however many times it
        appears in `points`.

        WHY THIS IS WORTH A FILE. The two network exporters sample the same
        edge points at the same interval by construction, so the second one to
        run used to re-read every point the first had read. Inside one run,
        edges that meet at a junction ask for the same endpoint once per
        incident edge. And a re-run after a failure - which is how #1287 was
        met, repeatedly - re-read a whole nationwide graph to find out what it
        already knew.

        NOT EVERY ANSWER REACHES THE FILE. A point whose covering tiles
        include one the index cannot pin an edition for is answered from
        memory for the rest of this run and then dropped rather than written -
        see _sources_with_no_pinned_edition for the stale ground that would
        otherwise be served, and close() for where the dropping happens.

        A NULL IS CACHED AS AN ANSWER, NOT AS A MISS. "No tile covers this
        point" and "the tile that covers it has a hole there" are both real
        findings about the DEM, arrived at after the full fall-through; storing
        them as absences would make every gap the most expensive point in the
        run, re-read on every pass. Absent still means unknown - the value
        stored is a null, and a null means nobody measured.

        The cache is only as good as the points staying put. They do: the
        sample positions come from the trail geometry and a fixed interval
        through deterministic transforms, so two runs over unchanged geometry
        ask the same questions, to the bit. Change SAMPLE_INTERVAL_METERS, let
        a source redraw its lines, or let a PROJ upgrade move a transform's
        last bit, and the new points simply miss - which is correct, not a
        failure.
        """
        keys = [_cache_key(lon, lat) for lon, lat in points]
        unseen: dict[str, tuple[float, float]] = {}
        for key, point in zip(keys, points):
            if key in self._cache:
                self._cache_hits += 1
            elif key in unseen:
                self._repeat_points += 1
            else:
                unseen[key] = point

        if unseen:
            values, volatile = self._read_points(list(unseen.values()))
            for position, (key, value) in enumerate(zip(unseen, values)):
                self._cache[key] = value
                if position in volatile:
                    self._volatile_keys.add(key)
            self._points_read += len(unseen)
            self._cache_dirty = True

        return [self._cache[key] for key in keys]

    def report(self, *, cache_written: bool = False) -> None:
        """One line saying whether the cache worked, printed by close().

        In the log rather than only in a manifest because the question it
        answers - "did this run re-read everything again?" - is the one #1287
        was diagnosed by, and the run that needs it is the run somebody is
        watching go slowly. Three numbers rather than a ratio: "0 cached,
        4,000,000 read" and "4,000,000 cached, 0 read" are the two answers
        worth telling apart at a glance, and a percentage buries both.
        """
        total = self._cache_hits + self._points_read + self._repeat_points
        if not total:
            return
        print(
            f"  DEM samples: {total:,} point(s) asked - {self._cache_hits:,} already cached, "
            f"{self._points_read:,} read from tiles, {self._repeat_points:,} repeats within this run."
        )
        if self._cache_path is not None:
            state = "written," if cache_written else "unchanged,"
            print(f"    Sample cache {state} {len(self._cache) - len(self._volatile_keys):,} point(s): {self._cache_path}")
        # Printed rather than left to be inferred from a slow run: this is a
        # cell whose HEAD did not answer, and the next run re-reading its
        # points is the consequence. Silent, it would read as the cache not
        # working.
        if self._volatile_keys:
            print(
                f"    {len(self._volatile_keys):,} point(s) held out of the cache: their tile's edition is "
                f"unknown, so a cached sample could outlive the ground."
            )

    def close(self) -> None:
        """Close every dataset still open, and persist the sample cache.

        Datasets are normally closed by _read_tile as each tile finishes, so
        the loop here is the backstop for a run that raised mid-read - which
        is why every caller wraps its sampling in try/finally rather than
        trusting the happy path.

        The cache is written once, here, rather than after each batch: the
        file is one JSON object, and rewriting it per tile would turn a cheap
        optimisation into the run's dominant write. The cost of that choice is
        that a run killed before close() (the #1287 shape) saves nothing -
        worth naming, and still the right trade while the whole file has to be
        rewritten to add a key to it.
        """
        with self._open_lock:
            datasets, self._open_datasets = self._open_datasets, []
        for dataset in datasets:
            dataset.close()

        writing = self._cache_path is not None and self._cache_dirty
        if writing:
            # The volatile keys are dropped HERE rather than never being put in
            # self._cache, so that the run they were read on still gets them
            # for free - within one process the tile underneath cannot move.
            # It is only the next run that must not trust them.
            persistable = (
                {key: value for key, value in self._cache.items() if key not in self._volatile_keys}
                if self._volatile_keys
                else self._cache
            )
            _write_sample_cache(self._cache_path, self._cache_marker, persistable)
            self._cache_dirty = False
        self.report(cache_written=writing)


def measure_cross_part_gaps(parts_meters: list[LineString]) -> tuple[float, float]:
    """Diagnostic-only: measures the real, straight-line distance between
    each ordered/reprojected (EPSG:5070 meters) part's end and the next
    part's start - exactly the gap sample_points_along_parts() intentionally
    does NOT add to its cumulative distance (see module docstring point 4
    and that function's own docstring). Does not affect sampling or output
    records at all; purely quantifies how big that already-documented
    approximation is on a given run.

    Returns (total_gap_m, max_gap_m) summed/maxed across every consecutive
    pair of parts - (0.0, 0.0) for 0 or 1 parts, where there's no gap to
    measure."""
    total_gap_m = 0.0
    max_gap_m = 0.0
    for prev_part, next_part in zip(parts_meters, parts_meters[1:]):
        gap = Point(prev_part.coords[-1]).distance(Point(next_part.coords[0]))
        total_gap_m += gap
        max_gap_m = max(max_gap_m, gap)
    return total_gap_m, max_gap_m


def profile_records(samples) -> tuple[list[dict], int]:
    """The published records from (mile, elevation_m, part) per sample, in
    walk order, with the mile already rounded to the three decimals the
    artifact publishes. Returns (records, clipped_count).

    build_profile's own loop, moved here unchanged so that the dbt port of
    it (pipeline/dbt/models/intermediate/elevation/int_elevation__profile)
    can be held to it on the same rows by tests/test_dbt_elevation_parity.py
    (#1793, stage 3); build_profile calls it and publishes what it returns."""
    records = []
    previous_part = None
    high_water = float("-inf")
    clipped_count = 0
    for mile, elevation_m, part in samples:
        # Clipped on the ROUNDED mile - the value the artifact actually
        # publishes - not the raw one. Two samples from different pieces can
        # sit closer than the 3-decimal precision at a seam (the real run
        # that found this had exactly two such pairs in 138,710 samples),
        # and clipping the raw value would let them through as equal
        # published neighbours, breaking the strictly-increasing contract by
        # a rounding artifact.
        #
        # Where two pieces cover the same stretch of trail - duplicate
        # geometry surviving the merge, see ORDERING.md's degree-6 nodes -
        # their calibrated mile ranges overlap, and publishing both would
        # put the same miles on the axis twice (and their phantom gain in
        # the total, twice). The first piece to reach a mile keeps it.
        if mile <= high_water:
            clipped_count += 1
            continue
        high_water = mile
        record = {
            "distance_mi": mile,
            "elevation_ft": round(elevation_m / METERS_PER_FOOT, 1) if elevation_m is not None else None,
        }
        # Only on the first emitted sample of a piece, and absent everywhere
        # else (#559). A `part` index on all ~139,000 records would say the
        # same thing and cost about a megabyte on an artifact hikers download
        # over a trailhead's signal; the seams are 558 of them. A reader that
        # does not know the key ignores it, which is what makes this additive.
        #
        # Including the very first sample, where breaking a run is a no-op.
        # Uniform is worth more than clever here: a consumer should be able to
        # write "start a new run at every part_start" without special-casing
        # index 0.
        if part != previous_part:
            record["part_start"] = True
            previous_part = part
        records.append(record)
    return records, clipped_count


def build_profile(
    centerline_path: Path, markers_path: Path, elevation_index_path: Path, interval_m: float
) -> tuple[list[dict], dict]:
    """Orchestrate the full merge -> calibrate -> sample -> DEM-lookup
    pipeline (see module docstring for the step-by-step rationale). Returns
    (records, diagnostics):
    - records: sorted by distance_mi (guaranteed by construction: each
      piece's mile_at is monotone, pieces are emitted in calibrated order,
      and any sample that would step the axis backwards - overlapping
      duplicate source geometry, ~5 mi of the real trail - is dropped and
      counted rather than published twice). Null elevation_ft for any point
      outside every downloaded DEM tile's coverage.
    - diagnostics: cross-part gap totals (measure_cross_part_gaps),
      marker-agreement holdout stats (measure_marker_agreement, already
      gated by gated_axis before this returns), and the
      overlap-clip counts."""
    con = duckdb.connect()
    con.execute("INSTALL spatial; LOAD spatial;")

    merged = load_merged_trail_line(con, centerline_path)
    parts_meters = reproject_lines_to_meters(con, ordered_oriented_parts(merged))
    marker_points, marker_miles = load_half_mile_markers(con, markers_path)

    calibrated, agreement = gated_axis(parts_meters, marker_points, marker_miles)
    lines = [cal.line for cal in calibrated]
    cross_part_gaps = measure_cross_part_gaps(lines)

    offsets = []
    cumulative = 0.0
    for line in lines:
        offsets.append(cumulative)
        cumulative += line.length

    samples_meters = sample_points_along_parts(lines, interval_m)
    lonlats = reproject_points_to_wgs84(con, samples_meters)

    sampler = ElevationSampler.for_index(elevation_index_path)
    try:
        elevations_m = sampler.sample_many(lonlats)
    finally:
        sampler.close()

    # The mile each sample publishes, rounded to three decimals before the
    # clip in profile_records reads it.
    records, clipped_count = profile_records(
        (round(calibrated[part].mile_at(distance_m - offsets[part]), 3), elevation_m, part)
        for (distance_m, _pt, part), elevation_m in zip(samples_meters, elevations_m)
    )

    diagnostics = {
        "cross_part_gaps": cross_part_gaps,
        "marker_agreement": agreement,
        "clipped_sample_count": clipped_count,
        "clipped_mi": round(clipped_count * interval_m / METERS_PER_MILE, 2),
    }
    return records, diagnostics


def main() -> dict:
    print("Merging the real centerline + calibrating to ATC's half-mile markers...")
    records, diagnostics = build_profile(CENTERLINE_PATH, MARKERS_PATH, ELEVATION_INDEX_PATH, SAMPLE_INTERVAL_METERS)
    total_gap_m, max_gap_m = diagnostics["cross_part_gaps"]
    agreement = diagnostics["marker_agreement"]
    density = len(records) / (records[-1]["distance_mi"] or 1) if records else 0
    print(
        f"  {len(records)} sample points at {SAMPLE_INTERVAL_METERS}m intervals "
        f"(~{density:.1f}/mile, vs. {HALF_MILE_MARKER_COUNT} half-mile markers at ~2/mile)."
    )
    print(
        f"  Cross-part gaps not counted in distance_mi (real, unmeasured space "
        f"between disconnected centerline pieces - see module docstring point 4): "
        f"total {total_gap_m:.1f}m ({total_gap_m / METERS_PER_MILE:.3f}mi), "
        f"max single gap {max_gap_m:.1f}m ({max_gap_m / METERS_PER_MILE:.3f}mi)."
    )
    print(
        f"  Marker agreement (held-out): median {agreement['holdout_median_mi']:.3f} mi, "
        f"p95 {agreement['holdout_p95_mi']:.3f} mi, max {agreement['holdout_max_mi']:.3f} mi "
        f"over {agreement['holdout_marker_count']} markers (#652)."
    )
    print(
        f"  {diagnostics['clipped_sample_count']} samples on overlapping duplicate geometry "
        f"clipped (~{diagnostics['clipped_mi']} mi published once instead of twice)."
    )

    null_elevation_count = sum(1 for r in records if r["elevation_ft"] is None)
    null_elevation_pct = (null_elevation_count / len(records) * 100) if records else 0.0
    print(f"  {null_elevation_count} points with no DEM coverage ({null_elevation_pct:.2f}% of {len(records)}).")

    # Both numbers, not just the good one. The raw sum is what this profile
    # gives anyone who adds up its rises without thinking about it - 17% too
    # high, because summing is the operation that turns DEM error into signal
    # (lib/elevation_gain.py). Recording them side by side means the next
    # person to reach for a total finds the corrected one *and* finds out why
    # it is not the obvious one, rather than rederiving the bug.
    elevations = [r["elevation_ft"] for r in records]
    raw_gain_ft = raw_cumulative_gain(elevations)
    gain_ft = cumulative_gain_over_gaps(elevations, DEFAULT_THRESHOLD_FT)
    print(f"  Cumulative ascent {gain_ft:,.0f} ft at a {DEFAULT_THRESHOLD_M} m dead band; {raw_gain_ft:,.0f} ft raw.")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(records))

    manifest = {
        "path": to_manifest_path(OUT_PATH),
        "sha256": sha256_file(OUT_PATH),
        "point_count": len(records),
        "null_elevation_count": null_elevation_count,
        "null_elevation_pct": round(null_elevation_pct, 2),
        "cumulative_gain_ft": round(gain_ft),
        "cumulative_gain_raw_ft": round(raw_gain_ft),
        "cumulative_gain_threshold_m": DEFAULT_THRESHOLD_M,
        # The axis's own accuracy, run-over-run (#652): held-out agreement
        # with ATC's half-mile markers, plus how much duplicate geometry was
        # clipped. In the manifest so a calibration regression shows up in a
        # diff of published metadata, not only in a log nobody reads.
        "marker_holdout_median_mi": round(agreement["holdout_median_mi"], 4),
        "marker_holdout_p95_mi": round(agreement["holdout_p95_mi"], 4),
        "marker_holdout_max_mi": round(agreement["holdout_max_mi"], 4),
        "marker_holdout_count": agreement["holdout_marker_count"],
        "clipped_sample_count": diagnostics["clipped_sample_count"],
    }
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2))
    print(f"Profile -> {OUT_PATH}\nManifest -> {MANIFEST_PATH}")

    return manifest


if __name__ == "__main__":
    main()
