"""app_support's label store: state/labels.csv, and a reviewer's uploaded labels file. Every comment ID, waypoint,
text, note and date here is invented."""
import io
import os
import pathlib

import pandas as pd
import pytest

import app_support as A

STORED = pd.DataFrame({'comment_id': ['c1', 'c2'], 'label': ['1', '0'], 'source': ['reviewer (this session)'] * 2,
                       'labeled_on': ['2026-12-09', '2026-12-09'], 'waypoint': ['XX Shelter 01', 'XX Shelter 02'],
                       'text': ['Flat spot by the brook', 'Nice view'], 'note': ['', '']})


@pytest.fixture
def state(tmp_path, monkeypatch):
    """A scratch state/ folder in place of the app's own."""
    monkeypatch.setattr(A, 'STATE_DIR', str(tmp_path))
    monkeypatch.setattr(A, 'LABELS_PATH', str(tmp_path / 'labels.csv'))
    return tmp_path


def test_with_no_labels_file_there_are_no_labels_and_nothing_is_moved(state):
    lab, moved_to = A.read_saved_labels()
    assert lab.empty and list(lab.columns) == A.LABEL_COLS
    assert moved_to is None


def test_saved_labels_read_back_unchanged(state):
    A.save_labels(STORED)
    lab, moved_to = A.read_saved_labels()
    assert moved_to is None
    pd.testing.assert_frame_equal(lab.fillna(''), STORED)


def test_an_empty_labels_file_is_moved_aside_and_the_app_starts_with_no_labels(state):
    # Was pandas' EmptyDataError out of app.py's first line that reads the store, so the app did not start.
    (state / 'labels.csv').write_bytes(b'')
    assert A.load_saved_labels().empty
    assert not (state / 'labels.csv').exists()
    assert [p.name.startswith('labels.unreadable-') for p in state.iterdir()] == [True]


def test_a_labels_file_without_label_columns_is_moved_aside_with_its_contents_not_read_as_blank_labels(state):
    # A ';'-separated file, as Excel writes 'CSV' where the system's list separator is ';': read as one column, it used
    # to load as rows with no comment ID and no label, and the next save wrote those over the file.
    body = 'comment_id;label\nc1;1\n'
    (state / 'labels.csv').write_text(body)
    lab, moved_to = A.read_saved_labels()
    assert lab.empty
    assert pathlib.Path(moved_to).read_text() == body


def test_a_labels_file_excel_saved_as_cp1252_is_read(state):
    # Was UnicodeDecodeError on the curly apostrophe (0x92 in cp1252, not valid UTF-8).
    (state / 'labels.csv').write_bytes('comment_id,label,note\nc1,1,it’s past the brook\n'.encode('cp1252'))
    lab = A.load_saved_labels()
    assert lab[['comment_id', 'label', 'note']].values.tolist() == [['c1', '1', 'it’s past the brook']]
    assert os.listdir(state) == ['labels.csv']


def test_a_save_cut_short_leaves_the_last_complete_labels_file(state, monkeypatch):
    A.save_labels(STORED)
    before = (state / 'labels.csv').read_bytes()

    def write_half_then_fail(self, path, **kw):
        pathlib.Path(path).write_text('comment_id,lab')
        raise OSError('disk full')
    monkeypatch.setattr(pd.DataFrame, 'to_csv', write_half_then_fail)
    with pytest.raises(OSError):
        A.save_labels(STORED.iloc[:1])
    # Was a labels.csv holding 'comment_id,lab': save_labels wrote over the file in place.
    assert (state / 'labels.csv').read_bytes() == before
    assert os.listdir(state) == ['labels.csv']  # and the half-written file beside it is gone


# ------------------------------------------------------------------ uploads

CLASSIFIED = pd.DataFrame({'comment_id': ['c1', 'c2', 'c3', 'c4', 'c5'],
                           'waypoint': ['XX Shelter 01', 'XX Shelter 02', 'XX Shelter 03', 'XX Shelter 04',
                                        'XX Shelter 05'],
                           'text': ['Flat spot by the brook', 'Nice view', 'Same words twice', 'Same words twice',
                                    'Water low']})


def upload(text, encoding='utf-8', name='my_labels.csv'):
    """What st.file_uploader hands app.py: a bytes buffer carrying the file's name."""
    f = io.BytesIO(text.encode(encoding))
    f.name = name
    return f


def test_an_upload_with_no_label_column_is_a_value_error_naming_the_file_and_writes_nothing(state):
    # Was a ValueError naming state/_upload.csv, with that copy of the upload left behind in state/.
    with pytest.raises(ValueError, match=r'^my_labels\.csv: no label column'):
        A.labels_from_upload(upload('comment_id,verdict\nc1,1\n'), CLASSIFIED)
    assert os.listdir(state) == []


