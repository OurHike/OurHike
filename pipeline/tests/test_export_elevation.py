"""Tests for export_elevation.py - dense along-the-trail elevation sampling
(ROADMAP.md's elevation line: the existing 4,395 half-mile markers average
just 2 points/mile, which under-counts real gain/loss on switchbacks and
steep pitches the same way other hiking apps' sparse sampling does). Small
synthetic fixtures throughout (a tiny DEM built in test code, a tiny
centerline), never the real ~14GB USGS 3DEP dataset or the full real
centerline.geojson - see TESTING.md.
"""

import json
import math

import duckdb
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_bounds
from rasterio.warp import transform_bounds
from shapely.geometry import LineString, MultiLineString

import export_elevation
from lib.freshness_state import elevation_marker


def _index_for_dir(dem_dir, tmp_path):
    """Turn a directory of local fixture DEM tiles into the tile-index JSON
    that index_elevation_tiles() now reads (see fetch_elevation.py - the real
    pipeline resolves remote COG URLs rather than downloading tiles)."""
    import json as _json

    import rasterio as _rio
    from rasterio.warp import transform_bounds as _tb

    entries = []
    for path in sorted(dem_dir.glob("*/*.tif")) + sorted(dem_dir.glob("*.tif")):
        with _rio.open(path) as src:
            b = _tb(src.crs, "EPSG:4326", *src.bounds)
        entries.append({"url": path.as_posix(), "bounds": list(b)})
    out = tmp_path / "tile_index.json"
    out.write_text(_json.dumps(entries))
    return out


# Real approximate trailhead coordinates (also used by export_elevation.py
# itself - see its module docstring) - kept independent here rather than
# imported, so a typo in the module's own constants wouldn't silently make
# this test vacuous.
SPRINGER = (-84.1942, 34.6272)
KATAHDIN = (-68.9214, 45.9044)


def _write_centerline(path, coord_groups):
    """coord_groups: a list of coordinate lists - each becomes its own
    LineString Feature, mirroring the real centerline.geojson's shape (many
    separate segment features, not one feature for the whole trail)."""
    if coord_groups and isinstance(coord_groups[0], tuple):
        coord_groups = [coord_groups]  # allow passing a single flat coord list
    features = [
        {
            "type": "Feature",
            "properties": {},
            "geometry": {"type": "LineString", "coordinates": [[lon, lat] for lon, lat in coords]},
        }
        for coords in coord_groups
    ]
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}))


def _write_dem_tile(path, bounds, size=20, elevation=500.0, crs="EPSG:4326", nodata=-9999.0):
    """A tiny real single-band GeoTIFF covering `bounds` (west, south, east,
    north) filled with a constant elevation value - written to real bytes on
    disk via rasterio, not committed as an opaque binary (see TESTING.md)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    transform = from_bounds(*bounds, size, size)
    profile = {
        "driver": "GTiff",
        "height": size,
        "width": size,
        "count": 1,
        "dtype": "float32",
        "crs": crs,
        "transform": transform,
        "nodata": nodata,
    }
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(np.full((1, size, size), elevation, dtype="float32"))


def _write_markers(path, coord_groups, interval_mi=0.5):
    """ATC-shaped half-mile markers for a synthetic centerline: walked along
    coord_groups in their GIVEN order - the fixture author's intended trail
    order - with `Measure` set to the true cumulative mile, mirroring the
    real half_mile_points_from_springer.geojson (#652). The first marker
    lands at Measure 0.5, like ATC's does."""
    from rasterio.warp import transform as _warp_transform

    if coord_groups and isinstance(coord_groups[0], tuple):
        coord_groups = [coord_groups]
    interval_m = interval_mi * 1609.344
    features = []
    pending = interval_m
    next_measure = interval_mi
    for coords in coord_groups:
        xs, ys = _warp_transform("EPSG:4326", "EPSG:5070", [lon for lon, _ in coords], [lat for _, lat in coords])
        line_m = LineString(list(zip(xs, ys)))
        d = pending
        while d <= line_m.length:
            pt = line_m.interpolate(d)
            lon, lat = _warp_transform("EPSG:5070", "EPSG:4326", [pt.x], [pt.y])
            features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [lon[0], lat[0]]},
                    "properties": {"Measure": next_measure},
                }
            )
            next_measure += interval_mi
            d += interval_m
        pending = d - line_m.length
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}))


def _setup(tmp_path, monkeypatch, centerline_coord_groups, dem_tiles, markers_coord_groups=None):
    """dem_tiles: list of (relative_path_under_elevation_dir, bounds, elevation)
    tuples - written under <elevation_dir>/<relative_path> mirroring
    fetch_elevation.py's real OUT_DIR/<state>/<file>.tif layout.

    Half-mile markers are generated along the centerline's own coordinate
    order (the axis is calibrated to them since #652); pass
    markers_coord_groups to walk the markers along different geometry than
    the centerline carries - e.g. to leave duplicated geometry out of the
    mile scale the way ATC's real markers do."""
    centerline_path = tmp_path / "centerline.geojson"
    _write_centerline(centerline_path, centerline_coord_groups)

    markers_path = tmp_path / "half_mile_points.geojson"
    _write_markers(markers_path, markers_coord_groups or centerline_coord_groups)

    elevation_dir = tmp_path / "elevation"
    for rel_path, bounds, elevation in dem_tiles:
        _write_dem_tile(elevation_dir / rel_path, bounds, elevation=elevation)

    out_path = tmp_path / "elevation_profile.json"
    manifest_path = tmp_path / "elevation_manifest.json"

    monkeypatch.setattr(export_elevation, "CENTERLINE_PATH", centerline_path)
    monkeypatch.setattr(export_elevation, "MARKERS_PATH", markers_path)
    monkeypatch.setattr(export_elevation, "ELEVATION_INDEX_PATH", _index_for_dir(elevation_dir, tmp_path))
    monkeypatch.setattr(export_elevation, "OUT_PATH", out_path)
    monkeypatch.setattr(export_elevation, "MANIFEST_PATH", manifest_path)

    return out_path, manifest_path


# --- the core density claim ---------------------------------------------


def test_export_elevation_produces_denser_points_than_the_half_mile_markers_alone(tmp_path, monkeypatch):
    """This is the entire point of the module. A full-corridor-scale
    synthetic line (spanning a real chunk of the actual Springer->Katahdin
    geographic extent, ~323 real miles) sampled at the module's real default
    interval must produce far more than the real half_mile_points_from_
    springer.geojson's 4,395 markers (README.md: 2 points/mile) - not just
    barely more, but meaningfully denser."""
    frac = 0.28  # ~323 real miles from Springer along the real Katahdin bearing
    end = (
        SPRINGER[0] + (KATAHDIN[0] - SPRINGER[0]) * frac,
        SPRINGER[1] + (KATAHDIN[1] - SPRINGER[1]) * frac,
    )
    out_path, _ = _setup(
        tmp_path,
        monkeypatch,
        [SPRINGER, end],
        [("XX/corridor.tif", (-86.0, 33.0, -78.0, 39.0), 1000.0)],
    )

    manifest = export_elevation.main()

    profile = json.loads(out_path.read_text())
    assert len(profile) > export_elevation.HALF_MILE_MARKER_COUNT * 2, (
        "a corridor-scale synthetic line should produce far more sample points "
        "than the sparse half-mile markers, not just barely clear the bar"
    )
    assert manifest["point_count"] == len(profile)


# --- ordering ------------------------------------------------------------


def test_export_elevation_points_are_ordered_by_distance_along_trail(tmp_path, monkeypatch):
    out_path, _ = _setup(
        tmp_path,
        monkeypatch,
        [(-74.0, 41.0), (-73.9, 41.05), (-73.8, 41.1)],
        [("XX/tile.tif", (-74.2, 40.9, -73.6, 41.3), 800.0)],
    )

    export_elevation.main()

    profile = json.loads(out_path.read_text())
    distances = [p["distance_mi"] for p in profile]
    assert len(distances) > 1
    assert distances == sorted(distances)
    assert len(distances) == len(set(distances)), "sample points should be strictly increasing, not repeat a distance"


