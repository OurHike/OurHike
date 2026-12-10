"""ATC's camping regulations, placed on the trail's miles: which rule holds at every tenth of a mile.

Source: ATC's camping-regulations page (PAGE_URL), 16 tables (one per state or region, 72 rows read 2026-12-10).
The maintainer works with ATC and approved reading it on 2026-12-10 ("I am working with the ATC - this is
allowed"). Each row names an area, the camping rule there and the maintaining club.

Where each row applies, and what its words decide, is a judgement made once and kept in RULESET
(research/atc_camping_rules.json): a row applies to a land manager (an ADMIN value of ATC's AT_Lands layer,
at_lands.py), to a span of OurHike miles between two named landmarks, to the rest of a state, or above an
elevation ("No camping above treeline": Maine's treeline is taken as 3,500 ft, its source in the file). Where the
maintainer ruled on a row, the file says so beside ATC's own reading (category_from_atc_words, ruling). That file holds
the judgement only: ATC's own words are read from the live page each start (data_cache), and the file keeps a
SHA-256 of each row's Camping cell and the row's Area, so a row ATC has since reworded or renamed is noticed instead
of trusted.

Which rule wins where rows overlap follows ATC's own instruction on that page: "Some of the land managing areas
listed in the tables below overlap with others listed for the same state. Please follow the most restrictive
guidelines." So at each tenth of a mile:
  1. every row that matches by manager or span applies, and the most restrictive category wins
     (prohibited, then unknown, then allowed with conditions: an unknown might be a prohibition);
  2. only where none does, or where every row that does reads unknown, the state's own row applies ("Sections in
     Maine not listed below"), the most restrictive still winning: so a statewide prohibition decides a mile whose
     other rows do not, while a looser row that does decide (allowed with conditions) still beats it, which keeps
     the maintainer's Delaware Water Gap ruling on NJ park land (RULESET's rulings, 2026-12-10);
  3. where nothing applies, the rule is 'unknown': no ATC row covers that mile.
A row whose Camping words no longer match their recorded SHA-256, or whose Area no longer reads as recorded
(row_changed), counts as 'unknown' until it is placed again (maintainer's choices 2026-12-10: the rules apply as soon
as they are placed - "YOLO - these are the rules" - and reviewing them happens outside the app, on the Camping rules
page's CSV - "We wont use streamlit to manage that" - so a reworded or renamed row is the one case that falls back to
unknown, until the rules file is updated).
"""
from __future__ import annotations

import hashlib
import html as htmllib
import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

PAGE_URL = ('https://appalachiantrail.org/experience/hike-the-trail/essential-skills/camping-shelters/'
            'camping-regulations/')
RULESET = Path(__file__).resolve().parent / 'research' / 'atc_camping_rules.json'
ORDER = {'prohibited': 0, 'unknown': 1, 'allowed_with_conditions': 2}  # most restrictive first
LABEL = {'prohibited': 'prohibited', 'unknown': 'unknown', 'allowed_with_conditions': 'allowed with conditions'}


# ------------------------------------------------------------------ the page

def _text(fragment):
    return re.sub(r'\s+', ' ', htmllib.unescape(re.sub(r'<[^>]+>', ' ', fragment))).strip()


def camping_hash(words):
    """SHA-256 of a Camping cell, whitespace and case folded, so a re-render of the same words still matches."""
    return hashlib.sha256(re.sub(r'\s+', ' ', words).strip().lower().encode()).hexdigest()


