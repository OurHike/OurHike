"""atc_export: reading a comment export and putting it in the classifier's shape, on invented rows only.

Every waypoint ID, comment ID, mile and comment text here is made up; only the column headers are ATC's.
"""
import datetime as dt
import io
import zipfile

import pandas as pd
import pytest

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


def _mapped(raw, **cols):
    """apply_mapping on raw with only the given fields mapped (field=column)."""
    mapping = {f: (None, 'Missing') for f in atc_export.FIELDS}
    mapping.update({f: (c, 'Chosen') for f, c in cols.items()})
    return atc_export.apply_mapping(raw, mapping)


def _csv_frame(text):
    return atc_export.read_any(io.BytesIO(text.encode()), name='x.csv')


def test_a_hidden_column_written_as_words_reads_true_and_yes_as_hidden():
    raw = _csv_frame('Text,Hidden\na,1\nb,0\nc,TRUE\nd,Yes\ne,x\nf,no\ng,\nh,FALSE\n')
    assert _mapped(raw, text='Text', hidden='Hidden').hidden.tolist() == [1, 0, 1, 1, 1, 0, 0, 0]


def test_a_hidden_word_that_says_neither_is_not_hidden_and_a_data_check_counts_it():
    raw = _csv_frame('Text,Hidden\na,1\nb,pending\nc,no\nd,N/A\ne,maybe\n')  # N/A is blank to read_csv
    d = _mapped(raw, text='Text', hidden='Hidden')
    assert d.hidden.tolist() == [1, 0, 0, 0, 0]
    assert d.hidden_unread.tolist() == [False, True, False, False, True]
    _, checks = atc_export.data_checks(d)
    odd = next(ch for ch in checks if 'Hidden values' in ch['name'])
    assert odd['name'] == '2 Hidden values could not be read' and odd['level'] == 'WARNING'
    assert odd['rows'].text.tolist() == ['b', 'e']


def test_a_hidden_column_of_excel_booleans_reads_as_0_and_1():
    raw = pd.DataFrame({'Text': ['a', 'b', 'c'], 'Hidden': [True, False, None]})
    assert _mapped(raw, text='Text', hidden='Hidden').hidden.tolist() == [1, 0, 0]


def test_a_csv_date_saved_as_an_excel_day_number_reads_as_that_day():
    raw = _csv_frame('Text,Date Written\na,46023\nb,45658.5\nc,2026-03-04\n')
    got = _mapped(raw, text='Text', date='Date Written')
    assert [str(v.date()) for v in got.date] == ['2026-01-01', '2025-01-01', '2026-03-04']
    assert not got.date_unread.any()


def test_an_unreadable_date_is_no_date_and_a_data_check_counts_it():
    raw = _csv_frame('Text,Date Written\na,2026-03-04\nb,sometime in May\nc,\nd,12\n')
    d = _mapped(raw, text='Text', date='Date Written')
    assert d.date.isna().tolist() == [False, True, True, True]
    assert d.date_unread.tolist() == [False, True, False, True]  # a blank cell is no date, not an unreadable one
    _, checks = atc_export.data_checks(d)
    bad = next(ch for ch in checks if 'could not be read' in ch['name'])
    assert bad['name'] == '2 dates could not be read' and bad['level'] == 'WARNING'
    assert bad['rows'].text.tolist() == ['b', 'd']


def test_readable_dates_add_no_check():
    raw = _csv_frame('Text,Date Written\na,2026-03-04\nb,03/05/2026\n')
    _, checks = atc_export.data_checks(_mapped(raw, text='Text', date='Date Written'))
    assert not any('could not be read' in ch['name'] for ch in checks)


def test_a_header_only_file_passes_the_data_checks_with_no_rows():
    raw = _csv_frame('Comment Id,Text,Waypoint ID,Trail Distance (miles),Date Written\n')
    d = atc_export.apply_mapping(raw, atc_export.guess_mapping(raw.columns))
    clean, checks = atc_export.data_checks(d)
    assert len(clean) == 0 and len(checks) == 5
    assert atc_export.normalize_miles(clean)[0].empty


