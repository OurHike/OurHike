"""Read an ATC FarOut comment export and put it in the shape the classifier reads.

What the October 2026 classifier had and this export does not: lat/lon, waypoint names and
FarOut waypoint types. What the export has instead:
  - 'Waypoint ID' of the form '<ST> <Type> <nn>' (e.g. 'XX Shelter 01') -> state prefix, waypoint type, sequence number
  - 'Trail Distance (miles)' -> the FarOut mile of the waypoint AS OF THE COMMENT'S EDITION.
    Measured on AT07NJNYCT.xlsx (9,546 rows): 414 waypoints carry two miles, a 2025 one on
    comments written in 2025 and a 2026 one on comments written from 2026 on; the 2026 value is
    +0.4 to +0.6 mi higher in NJ/NY/MA and up to +1.5 in western CT. Comparing a 2025 comment's
    mile with a 2026 shelter mile would be off by that much, so every comment is moved onto the
    newest edition's scale before any distance rule runs (normalize_miles).
"""
import datetime as dt
import hashlib
import io
import re

import numpy as np
import pandas as pd

from at_lands import AT_STATES

# canonical field -> (what it is used for, header spellings that match exactly)
FIELDS = {
    'text': ('Every rule', ['Text', 'Comment', 'Comment Text', 'text', 'comment']),
    'comment_id': ('Duplicates, saved labels', ['Comment Id', 'Comment ID', 'CommentId', 'comment_id', 'id']),
    'waypoint': ('Shelter, campsite & town rules', ['Waypoint ID', 'Waypoint', 'Waypoint Id', 'waypoint']),
    'mile': ('Distance to official sites', ['Trail Distance (miles)', 'Trail Mile', 'Mile', 'mi', 'mile']),
    'date': ('Sorting, trends', ['Date Written', 'Date', 'date', 'Created']),
    'category': ('"Camping" & "Stealth Camping" tags', ['Category', 'category', 'cat']),
    'hidden': ('Skipped, kept as labels', ['Hidden', 'hidden', 'Is Hidden']),
    'score': ('Sorting by votes', ['Score', 'score', 'Votes']),
}
REQUIRED = ('text',)
GUESS = {  # loose fallbacks, used only when no exact header matched
    'text': r'text|comment(?!.*id)|body', 'comment_id': r'comment.?id|^id$', 'waypoint': r'waypoint|wp',
    'mile': r'mile|distance', 'date': r'date|written|created', 'category': r'categ|cat\b|tag',
    'hidden': r'hidden|hide', 'score': r'score|vote|like',
}

WP_RE = re.compile(r'^(?P<state>[A-Z]{2})\s+(?P<wtype>.+?)\s+(?P<seq>\d+)$')
# a state inside a temporary ID ('TEMP2026_XX_<name>01'): only the 14 A.T. states, Georgia to Maine
TEMP_STATE_RE = re.compile(r'_(' + '|'.join(AT_STATES) + r')_')
# waypoint types that are towns and services rather than places on the trail
BUSINESS_TYPES = {'Town', 'Church', 'Shuttle', 'Transportation', 'Welcome Center'}
SITE_TYPES = {'Shelter', 'Campsite'}


def read_any(file_or_path, name=None):
    name = (name or str(file_or_path)).lower()
    if name.endswith(('.xlsx', '.xls')):
        return pd.read_excel(file_or_path)
    if hasattr(file_or_path, 'read'):
        data = file_or_path.read()
    else:
        with open(file_or_path, 'rb') as fh:
            data = fh.read()
    try:
        return pd.read_csv(io.BytesIO(data), encoding='utf-8-sig')  # -sig: a byte-order mark is not part of the header
    except UnicodeDecodeError:  # Excel's 'CSV (Comma delimited)' on Windows writes cp1252, not UTF-8
        return pd.read_csv(io.BytesIO(data), encoding='cp1252')


def guess_mapping(columns):
    """{field: (column or None, 'Exact' | 'Guessed' | 'Missing')}"""
    out, used = {}, set()
    columns = list(columns)
    for f, (_, names) in FIELDS.items():
        # FIELDS' spellings in their order of preference, not the file's column order: a file with both 'Waypoint'
        # and 'Waypoint ID' gets 'Waypoint ID', wherever it sits
        hit = next((n for n in names if n in columns and n not in used), None)
        if hit:
            out[f] = (hit, 'Exact'); used.add(hit)
    for f in FIELDS:
        if f in out:
            continue
        hit = next((c for c in columns if c not in used and re.search(GUESS[f], str(c), re.I)), None)
        out[f] = (hit, 'Guessed') if hit else (None, 'Missing')
        if hit:
            used.add(hit)
    return out


