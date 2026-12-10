"""app.py driven through Streamlit's AppTest, on an invented world.

The trail, its shelters and campsites, its clubs and the export are all made up here: a straight 20-mile trail at
OurHike miles 1300-1320, three shelters, one campsite, two clubs and 24 comments whose text is written for the test.
data_cache is stubbed so nothing is downloaded, and app_support's label and mapping files point into the test's own
temporary folder, so the reviewer's state/ folder is never read or written.

Skipped where Streamlit is not installed: CI installs requirements-dev.txt, which leaves Streamlit out.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip('streamlit')
from streamlit.testing.v1 import AppTest  # noqa: E402

import app_support as A  # noqa: E402
import atc_rules  # noqa: E402
import data_cache  # noqa: E402
import geo  # noqa: E402

APP = str(Path(__file__).resolve().parent.parent / 'app.py')
MILE0 = 1300.0  # the invented trail's first OurHike mile; MILE_CITE reads cited miles from 1200.0 to 1699.9


def write_trail(folder):
    """An invented OurHike download: one centerline chain running north, three shelters, a campsite, two clubs."""
    folder.mkdir()
    lat = np.linspace(40.0, 40.29, 59)
    lon = np.full_like(lat, -75.0)
    x, y = geo.TO_M(lon, lat)
    miles = MILE0 + np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))]) / geo.MI
    fid = 'centerline:chain:1'
    (folder / 'trails.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': [{
        'type': 'Feature', 'properties': {'id': fid, 'source': 'centerline'},
        'geometry': {'type': 'LineString', 'coordinates': np.column_stack([lon, lat]).tolist()}}]}))
    (folder / 'trail_miles.json').write_text(json.dumps({'miles': {fid: miles.tolist()}}))

    def pois(rows):
        return json.dumps({'type': 'FeatureCollection', 'features': [{
            'type': 'Feature', 'properties': {'name': n, 'mile': m, 'lon': -75.0,
                                              'lat': float(np.interp(m, miles, lat))},
            'geometry': {'type': 'Point', 'coordinates': [-75.0, float(np.interp(m, miles, lat))]}} for n, m in rows]})
    (folder / 'poi_shelter.geojson').write_text(pois([('Alpha Shelter', 1302.0), ('Bravo Shelter', 1308.0),
                                                      ('Charlie Shelter', 1314.0)]))
    (folder / 'poi_campsite.geojson').write_text(pois([('Delta Campsite', 1311.0)]))
    (folder / 'club_sections.json').write_text(json.dumps({'clubs': [
        {'acronym': 'AAA', 'name': 'Alpha Trail Club', 'stretches': [{'start_mile': 1300.0, 'end_mile': 1310.0}]},
        {'acronym': 'BBB', 'name': 'Bravo Trail Club', 'stretches': [{'start_mile': 1310.0, 'end_mile': 1320.0}]}]}))
    (folder / 'saved.json').write_text('{}')


# (comment ID, text, waypoint, FarOut mile, date, category, hidden). Four groups: tagged Stealth Camping (Flagged), a
# tent spot with a distance (Flagged), Camping-tagged with no camping words away from a site (Needs a look), and
# comments about water (Not flagged).
WAYPOINTS = [('XX Shelter 01', 1302.0), ('XX Stream 02', 1304.0), ('XX Shelter 03', 1308.0), ('XX Road 04', 1310.0),
             ('XX Campsite 05', 1311.0), ('XX Shelter 06', 1314.0), ('XX Spring 07', 1317.0)]


def export_frame():
    rows = []
    n = 0
    for wp, mile in WAYPOINTS:
        for kind in ('tagged', 'spot', 'look', 'water'):
            n += 1
            text, cat = {
                'tagged': ('Quiet night here, nobody around.', 'Stealth Camping'),
                'spot': ("Flat tent spot 0.3 north of here, room for two tents. It's \"great\".", 'Camping'),
                'look': ('Nice evening, saw an owl.', 'Camping'),
                'water': ('Water flowing well today.', 'Water'),
            }[kind]
            rows.append((f'c{n:03d}', text, wp, mile, f'2026-0{1 + n % 9}-1{n % 10}', cat, 0))
    # one comment that cites a trail mile instead of a distance: classify() needs at least one before it runs
    # (the crash it otherwise hits is a separate finding, quality-app-1)
    rows.append(('c900', 'Good tent site at mile 1305.5, flat and quiet.', 'XX Stream 02', 1304.0, '2026-05-05',
                 'Camping', 0))
    return pd.DataFrame(rows, columns=['Comment Id', 'Text', 'Waypoint ID', 'Trail Distance (miles)', 'Date Written',
                                       'Category', 'Hidden'])


def as_csv(frame):
    return frame.to_csv(index=False).encode()


MAPPING = {'text': ('Text', 'Exact'), 'comment_id': ('Comment Id', 'Exact'), 'waypoint': ('Waypoint ID', 'Exact'),
           'mile': ('Trail Distance (miles)', 'Exact'), 'date': ('Date Written', 'Exact'),
           'category': ('Category', 'Exact'), 'hidden': ('Hidden', 'Exact'), 'score': (None, 'Missing')}


# an invented ruleset: no camping on the first manager's land, camping with conditions on a span of the second's
RULES = [{'table': 'Invented', 'row': 1, 'area': 'Alpha Forest', 'camping_sha256': '',
          'rules': [{'kind': 'admin', 'admin': ['ALPHA FOREST'], 'category': 'prohibited'}]},
         {'table': 'Invented', 'row': 2, 'area': 'Bravo Park', 'camping_sha256': '',
          'rules': [{'kind': 'span', 'from_mile': 1312.0, 'to_mile': 1316.0, 'category': 'allowed_with_conditions'}]}]


def write_lands(folder):
    """An invented land-manager download: a manager and a state at every tenth of a mile, and the state's outline."""
    folder.mkdir()
    grid = [{'mile': round(m, 1), 'admin': 'ALPHA FOREST' if m < 1310 else 'BRAVO PARK', 'state': 'XX'}
            for m in np.arange(MILE0, MILE0 + 20.05, 0.1)]
    (folder / 'per_mile.json').write_text(json.dumps(grid))
    ring = [[-75.2, 39.9], [-74.8, 39.9], [-74.8, 40.4], [-75.2, 40.4], [-75.2, 39.9]]
    (folder / 'states.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': [{
        'type': 'Feature', 'properties': {'STUSAB': 'XX'}, 'geometry': {'type': 'Polygon', 'coordinates': [ring]}}]}))


