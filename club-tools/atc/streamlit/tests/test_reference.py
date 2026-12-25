"""app_support's run-time reference: OurHike's sites, the export's own site waypoints, and the mile scale fitted
between them. Every site, waypoint and mile here is invented."""
import json

import numpy as np
import pandas as pd
import pytest

import app_support as A


def oh_sites(rows):
    return pd.DataFrame(rows, columns=['name', 'kind', 'lon', 'lat', 'raw_mile']).sort_values('raw_mile').reset_index(drop=True)


def ex_sites(rows):
    return pd.DataFrame(rows, columns=['waypoint', 'kind', 'mile']).sort_values('mile').reset_index(drop=True)


OH = oh_sites([('Alpha Shelter', 'shelter', 0, 0, 10.0), ('Bravo Shelter', 'shelter', 0, 0, 20.0),
               ('Charlie Shelter', 'shelter', 0, 0, 30.0), ('Delta Shelter', 'shelter', 0, 0, 40.0),
               ('Echo Campsite', 'campsite', 0, 0, 25.0)])


def test_a_steady_offset_is_fitted_from_the_export_s_own_shelters():
    ex = ex_sites([('XX Shelter 01', 'shelter', 10.2), ('XX Shelter 02', 'shelter', 20.2),
                   ('XX Shelter 03', 'shelter', 30.2), ('XX Shelter 04', 'shelter', 40.2)])
    scale, anchors = A.fit_mile_scale(ex, OH)
    assert len(anchors) == 4
    assert np.allclose(scale.to_farout([15.0, 35.0]), [15.2, 35.2])
    assert np.allclose(scale.to_raw([15.2]), [15.0])


def test_a_campsite_waypoint_never_pairs_with_a_shelter():
    ex = ex_sites([('XX Campsite 01', 'campsite', 20.1), ('XX Shelter 01', 'shelter', 10.0),
                   ('XX Shelter 02', 'shelter', 30.0)])
    _, anchors = A.fit_mile_scale(ex, OH)
    assert set(anchors.waypoint) == {'XX Shelter 01', 'XX Shelter 02'}  # Bravo Shelter (20.0) is not a campsite


def test_a_pairing_that_strays_far_from_its_neighbours_is_dropped():
    ex = ex_sites([('XX Shelter 01', 'shelter', 10.0), ('XX Shelter 02', 'shelter', 20.0),
                   ('XX Shelter 03', 'shelter', 30.9), ('XX Shelter 04', 'shelter', 40.0)])
    _, anchors = A.fit_mile_scale(ex, OH)
    assert 'XX Shelter 03' not in set(anchors.waypoint)  # 0.9 mi off where its neighbours agree on 0
    assert len(anchors) == 3


def test_each_ourhike_site_anchors_at_most_one_waypoint():
    ex = ex_sites([('XX Shelter 01', 'shelter', 19.9), ('XX Shelter 02', 'shelter', 20.1),
                   ('XX Shelter 03', 'shelter', 10.0), ('XX Shelter 04', 'shelter', 40.0)])
    _, anchors = A.fit_mile_scale(ex, OH)
    assert anchors.raw_mile.is_unique


def test_with_fewer_than_two_anchors_farout_miles_are_read_as_ourhike_miles():
    scale, anchors = A.fit_mile_scale(ex_sites([('XX Shelter 01', 'shelter', 10.0)]), OH)
    assert len(anchors) < 2
    assert np.allclose(scale.to_farout([123.4, 1500.0]), [123.4, 1500.0])


def test_an_export_with_no_site_waypoints_gets_the_identity_scale():
    scale, anchors = A.fit_mile_scale(ex_sites([]), OH)
    assert anchors.empty and np.allclose(scale.to_raw([42.0]), [42.0])


def test_export_sites_takes_each_waypoint_s_most_common_mile_and_skips_temporary_ids():
    d = pd.DataFrame({'waypoint': ['XX Shelter 01'] * 3 + ['XX Campsite 02', 'XX Water 03', 'XX Detour 2026-1'],
                      'wtype': ['Shelter'] * 3 + ['Campsite', 'Water', 'Shelter'],
                      'mile': [5.0, 5.0, 5.1, 7.0, 8.0, 9.0], 'temporary_wp': [False] * 5 + [True]})
    got = A.export_sites(d)
    assert got.to_dict('records') == [{'waypoint': 'XX Shelter 01', 'kind': 'shelter', 'mile': 5.0},
                                      {'waypoint': 'XX Campsite 02', 'kind': 'campsite', 'mile': 7.0}]


def test_ourhike_sites_reads_both_files_and_skips_a_site_with_no_mile(tmp_path):
    def fc(rows):
        return {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'geometry': None, 'properties': r}
                                                          for r in rows]}
    (tmp_path / 'poi_shelter.geojson').write_text(json.dumps(fc([{'name': 'Alpha Shelter', 'lon': -1, 'lat': 1, 'mile': 3.0},
                                                                  {'name': 'No Mile Shelter', 'lon': -1, 'lat': 1, 'mile': None}])))
    (tmp_path / 'poi_campsite.geojson').write_text(json.dumps(fc([{'name': 'Bravo Campsite', 'lon': -2, 'lat': 2, 'mile': 1.0}])))
    got = A.ourhike_sites(str(tmp_path))
    assert got[['name', 'kind', 'raw_mile']].to_dict('records') == [
        {'name': 'Bravo Campsite', 'kind': 'campsite', 'raw_mile': 1.0}, {'name': 'Alpha Shelter', 'kind': 'shelter', 'raw_mile': 3.0}]


class FakeRoute:
    def points(self, miles):
        m = np.asarray(miles, float)
        return m / 100, m / 50


def test_until_the_land_managers_load_a_placed_comment_reads_rule_not_confirmed():
    ref = A.Reference(OH, A.fit_mile_scale(ex_sites([]), OH)[0], FakeRoute(), pd.DataFrame())
    c = pd.DataFrame({'est_mile': [12.0, np.nan], 'camping_related': [True, True]})
    out = A.enrich(c, ref)
    assert out.camping_rule.tolist() == ['Rule not confirmed', 'No trail mile']
    assert out.club.isna().all() and out.land_manager.isna().all()
    assert out.lon.iloc[0] == pytest.approx(0.12) and np.isnan(out.lon.iloc[1])


def test_the_official_sites_carry_their_farout_mile_through_the_scale():
    ex = ex_sites([('XX Shelter 01', 'shelter', 10.5), ('XX Shelter 02', 'shelter', 40.5)])
    scale, anchors = A.fit_mile_scale(ex, OH)
    ref = A.Reference(OH, scale, FakeRoute(), anchors)
    assert ref.sites.set_index('name').mile['Charlie Shelter'] == pytest.approx(30.5)


def test_the_classifier_reads_only_the_sites_near_the_export_s_own_miles():
    ref = A.Reference(OH, A.fit_mile_scale(ex_sites([]), OH)[0], FakeRoute(), pd.DataFrame())
    near = ref.sites_near(pd.DataFrame({'mile': [24.0, 26.0, np.nan]}))
    assert set(near.name) == {'Bravo Shelter', 'Charlie Shelter', 'Echo Campsite'}  # 14-36: Alpha (10) and Delta (40) are out
    assert len(ref.sites_near(pd.DataFrame({'mile': [np.nan]}))) == len(OH)  # no mile at all: every site
