"""Read an ATC FarOut comment export and put it in the shape the classifier reads.

What the October 2026 classifier had and this export does not: lat/lon, waypoint names and
FarOut waypoint types. What the export has instead:
  - 'Waypoint ID' of the form '<ST> <Type> <nn>' (e.g. 'XX Shelter 01') -> state prefix, waypoint type, sequence number
  - 'Trail Distance (miles)' -> the FarOut mile of the waypoint AS OF THE COMMENT'S EDITION.
    Measured on the sample export (NJ to MA, 9,546 rows): 414 waypoints carry two miles, a 2025 one on
    comments written in 2025 and a 2026 one on comments written from 2026 on; the 2026 value is
    +0.4 to +0.6 mi higher in NJ/NY/MA and up to +1.5 in western CT. Comparing a 2025 comment's
    mile with a 2026 shelter mile would be off by that much, so every comment is moved onto one
    edition's scale before any distance rule runs (normalize_miles): the newest edition, once its
    comments cover enough waypoints (reference_year).
"""
import datetime as dt
import hashlib
import io
import os
import re
import zipfile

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
# @unvalidated: a year becomes the reference edition (reference_year) once its comments reach at least this share of
# the waypoints the best-covered year's reach. Picked, not measured. Taking the newest year whatever its size let one
# or two comments dated in a new year move the rest: on the sample export plus 1 or 2 of its 2026 rows re-dated to
# January 2027, 4,301 of its 9,139 rows changed mile, by up to 1.50 mi (measured 2026-12-10). The sample's 2025
# comments reach 475 waypoints and its 2026 ones 458, so any share up to 0.96 keeps 2026 there. What would settle
# it: exports cut at several dates early in a new year, and the coverage at which taking that year as the reference
# stops moving the older comments' miles as more of its comments arrive.
REF_SHARE = 0.5


SOURCE_COL = 'Source file'  # the column a bundle of several exports gains: which file each row came from
EXPORT_TYPES = ('.csv', '.xlsx')  # not .xls: its reader (xlrd or calamine) is not in requirements.txt


def _junk(path):
    """A zip entry that is nobody's file: a folder, macOS's __MACOSX copies and ._ forks, Office's ~$ lock files."""
    base = os.path.basename(path)
    return not base or path.startswith('__MACOSX/') or base.startswith(('._', '~$'))


def _unpack(files, depth=0):
    """(exports, left_out) from [(name, bytes)]: every .zip opened, so a zip dropped beside loose files is read rather
    than lost. depth counts from the bundle step 1 makes: an uploaded zip is 1 deep, a zip inside it 2, and both are
    opened; anything deeper is left out. exports are the CSV and Excel files by base name; left_out names what was
    not read (another type, an empty file, a zip nested deeper), for step 1 to say so."""
    exports, left_out = [], []
    for name, data in files:
        base = os.path.basename(name)
        if name.lower().endswith('.zip') and depth < 3:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                inner = [(i.filename, z.read(i)) for i in z.infolist() if not i.is_dir() and not _junk(i.filename)]
            e, lo = _unpack(inner, depth + 1)
            exports, left_out = exports + e, left_out + lo
        elif name.lower().endswith(EXPORT_TYPES) and len(data):
            exports.append((base, data))
        else:
            left_out.append(f'{base} (empty)' if not len(data) else base)
    return exports, left_out


def _unique(files):
    """Files in name order, a repeated name given ' (2)', ' (3)' before its extension: two FarOut files both called
    export.csv are two files, where one zip entry name would have read the second twice and lost the first."""
    out, seen = [], {}
    for name, data in sorted(files):
        seen[name] = seen.get(name, 0) + 1
        stem, ext = os.path.splitext(name)
        out.append((name if seen[name] == 1 else f'{stem} ({seen[name]}){ext}', data))
    return out


