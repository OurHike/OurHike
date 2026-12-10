"""classifier.classify on small exports. Every comment, waypoint, site and mile here is invented."""
import numpy as np
import pandas as pd

import atc_export
import classifier

SITES = pd.DataFrame({'name': ['Alpha Shelter', 'Bravo Campsite', 'Charlie Shelter'], 'mile': [510.0, 530.0, 1310.0]})


def export(rows):
    """(text, waypoint, mile, category) rows -> the frame atc_export makes: mapped, checked, miles normalized."""
    raw = pd.DataFrame(rows, columns=['Text', 'Waypoint ID', 'Trail Distance (miles)', 'Category'])
    raw['Comment Id'] = [f'c{i}' for i in range(len(raw))]
    raw['Date Written'] = '2026-06-01'
    d = atc_export.apply_mapping(raw, atc_export.guess_mapping(raw.columns))
    d, _ = atc_export.data_checks(d)
    d, _ = atc_export.normalize_miles(d)
    return d


def test_an_export_where_no_comment_cites_a_mile_is_classified_row_for_row():
    # Before the fix, offset_text was built as 'mile ' + an empty float Series, which raises in numpy.
    d = export([('Great flat tent spot just past the stream', 'XX Water 01', 520.0, 'Camping'),
                ('Nice shelter, the spring was running', 'XX Shelter 02', 510.0, 'Camping'),
                ('Steep climb, no views', 'XX Trail 03', 525.0, None)])
    out = classifier.classify(d, SITES)
    assert len(out) == len(d)
    assert out.classification.notna().all()
    assert out.offset_text.str.startswith('mile ').sum() == 0


def test_an_export_with_no_mile_at_all_is_classified_row_for_row():
    d = export([('Flat tent spot by the brook', 'XX Water 01', np.nan, 'Camping'),
                ('Room for 2 tents behind the shelter', 'XX Shelter 02', np.nan, 'Camping')])
    out = classifier.classify(d, SITES)
    assert len(out) == len(d)
    assert out.classification.notna().all()


def test_a_comment_that_cites_a_trail_mile_is_placed_there():
    d = export([('Flat tent spot at 1313.4, room for 2', 'XX Water 01', 1311.0, 'Camping'),
                ('Steep climb, no views', 'XX Trail 03', 1312.0, None)])
    out = classifier.classify(d, SITES).set_index('comment_id')
    assert out.loc['c0', 'offset_text'] == 'mile 1313.4'
    assert out.loc['c0', 'est_mile'] == 1313.4


def test_rules_names_official_matches_a_named_site_within_8_mi_or_anywhere_without_a_mile():
    # Pins names_official across the change that compiles its patterns once in Rules.__init__.
    rules = classifier.Rules(SITES)
    assert rules.names_official('we tented at bravo campsite', 525.0)
    assert rules.names_official("stayed at bravo's tent sites", 536.0)
    assert not rules.names_official('we tented at bravo campsite', 545.0)  # 15 mi from Bravo Campsite
    assert rules.names_official('we tented at bravo campsite', np.nan)
    assert not rules.names_official('we tented at a flat spot', 530.0)


def test_a_cited_mile_outside_the_old_1200_to_1699_band_is_placed():
    # MILE_CITE read only 1200.0-1699.9; an export from anywhere else on the trail had every cite ignored.
    d = export([('Flat tent spot at 512.6, room for 2', 'XX Water 01', 511.0, 'Camping'),
                ('Good tent site near mile 2003.6', 'XX Water 02', 2001.0, 'Camping')])
    out = classifier.classify(d, SITES).set_index('comment_id')
    assert out.loc['c0', 'offset_text'] == 'mile 512.6'
    assert out.loc['c1', 'offset_text'] == 'mile 2003.6'


def test_the_first_figure_inside_the_window_is_the_cite_not_the_first_in_the_text():
    # 1340.2 is 29.7 mi from the waypoint (a town, say); 1313.2 is the tentsite. The old rule read only the first figure.
    d = export([('Town at 1340.2 for resupply; flat tent spot at 1313.2', 'XX Water 01', 1310.5, 'Camping')])
    out = classifier.classify(d, SITES).set_index('comment_id')
    assert out.loc['c0', 'offset_text'] == 'mile 1313.2'
    assert np.isclose(out.loc['c0', 'est_mile'], 1313.2)


def test_a_figure_under_100_is_never_read_as_a_mile():
    d = export([('Flat tent spot, carry 2.5 liters from the spring', 'XX Water 01', 3.0, 'Camping')])
    out = classifier.classify(d, SITES)
    assert out.offset_text.iloc[0] == ''


def test_a_comment_naming_an_official_site_is_read_as_a_reference_to_it():
    # Pins text_features' site-name pass (Rules.NAMEREF) across the change that makes it one subn, not a search and a
    # sub, and pins that `why` repeats the classification for a class _why does not word.
    d = export([('Stayed at Bravo Campsite last night, the privy is clean', 'XX Water 01', 529.0, 'Camping'),
                ('Flat tent spot by the brook, room for 2', 'XX Water 02', 520.0, 'Camping')])
    out = classifier.classify(d, SITES).set_index('comment_id')
    assert out.loc['c0', 'classification'] == 'refers to official/legal site by name'
    assert out.loc['c0', 'why'] == 'refers to official/legal site by name'
    assert out.loc['c1', 'classification'] == 'CANDIDATE unsanctioned site'


def test_the_tag_rule_off_reads_a_stealth_tagged_comment_by_its_words_alone():
    # Pins classify's loop across the change that walks only the camping-related rows: the tag rule on and off, the
    # rows outside the loop, and `why` for each class _why words.
    d = export([('Great views from the ledge', 'XX Water 01', 520.0, 'Stealth Camping'),
                ('Flat tent spot by the brook, room for 2', 'XX Water 02', 520.0, 'Stealth Camping'),
                ('Steep climb, no views', 'XX Trail 03', 525.0, None)])
    on = classifier.classify(d, SITES)
    off = classifier.classify(d, SITES, stealth_tag_rule=False)
    assert list(on.classification) == ['tagged Stealth Camping', 'tagged Stealth Camping', 'not camping-related']
    assert list(on.why) == ['Tagged "Stealth Camping"', 'Tagged "Stealth Camping"', 'not camping-related']
    assert list(off.classification) == ['tag only - review', 'CANDIDATE unsanctioned site', 'not camping-related']
    assert list(off.why) == ['Tagged Camping, no clear spot', 'Spot at waypoint', 'not camping-related']
    assert list(off.group) == ['Needs a look', 'Flagged', 'Not flagged']


def test_an_export_with_no_camping_comment_is_classified_row_for_row():
    out = classifier.classify(export([('Steep climb, no views', 'XX Trail 03', 525.0, None)]), SITES)
    assert list(out.classification) == ['not camping-related'] and list(out.why) == ['not camping-related']


def test_a_cite_lines_up_with_its_row_when_the_frame_index_repeats():
    d = export([('Steep climb, no views', 'XX Trail 03', 1312.0, None),
                ('Flat tent spot at 1313.4, room for 2', 'XX Water 01', 1311.0, 'Camping')])
    d.index = [7, 7]
    out = classifier.classify(d, SITES)
    assert list(out.offset_text) == ['', 'mile 1313.4']
