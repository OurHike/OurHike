"""app.py driven through Streamlit's AppTest, on an invented world.

The trail, its shelters and campsites, its clubs and the export are all made up here: a straight 20-mile trail at
OurHike miles 1300-1320, three shelters, one campsite, two clubs and 29 comments whose text is written for the test.
data_cache is stubbed so nothing is downloaded, and app_support's label and mapping files point into the test's own
temporary folder, so the reviewer's state/ folder is never read or written.

Skipped where Streamlit is not installed. CI installs requirements-dev.txt, which pins Streamlit for this file.
"""
import datetime as dt
import io
import json
import urllib.parse
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip('streamlit')
from streamlit.testing.v1 import AppTest  # noqa: E402

import app_support as A  # noqa: E402
import atc_export  # noqa: E402
import atc_rules  # noqa: E402
import classifier  # noqa: E402
import data_cache  # noqa: E402
import geo  # noqa: E402
import look  # noqa: E402

APP = str(Path(__file__).resolve().parent.parent / 'app.py')
MILE0 = 1300.0  # the invented trail's first OurHike mile; MILE_CITE reads cited miles from 1200.0 to 1699.9


def write_trail(folder):
    """An invented OurHike download: one centerline chain running north, three shelters, a campsite, and three clubs,
    the third maintaining miles past the drawn trail's end (as most of the real trail lies past any one export)."""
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
        {'acronym': 'BBB', 'name': 'Bravo Trail Club', 'stretches': [{'start_mile': 1310.0, 'end_mile': 1320.0}]},
        {'acronym': 'CCC', 'name': 'Charlie Trail Club', 'stretches': [{'start_mile': 1330.0, 'end_mile': 1340.0}]}]}))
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
    # (classifier.classify raises on an export where none does; that fix belongs to classifier.py)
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
    return tmp_path


def load_rules(world, monkeypatch):
    """ATC's land managers and camping rules arrive in the invented world (also partway through a test)."""
    write_lands(world / 'atlands')
    ruleset = world / 'ruleset.json'
    ruleset.write_text(json.dumps({'rows': RULES}))
    monkeypatch.setattr(atc_rules, 'RULESET', ruleset)
    monkeypatch.setattr(atc_rules, 'load_ruleset', lambda path=None: json.loads(json.dumps(RULES)))
    lands = data_cache.Status('ATC land managers', 'ok', 'Up to date', path=world / 'atlands')
    current = data_cache.current
    monkeypatch.setattr(data_cache, 'current', lambda key: lands if key == 'atlands' else current(key))


@pytest.fixture
def ruled(world, monkeypatch):
    """The invented world with ATC's land managers and camping rules loaded too, so step 3 can draw its map."""
    load_rules(world, monkeypatch)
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


def test_the_camping_rules_component_is_registered_once_not_on_every_rerun(ruled, monkeypatch):
    """rules_table() said 'registered once per server' but had no cache, so every rerun of the
    Camping rules page read both files and registered the component again."""
    import streamlit.components.v2 as v2
    made, real = [], v2.component
    monkeypatch.setattr(v2, 'component', lambda name, **kw: made.append(name) or real(name, **kw))
    at = app(5, FILE).run()
    at.run()
    assert not at.exception, at.exception
    assert made.count('stealth_rules_table') <= 1  # 0 when an earlier test already registered it in this process


def test_the_map_view_renders(ruled):
    at = app(3, FILE, view='Map').run()
    assert not at.exception, at.exception
    assert at.get('deck_gl_json_chart')


@pytest.mark.parametrize('loaded', [False, True], ids=['before the rules arrive', 'with the rules'])
def test_the_club_filter_offers_every_club_on_the_trail_not_only_the_export_s(world, monkeypatch, loaded):
    """Step 3's Club filter lists every club in OurHike's club_sections.json, south to north, whichever stretch the
    export covers: here a club none of its comments reaches, and every club before ATC's land managers place any."""
    if loaded:
        load_rules(world, monkeypatch)
    at = app(3, FILE).run()
    assert not at.exception, at.exception
    offered = at.multiselect(key='f_club').options
    assert offered[:3] == ['AAA · Alpha Trail Club', 'BBB · Bravo Trail Club', 'CCC · Charlie Trail Club']


def test_step3_with_no_date_column_draws_no_date_filter(world):
    """With Comment date mapped to (none), every date is missing; the date filter used to be drawn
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
    """A mapping saved with Trail mile as (none) used to open the next file's Trail mile on (none),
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
    """A corrupt .xlsx raised openpyxl's error as a traceback on step 1."""
    at = app(1, (b'this is not a zip file', 'broken.xlsx'), mapping=None).run()
    assert not at.exception, at.exception
    assert any(f'Could not read {look.md_literal("broken.xlsx")}' in e.value for e in at.error)
    assert not run_button(at)


def test_a_header_only_file_is_stopped_on_step_1(world):
    """A file with column headers and no rows passed step 1 and then raised on step 2."""
    at = app(1, (as_csv(export_frame().iloc[:0]), 'empty.csv'), mapping=None).run()
    assert not at.exception, at.exception
    assert any('no rows' in e.value for e in at.error)
    assert not run_button(at)


def test_a_windows_encoded_csv_does_not_raise(world):
    """A CSV that Excel on Windows saved (cp1252, here with a curly apostrophe) raised
    UnicodeDecodeError on step 1. Either it loads or step 1 says it could not be read; it never raises."""
    data = export_frame().assign(Text='It’s quiet here.').to_csv(index=False).encode('cp1252')
    at = app(1, (data, 'windows.csv'), mapping=None).run()
    assert not at.exception, at.exception


def test_a_second_upload_with_the_same_name_replaces_the_first(world):
    """Step 1 recognised the loaded export by its name only, so a corrected file uploaded under the
    same name was ignored, and the first file's hide-list banner and column picks carried over to it."""
    first, second = as_csv(export_frame()), as_csv(export_frame().iloc[:10])
    at = app(1, mapping=None).run()
    at.file_uploader[0].set_value(('same.csv', first, 'text/csv')).run()
    assert at.session_state['file'] == (first, 'same.csv')
    at.selectbox(key='map_mile_same.csv').set_value('(none)').run()
    at.session_state['packed'] = {('same.csv', 0): (999, '')}  # a hide list downloaded for the first file
    at.file_uploader[0].set_value(('same.csv', second, 'text/csv')).run()
    assert not at.exception, at.exception
    assert at.session_state['file'] == (second, 'same.csv')
    assert at.session_state['packed'] is None
    assert at.selectbox(key='map_mile_same.csv').value == 'Trail Distance (miles)'  # the first file's pick is gone


class Answer(io.BytesIO):
    """What urllib.request.urlopen hands back, as far as step 1 reads it: the body, its Content-Type and the
    Content-Disposition that names the sheet."""

    def __init__(self, body, kind, title=None):
        super().__init__(body)
        self.headers = {'Content-Type': kind}
        if title:  # the shape Google sends (seen on its public sample sheet, 2026-12-10)
            self.headers['Content-Disposition'] = (f'attachment; filename="{title.replace(" ", "")}"; '
                                                   f"filename*=UTF-8''{urllib.parse.quote(title)}")


def load_sheet(at, monkeypatch, body, kind='text/csv', sheet='INVENTED_sheet-id', title=None):
    """Pastes an invented Google Sheets link and clicks Load, with the download answered by `body`."""
    import urllib.request
    monkeypatch.setattr(urllib.request, 'urlopen', lambda url, timeout=None: Answer(body, kind, title))
    at.text_input(key='sheet_link').input(f'https://docs.google.com/spreadsheets/d/{sheet}/edit#gid=0')
    next(b for b in at.button if b.label == 'Load').click()
    return at.run()


