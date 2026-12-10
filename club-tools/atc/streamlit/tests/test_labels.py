"""app_support's label store: state/labels.csv, and a reviewer's uploaded labels file. Every comment ID, waypoint,
text, note and date here is invented."""
import io
import os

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
    assert open(moved_to).read() == body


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
        open(path, 'w').write('comment_id,lab')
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
