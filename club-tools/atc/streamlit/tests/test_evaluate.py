"""evaluate.attach: joining a reviewer's labels to classified comments. Every ID and comment here is invented."""
import pandas as pd

import evaluate

CLASSIFIED = pd.DataFrame({'comment_id': ['c1', 'c2', 'c3', 'c4'],
                           'text': ['Flat spot by the brook', 'Same words twice', 'Same words twice', 'Nice view'],
                           'group': ['Flagged', 'Not flagged', 'Not flagged', 'Not flagged']})


def labels(rows):
    return pd.DataFrame(rows, columns=['comment_id', 'text_key', 'label'])


def test_a_repeated_label_id_counts_once_as_matched_and_the_unknown_id_as_unmatched():
    # Was 3 label rows - 1 joined row = 2.
    _, unmatched = evaluate.attach(CLASSIFIED, labels([('c1', None, '1'), ('c1', None, '0'), ('zz', None, '1')]))
    assert unmatched == 1


def test_a_text_label_that_matches_two_comments_does_not_hide_an_unmatched_row():
    # Was 2 label rows - 2 joined rows = 0: the miss was hidden.
    lab = labels([(None, evaluate.norm_text('Same words  twice'), '0'), (None, 'no such comment', '1')])
    j, unmatched = evaluate.attach(CLASSIFIED, lab)
    assert sorted(j.comment_id) == ['c2', 'c3']
    assert unmatched == 1


def test_a_text_label_that_matches_two_comments_is_not_a_negative_count():
    # Was 1 label row - 2 joined rows = -1, which step 4 printed as '-1 matched no comment'.
    _, unmatched = evaluate.attach(CLASSIFIED, labels([(None, 'same words twice', '0')]))
    assert unmatched == 0


def test_a_label_whose_id_is_unknown_still_matches_by_its_text():
    _, unmatched = evaluate.attach(CLASSIFIED, labels([('zz', 'nice view', '0')]))
    assert unmatched == 0


def test_labels_that_all_match_by_id_never_normalize_a_comments_text(monkeypatch):
    # attach normalized every comment's text before the ID join, though step 4's labels all carry IDs and never
    # reach the text fallback: 34 ms of 43 ms per call on the sample export (measured 2026-12-10).
    real, seen = evaluate.norm_text, []
    monkeypatch.setattr(evaluate, 'norm_text', lambda t: seen.append(t) or real(t))
    j, unmatched = evaluate.attach(CLASSIFIED, labels([('c1', None, '1'), ('c4', None, '0')]))
    assert sorted(j.comment_id) == ['c1', 'c4'] and unmatched == 0
    assert seen == []


def test_the_text_fallback_normalizes_only_the_comments_no_id_reached(monkeypatch):
    real, seen = evaluate.norm_text, []
    monkeypatch.setattr(evaluate, 'norm_text', lambda t: seen.append(t) or real(t))
    j, unmatched = evaluate.attach(CLASSIFIED, labels([('c1', None, '1'), (None, 'nice view', '0')]))
    assert sorted(j.comment_id) == ['c1', 'c4'] and unmatched == 0
    assert sorted(seen) == ['Nice view', 'Same words twice', 'Same words twice']