def parse_waypoint(wid):
    """'XX Shelter 01' -> ('XX', 'Shelter', 1, False). Temporary IDs ('TEMP2026_<name>01',
    '<state> Detour <year>-<n>') keep their ID and get wtype 'Temporary'."""
    s = str(wid or '').strip()
    m = WP_RE.match(s)
    if m:
        return m['state'], m['wtype'], int(m['seq']), False
    st = re.match(r'^([A-Z]{2})\b', s)
    st2 = TEMP_STATE_RE.search(s)
    state = st[1] if st else (st2[1] if st2 else '')
    if re.search(r'detour|temp|washout', s, re.I):
        return state, 'Temporary', None, True
    m2 = re.match(r'^[A-Z]{2}\s+(\w[\w ]*?)\s+\w+$', s)
    return state, (m2[1] if m2 else 'Unknown'), None, True


def _id_text(v):
    """A comment ID cell as text, or None when blank. A numeric ID column with a blank cell is read as floats,
    so 1234567 arrives as 1234567.0; it is written back as '1234567', as it would be with no blank."""
    if v is None or pd.isna(v):
        return None
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip() or None


def content_ids(waypoints, texts):
    """An ID made from what a comment says, for rows with no comment ID: 'text-' and 12 hex digits of the SHA-1 of
    its waypoint and text. A label saved on one follows the comment to wherever it sits in a later file, where a
    row number would land on whatever comment took that row. A repeat of the same waypoint and text gets -2, -3, ...
    in file order, so in a re-sorted file a repeat can swap IDs with its twin, which says the same thing at the
    same waypoint (its date, category or score may differ).

    Measured 2026-12-10 on the sample export with its ID column left unmapped: 9,546 IDs, all unique; after a
    shuffle of the rows 0 of them name a different waypoint and text, where row numbers named a different one
    for 9,544."""
    seen, out = {}, []
    for w, t in zip(waypoints, texts):
        h = 'text-' + hashlib.sha1(f'{w}\x1f{t}'.encode()).hexdigest()[:12]
        seen[h] = seen.get(h, 0) + 1
        out.append(h if seen[h] == 1 else f'{h}-{seen[h]}')
    return out


def apply_mapping(raw, mapping):
    d = pd.DataFrame({f: raw[c] if c is not None else np.nan for f, (c, _) in mapping.items()})
    d['text'] = d.text.map(_as_text)
    d['waypoint'] = d.waypoint.where(d.waypoint.notna(), '').astype(str)
    # an unmapped ID column is all blank: every row, or each row with a blank ID, gets its content's ID
    ids = [_id_text(v) for v in d.comment_id]
    blank = np.array([i is None for i in ids], dtype=bool)
    if blank.any():
        fill = iter(content_ids(d.waypoint[blank], d.text[blank]))
        ids = [next(fill) if i is None else i for i in ids]
    d['comment_id'] = pd.Series(ids, index=d.index, dtype='string')
    d['date'] = pd.to_datetime(d.date, errors='coerce')
    d['mile_raw'] = pd.to_numeric(d.mile, errors='coerce')
    d['hidden'] = pd.to_numeric(d.hidden, errors='coerce').fillna(0).astype(int).clip(0, 1)
    d['score'] = pd.to_numeric(d.score, errors='coerce').fillna(0).astype(int)
    d['category'] = d.category.astype(object).where(d.category.notna(), None)
    parsed = d.waypoint.map(parse_waypoint)
    d['state'] = [p[0] for p in parsed]
    d['wtype'] = [p[1] for p in parsed]
    d['temporary_wp'] = np.array([p[3] for p in parsed], dtype=bool)  # bool even with no rows, so it can index
    d['row'] = np.arange(len(d))
    return d.drop(columns='mile')


def _as_text(v):
    """Excel turns a comment like '6-8' into a date; read every cell back as text."""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ''
    if v is pd.NaT:  # a datetime subclass whose strftime raises: an empty cell
        return ''
    if isinstance(v, (dt.datetime, dt.date)):  # pandas 3's read_excel gives datetime.datetime here, not pd.Timestamp
        return v.strftime('%Y-%m-%d')
    return str(v)


