"""Everything app.py needs that is not drawing: reference data, the camping rule at a trail mile,
map positions for comments, and the label store.

Labels live in state/labels.csv on this machine (gitignored by this folder's .gitignore).
They are stealth-site evidence: never commit them, never upload them anywhere but where ATC keeps them.
"""
import datetime as dt
import json
import os

import numpy as np
import pandas as pd
import atc_rules
import classifier
import csi
import evaluate
import geo

STATE_DIR = 'state'
LABELS_PATH = f'{STATE_DIR}/labels.csv'
MAPPING_PATH = f'{STATE_DIR}/mapping.json'
METRICS_PATH = f'{STATE_DIR}/last_metrics.json'
LABEL_COLS = ['comment_id', 'label', 'source', 'labeled_on', 'waypoint', 'text', 'note']

def ourhike_clubs(folder=geo.OURHIKE):
    """(start_mile, end_mile, acronym, name) per stretch of OurHike's club_sections.json, OurHike miles."""
    doc = json.load(open(f'{folder}/club_sections.json'))
    return sorted((s['start_mile'], s['end_mile'], c['acronym'], c['name']) for c in doc['clubs'] for s in c['stretches'])


RULE_LABEL = {'prohibited': 'No dispersed camping', 'allowed with conditions': 'Allowed with conditions',
              'unknown': 'Rule not confirmed'}
# The wireframes' rule colours (ResultsMap.dc.html), the owner's choice on 2026-12-10 over red and amber: rust
# #B4471C prohibited, green #2F7D57 allowed with conditions, grey #8C958F not confirmed.
RULE_COLOR = {'prohibited': [180, 71, 28], 'allowed with conditions': [47, 125, 87], 'unknown': [140, 149, 143]}


class Reference:
    def __init__(self, ref='reference', layers='data/layers'):
        self.sites = classifier.load_sites(ref)
        self.stretches = pd.read_csv(f'{ref}/camping_stretches.csv').sort_values('mile_start').reset_index(drop=True)
        self.stretch_geo = json.load(open(f'{ref}/camping_stretches.geojson'))
        self.scale = geo.MileScale.from_json(json.load(open(f'{ref}/mile_scale.json')))
        self.route = geo.load_route()
        self.states = json.load(open(f'{layers}/states.geojson'))
        self.ourhike_release = json.load(open(f'{geo.OURHIKE}/manifest.json')).get('release')
        self.club_geo = self._club_paths()
        self.atc_hidden = evaluate.read_labels(f'{ref}/labels_atc_hidden.csv')
        self.claude = evaluate.read_labels(f'{ref}/labels_claude_reading.csv')
        # sites that only have a FarOut mile get a position from the route
        miss = self.sites.lon.isna() & self.sites.mile.notna()
        if miss.any():
            lon, lat = self.position(self.sites.loc[miss, 'mile'])
            self.sites.loc[miss, 'lon'], self.sites.loc[miss, 'lat'] = lon, lat

    def rule_at(self, miles):
        """Camping rule, land unit and club at FarOut 2026 miles. NaN miles get blanks."""
        m = pd.to_numeric(pd.Series(miles), errors='coerce').to_numpy()
        s = self.stretches
        i = np.searchsorted(s.mile_start.to_numpy(), m, side='right') - 1
        ok = ~np.isnan(m) & (i >= 0) & (m <= s.mile_end.max())
        i = np.where(ok, i, 0)
        pick = lambda col: np.where(ok, s[col].to_numpy()[i], None)
        return pd.DataFrame({'rule': pick('dispersed_camping'), 'land_unit': pick('land_unit'),
                             'land_manager': pick('land_manager'), 'club': pick('club_acronym'),
                             'rule_source': pick('source_url'), 'stretch_id': pick('stretch_id')})

    def position(self, miles):
        """lon, lat on the route for FarOut 2026 miles (NaN stays NaN)."""
        m = pd.to_numeric(pd.Series(miles), errors='coerce').to_numpy(float)
        lon, lat = self.route.points(self.scale.to_raw(np.nan_to_num(m, nan=0.0)))
        lon[np.isnan(m)], lat[np.isnan(m)] = np.nan, np.nan
        return lon, lat

    def _club_paths(self):
        """OurHike's club sections (club_sections.json, OurHike miles) as paths along the route, for the map."""
        lo, hi = (float(x) for x in self.scale.to_raw([self.stretches.mile_start.min(), self.stretches.mile_end.max()]))
        out = []
        for a, b, acr, name in ourhike_clubs():
            a, b = max(a, lo), min(b, hi)
            if b <= a:
                continue
            fa, fb = (float(x) for x in self.scale.to_farout([a, b]))
            out.append({'path': self.route.substring_ll(a, b), 'club': acr, 'label': name,
                        'line2': 'Maintaining club (OurHike club sections)', 'line3': f'mile {fa:.1f}–{fb:.1f}'})
        return out


