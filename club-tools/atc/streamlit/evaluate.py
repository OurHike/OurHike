"""Precision and recall of the classifier against labels a reviewer supplies.

usage:  python evaluate.py --export <export.xlsx> --labels <labels.csv> [<more.csv> ...] [--out out]
writes  out/evaluation.md

Each labels file is scored on its own, with the Stealth Camping tag rule on and off, because label sets are not the
same kind of evidence: a reviewer's hand labels, the app's step-4 download, or a reading of ATC's hidden rows. Any
CSV with a comment ID (or text) column and a 0/1 label column works; matched by comment ID, or by normalized text
when the file has no ID column. A label of "?" is left out of every count and reported separately.

Labels name comments that point to stealth sites, so a labels file is evidence about hikers' comments and stays on
this machine (state/ or anywhere gitignored), never in the repository.

The app's step-4 "Download labels" file mixes the reviewer's own labels with rows of source "kept in the hide list"
(#2097): the flags left ticked when a hide list was downloaded, which record the rules in force at that moment, read
or not. Scored against the rule set that made them, they agree by construction; when comparing rule sets, leave
them out or read the file per source.
"""
import argparse
import math
import os
import re

import numpy as np
import pandas as pd

import run_classifier

POSITIVE_GROUPS = ('Flagged',)
LABEL_COLS = ('label', 'stealth', 'is_stealth', 'stealth?', 'stealth site', 'y')
ID_COLS = ('comment_id', 'comment id', 'id')
TEXT_COLS = ('text', 'comment')


def norm_text(t):
    return re.sub(r'\s+', ' ', str(t)).strip().lower()


def read_labels(path):
    """Any CSV with an ID or text column and a 0/1 label column -> comment_id/text_key, label ('0','1','?')."""
    raw = pd.read_csv(path, dtype=str)
    cols = {c.lower().strip(): c for c in raw.columns}
    lc = next((cols[c] for c in LABEL_COLS if c in cols), None)
    if lc is None:
        raise ValueError(f'{path}: no label column (looked for {", ".join(LABEL_COLS)})')
    out = pd.DataFrame({'label': raw[lc].str.strip().str.lower().map(
        {'1': '1', 'true': '1', 'yes': '1', 'y': '1', 'stealth': '1',
         '0': '0', 'false': '0', 'no': '0', 'n': '0', 'not stealth': '0', '?': '?'}).fillna('?')})
    ic = next((cols[c] for c in ID_COLS if c in cols), None)
    tc = next((cols[c] for c in TEXT_COLS if c in cols), None)
    if ic is None and tc is None:
        raise ValueError(f'{path}: no comment ID or text column')
    out['comment_id'] = raw[ic] if ic else None
    out['text_key'] = raw[tc].map(norm_text) if tc else None
    return out


def attach(classified, labels):
    """Join labels to classified rows by ID, falling back to text. Returns (joined, unmatched count): the label rows
    that reached no comment. Counted on the label rows rather than as len(labels) - len(joined), which a repeated ID
    (one joined row for two label rows) or a text shared by several comments (several joined rows for one) skews,
    down to a negative count.

    A comment's text is normalized only when some label is left for the text fallback, and only for the comments no
    ID reached: step 4's labels all carry IDs, so it never needs the text. Rows joined by ID carry no text_key."""
    by_id = labels.dropna(subset=['comment_id']).drop_duplicates('comment_id', keep='last')
    j = classified.merge(by_id[['comment_id', 'label']], on='comment_id', how='inner')
    matched = labels.comment_id.isin(j.comment_id)
    rest = labels[~matched]
    if rest.text_key.notna().any():
        by_text = rest.dropna(subset=['text_key']).drop_duplicates('text_key', keep='last')
        left = classified[~classified.comment_id.isin(j.comment_id)]
        left = left.assign(text_key=left.text.map(norm_text))
        j2 = left.merge(by_text[['text_key', 'label']], on='text_key', how='inner')
        matched |= labels.text_key.isin(j2.text_key)
        j = pd.concat([j, j2])
    return j, int((~matched).sum())


def wilson(k, n, z=1.96):
    if n == 0:
        return (np.nan, np.nan)
    p = k / n
    d = 1 + z * z / n
    m = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0, m - h), min(1, m + h))


def score(joined, positive_groups=POSITIVE_GROUPS):
    j = joined[joined.label.isin(['0', '1'])]
    pred = j.group.isin(positive_groups)
    y = j.label.eq('1')
    tp, fp = int((pred & y).sum()), int((pred & ~y).sum())
    fn, tn = int((~pred & y).sum()), int((~pred & ~y).sum())
    return dict(n=len(j), unclear=int((~joined.label.isin(['0', '1'])).sum()), tp=tp, fp=fp, fn=fn, tn=tn,
                precision=tp / (tp + fp) if tp + fp else np.nan, recall=tp / (tp + fn) if tp + fn else np.nan,
                precision_ci=wilson(tp, tp + fp), recall_ci=wilson(tp, tp + fn))


def pct(x):
    return '–' if x is None or (isinstance(x, float) and np.isnan(x)) else f'{x:.1%}'


def line(name, s):
    return (f'| {name} | {s["n"]} | {s["tp"]} | {s["fp"]} | {s["fn"]} | {s["tn"]} | {pct(s["precision"])} '
            f'({pct(s["precision_ci"][0])}–{pct(s["precision_ci"][1])}) | {pct(s["recall"])} '
            f'({pct(s["recall_ci"][0])}–{pct(s["recall_ci"][1])}) | {s["unclear"]} |')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--export', required=True)
    ap.add_argument('--ourhike', default=None, help='OurHike download folder (default: the app\'s cache/ourhike)')
    ap.add_argument('--labels', nargs='+', required=True)
    ap.add_argument('--out', default='out')
    a = ap.parse_args()
    with_tag, *_ = run_classifier.run(a.export, a.ourhike, stealth_tag_rule=True)
    no_tag, *_ = run_classifier.run(a.export, a.ourhike, stealth_tag_rule=False)

    head = ('| Label set | n | TP | FP | FN | TN | Precision (95% CI) | Recall (95% CI) | "?" left out |\n'
            '|---|---|---|---|---|---|---|---|---|')
    rows, notes = [], []
    for path in a.labels:
        lab = read_labels(path)
        for rule, c in (('with the Stealth Camping tag rule', with_tag), ('text rules only (tag rule off)', no_tag)):
            j, unmatched = attach(c, lab)
            rows.append(line(f'{os.path.basename(path)}, {rule}', score(j)))
        if unmatched:
            notes.append(f'- {os.path.basename(path)}: {unmatched} label rows matched no comment in this export')

    vis = with_tag[with_tag.hidden.eq(0)]
    md = ['# Classifier evaluation\n',
          f'Export: `{os.path.basename(a.export)}`; rule set `{__import__("classifier").RULESET}`. '
          f'{len(vis):,} visible comments; {int(vis.group.eq("Flagged").sum())} flagged, '
          f'{int(vis.group.eq("Needs a look").sum())} need a look.\n',
          head, *rows, '', *notes]
    os.makedirs(a.out, exist_ok=True)
    with open(f'{a.out}/evaluation.md', 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(md) + '\n')
    print('\n'.join(md))


if __name__ == '__main__':
    main()
