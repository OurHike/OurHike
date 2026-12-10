"""Everything app.py needs that is not drawing: reference data, the camping rule at a trail mile,
map positions for comments, and the label store.

Labels live in state/labels.csv on this machine (gitignored by this folder's .gitignore).
They are stealth-site evidence: never commit them, never upload them anywhere but where ATC keeps them.
"""
import datetime as dt
import io
import json
import os
import tempfile
import threading

import numpy as np
import pandas as pd
import atc_rules
import csi
import evaluate
import geo

STATE_DIR = 'state'
LABELS_PATH = f'{STATE_DIR}/labels.csv'
MAPPING_PATH = f'{STATE_DIR}/mapping.json'
LABEL_COLS = ['comment_id', 'label', 'source', 'labeled_on', 'waypoint', 'text', 'note']
KEPT = 'kept in the hide list'  # the source of a label made by downloading the hide list (app.keep_as_labels, #2097)

def ourhike_clubs(folder):
    """(start_mile, end_mile, acronym, name) per stretch of OurHike's club_sections.json, OurHike miles."""
    doc = json.load(open(f'{folder}/club_sections.json'))
    return sorted((s['start_mile'], s['end_mile'], c['acronym'], c['name']) for c in doc['clubs'] for s in c['stretches'])


RULE_LABEL = {'prohibited': 'No dispersed camping', 'allowed with conditions': 'Allowed with conditions',
              'unknown': 'Rule not confirmed'}
# The wireframes' rule colours (ResultsMap.dc.html), the owner's choice on 2026-12-10 over red and amber: rust
# #B4471C prohibited, green #2F7D57 allowed with conditions, grey #8C958F not confirmed.
RULE_COLOR = {'prohibited': [180, 71, 28], 'allowed with conditions': [47, 125, 87], 'unknown': [140, 149, 143]}


SITE_KINDS = {'Shelter': 'shelter', 'Campsite': 'campsite'}  # export waypoint type -> OurHike POI kind
MATCH_MI = 1.0    # first pass: how far an export site waypoint may sit from an OurHike site of its kind to pair with it
REMATCH_MI = 0.5  # later passes, once the offset curve says where each site should be
STRAY_MI = 0.6    # an anchor whose offset strays this far from its neighbours' median is taken for a wrong pairing and
                  # dropped. Not lower: on the sample export (NJ-MA, measured 2026-12-10) three real anchors sit 0.36-0.50
                  # mi off their neighbours, and scored against the 197 CSI sites whose names carry a FarOut mile, a
                  # 0.3 cut that dropped them raised the 90th-percentile error from 0.39 to 0.53 mi. At 0.6 the fit keeps
                  # all 38 anchors of the hand-checked scale it replaces and scores the same. @unvalidated as a guard:
                  # no wrong pairing has been seen yet for it to catch.
SPAN_MI = 15      # the neighbours an anchor is compared with, either side
NEAR_EXPORT_MI = 10  # the official sites the classifier reads: the export's own stretch and this much either side.
                     # Reasoned: classifier.Rules matches a site's name only within 8 mi of a comment's mile, so 10
                     # leaves nothing out for a comment with a mile. A comment without one matched a name anywhere
                     # on the list, and the hand-kept list this replaces held only the export's stretch, so this
                     # keeps that reading. Measured on the sample export (2026-12-10): 57 of OurHike's 512 sites,
                     # identical classifications, and classify() takes 0.40 s instead of 3.63 s.


def ourhike_sites(folder):
    """OurHike's shelters and campsites (poi_shelter.geojson, poi_campsite.geojson): name, kind, lon, lat and raw_mile,
    the OurHike trail mile OurHike gives each site, sorted by mile."""
    rows = []
    for kind, f in (('shelter', 'poi_shelter.geojson'), ('campsite', 'poi_campsite.geojson')):
        path = os.path.join(folder, f)
        if not os.path.exists(path):
            continue
        with open(path, encoding='utf-8') as fh:
            for x in json.load(fh)['features']:
                p = x['properties']
                rows.append({'name': p.get('name'), 'kind': kind, 'lon': p.get('lon'), 'lat': p.get('lat'),
                             'raw_mile': p.get('mile')})
    out = pd.DataFrame(rows, columns=['name', 'kind', 'lon', 'lat', 'raw_mile'])
    return out.dropna(subset=['raw_mile', 'name']).sort_values('raw_mile').reset_index(drop=True)


def export_sites(d):
    """The export's own Shelter and Campsite waypoints with a trail mile: waypoint, kind and mile (each waypoint's most
    common mile on the newest edition, atc_export.normalize_miles). Temporary IDs are left out."""
    s = d[d.wtype.isin(list(SITE_KINDS)) & d.mile.notna() & ~d.temporary_wp.astype(bool)]
    if s.empty:
        return pd.DataFrame(columns=['waypoint', 'kind', 'mile'])
    g = s.groupby('waypoint').agg(kind=('wtype', 'first'), mile=('mile', lambda m: m.mode().iloc[0]))
    g['kind'] = g.kind.map(SITE_KINDS)
    return g.reset_index().sort_values('mile').reset_index(drop=True)


