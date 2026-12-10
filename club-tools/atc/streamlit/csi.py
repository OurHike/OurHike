"""ATC's Campsite Sustainability Index (CSI): which assessed overnight site, if any, is near a comment's trail mile.

Source: ATC's "Overnight_Site" layer (URL below), on ATC's second ArcGIS organisation - the one OurHike's
pipeline/build_water_distance.py already reads for water distances. Measured 2026-12-10: 3,442 sites from Georgia to
Maine (2,411 user-created campsites, 538 shelters, 485 club or agency campsites), data last edited 2026-08-20.

CSI_Score runs 3-30 and a HIGHER score means a MORE sustainable site: open PR #1900's PLAN.md rebuilt the formula
(a weighted sum of size, expansion, proximity to other sites, water and the A.T., and side-hill indicators) and it
reproduces 3,442 of 3,442 published scores (measured 2026-10-24). So a poor site is a low score.

The user-created sites are exactly the locations OurHike decided never to publish (pipeline/SOURCE_SURVEY.md §3b):
they are read into the local cache only, shown inside this app only, and never written to any download. Only the
fields below are requested; Site_Photo_1 and GlobalID are not.

"Near", never "is": a comment carries only its waypoint's FarOut mile (plus any offset it states), so a CSI site is
matched by trail mile alone. Measured 2026-12-10 on the sample export (AT07NJNYCT, 424 non-shelter CSI sites in
NJ-MA): a CSI site lies within WINDOW_MI of 41% of flagged comments, 42% of the comments ATC already hid, 35% of
unflagged comments and 20% of random trail miles. That is a lead worth showing, not an identification.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request

import numpy as np
import pandas as pd

URL = ('https://services9.arcgis.com/Nb3RpWJ36xRlYQj2/arcgis/rest/services/Campsite_Sustainability_Index/'
       'FeatureServer/1')
FIELDS = ('OBJECTID,RIMS_ID,Location,Region,Trail_Club,Longitude,Latitude,AT_Mile_2026,Site_Type,Documented,'
          'Inventory_Status,Size_ft2,Proximity_Other_Site_ft,Proximity_Water_ft,Proximity_AT_ft,CSI_Score')  # allowlist
USER_AGENT = 'ourhike-club-tools/0.1'
WINDOW_MI = 0.1   # @unvalidated as a cut: the measurement in the docstring shows a site this close is about twice as
                  # likely for a flagged comment as for a random mile, and 0.25 mi raised the flagged share only to 54%
                  # while pairing more comments with the wrong site. What would settle it: a reviewer confirming or
                  # rejecting a sample of pairings.
# The bands are the index's own thirds: terciles of the 3,442 published scores fall at 15 and 18 (measured
# 2026-12-10), so poor is below 15 and good above 18. They describe where a site sits among A.T. sites, not an ATC
# standard; ATC publishes no band.
POOR_MAX, GOOD_MIN = 14, 19
BAND_LABEL = {'poor': 'Poor', 'middle': 'Middle', 'good': 'Good', 'none': 'No user-created site within 0.1 mi'}
TYPE_SHORT = {'User Created Campsite': 'user-created', 'A.T. Club or Agency Created Campsite': 'club/agency',
              'Shelter': 'shelter'}


def _get(path, params, timeout=120):
    q = urllib.parse.urlencode({**params, 'f': 'json'})
    req = urllib.request.Request(f'{URL}{path}?{q}', headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.load(r)
    if 'error' in d:
        raise RuntimeError(d['error'])
    return d


def last_edited(timeout=15):
    """The layer's 'data last edited' time (ms since 1970): a copy saved under an older one is downloaded again."""
    return int(_get('', {}, timeout=timeout)['editingInfo']['dataLastEditDate'])


