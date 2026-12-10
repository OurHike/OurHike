"""Precision and recall of the classifier against whatever labels exist.

usage:  python evaluate.py --export inputs/AT07NJNYCT.xlsx [--labels hand_labels.csv ...]
writes  out/evaluation.md

Three label sets, kept apart because they are not the same kind of evidence:

1. ATC's hidden rows (reference/labels_atc_hidden.csv). ATC hid 77 comments (after de-duplication);
   26 of them read as stealth sites (17 tagged "Stealth Camping", 9 more by their text) and 51 were
   hidden for language, spam or business reasons. Which of the 77 are "stealth" is Claude's reading,
   2026-12-10, not ATC's: ATC records only that a row was hidden, not why.
2. Claude's reading (reference/labels_claude_reading.csv): every flagged comment plus a random sample
   of 60 not-flagged camping-related ones (seed 7), read once by Claude, 2026-12-10. Precision from it
   is a census of the flagged set; recall from it rests on a 60-row sample and carries a wide interval.
   It is not a reviewer label and should be replaced by one.
3. Hand labels passed with --labels: the October set of 80 (not attached to this session, so not
   scored here yet), or anything a reviewer downloads from the app's step 4. Matched by comment ID, or
   by normalized text when the file has no ID column.

A label of "?" is left out of every count and reported separately.
"""
import argparse, math, os, re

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
    """Join labels to classified rows by ID, falling back to text. Returns (joined, unmatched count)."""
    c = classified.copy()
    c['text_key'] = c.text.map(norm_text)
    by_id = labels.dropna(subset=['comment_id']).drop_duplicates('comment_id', keep='last')
    j = c.merge(by_id[['comment_id', 'label']], on='comment_id', how='inner')
    rest = labels[~labels.comment_id.isin(j.comment_id)]
    if rest.text_key.notna().any():
        by_text = rest.dropna(subset=['text_key']).drop_duplicates('text_key', keep='last')
        j2 = c[~c.comment_id.isin(j.comment_id)].merge(by_text[['text_key', 'label']], on='text_key', how='inner')
        j = pd.concat([j, j2])
    return j, len(labels) - len(j)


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


def sampled_recall(classified, joined):
    """Recall from Claude's reading: flagged positives are a census; misses are scaled up from the
    not-flagged sample to the whole not-flagged camping-related pool."""
    vis = classified[classified.hidden.eq(0)]
    pool = vis[vis.camping_related & ~vis.group.isin(POSITIVE_GROUPS)]
    s = joined[joined.comment_id.isin(pool.comment_id) & joined.label.isin(['0', '1'])]
    k, n = int(s.label.eq('1').sum()), len(s)
    flagged_tp = int((joined.group.isin(POSITIVE_GROUPS) & joined.label.eq('1')).sum())
    lo, hi = wilson(k, n)
    est = lambda r: flagged_tp / (flagged_tp + r * len(pool))
    return dict(pool=len(pool), sample=n, sample_pos=k, flagged_tp=flagged_tp,
                misses_est=round(k / n * len(pool)) if n else np.nan,
                recall=est(k / n) if n else np.nan, recall_lo=est(hi) if n else np.nan, recall_hi=est(lo) if n else np.nan)


def pct(x):
    return '–' if x is None or (isinstance(x, float) and np.isnan(x)) else f'{x:.1%}'


def line(name, s):
    return (f'| {name} | {s["n"]} | {s["tp"]} | {s["fp"]} | {s["fn"]} | {s["tn"]} | {pct(s["precision"])} '
            f'({pct(s["precision_ci"][0])}–{pct(s["precision_ci"][1])}) | {pct(s["recall"])} '
            f'({pct(s["recall_ci"][0])}–{pct(s["recall_ci"][1])}) | {s["unclear"]} |')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--export', required=True)
    ap.add_argument('--reference', default='reference')
    ap.add_argument('--labels', nargs='*', default=[])
    ap.add_argument('--out', default='out')
    a = ap.parse_args()
    with_tag, *_ = run_classifier.run(a.export, a.reference, stealth_tag_rule=True)
    no_tag, *_ = run_classifier.run(a.export, a.reference, stealth_tag_rule=False)

    head = ('| Label set | n | TP | FP | FN | TN | Precision (95% CI) | Recall (95% CI) | "?" left out |\n'
            '|---|---|---|---|---|---|---|---|---|')
    rows, notes = [], []
    hidden = read_labels(f'{a.reference}/labels_atc_hidden.csv')
    for name, c in (('ATC hidden rows, with the Stealth Camping tag rule', with_tag),
                    ('ATC hidden rows, text rules only (tag rule off)', no_tag)):
        j, _ = attach(c, hidden)
        rows.append(line(name, score(j)))
        if 'text rules only' in name:
            missed = j[j.label.eq('1') & ~j.group.isin(POSITIVE_GROUPS)]
            notes += [f'- missed on ATC hidden rows, text rules only: {r.waypoint} ({r.comment_id}) - {r.classification}'
                      for r in missed.itertuples()]

    claude = read_labels(f'{a.reference}/labels_claude_reading.csv')
    j, _ = attach(with_tag, claude)
    flagged_only = j[j.group.isin(POSITIVE_GROUPS)]
    census = score(flagged_only)
    census.update(recall=np.nan, recall_ci=(np.nan, np.nan), fn=0)  # only flagged rows: recall is below
    rows.append(line('Claude reading, all flagged (precision census)', census))
    sr = sampled_recall(with_tag, j)

    for path in a.labels:
        lab = read_labels(path)
        j, unmatched = attach(with_tag, lab)
        rows.append(line(f'{os.path.basename(path)}', score(j)))
        if unmatched:
            notes.append(f'- {os.path.basename(path)}: {unmatched} label rows matched no comment in this export')

    vis = with_tag[with_tag.hidden.eq(0)]
    md = ['# Classifier evaluation\n',
          f'Export: `{os.path.basename(a.export)}`; rule set `{__import__("classifier").RULESET}`. '
          f'{len(vis):,} visible comments; {int(vis.group.eq("Flagged").sum())} flagged, '
          f'{int(vis.group.eq("Needs a look").sum())} need a look.\n',
          head, *rows, '',
          '**Recall from Claude\'s reading** (sampled, so wide): '
          f'{sr["flagged_tp"]} true positives among the flagged; {sr["sample_pos"]} of a {sr["sample"]}-row random sample of '
          f'the {sr["pool"]} not-flagged camping-related comments were stealth sites, which scales to about '
          f'{sr["misses_est"]} missed. Recall ≈ {pct(sr["recall"])} (95% range {pct(sr["recall_lo"])}–{pct(sr["recall_hi"])}).\n',
          'October 80 hand labels: not attached to this session, so not scored. Pass them with `--labels`.\n',
          *notes]
    os.makedirs(a.out, exist_ok=True)
    open(f'{a.out}/evaluation.md', 'w').write('\n'.join(md) + '\n')
    print('\n'.join(md))


if __name__ == '__main__':
    main()