ACRONYMS = {'APPA', 'GRSM', 'SHEN', 'BLRI', 'HAFE', 'CHOH', 'DEWA', 'ANJO', 'ANTI', 'CATO', 'KAWO', 'MABI', 'DEP', 'DEM',
            'DCR', 'DOT', 'FWELE', 'NRCS', 'DEC', 'ROW', 'LLC', 'ATC', 'SWCD', 'NLT', 'NH', 'NY', 'II', 'III'}


def manager_name(admin):
    """ATC's ADMIN value ('UNITED STATES FOREST SERVICE - WHITE MOUNTAIN') in title case for the table, with park and
    agency codes kept in capitals ('National Park Service - APPA')."""
    if not admin:
        return None
    return ' '.join(w.upper() if w.upper() in ACRONYMS else w.capitalize() for w in str(admin).split(' '))


class TrailRules:
    """ATC's camping rules, ATC's land managers and OurHike's clubs at every tenth of a mile of the whole trail.

    Built from the downloads (data_cache): the tenth-mile grid of AT_Lands managers and states, ATC's rows placed on
    it (atc_rules.place, after atc_rules.resolve re-anchors the spans on this year's trail) and OurHike's
    club_sections.json. Miles here are OurHike's; app_support's callers convert a comment's FarOut mile first."""

    def __init__(self, grid, placed, entries, route, clubs):
        self.miles = np.asarray(placed.miles, float)
        self.category = np.asarray(placed.category, object)
        self.rows = placed.rows
        self.admin = [g['admin'] for g in grid]
        self.state = [g.get('state') for g in grid]
        self.area = {atc_rules.row_key(e): e['area'] for e in entries}
        self.route = route
        self.clubs = clubs  # [(start, end, acronym, name)], OurHike miles

    def _index(self, miles):
        m = np.asarray(miles, float)
        i = np.clip(np.round((np.nan_to_num(m, nan=0.0) - self.miles[0]) / 0.1).astype(int), 0, len(self.miles) - 1)
        ok = ~np.isnan(m) & (m >= self.miles[0] - 0.05) & (m <= self.miles[-1] + 0.15)
        return i, ok

    def club_at(self, miles):
        """The club whose section holds each mile (the first listed, where two overlap), None where none does."""
        m = np.asarray(miles, float)
        out = np.full(len(m), None, dtype=object)
        for a, b, acr, _ in reversed(self.clubs):  # reversed, so the first listed is written last and wins
            out[(m >= a) & (m < b)] = acr  # NaN compares False either way, so a missing mile gets no club
        return out.tolist()

    def at(self, miles):
        """Rule, land manager, ATC area and club at OurHike miles (NaN or off the trail's ends gives blanks).
        rule uses app_support's words ('prohibited', 'allowed with conditions', 'unknown'), so RULE_LABEL and
        RULE_COLOR apply unchanged."""
        i, ok = self._index(miles)
        rule = [atc_rules.LABEL[self.category[j]] if k else None for j, k in zip(i, ok)]
        rows = [self.rows[j] if k else [] for j, k in zip(i, ok)]
        return pd.DataFrame({
            'rule': rule,
            'land_manager': [manager_name(self.admin[j]) if k else None for j, k in zip(i, ok)],
            'land_unit': [' · '.join(self.area[r] for r in rr) or None for rr in rows],
            'club': self.club_at(np.where(ok, np.asarray(miles, float), np.nan)),
            'rule_source': [atc_rules.PAGE_URL if rr else None for rr in rows],
            'stretch_id': [' '.join(rr) or None for rr in rows]})

    def stretches(self, lo, hi):
        """Runs of the trail between OurHike miles lo and hi with one rule and the same deciding rows, for the map
        and the strip: [{start, end, rule, land_unit, land_manager}] (manager: the most common one in the run)."""
        i0, i1 = self._index([lo, hi])[0]
        out, start = [], i0
        for j in range(i0 + 1, i1 + 2):
            if j > i1 or self.category[j] != self.category[start] or self.rows[j] != self.rows[start]:
                admins = [a for a in self.admin[start:j] if a]
                out.append({'start': float(self.miles[start]), 'end': float(self.miles[j - 1]) + 0.1,
                            'rule': atc_rules.LABEL[self.category[start]],
                            'land_unit': ' · '.join(self.area[r] for r in self.rows[start]) or '',
                            'land_manager': manager_name(max(set(admins), key=admins.count)) if admins else ''})
                start = j
        return out


def with_trail_rules(c, ref, rules):
    """Replace the comments' rule columns (from the NJ-MA reference table) with the whole-trail ones."""
    keep = c.drop(columns=[x for x in ('rule', 'land_unit', 'land_manager', 'club', 'rule_source', 'stretch_id',
                                       'camping_rule') if x in c.columns])
    est = pd.to_numeric(c.est_mile, errors='coerce').to_numpy(float)
    oh = np.asarray(ref.scale.to_raw(np.nan_to_num(est, nan=0.0)), float)
    oh[np.isnan(est)] = np.nan
    r = rules.at(oh)
    r.index = c.index
    out = pd.concat([keep, r], axis=1)
    out['camping_rule'] = lookup(out.rule, RULE_LABEL, 'No trail mile')
    return out