def test_export_elevation_orders_disconnected_centerline_segments_by_trail_direction_even_when_reversed():
    """Real-data gotcha confirmed against the actual centerline.geojson
    (2026-07-28): merging the real 3,025 segments does NOT collapse into one
    connected LineString - it merges into 558 disconnected pieces (114 of
    them under ~10m long), since real segment endpoints don't always touch
    exactly, and there's no explicit trail-sequence field to order pieces by.
    ordered_oriented_parts must (a) put disconnected pieces into south-to-
    north order and (b) flip around any piece whose own raw coordinate order
    happens to run north-to-south - not just trust MultiLineString.geoms'
    arbitrary order or a piece's original digitizing direction."""
    southern_piece = LineString([(-84.0, 35.0), (-83.9, 35.1)])
    northern_piece_reversed = LineString([(-80.0, 40.1), (-80.1, 40.0)])  # coords run north -> south
    merged = MultiLineString([northern_piece_reversed, southern_piece])  # supplied out of trail order too

    ordered = export_elevation.ordered_oriented_parts(merged)

    assert len(ordered) == 2
    assert ordered[0].coords[0] == pytest.approx((-84.0, 35.0))  # southern piece comes first
    # the northern piece must be reoriented to start at its own southern end
    assert ordered[1].coords[0] == pytest.approx((-80.1, 40.0))
    assert ordered[1].coords[-1] == pytest.approx((-80.0, 40.1))


# --- cross-part gap diagnostic (logging only - does not affect sampling) ---


def test_measure_cross_part_gaps_sums_and_maxes_known_synthetic_gaps():
    """Pure-function test (no DuckDB/rasterio/filesystem involved) against a
    hand-computable answer: three already-in-meters parts with a 30m gap
    between the first pair (part_a ends at x=100, part_b starts at x=130)
    and a 40m gap between the second pair (part_b ends at x=200, part_c
    starts at x=240). sample_points_along_parts() never adds this real gap
    distance to distance_mi (see its docstring) - this asserts exactly what
    that leaves out: a 70m total across both gaps, and a 40m max single
    gap, not the two conflated into one number."""
    part_a = LineString([(0, 0), (100, 0)])
    part_b = LineString([(130, 0), (200, 0)])
    part_c = LineString([(240, 0), (300, 0)])

    total_gap_m, max_gap_m = export_elevation.measure_cross_part_gaps([part_a, part_b, part_c])

    assert total_gap_m == pytest.approx(70.0)
    assert max_gap_m == pytest.approx(40.0)


# --- DEM coverage gaps -----------------------------------------------------


def test_export_elevation_handles_a_gap_in_dem_coverage_without_crashing(tmp_path, monkeypatch):
    """The line runs well past the synthetic DEM tile's extent - points out
    there must come back with a null elevation (kept, not dropped, so the
    distance axis a client-side chart draws from stays continuous), and the
    run must not crash."""
    out_path, _ = _setup(
        tmp_path,
        monkeypatch,
        [(-74.0, 41.0), (-73.0, 41.5)],
        [("XX/tile.tif", (-74.1, 40.9, -73.6, 41.3), 900.0)],  # only covers the western half of the line
    )

    manifest = export_elevation.main()  # should not raise

    profile = json.loads(out_path.read_text())
    elevations = [p["elevation_ft"] for p in profile]
    assert any(e is None for e in elevations), "points past the DEM tile's extent should be null, not crash the run"
    assert any(e is not None for e in elevations), "points within DEM coverage should still get a real value"
    assert manifest["point_count"] == len(profile)


def test_export_elevation_manifest_reports_null_elevation_count_and_percentage(tmp_path, monkeypatch):
    """LAUNCH_CHECKLIST.md currently claims '0% DEM gaps', but nothing was
    counting that fraction run-over-run, so a regression from 0% could pass
    unnoticed. The manifest (not just a transient print line, so it's
    diffable run-over-run) must carry both how many and what percentage of
    points came back with a null elevation_ft for this real, correctly-
    handled DEM coverage gap - reusing the same partial-coverage fixture as
    test_export_elevation_handles_a_gap_in_dem_coverage_without_crashing,
    which already confirms it produces some null points."""
    out_path, manifest_path = _setup(
        tmp_path,
        monkeypatch,
        [(-74.0, 41.0), (-73.0, 41.5)],
        [("XX/tile.tif", (-74.1, 40.9, -73.6, 41.3), 900.0)],  # only covers the western half of the line
    )

    manifest = export_elevation.main()

    profile = json.loads(out_path.read_text())
    expected_count = sum(1 for p in profile if p["elevation_ft"] is None)
    assert expected_count > 0, "fixture must actually produce some null points, or this test proves nothing"
    expected_pct = expected_count / len(profile) * 100

    assert manifest["null_elevation_count"] == expected_count
    assert manifest["null_elevation_pct"] == pytest.approx(expected_pct, abs=0.01)

    on_disk_manifest = json.loads(manifest_path.read_text())
    assert on_disk_manifest["null_elevation_count"] == expected_count
    assert on_disk_manifest["null_elevation_pct"] == pytest.approx(expected_pct, abs=0.01)


def test_export_elevation_samples_correctly_from_a_dem_tile_in_a_non_wgs84_projection(tmp_path):
    """Real DEM tiles are delivered in their own native per-LiDAR-project UTM
    zone (fetch_elevation.py's docstring: tile filenames like
    USGS_1M_17_x54y410_... even encode the zone digit) - the same real-world
    fact spike_raster_mosaic.py already had to handle for the topo quads via
    a WarpedVRT. ElevationSampler must reproject before sampling, not assume
    every downloaded tile is already in EPSG:4326."""
    wgs84_bounds = (-84.3, 34.5, -84.0, 34.8)
    utm_crs = "EPSG:32617"
    utm_bounds = transform_bounds("EPSG:4326", utm_crs, *wgs84_bounds)

    tile_path = tmp_path / "GA" / "utm_tile.tif"
    tile_path.parent.mkdir(parents=True)
    transform = from_bounds(*utm_bounds, 40, 40)
    profile = {
        "driver": "GTiff",
        "height": 40,
        "width": 40,
        "count": 1,
        "dtype": "float32",
        "crs": utm_crs,
        "transform": transform,
        "nodata": -9999.0,
    }
    with rasterio.open(tile_path, "w", **profile) as dst:
        dst.write(np.full((1, 40, 40), 1234.5, dtype="float32"))

    tile_index = export_elevation.index_elevation_tiles(_index_for_dir(tmp_path, tmp_path))
    sampler = export_elevation.ElevationSampler(tile_index)
    try:
        value = sampler.sample(-84.15, 34.65)  # well inside wgs84_bounds
    finally:
        sampler.close()

    assert value == pytest.approx(1234.5, abs=1.0)


def test_a_nan_sample_is_a_gap_not_an_elevation_whatever_nodata_declares(tmp_path):
    """#659: `value == nodata` is always False when the value is NaN, so a
    tile that encodes its gaps as NaN (a legal, real GeoTIFF encoding -
    one upstream re-encode away) used to pass NaN through as a "real"
    elevation, and json.dumps then emits a literal NaN that JSON.parse
    rejects - the whole profile artifact down client-side. A NaN sample
    must come back None (the honest-gap path) regardless of what the
    tile's nodata metadata says."""
    for declared_nodata in (float("nan"), -9999.0):
        tile_dir = tmp_path / f"case_{declared_nodata}"
        tile_path = tile_dir / "GA" / "nan_tile.tif"
        tile_path.parent.mkdir(parents=True)
        transform = from_bounds(-84.3, 34.5, -84.0, 34.8, 20, 20)
        profile = {
            "driver": "GTiff",
            "height": 20,
            "width": 20,
            "count": 1,
            "dtype": "float32",
            "crs": "EPSG:4326",
            "transform": transform,
            "nodata": declared_nodata,
        }
        with rasterio.open(tile_path, "w", **profile) as dst:
            dst.write(np.full((1, 20, 20), np.nan, dtype="float32"))

        tile_index = export_elevation.index_elevation_tiles(_index_for_dir(tile_dir, tile_dir))
        sampler = export_elevation.ElevationSampler(tile_index)
        try:
            value = sampler.sample(-84.15, 34.65)
        finally:
            sampler.close()

        assert value is None, f"NaN pixel with nodata={declared_nodata!r} must read as a gap, not an elevation"


# --- manifest / hashing ----------------------------------------------------


