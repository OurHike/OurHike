"""The "How it works" page says what the classifier does.

The page (how_it_works/page.html) names every outcome of classifier.classify_row in the order it tests them, and
quotes thresholds in plain numbers. These tests fail when the code moves under it: a new or reordered outcome, or a
threshold that no longer holds. Every comment, site and waypoint here is invented.
"""
import ast
import inspect
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import atc_export
import classifier
import how_it_works as H

PAGE = (Path(H.__file__).parent / 'page.html').read_text(encoding='utf-8')


def returned_strings(fn):
    """Every string literal a function returns, in source order (both arms of a conditional return)."""
    out = []
    for node in ast.walk(ast.parse(inspect.getsource(fn))):
        if isinstance(node, ast.Return) and node.value is not None:
            for c in ast.walk(node.value):
                if isinstance(c, ast.Constant) and isinstance(c.value, str):
                    out.append((c.lineno, c.col_offset, c.value))
    return [v for *_, v in sorted(out)]


def test_the_page_names_every_outcome_the_classifier_can_give_in_the_order_it_tests_them():
    assert returned_strings(classifier.classify_row) == [k for k, _ in H.OUTCOMES]


def test_the_page_has_a_rung_for_each_check_and_a_place_for_every_number_it_is_given():
    assert PAGE.count('<li class="rung') == 11  # the gate, nine checks, and what is left
    for cls in ('v-cite', 'v-near', 'v-win', 'v-poor', 'v-good'):
        assert f'class="{cls}"' in PAGE or f'{cls}"' in PAGE, cls
    assert set(H.numbers()) == {'cite', 'near', 'win', 'poor', 'good'}


@pytest.mark.parametrize('text, miles', [
    ('flat spot 0.2 mi north', 0.2),
    ('flat spot sobo 0.3 miles', -0.3),
    ('tent spot 0.6m past the sign', 0.6),           # "m" up to 3 reads as miles
    ('tent spot 300 m north', 300 / 1609.344),        # above 3, as metres
    ('tent spot 200 yards before the stream', -200 / 1760),
    ('a level pad just south of the quarry gate', -0.05),
])
def test_distance_and_direction_read_as_the_page_says(text, miles):
    got, _ = classifier.parse_offset(text)
    assert got == pytest.approx(miles)


def frame(rows):
    """An invented export, through the same mapping, checks and edition step the app runs."""
    raw = pd.DataFrame(rows)
    d = atc_export.apply_mapping(raw, atc_export.guess_mapping(list(raw.columns)))
    d, _ = atc_export.data_checks(d)
    return atc_export.normalize_miles(d)[0]


def comment(i, text, wid='XX Water 01', mile=100.0, category=None):
    return {'Comment Id': f'c{i}', 'Waypoint ID': wid, 'Trail Distance (miles)': mile, 'Date Written': '2026-06-01',
            'Text': text, 'Category': category, 'Hidden': 0, 'Score': 0}


SITES = pd.DataFrame({'name': ['Alpha Ridge Shelter'], 'kind': ['shelter'], 'mile': [100.4]})


def outcome(*rows, sites=SITES):
    return classifier.classify(frame(list(rows)), sites).classification.tolist()


def test_a_spot_more_than_two_miles_away_is_not_read_as_a_distance():
    got = classifier.classify(frame([comment(1, 'flat tent spot 2.5 mi north')]), SITES)
    assert np.isnan(got.offset_mi.iloc[0]) if got.offset_mi.iloc[0] is not None else True


def test_the_spot_is_judged_by_its_distance_from_the_nearest_official_site_at_one_tenth_of_a_mile():
    near = comment(1, 'flat tent spot 0.35 mi north, room for 2')                    # 100.35: 0.05 mi from the shelter
    far = comment(2, 'flat tent spot 0.15 mi north, room for 2', wid='XX Water 02')  # 100.15: 0.25 mi from it
    assert outcome(near, far) == ['within 0.1 mi of official site', 'CANDIDATE unsanctioned site']


def test_naming_an_official_site_counts_only_within_eight_miles():
    # two waypoints: comments on one waypoint share its newest mile (atc_export.normalize_miles)
    close = comment(1, 'great tent spot near alpha ridge, we camped', mile=95.0)                     # 5.4 mi off
    distant = comment(2, 'great tent spot near alpha ridge, we camped', wid='XX Water 02', mile=90.0)  # 10.4 mi
    got = outcome(close, distant)
    assert got[0] == 'directs to official site' and got[1] != 'directs to official site'


def test_tagged_stealth_camping_is_flagged_before_any_other_check():
    assert outcome(comment(1, 'no camping allowed here', category='Stealth Camping')) == ['tagged Stealth Camping']


def test_a_comment_that_only_carries_the_tag_needs_a_look_unless_it_is_on_a_shelter_or_campsite():
    elsewhere = comment(1, 'lovely views today', category='Camping')
    on_site = comment(2, 'lovely views today', wid='XX Shelter 01', mile=100.4, category='Camping')
    assert outcome(elsewhere, on_site) == ['tag only - review', 'tag only at official site']


def test_the_band_counts_add_up_and_carry_no_comment_text():
    # 'nowhere to tent' passes the gate (a camping word, 'tent') and is negative; 'no camping' alone would not
    rows = [comment(1, 'flat tent spot 0.15 mi north, room for 2'), comment(2, 'nice views'),
            comment(3, 'nowhere to tent here'), comment(4, 'lovely views today', category='Camping')]
    c = classifier.classify(frame(rows), SITES)
    f = H.funnel(c, 'invented.xlsx')
    assert f['total'] == 4 and f['camping'] == sum(n for *_, n in f['outcomes']) == 3
    assert f['flagged'] == 1 and f['look'] == 1
    assert 'flat tent spot' not in str(f)
