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
    d = export([('Flat tent spot at 1312.4, room for 2', 'XX Water 01', 1311.0, 'Camping'),
                ('Steep climb, no views', 'XX Trail 03', 1312.0, None)])
    out = classifier.classify(d, SITES).set_index('comment_id')
    assert out.loc['c0', 'offset_text'] == 'mile 1312.4'
    assert out.loc['c0', 'est_mile'] == 1312.4
