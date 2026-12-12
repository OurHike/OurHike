"""tools/build_trails.py: clipping, Douglas-Peucker, shaping, and the fetch plumbing, on invented lines only."""

from __future__ import annotations

import json
import math
import random
import urllib.error
import urllib.parse
from itertools import pairwise

import build_trails as bt
import pytest

BOX = (-75.3, 40.55, -73.4, 43.3)


def worst_offset_m(line, simplified):
    """How far, in metres, the furthest original point lies from the simplified line, on the projection simplify()
    itself uses (centred on the original line's mean latitude)."""
    xy = dict(zip(map(tuple, line), bt._project(line), strict=True))
    kept = [xy[tuple(p)] for p in simplified]
    return max(min(bt._distance_to_segment(xy[tuple(p)], a, b) for a, b in pairwise(kept)) for p in line)


def wiggly_line(n, seed=7, amplitude_deg=0.0004):
    """An invented trail: n points heading north-east with a random sideways wobble of up to ~45 m."""
    rng = random.Random(seed)
    return [[-74.5 + i * 0.0001, 41.0 + i * 0.00008 + rng.uniform(-amplitude_deg, amplitude_deg)] for i in range(n)]


def load(fixtures, name):
    return json.loads((fixtures / name).read_text(encoding="utf-8"))


# --- reading GeoJSON -------------------------------------------------------------------------------------------


def test_lines_of_reads_linestring_and_multilinestring_and_drops_height():
    assert bt.lines_of({"type": "LineString", "coordinates": [[1, 2, 300], [3, 4, 301]]}) == [[[1.0, 2.0], [3.0, 4.0]]]
    multi = {"type": "MultiLineString", "coordinates": [[[1, 2], [3, 4]], [[5, 6], [7, 8]]]}
    assert bt.lines_of(multi) == [[[1.0, 2.0], [3.0, 4.0]], [[5.0, 6.0], [7.0, 8.0]]]


@pytest.mark.parametrize("geometry", [None, {}, {"type": "Point", "coordinates": [1, 2]}])
def test_lines_of_gives_nothing_for_a_missing_or_non_line_geometry(geometry):
    assert bt.lines_of(geometry) == []


def test_only_the_at_centerline_is_read_from_ourhikes_trails_geojson(fixtures):
    doc = load(fixtures, "at_trails.json")
    lines = bt.lines_from_features(doc["features"], keep=bt.is_at_centerline)
    # chain 0 (one line), chain 1 (two parts); the side trail and the null geometry give nothing
    assert len(lines) == 3
    assert [[-74.2, 41.3], [-74.21, 41.31]] not in lines


# --- clipping --------------------------------------------------------------------------------------------------


def test_clip_segment_wholly_inside_is_the_whole_segment():
    assert bt.clip_segment([-74.0, 41.0], [-74.1, 41.1], BOX) == (0.0, 1.0)


def test_clip_segment_wholly_outside_is_none():
    assert bt.clip_segment([-72.0, 41.0], [-72.5, 41.1], BOX) is None


def test_clip_segment_leaving_through_the_east_edge_stops_on_it():
    t0, t1 = bt.clip_segment([-74.4, 41.0], [-72.4, 41.0], BOX)
    assert t0 == 0.0
    assert t1 == pytest.approx(0.5)


def test_clip_line_inside_the_box_comes_back_unchanged():
    line = [[-74.0, 41.0], [-74.1, 41.1], [-74.2, 41.0]]
    assert bt.clip_line(line, BOX) == [line]


def test_clip_line_that_leaves_ends_exactly_on_the_box_edge():
    [piece] = bt.clip_line([[-74.0, 41.0], [-73.0, 41.0], [-72.0, 41.0]], BOX)
    assert piece[0] == [-74.0, 41.0]
    assert piece[-1] == pytest.approx([-73.4, 41.0])