def bundle(files):
    """Several uploads [(name, bytes)] as one zip, stored, in name order with fixed timestamps: the same files make the
    same bytes whatever order they were dropped in, and the app caches on those bytes. A zip among them goes in as it
    is; read_bundle opens it."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for name, data in _unique((os.path.basename(n), d) for n, d in files):
            z.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), data)
    return buf.getvalue()


def _same_headers(frames):
    """Each file's spelling of a FIELDS header renamed to the first file's spelling of it ('Comment ID' to
    'Comment Id'): FIELDS counts both as exact, and left apart they would be two half-empty columns, one of which the
    mapping cannot pick, so one file's comments would lose their IDs or their text."""
    canon, out = {}, []
    for f in frames:
        ren = {}
        for field, (_, names) in FIELDS.items():
            have = [n for n in names if n in f.columns]
            if have:
                c = canon.setdefault(field, have[0])
                if have[0] != c and c not in f.columns:
                    ren[have[0]] = c
        out.append(f.rename(columns=ren))
    return out


def read_bundle(data):
    """A zip of exports as one table: each file read as read_any reads it alone, then lined up (_same_headers) and
    stacked in file-name order with SOURCE_COL naming each row's file. Files whose headers still differ give the
    union of their columns, blank where a file has none. A zip holding one export is that export, no SOURCE_COL.
    attrs: 'columns_by_file' (each file's columns, for bundle_summary) when there are several; 'left_out' (what
    was not read) always."""
    exports, left_out = _unpack([('bundle.zip', data)])
    exports = _unique(exports)
    if not exports:
        raise ValueError('the zip holds no CSV or Excel (.xlsx) file' + (f'; left out: {", ".join(left_out)}'
                                                                         if left_out else ''))
    frames = []
    for name, b in exports:
        try:
            frames.append(read_any(io.BytesIO(b), name=name))
        except Exception as e:  # which of six files would not read is what the reviewer needs to know
            raise ValueError(f'{name}: {e}') from e
    frames = [f.rename(columns={SOURCE_COL: f'{SOURCE_COL} (in the file)'}) for f in _same_headers(frames)]
    if len(frames) == 1:
        out = frames[0]
    else:
        names = [n for n, _ in exports]
        out = pd.concat([f.assign(**{SOURCE_COL: n}) for f, n in zip(frames, names)], ignore_index=True, sort=False)
        out.attrs['columns_by_file'] = {n: [str(c) for c in f.columns] for f, n in zip(frames, names)}
    out.attrs['left_out'] = left_out
    return out


def is_bundle(raw):
    """Several files read as one (read_bundle): a single export never has this, whatever its own columns are."""
    return SOURCE_COL in raw.columns and bool(raw.attrs.get('columns_by_file'))


def bundle_summary(raw, mapping):
    """One row per file of a bundle, for step 1: its comments, the A.T. states its waypoints carry (south to north),
    its FarOut miles, when its comments were written, and the mapped columns the file itself lacks."""
    col = {f: c for f, (c, _) in mapping.items() if c is not None}
    have = raw.attrs.get('columns_by_file', {})
    rows = []
    for name in have:  # every file, one with headers and no rows too (0 comments), which a groupby would leave out
        g = raw[raw[SOURCE_COL].eq(name)]
        states = {parse_waypoint(w)[0] for w in g[col['waypoint']]} if 'waypoint' in col else set()
        miles = pd.to_numeric(g[col['mile']], errors='coerce').dropna() if 'mile' in col else pd.Series(dtype=float)
        when = _read_dates(g[col['date']])[0].dropna() if 'date' in col else pd.Series(dtype='datetime64[ns]')
        rows.append({'File': name, 'Comments': len(g),
                     'States': ', '.join(s for s in AT_STATES if s in states),
                     'FarOut miles': f'{miles.min():,.1f} – {miles.max():,.1f}' if len(miles) else '',
                     'Written': f'{when.min():%b %Y} – {when.max():%b %Y}' if len(when) else '',
                     'Missing columns': ', '.join(c for c in col.values() if name in have and c not in have[name])})
    return pd.DataFrame(rows).set_index('File')