def test_export_elevation_writes_a_sha256_hash_for_the_profile_artifact(tmp_path, monkeypatch):
    import hashlib

    out_path, manifest_path = _setup(
        tmp_path,
        monkeypatch,
        [(-74.0, 41.0), (-73.9, 41.05)],
        [("XX/tile.tif", (-74.1, 40.9, -73.6, 41.3), 700.0)],
    )

    manifest = export_elevation.main()

    on_disk = out_path.read_bytes()
    expected_hash = hashlib.sha256(on_disk).hexdigest()
    assert manifest["sha256"] == expected_hash
    assert len(manifest["sha256"]) == 64

    on_disk_manifest = json.loads(manifest_path.read_text())
    assert on_disk_manifest["sha256"] == expected_hash
    assert on_disk_manifest["path"] == str(out_path)


# --- part boundaries in the artifact (#559) ---------------------------------


def test_a_sample_carries_the_piece_it_came_from():
    """The walk is the only place that knows where the seams are, so it is the
    only place that can say. Everything downstream reads the artifact."""
    from shapely.geometry import LineString

    parts = [LineString([(0, 0), (100, 0)]), LineString([(500, 0), (600, 0)])]

    samples = export_elevation.sample_points_along_parts(parts, 25.0)

    assert [part for _d, _pt, part in samples] == [0, 0, 0, 0, 0, 1, 1, 1, 1]


def test_only_the_first_sample_of_a_piece_is_marked(tmp_path, monkeypatch):
    """558 markers rather than 139,218 `part` indices: the same information at
    a fraction of the bytes on a file hikers download over trailhead signal."""
    from shapely.geometry import LineString

    parts = [LineString([(0, 0), (50, 0)]), LineString([(500, 0), (550, 0)])]
    samples = export_elevation.sample_points_along_parts(parts, 25.0)

    records = []
    previous = None
    for _d, _pt, part in samples:
        record = {}
        if part != previous:
            record["part_start"] = True
            previous = part
        records.append(record)

    # Three samples on the first 50 m piece (0, 25, 50), then `pending` carries
    # 25 m into the second, which therefore yields two (25, 50) rather than
    # three - the interval is continuous across the seam even though the trail
    # is not, which is the whole reason the marker has to be explicit.
    assert [bool(r.get("part_start")) for r in records] == [True, False, False, True, False]


def test_the_very_first_sample_is_marked_too():
    """Breaking a run before the first sample is a no-op, so this is about
    uniformity: a consumer writes "new run at every part_start" without
    special-casing index 0."""
    from shapely.geometry import LineString

    samples = export_elevation.sample_points_along_parts([LineString([(0, 0), (50, 0)])], 25.0)

    assert samples[0][2] == 0


# --- marker calibration of the mile axis (#652) ------------------------------


def test_marker_calibration_orders_pieces_by_atc_measure_not_geography():
    """The straight-axis sort put 18 stretches more than ten miles out of
    place because geography is not trail order (#652). ATC's `Measure` field
    is trail order, so a piece the markers put earlier comes earlier - even
    when it sits further along any straight geographic axis."""
    import numpy as np
    from shapely.geometry import Point

    far_north = LineString([(0, 100000), (0, 110000)])
    near_springer = LineString([(0, 0), (0, 10000)])
    marker_points = [Point(0, 105000), Point(0, 5000)]
    marker_miles = np.array([1.0, 50.0])  # ATC: the northern piece is mile ~1

    calibrated = export_elevation.calibrate_parts_to_markers([near_springer, far_north], marker_points, marker_miles)

    assert calibrated[0].line.equals(far_north), "the piece ATC marks as mile 1 must come first"
    assert calibrated[1].line.equals(near_springer)


def test_marker_calibration_flips_a_piece_whose_coords_run_against_the_miles():
    """33 real pieces are mis-oriented by the straight-axis heuristic
    (measured 2026-08-18) - the AT's genuine north-south switchbacks. Two
    markers whose Measure falls as the coords advance mean the piece is
    digitized against trail direction, and the calibration must walk it the
    way the miles run."""
    import numpy as np
    from shapely.geometry import Point

    mile_m = 1609.344
    line = LineString([(0, 0), (10 * mile_m, 0)])
    marker_points = [Point(1 * mile_m, 0), Point(9 * mile_m, 0)]
    marker_miles = np.array([9.0, 1.0])  # measure falls as x grows -> reversed piece

    (calibrated,) = export_elevation.calibrate_parts_to_markers([line], marker_points, marker_miles)

    assert calibrated.line.coords[0] == (10 * mile_m, 0.0)
    assert calibrated.mile_at(0.0) == pytest.approx(0.0)
    assert calibrated.mile_at(calibrated.line.length) == pytest.approx(10.0)


def test_mile_at_interpolates_between_markers_and_extrapolates_at_unit_slope():
    """Between markers, linear interpolation through ATC's own values - so
    where geometry and wheel measure disagree, the published mile agrees
    with the scale closures and ATC updates quote. Past the end markers
    there is nothing to interpolate toward, so the piece's own geometric
    distance carries on at unit slope rather than trusting a fitted slope
    beyond its data."""
    import numpy as np

    mile_m = 1609.344
    part = export_elevation.CalibratedPart(
        LineString([(0, 0), (20 * mile_m, 0)]),
        alongs_mi=np.array([1.0, 3.0]),
        miles=np.array([10.0, 14.0]),  # ATC's scale runs 2x this piece's geometry here
    )

    assert part.mile_at(2.0 * mile_m) == pytest.approx(12.0)  # midway between the markers
    assert part.mile_at(0.5 * mile_m) == pytest.approx(9.5)  # 0.5 mi before the first marker
    assert part.mile_at(4.0 * mile_m) == pytest.approx(15.0)  # 1 mi past the last marker


def test_a_marker_less_piece_is_anchored_from_the_nearest_marker():
    """182 real pieces (7.5 mi in total, none over 0.43 mi) have no marker of
    their own. Anchoring them to the nearest marker bounds their error by the
    marker spacing plus their own length - against the median 7.7 mi the
    uncalibrated axis measured."""
    import numpy as np
    from shapely.geometry import Point

    mile_m = 1609.344
    marked = LineString([(0, 0), (10 * mile_m, 0)])
    tiny = LineString([(10.05 * mile_m, 0), (10.10 * mile_m, 0)])
    marker_points = [Point(1 * mile_m, 0), Point(9 * mile_m, 0)]
    marker_miles = np.array([101.0, 109.0])

    calibrated = export_elevation.calibrate_parts_to_markers([marked, tiny], marker_points, marker_miles)

    assert calibrated[0].line.equals(marked)
    tiny_start = calibrated[1].start_mile
    assert tiny_start == pytest.approx(109.0, abs=1.5), (
        "a marker-less piece must land near its nearest marker's measure, not at a geographic guess"
    )


def test_overlapping_duplicate_geometry_is_published_once(tmp_path, monkeypatch):
    """ORDERING.md's degree-6 nodes: duplicate geometry survives the merge,
    so two pieces can cover the same stretch of trail. Publishing both would
    put the same miles on the axis twice - and their phantom climbing in the
    total twice. The axis keeps the first piece to reach a mile and counts
    what it clipped."""
    true_line = [(-74.0, 41.0), (-73.9, 41.0), (-73.8, 41.0)]
    duplicate_of_east_half = [(-73.9, 41.0003), (-73.8, 41.0003)]  # ~33 m north of the real tread
    out_path, manifest_path = _setup(
        tmp_path,
        monkeypatch,
        [true_line, duplicate_of_east_half],
        [("XX/tile.tif", (-74.2, 40.9, -73.6, 41.3), 800.0)],
        markers_coord_groups=[true_line],  # ATC's markers walk the trail once
    )

    manifest = export_elevation.main()

    profile = json.loads(out_path.read_text())
    distances = [p["distance_mi"] for p in profile]
    assert distances == sorted(distances)
    assert len(distances) == len(set(distances))
    assert manifest["clipped_sample_count"] > 100, "the duplicated ~5 mi must be clipped, not published twice"
    assert distances[-1] < 11.0, "the axis must span the trail once, not the trail plus its duplicate"


def test_the_run_refuses_a_missing_markers_file(tmp_path, monkeypatch):
    """No markers, no axis: silently falling back to the uncalibrated
    projection would be #652 coming back with nothing logging that it did."""
    _setup(
        tmp_path,
        monkeypatch,
        [(-74.0, 41.0), (-73.9, 41.05)],
        [("XX/tile.tif", (-74.1, 40.9, -73.6, 41.3), 700.0)],
    )
    monkeypatch.setattr(export_elevation, "MARKERS_PATH", tmp_path / "not_fetched.geojson")

    with pytest.raises(FileNotFoundError, match="half-mile markers"):
        export_elevation.main()


