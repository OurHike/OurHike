"""csi.near and csi.both_ways: which CSI sites a comment's trail mile is near, on invented sites.

The sites are made up (names and scores); only their shapes match the real layer's fields after csi.place.
"""
import numpy as np
import pandas as pd

import csi

SITES = pd.DataFrame({'trail_mile': [10.00, 10.05, 10.30, 20.0],
                      'name': ['A', 'B', 'C', 'D'], 'kind': ['user-created', 'club/agency', 'user-created', 'shelter'],
                      'score': [22.0, 9.0, 16.0, 30.0]})


def test_a_comment_with_no_site_in_the_window_says_how_far_the_nearest_is():
    r = csi.near([10.6], SITES).iloc[0]
    assert (r.csi_n, r.csi_band) == (0, 'none') and round(r.csi_far_mi, 2) == 0.3


def test_one_site_in_the_window_is_named_with_its_distance():
    r = csi.near([10.28], SITES).iloc[0]
    assert (r.csi_n, r.csi_name, r.csi_band) == (1, 'C', 'middle') and round(r.csi_dist_mi, 2) == 0.02


def test_a_cluster_is_judged_by_its_worst_site_and_named_by_its_nearest():
    r = csi.near([10.01], SITES).iloc[0]
    assert (r.csi_n, r.csi_name, r.csi_low, r.csi_band) == (2, 'A', 9.0, 'poor')


def test_an_unknown_mile_gets_no_site():
    r = csi.near([np.nan], SITES).iloc[0]
    assert (r.csi_n, r.csi_band) == (0, 'none') and np.isnan(r.csi_far_mi)


def test_the_other_direction_of_travel_is_searched_too():
    # placed at 10.6 reading "past" as northbound; read southbound the spot is at 10.32, next to C
    r = csi.near([10.6], SITES, other_miles=[10.32]).iloc[0]
    assert (r.csi_n, r.csi_name, bool(r.csi_both_ways)) == (1, 'C', True)


def test_bands_are_the_index_thirds():
    assert [csi.band(s) for s in (3, 14, 15, 18, 19, 30, None)] == ['poor', 'poor', 'middle', 'middle', 'good', 'good',
                                                                       'none']


def test_only_travel_relative_words_are_read_both_ways():
    assert csi.both_ways('0.1 past the stream') and csi.both_ways('just after the')
    assert not csi.both_ways('.1 nobo') and not csi.both_ways('just south of') and not csi.both_ways('')
    assert not csi.both_ways(None) and not csi.both_ways(float('nan'))


class Shift:
    """A mile scale where FarOut 2026 = OurHike + 1 everywhere (geo.MileScale's two methods)."""

    def to_farout(self, m):
        return np.asarray(m, float) + 1

    def to_raw(self, f):
        return np.asarray(f, float) - 1


def test_edition_shift_is_measured_from_waypoints_in_both_editions():
    c = pd.DataFrame({'waypoint': ['a', 'a', 'b', 'b', 'c'], 'mile_raw': [100.0, 100.4, 200.0, 200.4, 300.0],
                      'mile_edition': [2025, 2026, 2025, 2026, 2026]})
    older, shift = csi.edition_shift(c)
    assert list(older) == [100.0, 200.0] and [round(x, 2) for x in shift] == [0.4, 0.4]
    assert csi.edition_shift(c[c.mile_edition.eq(2026)]) is None   # nothing to measure from


def test_a_site_named_with_a_farout_mile_is_placed_at_it_and_the_table_stays_sorted():
    sites = pd.DataFrame({'trail_mile': [1010.0, 1010.3, 1011.0], 'name': ['NoBo 1010.8 tent sites', 'B', 'C'],
                          'kind': ['user-created'] * 3, 'score': [9.0, 20.0, 15.0]})
    s = csi.place_by_name_mile(sites, Shift(), (np.array([0.0, 3000.0]), np.array([0.2, 0.2])))
    # 1010.8 (2025) + 0.2 = 1011.0 on the 2026 scale = 1010.0 OurHike + 1 ... so 1010.0 stays; move it instead:
    a = s[s.name.str.startswith('NoBo')].iloc[0]
    assert (round(a.trail_mile, 2), a.placed_by) == (1010.0, 'name mile')
    moved = csi.place_by_name_mile(sites.assign(name=['NoBo 1011.4 tent sites', 'B', 'C']), Shift(),
                                   (np.array([0.0, 3000.0]), np.array([0.2, 0.2])))
    # 1011.4 + 0.2 = 1011.6 (2026) = 1010.6 OurHike: it moves past B, and the table is re-sorted
    assert list(moved.name) == ['B', 'NoBo 1011.4 tent sites', 'C']
    assert list(moved.trail_mile) == sorted(moved.trail_mile)


def test_a_name_mile_far_from_where_the_site_is_drawn_is_a_typo():
    sites = pd.DataFrame({'trail_mile': [10.0], 'name': ['NoBo 2150.0 tent sites'], 'kind': ['user-created'],
                          'score': [9.0]})
    s = csi.place_by_name_mile(sites, Shift(), (np.array([0.0]), np.array([0.0])))
    assert (s.trail_mile.iloc[0], s.placed_by.iloc[0]) == (10.0, 'map position')


def test_the_no_match_wording_says_user_created():
    assert csi.BAND_LABEL['none'] == 'No user-created site within 0.1 mi'