def read_any(file_or_path, name=None):
    name = (name or str(file_or_path)).lower()
    if name.endswith('.zip'):
        if hasattr(file_or_path, 'read'):
            return read_bundle(file_or_path.read())
        with open(file_or_path, 'rb') as fh:
            return read_bundle(fh.read())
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
    if blank.any():  # within each file of a bundle: the same comment in two files is one ID, and one copy is kept
        files = raw[SOURCE_COL].astype(str).to_numpy() if is_bundle(raw) else np.full(len(d), '')
        made = {}
        for f in pd.unique(files[blank]):
            m = blank & (files == f)
            made.update(zip(np.flatnonzero(m), content_ids(d.waypoint[m], d.text[m])))
        ids = [made.get(k, i) for k, i in enumerate(ids)]
    d['comment_id'] = pd.Series(ids, index=d.index, dtype='string')
    d['date'], d['date_unread'] = _read_dates(d.date)
    d['mile_raw'] = pd.to_numeric(d.mile, errors='coerce')
    d['hidden'], d['hidden_unread'] = _hidden_flags(d.hidden)
    d['score'] = pd.to_numeric(d.score, errors='coerce').fillna(0).astype(int)
    d['category'] = d.category.astype(object).where(d.category.notna(), None)
    parsed = d.waypoint.map(parse_waypoint)
    d['state'] = [p[0] for p in parsed]
    d['wtype'] = [p[1] for p in parsed]
    d['temporary_wp'] = np.array([p[3] for p in parsed], dtype=bool)  # bool even with no rows, so it can index
    d['row'] = np.arange(len(d))
    if is_bundle(raw):  # several files read as one: each comment keeps the file it came from
        d['source_file'] = raw[SOURCE_COL].astype(str).to_numpy()
    return d.drop(columns='mile')


EXCEL_SERIAL_DAYS = (20000, 80000)  # Excel's day numbers for 1954-10-03 to 2119-01-09: a bare number in that range is a date


def _read_dates(col):
    """(dates, unread) for a Date column. A spreadsheet's own dates pass through. A CSV saved from Excel can hold a
    date as its day number (46023 for 2026-01-01): read as a timestamp it became a moment in January 1970, so a number
    in EXCEL_SERIAL_DAYS is read as Excel's day count and any other bare number as unreadable. Text is read one
    cell at a time (format='mixed'), so one odd cell does not decide every other cell's format. `unread` marks the
    cells that held something but gave no date; data_checks counts them."""
    if pd.api.types.is_datetime64_any_dtype(col):
        return col, pd.Series(False, index=col.index)
    num = pd.to_numeric(col, errors='coerce')
    out = pd.to_datetime(col.where(num.isna()), errors='coerce', format='mixed')
    serial = num.between(*EXCEL_SERIAL_DAYS)
    if serial.any():
        out = out.where(~serial, pd.to_datetime(num.where(serial), unit='D', origin='1899-12-30'))
    present = col.notna() & col.astype(str).str.strip().ne('')
    return out, present & out.isna()


HIDDEN_WORDS = {'true', 'yes', 'y', 't', 'x', 'hidden'}  # read as 1 in a Hidden column
SHOWN_WORDS = {'false', 'no', 'n', 'f'}  # read as 0, as a blank is


def _hidden_flags(col):
    """(flags, unread) for a Hidden column, flags 0/1. FarOut's export writes 0 and 1; a sheet edited by hand may say
    TRUE, Yes or x, and those mean hidden: read as numbers alone, they became 0 and the comment counted as not yet
    hidden. A blank or a word in SHOWN_WORDS is 0. Any other word is also 0, since nothing says it is hidden, and
    `unread` marks it so data_checks can say so rather than read it silently."""
    num = pd.to_numeric(col, errors='coerce')
    words = col.astype(str).str.strip().str.lower()
    yes = words.isin(HIDDEN_WORDS)
    flags = num.where(num.notna(), yes.astype(int)).fillna(0).astype(int).clip(0, 1)
    unread = col.notna() & num.isna() & ~yes & ~words.isin(SHOWN_WORDS) & words.ne('')  # a blank is no value
    return flags, unread


def _as_text(v):
    """Excel turns a comment like '6-8' into a date; read every cell back as text."""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ''
    if v is pd.NaT:  # a datetime subclass whose strftime raises: an empty cell
        return ''
    if isinstance(v, (dt.datetime, dt.date)):  # pandas 3's read_excel gives datetime.datetime here, not pd.Timestamp
        return v.strftime('%Y-%m-%d')
    return str(v)