def test_the_accuracy_gate_refuses_a_drifted_axis():
    """require_marker_agreement is what keeps the calibration honest
    run-over-run: a quietly-degraded axis is worse than the fault it fixed,
    because this time the code claims to be calibrated."""
    good = {
        "holdout_marker_count": 2000,
        "holdout_median_mi": 0.003,
        "holdout_p95_mi": 0.055,
        "holdout_max_mi": 0.497,
    }
    export_elevation.require_marker_agreement(good)  # the real 2026-08-18 figures pass

    drifted = dict(good, holdout_median_mi=7.7)  # the uncalibrated fault's median
    with pytest.raises(SystemExit, match="mis-calibrated"):
        export_elevation.require_marker_agreement(drifted)


def _axis_inputs(tmp_path, move=None):
    """A 12-mile synthetic centerline and its markers, with `move(features)`
    changing the markers after they are written. Returns both paths."""
    centerline_path, markers_path = tmp_path / "centerline.geojson", tmp_path / "markers.geojson"
    line = [(-74.0, 41.0), (-73.8, 41.1)]
    _write_centerline(centerline_path, [line])
    _write_markers(markers_path, line)
    if move is not None:
        document = json.loads(markers_path.read_text())
        move(document["features"])
        markers_path.write_text(json.dumps(document))
    return centerline_path, markers_path


@pytest.fixture
def spatial():
    con = duckdb.connect()
    con.execute("INSTALL spatial; LOAD spatial;")
    yield con
    con.close()


def test_calibrated_trail_axis_refuses_markers_that_contradict_each_other(tmp_path, spatial):
    """export_poi.py, export_spurs.py and export_trails.py take their miles
    from calibrated_trail_axis, which did not run the held-out gate: only
    export_elevation.py did, in a step publish-vector-data.yml can skip."""

    def three_miles_out(features):
        for feature in features[1::2]:
            feature["properties"]["Measure"] += 3.0

    centerline_path, markers_path = _axis_inputs(tmp_path, three_miles_out)

    with pytest.raises(SystemExit, match="mis-calibrated"):
        export_elevation.calibrated_trail_axis(spatial, centerline_path, markers_path)


def test_calibrated_trail_axis_passes_markers_that_agree(tmp_path, spatial, capsys):
    (part,) = export_elevation.calibrated_trail_axis(spatial, *_axis_inputs(tmp_path))

    assert part.start_mile == pytest.approx(0.0, abs=0.01)
    assert "nothing scored" not in capsys.readouterr().out


def test_a_marker_with_no_measure_is_refused_by_its_point_id(tmp_path, spatial):
    """Read as NaN, it made every later mile of its piece NaN, and the gate
    passed it, because no comparison with NaN is true."""

    def lose_one(features):
        features[5]["properties"].update(Measure=None, Point_ID=4242)

    centerline_path, markers_path = _axis_inputs(tmp_path, lose_one)

    with pytest.raises(ValueError, match=r"1 of \d+ half-mile markers .* have no Measure \(Point_ID 4242\)"):
        export_elevation.calibrated_trail_axis(spatial, centerline_path, markers_path)


def test_an_axis_no_held_out_marker_scored_says_so(tmp_path, spatial, capsys):
    """Three markers hold none out, and three errors of 0.0 clear every bar.
    The count used to read 1, as if one marker had been scored."""

    def keep_three(features):
        del features[3:]

    export_elevation.calibrated_trail_axis(spatial, *_axis_inputs(tmp_path, keep_three))

    assert "nothing scored this mile axis" in capsys.readouterr().out


def test_the_manifest_carries_the_marker_agreement(tmp_path, monkeypatch):
    """A calibration regression must show in a diff of published metadata,
    not only in a log nobody reads. On a clean synthetic fixture - markers
    generated from the same geometry - the held-out error is essentially
    zero, which also pins that the holdout wiring measures the axis that
    ships rather than some other quantity."""
    _, manifest_path = _setup(
        tmp_path,
        monkeypatch,
        [(-74.0, 41.0), (-73.8, 41.1)],
        [("XX/tile.tif", (-74.2, 40.9, -73.6, 41.3), 900.0)],
    )

    manifest = export_elevation.main()

    assert manifest["marker_holdout_count"] > 0
    assert manifest["marker_holdout_median_mi"] <= 0.01
    assert manifest["marker_holdout_max_mi"] <= export_elevation.MARKER_HOLDOUT_MAX_MI
    on_disk = json.loads(manifest_path.read_text())
    assert on_disk["marker_holdout_median_mi"] == manifest["marker_holdout_median_mi"]


# --- How much of a tile a run actually reads (#1287) -----------------------
#
# The sampler used to reproject a whole tile through a WarpedVRT and read one
# window spanning the bounding box of every point that tile covered. For the
# A.T. that box is a thin ribbon. For the nationwide junction graph it is the
# tile, and the measurement in ElevationSampler's docstring is what that cost:
# 65.1 s for 400 diagonal points on the real n35w084, against under 0.1 s for
# the 39 blocks they actually land in.
#
# What is testable here without the network is the shape of the reads - that
# the sampler asks for blocks, one per touched block and no more. A tiny
# 1024x1024 fixture written with a real 256x256 block size stands in for the
# real tile's 512x512, because what the assertion turns on is the grouping,
# not the size.


class _CountingDataset:
    """A rasterio dataset that records the window of every read.

    A proxy rather than a patched method, because rasterio's dataset is a
    Cython extension type and does not take an instance attribute. Everything
    the sampler reads off a dataset - `transform`, `crs`, `block_shapes`,
    `nodata`, the sizes - falls through __getattr__ untouched, so the only
    thing this changes is that the reads are counted.
    """

    def __init__(self, dataset, windows):
        self._dataset = dataset
        self._windows = windows

    def read(self, *args, **kwargs):
        self._windows.append(kwargs.get("window"))
        return self._dataset.read(*args, **kwargs)

    def close(self):
        self._dataset.close()

    def __getattr__(self, name):
        return getattr(self._dataset, name)


def _count_windowed_reads(monkeypatch):
    """Every window the sampler reads, in the order it read them."""
    windows = []
    real_open = rasterio.open

    def counting_open(*args, **kwargs):
        return _CountingDataset(real_open(*args, **kwargs), windows)

    monkeypatch.setattr(rasterio, "open", counting_open)
    return windows


def _forbid_raster_opens(monkeypatch):
    """Make opening a DEM tile at all a failure.

    Stronger than counting reads for the cache tests: a point answered from
    the cache should cost no open, no range request and no block, and the
    cheapest way to assert all three is that nothing was opened.
    """

    def refuse(*args, **kwargs):
        raise AssertionError("the sampler opened a DEM tile for a point it already had a cached answer for")

    monkeypatch.setattr(rasterio, "open", refuse)