def test_the_no_mile_check_names_no_types_when_every_row_has_a_mile():
    raw = pd.DataFrame({'Text': ['a', 'b'], 'Waypoint ID': ['XX Shelter 01', 'XX Campsite 02'],
                        'Trail Distance (miles)': [1.0, 2.0]})
    _, checks = atc_export.data_checks(_mapped(raw, text='Text', waypoint='Waypoint ID', mile='Trail Distance (miles)'))
    nomile = next(ch for ch in checks if 'without a trail mile' in ch['name'])
    assert nomile['level'] == 'PASS' and nomile['detail'].startswith('Town-type waypoints')


def test_numeric_comment_ids_read_as_whole_numbers_and_a_blank_one_still_gets_an_id():
    raw = _csv_frame('Comment Id,Text\n1234567,first\n,second\n7654321,third\n')
    assert raw['Comment Id'].dtype == float  # the blank makes pandas read the column as floats
    ids = _mapped(raw, text='Text', comment_id='Comment Id').comment_id.tolist()
    assert ids[0] == '1234567' and ids[2] == '7654321'
    assert isinstance(ids[1], str) and ids[1].startswith('text-')


def test_without_an_id_column_a_comment_keeps_its_id_when_the_rows_are_reordered():
    raw = pd.DataFrame({'Waypoint ID': ['XX Shelter 01', 'XX Shelter 01', 'XX Campsite 02', 'XX Town 03'],
                        'Text': ['water low', 'tent pads full', 'water low', 'shuttle ran late']})
    first = _mapped(raw, text='Text', waypoint='Waypoint ID')
    again = _mapped(raw.iloc[::-1].reset_index(drop=True), text='Text', waypoint='Waypoint ID')

    def by_content(d):
        return dict(zip(zip(d.waypoint, d.text), d.comment_id))
    assert by_content(first) == by_content(again)
    assert first.comment_id.is_unique  # the same text at two waypoints is two comments
    assert not any(i.startswith('row-') for i in first.comment_id)


def test_without_an_id_column_a_repeated_comment_gets_a_numbered_id_and_is_kept():
    raw = pd.DataFrame({'Waypoint ID': ['XX Shelter 01'] * 3, 'Text': ['water low', 'water low', 'bear box']})
    d = _mapped(raw, text='Text', waypoint='Waypoint ID')
    a, b, _ = d.comment_id.tolist()
    assert b == a + '-2'
    clean, checks = atc_export.data_checks(d)
    assert len(clean) == 3 and checks[1]['level'] == 'PASS'


def _dated(rows):
    """An invented export frame, mapped, from (waypoint or None, ISO date, mile) rows."""
    raw = pd.DataFrame({'Waypoint ID': [w for w, _, _ in rows], 'Date Written': [t for _, t, _ in rows],
                        'Trail Distance (miles)': [m for _, _, m in rows], 'Text': [f'c{i}' for i in range(len(rows))]})
    return _mapped(raw, text='Text', waypoint='Waypoint ID', date='Date Written', mile='Trail Distance (miles)')


def test_without_a_waypoint_column_each_newest_year_comment_keeps_its_own_mile():
    d = _dated([(None, '2026-05-01', m) for m in (10.0, 12.5, 15.0, 15.0)] + [(None, '2025-05-01', 11.0)])
    out, report = atc_export.normalize_miles(d)
    assert out.mile.tolist() == [10.0, 12.5, 15.0, 15.0, 11.0]
    # 2025 shares no waypoint with 2026, so its miles stay on its own edition, and step 2 says so
    assert report == {'reference_year': 2026, 2025: {'waypoints_in_both': 0, 'skipped': True}}


TEN = [(f'XX Shelter {i:02d}', 100.0 + 3 * i) for i in range(10)]  # invented waypoints and their 2025 miles