def fit_mile_scale(ex, oh, rounds=3):
    """The FarOut-to-OurHike MileScale for one export, and the anchors it rests on.

    Each export Shelter/Campsite waypoint is paired with the nearest OurHike site of the same kind (one to one,
    closest pairs first), first within MATCH_MI of its own mile, then within REMATCH_MI of where the offset curve
    of the previous pass puts it. An anchor whose offset strays more than STRAY_MI from the median of its neighbours
    within SPAN_MI is dropped. On the sample export (NJ-MA, measured 2026-12-10) this finds the same 38 anchors as the
    hand-checked scale it replaces (reference/mile_scale.json, built with names read in comments): every comment's
    camping rule and club is unchanged, and the CSI band changes for 52 comments at one waypoint, where two shelters
    0.085 mi apart now pair the other way (none of the 52 is flagged).

    Returns (scale, anchors). With fewer than two anchors the scale is the identity, FarOut mile = OurHike mile:
    the two agree within 0.50 mi wherever the sample export could compare them."""
    cols = ['waypoint', 'name', 'kind', 'farout_mile', 'raw_mile', 'offset_mi']
    off_at = lambda m: np.zeros(len(np.atleast_1d(m)))  # noqa: E731 - the curve before any anchor
    window, kept = MATCH_MI, pd.DataFrame(columns=cols)
    for _ in range(rounds):
        pairs = []
        for kind in SITE_KINDS.values():
            e, o = ex[ex.kind.eq(kind)], oh[oh.kind.eq(kind)]
            if e.empty or o.empty:
                continue
            om = o.raw_mile.to_numpy(float)
            want = e.mile.to_numpy(float) - off_at(e.mile.to_numpy(float))
            j = np.clip(np.searchsorted(om, want), 1, max(len(om) - 1, 1)) if len(om) > 1 else np.zeros(len(want), int)
            if len(om) > 1:
                j = np.where(np.abs(om[j - 1] - want) <= np.abs(om[j] - want), j - 1, j)
            dist = np.abs(om[j] - want)
            pairs += [(wi, oi, dd) for wi, oi, dd in zip(e.index, o.index[j], dist) if dd <= window]
        used_e, used_o, keep = set(), set(), []
        for wi, oi, _ in sorted(pairs, key=lambda x: x[2]):
            if wi not in used_e and oi not in used_o:
                used_e.add(wi)
                used_o.add(oi)
                keep.append((wi, oi))
        m = pd.DataFrame({'waypoint': ex.loc[[k[0] for k in keep], 'waypoint'].to_numpy(),
                          'name': oh.loc[[k[1] for k in keep], 'name'].to_numpy(),
                          'kind': oh.loc[[k[1] for k in keep], 'kind'].to_numpy(),
                          'farout_mile': ex.loc[[k[0] for k in keep], 'mile'].to_numpy(float),
                          'raw_mile': oh.loc[[k[1] for k in keep], 'raw_mile'].to_numpy(float)}, columns=cols[:-1])
        m = m.sort_values('raw_mile').reset_index(drop=True)
        m['offset_mi'] = m.farout_mile - m.raw_mile
        if len(m):
            near = [np.median(m.offset_mi[(m.raw_mile - r).abs() <= SPAN_MI]) for r in m.raw_mile]
            m = m[(m.offset_mi - near).abs() <= STRAY_MI].reset_index(drop=True)
        kept = m
        if len(kept) >= 2:
            at, oo = (kept.raw_mile + kept.offset_mi).to_numpy(float), kept.offset_mi.to_numpy(float)
            off_at = lambda x, at=at, oo=oo: np.interp(np.atleast_1d(np.asarray(x, float)), at, oo)  # noqa: E731
        window = REMATCH_MI
    if len(kept) < 2:
        return geo.MileScale([0.0, 1.0], [0.0, 1.0]), kept
    return geo.MileScale(kept.raw_mile.to_numpy(float), kept.farout_mile.to_numpy(float)), kept


