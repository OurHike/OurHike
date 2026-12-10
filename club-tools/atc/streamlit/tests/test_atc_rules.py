"""atc_rules: which ATC row wins at a mile, on a synthetic ten-mile trail.

The trail below runs through two states and three managers, so every precedence case in atc_rules' docstring has a
mile to land on. The rows are invented; their shapes (state-wide, manager, span) are the three the real ruleset uses.
"""
import numpy as np

import atc_rules as R

MILES = np.round(np.arange(0, 10, 0.1), 1)
STATE = ['GA' if m < 5 else 'NC' for m in MILES]
ADMIN = ['USFS - A' if m < 3 else 'NPS - B' if m < 7 else None for m in MILES]


def row(table, n, *rules, words='some words'):
    return {'table': table, 'row': n, 'area': f'{table} {n}', 'camping_sha256': R.camping_hash(words),
            'rules': list(rules)}


GA_DEFAULT = row('Georgia', 1, {'kind': 'state_default', 'state': 'GA', 'category': 'allowed_with_conditions'})
NPS = row('North Carolina', 1, {'kind': 'admin', 'admin': ['NPS - B'], 'category': 'prohibited'})
SPAN = row('Georgia', 2, {'kind': 'span', 'from_mile': 1.0, 'to_mile': 2.0, 'category': 'prohibited'})
UNKNOWN_SPAN = row('North Carolina', 2, {'kind': 'span', 'from_mile': 8.0, 'to_mile': 9.0, 'category': 'unknown'})


def at(placed, mile):
    return placed.category[int(round(mile * 10))]


def test_a_state_row_covers_only_what_no_other_row_does():
    p = R.place(MILES, ADMIN, STATE, [GA_DEFAULT, SPAN])
    assert at(p, 0.5) == 'allowed_with_conditions'
    assert at(p, 1.5) == 'prohibited'            # the span, not the state row
    assert p.rows[15] == ['Georgia#2']


def test_the_most_restrictive_row_wins_where_rows_overlap():
    loose = row('Georgia', 3, {'kind': 'admin', 'admin': ['USFS - A'], 'category': 'allowed_with_conditions'})
    p = R.place(MILES, ADMIN, STATE, [loose, SPAN])
    assert at(p, 1.5) == 'prohibited' and set(p.matched[15]) == {'Georgia#2', 'Georgia#3'}
    assert at(p, 2.5) == 'allowed_with_conditions'


def test_unknown_outranks_allowed_but_not_prohibited():
    allowed_nc = row('North Carolina', 3, {'kind': 'span', 'from_mile': 7.0, 'to_mile': 9.9,
                                            'category': 'allowed_with_conditions'})
    p = R.place(MILES, ADMIN, STATE, [allowed_nc, UNKNOWN_SPAN, NPS])
    assert at(p, 8.5) == 'unknown'               # unknown beats allowed: it might be a prohibition
    assert at(p, 7.5) == 'allowed_with_conditions'
    assert at(p, 5.5) == 'prohibited'


def test_a_statewide_prohibition_decides_a_mile_whose_only_rows_read_unknown():
    nc_none = row('North Carolina', 5, {'kind': 'state_default', 'state': 'NC', 'category': 'prohibited'})
    nc_allowed = row('North Carolina', 6, {'kind': 'span', 'from_mile': 6.0, 'to_mile': 7.0,
                                           'category': 'allowed_with_conditions'})
    p = R.place(MILES, ADMIN, STATE, [nc_none, UNKNOWN_SPAN, nc_allowed])
    assert at(p, 8.5) == 'prohibited' and p.rows[85] == ['North Carolina#5']
    assert set(p.matched[85]) == {'North Carolina#2', 'North Carolina#5'}
    assert at(p, 6.5) == 'allowed_with_conditions'   # a row that decides still beats the state's own row


def test_a_looser_state_row_leaves_an_unknown_mile_unknown():
    ga_unknown = row('Georgia', 4, {'kind': 'span', 'from_mile': 3.0, 'to_mile': 4.0, 'category': 'unknown'})
    p = R.place(MILES, ADMIN, STATE, [GA_DEFAULT, ga_unknown])
    assert at(p, 3.5) == 'unknown' and p.rows[35] == ['Georgia#4']