def test_a_loaded_sheet_joins_the_file_in_the_uploader_and_stays(world, monkeypatch):
    """A file in the uploader and a loaded Google Sheet are one review (the maintainer's choice, #2098), and it holds
    on the next rerun: before, the sheet replaced the file, and earlier still the file swapped back in."""
    sheet = as_csv(export_frame().iloc[:12])
    at = app(1, mapping=None).run()
    at.file_uploader[0].set_value(('up.csv', FILE[0], 'text/csv')).run()
    load_sheet(at, monkeypatch, sheet)
    first = at.session_state['file']
    at.run()
    assert not at.exception, at.exception
    assert at.session_state['file'] == first and first[1] == '2 files.zip'
    assert sorted(at.dataframe[0].value.index) == ['google-sheet.csv', 'up.csv']


PAGE = b'<!DOCTYPE html><html><head><title>Sign in</title></head>\n<body><p>An invented page, not a sheet.</p>\n</body></html>'


@pytest.mark.parametrize('body, kind', [(PAGE, 'text/html; charset=utf-8'),
                                        (PAGE.replace(b'\n', b''), 'text/html; charset=utf-8'),
                                        (b'', 'text/csv')], ids=['a web page', 'a one-line web page', 'nothing'])
def test_a_sheet_answer_that_is_not_a_table_keeps_the_loaded_export(world, monkeypatch, body, kind):
    """A Sheets answer was stored before it was read, so a web page or an empty answer replaced the loaded export, and
    step 1 then said it could not read google-sheet.csv, or that it had headers and no rows, with no word about
    sharing the sheet."""
    at = app(1, FILE, mapping=None).run()
    load_sheet(at, monkeypatch, body, kind)
    assert not at.exception, at.exception
    assert at.session_state['file'] == FILE
    assert any('Anyone with the link' in e.value for e in at.error)


def test_a_second_sheet_does_not_inherit_the_first_sheet_s_hide_list(world, monkeypatch):
    """Every sheet is named 'google-sheet.csv', so step 3 called a new sheet's hide list downloaded."""
    at = app(1, (FILE[0], 'google-sheet.csv'), packed={('google-sheet.csv', 0): (999, '')}).run()
    load_sheet(at, monkeypatch, as_csv(export_frame().iloc[:12]))
    assert not at.exception, at.exception
    assert at.session_state['packed'] is None


def test_a_rerun_with_the_same_upload_keeps_the_mapping(world):
    """The uploader hands back the same file on every rerun; only a new upload starts the export afresh."""
    at = app(1, mapping=None).run()
    at.file_uploader[0].set_value(('one.csv', FILE[0], 'text/csv')).run()
    at.session_state['mapping'] = MAPPING
    at.run()
    assert at.session_state['file'] == (FILE[0], 'one.csv')
    assert 'mapping' in at.session_state


def labels_uploader(at):
    return next(u for u in at.get('file_uploader') if u.label == 'Upload saved labels')


def test_a_labels_file_step_4_cannot_read_is_reported_not_raised(world):
    """A labels CSV with no column read_labels knows raised a traceback on step 4."""
    at = app(4, FILE).run()
    labels_uploader(at).set_value(('bad.csv', b'comment_id,stealth_flag\nc001,1\n', 'text/csv')).run()
    assert not at.exception, at.exception
    assert any(e.value.startswith('Could not read labels from bad.csv') for e in at.error)


def test_an_uploaded_labels_file_is_saved_and_retires_the_downloaded_hide_list(world):
    """save_labels also writes this session's corrections, and the new labels change step 3's hide
    list, but step 4 left 'Save N corrections' showing and step 3 saying the old hide list was done."""
    at = app(4, FILE, saved=False, packed={('invented.csv', 0): (15, '')}).run()
    labels_uploader(at).set_value(('labels.csv', b'comment_id,label\nc001,0\nc002,0\n', 'text/csv')).run()
    assert not at.exception, at.exception
    assert any(s.value.startswith('Added 2 labels') for s in at.success)
    assert at.session_state['saved'] is True
    assert at.session_state['packed'] is None
    assert set(pd.read_csv(world / 'state' / 'labels.csv', dtype=str).comment_id) == {'c001', 'c002'}


def click(at, label):
    next(b for b in at.button if b.label == label).click()
    return at.run()


def visit(at, *steps):
    """Goes to each step in turn through the sidebar's step list, as the reviewer would."""
    for s in steps:
        at.radio(key='step').set_value(s).run()
    return at


def remember_box(at):
    return next(c for c in at.checkbox if c.label == 'Remember this mapping for the next run')


def test_going_back_to_step_1_shows_the_mapping_that_was_run(world):
    """Leaving step 1 dropped its column picks and Remember, so Back to mapping showed the guessed
    columns again and a second Run data checks quietly replaced the reviewer's mapping with the guess (and saved it)."""
    at = app(1, FILE, mapping=None).run()
    at.selectbox(key='map_category_invented.csv').set_value('(none)')
    remember_box(at).uncheck()
    at.run()
    click(at, 'Run data checks')
    assert at.session_state['step'] == 2 and at.session_state['mapping']['category'][0] is None
    click(at, 'Back to mapping')
    assert at.selectbox(key='map_category_invented.csv').value == '(none)'
    assert remember_box(at).value is False
    click(at, 'Run data checks')
    assert not at.exception, at.exception
    assert at.session_state['mapping']['category'][0] is None
    assert not (world / 'state' / 'mapping.json').exists()  # Remember stayed off


def test_step_3_s_filters_and_search_survive_a_visit_to_another_step(world):
    """Leaving step 3 dropped every filter and the search."""
    at = app(3, FILE).run()
    at.multiselect(key='f_state').set_value(['XX'])
    at.text_input[0].input('tent')
    at.run()
    visit(at, 4, 3)
    assert not at.exception, at.exception
    assert at.multiselect(key='f_state').value == ['XX']
    assert at.text_input[0].value == 'tent'


def test_a_kept_mile_range_the_trail_no_longer_reaches_is_let_go(world, monkeypatch):
    """A kept mile range is put back only while it fits: the slider's top is the trail's end, which moves when ATC's
    land managers arrive, and Streamlit raises on a value past a slider's max rather than clamping it."""
    at = app(3, FILE).run()
    key = 'f_miles_invented.csv'
    lo, hi = at.slider(key=key).min, at.slider(key=key).max
    at.slider(key=key).set_value((lo, hi - 1.0)).run()  # past the invented trail's end, which the rules will set
    visit(at, 4)
    load_rules(world, monkeypatch)
    visit(at, 3)
    assert not at.exception, at.exception
    assert at.slider(key=key).value == (at.slider(key=key).min, at.slider(key=key).max)


def test_a_new_export_does_not_inherit_the_last_one_s_kept_filters(world):
    at = app(3, FILE).run()
    at.multiselect(key='f_state').set_value(['XX']).run()
    visit(at, 1)
    at.file_uploader[0].set_value(('next.csv', FILE[0], 'text/csv')).run()
    at.session_state['mapping'] = MAPPING
    visit(at, 3)
    assert not at.exception, at.exception
    assert at.multiselect(key='f_state').value == []


def component(at, key):
    """The Streamlit component (the review table or the rules table) this run drew under `key`. AppTest leaves a
    component unparsed, so it is found by its proto, whose id ends in the key."""
    return next(n for n in at._tree if type(getattr(n, 'proto', None)).__name__ == 'BidiComponent'
                and n.proto.id.endswith(key))


def component_data(at, key):
    return json.loads(component(at, key).proto.json)