class Reference:
    """What one export is read against: OurHike's official shelters and campsites on the export's own FarOut miles,
    the mile scale between the two, and OurHike's whole trail line for map positions. Built at run time from the
    export and the OurHike download (data_cache.ourhike), so nothing is read from a folder kept by hand."""

    def __init__(self, sites, scale, route, anchors):
        self.scale, self.route, self.anchors = scale, route, anchors
        self.sites = sites.assign(mile=np.round(np.asarray(scale.to_farout(sites.raw_mile.to_numpy(float)), float), 2))

    @classmethod
    def build(cls, d, ourhike_dir, route):
        oh = ourhike_sites(ourhike_dir)
        scale, anchors = fit_mile_scale(export_sites(d), oh)
        return cls(oh, scale, route, anchors)

    def sites_near(self, d):
        """The official sites within NEAR_EXPORT_MI of the export's own miles: the list the classifier reads. An
        export with no miles at all gets every site."""
        m = pd.to_numeric(d.mile, errors='coerce').dropna()
        if m.empty:
            return self.sites
        return self.sites[self.sites.mile.between(m.min() - NEAR_EXPORT_MI, m.max() + NEAR_EXPORT_MI)].reset_index(drop=True)

    def position(self, miles):
        """lon, lat on the route for FarOut 2026 miles (NaN stays NaN)."""
        m = pd.to_numeric(pd.Series(miles), errors='coerce').to_numpy(float)
        lon, lat = self.route.points(self.scale.to_raw(np.nan_to_num(m, nan=0.0)))
        lon[np.isnan(m)], lat[np.isnan(m)] = np.nan, np.nan
        return lon, lat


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
    """Add a map position to classified comments (from est_mile), and the rule columns as "not confirmed" until
    ATC's land managers are loaded and with_trail_rules fills them."""
    out = c.copy()
    out['rule'] = np.where(out.est_mile.notna(), 'unknown', None)
    for col in ('land_unit', 'land_manager', 'club', 'rule_source', 'stretch_id'):
        out[col] = None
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


def csv_text(data):
    """A CSV's bytes as text: UTF-8 (a byte-order mark dropped), else cp1252, which is what Excel's 'CSV (Comma
    delimited)' writes on Windows; the same reading as atc_export.read_any. Raises UnicodeDecodeError when it is
    neither."""
    if isinstance(data, str):
        return data
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('cp1252')


def read_saved_labels():
    """(labels, moved_to): state/labels.csv, or no labels when there is none.

    A file that cannot be read as labels (empty, not parseable as CSV, in neither encoding csv_text reads, or without
    comment_id and label columns) is renamed to state/labels.unreadable-<date>-<time>.csv and no labels are returned,
    with moved_to its new path: the app still starts, and the next save_labels does not write over what the file
    held. A file cut short between two fields still parses and loads without the rest of its last row; save_labels
    no longer leaves one behind, but one already on disk is not detected."""
    try:
        with open(LABELS_PATH, 'rb') as fh:
            data = fh.read()
    except FileNotFoundError:
        return empty_labels(), None
    try:
        lab = pd.read_csv(io.StringIO(csv_text(data)), dtype=str)
        if not {'comment_id', 'label'} <= set(lab.columns):
            raise ValueError('no comment_id and label columns')
    except ValueError:  # pandas' EmptyDataError and ParserError, and UnicodeDecodeError, are all ValueErrors
        moved_to = f'{STATE_DIR}/labels.unreadable-{dt.datetime.now():%Y%m%d-%H%M%S}.csv'
        os.replace(LABELS_PATH, moved_to)
        return empty_labels(), moved_to
    return lab.reindex(columns=LABEL_COLS), None


def load_saved_labels():
    """read_saved_labels' labels alone, for app.py's caller, which does not yet say where an unreadable file went."""
    return read_saved_labels()[0]


_SAVE_LOCK = threading.Lock()


def save_labels(labels, changed_ids=None):
    """Write state/labels.csv whole or not at all, and return the labels written.

    The file is written beside the store, then renamed over it, so a write cut short leaves the last complete file in
    place. With changed_ids, only those comments' labels are taken from `labels`, merged onto the store as it is on
    disk now: a correction another browser tab saved since this one read the store is kept, not written over with
    what this tab read at start. A comment both tabs changed keeps the last save's label. Rows only `labels` has are
    kept as well, so a store that is missing or unreadable loses nothing this tab holds. An unreadable one is set aside
    by read_saved_labels as at start, but nothing tells the reviewer: app.py reports a set-aside store only when a
    session first reads it. Without changed_ids, `labels` is written whole, and the last save wins.

    The lock makes each read, merge and write one step for every browser tab of one `streamlit run`: Streamlit runs
    each tab's script in a thread of the one server process. Two separate `streamlit run`s on the same state/ folder
    can still both read before either writes."""
    with _SAVE_LOCK:
        if changed_ids is not None:
            changed = labels.comment_id.isin(list(changed_ids))
            disk = read_saved_labels()[0]
            mine = labels[changed]
            # a kept label is the rules' answer left standing, never the reviewer's: it does not write over a label
            # stored since this tab read the store, such as another tab's correction
            if len(disk):
                stored = set(disk.comment_id[disk.source.astype(object).ne(KEPT)])
                mine = mine[~(mine.source.astype(object).eq(KEPT) & mine.comment_id.isin(stored))]
            labels = merge_labels(merge_labels(labels[~changed], disk), mine)
        out = labels.reindex(columns=LABEL_COLS).reset_index(drop=True)
        os.makedirs(STATE_DIR, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=STATE_DIR, prefix='labels.', suffix='.tmp')
        os.close(fd)
        try:
            out.to_csv(tmp, index=False)
            os.replace(tmp, LABELS_PATH)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    return out