def reference_year(d):
    """The year whose FarOut edition every comment's mile is moved onto: the newest year whose comments reach, with
    a trail mile, at least REF_SHARE as many waypoints as the best-covered year's do. With no waypoint carrying a
    mile, the newest year; with no dates, None."""
    yr = d.date.dt.year
    if not yr.notna().any():
        return None
    have = d.mile_raw.notna() & d.waypoint.ne('') & yr.notna()
    per_year = d[have].groupby(yr[have].astype(int)).waypoint.nunique()
    if per_year.empty:
        return int(yr.max())
    return int(max(y for y, n in per_year.items() if n >= REF_SHARE * per_year.max()))


def normalize_miles(d):
    """Add mile (the reference edition's scale) and mile_edition.

    The reference edition is reference_year's: the newest year once its comments cover enough waypoints, so the
    first few comments of a new year do not move every other comment onto a scale measured on a handful of
    waypoints. Per waypoint, its mile on that edition is the most common mile among that year's comments.
    Comments from any other year, older or newer, are moved onto it: at a waypoint seen in both years they take
    its reference mile; elsewhere they are moved by interpolating the difference measured on waypoints seen in
    both. A year that shares fewer than 3 waypoints with the reference year keeps its own miles, and the report
    marks it skipped, so step 2's caption (app.py) can say so."""
    d = d.copy()
    yr = d.date.dt.year
    ref = reference_year(d)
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
            report[y] = dict(waypoints_in_both=len(pair), skipped=True)
            continue
        diff = (pair.n - pair.o).rolling(5, center=True, min_periods=1).median()
        rows = d.index[(yr == y) & d.mile_raw.notna()]
        known = d.loc[rows, 'waypoint'].map(new)
        # np.interp holds the end shifts flat past the outermost waypoints seen in both years, so rows beyond them
        # (a file of a bundle, or a stretch of a whole-trail export, with no comment of the reference year) move by
        # the shift measured nearest them, however far away. @unvalidated: nobody has measured how far a shift
        # holds along the trail; a cap on that distance, leaving rows past it on their own edition, would settle it.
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
    # on a date tie a hidden copy wins: the same comment in two files carries one date, and ATC hiding it between
    # the two exports is newer news than the copy that still shows it
    newest_first = d.sort_values(['date', 'hidden'], ascending=False, na_position='last', kind='stable')
    drop = newest_first.index[newest_first.comment_id.notna() & newest_first.duplicated('comment_id', keep='first')]
    dup = pd.Series(d.index.isin(drop), index=d.index)
    checks.append(dict(name=f'{int(dup.sum()):,} duplicate comment IDs', level='WARNING' if dup.any() else 'PASS',
                       detail='The same comment ID appears more than once; the copy with the most recent date is kept '
                              '(on a tie a hidden copy, then the first by file and row). These rows are the copies '
                              'dropped.',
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
    odd = d.hidden_unread & ~dup
    if odd.any():  # only when there are some, as for dates below
        checks.append(dict(name=f'{int(odd.sum()):,} Hidden values could not be read', level='WARNING',
                           detail='These rows count as not hidden, so they can be flagged and listed in the hide '
                                  'list. Hidden reads 1 or 0, and words such as TRUE, Yes or x as hidden.',
                           rows=d[odd]))
    unread = d.date_unread & ~dup
    if unread.any():  # only when there are some, so an export with readable dates keeps its five checks
        checks.append(dict(name=f'{int(unread.sum()):,} dates could not be read', level='WARNING',
                           detail='These rows show no date. Once the Date written filter is narrowed it leaves them '
                                  'out, and their trail mile stays as written instead of being moved onto the '
                                  'reference edition.', rows=d[unread]))
    types = d.wtype.value_counts()
    temp = d[d.temporary_wp].waypoint.nunique()
    checks.append(dict(name='Waypoint types read from Waypoint ID', level='PASS',
                       detail=', '.join(types.index[:6]) + f' and {max(len(types) - 6, 0)} more. '
                              f'{temp} temporary IDs (detours, washouts) are kept as they are.', rows=d[d.temporary_wp]))
    clean = d[~dup].copy()
    return clean, checks