@pytest.fixture
def world(tmp_path, monkeypatch):
    """The invented OurHike download in place of data_cache's, and app_support's state/ files in tmp_path."""
    trail = tmp_path / 'ourhike'
    write_trail(trail)
    have = {'ourhike': data_cache.Status('OurHike trail data', 'ok', 'Up to date', path=trail)}
    monkeypatch.setattr(data_cache, 'start', lambda keys=None: None)
    monkeypatch.setattr(data_cache, 'finished', lambda keys=None: True)
    monkeypatch.setattr(data_cache, 'current',
                        lambda key: have.get(key) or data_cache.Status(key, 'bad', 'Not loaded'))
    state = tmp_path / 'state'
    monkeypatch.setattr(A, 'STATE_DIR', str(state))
    monkeypatch.setattr(A, 'LABELS_PATH', str(state / 'labels.csv'))
    monkeypatch.setattr(A, 'MAPPING_PATH', str(state / 'mapping.json'))
    monkeypatch.setattr(A, 'METRICS_PATH', str(state / 'last_metrics.json'))
    return tmp_path


@pytest.fixture
def ruled(world, monkeypatch):
    """The invented world with ATC's land managers and camping rules loaded too, so step 3 can draw its map."""
    write_lands(world / 'atlands')
    ruleset = world / 'ruleset.json'
    ruleset.write_text(json.dumps({'rows': RULES}))
    monkeypatch.setattr(atc_rules, 'RULESET', ruleset)
    monkeypatch.setattr(atc_rules, 'load_ruleset', lambda path=None: json.loads(json.dumps(RULES)))
    lands = data_cache.Status('ATC land managers', 'ok', 'Up to date', path=world / 'atlands')
    current = data_cache.current
    monkeypatch.setattr(data_cache, 'current', lambda key: lands if key == 'atlands' else current(key))
    return world


