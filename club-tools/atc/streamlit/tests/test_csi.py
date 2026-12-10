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