def parse_page(page_html):
    """The page's tables as rows: [{table, row, area, landmarks, camping, club, camping_sha256}].

    A table's name is the heading text just before it (the state or region); `row` counts data rows from 1.
    """
    rows = []
    starts = [m.start() for m in re.finditer(r'<table', page_html)]
    prev = 0
    for p in starts:
        before = _text(page_html[prev:p])
        table = re.split(r'[.:!?]\s', before[-120:])[-1].strip()
        end = page_html.index('</table>', p)
        prev = end
        trs = [[_text(c) for c in re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', tr, re.S)]
               for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', page_html[p:end], re.S)]
        if not trs:
            continue
        head = trs[0]
        col = {name: head.index(name) for name in ('Area', 'Camping', 'Club') if name in head}
        lm = next((i for i, h in enumerate(head) if h.startswith('Additional Landmarks')), None)
        for n, cells in enumerate(trs[1:], 1):
            get = lambda i: cells[i] if i is not None and i < len(cells) else ''  # noqa: E731
            camping = get(col.get('Camping'))
            rows.append({'table': table, 'row': n, 'area': get(col.get('Area')), 'landmarks': get(lm),
                         'camping': camping, 'club': get(col.get('Club')), 'camping_sha256': camping_hash(camping)})
    return rows


# ------------------------------------------------------------------ placing rules on miles

@dataclass
class Placed:
    """The rule at every grid point, and the rows behind it."""
    miles: np.ndarray        # the grid, OurHike miles
    category: np.ndarray     # 'prohibited' / 'unknown' / 'allowed_with_conditions'
    rows: list               # per point: the keys of the rows that decided it (the winners), [] if none
    matched: list            # per point: every row key that applied there, winners or not
    changed: set             # row keys whose Camping words or Area no longer match the page (row_changed)
    missing: list            # page rows the ruleset does not place (new rows ATC added)


def row_key(entry):
    return f"{entry['table']}#{entry['row']}"


def _fold(s):
    return re.sub(r'\s+', ' ', s or '').strip().lower()  # the folding camping_hash uses


def row_changed(entry, live_row):
    """Whether ATC's page no longer has a ruleset row as it was placed: gone, its Camping words reworded, or its Area
    renamed. The miles were placed from the Area (and its landmarks, which the ruleset does not keep), so an Area edit
    can move a boundary while the Camping words stay the same; and where rows share their Camping words, a row ATC
    inserted above them shifts every key below it onto a different Area. Checked 2026-12-10 on the saved page: all 72
    Areas read as recorded. How often ATC edits an Area alone is @unvalidated."""
    return (live_row is None or live_row.get('camping_sha256') != entry.get('camping_sha256')
            or _fold(live_row.get('area')) != _fold(entry.get('area')))


def place(miles, admin, state, ruleset, page_rows=None, elevation_ft=None):
    """The winning rule at each grid point.

    miles, admin, state: equal-length sequences, one per grid point (admin None where no AT_Lands polygon).
    elevation_ft: the trail's height at each grid point (OurHike's elevation_profile.json), for 'elevation' rules;
    without it an elevation rule matches nowhere.
    ruleset: the entries of RULESET. page_rows: parse_page() of the live page, or None when it could not be read
    (then every recorded row is trusted as placed).
    """
    miles = np.asarray(miles, float)
    admin = np.asarray([a or '' for a in admin], object)
    state = np.asarray([s or '' for s in state], object)
    n = len(miles)
    live = {f"{r['table']}#{r['row']}": r for r in (page_rows or [])}
    changed = set()
    if page_rows is not None:
        for e in ruleset:
            if row_changed(e, live.get(row_key(e))):
                changed.add(row_key(e))
    missing = [r for k, r in live.items() if k not in {row_key(e) for e in ruleset}] if page_rows is not None else []

    best = np.full(n, 99)
    winners = [[] for _ in range(n)]
    matched = [[] for _ in range(n)]
    defaults = []
    for e in ruleset:
        k = row_key(e)
        for r in e['rules']:
            cat = 'unknown' if k in changed else r['category']
            if r['kind'] == 'state_default':
                defaults.append((k, r, cat))
                continue
            m = _mask(r, miles, admin, state, elevation_ft)
            rank = ORDER[cat]
            for i in np.flatnonzero(m):
                matched[i].append(k)
                if rank < best[i]:
                    best[i], winners[i] = rank, [k]
                elif rank == best[i] and k not in winners[i]:
                    winners[i].append(k)
    # A state's row also joins where the only rows that matched read unknown (words that do not decide, or a row ATC
    # changed): there only a prohibited state row changes the answer. Measured 2026-12-10 on the saved page, release
    # 2026-11-04-2: 36 tenth-miles of Massachusetts (OurHike miles 1600.6-1604.1) went from unknown to prohibited,
    # and no other tenth-mile changed its rule or the rows deciding it.
    open_ = (best == 99) | (best == ORDER['unknown'])
    for k, r, cat in defaults:
        m = open_ & (state == r.get('state', ''))
        rank = ORDER[cat]
        for i in np.flatnonzero(m):
            matched[i].append(k)
            if rank < best[i]:
                best[i], winners[i] = rank, [k]
            elif rank == best[i] and k not in winners[i]:
                winners[i].append(k)
    inv = {v: k for k, v in ORDER.items()}
    category = np.array([inv.get(int(b), 'unknown') for b in best], object)
    return Placed(miles, category, winners, matched, changed, missing)


def _mask(r, miles, admin, state, elevation_ft=None):
    if r['kind'] == 'elevation':  # "No camping above treeline": at or above min_ft, in a state, optionally a stretch
        if elevation_ft is None:
            return np.zeros(len(miles), bool)
        m = np.asarray(elevation_ft, float) >= r['min_ft']
        if r.get('state'):
            m &= state == r['state']
        if r.get('from_mile') is not None and r.get('to_mile') is not None:
            m &= (miles >= r['from_mile']) & (miles <= r['to_mile'])
        return m
    if r['kind'] == 'admin':
        m = np.isin(admin, r.get('admin') or [])
        if r.get('state'):
            m &= state == r['state']
        if r.get('from_mile') is not None and r.get('to_mile') is not None:  # an admin rule limited to a stretch
            m &= (miles >= r['from_mile']) & (miles <= r['to_mile'])
        return m
    if r['kind'] == 'span':
        lo, hi = sorted((r['from_mile'], r['to_mile']))
        return (miles >= lo) & (miles <= hi)
    raise ValueError(f"unknown rule kind {r['kind']!r}")


def sections(miles, keep, step=0.1):
    """The runs of consecutive grid points where `keep` holds, as [(from_mile, to_mile)]: where a row applies,
    which for a manager-wide row is often many separate stretches (the maintainer, 2026-12-10: "You might need
    to do something for rules that apply to multiple sections")."""
    out, start = [], None
    for i, k in enumerate(keep):
        if k and start is None:
            start = i
        if start is not None and (not k or i == len(keep) - 1):
            j = i if k else i - 1
            out.append((float(miles[start]), float(miles[j]) + step))
            start = None
    return out


MOVED_M = 400  # @unvalidated: an anchor this far from the current trail means the trail was relocated there, so the
               # span's end needs a person to look. 400 m is about twice the drawing gap between OurHike's chains and
               # ATC's half-mile points (geo.Route: the largest gap bridged on the whole trail is 0.80 mi, about 1,290 m,
               # the typical one far smaller); what would settle it is a real relocation compared before and after.


def resolve(entries, route):
    """The ruleset with every anchored span end re-placed on the current trail, and the rows to check.

    A span end is stored as the point on the trail it named (from_at / to_at, lon/lat) as well as the mile it had
    then. Miles are renumbered every year as the trail is re-measured or relocated; the point is not. Each start,
    the point is projected onto the current trail (route.mile_of) and that is the mile used. An anchor more than
    MOVED_M from the current trail means the trail moved there, and its row is returned for a person to check.
    Returns (entries, [{key, area, end, moved_m, mile_then, mile_now}])."""
    out, check = [], []
    for e in entries:
        e = json.loads(json.dumps(e))
        for r in e['rules']:
            for end, at_key, mile_key in (('start', 'from_at', 'from_mile'), ('end', 'to_at', 'to_mile')):
                at = r.get(at_key)
                if not at:
                    continue
                mile, dist = route.mile_of(at[0], at[1])
                if dist > MOVED_M:
                    check.append({'key': row_key(e), 'area': e['area'], 'end': end, 'moved_m': round(float(dist)),
                                  'mile_then': r[mile_key], 'mile_now': round(float(mile), 2)})
                r[mile_key] = round(float(mile), 2)
        out.append(e)
    return out, check


def load_ruleset(path=RULESET):
    return json.loads(Path(path).read_text())['rows']


def elevation_at(miles, profile):
    """The trail's height (ft) at OurHike miles, from OurHike's elevation_profile.json ([{distance_mi, elevation_ft}],
    a point about every 80 ft; 138,709 points with no gap, measured 2026-12-10), by linear interpolation."""
    d = np.array([p['distance_mi'] for p in profile], float)
    z = np.array([np.nan if p.get('elevation_ft') is None else p['elevation_ft'] for p in profile], float)
    ok = ~np.isnan(z)
    return np.interp(np.asarray(miles, float), d[ok], z[ok])
