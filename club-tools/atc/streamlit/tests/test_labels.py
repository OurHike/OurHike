"""app_support's label store: state/labels.csv, and a reviewer's uploaded labels file. Every comment ID, waypoint,
text, note and date here is invented."""
import io
import os
import pathlib
import threading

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


def test_two_tabs_that_each_save_their_own_correction_keep_both(state):
    # Two browser tabs read STORED at start; each changes a different comment and saves only that one. Was the second
    # save writing its tab's whole frame, so the first tab's c2 = '1' went back to the '0' it read at start.
    A.save_labels(STORED)
    tab_1 = STORED.assign(label=['1', '1'])  # changed c2
    tab_2 = STORED.assign(label=['0', '0'])  # changed c1
    A.save_labels(tab_1, ['c2'])
    seen_by_tab_2 = A.save_labels(tab_2, ['c1'])
    assert by_comment(A.load_saved_labels(), 'label') == {'c1': '0', 'c2': '1'}
    assert by_comment(seen_by_tab_2, 'label') == {'c1': '0', 'c2': '1'}  # tab 2 now holds tab 1's correction too
    assert os.listdir(state) == ['labels.csv']


def test_a_tab_that_saves_while_another_tab_is_saving_waits_and_keeps_both_corrections(state, monkeypatch):
    # Tab 1's save has read the store and not yet written it when tab 2 saves. Without save_labels' lock tab 2 read
    # the same store, wrote c1 = '0', and tab 1's write then put c1 back to the '1' it had read.
    A.save_labels(STORED)
    tab_1_has_read, release_tab_1 = threading.Event(), threading.Event()
    read = A.read_saved_labels

    def tab_1_pauses_after_reading():
        out = read()
        if threading.current_thread().name == 'tab 1':
            tab_1_has_read.set()
            release_tab_1.wait(5)
        return out
    monkeypatch.setattr(A, 'read_saved_labels', tab_1_pauses_after_reading)
    tab_1 = threading.Thread(target=A.save_labels, args=(STORED.assign(label=['1', '1']), ['c2']), name='tab 1')
    tab_2 = threading.Thread(target=A.save_labels, args=(STORED.assign(label=['0', '0']), ['c1']), name='tab 2')
    tab_1.start()
    assert tab_1_has_read.wait(5)
    tab_2.start()
    tab_2.join(0.5)  # unlocked, tab 2 reads and writes in this time; locked, it waits for tab 1, which still waits here
    release_tab_1.set()
    tab_1.join(5)
    tab_2.join(5)
    assert by_comment(A.load_saved_labels(), 'label') == {'c1': '0', 'c2': '1'}


def test_a_save_of_some_comments_still_writes_the_rest_of_the_tabs_labels_when_no_store_is_on_disk(state):
    # A store that is not there (first run, or deleted) is nothing to merge onto: the tab's other labels are written
    # too, as a save of the whole frame would write them, not only the changed comment.
    A.save_labels(STORED, ['c1'])
    assert by_comment(A.load_saved_labels(), 'label') == {'c1': '1', 'c2': '0'}


def test_a_save_of_some_comments_sets_an_unreadable_store_aside_rather_than_write_over_it(state):
    body = 'comment_id;label\nc1;1\n'
    (state / 'labels.csv').write_text(body)
    A.save_labels(STORED.assign(label=['0', '0']), ['c1'])
    assert by_comment(A.load_saved_labels(), 'label') == {'c1': '0', 'c2': '0'}
    aside = [p for p in state.iterdir() if p.name.startswith('labels.unreadable-')]
    assert [p.read_text() for p in aside] == [body]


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