def test_clip_line_that_leaves_and_comes_back_is_two_pieces_with_no_chord_between():
    line = [[-74.0, 41.0], [-73.0, 41.0], [-73.0, 41.5], [-74.0, 41.5]]
    pieces = bt.clip_line(line, BOX)
    assert len(pieces) == 2
    assert pieces[0][-1] == pytest.approx([-73.4, 41.0])
    assert pieces[1][0] == pytest.approx([-73.4, 41.5])
    assert all(p[0] <= -73.4 + 1e-12 for piece in pieces for p in piece)


def test_clip_line_crossing_the_box_with_both_ends_outside_keeps_the_part_inside():
    [piece] = bt.clip_line([[-76.0, 41.0], [-73.0, 41.0]], BOX)
    assert piece == [pytest.approx([-75.3, 41.0]), pytest.approx([-73.4, 41.0])]


def test_clip_line_wholly_outside_is_nothing():
    assert bt.clip_line([[-78.0, 38.0], [-77.9, 38.1]], BOX) == []


def test_clip_line_of_one_point_is_nothing():
    assert bt.clip_line([[-74.0, 41.0]], BOX) == []


def test_every_hike_map_spot_in_the_content_is_inside_the_default_box(hike_it_forward):
    """H17, H18 and H49 sit on the Highlands Trail south of the 40.7 first proposed for the box's south edge."""
    content = json.loads((hike_it_forward / "content" / "challenges.json").read_text(encoding="utf-8"))
    spots = {c["id"]: (c["at"]["lon"], c["at"]["lat"]) for c in content["challenges"] if c.get("at")}
    stops = [(s["lon"], s["lat"]) for c in content["challenges"] for s in c.get("stops", [])]
    assert spots, "the content has no map spots to check"
    assert [cid for cid, spot in spots.items() if not bt.inside(spot, bt.NY_NJ_BOX)] == []
    assert [stop for stop in stops if not bt.inside(stop, bt.NY_NJ_BOX)] == []


# --- simplifying -----------------------------------------------------------------------------------------------


def test_simplify_drops_points_on_a_straight_line_and_keeps_both_ends():
    line = [[-74.0 + i * 0.001, 41.0] for i in range(11)]
    assert bt.simplify(line, 1.0) == [line[0], line[-1]]


def test_simplify_keeps_a_bend_bigger_than_the_tolerance_and_drops_one_smaller():
    # The middle point is 0.0005 deg of latitude (~56 m) off the straight line between the ends.
    line = [[-74.0, 41.0], [-73.99, 41.0005], [-73.98, 41.0]]
    assert bt.simplify(line, 10) == line
    assert bt.simplify(line, 100) == [line[0], line[-1]]


def test_simplify_never_moves_the_line_further_than_the_tolerance():
    line = wiggly_line(2_000)
    for tolerance in (5, 10, 25):
        simplified = bt.simplify(line, tolerance)
        assert len(simplified) < len(line)
        assert worst_offset_m(line, simplified) <= tolerance


def test_simplify_with_zero_tolerance_keeps_every_point():
    line = wiggly_line(50)
    assert bt.simplify(line, 0) == line


def test_simplify_handles_a_line_far_longer_than_the_recursion_limit():
    line = wiggly_line(60_000)
    simplified = bt.simplify(line, 10)
    assert simplified[0] == line[0] and simplified[-1] == line[-1]


def test_simplify_a_closed_loop_keeps_its_shape():
    loop = [
        [-74.0 + 0.01 * math.cos(a / 20 * 2 * math.pi), 41.0 + 0.01 * math.sin(a / 20 * 2 * math.pi)] for a in range(21)
    ]
    simplified = bt.simplify(loop, 10)
    assert len(simplified) > 4
    assert simplified[0] == simplified[-1]


# --- shaping ---------------------------------------------------------------------------------------------------