def test_an_empty_upload_is_a_value_error_naming_the_file(state):
    with pytest.raises(ValueError, match=r'^my_labels\.csv: '):
        A.labels_from_upload(upload(''), CLASSIFIED)


def test_an_upload_excel_saved_as_cp1252_is_read(state):
    # Was UnicodeDecodeError on the curly apostrophe.
    new, unmatched = A.labels_from_upload(upload('comment_id,label,note\nc1,1,it’s past the brook\n', 'cp1252'),
                                          CLASSIFIED)
    assert new[['comment_id', 'label']].values.tolist() == [['c1', '1']]
    assert unmatched == 0
    assert os.listdir(state) == []


def by_comment(new, col):
    return dict(zip(new.comment_id, new[col]))


def test_each_comment_takes_the_source_of_the_uploaded_row_it_matched_in_a_reordered_file(state):
    # Was c1 <- c5's row, c3 <- c1's, c5 <- c3's: the sources were taken by position in attach's output.
    new, _ = A.labels_from_upload(upload('comment_id,label,source\nc5,1,source E\nc1,0,source A\nc3,1,source C\n'),
                                  CLASSIFIED)
    assert by_comment(new, 'source') == {'c1': 'source A', 'c3': 'source C', 'c5': 'source E'}
    assert by_comment(new, 'label') == {'c1': '0', 'c3': '1', 'c5': '1'}


def test_a_row_matched_by_its_text_takes_its_own_source(state):
    # Was the first ID-matched row's source.
    new, _ = A.labels_from_upload(upload('comment_id,text,label,source\nc2,Nice view,1,source B\n'
                                         ',Water low,0,source W\n'), CLASSIFIED)
    assert by_comment(new, 'source') == {'c2': 'source B', 'c5': 'source W'}


def test_an_uploaded_row_keeps_its_own_date_and_note_and_an_undated_one_is_left_blank_not_today(state):
    # Was today's date and a blank note on every row.
    new, _ = A.labels_from_upload(upload('comment_id,label,labeled_on,note\nc1,1,2026-10-01,first pass\nc2,0,,\n'),
                                  CLASSIFIED)
    assert by_comment(new, 'labeled_on') == {'c1': '2026-10-01', 'c2': ''}
    assert by_comment(new, 'note') == {'c1': 'first pass', 'c2': ''}
    assert by_comment(new, 'source') == {'c1': 'reviewer (uploaded)', 'c2': 'reviewer (uploaded)'}


# STORED holds c1 = '1', labeled 2026-12-09; each upload says c1 = '0' on a different date
@pytest.mark.parametrize('file_date, c1_label, c1_date, kept_out', [
    ('2026-10-01', '1', '2026-12-09', 1),  # older than the stored label: the stored one stays
    ('', '1', '2026-12-09', 1),            # undated: counts as older than any dated label
    ('12/10/2026', '1', '2026-12-09', 1),  # not YYYY-MM-DD: read as undated
    ('2026-12-09', '0', '2026-12-09', 0),  # the same day: the upload, the later act, wins
    ('2026-12-10', '0', '2026-12-10', 0),  # later: the upload wins
])
def test_an_upload_replaces_a_stored_label_only_when_it_is_dated_the_same_day_or_later(state, file_date, c1_label,
                                                                                      c1_date, kept_out):
    # Was the upload replacing the stored label whatever its date (app.py merged it with merge_labels), and the
    # result dated today.
    new, _ = A.labels_from_upload(upload(f'comment_id,label,labeled_on\nc1,0,{file_date}\nc3,1,\n'), CLASSIFIED)
    merged, n_kept_out = A.merge_upload(STORED, new)
    assert by_comment(merged, 'label') == {'c1': c1_label, 'c2': '0', 'c3': '1'}  # c3 had no label: added
    assert by_comment(merged, 'labeled_on')['c1'] == c1_date
    assert n_kept_out == kept_out


def test_an_undated_upload_still_replaces_an_undated_stored_label():
    stored = STORED.assign(labeled_on='')
    new = STORED.iloc[:1].assign(label='0', labeled_on='')
    merged, kept_out = A.merge_upload(stored, new)
    assert by_comment(merged, 'label') == {'c1': '0', 'c2': '0'}
    assert kept_out == 0


def test_a_click_on_step_3_replaces_a_stored_label_whatever_its_date():
    clicked = STORED.iloc[:1].assign(label='0', labeled_on='2026-01-01')
    assert by_comment(A.merge_labels(STORED, clicked), 'label') == {'c1': '0', 'c2': '0'}