def fetch(progress=None):
    """Every site's allowlisted fields, paged 2,000 at a time (the layer's maxRecordCount): 1.0 s, measured 2026-12-10."""
    rows, off = [], 0
    while True:
        d = _get('/query', {'where': '1=1', 'outFields': FIELDS, 'returnGeometry': 'false',
                            'orderByFields': 'OBJECTID', 'resultOffset': off, 'resultRecordCount': 2000})
        page = [f['attributes'] for f in d.get('features', [])]
        rows += page
        if progress:
            progress(len(rows))
        if not d.get('exceededTransferLimit') and len(page) < 2000:
            return rows
        off += len(page)


def place(route, rows):
    """The sites as a table sorted by OurHike trail mile: each takes the mile of the nearest point on the trail."""

    import geo
    s = pd.DataFrame(rows)
    s = s[s.Longitude.notna() & s.Latitude.notna()].copy()
    x, y = geo.TO_M(s.Longitude.to_numpy(float), s.Latitude.to_numpy(float))
    d, _ = route.locate(x, y)
    s['trail_mile'] = np.interp(d, route.cum, route.miles)
    s['score'] = pd.to_numeric(s.CSI_Score, errors='coerce')
    s['name'] = s.Location.fillna('').str.strip().replace('', 'Unnamed site')
    s['kind'] = [TYPE_SHORT.get((t or '').strip(), 'type not given') for t in s.Site_Type]
    return s.sort_values('trail_mile').reset_index(drop=True)[
        ['trail_mile', 'name', 'kind', 'score', 'Inventory_Status', 'Proximity_AT_ft']]


NAME_MILE = r'(?<![\d.])(\d{3,4}\.\d)(?!\d)'  # 'NoBo NNNN.N tent sites' -> NNNN.N, a FarOut mile in a site's name
TYPO_MI = 1.0  # a name mile further than this from where the site is drawn is a typo, and the drawing wins (the
               # result held for cuts of 0.25-2 mi in the match research, 2026-12-10)


def edition_shift(c, from_year=2025, to_year=2026):
    """The export's own FarOut mile shift between two editions: per waypoint that has comments in both, the newer
    mile minus the older, smoothed as a rolling median of 5 along the trail. Returns (older miles, shift) for
    np.interp, or None when the export has no waypoint in both editions. This is the shift atc_export's
    normalize_miles applies to old comments, kept here for the CSI names' miles."""
    have = c.dropna(subset=['mile_raw'])
    new = have[have.mile_edition == to_year].groupby('waypoint').mile_raw.agg(lambda v: v.mode().iloc[0])
    old = have[have.mile_edition == from_year].groupby('waypoint').mile_raw.agg(lambda v: v.mode().iloc[0])
    pair = pd.concat([old.rename('o'), new.rename('n')], axis=1).dropna().sort_values('o')
    if pair.empty:
        return None
    return pair.o.to_numpy(float), (pair.n - pair.o).rolling(5, center=True, min_periods=1).median().to_numpy(float)


def place_by_name_mile(sites, scale, shift):
    """User-created sites whose name carries a FarOut mile ('NoBo NNNN.N tent sites') are placed at that mile.

    The match research (2026-12-10, the maintainer chose it by poll): those name miles are FarOut's 2025 edition
    (median 0.03 mi from the site's 2025 position, measured), so moved to 2026 by the export's own edition_shift
    they sit on the comments' own scale, which a lat/lon projection through the mile scale does not. On the sample
    export this and matching user-created sites only took matched comments from 110 to 119 of 266 and the
    estimated share of chance matches from about 0.32 to 0.26 (a model estimate; no pairing has been reviewed).
    A site with no name mile, or one more than TYPO_MI from where it is drawn, keeps its projected mile."""
    s = sites.copy()
    s['name_mile'] = pd.to_numeric(s.name.astype(str).str.extract(NAME_MILE, expand=False), errors='coerce')
    drawn = np.asarray(scale.to_farout(s.trail_mile.to_numpy(float)), float)
    f26 = np.where(s.name_mile.notna(), s.name_mile + np.interp(s.name_mile.fillna(0), *shift), drawn)
    use = s.name_mile.notna().to_numpy() & (np.abs(f26 - drawn) <= TYPO_MI)
    s['trail_mile'] = np.where(use, np.asarray(scale.to_raw(f26), float), s.trail_mile.to_numpy(float))
    s['placed_by'] = np.where(use, 'name mile', 'map position')
    return s.sort_values('trail_mile').reset_index(drop=True)  # near() searches by position: unsorted rows miss