def test_shape_lines_rounds_to_five_decimals_and_drops_points_that_round_together():
    lines = [[[-74.000001, 41.000001], [-74.000002, 41.000002], [-74.123456789, 41.987654321]]]
    assert bt.shape_lines(lines) == [[[-74.0, 41.0], [-74.12346, 41.98765]]]


def test_shape_lines_drops_a_line_that_rounds_to_a_single_point():
    assert bt.shape_lines([[[-74.000001, 41.0], [-74.000002, 41.0]]]) == []


# --- the whole build -------------------------------------------------------------------------------------------


def fixture_sources(fixtures):
    return {
        "AT": bt.read_geojson_lines(fixtures / "at_trails.json", keep=bt.is_at_centerline),
        "LP": bt.read_geojson_lines(fixtures / "lp_layer.json"),
        "HT": bt.read_geojson_lines(fixtures / "ht_layer.json"),
    }


def test_build_all_writes_exactly_the_three_trails_as_lon_lat_lines(fixtures):
    trails, reports = bt.build_all(fixture_sources(fixtures))
    assert list(trails) == ["AT", "LP", "HT"]
    for lines in trails.values():
        for line in lines:
            assert len(line) >= 2
            assert all(len(p) == 2 and bt.inside(p, bt.NY_NJ_BOX) for p in line)
    assert [r.trail for r in reports] == ["AT", "LP", "HT"]


def test_build_all_cuts_the_at_at_the_box_and_leaves_out_its_part_in_virginia(fixtures):
    trails, reports = bt.build_all(fixture_sources(fixtures))
    at = reports[0]
    assert at.source_lines == 3
    assert at.points_inside == 2 + 5  # chain 0 has two points inside; chain 1's inside part has five
    assert max(p[0] for line in trails["AT"] for p in line) == pytest.approx(-73.4)
    assert min(p[1] for line in trails["AT"] for p in line) > 40


def test_the_default_box_keeps_the_highlands_trail_south_end_and_the_long_path_north_end(fixtures):
    trails, _ = bt.build_all(fixture_sources(fixtures))
    assert [-75.19, 40.59] in trails["HT"][0]
    assert max(p[1] for line in trails["LP"] for p in line) == 43.2


def test_build_all_refuses_a_missing_trail(fixtures):
    sources = fixture_sources(fixtures)
    del sources["HT"]
    with pytest.raises(bt.BuildError, match="HT"):
        bt.build_all(sources)


def test_build_all_refuses_a_trail_with_nothing_inside_the_box(fixtures):
    sources = fixture_sources(fixtures)
    sources["LP"] = [[[-80.0, 35.0], [-80.1, 35.1]]]
    with pytest.raises(bt.BuildError, match="Long Path has no line inside the box"):
        bt.build_all(sources)


def test_to_json_is_compact_and_in_at_lp_ht_order():
    text = bt.to_json({"HT": [[[1, 2], [3, 4]]], "AT": [[[5, 6], [7, 8]]], "LP": []})
    assert text == '{"AT":[[[5,6],[7,8]]],"LP":[],"HT":[[[1,2],[3,4]]]}'


# --- sources ---------------------------------------------------------------------------------------------------


def test_release_from_latest_reads_the_release_field():
    assert bt.release_from_latest({"version": "x", "release": "2026-11-04-2"}) == "2026-11-04-2"


@pytest.mark.parametrize("latest", [{}, {"release": ""}, {"release": 7}, []])
def test_release_from_latest_without_a_release_says_to_pass_one(latest):
    with pytest.raises(bt.BuildError, match="--release"):
        bt.release_from_latest(latest)


def test_at_geojson_url_is_under_the_release():
    assert bt.at_geojson_url("2026-11-04-2") == (
        "https://data.ourhike.org/environments/ua/releases/2026-11-04-2/trails.geojson"
    )