def _two_editions(extra=()):
    """Every waypoint in TEN with a 2025 comment and a 2026 comment 0.5 mi further on, plus extra rows."""
    return _dated([(w, '2025-06-01', m) for w, m in TEN] + [(w, '2026-06-01', m + 0.5) for w, m in TEN] + list(extra))


def test_older_comments_move_onto_the_newest_edition():
    out, report = atc_export.normalize_miles(_two_editions())
    assert report['reference_year'] == 2026 and report[2025]['waypoints_in_both'] == 10
    assert out.mile.tolist() == [m + 0.5 for _, m in TEN] * 2


def test_the_first_comment_of_a_new_year_does_not_move_every_other_comment():
    w, m = TEN[0]
    out, report = atc_export.normalize_miles(_two_editions([(w, '2027-01-05', m + 1.5)]))
    assert report['reference_year'] == 2026 and 2025 in report
    assert out.mile.tolist()[:20] == [m + 0.5 for _, m in TEN] * 2
    assert out.mile.iloc[20] == m + 1.5  # one waypoint shared with 2026, 3 needed: it keeps its own mile


def test_a_new_year_moves_onto_the_older_edition_until_it_covers_half_the_waypoints():
    four = [(w, '2027-03-01', m + 1.0) for w, m in TEN[:4]]  # 4 of 10 waypoints: 2026 stays the reference
    out, report = atc_export.normalize_miles(_two_editions(four))
    assert report['reference_year'] == 2026 and report[2027]['waypoints_in_both'] == 4
    assert out.mile.iloc[20:].tolist() == [m + 0.5 for _, m in TEN[:4]]
    five = [(w, '2027-03-01', m + 1.0) for w, m in TEN[:5]]  # 5 of 10: 2027 becomes the reference
    out, report = atc_export.normalize_miles(_two_editions(five))
    assert report['reference_year'] == 2027 and report[2026]['waypoints_in_both'] == 5
    assert out.mile.iloc[:5].tolist() == [m + 1.0 for _, m in TEN[:5]]


def test_rows_with_a_blank_id_get_an_id_and_are_not_counted_as_duplicates():
    raw = pd.DataFrame({'Comment Id': ['c1', None, ' ', 'c1'], 'Text': ['a', 'b', 'c', 'a again']})
    clean, checks = atc_export.data_checks(_mapped(raw, text='Text', comment_id='Comment Id'))
    assert checks[1]['name'] == '1 duplicate comment IDs' and len(clean) == 3
    assert clean.comment_id.notna().all() and clean.comment_id.is_unique


def test_a_year_sharing_too_few_waypoints_is_reported_as_kept_on_its_own_edition():
    w, m = TEN[0]
    _, report = atc_export.normalize_miles(_two_editions([(w, '2027-01-05', m + 1.5)]))
    assert report[2027] == {'waypoints_in_both': 1, 'skipped': True}  # step 2 says so, and reads no median_shift


def _xlsx(frame):
    buf = io.BytesIO()
    frame.to_excel(buf, index=False)
    return buf.getvalue()


def _two_files():
    a = pd.DataFrame({'Comment Id': ['a1', 'a2'], 'Text': ['one', 'two'], 'Waypoint ID': ['NJ Shelter 91', 'NJ Road 92'],
                      'Trail Distance (miles)': [1300.0, 1301.5], 'Date Written': ['2026-05-01', '2026-06-02']})
    b = pd.DataFrame({'Comment Id': ['b1'], 'Text': ['three'], 'Waypoint ID': ['NY Spring 93'],
                      'Trail Distance (miles)': [1400.2], 'Date Written': ['2025-07-03'], 'Category': ['Water']})
    return a, b


def test_a_bundle_is_the_same_bytes_whatever_order_its_files_come_in():
    files = [('b.csv', b'Text\nx\n'), ('a.csv', b'Text\ny\n')]
    assert atc_export.bundle(files) == atc_export.bundle(files[::-1])