def band(score):
    if score is None or pd.isna(score):
        return 'none'
    return 'poor' if score <= POOR_MAX else 'good' if score >= GOOD_MIN else 'middle'


RELATIVE = r'\b(past|beyond|after|ahead|before|back)\b'  # direction words that depend on which way the writer walked
ABSOLUTE = r'\b(nobo|sobo|north|south|northbound|southbound)\b'


def both_ways(offset_text):
    """True when a stated offset's direction depends on the writer's direction of travel ("0.1 past the stream"):
    classifier.parse_offset reads such words as northbound (SIGN in classifier.py), but a southbound hiker's
    "past" is south. Measured 2026-12-10 on the sample export: about 10 of the 84 flagged comments that state an
    offset use such a word."""
    import re
    t = '' if offset_text is None or offset_text != offset_text else str(offset_text).lower()
    return bool(re.search(RELATIVE, t)) and not re.search(ABSOLUTE, t)


def near(trail_miles, sites, window=WINDOW_MI, other_miles=None):
    """For each OurHike trail mile (NaN allowed): the CSI sites within `window` miles of it, or of its entry in
    `other_miles` (NaN where there is none) - the same spot read in the other direction of travel.

    Returns a DataFrame aligned to the input: csi_n (how many), csi_name / csi_kind / csi_score / csi_dist_mi (the
    nearest of them), csi_low (the lowest score among them), csi_band (the band of that lowest score, 'none' when no
    site is within the window or the mile is unknown), csi_far_mi (the distance to the nearest site at all) and
    csi_both_ways (the match looked both ways). A cluster is judged by its worst site, since the question is
    whether the comment points somewhere poor."""
    m = np.asarray(trail_miles, float)
    alt = np.full(len(m), np.nan) if other_miles is None else np.asarray(other_miles, float)
    sm = sites.trail_mile.to_numpy(float)
    # plain arrays, not sites.<col>.iloc per match: the pandas lookups were 0.43 s of a 1.1 s call on the sample
    # export (measured 2026-12-10)
    score, name, kind = sites.score.to_numpy(float), sites.name.tolist(), sites.kind.tolist()
    rows = []
    for v, w in zip(m, alt):
        row = {'csi_n': 0, 'csi_name': None, 'csi_kind': None, 'csi_score': np.nan, 'csi_dist_mi': np.nan,
               'csi_low': np.nan, 'csi_band': 'none', 'csi_far_mi': np.nan, 'csi_both_ways': not np.isnan(w)}
        spots = [x for x in (v, w) if not np.isnan(x)]
        if not spots or not len(sm):
            rows.append(row)
            continue
        idx, best = set(), {}
        for x in spots:
            i, j = np.searchsorted(sm, x - window), np.searchsorted(sm, x + window, side='right')
            for k in range(i, j):
                idx.add(k)
                best[k] = min(best.get(k, np.inf), abs(sm[k] - x))
            k = np.searchsorted(sm, x)
            far = min(abs(sm[y] - x) for y in (k - 1, k) if 0 <= y < len(sm))
            row['csi_far_mi'] = far if np.isnan(row['csi_far_mi']) else min(row['csi_far_mi'], far)
        if idx:
            a = min(idx, key=best.get)
            s = score[sorted(idx)]
            low = float(np.nanmin(s)) if (~np.isnan(s)).any() else np.nan  # pandas' min: NaN scores skipped
            row.update(csi_n=len(idx), csi_name=name[a], csi_kind=kind[a], csi_score=float(score[a]),
                       csi_dist_mi=float(best[a]), csi_low=low, csi_band=band(low))
        rows.append(row)
    return pd.DataFrame(rows)