def send(at, key, event, value):
    """Reruns with one event from the component keyed `key`, as the browser sends it: a JSON list of {event, value}
    on the component's trigger widget, beside every other widget's current value (any staged by the test too).
    AppTest has no element for a component, so this uses its private _tree and _run, and Streamlit's own trigger id."""
    from streamlit.components.v2.bidi_component.main import _make_trigger_id
    from streamlit.proto.WidgetStates_pb2 import WidgetState
    ws = at._tree.get_widget_states()
    w = WidgetState(id=_make_trigger_id(component(at, key).proto.id, 'events'))
    w.json_trigger_value = json.dumps([{'event': event, 'value': value}])
    ws.widgets.append(w)
    return at._run(ws)


def count_runs(monkeypatch):
    """A list that grows by one on every run of the script: the sidebar calls data_cache.start once a run."""
    runs = []
    monkeypatch.setattr(data_cache, 'start', lambda keys=None: runs.append(1))
    return runs


def labels_now(at):
    lab = at.session_state['labels']
    return dict(zip(lab.comment_id, lab.label))


def test_a_tick_in_the_review_table_is_answered_in_one_run(world, monkeypatch):
    """draw_table read a tick after drawing the table and then called st.rerun() to redraw the metrics above it, so
    every tick ran step 3 twice. A callback now answers it before the run, and that one run counts the correction."""
    at = app(3, FILE).run()
    first = component_data(at, 'rt_Flagged')['rows'][0]['id']
    runs = count_runs(monkeypatch)
    send(at, 'rt_Flagged', 'toggle', {'id': first, 'value': False})
    assert not at.exception, at.exception
    assert len(runs) == 1
    assert labels_now(at) == {first: '0'}
    assert next(m for m in at.metric if 'Your corrections' in m.label).value == '1'
    assert not component_data(at, 'rt_Flagged')['rows'][0]['stealth']


def test_a_tick_that_arrives_with_a_search_still_applies(world):
    """A tick that reached the server in the same rerun as a search was looked up among the rows the search left, and
    was dropped when the search hid its comment. It is now looked up on the page the reviewer clicked."""
    at = app(3, FILE).run()
    quiet = next(r['id'] for r in component_data(at, 'rt_Flagged')['rows'] if 'tent' not in r['text'])
    at.text_input(key='search').input('tent')  # staged, so it reaches the server with the tick
    send(at, 'rt_Flagged', 'toggle', {'id': quiet, 'value': False})
    assert not at.exception, at.exception
    assert labels_now(at) == {quiet: '0'}
    assert quiet not in [r['id'] for r in component_data(at, 'rt_Flagged')['rows']]  # the search did apply


def many_not_flagged():
    """The invented export with 60 more comments about water, so the Not flagged tab runs to two pages."""
    frame = export_frame()
    water = frame[frame.Category.eq('Water')]
    more = pd.concat([water] * 9, ignore_index=True).iloc[:60]
    more['Comment Id'] = [f'w{i:03d}' for i in range(len(more))]
    return pd.concat([frame, more], ignore_index=True)


@pytest.mark.parametrize('event, value, page, sort', [
    ('page', 2, 2, None),
    ('sort', {'key': 'date', 'dir': 'desc'}, 1, {'key': 'date', 'dir': 'desc'})])
def test_a_page_turn_or_a_sort_is_answered_in_one_run(world, monkeypatch, event, value, page, sort):
    """Each page turn and sort ran step 3 twice, as a tick did (an st.rerun() after the table was drawn)."""
    at = app(3, (as_csv(many_not_flagged()), 'many.csv'), tab='Not flagged').run()
    assert component_data(at, 'rt_Not flagged')['pages'] == 2
    runs = count_runs(monkeypatch)
    send(at, 'rt_Not flagged', event, value)
    assert not at.exception, at.exception
    assert len(runs) == 1
    drawn = component_data(at, 'rt_Not flagged')
    assert (drawn['page'], drawn['sort']) == (page, sort)


def test_a_pick_on_the_camping_rules_page_is_answered_in_one_run(ruled, monkeypatch):
    """A pick on the Camping rules page's table ran the page twice, as the review table's events did."""
    at = app(5, FILE).run()
    key = component_data(at, 'rules_tbl')['rows'][0]['key']
    runs = count_runs(monkeypatch)
    send(at, 'rules_tbl', 'pick', key)
    assert not at.exception, at.exception
    assert len(runs) == 1
    drawn = component_data(at, 'rules_tbl')
    assert [r['key'] for r in drawn['rows'] if r['picked']] == [key]
    assert drawn['strip']['picked']


def test_the_camping_rules_csv_names_its_miles_as_ourhike_s(ruled, monkeypatch):
    """The Camping rules page's CSV called its mile columns first_mile, last_mile and stretches. They are OurHike's
    miles, the rows' own axis, while step 3 shows FarOut's, and the CSV alone did not say which."""
    from streamlit.delta_generator import DeltaGenerator
    made, real = {}, DeltaGenerator.download_button

    def spy(self, label, data, *a, **k):
        made[label] = data
        return real(self, label, data, *a, **k)
    monkeypatch.setattr(DeltaGenerator, 'download_button', spy)
    at = app(5, FILE).run()
    assert not at.exception, at.exception
    csv = pd.read_csv(io.BytesIO(made['⬇ Download as CSV']()))
    assert {'first_mile_ourhike', 'last_mile_ourhike', 'stretches_ourhike_miles'} <= set(csv.columns)
    assert not {'first_mile', 'last_mile', 'stretches'} & set(csv.columns)
    # the invented ruleset's first row, the first manager's land: OurHike miles 1300 to 1310, to within the tenth of a
    # mile write_lands' np.arange grid puts the change of manager in
    alpha = csv.set_index('area').loc['Alpha Forest']
    assert alpha.first_mile_ourhike == 1300.0 and abs(alpha.last_mile_ourhike - 1310.0) <= 0.1


def classified(world):
    """Step 3's classified comments, worked out here the way app.run_pipeline does, for the counts tests compare."""
    raw = pd.read_csv(io.BytesIO(FILE[0]))
    d, _ = atc_export.data_checks(atc_export.apply_mapping(raw, MAPPING))
    d, _ = atc_export.normalize_miles(d)
    ref = A.Reference.build(d, str(world / 'ourhike'), geo.Route.from_ourhike(world / 'ourhike'))
    return A.enrich(classifier.classify(d, ref.sites_near(d)), ref)


CLUSTER_MI = 4  # app.CLUSTER_MI, the map's bins


def focus_info(at):
    return [i.value for i in at.info if i.value.startswith('Showing the')]