def test_arcgis_query_url_asks_for_every_feature_as_wgs84_geojson():
    url = bt.arcgis_query_url(bt.LP_LAYER_URL, offset=40, page_size=20)
    parts = urllib.parse.urlsplit(url)
    query = dict(urllib.parse.parse_qsl(parts.query))
    assert parts.path.endswith("/Long_Path_2023/FeatureServer/0/query")
    assert query == {
        "where": "1=1",
        "returnGeometry": "true",
        "outSR": "4326",
        "resultOffset": "40",
        "resultRecordCount": "20",
        "f": "geojson",
    }


class FakeFetch:
    """Answers only the URLs it was given, and records every request."""

    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    def __call__(self, url):
        self.asked.append(url)
        for prefix, answer in self.answers.items():
            if url.startswith(prefix):
                if isinstance(answer, Exception):
                    raise answer
                return answer(url) if callable(answer) else answer
        raise AssertionError(f"unexpected request: {url}")


def test_fetch_arcgis_features_follows_exceeded_transfer_limit_to_the_next_page():
    feature = {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[-74, 41], [-74.1, 41.1]]}}

    def page(url):
        offset = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["resultOffset"]
        if offset == "0":
            return {
                "type": "FeatureCollection",
                "features": [feature, feature],
                "properties": {"exceededTransferLimit": True},
            }
        return {"type": "FeatureCollection", "features": [feature]}

    fetch = FakeFetch({bt.HT_LAYER_URL: page})
    assert len(bt.fetch_arcgis_features(bt.HT_LAYER_URL, fetch, page_size=2)) == 3
    assert len(fetch.asked) == 2


def test_fetch_arcgis_features_stops_rather_than_paging_forever():
    feature = {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[-74, 41], [-74.1, 41.1]]}}
    endless = {"type": "FeatureCollection", "features": [feature], "exceededTransferLimit": True}
    fetch = FakeFetch({bt.HT_LAYER_URL: endless})
    with pytest.raises(bt.BuildError, match="stopped after 3 pages"):
        bt.fetch_arcgis_features(bt.HT_LAYER_URL, fetch, page_size=1, max_pages=3)
    assert len(fetch.asked) == 3


@pytest.mark.parametrize("answer", [[], {"features": "none"}, "<html>Not found</html>"])
def test_an_answer_that_is_not_a_feature_collection_is_a_build_error_naming_where_it_came_from(answer):
    with pytest.raises(bt.BuildError, match="Long_Path_2023/FeatureServer/0 is not a GeoJSON FeatureCollection"):
        bt.fetch_arcgis_features(bt.LP_LAYER_URL, FakeFetch({bt.LP_LAYER_URL: answer}))


def test_fetch_arcgis_features_turns_an_arcgis_error_answer_into_a_build_error():
    fetch = FakeFetch({bt.HT_LAYER_URL: {"error": {"code": 400, "message": "Invalid URL"}}})
    with pytest.raises(bt.BuildError, match="Invalid URL"):
        bt.fetch_arcgis_features(bt.HT_LAYER_URL, fetch)


def network_answers(fixtures):
    return {
        f"{bt.R2_BASE}/latest.json": {"release": "2026-11-04-2", "artifacts": {}},
        f"{bt.R2_BASE}/releases/2026-11-04-2/trails.geojson": load(fixtures, "at_trails.json"),
        bt.LP_LAYER_URL: load(fixtures, "lp_layer.json"),
        bt.HT_LAYER_URL: load(fixtures, "ht_layer.json"),
    }


def test_fetch_sources_reads_latest_json_then_the_three_trails(fixtures):
    fetch = FakeFetch(network_answers(fixtures))
    sources, provenance = bt.fetch_sources(fetch)
    assert fetch.asked[0] == f"{bt.R2_BASE}/latest.json"
    assert len(sources["AT"]) == 3  # the side trail is not read
    assert provenance["AT"].endswith("/releases/2026-11-04-2/trails.geojson")
    assert provenance["LP"] == bt.LP_LAYER_URL