def test_a_mile_no_row_covers_is_unknown_with_no_rows_behind_it():
    p = R.place(MILES, ADMIN, STATE, [GA_DEFAULT])
    assert at(p, 9.0) == 'unknown' and p.rows[90] == []


def test_a_manager_row_can_be_limited_to_one_state():
    usfs_nc_only = row('North Carolina', 4, {'kind': 'admin', 'admin': ['USFS - A'], 'state': 'NC',
                                             'category': 'prohibited'})
    p = R.place(MILES, ADMIN, STATE, [GA_DEFAULT, usfs_nc_only])
    assert at(p, 1.0) == 'allowed_with_conditions'   # USFS - A lies in GA here, so the NC row never applies


def page_row(table, n, words='some words', area=None):
    """A row as parse_page reads it from ATC's page (only the fields place() looks at)."""
    return {'table': table, 'row': n, 'area': f'{table} {n}' if area is None else area,
            'camping_sha256': R.camping_hash(words)}


def test_a_row_atc_reworded_counts_as_unknown_until_placed_again():
    page = [page_row('North Carolina', 1, 'different words'), page_row('Georgia', 1), page_row('Georgia', 9, 'x')]
    p = R.place(MILES, ADMIN, STATE, [GA_DEFAULT, NPS], page_rows=page)
    assert p.changed == {'North Carolina#1'}
    assert at(p, 5.5) == 'unknown'
    assert [r['row'] for r in p.missing] == [9]   # a row ATC added that the ruleset does not place


def test_a_row_whose_area_atc_renamed_counts_as_unknown_even_with_the_same_camping_words():
    page = [page_row('North Carolina', 1, area='A different invented area'), page_row('Georgia', 1)]
    p = R.place(MILES, ADMIN, STATE, [GA_DEFAULT, NPS], page_rows=page)
    assert p.changed == {'North Carolina#1'} and at(p, 5.5) == 'unknown'


def test_an_area_differing_only_in_spacing_and_case_is_not_a_change():
    page = [page_row('North Carolina', 1, area='  north   CAROLINA 1 '), page_row('Georgia', 1)]
    assert R.place(MILES, ADMIN, STATE, [GA_DEFAULT, NPS], page_rows=page).changed == set()


def test_a_ruleset_row_with_no_recorded_hash_counts_as_changed_rather_than_crashing():
    no_hash = {k: v for k, v in NPS.items() if k != 'camping_sha256'}
    p = R.place(MILES, ADMIN, STATE, [GA_DEFAULT, no_hash], page_rows=[page_row('North Carolina', 1),
                                                                         page_row('Georgia', 1)])
    assert p.changed == {'North Carolina#1'}


def test_a_row_atc_inserts_at_the_top_of_a_table_turns_every_later_row_of_that_table_to_unknown():
    # rows are keyed by their position in the table (row_key), so each recorded Georgia key now reads the row above
    # the one it was placed from; the README's "ATC camping rules" row says so, and this holds it to that
    page = [page_row('Georgia', 1, 'new words', area='A new invented area'), page_row('Georgia', 2, area='Georgia 1'),
            page_row('Georgia', 3, area='Georgia 2'), page_row('North Carolina', 1)]
    p = R.place(MILES, ADMIN, STATE, [GA_DEFAULT, SPAN, NPS], page_rows=page)
    assert p.changed == {'Georgia#1', 'Georgia#2'}            # North Carolina's table is untouched
    assert [r['row'] for r in p.missing] == [3]
    assert (at(p, 0.5), at(p, 1.5), at(p, 5.5)) == ('unknown', 'unknown', 'prohibited')


def test_whitespace_and_case_do_not_count_as_a_change():
    assert R.camping_hash('No  camping\n above treeline.') != R.camping_hash('No camping below treeline.')
    assert R.camping_hash('No  camping   above Treeline.') == R.camping_hash('no camping above treeline.')