def labels_from_upload(file, classified):
    """A reviewer's labels file (Streamlit's upload, or any buffer with getvalue()) in any shape evaluate.read_labels
    accepts, resolved to comment IDs: (labels, unmatched).

    Each comment keeps the source, labeled_on and note of the uploaded row it matched, where the file has those
    columns. With no labeled_on the date is left blank, not today's: nobody knows when those labels were made, and
    merge_upload must not take them for newer than a correction already stored.

    Read in memory, in UTF-8 or cp1252 (csv_text); nothing is written to disk. Raises ValueError naming the file when
    it cannot be read as labels: empty, not CSV, in neither encoding, or with no label column or no comment ID and
    no text column. pandas' EmptyDataError and ParserError are ValueErrors, so a caller catches the one class."""
    name = getattr(file, 'name', None) or 'the labels file'
    try:
        text = csv_text(file.getvalue())
    except UnicodeDecodeError as e:
        raise ValueError(f'{name}: neither UTF-8 nor cp1252 text') from e
    buf = io.StringIO(text)
    try:
        rows = pd.read_csv(io.StringIO(text), dtype=str)
        lab = evaluate.read_labels(buf)  # one row per row of `rows`, on the same index
    except ValueError as e:
        # read_labels starts its message with what it read, which is buf here: put the file's name in its place
        raise ValueError(f'{name}: {str(e).removeprefix(f"{buf}: ")}') from e
    # evaluate.attach copies each matched label row's `label` onto its comments and nothing else of the row, and
    # renumbers what it returns. So the row's own index goes in as its label, and each comment's label, source, date
    # and note are then read from the uploaded row it matched, not from whichever row sits at the same position.
    j, unmatched = evaluate.attach(classified, lab.assign(label=lab.index))
    row = j.label.to_numpy()

    def from_file(col, blank):
        v = rows[col].fillna(blank) if col in rows.columns else pd.Series(blank, index=rows.index)
        return v.loc[row].to_numpy()
    out = pd.DataFrame({'comment_id': j.comment_id.to_numpy(), 'label': lab.label.loc[row].to_numpy(),
                        'source': from_file('source', 'reviewer (uploaded)'), 'labeled_on': from_file('labeled_on', ''),
                        'waypoint': j.waypoint.to_numpy(), 'text': j.text.to_numpy(), 'note': from_file('note', '')})
    return out[out.label.isin(['0', '1'])].reset_index(drop=True), unmatched


def merge_labels(old, new):
    """new's labels over old's, comment by comment, whatever their dates: for the reviewer's own clicks on step 3
    (app.set_label), which always win. An uploaded file's labels go through merge_upload."""
    both = pd.concat([old, new], ignore_index=True)
    return both.drop_duplicates('comment_id', keep='last').reset_index(drop=True)


def merge_upload(old, new):
    """An uploaded file's labels (labels_from_upload) merged into the stored ones: (labels, kept_out).

    An uploaded row replaces the stored label for its comment only when its labeled_on is the same day or later. A
    row with no labeled_on, or one not written YYYY-MM-DD, counts as older than any dated label, so re-uploading an
    older file never undoes a later correction. kept_out counts the uploaded rows that lost to a later label."""
    both = pd.concat([old.assign(_up=False), new.assign(_up=True)], ignore_index=True)
    when = pd.to_datetime(both.labeled_on, errors='coerce', format='%Y-%m-%d')
    # a stored kept label (KEPT, #2097) is the rules' answer left standing, so any uploaded label replaces it, dated or
    # not: it goes first of all. Then oldest first and undated before the dated, stable so that on the same day the
    # upload still comes after what is stored.
    kept = (~both._up & both.source.astype(object).eq(KEPT)).to_numpy()
    order = pd.DataFrame({'k': ~kept, 'w': when}).sort_values(['k', 'w'], na_position='first', kind='stable').index
    out = both.loc[order].drop_duplicates('comment_id', keep='last').sort_index()
    kept_out = len(new) - int(out._up.sum())
    return out.drop(columns='_up').reset_index(drop=True), kept_out


def load_mapping():
    return json.load(open(MAPPING_PATH)) if os.path.exists(MAPPING_PATH) else None


def save_mapping(mapping):
    os.makedirs(STATE_DIR, exist_ok=True)
    json.dump(mapping, open(MAPPING_PATH, 'w'), indent=1)