def test_a_bundle_reads_back_as_one_export_with_each_row_s_file():
    a, b = _two_files()
    raw = atc_export.read_any(io.BytesIO(atc_export.bundle([('nj.xlsx', _xlsx(a)), ('ny.csv', b.to_csv(index=False).encode())])),
                              name='2 files.zip')
    assert raw['Comment Id'].tolist() == ['a1', 'a2', 'b1']
    assert raw[atc_export.SOURCE_COL].tolist() == ['nj.xlsx', 'nj.xlsx', 'ny.csv']
    assert raw.Category.isna().tolist() == [True, True, False]  # a column one file lacks is blank on its rows
    assert raw.attrs['columns_by_file']['nj.xlsx'] == list(a.columns)


def test_a_zip_of_exports_leaves_out_folders_mac_copies_and_other_files(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('exports/', b'')
        z.writestr('exports/nj.csv', b'Comment Id,Text\nc1,hello\n')
        z.writestr('__MACOSX/exports/._nj.csv', b'\x00\x05')
        z.writestr('exports/._ny.csv', b'\x00\x05')
        z.writestr('readme.txt', b'not an export')
    p = tmp_path / 'farout.zip'
    p.write_bytes(buf.getvalue())
    raw = atc_export.read_any(str(p))  # one export in it, so it is that export, and readme.txt is named
    assert raw['Comment Id'].tolist() == ['c1'] and atc_export.SOURCE_COL not in raw.columns
    assert raw.attrs['left_out'] == ['readme.txt']


def test_a_zip_with_no_export_in_it_is_an_error_not_an_empty_table():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('readme.txt', b'nothing here')
    with pytest.raises(ValueError, match='no CSV or Excel'):
        atc_export.read_any(io.BytesIO(buf.getvalue()), name='farout.zip')


def test_each_comment_keeps_its_file_and_a_single_file_gains_no_column():
    a, b = _two_files()
    raw = atc_export.read_bundle(atc_export.bundle([('nj.xlsx', _xlsx(a)), ('ny.xlsx', _xlsx(b))]))
    d = atc_export.apply_mapping(raw, atc_export.guess_mapping([c for c in raw.columns if c != atc_export.SOURCE_COL]))
    assert d.source_file.tolist() == ['nj.xlsx', 'nj.xlsx', 'ny.xlsx']
    one = atc_export.apply_mapping(a, atc_export.guess_mapping(a.columns))
    assert 'source_file' not in one.columns


def test_the_bundle_summary_gives_each_file_s_comments_states_miles_dates_and_missing_columns():
    a, b = _two_files()
    raw = atc_export.read_bundle(atc_export.bundle([('nj.xlsx', _xlsx(a)), ('ny.xlsx', _xlsx(b))]))
    s = atc_export.bundle_summary(raw, atc_export.guess_mapping([c for c in raw.columns if c != atc_export.SOURCE_COL]))
    assert s.loc['nj.xlsx'].to_dict() == {'Comments': 2, 'States': 'NJ', 'FarOut miles': '1,300.0 – 1,301.5',
                                          'Written': 'May 2026 – Jun 2026', 'Missing columns': 'Category'}
    assert s.loc['ny.xlsx'].to_dict() == {'Comments': 1, 'States': 'NY', 'FarOut miles': '1,400.2 – 1,400.2',
                                          'Written': 'Jul 2025 – Jul 2025', 'Missing columns': ''}



def _zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for name, data in entries:
            z.writestr(name, data)
    return buf.getvalue()


def test_a_zip_among_the_uploads_is_opened_and_one_inside_it_too():
    inner = _zip([('deep/c.csv', b'Comment Id,Text\nc1,three\n')])
    outer = _zip([('b.csv', b'Comment Id,Text\nb1,two\n'), ('more.zip', inner)])
    raw = atc_export.read_bundle(atc_export.bundle([('a.csv', b'Comment Id,Text\na1,one\n'), ('batch.zip', outer)]))
    assert raw[atc_export.SOURCE_COL].tolist() == ['a.csv', 'b.csv', 'c.csv']


def test_two_files_of_one_name_keep_both_and_are_told_apart():
    raw = atc_export.read_bundle(atc_export.bundle([('export.csv', b'Comment Id,Text\na1,one\n'),
                                                    ('export.csv', b'Comment Id,Text\nb1,two\n')]))
    assert sorted(raw['Comment Id']) == ['a1', 'b1']
    assert sorted(raw[atc_export.SOURCE_COL]) == ['export (2).csv', 'export.csv']


def test_files_that_spell_a_header_differently_line_up():
    raw = atc_export.read_bundle(atc_export.bundle([('a.csv', b'Comment Id,Text\nc1,one\n'),
                                                    ('b.csv', b'Comment ID,Text\nc2,two\n')]))
    assert raw['Comment Id'].tolist() == ['c1', 'c2'] and 'Comment ID' not in raw.columns


def test_a_file_that_will_not_read_is_named_and_lock_files_and_empty_files_are_left_out():
    bad = atc_export.bundle([('a.csv', b'Comment Id,Text\nc1,one\n'), ('broken.xlsx', b'not a spreadsheet')])
    with pytest.raises(ValueError, match='broken.xlsx'):
        atc_export.read_bundle(bad)
    raw = atc_export.read_bundle(_zip([('a.csv', b'Comment Id,Text\nc1,one\n'), ('~$a.xlsx', b'lock'),
                                       ('b.csv', b''), ('old.xls', b'x'), ('c.csv', b'Comment Id,Text\nc2,two\n')]))
    assert raw['Comment Id'].tolist() == ['c1', 'c2']
    assert raw.attrs['left_out'] == ['b.csv (empty)', 'old.xls']


def test_a_zip_of_one_export_is_that_export():
    raw = atc_export.read_bundle(_zip([('only.csv', b'Comment Id,Text\nc1,one\n')]))
    assert atc_export.SOURCE_COL not in raw.columns and not atc_export.is_bundle(raw)


def test_a_file_with_headers_and_no_rows_is_in_the_summary_with_none():
    raw = atc_export.read_bundle(atc_export.bundle([('a.csv', b'Comment Id,Text\nc1,one\n'),
                                                    ('b.csv', b'Comment Id,Text\n')]))
    s = atc_export.bundle_summary(raw, atc_export.guess_mapping(['Comment Id', 'Text']))
    assert s.Comments.to_dict() == {'a.csv': 1, 'b.csv': 0}


def test_one_comment_in_two_files_with_no_ids_is_one_comment():
    raw = atc_export.read_bundle(atc_export.bundle([('a.csv', b'Text,Waypoint ID\nsame words,NJ Road 92\n'),
                                                    ('b.csv', b'Text,Waypoint ID\nsame words,NJ Road 92\n')]))
    d = atc_export.apply_mapping(raw, atc_export.guess_mapping(['Text', 'Waypoint ID']))
    assert d.comment_id.nunique() == 1
    clean, _ = atc_export.data_checks(d)
    assert len(clean) == 1


def test_on_a_date_tie_the_hidden_copy_of_a_comment_is_kept():
    """The same comment in two exports carries one date; ATC hiding it between them is the newer news."""
    raw = atc_export.read_bundle(atc_export.bundle([
        ('a.csv', b'Comment Id,Text,Date Written,Hidden\nc1,one,2026-05-01,0\n'),
        ('b.csv', b'Comment Id,Text,Date Written,Hidden\nc1,one,2026-05-01,1\n')]))
    clean, _ = atc_export.data_checks(atc_export.apply_mapping(raw, atc_export.guess_mapping(
        ['Comment Id', 'Text', 'Date Written', 'Hidden'])))
    assert clean.hidden.tolist() == [1] and clean.source_file.tolist() == ['b.csv']