def test_sections_lists_every_separate_stretch_a_row_covers():
    keep = np.array([m < 1 or 3 <= m < 3.5 or m >= 9.8 for m in MILES])
    assert R.sections(MILES, keep) == [(0.0, 1.0), (3.0, 3.5), (9.8, 10.0)]


def test_the_page_parser_reads_each_table_under_its_heading():
    page = ('<p>Intro. Maine</p><table><tr><th>Area</th><th>Additional Landmarks/Waypoints</th><th>Campfires</th>'
            '<th>Camping</th><th>Club</th></tr><tr><td>Baxter</td><td>Abol</td><td>-</td>'
            '<td>Designated  sites only</td><td>MATC</td></tr></table><h3>Georgia</h3><table><tr><th>Area</th>'
            '<th>Camping</th></tr><tr><td>Georgia</td><td>Dispersed camping is allowed.</td></tr></table>')
    rows = R.parse_page(page)
    assert [(r['table'], r['row'], r['area']) for r in rows] == [('Maine', 1, 'Baxter'), ('Georgia', 1, 'Georgia')]
    assert rows[0]['camping'] == 'Designated sites only' and rows[0]['landmarks'] == 'Abol'


def test_an_elevation_rule_covers_only_the_points_at_or_above_its_height():
    elev = [3000 + 100 * (i % 10) for i in range(len(MILES))]   # a sawtooth: 3,500 ft and up on half the points
    me = ['ME'] * len(MILES)
    above = row('Maine', 1, {'kind': 'state_default', 'state': 'ME', 'category': 'allowed_with_conditions'},
                {'kind': 'elevation', 'state': 'ME', 'min_ft': 3500, 'category': 'prohibited'})
    p = R.place(MILES, ADMIN, me, [above], elevation_ft=elev)
    assert [p.category[i] for i in (4, 5, 9)] == ['allowed_with_conditions', 'prohibited', 'prohibited']
    assert R.place(MILES, ADMIN, me, [above]).category[5] == 'allowed_with_conditions'  # no elevation, no match


def test_elevation_at_interpolates_the_profile():
    prof = [{'distance_mi': 0.0, 'elevation_ft': 1000.0}, {'distance_mi': 1.0, 'elevation_ft': None},
            {'distance_mi': 2.0, 'elevation_ft': 3000.0}]
    assert list(R.elevation_at([0.0, 1.0, 2.0], prof)) == [1000.0, 2000.0, 3000.0]


class Renumbered:
    """A trail where every point now reads `shift` miles later (re-measured upstream), and where the anchor at
    longitude 99 is `far_m` metres off the line (relocated there). mile_of plays geo.Route.mile_of."""

    def __init__(self, shift, far_m=0):
        self.shift, self.far_m = shift, far_m

    def mile_of(self, lon, lat):
        return lon + self.shift, (self.far_m if lon == 99 else 3.0)


def test_a_span_follows_its_ground_when_the_miles_are_renumbered():
    span = row('Georgia', 2, {'kind': 'span', 'from_mile': 1.0, 'to_mile': 2.0, 'from_at': [1.0, 0], 'to_at': [2.0, 0],
                              'category': 'prohibited'})
    got, check = R.resolve([span], Renumbered(shift=0.7))
    r = got[0]['rules'][0]
    assert (r['from_mile'], r['to_mile'], check) == (1.7, 2.7, [])
    assert span['rules'][0]['from_mile'] == 1.0   # the stored file is not changed


def test_an_anchor_the_trail_moved_away_from_is_flagged_for_a_person():
    span = row('Georgia', 2, {'kind': 'span', 'from_mile': 1.0, 'to_mile': 99.0, 'from_at': [1.0, 0],
                              'to_at': [99, 0], 'category': 'prohibited'})
    _, check = R.resolve([span], Renumbered(shift=0, far_m=1200))
    assert [(c['key'], c['end'], c['moved_m']) for c in check] == [('Georgia#2', 'end', 1200)]


def test_rules_with_no_anchor_are_left_as_they_are():
    got, check = R.resolve([GA_DEFAULT, NPS], Renumbered(shift=5))
    assert got == [GA_DEFAULT, NPS] and check == []