def _tiled_ramp_tile(path, bounds=(-84.3, 34.5, -84.0, 34.8), size=1024, block=256):
    """A real GeoTIFF with a real internal block size, so `block_shapes`
    reports 256x256 the way a 3DEP tile reports 512x512 (measured on n35w084,
    2026-09-08) rather than one block covering everything.

    The values rise west to east, so a test can tell which block it got as
    well as how many it read.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    profile = {
        "driver": "GTiff",
        "height": size,
        "width": size,
        "count": 1,
        "dtype": "float32",
        "crs": "EPSG:4326",
        "transform": from_bounds(*bounds, size, size),
        "nodata": -9999.0,
        "tiled": True,
        "blockxsize": block,
        "blockysize": block,
    }
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(np.tile(np.arange(size, dtype="float32"), (size, 1))[np.newaxis, :, :])
    return path


def _index_json(path, entries):
    """A tile index written by hand, so a test can control the ORDER tiles are
    tried in (the mosaic falls through in index order) and stamp editions on
    them (the sample cache is keyed to those)."""
    path.write_text(json.dumps(entries))
    return path


def test_only_the_blocks_the_points_land_in_are_read(tmp_path, monkeypatch):
    """The whole of #1287 in one assertion.

    Three points in two of the fixture's sixteen 256x256 blocks. Two reads, of
    one block each - not one read spanning the bounding box of all three,
    which on this fixture would be 990x990 pixels and on the real n35w084 was
    94.5 megapixels and 65.1 seconds.
    """
    tile = _tiled_ramp_tile(tmp_path / "tiled.tif")
    index = _index_json(tmp_path / "tile_index.json", [{"url": tile.as_posix(), "bounds": [-84.3, 34.5, -84.0, 34.8]}])
    windows = _count_windowed_reads(monkeypatch)

    sampler = export_elevation.ElevationSampler.for_index(index, cache=False)
    try:
        # Two in the north-west block, one in the south-east: the second point
        # is what proves the grouping is by BLOCK and not by point.
        values = sampler.sample_many([(-84.29, 34.79), (-84.28, 34.78), (-84.01, 34.51)])
    finally:
        sampler.close()

    assert len(windows) == 2, f"expected one read per touched block, got {windows}"
    assert {(w.width, w.height) for w in windows} == {(256, 256)}
    # And the values are still the ramp, read out of the right blocks.
    assert values[0] == pytest.approx(34.0, abs=1.0)
    assert values[2] == pytest.approx(989.0, abs=1.0)


def test_an_untiled_fixture_is_one_block_rather_than_a_failure(tmp_path, monkeypatch):
    """The small fixtures this suite builds are written without tiling, so
    `block_shapes` reports a single block covering the whole raster. Block
    grouping has to be correct for that too - it is what every other test in
    this file reads through."""
    _write_dem_tile(tmp_path / "flat" / "tile.tif", (-84.3, 34.5, -84.0, 34.8), elevation=612.0)
    index = _index_for_dir(tmp_path / "flat", tmp_path)
    windows = _count_windowed_reads(monkeypatch)

    sampler = export_elevation.ElevationSampler.for_index(index, cache=False)
    try:
        values = sampler.sample_many([(-84.25, 34.75), (-84.05, 34.55)])
    finally:
        sampler.close()

    assert values == [pytest.approx(612.0), pytest.approx(612.0)]
    assert len(windows) == 1


def test_a_point_spanning_two_tiles_still_falls_through_the_first_ones_hole(tmp_path, monkeypatch):
    """The mosaic rule, checked against the new read path.

    Two tiles cover the same ground; the first in index order is all nodata
    there. The point must be answered by the SECOND tile rather than reading
    as a gap - the "mosaic if needed" case, which is the one piece of
    sample_many that had to survive the rewrite untouched because it is the
    difference between a real elevation and a hole in the profile.
    """
    bounds = (-84.3, 34.5, -84.0, 34.8)
    hole = tmp_path / "hole" / "tile.tif"
    real = tmp_path / "real" / "tile.tif"
    _write_dem_tile(hole, bounds, elevation=-9999.0, nodata=-9999.0)
    _write_dem_tile(real, bounds, elevation=742.0, nodata=-9999.0)
    index = _index_json(
        tmp_path / "tile_index.json",
        [
            {"url": hole.as_posix(), "bounds": list(bounds)},
            {"url": real.as_posix(), "bounds": list(bounds)},
        ],
    )
    windows = _count_windowed_reads(monkeypatch)

    sampler = export_elevation.ElevationSampler.for_index(index, cache=False)
    try:
        value = sampler.sample(-84.15, 34.65)
    finally:
        sampler.close()

    assert value == pytest.approx(742.0)
    # One block off each tile: the fall-through is a second read, not a
    # re-read of the first tile.
    assert len(windows) == 2


# --- The shared sample cache (#1287) ---------------------------------------
#
# Three exporters sample DEM points, and two of them sample the SAME points at
# the same interval by construction. The cache is what stops the second one
# paying for the first one's work again, and what makes a re-run after a
# failure nearly free. These are the properties it has to hold to be safe on a
# path a hiker reads a climb off: it must not answer for tiles that have been
# re-flown, and a gap must stay a gap rather than becoming a re-read.


def _cache_file(index_path):
    return index_path.parent / export_elevation.SAMPLE_CACHE_NAME


def test_a_cached_point_costs_no_open_and_no_read_at_all(tmp_path, monkeypatch):
    tile = tmp_path / "flat" / "tile.tif"
    _write_dem_tile(tile, (-84.3, 34.5, -84.0, 34.8), elevation=515.0)
    index = _index_json(
        tmp_path / "tile_index.json",
        [{"url": tile.as_posix(), "bounds": [-84.3, 34.5, -84.0, 34.8], "last_modified": "Wed, 15 Feb 2023 00:00:00 GMT"}],
    )

    first = export_elevation.ElevationSampler.for_index(index)
    try:
        assert first.sample(-84.15, 34.65) == pytest.approx(515.0)
    finally:
        first.close()
    assert _cache_file(index).exists()

    _forbid_raster_opens(monkeypatch)
    second = export_elevation.ElevationSampler.for_index(index)
    try:
        assert second.sample(-84.15, 34.65) == pytest.approx(515.0)
    finally:
        second.close()


def test_a_re_flown_tile_discards_the_whole_cache_rather_than_merging(tmp_path):
    """A cell USGS re-published must not be answered from the samples taken
    off the old one. The marker is lib/freshness_state.py's elevation_marker -
    the sorted set of editions the index pins - and a difference throws the
    file away entirely, because a merge would keep serving exactly the entries
    that are now wrong.
    """
    bounds = (-84.3, 34.5, -84.0, 34.8)
    tile = tmp_path / "flat" / "tile.tif"
    _write_dem_tile(tile, bounds, elevation=515.0)
    index = _index_json(
        tmp_path / "tile_index.json",
        [{"url": tile.as_posix(), "bounds": list(bounds), "last_modified": "Wed, 15 Feb 2023 00:00:00 GMT"}],
    )

    first = export_elevation.ElevationSampler.for_index(index)
    try:
        first.sample(-84.15, 34.65)
    finally:
        first.close()

    # The same cell, re-flown: same URL, new Last-Modified. Re-written on disk
    # with a genuinely different elevation, so an answer served from the stale
    # cache is visible rather than merely suspected.
    _write_dem_tile(tile, bounds, elevation=901.0)
    _index_json(
        tmp_path / "tile_index.json",
        [{"url": tile.as_posix(), "bounds": list(bounds), "last_modified": "Mon, 01 Jun 2026 00:00:00 GMT"}],
    )

    second = export_elevation.ElevationSampler.for_index(index)
    try:
        assert second.sample(-84.15, 34.65) == pytest.approx(901.0)
    finally:
        second.close()

    assert json.loads(_cache_file(index).read_text())["marker"].endswith("Mon, 01 Jun 2026 00:00:00 GMT")


def test_a_dem_gap_is_cached_as_a_gap_and_stays_none(tmp_path, monkeypatch):
    """A hole in the DEM is a finding, not a miss.

    Storing it as an absence would make every gap the most expensive point in
    the run - re-read on every pass, and re-read across every re-run - which
    is backwards, because a gap is the point that cost the most to establish
    (it went through every covering tile before it was one).
    """
    bounds = (-84.3, 34.5, -84.0, 34.8)
    tile = tmp_path / "hole" / "tile.tif"
    _write_dem_tile(tile, bounds, elevation=-9999.0, nodata=-9999.0)
    index = _index_json(
        tmp_path / "tile_index.json",
        [{"url": tile.as_posix(), "bounds": list(bounds), "last_modified": "Wed, 15 Feb 2023 00:00:00 GMT"}],
    )

    first = export_elevation.ElevationSampler.for_index(index)
    try:
        assert first.sample(-84.15, 34.65) is None
    finally:
        first.close()

    stored = json.loads(_cache_file(index).read_text())["samples"]
    assert stored == {"-84.15,34.65": None}, "a gap is stored as an explicit null, not left out"

    _forbid_raster_opens(monkeypatch)
    second = export_elevation.ElevationSampler.for_index(index)
    try:
        assert second.sample(-84.15, 34.65) is None
    finally:
        second.close()


def test_a_point_no_tile_covers_is_cached_as_a_gap_too(tmp_path, monkeypatch):
    """The other kind of gap - no covering tile at all - takes the same path.
    It is the cheap one to establish, but caching it keeps one rule rather
    than two."""
    tile = tmp_path / "flat" / "tile.tif"
    _write_dem_tile(tile, (-84.3, 34.5, -84.0, 34.8), elevation=515.0)
    index = _index_json(
        tmp_path / "tile_index.json",
        [{"url": tile.as_posix(), "bounds": [-84.3, 34.5, -84.0, 34.8], "last_modified": "x"}],
    )

    first = export_elevation.ElevationSampler.for_index(index)
    try:
        assert first.sample(-70.0, 20.0) is None
    finally:
        first.close()

    _forbid_raster_opens(monkeypatch)
    second = export_elevation.ElevationSampler.for_index(index)
    try:
        assert second.sample(-70.0, 20.0) is None
    finally:
        second.close()


def test_the_same_point_asked_for_twice_in_one_run_is_read_once(tmp_path, monkeypatch):
    """Which is not a contrivance: a junction graph asks for each node's
    coordinate once per edge that meets there, and the two network exporters
    ask for the whole graph's points twice between them."""
    tile = tmp_path / "flat" / "tile.tif"
    _write_dem_tile(tile, (-84.3, 34.5, -84.0, 34.8), elevation=515.0)
    index = _index_json(tmp_path / "tile_index.json", [{"url": tile.as_posix(), "bounds": [-84.3, 34.5, -84.0, 34.8]}])
    windows = _count_windowed_reads(monkeypatch)

    sampler = export_elevation.ElevationSampler.for_index(index, cache=False)
    try:
        values = sampler.sample_many([(-84.15, 34.65)] * 5)
    finally:
        sampler.close()

    assert values == [pytest.approx(515.0)] * 5
    assert len(windows) == 1