def test_fetch_sources_with_a_release_given_does_not_read_latest_json(fixtures):
    fetch = FakeFetch(network_answers(fixtures))
    bt.fetch_sources(fetch, release="2026-11-04-2")
    assert f"{bt.R2_BASE}/latest.json" not in fetch.asked


def test_a_long_path_that_cannot_be_reached_names_the_search_and_the_flag(fixtures):
    answers = network_answers(fixtures)
    answers[bt.LP_LAYER_URL] = urllib.error.URLError("Name or service not known")
    with pytest.raises(bt.BuildError) as raised:
        bt.fetch_sources(FakeFetch(answers))
    assert "Long Path" in str(raised.value)
    assert "--lp-url" in str(raised.value)
    assert "arcgis.com/sharing/rest/search" in str(raised.value)


def test_an_at_that_cannot_be_reached_names_the_flags_that_read_it_elsewhere(fixtures):
    answers = network_answers(fixtures)
    answers[f"{bt.R2_BASE}/latest.json"] = urllib.error.URLError("timed out")
    with pytest.raises(bt.BuildError, match="--at-geojson"):
        bt.fetch_sources(FakeFetch(answers))


# --- command line ----------------------------------------------------------------------------------------------


def test_main_fetches_builds_and_writes_trails_json(fixtures, tmp_path, capsys):
    out = tmp_path / "web" / "data" / "trails.json"
    assert bt.main(["--out", str(out)], fetch=FakeFetch(network_answers(fixtures))) == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert list(written) == ["AT", "LP", "HT"]
    assert all(isinstance(c, float) for line in written["AT"] for p in line for c in p)
    printed = capsys.readouterr().out
    assert "AT:" in printed and "releases/2026-11-04-2/trails.geojson" in printed


def test_main_from_local_files_makes_no_request(fixtures, tmp_path):
    out = tmp_path / "trails.json"
    args = [
        "--out", str(out),
        "--at-geojson", str(fixtures / "at_trails.json"),
        "--lp-geojson", str(fixtures / "lp_layer.json"),
        "--ht-geojson", str(fixtures / "ht_layer.json"),
    ]  # fmt: skip
    assert bt.main(args, fetch=FakeFetch({})) == 0
    assert set(json.loads(out.read_text(encoding="utf-8"))) == {"AT", "LP", "HT"}


def test_main_reports_an_unreachable_source_and_writes_nothing(fixtures, tmp_path, capsys):
    answers = network_answers(fixtures)
    answers[bt.HT_LAYER_URL] = urllib.error.URLError("refused")
    out = tmp_path / "trails.json"
    assert bt.main(["--out", str(out)], fetch=FakeFetch(answers)) == 1
    assert not out.exists()
    assert "--ht-url" in capsys.readouterr().err


def test_main_reports_a_local_file_that_is_not_geojson_and_writes_nothing(fixtures, tmp_path, capsys):
    broken = tmp_path / "lp.json"
    broken.write_text("[1, 2, 3]", encoding="utf-8")
    out = tmp_path / "trails.json"
    args = [
        "--out", str(out),
        "--at-geojson", str(fixtures / "at_trails.json"),
        "--lp-geojson", str(broken),
        "--ht-geojson", str(fixtures / "ht_layer.json"),
    ]  # fmt: skip
    assert bt.main(args, fetch=FakeFetch({})) == 1
    assert not out.exists()
    assert "is not a GeoJSON FeatureCollection" in capsys.readouterr().err


def test_main_refuses_a_negative_tolerance(tmp_path):
    with pytest.raises(SystemExit):
        bt.main(["--out", str(tmp_path / "t.json"), "--tolerance", "-1"], fetch=FakeFetch({}))


def test_main_refuses_a_box_with_its_corners_the_wrong_way_round(tmp_path):
    with pytest.raises(SystemExit):
        bt.main(["--out", str(tmp_path / "t.json"), "--box", "-73.4", "40.55", "-75.3", "43.3"], fetch=FakeFetch({}))