def normalize_miles(d):
    """Add mile (newest edition's scale) and mile_edition.

    The newest edition is the latest year with comments. Per waypoint, its mile on that edition
    is the most common mile among that year's comments. A waypoint seen only in older years is
    moved by interpolating the old->new difference measured on waypoints seen in both."""
    d = d.copy()
    yr = d.date.dt.year
    ref = int(yr.max()) if yr.notna().any() else None
    d['mile'] = d.mile_raw
    d['mile_edition'] = yr
    if ref is None:
        return d, {}
    have = d[d.mile_raw.notna() & d.waypoint.ne('')]  # a blank waypoint is no waypoint, never one shared group
    new = have[yr[have.index] == ref].groupby('waypoint').mile_raw.agg(lambda s: s.mode().iloc[0])
    report = {'reference_year': ref}
    for y in sorted(set(yr.dropna().astype(int)) - {ref}):
        old = have[yr[have.index] == y].groupby('waypoint').mile_raw.agg(lambda s: s.mode().iloc[0])
        pair = pd.concat([old.rename('o'), new.rename('n')], axis=1).dropna().sort_values('o')
        if len(pair) < 3:
            continue
        diff = (pair.n - pair.o).rolling(5, center=True, min_periods=1).median()
        rows = d.index[(yr == y) & d.mile_raw.notna()]
        known = d.loc[rows, 'waypoint'].map(new)
        interp = d.loc[rows, 'mile_raw'] + np.interp(d.loc[rows, 'mile_raw'], pair.o.values, diff.values)
        d.loc[rows, 'mile'] = known.fillna(interp).round(2)
        report[y] = dict(waypoints_in_both=len(pair), median_shift=float((pair.n - pair.o).median()),
                         max_shift=float((pair.n - pair.o).abs().max()), moved_by_interpolation=int(known.isna().sum()))
    # newest-year rows at a waypoint whose newest mile is known take that mile (some carry the old one)
    rows = d.index[(yr == ref) & d.waypoint.isin(new.index)]
    d.loc[rows, 'mile'] = d.loc[rows, 'waypoint'].map(new)
    return d, report


def data_checks(d):
    """The step-2 checks. Returns (clean frame, list of check dicts)."""
    checks = []
    n = len(d)
    empty = d.text.str.strip().eq('')
    checks.append(dict(name='Comment text found', level='PASS' if not empty.any() else 'WARNING',
                       detail=f'{n - int(empty.sum()):,} of {n:,} rows have text.', rows=d[empty]))
    # of each repeated comment ID, keep the copy with the latest date; rows with no date sort last, and
    # a tie keeps the copy that comes first in the file (stable sort)
    newest_first = d.sort_values('date', ascending=False, na_position='last', kind='stable')
    drop = newest_first.index[newest_first.comment_id.notna() & newest_first.duplicated('comment_id', keep='first')]
    dup = pd.Series(d.index.isin(drop), index=d.index)
    checks.append(dict(name=f'{int(dup.sum()):,} duplicate comment IDs', level='WARNING' if dup.any() else 'PASS',
                       detail='The same comment ID appears more than once; the copy with the most recent date is kept '
                              '(the first in the file when dates tie or are missing). These rows are the copies dropped.',
                       rows=d[dup]))
    nomile = d.mile_raw.isna()
    by_type = d[nomile].wtype.value_counts().head(4)
    checks.append(dict(name=f'{int(nomile.sum()):,} rows without a trail mile', level='WARNING' if nomile.any() else 'PASS',
                       detail=('Most are ' + ', '.join(f'{k} ({v})' for k, v in by_type.items()) + '. '
                               if len(by_type) else '') +
                              'Town-type waypoints are treated as off-trail businesses; on the rest the distance-to-official-site rule is skipped.',
                       rows=d[nomile]))
    hid = d.hidden.eq(1) & ~dup
    hid_camp = hid & d.category.isin(['Camping', 'Stealth Camping'])
    checks.append(dict(name=f'{int(hid.sum()):,} comments already hidden', level='INFO',
                       detail=f'{int(hid_camp.sum())} are tagged Camping or Stealth Camping. They are not flagged again '
                              'and stay out of the hide list; they are listed on step 3 under Already hidden.',
                       rows=d[hid]))
    types = d.wtype.value_counts()
    temp = d[d.temporary_wp].waypoint.nunique()
    checks.append(dict(name='Waypoint types read from Waypoint ID', level='PASS',
                       detail=', '.join(types.index[:6]) + f' and {max(len(types) - 6, 0)} more. '
                              f'{temp} temporary IDs (detours, washouts) are kept as they are.', rows=d[d.temporary_wp]))
    clean = d[~dup].copy()
    return clean, checks