def lookup(values, mapping, default=None):
    """A dict lookup over a column, done in plain Python.

    Not Series.map(dict).fillna(...): on pandas 3.1 with pyarrow installed (what `pip install -r
    requirements.txt` gives), mapping a string column through a dict that matches nothing returns a
    pyarrow null column, and fillna on it raises ArrowNotImplementedError ("NumPyConverter doesn't
    implement <null> conversion"). That is the step-3 crash reported 2026-12-10, reproduced on pandas
    3.1.2 / pyarrow 26.0.1; pandas 3.0.5 did not raise.
    """
    return [mapping.get(v, default) if not is_missing(v) else default for v in values]


def is_missing(v):
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def enrich(c, ref):
    """Add the camping rule and a map position to classified comments (positions use est_mile)."""
    out = c.copy()
    r = ref.rule_at(out.est_mile)
    r.index = out.index
    out = pd.concat([out, r], axis=1)
    out['camping_rule'] = lookup(out.rule, RULE_LABEL, 'No trail mile')
    out['lon'], out['lat'] = np.nan, np.nan
    need = out.camping_related.astype(bool) & out.est_mile.notna()  # only these can reach the map
    out.loc[need, 'lon'], out.loc[need, 'lat'] = ref.position(out.loc[need, 'est_mile'])
    return out


def csi_columns(c, ref, sites):
    """The CSI sites near each comment (csi.near), aligned to c's index.

    A comment is placed where the classifier placed it: its waypoint's mile plus the offset it states, or the
    waypoint itself when it states none (est_mile). That FarOut 2026 mile goes onto OurHike's miles through the
    export's mile scale, where the CSI sites already are. An offset whose direction depends on the writer's
    direction of travel ("0.1 past the stream") is also read the other way (csi.both_ways)."""
    est = pd.to_numeric(c.est_mile, errors='coerce').to_numpy(float)
    off = pd.to_numeric(c.offset_mi, errors='coerce').to_numpy(float)
    two = np.array([csi.both_ways(t) for t in c.offset_text], bool) & ~np.isnan(off)
    other = np.where(two, pd.to_numeric(c.mile, errors='coerce').to_numpy(float) - off, np.nan)

    def to_trail(m):
        out = np.asarray(ref.scale.to_raw(np.nan_to_num(m, nan=0.0)), float)
        out[np.isnan(m)] = np.nan
        return out
    # user-created sites only, placed at the FarOut mile in their name where they carry one (the maintainer's
    # choice by poll, 2026-12-10, after the match research): a poor club or agency campsite no longer marks a
    # comment near it as Poor
    mine = sites[sites.kind.eq('user-created')] if 'kind' in sites.columns else sites
    shift = csi.edition_shift(c) if {'mile_raw', 'mile_edition', 'waypoint'} <= set(c.columns) else None
    if shift is not None and len(mine):
        mine = csi.place_by_name_mile(mine, ref.scale, shift)
    r = csi.near(to_trail(est), mine.reset_index(drop=True), other_miles=to_trail(other))
    r.index = c.index
    return r


# ------------------------------------------------------------------ labels

def empty_labels():
    return pd.DataFrame(columns=LABEL_COLS, dtype=str)


def load_saved_labels():
    if os.path.exists(LABELS_PATH):
        return pd.read_csv(LABELS_PATH, dtype=str).reindex(columns=LABEL_COLS)
    return empty_labels()


def save_labels(labels):
    os.makedirs(STATE_DIR, exist_ok=True)
    labels.reindex(columns=LABEL_COLS).to_csv(LABELS_PATH, index=False)


def labels_from_upload(file, classified):
    """A reviewer's labels file in any shape evaluate.read_labels accepts, resolved to comment IDs."""
    tmp = pd.read_csv(file, dtype=str)
    path = os.path.join(STATE_DIR, '_upload.csv')
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp.to_csv(path, index=False)
    lab = evaluate.read_labels(path)
    os.remove(path)
    j, unmatched = evaluate.attach(classified, lab)
    src = tmp['source'].reindex(j.index) if 'source' in tmp.columns else None
    out = pd.DataFrame({'comment_id': j.comment_id, 'label': j.label,
                        'source': src.fillna('reviewer (uploaded)') if src is not None else 'reviewer (uploaded)',
                        'labeled_on': dt.date.today().isoformat(), 'waypoint': j.waypoint, 'text': j.text, 'note': ''})
    return out[out.label.isin(['0', '1'])], unmatched


def merge_labels(old, new):
    both = pd.concat([old, new], ignore_index=True)
    return both.drop_duplicates('comment_id', keep='last').reset_index(drop=True)


def load_mapping():
    return json.load(open(MAPPING_PATH)) if os.path.exists(MAPPING_PATH) else None


def save_mapping(mapping):
    os.makedirs(STATE_DIR, exist_ok=True)
    json.dump(mapping, open(MAPPING_PATH, 'w'), indent=1)


def load_last_metrics():
    return json.load(open(METRICS_PATH)) if os.path.exists(METRICS_PATH) else None


def save_metrics(m):
    os.makedirs(STATE_DIR, exist_ok=True)
    json.dump(m, open(METRICS_PATH, 'w'), indent=1)