def app(step, file=None, mapping=MAPPING, **state):
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state['step'] = step
    if file is not None:
        at.session_state['file'] = file
    if mapping is not None and file is not None:
        at.session_state['mapping'] = mapping
    for k, v in state.items():
        at.session_state[k] = v
    return at


FILE = (as_csv(export_frame()), 'invented.csv')


@pytest.mark.parametrize('step', [1, 2, 3, 4, 5])
def test_every_step_renders_on_the_invented_world(ruled, step):
    at = app(step, FILE).run()
    assert not at.exception, at.exception
    assert at.header, 'no step heading drawn'


def test_the_map_view_renders(ruled):
    at = app(3, FILE, view='Map').run()
    assert not at.exception, at.exception
    assert at.get('deck_gl_json_chart')


def test_step3_with_no_date_column_draws_no_date_filter(world):
    """quality-app-2: with Comment date mapped to (none), every date is missing; the date filter used to be drawn
    with a missing range and raise inside st.date_input."""
    at = app(3, FILE, mapping=MAPPING | {'date': (None, 'Missing')}).run()
    assert not at.exception, at.exception
    assert not at.date_input
    assert at.metric[0].value == '15'


def saved_mapping(world, **fields):
    """Writes a mapping.json as Remember this mapping would, from MAPPING with `fields` replaced."""
    (world / 'state').mkdir(exist_ok=True)
    (world / 'state' / 'mapping.json').write_text(json.dumps({f: c for f, (c, _) in MAPPING.items()} | fields))


def test_a_field_saved_as_none_does_not_override_an_exact_header(world):
    """quality-app-3: a mapping saved with Trail mile as (none) used to open the next file's Trail mile on (none),
    though the file has the exact header 'Trail Distance (miles)'."""
    saved_mapping(world, mile=None)
    at = app(1, FILE, mapping=None).run()
    assert not at.exception, at.exception
    assert at.selectbox(key='map_mile_invented.csv').value == 'Trail Distance (miles)'
    assert at.selectbox(key='map_date_invented.csv').value == 'Date Written'
    assert at.selectbox(key='map_score_invented.csv').value == '(none)'  # no Score column: the saved (none) stands


def test_a_saved_column_still_wins_over_an_exact_header(world):
    """A saved choice that names a column of the file is kept, even where another column's header matches exactly."""
    frame = export_frame().assign(**{'Trail Mile': 1.0})
    saved_mapping(world, mile='Trail Mile')
    at = app(1, (as_csv(frame), 'invented.csv'), mapping=None).run()
    assert at.selectbox(key='map_mile_invented.csv').value == 'Trail Mile'


def run_button(at):
    return [b for b in at.button if b.label == 'Run data checks']


def test_a_file_that_is_not_a_spreadsheet_is_reported_not_raised(world):
    """quality-app-10: a corrupt .xlsx raised openpyxl's error as a traceback on step 1."""
    at = app(1, (b'this is not a zip file', 'broken.xlsx'), mapping=None).run()
    assert not at.exception, at.exception
    assert any('Could not read broken.xlsx' in e.value for e in at.error)
    assert not run_button(at)


def test_a_header_only_file_is_stopped_on_step_1(world):
    """quality-app-10: a file with column headers and no rows passed step 1 and then raised on step 2."""
    at = app(1, (as_csv(export_frame().iloc[:0]), 'empty.csv'), mapping=None).run()
    assert not at.exception, at.exception
    assert any('no rows' in e.value for e in at.error)
    assert not run_button(at)


def test_a_windows_encoded_csv_does_not_raise(world):
    """quality-app-10: a CSV that Excel on Windows saved (cp1252, here with a curly apostrophe) raised
    UnicodeDecodeError on step 1. Either it loads or step 1 says it could not be read; it never raises."""
    data = export_frame().assign(Text='It’s quiet here.').to_csv(index=False).encode('cp1252')
    at = app(1, (data, 'windows.csv'), mapping=None).run()
    assert not at.exception, at.exception