# --- The key is the point itself ------------------------------
#
# The cache once keyed a point to 6 decimals and answered a key
# with whoever asked it first, so a point a hair across a 3DEP pixel edge from
# one asked before it took that point's pixel: monthly run 30 published the
# neighbouring pixel on 133 samples of 123 graph edges that way. These hold the
# rule that replaced it, a key is one point, on the ramp tile, whose value at a
# point is its column, so the pixel an answer came from shows in the number.

# Columns 511 and 512 of _tiled_ramp_tile meet at -84.15, and these two points
# sit 1.5e-7 degrees either side of that edge: one 6-decimal key, two pixels.
WEST_OF_EDGE = (-84.15 - 1.5e-7, 34.65)
EAST_OF_EDGE = (-84.15 + 1.5e-7, 34.65)


def _ramp_index(tmp_path):
    """The ramp tile, indexed with its edition pinned, so its samples reach the cache file."""
    tile = _tiled_ramp_tile(tmp_path / "ramp.tif")
    return _index_json(
        tmp_path / "tile_index.json",
        [{"url": tile.as_posix(), "bounds": [-84.3, 34.5, -84.0, 34.8], "last_modified": "Wed, 15 Feb 2023 00:00:00 GMT"}],
    )


def _six_decimal_key(lon, lat):
    """The key every samples.json written under the old keys holds a point under."""
    return f"{lon:.6f},{lat:.6f}"


def test_the_edge_points_share_a_six_decimal_key_and_read_columns_511_and_512_cold(tmp_path):
    """What the next two tests stand on: one key under the old rule, two pixels when each is read on its own."""
    assert _six_decimal_key(*WEST_OF_EDGE) == _six_decimal_key(*EAST_OF_EDGE)
    index = _ramp_index(tmp_path)
    cold = []
    for point in (WEST_OF_EDGE, EAST_OF_EDGE):
        sampler = export_elevation.ElevationSampler.for_index(index, cache=False)
        try:
            cold.append(sampler.sample(*point))
        finally:
            sampler.close()
    assert cold == [511.0, 512.0]


def test_sample_many_answers_two_points_across_a_pixel_edge_each_with_its_own_pixel(tmp_path):
    sampler = export_elevation.ElevationSampler.for_index(_ramp_index(tmp_path))
    try:
        assert sampler.sample_many([WEST_OF_EDGE, EAST_OF_EDGE]) == [511.0, 512.0]
        assert sampler.sample_many([EAST_OF_EDGE, WEST_OF_EDGE]) == [512.0, 511.0]
    finally:
        sampler.close()


def test_samples_json_from_an_earlier_run_never_answers_a_point_across_a_pixel_edge_from_its_own(tmp_path):
    """Monthly run 30's 133 samples in small: an earlier run asked the point west of the edge and wrote samples.json,
    and this run asks the point east of it."""
    index = _ramp_index(tmp_path)
    earlier = export_elevation.ElevationSampler.for_index(index)
    try:
        assert earlier.sample(*WEST_OF_EDGE) == 511.0
    finally:
        earlier.close()

    this = export_elevation.ElevationSampler.for_index(index)
    try:
        assert this.sample(*EAST_OF_EDGE) == 512.0
    finally:
        this.close()


def test_cache_key_reads_back_to_the_points_own_doubles_and_parts_two_adjacent_ones():
    """A key is one point: each coordinate as repr writes it, which reads back to that same double, so two points
    share a key only when they are one point. A numpy double is keyed as the Python float it equals."""
    lon, lat = -84.15, 34.65
    nudged = math.nextafter(lon, 0.0)
    assert export_elevation._cache_key(lon, lat) == "-84.15,34.65"
    assert export_elevation._cache_key(nudged, lat) != export_elevation._cache_key(lon, lat)
    for point in [(lon, lat), (nudged, lat), WEST_OF_EDGE, EAST_OF_EDGE]:
        assert tuple(float(part) for part in export_elevation._cache_key(*point).split(",")) == point
    assert export_elevation._cache_key(np.float64(lon), np.float64(lat)) == "-84.15,34.65"


@pytest.mark.parametrize("keys", [None, "6 decimals"], ids=["no keys field, as the old files have", "another rule"])
def test_samples_json_keyed_under_another_rule_is_discarded_whole(tmp_path, keys):
    """An old file's key can be a new point's exact key: "-84.150001,34.650001" is the 6-decimal key every point
    within half a millionth of a degree of that one was stored under, and that one point's exact key too. So a file
    whose `keys` is not SAMPLE_CACHE_KEYS answers nothing, whatever its marker, and is written over in the new form."""
    index = _ramp_index(tmp_path)
    point = (-84.150001, 34.650001)
    assert _six_decimal_key(*point) == export_elevation._cache_key(*point)
    stored = {"marker": elevation_marker(index), "samples": {_six_decimal_key(*point): 9999.0}}
    if keys is not None:
        stored["keys"] = keys
    # 9999 is no column of the ramp: the value a neighbour in another pixel could have left under that key.
    _cache_file(index).write_text(json.dumps(stored))

    sampler = export_elevation.ElevationSampler.for_index(index)
    try:
        assert sampler.sample(*point) == 511.0
    finally:
        sampler.close()

    written = json.loads(_cache_file(index).read_text())
    assert written["keys"] == export_elevation.SAMPLE_CACHE_KEYS == "exact"
    assert written["samples"] == {"-84.150001,34.650001": 511.0}


def test_an_unreadable_cache_costs_a_slow_run_and_not_the_export(tmp_path):
    """The cache is an optimisation, so a corrupt one is treated as no cache
    rather than as a reason to stop. A half-written file is exactly what a run
    killed at the job timeout could leave behind, which is the failure this
    whole change is about."""
    tile = tmp_path / "flat" / "tile.tif"
    _write_dem_tile(tile, (-84.3, 34.5, -84.0, 34.8), elevation=515.0)
    index = _index_json(tmp_path / "tile_index.json", [{"url": tile.as_posix(), "bounds": [-84.3, 34.5, -84.0, 34.8]}])
    _cache_file(index).write_text('{"marker": "x", "samples": {"-84.150')

    sampler = export_elevation.ElevationSampler.for_index(index)
    try:
        assert sampler.sample(-84.15, 34.65) == pytest.approx(515.0)
    finally:
        sampler.close()


def test_a_non_finite_value_in_the_cache_file_is_never_served_as_an_elevation(tmp_path):
    """#659 through the other door.

    `_read_tile` refuses a non-finite sample at the tile, because `json.dumps`
    writes one out as the bare token `NaN` or `Infinity` and `JSON.parse` on
    the phone rejects the whole profile rather than the one point. The cache
    is the only path a value takes into that artifact WITHOUT passing that
    guard, and `json.loads` reads both tokens back as floats without
    complaining - so before this was checked on load, a file carrying one was
    served straight through to elevation_profile.json.

    Written with the file hand-built rather than produced, because this code
    cannot produce one: every value it stores came through the tile guard.
    That is the point - the file outlives the run, and whatever wrote it last
    is not necessarily this.
    """
    bounds = (-84.3, 34.5, -84.0, 34.8)
    tile = tmp_path / "flat" / "tile.tif"
    _write_dem_tile(tile, bounds, elevation=515.0)
    index = _index_json(
        tmp_path / "tile_index.json",
        [{"url": tile.as_posix(), "bounds": list(bounds), "last_modified": "Wed, 15 Feb 2023 00:00:00 GMT"}],
    )
    marker = elevation_marker(index)

    for token in ("Infinity", "-Infinity", "NaN"):
        # Written as text rather than through json.dumps, because these are
        # tokens json.dumps only emits for a float this code cannot hold. In
        # the current form (`keys`, the point's exact key), so it is the value
        # check that refuses it and not the keys check.
        _cache_file(index).write_text(
            '{"keys": "exact", "marker": %s, "samples": {"-84.15,34.65": %s}}' % (json.dumps(marker), token)
        )
        sampler = export_elevation.ElevationSampler.for_index(index)
        try:
            value = sampler.sample(-84.15, 34.65)
        finally:
            sampler.close()
        assert value == pytest.approx(515.0), f"a cached {token} was served as an elevation"
        assert math.isfinite(value)