def test_a_map_cluster_opens_exactly_its_own_comments_in_the_table(world):
    """'Review these N in the table' opened every comment of the tab between the cluster's lowest and
    highest mile, which also took in comments the map cannot place; it now opens the cluster's own N."""
    c = classified(world)
    tab = c[c.group.eq('Not flagged') & c.hidden.eq(0)]
    b = 1308 // CLUSTER_MI
    mine = tab[tab.lon.notna() & (tab.est_mile // CLUSTER_MI).eq(b)]
    a_, b_ = round(mine.est_mile.min(), 1), round(mine.est_mile.max(), 1)
    assert len(tab[tab.est_mile.between(a_, b_)]) > len(mine)  # unplaced comments sit inside the cluster's miles
    at = app(3, FILE, tab='Not flagged', focus=(a_, b_, 'XX Shelter 03', b, 'Not flagged', 'invented.csv')).run()
    assert not at.exception, at.exception
    assert focus_info(at) and focus_info(at)[0].startswith(f'Showing the {len(mine)} comments near')


def layer(at, layer_id):
    """The data of one layer of the map step 3 drew, as the browser receives it."""
    deck = json.loads(at.get('deck_gl_json_chart')[0].proto.json)
    return next(x['data'] for x in deck['layers'] if x['id'] == layer_id)


def test_each_map_cluster_carries_the_bin_its_focus_opens(ruled):
    """The map's Review button stores the clicked cluster's bin; every cluster sent to the browser carries one, and
    its count is the number of comments that bin opens in the table."""
    at = app(3, FILE, view='Map').run()
    c = classified(ruled)
    tab = c[c.group.eq('Flagged') & c.hidden.eq(0)]
    clusters = layer(at, 'clusters')
    assert clusters
    for q in clusters:
        assert q['n'] == len(tab[tab.lon.notna() & (tab.est_mile // CLUSTER_MI).eq(q['bin'])])


def test_the_map_tooltip_gets_a_comment_s_text_unescaped(ruled):
    """Streamlit 1.68's deck tooltip HTML-escapes every {field} it fills in, so text
    escaped here as well showed '&#x27;' and '&quot;' on screen."""
    said = 'It\'s a "quiet" spot & <b>flat</b>.'
    frame = export_frame()
    frame.loc[frame.Category.eq('Stealth Camping'), 'Text'] = said
    at = app(3, (as_csv(frame), 'quoted.csv'), view='Map').run()
    assert not at.exception, at.exception
    tips = [q['line3'] for q in layer(at, 'clusters')]
    assert tips and all(t == f'“{said}”' for t in tips)


def chart_columns(at):
    """The columns of each dataset of each Vega-Lite chart the run drew, as the browser receives them (Arrow)."""
    import pyarrow as pa
    return [set(pa.ipc.open_stream(ds.data.data).read_all().column_names) - {'__index_level_0__'}
            for n in at._tree if type(getattr(n, 'proto', None)).__name__ == 'VegaLiteChart' for ds in n.proto.datasets]


def test_the_strip_sends_the_browser_only_the_columns_its_ticks_draw(ruled):
    """strip() built its ticks from every column of every placed comment, the whole comment text included, though the
    ticks encode three of them: on the sample export's Flagged tab, a 318 kB chart where 20 kB carries what it draws."""
    at = app(3, FILE, view='Map').run()
    assert not at.exception, at.exception
    columns = chart_columns(at)
    assert {'waypoint', 'est_mile', 'camping_rule'} in columns
    assert not any('text' in c for c in columns)


def test_the_map_s_layers_column_is_wide_enough_for_its_labels(ruled):
    """draw_map gave the Layers column 1/5 of the row, 169px at 1280 wide with the 300px sidebar, and the longest
    label ('Official shelters & campsites', 188px of text) was cut with an ellipsis. 2/7 of the row is 245px."""
    at = app(3, FILE, view='Map').run()
    assert not at.exception, at.exception
    row = next(b for b in at._tree if hasattr(b, 'children') and any(
        getattr(c, 'type', None) == 'column' and any(getattr(m, 'value', None) == '**Layers**' for m in c)
        for c in b.children.values()))
    weights = [c.weight for c in row.children.values()]
    assert weights[-1] / sum(weights) >= 2 / 7 - 1e-9


def test_neighbouring_club_bands_on_the_map_differ_in_colour(ruled):
    """The map's club bands had colours for four NJ-MA clubs only, and every other club fell back to
    one shared colour, so two clubs meeting anywhere else were drawn as one band."""
    at = app(3, FILE, view='Map').run()
    at.checkbox(key='layer_Club sections').check().run()
    assert not at.exception, at.exception
    bands = layer(at, 'clubs')
    assert [b['club'] for b in bands] == ['AAA', 'BBB']
    colour = {}
    for b in bands:
        assert colour.setdefault(b['club'], b['color']) == b['color']  # one colour per club
    assert all(x['color'] != y['color'] for x, y in zip(bands, bands[1:]) if x['club'] != y['club'])


IMAGE = '![w](http://127.0.0.1:8659/w.png) $x$ and $y$'  # image syntax and math a stranger could write


def test_step_1_shows_a_first_value_as_written_not_as_markdown(world):
    """The First value column html.escape'd a comment, which left its Markdown live: image
    syntax inside the span made the reviewer's browser fetch the image."""
    frame = export_frame()
    frame.loc[0, 'Text'] = IMAGE
    at = app(1, (as_csv(frame), 'image.csv'), mapping=None).run()
    assert not at.exception, at.exception
    spans = [m.value for m in at.markdown if m.value.startswith('<span')]
    assert any('&#33;&#91;w&#93;' in v for v in spans)  # ![w] as references
    assert not any('![' in v or '$x$' in v for v in spans)


def test_the_map_focus_line_shows_a_waypoint_as_written(world):
    """The waypoint went into the focus line's bold Markdown as written."""
    at = app(3, FILE, tab='Flagged', focus=(1308.0, 1311.3, IMAGE, 327, 'Flagged', 'invented.csv')).run()
    assert not at.exception, at.exception
    line = focus_info(at)[0]
    assert '![' not in line and '$x$' not in line
    assert '**&#33;&#91;w&#93;' in line


@pytest.mark.parametrize('tab, name', [('Flagged', 'invented.csv'), ('Not flagged', 'other.csv')])
def test_a_map_cluster_is_let_go_on_another_tab_or_file(world, tab, name):
    """The focus outlived a tab switch and a new file; a cluster belongs to one tab of one file."""
    at = app(3, FILE, tab='Not flagged', focus=(1308.0, 1311.0, 'XX Shelter 03', 327, tab, name)).run()
    assert not at.exception, at.exception
    assert not focus_info(at)
    assert at.session_state['focus'] is None


def test_the_map_says_so_when_no_comment_has_a_trail_mile(ruled):
    """An export without a mile column classifies (classifier.classify), and the map has nothing to place: it says
    so instead of taking the minimum of no miles."""
    no_mile = export_frame().drop(columns=['Trail Distance (miles)'])
    mapping = {**MAPPING, 'mile': (None, 'Missing')}
    at = app(3, (as_csv(no_mile), 'no-mile.csv'), mapping=mapping, view='Map').run()
    assert not at.exception, at.exception
    assert any('has a trail mile' in i.value for i in at.info)


def test_step_2_names_a_year_whose_miles_stay_on_their_own_edition(world):
    frame = export_frame()
    frame.loc[0, 'Date Written'] = '2027-01-05'  # one 2027 comment: one waypoint shared with 2026, 3 are needed
    at = app(2, (as_csv(frame), 'new-year.csv')).run()
    assert not at.exception, at.exception
    assert any('stay on their own edition' in c.value for c in at.caption)


def test_the_sidebar_s_privacy_line_says_what_the_app_does_not_where_files_end_up(world):
    """The sidebar said "Stealth points never leave this machine", which the app cannot promise: state/ and cache/
    sit in the app's folder, and a folder inside OneDrive syncs them. It now says what the app sends (nothing) and
    where it saves."""
    at = app(1).run()
    assert not at.exception, at.exception
    line = next(c.value for c in at.sidebar.caption if c.value.startswith('🔒'))
    assert 'never leave' not in line
    assert 'sends no stealth point' in line and 'synced folder' in line


def test_an_unreadable_label_store_is_set_aside_and_said_not_raised(world):
    """app_support.read_saved_labels renames an unreadable state/labels.csv; the app says so and starts empty."""
    (world / 'state').mkdir(exist_ok=True)
    (world / 'state' / 'labels.csv').write_bytes(b'\xff\xfe not a labels file')
    at = app(1).run()
    assert not at.exception, at.exception
    assert any('could not be read' in w.value for w in at.warning)
    assert len(at.session_state['labels']) == 0


def test_uploading_an_older_labels_file_keeps_a_later_correction(world):
    """Step 4's upload goes through app_support.merge_upload: an uploaded row with an older date, or none, does not
    replace a label stored later."""
    stored = pd.DataFrame({'comment_id': ['c001'], 'label': ['1'], 'source': ['reviewer (this session)'],
                           'labeled_on': ['2026-12-10'], 'waypoint': ['XX Shelter 01'], 'text': [''], 'note': ['']})
    at = app(4, FILE, labels=stored).run()
    labels_uploader(at).set_value(('old.csv', b'comment_id,label,labeled_on\nc001,0,2026-11-01\nc002,0,2026-11-01\n',
                                   'text/csv')).run()
    assert not at.exception, at.exception
    kept = dict(zip(at.session_state['labels'].comment_id, at.session_state['labels'].label))
    assert kept == {'c001': '1', 'c002': '0'}
    assert any('kept the later label already stored' in s.value for s in at.success)


def test_a_malformed_rules_file_stops_no_page(world, monkeypatch):
    """A rules file that exists but does not load as a ruleset reached atc_rules.load_ruleset inside placed_rules and
    stopped step 3 and the Camping rules page; now no rules key is made and the Camping rules page says why."""
    load_rules(world, monkeypatch)
    (world / 'ruleset.json').write_text('{"rows": ')  # cut short
    monkeypatch.setattr(atc_rules, 'load_ruleset', lambda path=None: json.loads((world / 'ruleset.json').read_text()))
    for step in (3, 5):
        at = app(step, FILE).run()
        assert not at.exception, (step, at.exception)
    assert any('could not be read as a list of rows' in e.value for e in at.error)


def test_saving_corrections_keeps_a_label_another_tab_saved_since(world):
    """app.save_corrections writes through app_support.save_labels(labels, changed_ids): a correction another browser
    tab saved after this session read the store is kept, where a whole write would have dropped it."""
    at = app(3, FILE).run()
    other = pd.DataFrame({'comment_id': ['c004'], 'label': ['1'], 'source': ['reviewer (another tab)'],
                          'labeled_on': ['2026-12-10'], 'waypoint': ['XX Shelter 01'], 'text': [''], 'note': ['']})
    (world / 'state').mkdir(exist_ok=True)
    other.to_csv(world / 'state' / 'labels.csv', index=False)  # saved by another tab after this session started
    mine = pd.DataFrame({'comment_id': ['c001'], 'label': ['0'], 'source': ['reviewer (this session)'],
                         'labeled_on': ['2026-12-10'], 'waypoint': ['XX Shelter 01'], 'text': [''], 'note': ['']})
    at.session_state['labels'] = mine
    at.session_state['session_ids'] = ['c001']
    at.session_state['saved'] = False
    at.run()
    at = click(at, next(b.label for b in at.button if b.label.startswith('Save ')))
    assert not at.exception, at.exception
    stored = dict(pd.read_csv(world / 'state' / 'labels.csv', dtype=str)[['comment_id', 'label']].values)
    assert stored == {'c004': '1', 'c001': '0'}
    assert at.session_state['saved'] is True


def test_a_label_store_that_cannot_be_written_is_said_and_left_unsaved(world, monkeypatch):
    def refuse(labels, changed_ids=None):
        raise PermissionError(13, 'Permission denied')
    monkeypatch.setattr(A, 'save_labels', refuse)
    at = app(3, FILE, saved=False, session_ids=['c001']).run()
    at.session_state['labels'] = pd.DataFrame({'comment_id': ['c001'], 'label': ['0'], 'source': ['reviewer (this session)'],
                                               'labeled_on': ['2026-12-10'], 'waypoint': [''], 'text': [''], 'note': ['']})
    at.run()
    at = click(at, next(b.label for b in at.button if b.label.startswith('Save ')))
    assert not at.exception, at.exception
    assert any('could not be written' in e.value for e in at.error)
    assert at.session_state['saved'] is False


def downloads_spy(monkeypatch):
    """Every download button drawn from here on, by label: (its data callable, its file name, its on_click args,
    whether it is disabled)."""
    from streamlit.delta_generator import DeltaGenerator
    made, real = {}, DeltaGenerator.download_button

    def spy(self, label, data, *a, **k):
        made[label] = (data, k.get('file_name'), k.get('args'), k.get('disabled', False))
        return real(self, label, data, *a, **k)
    monkeypatch.setattr(DeltaGenerator, 'download_button', spy)
    return made


def hide_ids(made, label='Download hide list'):
    return pd.read_csv(io.BytesIO(made[label][0]()), dtype=str).comment_id.tolist()


def pack_line(at):
    """Step 3's bar: its headline and the caption under it."""
    return (next(m.value for m in at.markdown if 'comments to pack out' in m.value),
            next(c.value for c in at.caption if ' flagged − ' in c.value))


def pick_confidence(at, value):
    next(b for b in at.get('button_group') if b.key == 'f_confidence').set_value(value).run()


def label_two(world):
    """A reviewer's saved labels: c001, which the rules flag, unticked; c004, a water comment, ticked."""
    (world / 'state').mkdir(exist_ok=True)
    (world / 'state' / 'labels.csv').write_text('comment_id,label\nc001,0\nc004,1\n')


def test_the_hide_list_is_the_checked_comments_the_filter_box_lets_through(world, monkeypatch):
    """#2094: Download hide list wrote every checked comment in the export whatever the filter box said, so a reviewer
    who narrowed step 3 to one club or state downloaded every other one's too. In the invented world the rules flag
    15 comments, all at High confidence; the reviewer unticks one and ticks a water comment, which has none."""
    label_two(world)
    made = downloads_spy(monkeypatch)
    at = app(3, FILE).run()
    assert not at.exception, at.exception
    whole = hide_ids(made)
    assert len(whole) == 15 and 'c004' in whole and 'c001' not in whole
    assert pack_line(at) == ('#### 🧹 15 comments to pack out', '15 flagged − 1 you unticked + 1 you added')
    assert not made['Download hide list'][1].endswith('_filtered.csv')

    pick_confidence(at, ['High'])
    assert not at.exception, at.exception
    narrowed = hide_ids(made)
    assert set(narrowed) == set(whole) - {'c004'}  # the ticked water comment has no confidence, so High leaves it out
    assert pack_line(at) == ('#### 🧹 14 comments to pack out',
                             '15 flagged − 1 you unticked + 0 you added · your filters leave out 1 more')
    assert made['Download hide list'][1].endswith('_conf-High.csv')  # the file says which filter made it


def test_a_filter_that_leaves_every_checked_comment_in_says_so(world, monkeypatch):
    made = downloads_spy(monkeypatch)
    at = app(3, FILE).run()
    pick_confidence(at, ['High'])  # every comment the rules flag is High, and no label adds another
    assert not at.exception, at.exception
    assert len(hide_ids(made)) == 15
    assert pack_line(at)[1] == '15 flagged − 0 you unticked + 0 you added · your filters leave none out'


def test_search_and_the_tab_do_not_narrow_the_hide_list(world, monkeypatch):
    """The maintainer's choice, 2026-12-10 (#2094): the filter box narrows the hide list; the search box and the tab
    only change what is shown, since search is for finding one comment and would quietly shrink the list."""
    label_two(world)
    made = downloads_spy(monkeypatch)
    at = app(3, FILE).run()
    whole = hide_ids(made)
    at.text_input[0].input('owl').run()
    at.session_state['tab'] = 'Not flagged'
    at.run()
    assert not at.exception, at.exception
    assert hide_ids(made) == whole
    assert pack_line(at)[1] == '15 flagged − 1 you unticked + 1 you added'


def test_a_hide_list_downloaded_before_a_filter_changed_is_offered_again(world, monkeypatch):
    """"Downloaded" means this very list was: after a filter makes another list, the button offers that one again
    instead of reading "Download it again" over a list that was never downloaded."""
    label_two(world)
    made = downloads_spy(monkeypatch)
    at = app(3, FILE).run()
    made.clear()
    next(b for b in at.get('download_button') if b.label == 'Download hide list').click().run()  # packed_out runs
    assert not at.exception, at.exception
    assert 'Download it again' in made and any(s.value.startswith('Hide list downloaded: 15') for s in at.success)  # its 🧹 is the icon
    made.clear()
    pick_confidence(at, ['High'])
    assert not at.exception, at.exception
    assert 'Download hide list' in made and 'Download it again' not in made
    assert not any(s.value.startswith('Hide list downloaded') for s in at.success)


def two_files(drop_category=False):
    """The invented export cut in two at its fourth waypoint, as FarOut's separate files would cut the trail, with
    c001 in both files (its second copy dated later, as a re-exported comment would be)."""
    f = export_frame()
    south = f[f['Waypoint ID'].isin([w for w, _ in WAYPOINTS[:3]])]
    north = pd.concat([f[~f.index.isin(south.index)], f[f['Comment Id'].eq('c001')].assign(**{'Date Written': '2026-11-30'})])
    if drop_category:
        north = north.drop(columns='Category')
    return [('south.csv', as_csv(south), 'text/csv'), ('north.csv', as_csv(north), 'text/csv')]


def upload(at, files):
    at.file_uploader[0].set_value(files).run()
    at.session_state['mapping'] = MAPPING
    return at


def test_several_files_are_one_review_with_a_summary_of_each(world):
    """#2095: step 1 took one file. Two files dropped at once are one export, named for how many there are, and step 1
    lists each with its comments, states and miles."""
    at = app(1).run()
    upload(at, two_files())
    assert not at.exception, at.exception
    assert at.session_state['file'][1] == '2 files.zip'
    per_file = at.dataframe[0].value
    assert list(per_file.index) == ['north.csv', 'south.csv'] and per_file.Comments.sum() == 30
    assert any(c.value.startswith('2 files, reviewed together') for c in at.caption)
    assert not at.warning


def test_a_file_that_lacks_a_column_the_others_have_is_named(world):
    at = upload(app(1).run(), two_files(drop_category=True))
    assert not at.exception, at.exception
    assert any('north.csv has no Category' in w.value for w in at.warning)


def test_the_file_filter_narrows_the_hide_list_and_each_row_says_its_file(world, monkeypatch):
    """With several files, step 3's File filter picks one, and the hide list (one CSV, the maintainer's choice) carries
    a source_file column. c001, in both files, is one comment: the later copy, from north.csv."""
    made = downloads_spy(monkeypatch)
    single = app(3, FILE).run()
    whole = set(hide_ids(made))
    assert 'source_file' not in pd.read_csv(io.BytesIO(made['Download hide list'][0]()), dtype=str).columns
    at = upload(app(1).run(), two_files())
    visit(at, 3)
    assert not at.exception, at.exception
    assert not single.exception
    hide = pd.read_csv(io.BytesIO(made['Download hide list'][0]()), dtype=str)
    assert set(hide.comment_id) == whole and hide.comment_id.is_unique
    assert hide.set_index('comment_id').source_file['c001'] == 'north.csv'
    assert at.multiselect(key='f_source_file').options == ['north.csv', 'south.csv']
    at.multiselect(key='f_source_file').set_value(['south.csv']).run()
    assert not at.exception, at.exception
    south = pd.read_csv(io.BytesIO(made['Download hide list'][0]()), dtype=str)
    assert len(south) and set(south.source_file) == {'south.csv'} and set(south.comment_id) < whole
    assert made['Download hide list'][1].endswith('_file-south-csv.csv')
    assert 'c001' not in set(south.comment_id)  # its kept copy is north.csv's


def test_a_comment_atc_already_hid_stays_out_of_the_hide_list_even_when_ticked(world, monkeypatch):
    """The list is the checked comments ATC has not hidden yet: c001, which the rules flag, is already hidden in this
    export and also ticked by the reviewer, and is neither in the file nor in the count."""
    f = export_frame()
    f.loc[f['Comment Id'].eq('c001'), 'Hidden'] = 1
    (world / 'state').mkdir(exist_ok=True)
    (world / 'state' / 'labels.csv').write_text('comment_id,label\nc001,1\n')
    made = downloads_spy(monkeypatch)
    at = app(3, (as_csv(f), 'invented.csv')).run()
    assert not at.exception, at.exception
    assert 'c001' not in hide_ids(made) and len(hide_ids(made)) == 14
    assert pack_line(at) == ('#### 🧹 14 comments to pack out', '14 flagged − 0 you unticked + 0 you added')


def test_a_filter_that_leaves_nothing_checked_offers_no_empty_file(world, monkeypatch):
    """A narrow filter easily leaves no checked comment; an empty file downloaded would read as a finished review."""
    made = downloads_spy(monkeypatch)
    at = app(3, FILE).run()
    assert not made['Download hide list'][3]
    pick_confidence(at, ['(none)'])  # every checked comment here is High
    assert not at.exception, at.exception
    assert pack_line(at)[0] == '#### 🧹 0 comments to pack out' and made['Download hide list'][3]


def test_a_mile_range_nobody_narrowed_follows_the_trail_s_end_when_it_moves(world, monkeypatch):
    """The Trail mile slider's top is the trail's end, which moves when ATC's land managers arrive. A range nobody
    touched was kept as it was, became a filter by itself, and the hide list lost the comments past the old end and
    those with no trail mile, with the caption saying the filters left them out."""
    made = downloads_spy(monkeypatch)
    at = app(3, FILE).run()
    key = 'f_miles_invented.csv'
    first = at.slider(key=key)
    assert first.value == (first.min, first.max)
    load_rules(world, monkeypatch)
    grid = [{'mile': round(m, 1), 'admin': 'ALPHA FOREST' if m < 1310 else 'BRAVO PARK', 'state': 'XX'}
            for m in np.arange(MILE0, 2199.05, 0.1)]  # land managers past the trail's end as OurHike's axis gives it
    (world / 'atlands' / 'per_mile.json').write_text(json.dumps(grid))
    at.run()
    assert not at.exception, at.exception
    now = at.slider(key=key)
    assert now.max > first.max and now.value == (now.min, now.max)
    assert not any('your filters' in c.value for c in at.caption)
    assert made['Download hide list'][1] == f'hide_list_{dt.date.today()}.csv'


def test_a_zip_dropped_beside_a_file_is_read_too_and_what_is_left_out_is_named(world):
    """The review of #2095: a zip dropped with a loose CSV went into the bundle as one more member, which the reader
    skipped without a word, so every comment in it was lost."""
    south, north = two_files()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('farout/north.csv', north[1])
        z.writestr('farout/notes.txt', b'not an export')
    at = upload(app(1).run(), [south, ('batch.zip', buf.getvalue(), 'application/zip')])
    assert not at.exception, at.exception
    per_file = at.dataframe[0].value
    assert sorted(per_file.index) == ['north.csv', 'south.csv'] and per_file.Comments.sum() == 30
    assert any('notes.txt' in w.value for w in at.warning)


def test_two_files_with_one_name_are_two_files(world):
    """The review of #2095: two uploads both called export.csv went into one zip entry name, and the reader read the
    second twice and lost the first."""
    south, north = two_files()
    at = upload(app(1).run(), [('export.csv', south[1], 'text/csv'), ('export.csv', north[1], 'text/csv')])
    assert not at.exception, at.exception
    per_file = at.dataframe[0].value
    assert list(per_file.index) == ['export (2).csv', 'export.csv'] and per_file.Comments.sum() == 30


def test_each_downloaded_list_stays_downloaded_while_going_file_by_file(world, monkeypatch):
    """With a File filter a reviewer downloads one file's list, then the next: the first stays done when they come
    back to it, and the banner says which list it was."""
    made = downloads_spy(monkeypatch)
    at = upload(app(1).run(), two_files())
    visit(at, 3)
    for f in ('south.csv', 'north.csv'):
        at.multiselect(key='f_source_file').set_value([f]).run()
        next(b for b in at.get('download_button') if b.label == 'Download hide list').click().run()
        assert not at.exception, at.exception
    made.clear()
    at.multiselect(key='f_source_file').set_value(['south.csv']).run()
    assert 'Download it again' in made
    assert any(s.value.startswith('Hide list downloaded:') and '(file-south-csv)' in s.value for s in at.success)


def test_the_file_name_tag_is_the_same_whichever_order_the_picks_were_made_in(world, monkeypatch):
    made = downloads_spy(monkeypatch)
    at = upload(app(1).run(), two_files())
    visit(at, 3)
    at.multiselect(key='f_source_file').set_value(['south.csv', 'north.csv']).run()
    first = made['Download hide list'][1]
    at.multiselect(key='f_source_file').set_value(['north.csv', 'south.csv']).run()
    assert made['Download hide list'][1] == first and first.endswith('_file-north-csv-south-csv.csv')


def cards(at):
    """Step 4's three cards: [(value, caption)]."""
    caps = [c.value for c in at.caption]
    return [(m.value, next((c for c in caps if c.startswith(('Precision', 'Recall'))) if i < 2 else None))
            for i, m in enumerate(at.metric)][:3]


def test_downloading_the_hide_list_labels_what_the_reviewer_kept_and_step_4_measures_it(world, monkeypatch):
    """#2097: step 4 read 0% precision and 0% recall, because the only labels were corrections, each one a case where
    the reviewer disagreed. Downloading the hide list now labels the flags kept in it; a label already given (here an
    uploaded one on c002) is left as it was. The invented world flags 15: the reviewer unticks c001 and ticks c004."""
    (world / 'state').mkdir(exist_ok=True)
    (world / 'state' / 'labels.csv').write_text('comment_id,label,source\nc001,0,reviewer (this session)\n'
                                                 'c004,1,reviewer (this session)\nc002,1,reviewer (uploaded)\n')
    before = app(4, FILE).run()
    assert [m.value for m in before.metric][:2] == ['50.0%', '50.0%']  # only c002's label agrees with a flag yet
    at = app(3, FILE).run()
    next(b for b in at.get('download_button') if b.label == 'Download hide list').click().run()
    assert not at.exception, at.exception
    lab = at.session_state['labels'].set_index('comment_id')
    kept = lab[lab.source.eq('kept in the hide list')]
    assert len(kept) == 13 and set(kept.label) == {'1'} and 'c002' not in kept.index
    assert lab.loc['c001', 'label'] == '0' and lab.loc['c002', 'source'] == 'reviewer (uploaded)'
    saved = pd.read_csv(world / 'state' / 'labels.csv', dtype=str)
    assert saved.source.eq('kept in the hide list').sum() == 13
    visit(at, 4)
    assert not at.exception, at.exception
    assert [m.value for m in at.metric][:2] == ['93.3%', '93.3%']
    caps = [c.value for c in at.caption]
    assert 'Precision · 14 of 15 labeled flags were stealth · 1 marked not stealth' in caps
    assert any(c.startswith('Recall · 14 of 15 comments labeled stealth were flagged · 1 missed') for c in caps)
    assert not any(m.delta for m in at.metric[:2])  # no jump that reads as the rules improving
    assert not set(kept.index) & set(at.session_state['session_ids'])  # kept labels are not corrections


def test_an_uploaded_labels_file_reaches_step_4_s_cards_at_once(world):
    """The upload was read below the cards, so the cards counted the new labels only on the next click."""
    at = app(4, FILE).run()
    assert [m.value for m in at.metric][:2] == ['–', '–']
    at.file_uploader(key='labels_upload').set_value(('l.csv', b'comment_id,label\nc001,1\nc004,0\n', 'text/csv')).run()
    assert not at.exception, at.exception
    assert [m.value for m in at.metric][:2] == ['100.0%', '100.0%']
    assert any(s.value.startswith('Added 2 labels') for s in at.success)


def test_sheets_load_one_at_a_time_named_by_their_titles(world, monkeypatch):
    """#2098: one sheet at a time, each joining a list; Google's title names each, and loading a link again
    refreshes its sheet rather than adding it twice."""
    south, north = two_files()
    at = app(1, mapping=None).run()
    load_sheet(at, monkeypatch, south[1], sheet='INVENTED_a', title='Trail comments - South')
    assert at.session_state['file'][1] == 'Trail comments - South.csv'  # .csv added: a bundle reads by type
    load_sheet(at, monkeypatch, north[1], sheet='INVENTED_b', title='Trail comments - North')
    load_sheet(at, monkeypatch, north[1], sheet='INVENTED_b', title='Trail comments - North')
    assert not at.exception, at.exception
    assert at.session_state['file'][1] == '2 files.zip'
    assert sorted(at.dataframe[0].value.index) == ['Trail comments - North.csv', 'Trail comments - South.csv']
    assert [m.value for m in at.markdown if m.value.startswith('📄')] == [
        f'📄 **{look.md_literal(n)}** · {r} rows' for n, r in (('Trail comments - South.csv', 13),
                                                              ('Trail comments - North.csv', 17))]
    assert at.text_input(key='sheet_link').value == ''


def test_a_sheet_s_remove_button_reads_the_review_again_and_the_last_one_empties_step_1(world, monkeypatch):
    south, north = two_files()
    at = app(1, mapping=None).run()
    load_sheet(at, monkeypatch, south[1], sheet='INVENTED_a', title='South')
    load_sheet(at, monkeypatch, north[1], sheet='INVENTED_b', title='North')
    next(b for b in at.button if b.key == 'rm_sheet_INVENTED_a-0').click().run()
    assert not at.exception, at.exception
    assert at.session_state['file'] == (north[1], 'North.csv')
    next(b for b in at.button if b.key == 'rm_sheet_INVENTED_b-0').click().run()
    assert not at.exception, at.exception
    assert 'file' not in at.session_state


def test_a_visit_to_another_step_keeps_the_files_and_sheets_loaded(world, monkeypatch):
    """The uploader comes back empty after another step: that must not drop the files from the review."""
    south, north = two_files()
    at = app(1, mapping=None).run()
    at.file_uploader[0].set_value([south]).run()
    load_sheet(at, monkeypatch, north[1], sheet='INVENTED_b', title='North')
    loaded = at.session_state['file']
    at.session_state['mapping'] = MAPPING
    visit(at, 2, 1)
    assert not at.exception, at.exception
    assert at.session_state['file'] == loaded and loaded[1] == '2 files.zip'


def download_hide_list(at):
    next(b for b in at.get('download_button') if b.label in ('Download hide list', 'Download it again')).click().run()
    return at


def test_a_failed_write_of_the_kept_labels_leaves_save_offered(world, monkeypatch):
    """Review of #2097: with state/labels.csv unwritable, the kept labels were lost while the page said Saved."""
    real = A.save_labels
    monkeypatch.setattr(A, 'save_labels', lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, 'in use')))
    at = download_hide_list(app(3, FILE).run())
    assert any('could not be written' in e.value for e in at.error)
    assert at.session_state['saved'] is False
    save = next(b for b in at.button if b.label.startswith('Save '))
    assert save.label == 'Save 0 corrections and 15 kept' and not save.disabled
    monkeypatch.setattr(A, 'save_labels', real)
    save.click().run()
    assert pd.read_csv(world / 'state' / 'labels.csv', dtype=str).source.eq('kept in the hide list').sum() == 15


def test_a_kept_label_does_not_write_over_another_tab_s_correction(world):
    """Review of #2097: a kept label went over a correction another browser tab had saved since this tab started."""
    at = app(3, FILE).run()
    (world / 'state').mkdir(exist_ok=True)
    (world / 'state' / 'labels.csv').write_text('comment_id,label,source,labeled_on\nc002,0,reviewer (this session),2026-12-10\n')
    download_hide_list(at)
    saved = pd.read_csv(world / 'state' / 'labels.csv', dtype=str).set_index('comment_id')
    assert saved.loc['c002', 'label'] == '0' and saved.loc['c002', 'source'] == 'reviewer (this session)'
    assert saved.source.eq('kept in the hide list').sum() == 14


def test_an_uploaded_label_replaces_a_kept_one_dated_or_not(world):
    """Review of #2097: a kept label, dated today, outranked any uploaded label, so a labels file could no longer
    change a flag the reviewer had merely left ticked."""
    at = download_hide_list(app(3, FILE).run())
    visit(at, 4)
    at.file_uploader(key='labels_upload').set_value(('l.csv', b'comment_id,label\nc001,0\n', 'text/csv')).run()
    assert not at.exception, at.exception
    assert any(s.value.startswith('Added 1 labels') for s in at.success)
    assert at.session_state['labels'].set_index('comment_id').loc['c001', 'label'] == '0'


def test_a_kept_label_measures_but_does_not_decide(world, monkeypatch):
    """Review of #2097: a kept label is the rules' answer left standing. On a later export where the rules no longer
    flag the comment, the rules decide; the label still counts in step 4, as a miss."""
    made = downloads_spy(monkeypatch)
    download_hide_list(app(3, FILE).run())
    f = export_frame()
    f.loc[f['Comment Id'].eq('c001'), ['Text', 'Category']] = ['Water flowing well today.', 'Water']
    at = app(3, (as_csv(f), 'later.csv')).run()
    assert not at.exception, at.exception
    assert 'c001' not in hide_ids(made)
    assert pack_line(at)[1] == '14 flagged − 0 you unticked + 0 you added'


def test_removing_the_files_from_the_uploader_leaves_the_sheets_alone_in_the_review(world, monkeypatch):
    """Review of #2098: files removed from the uploader stayed in the review, so a review of the sheets alone could not
    be had, and removing every source left a hidden file loaded."""
    south, north = two_files()
    at = app(1, mapping=None).run()
    at.file_uploader(key='uploads_widget').set_value([south]).run()
    load_sheet(at, monkeypatch, north[1], sheet='INVENTED_b', title='North')
    assert at.session_state['file'][1] == '2 files.zip'
    at.file_uploader(key='uploads_widget').set_value([]).run()
    assert not at.exception, at.exception
    assert at.session_state['file'] == (north[1], 'North.csv')
    next(b for b in at.button if b.key == 'rm_sheet_INVENTED_b-0').click().run()
    assert 'file' not in at.session_state


def test_two_sheets_with_one_title_are_listed_under_two_names(world, monkeypatch):
    """Review of #2098: the list said one name twice while the bundle renamed one of them, by byte order."""
    south, north = two_files()
    at = app(1, mapping=None).run()
    load_sheet(at, monkeypatch, south[1], sheet='INVENTED_a', title='Comments')
    load_sheet(at, monkeypatch, north[1], sheet='INVENTED_b', title='Comments')
    assert [sh['name'] for sh in at.session_state['sheets']] == ['Comments.csv', 'Comments (2).csv']
    assert sorted(at.dataframe[0].value.index) == ['Comments (2).csv', 'Comments.csv']
    assert at.dataframe[0].value.loc['Comments.csv', 'Comments'] == 13  # the first loaded keeps the plain name


def test_loading_an_unchanged_sheet_again_keeps_the_column_picks(world, monkeypatch):
    south, _ = two_files()
    at = app(1, mapping=None).run()
    load_sheet(at, monkeypatch, south[1], sheet='INVENTED_a', title='South')
    at.session_state['mapping'] = MAPPING
    load_sheet(at, monkeypatch, south[1], sheet='INVENTED_a', title='South')
    assert 'mapping' in at.session_state


def test_a_web_page_is_refused_whatever_its_content_type_says(world, monkeypatch):
    at = app(1, FILE, mapping=None).run()
    load_sheet(at, monkeypatch, PAGE, 'text/plain')
    assert at.session_state['file'] == FILE
    assert any('web page' in e.value and 'Anyone with the link' in e.value for e in at.error)


def test_a_published_link_is_read_from_its_published_csv(world, monkeypatch):
    import urllib.request
    asked = []
    monkeypatch.setattr(urllib.request, 'urlopen',
                        lambda url, timeout=None: asked.append(url) or Answer(two_files()[0][1], 'text/csv', 'Pub'))
    at = app(1, mapping=None).run()
    at.text_input(key='sheet_link').input('https://docs.google.com/spreadsheets/d/e/2PACX-INVENTED/pubhtml?gid=7')
    next(b for b in at.button if b.label == 'Load').click()
    at.run()
    assert asked == ['https://docs.google.com/spreadsheets/d/e/2PACX-INVENTED/pub?output=csv&gid=7']
    assert at.session_state['file'][1] == 'Pub.csv'


@pytest.mark.parametrize('code, says', [(403, 'Anyone with the link'), (404, 'no such sheet or tab')])
def test_a_refused_or_missing_sheet_is_told_apart(world, monkeypatch, code, says):
    import urllib.error
    import urllib.request

    def refuse(url, timeout=None):
        raise urllib.error.HTTPError(url, code, 'no', {}, None)
    monkeypatch.setattr(urllib.request, 'urlopen', refuse)
    at = app(1, FILE, mapping=None).run()
    at.text_input(key='sheet_link').input('https://docs.google.com/spreadsheets/d/INVENTED/edit#gid=0')
    next(b for b in at.button if b.label == 'Load').click()
    at.run()
    assert at.session_state['file'] == FILE
    assert any(says in e.value for e in at.error)


def test_files_loaded_earlier_are_named_after_a_visit_to_another_step(world):
    south, _ = two_files()
    at = app(1, mapping=None).run()
    at.file_uploader(key='uploads_widget').set_value([south]).run()
    loaded = at.session_state['file']
    at.session_state['mapping'] = MAPPING
    visit(at, 2, 1)
    assert not at.file_uploader[0].value and at.session_state['file'] == loaded  # empty uploader, file still loaded
    assert any(c.value.startswith(f'Files loaded earlier: {look.md_literal("south.csv")}') for c in at.caption)


def test_a_sheet_title_is_written_as_text_in_the_loaded_card(world, monkeypatch):
    """Review of #2098: a sheet's title, which whoever owns the sheet chooses, went into the card's Markdown as is."""
    south, _ = two_files()
    at = app(1, mapping=None).run()
    load_sheet(at, monkeypatch, south[1], sheet='INVENTED_a', title='$x$ and ![t](i.png)')
    card = next(m.value for m in at.markdown if 'comments ·' in m.value)
    assert '![' not in card and '$x$' not in card
