"""geo.Route's fast paths give the answers of the shapely calls they replaced.

Route.locate stands in for shapely.line_locate_point on the whole line, and Route.substring_ll for
shapely.ops.substring; both were replaced for speed (2026-12-10), so each is checked here against the original on an
invented route: a zigzag long enough to span several of locate's pieces, and one that doubles back on itself.
"""
import numpy as np
import pandas as pd
import shapely
from shapely.ops import substring

import app_support as A
import geo


def zigzag(n=1500):
    """An invented route in EPSG:5070 metres: n vertices zigzagging north, its miles counted along it."""
    rng = np.random.default_rng(3)
    x = np.cumsum(rng.uniform(-80, 80, n)) + 1.5e6
    y = np.cumsum(rng.uniform(10, 60, n)) + 2.0e6
    xy = np.column_stack([x, y])
    miles = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]) / geo.MI
    return geo.Route(xy, miles)


def test_locate_matches_shapely_on_points_near_and_far_from_the_route():
    r = zigzag()
    rng = np.random.default_rng(5)
    on = shapely.get_coordinates(r.points_m(rng.uniform(r.lo, r.hi, 400)))
    x, y = on[:, 0] + rng.normal(0, 300, 400), on[:, 1] + rng.normal(0, 300, 400)
    pts = shapely.points(x, y)
    along, off = r.locate(x, y)
    assert np.allclose(along, shapely.line_locate_point(r.line, pts), atol=1e-6)
    assert np.allclose(off, shapely.distance(r.line, pts), atol=1e-6)


def test_locate_spans_several_pieces():
    assert len(zigzag().xy) > 3 * geo.Route.PART


def test_mile_of_on_a_vertex_is_that_vertex_mile():
    r = zigzag()
    lon, lat = geo.TO_LL(*r.xy[700])
    mile, off = r.mile_of(lon, lat)
    assert abs(mile - r.miles[700]) < 1e-6 and off < 1e-3


def test_a_route_that_doubles_back_is_located_at_the_nearer_leg():
    # out east 10 km, then back west 5 km, 2 km further north: a point 100 m south of the first leg is on it
    xy = np.array([[0, 0], [10_000, 0], [10_000, 2_000], [5_000, 2_000]], float) + [1.5e6, 2.0e6]
    miles = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]) / geo.MI
    r = geo.Route(xy, miles)
    along, off = r.locate([1.5e6 + 7_000], [2.0e6 - 100])
    assert abs(along[0] - 7_000) < 1e-6 and abs(off[0] - 100) < 1e-6


def old_substring_ll(r, a, b, step_m=60):
    seg = substring(r.line, float(r._d(a)), float(r._d(b))).simplify(step_m / 4)
    return [list(geo.TO_LL(x, y)) for x, y in seg.coords]


def test_substring_matches_shapely_forwards_backwards_and_at_the_ends():
    r = zigzag()
    for a, b in [(1.0, 3.0), (r.lo, r.hi), (3.0, 1.0), (2.0001, 2.0002), (r.hi - 0.01, r.hi)]:
        assert np.allclose(r.substring_ll(a, b), old_substring_ll(r, a, b), atol=1e-12), (a, b)


def test_a_zero_length_substring_is_one_point_as_shapely_gives():
    r = zigzag()
    assert np.allclose(r.substring_ll(2.0, 2.0), old_substring_ll(r, 2.0, 2.0), atol=1e-12)


def test_club_at_gives_the_first_listed_club_and_none_off_every_section():
    rules = A.TrailRules.__new__(A.TrailRules)
    rules.clubs = [(0.0, 10.0, 'AA', 'Club A'), (5.0, 20.0, 'BB', 'Club B'), (30.0, 40.0, 'CC', 'Club C')]  # invented
    got = rules.club_at([0.0, 4.9, 5.0, 10.0, 19.9, 20.0, 25.0, np.nan, 35.0])
    assert got == ['AA', 'AA', 'AA', 'BB', 'BB', None, None, None, 'CC']
    assert pd.isna(rules.club_at([np.nan])[0])