def test_a_cache_value_that_is_not_a_number_is_refused_along_with_the_file(tmp_path):
    """The other half of the same check, and the reason the whole file goes
    rather than the one entry: a value that could not be an elevation means
    nothing here wrote this file, and there is no argument for trusting the
    rest of what that producer left. So the good-looking neighbour is dropped
    too, and both points are re-read."""
    bounds = (-84.3, 34.5, -84.0, 34.8)
    tile = tmp_path / "flat" / "tile.tif"
    _write_dem_tile(tile, bounds, elevation=515.0)
    index = _index_json(
        tmp_path / "tile_index.json",
        [{"url": tile.as_posix(), "bounds": list(bounds), "last_modified": "Wed, 15 Feb 2023 00:00:00 GMT"}],
    )
    _cache_file(index).write_text(
        json.dumps(
            {
                "keys": export_elevation.SAMPLE_CACHE_KEYS,
                "marker": elevation_marker(index),
                # A string where a number belongs, and a bool - which is an
                # `int` in Python and would otherwise read as one metre.
                "samples": {"-84.15,34.65": "515.0", "-84.16,34.65": True},
            }
        )
    )

    sampler = export_elevation.ElevationSampler.for_index(index)
    try:
        assert sampler.sample_many([(-84.15, 34.65), (-84.16, 34.65)]) == [
            pytest.approx(515.0),
            pytest.approx(515.0),
        ]
    finally:
        sampler.close()


def test_a_cell_added_to_the_index_discards_the_cache_as_a_re_flown_one_does(tmp_path):
    """The marker is over the SET of cells, not only over their editions.

    Worth pinning because "the cache survives everything except a re-fly" is
    the reading `_load_sample_cache`'s first paragraph invites, and it is
    wrong: `elevation_marker` joins one key per indexed entry, so an index
    that merely GREW has a different marker and the whole file goes. That is
    not a corner - fetch_elevation.py rebuilds the index from the network
    extent every run, and #1311 is the run where it went from ~110 cells to
    473.

    Observed through the value rather than through the file, so the assertion
    is about what a hiker would read. The first cell's ground is changed under
    an unchanged `last_modified` purely as a fixture device - it is what makes
    a stale answer visible instead of merely suspected, the same device
    test_a_cell_with_no_pinned_edition_is_never_answered_from_the_file uses.
    """
    first_bounds = (-84.3, 34.5, -84.0, 34.8)
    second_bounds = (-83.9, 34.5, -83.6, 34.8)
    first = tmp_path / "first" / "tile.tif"
    second = tmp_path / "second" / "tile.tif"
    _write_dem_tile(first, first_bounds, elevation=515.0)
    stamped = {"last_modified": "Wed, 15 Feb 2023 00:00:00 GMT"}
    index = _index_json(tmp_path / "tile_index.json", [{"url": first.as_posix(), "bounds": list(first_bounds), **stamped}])

    sampler = export_elevation.ElevationSampler.for_index(index)
    try:
        assert sampler.sample(-84.15, 34.65) == pytest.approx(515.0)
    finally:
        sampler.close()
    assert json.loads(_cache_file(index).read_text())["samples"] == {"-84.15,34.65": 515.0}

    _write_dem_tile(second, second_bounds, elevation=222.0)
    _write_dem_tile(first, first_bounds, elevation=901.0)
    _index_json(
        tmp_path / "tile_index.json",
        [
            {"url": first.as_posix(), "bounds": list(first_bounds), **stamped},
            {"url": second.as_posix(), "bounds": list(second_bounds), **stamped},
        ],
    )

    grown = export_elevation.ElevationSampler.for_index(index)
    try:
        assert grown.sample(-84.15, 34.65) == pytest.approx(901.0), "the grown index was served the old index's samples"
    finally:
        grown.close()


def test_the_cache_lands_beside_the_tile_index_it_was_sampled_against(tmp_path):
    """Where the file lives is the reason a test suite cannot write samples
    into the real data tree, so it is worth asserting rather than assuming -
    and it is why the real path resolves inside data/raw/elevation/, which
    publish-vector-data.yml's FETCH_OUTPUTS already carries between runs."""
    tile = tmp_path / "flat" / "tile.tif"
    _write_dem_tile(tile, (-84.3, 34.5, -84.0, 34.8), elevation=515.0)
    (tmp_path / "nested").mkdir()
    index = _index_json(tmp_path / "nested" / "tile_index.json", [{"url": tile.as_posix(), "bounds": [-84.3, 34.5, -84.0, 34.8]}])

    sampler = export_elevation.ElevationSampler.for_index(index)
    try:
        sampler.sample(-84.15, 34.65)
    finally:
        sampler.close()

    assert (tmp_path / "nested" / "samples.json").exists()
    assert export_elevation.SAMPLE_CACHE_PATH == export_elevation.ELEVATION_INDEX_PATH.parent / "samples.json"


def test_a_point_the_transformer_cannot_place_is_a_gap_and_not_a_pixel(tmp_path, monkeypatch):
    """The guard in _read_tile, reached the only way it can be.

    No CRS pair tried here produces a non-finite coordinate - pyproj 3.7.2
    clamps out-of-domain points rather than answering inf (checked 2026-09-08
    against a Web Mercator pole and a UTM antipode) - so the transformer is
    replaced with one that answers NaN. That is a fixture, not a discovery
    about pyproj, and the test says so.

    What it pins is the choice, not the arithmetic: a coordinate with no
    position in the tile's grid reads as a gap. The vectorised cast would
    otherwise turn a NaN into some arbitrary pixel index and publish whatever
    was there as an elevation, which is the confidently-wrong answer this
    codebase spends most of its comments avoiding.
    """
    tile = tmp_path / "flat" / "tile.tif"
    _write_dem_tile(tile, (-84.3, 34.5, -84.0, 34.8), elevation=515.0)
    index = _index_json(tmp_path / "tile_index.json", [{"url": tile.as_posix(), "bounds": [-84.3, 34.5, -84.0, 34.8]}])

    class _NanTransformer:
        def transform(self, xs, ys):
            return np.full(len(xs), np.nan), np.full(len(ys), np.nan)

    sampler = export_elevation.ElevationSampler.for_index(index, cache=False)
    monkeypatch.setattr(sampler, "_transformer_to", lambda crs: _NanTransformer())
    try:
        assert sampler.sample(-84.15, 34.65) is None
    finally:
        sampler.close()


# --- The cells the marker cannot pin ---------------------------------------
#
# The cache's whole safety argument is the marker: it is the sorted set of
# per-cell editions, so a re-flown cell moves it and the file is thrown away.
# The argument has one hole, and a documented, tolerated failure opens it. A
# cell whose HEAD did not answer carries no `last_modified`, `edition_key`
# falls back to a constant for it, and the marker then holds still while that
# cell's ground moves - so two runs that both failed that HEAD share a marker
# and the second is served the first's elevations. These pin the fix:
# those cells' points never reach the file, and only those cells' do.


