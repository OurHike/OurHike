"""atc_export: reading a comment export and putting it in the classifier's shape, on invented rows only.

Every waypoint ID, comment ID, mile and comment text here is made up; only the column headers are ATC's.
"""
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
