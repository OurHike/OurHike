"""atc_export: reading a comment export and putting it in the classifier's shape, on invented rows only.

Every waypoint ID, comment ID, mile and comment text here is made up; only the column headers are ATC's.
"""
import datetime as dt
import io

import pandas as pd

import atc_export

TEXT = 'Hiker’s café – open late'  # a curly apostrophe, an accented letter and an en dash


def _csv(encoding):
    return f'Comment Id,Text\nc1,{TEXT}\n'.encode(encoding)


def test_read_any_reads_a_utf8_csv():
    assert atc_export.read_any(io.BytesIO(_csv('utf-8')), name='x.csv').Text.tolist() == [TEXT]


def test_read_any_drops_the_byte_order_mark_from_the_first_header():
    got = atc_export.read_any(io.BytesIO(_csv('utf-8-sig')), name='x.csv')
    assert list(got.columns) == ['Comment Id', 'Text'] and got.Text.tolist() == [TEXT]


def test_read_any_reads_the_cp1252_csv_excel_writes_on_windows():
    assert atc_export.read_any(io.BytesIO(_csv('cp1252')), name='x.csv').Text.tolist() == [TEXT]


def test_read_any_reads_a_csv_from_a_path(tmp_path):
    p = tmp_path / 'export.csv'
    p.write_bytes(_csv('cp1252'))
    assert atc_export.read_any(str(p)).Text.tolist() == [TEXT]


def test_read_any_still_reads_xlsx():
    buf = io.BytesIO()
    pd.DataFrame({'Comment Id': ['c1'], 'Text': [TEXT]}).to_excel(buf, index=False)
    buf.seek(0)
    assert atc_export.read_any(buf, name='x.xlsx').Text.tolist() == [TEXT]


def test_guess_mapping_prefers_fields_own_spelling_order_over_the_files_column_order():
    # 'Waypoint' and 'Trail Mile' sit left of the ATC spellings FIELDS lists first; the ATC ones still win
    got = atc_export.guess_mapping(['Waypoint', 'Waypoint ID', 'Text', 'Trail Mile', 'Trail Distance (miles)'])
    assert got['waypoint'] == ('Waypoint ID', 'Exact')
    assert got['mile'] == ('Trail Distance (miles)', 'Exact')
    assert got['text'] == ('Text', 'Exact')


def test_guess_mapping_reads_a_pandas_index_as_the_column_list():
    got = atc_export.guess_mapping(pd.Index(['Comment Id', 'Text', 'Notes']))
    assert got['comment_id'] == ('Comment Id', 'Exact') and got['text'] == ('Text', 'Exact')
    assert got['hidden'] == (None, 'Missing')


def test_a_temporary_id_finds_its_state_anywhere_on_the_trail():
    # invented temporary IDs; the old five-state list (NJ NY CT MA PA) found no state in the first two
    assert atc_export.parse_waypoint('TEMP2026_VA_Footbridge01') == ('VA', 'Temporary', None, True)
    assert atc_export.parse_waypoint('TEMP2026_ME_Washout02')[0] == 'ME'
    assert atc_export.parse_waypoint('TEMP2026_NY_Reroute01')[0] == 'NY'


def test_a_temporary_id_with_two_capitals_that_are_no_state_gets_no_state():
    assert atc_export.parse_waypoint('TEMP2026_ZZ_Reroute01')[0] == ''


def test_a_comment_excel_turned_into_a_date_reads_as_the_date_alone():
    # pandas 3.1's read_excel hands back datetime.datetime for such a cell, not pd.Timestamp
    assert atc_export._as_text(dt.datetime(2026, 6, 8)) == '2026-06-08'
    assert atc_export._as_text(pd.Timestamp('2026-06-08')) == '2026-06-08'
    assert atc_export._as_text(dt.date(2026, 6, 8)) == '2026-06-08'


def test_an_empty_cell_reads_as_no_text():
    assert [atc_export._as_text(v) for v in (None, float('nan'), pd.NaT)] == ['', '', '']
    assert atc_export._as_text('6-8 tents') == '6-8 tents'