def test_a_cell_with_no_pinned_edition_is_never_answered_from_the_file(tmp_path):
    """The stale-ground case, run end to end: the pixels change under a cell
    whose HEAD never answered, and the second run must read the new ground.

    Written as "the tile's values changed and the index did not" because that
    is exactly the shape a re-fly takes when the HEAD is failing - the URL is
    `current/`, so nothing about the index says anything happened.
    """
    bounds = (-84.3, 34.5, -84.0, 34.8)
    tile = tmp_path / "unstamped" / "tile.tif"
    _write_dem_tile(tile, bounds, elevation=515.0)
    # No `last_modified`: this is what stamp_last_modified() leaves when the
    # HEAD fails, and what it promises costs freshness detail and nothing else.
    index = _index_json(tmp_path / "tile_index.json", [{"url": tile.as_posix(), "bounds": list(bounds)}])

    first = export_elevation.ElevationSampler.for_index(index)
    try:
        assert first.sample(-84.15, 34.65) == pytest.approx(515.0)
    finally:
        first.close()

    assert json.loads(_cache_file(index).read_text())["samples"] == {}, (
        "a sample from a cell with no pinned edition must not be written at all"
    )

    _write_dem_tile(tile, bounds, elevation=901.0)  # re-flown; the index cannot tell
    second = export_elevation.ElevationSampler.for_index(index)
    try:
        assert second.sample(-84.15, 34.65) == pytest.approx(901.0), "the second run served ground that had moved"
    finally:
        second.close()


def test_one_unstamped_cell_does_not_cost_the_stamped_ones_their_cache(tmp_path):
    """Scoped to the cells, not to the file.

    Refusing the whole cache because one of 473 HEADs flaked would put both
    per-edge steps back on the full re-read #1287 - "Export the climb along
    each graph edge" hangs indefinitely, reproducibly, on the UA publish - was
    killed by, to protect points that cell never touched. So the stamped
    cell's point is in the file and the unstamped cell's is not.
    """
    stamped_bounds = (-84.3, 34.5, -84.0, 34.8)
    unstamped_bounds = (-84.0, 34.5, -83.7, 34.8)
    stamped = tmp_path / "stamped" / "tile.tif"
    unstamped = tmp_path / "unstamped" / "tile.tif"
    _write_dem_tile(stamped, stamped_bounds, elevation=515.0)
    _write_dem_tile(unstamped, unstamped_bounds, elevation=222.0)
    index = _index_json(
        tmp_path / "tile_index.json",
        [
            {"url": stamped.as_posix(), "bounds": list(stamped_bounds), "last_modified": "Wed, 15 Feb 2023 00:00:00 GMT"},
            {"url": unstamped.as_posix(), "bounds": list(unstamped_bounds)},
        ],
    )

    sampler = export_elevation.ElevationSampler.for_index(index)
    try:
        assert sampler.sample_many([(-84.15, 34.65), (-83.85, 34.65)]) == [pytest.approx(515.0), pytest.approx(222.0)]
    finally:
        sampler.close()

    assert json.loads(_cache_file(index).read_text())["samples"] == {"-84.15,34.65": 515.0}


def test_falling_THROUGH_an_unpinned_cell_holds_the_point_out_too(tmp_path):
    """The condition is "any covering tile", not "the tile that answered", and
    that distinction is the whole of this test.

    A point covered first by a cell whose HEAD never answered and then by a
    stamped one is ANSWERED by the stamped cell - so a rule that asked only
    which tile produced the number would call it cacheable. It is not. The
    unpinned cell has a hole there today; a re-fly can fill that hole, and the
    marker cannot see it happen, so the point would then be answered by the
    unpinned cell and the file would go on serving the stamped one's ground
    forever. The answer that fell THROUGH an unpinned tile is exactly as
    edition-dependent as one that came from it.

    Run end to end - the hole fills between the two runs - because the
    bookkeeping is not what matters here; what matters is which elevation the
    second run publishes.
    """
    bounds = (-84.3, 34.5, -84.0, 34.8)
    unstamped = tmp_path / "unstamped" / "tile.tif"
    stamped = tmp_path / "stamped" / "tile.tif"
    _write_dem_tile(unstamped, bounds, elevation=-9999.0, nodata=-9999.0)  # a hole, for now
    _write_dem_tile(stamped, bounds, elevation=515.0, nodata=-9999.0)
    # The unstamped cell FIRST in index order, so it is the one tried first
    # and fallen through - the mosaic rule decides order, and this is the case
    # where the two rules meet.
    index = _index_json(
        tmp_path / "tile_index.json",
        [
            {"url": unstamped.as_posix(), "bounds": list(bounds)},
            {"url": stamped.as_posix(), "bounds": list(bounds), "last_modified": "Wed, 15 Feb 2023 00:00:00 GMT"},
        ],
    )

    first = export_elevation.ElevationSampler.for_index(index)
    try:
        assert first.sample(-84.15, 34.65) == pytest.approx(515.0)
    finally:
        first.close()

    assert json.loads(_cache_file(index).read_text())["samples"] == {}, (
        "a point that fell through a cell with no pinned edition must not be written either"
    )

    # The re-fly the marker cannot see: the unpinned cell now has real ground
    # where it had a hole, and it is first in index order, so it owns the
    # point. Nothing about the index says anything changed.
    _write_dem_tile(unstamped, bounds, elevation=901.0, nodata=-9999.0)
    second = export_elevation.ElevationSampler.for_index(index)
    try:
        assert second.sample(-84.15, 34.65) == pytest.approx(901.0), (
            "the second run served the elevation the point fell through to, from a cell that has since filled its hole"
        )
    finally:
        second.close()


def test_a_dated_filename_pins_an_edition_without_a_head_answering(tmp_path):
    """The other shape `edition_key` reads. 3DEP editions used to arrive as a
    new dated filename (#550), which pins the edition on its own - so an entry
    in that form is cacheable with no `last_modified` at all, and treating
    "no timestamp" as "no edition" would have thrown away a real one."""
    bounds = (-84.3, 34.5, -84.0, 34.8)
    tile = tmp_path / "dated" / "USGS_13_n35w084_20230215.tif"
    _write_dem_tile(tile, bounds, elevation=515.0)
    index = _index_json(tmp_path / "tile_index.json", [{"url": tile.as_posix(), "bounds": list(bounds)}])

    sampler = export_elevation.ElevationSampler.for_index(index)
    try:
        assert sampler.sample(-84.15, 34.65) == pytest.approx(515.0)
    finally:
        sampler.close()

    assert json.loads(_cache_file(index).read_text())["samples"] == {"-84.15,34.65": 515.0}


def test_a_failed_block_read_is_raised_and_not_published_as_a_dem_gap(tmp_path, monkeypatch):
    """The worst confusion available on this path, so it is pinned.

    Tiles are read on worker threads now. A read that raises inside a worker
    and comes back as None would be indistinguishable from a hole in the DEM -
    the profile would publish a gap where the truth is "the bucket answered
    503", and nothing would say so. `pool.map` re-raises on iteration, which
    is what makes this hold; nothing at the call site says it, so it is
    asserted rather than assumed.
    """
    bounds = (-84.3, 34.5, -84.0, 34.8)
    tile = tmp_path / "flat" / "tile.tif"
    _write_dem_tile(tile, bounds, elevation=515.0)
    index = _index_json(tmp_path / "tile_index.json", [{"url": tile.as_posix(), "bounds": list(bounds)}])

    real_open = rasterio.open

    class _RefusingDataset:
        def __init__(self, dataset):
            self._dataset = dataset

        def read(self, *args, **kwargs):
            raise OSError("HTTP 503 from the bucket partway through a range read")

        def close(self):
            self._dataset.close()

        def __getattr__(self, name):
            return getattr(self._dataset, name)

    monkeypatch.setattr(rasterio, "open", lambda *a, **k: _RefusingDataset(real_open(*a, **k)))

    sampler = export_elevation.ElevationSampler.for_index(index, cache=False)
    try:
        with pytest.raises(OSError, match="503"):
            sampler.sample_many([(-84.15, 34.65)])
    finally:
        sampler.close()


def test_an_infinite_sample_is_a_gap_exactly_as_a_nan_one_is(tmp_path):
    """#659 was NaN, and the fix it asked for was "a non-finite float is never
    an elevation". `json.dumps` writes an infinity as the bare token
    `Infinity`, which JSON.parse rejects the same way it rejects `NaN` - so
    the same re-encode that could produce one could produce the other, and
    both take the profile down client-side rather than leaving a hole in it.

    No tile here has ever held one; this pins the choice, not a sighting."""
    bounds = (-84.3, 34.5, -84.0, 34.8)
    tile = tmp_path / "inf" / "tile.tif"
    _write_dem_tile(tile, bounds, elevation=float("inf"))
    index = _index_json(tmp_path / "tile_index.json", [{"url": tile.as_posix(), "bounds": list(bounds)}])

    sampler = export_elevation.ElevationSampler.for_index(index, cache=False)
    try:
        assert sampler.sample(-84.15, 34.65) is None
    finally:
        sampler.close()
