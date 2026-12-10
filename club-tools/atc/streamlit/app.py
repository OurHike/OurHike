"""Stealth Site Screener: FarOut comment review for ATC.

    cd club-tools/atc/streamlit && streamlit run app.py

Runs on this machine only. The export is uploaded on step 1 and held in memory; what the app writes (labels in
state/, the downloads in cache/) is kept in this folder's gitignored folders (.gitignore), and the app sends it
nowhere (a synced folder, such as OneDrive, copies it as it would any other file). The map draws no
third-party basemap unless the reviewer turns one on, so viewing a cluster does not ask a tile server for
that area.
"""
import contextlib
import datetime as dt
import html
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import altair as alt
import numpy as np
import pandas as pd
import pydeck as pdk
import streamlit as st

os.chdir(os.path.dirname(os.path.abspath(__file__)))

import app_support as A  # noqa: E402
import atc_export  # noqa: E402
import classifier  # noqa: E402
import csi  # noqa: E402
import atc_rules  # noqa: E402
import data_cache  # noqa: E402
import geo  # noqa: E402
import how_it_works as H  # noqa: E402
import evaluate  # noqa: E402
import look  # noqa: E402

# 300px, not the wireframes' 240: at 17px the four steps fit one line only from 300 (measured 2026-12-10, 260-290 wrap
# 'Improve classifier'); an int is a starting width, and the owner can still drag or collapse it
st.set_page_config(page_title='Stealth Site Screener', page_icon='⛺', layout='wide', initial_sidebar_state=300)
st.html(look.CSS)  # the wireframes' cards and action bar; the theme is in .streamlit/config.toml

# order matters: look.CSS sets the fifth item (Camping rules) apart by position ([data-testid="stRadioGroup"] >
# div:nth-child(5)), so a step added before it would move that rule line; How it works comes after it
STEPS = {1: 'Upload & map', 2: 'Data checks', 3: 'Review flags', 4: 'Improve classifier', 5: 'Camping rules',
         6: 'How it works'}
TABS = ['Flagged', 'Needs a look', 'Not flagged', 'Already hidden']
LEVEL_BADGE = {'PASS': ':green-badge[PASS]', 'WARNING': ':orange-badge[WARNING]', 'INFO': ':blue-badge[INFO]',
               'BLOCKER': ':red-badge[BLOCKER]'}
LEVEL_ICON = {'PASS': '✓', 'WARNING': '!', 'INFO': 'i', 'BLOCKER': '✕'}


# ------------------------------------------------------------------ state and cached work

def ourhike_key():
    """OurHike's download folder and when it was last saved (data_cache writes saved.json last, on every update), or
    None until it has arrived: the cache key of everything read from it, so a new release rebuilds them."""
    t = (ss.get('data_status') or {}).get('ourhike')
    f = os.path.join(t.path, 'saved.json') if t and t.usable else None
    return (str(t.path), os.path.getmtime(f)) if f and os.path.exists(f) else None


@st.cache_data(show_spinner=False)
def site_count(folder, mtime):
    return len(A.ourhike_sites(folder))


@st.cache_data(show_spinner=False)
def read_file(data, name):
    return atc_export.read_any(io.BytesIO(data), name=name)


@st.cache_data(show_spinner=False)
def prepared(data, name, mapping_items):
    """The export mapped, checked (step 2's checks) and moved onto its newest FarOut edition: (frame, checks,
    edition). Needs no download, so step 2 works while they run."""
    raw = read_file(data, name)
    mapping = {k: (c, m) for k, c, m in mapping_items}
    d = atc_export.apply_mapping(raw, mapping)
    d, checks = atc_export.data_checks(d)
    d, edition = atc_export.normalize_miles(d)
    return d, checks, edition


@st.cache_resource(show_spinner="🥾 Lacing up: fitting the export to OurHike's trail and official sites…", max_entries=4)
def reference_for(data, name, mapping_items, okey):
    """The export's Reference (app_support.Reference): OurHike's shelters and campsites on the export's own FarOut
    miles, through a mile scale fitted on the export's Shelter and Campsite waypoints. Read-only once built."""
    return A.Reference.build(prepared(data, name, mapping_items)[0], okey[0], trail_route(*okey))


def reference():
    """The loaded export's Reference, or None before an export is mapped or OurHike's trail has arrived."""
    okey = ourhike_key()
    if okey is None or 'file' not in ss or 'mapping' not in ss:
        return None
    return reference_for(*ss.file, mapping_items(), okey)


@st.cache_data(show_spinner='🔦 Sweeping the comments for stealth sites…')
def run_pipeline(data, name, mapping_items, okey):
    d, checks, edition = prepared(data, name, mapping_items)
    ref = reference_for(data, name, mapping_items, okey)
    c = classifier.classify(d, ref.sites_near(d), stealth_tag_rule=True)
    return A.enrich(c, ref), checks, edition


def pipeline():
    """run_pipeline for the loaded export: (classified frame, checks, edition)."""
    return run_pipeline(*ss.file, mapping_items(), ourhike_key())


def csi_key():
    """Where the CSI table is and when it was saved, or None: part of csi_for's cache key, so a new edit of the
    index recomputes the matches."""
    s = (ss.get('data_status') or {}).get('csi')
    path = os.path.join(s.path, 'sites.json') if s and s.usable else None
    return (path, os.path.getmtime(path)) if path and os.path.exists(path) else None


def rules_key():
    """The files the whole-trail rules are built from, with their modification times, or None while any of them is
    missing: part of the cache key of trail_rules and rules_for, so a new download rebuilds them."""
    data = ss.get('data_status') or {}
    lands, regs_, okey = data.get('atlands'), data.get('regs'), ourhike_key()
    if not (lands and lands.usable and okey and ruleset_readable(os.path.getmtime(atc_rules.RULESET))):
        return None
    grid_file = os.path.join(lands.path, 'per_mile.json')
    page_file = os.path.join(regs_.path, 'page.html') if regs_ and regs_.usable else None
    if not os.path.exists(grid_file):
        return None
    return (grid_file, os.path.getmtime(grid_file), page_file, os.path.getmtime(page_file) if page_file else 0,
            os.path.getmtime(atc_rules.RULESET), *okey)


@st.cache_data(show_spinner=False)
def ruleset_readable(mtime):
    """Whether research/atc_camping_rules.json loads as a ruleset. A file that exists but does not (hand-edited, cut
    short) used to reach atc_rules.load_ruleset inside placed_rules and stop step 3 and the Camping rules page with a
    traceback; now rules_key() is None and the sidebar's ATC camping rules row says Not placed (data_cache.regs)."""
    try:
        return bool(atc_rules.load_ruleset())
    except (OSError, ValueError, KeyError, TypeError):
        return False


@st.cache_resource(show_spinner=False)
def trail_route(trail_dir, trail_mtime):
    """OurHike's whole trail line (geo.Route), read once per download (trail_mtime: ourhike_key's) and shared by the
    reference, placed_rules and trail_rules; reading it takes about 0.25 s (measured 2026-12-10)."""
    return geo.Route.from_ourhike(trail_dir)


@st.cache_resource(show_spinner='Placing ATC\'s camping rules on the whole trail…')
def trail_rules(key):
    """ATC's rules, ATC's land managers and OurHike's clubs on every tenth of a mile (app_support.TrailRules)."""
    placed, entries, _page, _states, _check = placed_rules(*key)
    return A.TrailRules(json.load(open(key[0])), placed, entries, trail_route(key[5], key[6]), A.ourhike_clubs(key[5]))


RULE_COLS = ['rule', 'land_unit', 'land_manager', 'club', 'rule_source', 'stretch_id', 'camping_rule']


@st.cache_data(show_spinner='Placing each comment on ATC\'s camping rules…')
def rules_for(data, name, mapping_items, okey, key):
    """The whole-trail rule columns for one export, cached with the export and the rule files."""
    c = run_pipeline(data, name, mapping_items, okey)[0]
    return A.with_trail_rules(c, reference_for(data, name, mapping_items, okey), trail_rules(key))[RULE_COLS]


@st.cache_data(show_spinner='Finding the CSI sites near each comment…')
def csi_for(data, name, mapping_items, okey, key):
    """The CSI columns for one export (app_support.csi_columns), cached with the export and the CSI table."""
    if key is None:
        sites = pd.DataFrame(columns=['trail_mile', 'name', 'kind', 'score'])
    else:
        with open(key[0], encoding='utf-8') as fh:
            sites = pd.DataFrame(json.load(fh)).sort_values('trail_mile').reset_index(drop=True)
    return A.csi_columns(run_pipeline(data, name, mapping_items, okey)[0], reference_for(data, name, mapping_items, okey),
                         sites)


ss = st.session_state
ss.setdefault('step', 1)

TIMING = bool(os.environ.get('SCREENER_TIMING'))  # SCREENER_TIMING=1: each rerun's time, by section, on stderr
_T0, _SECTIONS = time.perf_counter(), []


@contextlib.contextmanager
def timed(name):
    """Times a section of this rerun when SCREENER_TIMING is set; costs nothing otherwise."""
    if not TIMING:
        yield
        return
    t = time.perf_counter()
    try:
        yield
    finally:
        _SECTIONS.append(f'{name} {time.perf_counter() - t:.2f}')
if 'labels' not in ss:  # read once per session, not on every rerun as setdefault's argument was
    ss.labels, ss.labels_moved = A.read_saved_labels()
ss.setdefault('session_ids', [])
ss.setdefault('saved', True)
ss.setdefault('focus', None)
ss.setdefault('view', 'Table')
ss.setdefault('tab', 'Flagged')
ss.setdefault('packed', None)

# Streamlit forgets a widget's value after a run that does not draw it, so leaving a step dropped step 1's column
# picks and Remember (Back to mapping showed the guess again, and a second Run data checks saved it in place of the
# reviewer's mapping) and step 3's filters and search. Writing them back at the start of every run keeps them, as
# Streamlit's docs advise for widgets on pages that come and go. Not the map's map_<tab> selections: Streamlit
# refuses a value set for those. new_file() drops the f_ and map_ ones when another export is loaded.
KEEP = ('f_', 'search', 'remember') + tuple(f'map_{f}_' for f in atc_export.FIELDS)
for _k in [k for k in ss.keys() if k.startswith(KEEP)]:
    ss[_k] = ss[_k]


def go(step):
    ss.step = step


def mapping_items():
    return tuple((f, *ss.mapping[f]) for f in atc_export.FIELDS)


def save_corrections(extra_ids=()):
    """Write this session's corrections, and extra_ids' labels, to state/labels.csv as it is on disk now
    (app_support.save_labels merges them in, so another browser tab's saved corrections are kept). A file that cannot
    be written (open in Excel, a full disk) is said, and the corrections stay unsaved. Returns whether it was written."""
    try:
        ss.labels = A.save_labels(ss.labels, list(ss.session_ids) + list(ss.get('kept_pending', [])) + list(extra_ids))
        ss.kept_pending = []
    except OSError as e:
        st.error(f'state/labels.csv could not be written ({e.strerror or e}). If it is open in another program, close '
                 'it and save again; until then these corrections are not saved.')
        return False
    ss.saved = True
    return True


def reviewer_label_map():
    lab = ss.labels
    return dict(zip(lab.comment_id, lab.label))


def set_label(rows, value):
    today = dt.date.today().isoformat()
    new = pd.DataFrame({'comment_id': rows.comment_id, 'label': '1' if value else '0',
                        'source': 'reviewer (this session)', 'labeled_on': today,
                        'waypoint': rows.waypoint, 'text': rows.text, 'note': ''})
    ss.labels = A.merge_labels(ss.labels, new)
    ss.session_ids = list(dict.fromkeys(ss.session_ids + rows.comment_id.tolist()))
    ss.saved = False
    ss.packed = None  # the hide list already downloaded no longer matches


KEPT = A.KEPT  # the source of a label made by downloading the hide list (#2097)


def keep_as_labels(rows):
    """Label 1 for each flagged comment the reviewer left ticked in the hide list they download (#2097, the
    maintainer's choice 2026-12-10). What they kept counts as agreement in step 4's measure, whether or not they read
    it; without it step 4 measured only the corrections, every one a case where they disagreed, and read 0% both
    ways. A comment already labeled, in this tab or in the store on disk (another tab's correction), keeps its label.

    Kept labels are for measuring only: they are not corrections (ss.session_ids), they do not override the rules in
    decisions(), and they wait in ss.kept_pending until save_corrections writes them, so a failed write leaves Save
    offered rather than saying they were saved. Returns the IDs labeled."""
    have = set(ss.labels.comment_id) | set(A.read_saved_labels()[0].comment_id)
    rows = rows[~rows.comment_id.isin(have)]
    if not len(rows):
        return []
    new = pd.DataFrame({'comment_id': rows.comment_id, 'label': '1', 'source': KEPT,
                        'labeled_on': dt.date.today().isoformat(), 'waypoint': rows.waypoint, 'text': rows.text,
                        'note': ''})
    ss.labels = A.merge_labels(ss.labels, new)
    ids = new.comment_id.tolist()
    ss.kept_ids = list(dict.fromkeys(ss.get('kept_ids', []) + ids))
    ss.kept_pending = list(dict.fromkeys(ss.get('kept_pending', []) + ids))
    ss.saved = False
    return ids


def decisions(c):
    """rule_says: the rules' answer. stealth: the answer that goes in the hide list (a label wins)."""
    out = c.copy()
    out['rule_says'] = out.group.eq('Flagged')
    # a reviewer's label wins; else an already-hidden row is left out (ATC has hidden it); else the rules. A kept label
    # (#2097) is the rules' answer left standing, for measuring only: on a later export the rules decide again.
    # Plain Python, not Series.map(...).fillna(...): see app_support.lookup for the pandas 3.1 crash.
    own = ss.labels[ss.labels.source.astype(object).ne(KEPT)]
    lab = {k: v for k, v in zip(own.comment_id, own.label) if v in ('0', '1')}
    hidden = out.hidden.eq(1).to_numpy(bool)
    rule = out.rule_says.to_numpy(bool)
    ids = [None if A.is_missing(i) else str(i) for i in out.comment_id]
    out['stealth'] = np.array([lab[i] == '1' if i in lab else (False if h else r)
                               for i, h, r in zip(ids, hidden, rule)], dtype=bool)
    out['tab'] = np.where(out.hidden.eq(1), 'Already hidden', out.group)
    return out


# ------------------------------------------------------------------ sidebar

DATA_SOURCES = {'ourhike': 'OurHike trail data', 'atlands': 'ATC land managers',
                'regs': 'ATC camping rules', 'csi': 'ATC campsite index'}  # in order: atlands and csi need the trail


def data_block():
    """The DATA block's download rows (maintainer's choice, 2026-12-10: Option A of the sidebar mock).

    The downloads run in data_cache's background thread, so the page never waits for them (the owner, 2026-12-10:
    upload and the data checks should work while the land managers download). While any is running, the rows
    redraw every 2 seconds on their own; when the last one finishes the whole page reruns once, so step 3 picks
    up what arrived."""
    data_cache.start(list(DATA_SOURCES))
    if data_cache.finished(list(DATA_SOURCES)):
        data_rows()
    else:
        data_rows_live()
    return {k: data_cache.current(k) for k in DATA_SOURCES}


def data_rows():
    for key in DATA_SOURCES:
        s = data_cache.current(key)
        st.markdown(look.data_row(s), unsafe_allow_html=True)
        if s.extra.get('retry'):
            st.button('Try again', key=f'retry_{key}', on_click=retry, args=(key,))


def retry(key):
    data_cache.forget(key)
    data_cache.start(list(DATA_SOURCES))


@st.fragment(run_every=2)
def data_rows_live():
    """The rows while downloads run: redrawn every 2 s without rerunning the page the reviewer is on."""
    for key in DATA_SOURCES:
        st.markdown(look.data_row(data_cache.current(key)), unsafe_allow_html=True)
    if data_cache.finished(list(DATA_SOURCES)):
        st.rerun(scope='app')


with st.sidebar:
    st.markdown('### ⛺ Stealth Site Screener')
    st.caption(look.TAGLINE)
    st.radio('Steps', list(STEPS), format_func=lambda i: f'{look.STEP_ICON[i]}  ' + (f'{i} · ' if i < 5 else '') +
             STEPS[i], key='step',
             label_visibility='collapsed', width='stretch')  # 'content' (the default) left the pills short of the edge
    st.divider()
    st.markdown('<div class="ref-label">DATA</div>', unsafe_allow_html=True)
    data = data_block()
    ss.data_status = data
    okey = ourhike_key()
    rows = [('Official shelters & campsites', f'{site_count(*okey):,}' if okey else '–'),
            ('Reviewer labels', f'{len(ss.labels):,}'),
            ('Rule set', classifier.RULESET)]
    st.markdown(''.join(f'<div class="ref-row"><span>{html.escape(k)}</span><b>{html.escape(str(v))}</b></div>'
                        for k, v in rows), unsafe_allow_html=True)
    st.divider()
    # what the app does, not where the files end up: it sends them nowhere, but it cannot see whether this folder
    # sits inside a synced folder, and where the owner unzips it is not known
    st.caption('🔒 The app sends no stealth point or label anywhere. Labels are saved in `state/` and downloads in '
               '`cache/`, in this folder; if it sits in OneDrive or another synced folder, they sync with it.')


def need_trail():
    """Steps 3 and 4 read the export against OurHike's trail and official sites; until they arrive, say so and wait
    (the sidebar reruns the page when the download finishes)."""
    if ourhike_key() is None:
        st.info("OurHike's trail data is still downloading (see DATA in the sidebar). This step needs it to place "
                'each comment on the trail and to find the official shelters and campsites near it.')
        st.stop()


def need_file():
    if 'file' not in ss or 'mapping' not in ss:
        st.info('Upload an export on step 1 first.')
        st.button('Go to step 1', on_click=go, args=(1,))
        st.stop()


# ------------------------------------------------------------------ step 1

def new_file(data, name):
    """Make (data, name) the loaded export. What belonged to the last one goes with it: its mapping, its column picks
    and filters (keyed by file name, so a file of the same name would inherit them, and an option the old file had
    may not exist in this one), the map cluster opened from it, and the hide list downloaded for it."""
    ss.file = (data, name)
    ss.pop('mapping', None)
    ss.packed = None
    ss.focus = None
    old = ('f_',) + tuple(f'map_{f}_' for f in atc_export.FIELDS)  # not map_<tab>: those are the map's own selections
    for k in [k for k in ss.keys() if k.startswith(old)]:
        del ss[k]


SHEET_FALLBACK = 'google-sheet.csv'  # a sheet's name when Google's answer carries none


def sheet_name(disposition):
    """The name Google gives a sheet's CSV export, '<spreadsheet> - <tab>.csv', from its Content-Disposition (measured
    2026-12-10 on Google's public sample sheet: filename*=UTF-8''Example%20Spreadsheet%20-%20Class%20Data.csv)."""
    m = re.search(r"filename\*=UTF-8''([^;]+)", disposition or '', re.I)
    name = urllib.parse.unquote(m.group(1)).strip() if m else ''
    if not name:
        m = re.search(r'filename="([^"]+)"', disposition or '')
        name = m.group(1).strip() if m else ''
    name = os.path.basename(name)  # a name is never a path
    # always .csv: a bundle reads only names it knows the type of (atc_export.EXPORT_TYPES), and the export is a CSV
    return (name if name.lower().endswith('.csv') else f'{name}.csv') if name else SHEET_FALLBACK


def load_sheet():
    """Load's callback: fetch the sheet the link names and add it to ss.sheets, or say why not in ss.sheet_note. The
    same link loaded again replaces its sheet. The answer is read before it is added: a web page (a sign-in or error
    page) or anything that does not parse as a table goes to the note, with its sharing hint, and nothing changes."""
    link = (ss.get('sheet_link') or '').strip()
    if not link:
        return
    gid = re.search(r'gid=(\d+)', link)
    tab = f'&gid={gid.group(1)}' if gid else ''
    # a published link (File > Share > Publish to web) reads from /d/e/<id>/pub; a plain one from /d/<id>/export.
    # Either may carry /u/<n>/ for a browser signed in to several accounts.
    pub = re.search(r'/spreadsheets/(?:u/\d+/)?d/e/([A-Za-z0-9_-]+)', link)
    m = pub or re.search(r'/spreadsheets/(?:u/\d+/)?d/([A-Za-z0-9_-]+)', link)
    if not m:
        ss.sheet_note = 'That does not look like a Google Sheets link.'
        return
    url = (f'https://docs.google.com/spreadsheets/d/e/{m.group(1)}/pub?output=csv{tab}' if pub else
           f'https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv{tab}')
    share = 'Is it shared as "Anyone with the link can view"?'
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            body, kind = r.read(), (r.headers.get('Content-Type') or '').lower()
            name = sheet_name(r.headers.get('Content-Disposition'))
        # a sign-in or error page, whatever its Content-Type says
        if kind.startswith('text/html') or body.lstrip()[:15].lower().startswith((b'<!doctype', b'<html')):
            raise ValueError(f'Google answered with a web page, not a CSV. {share}')
        rows = len(read_file(body, name))
    except urllib.error.HTTPError as e:
        ss.sheet_note = ('Could not read the sheet: ' +
                         (f'Google refused it ({e.code}). {share}' if e.code in (401, 403) else
                          f'Google found no such sheet or tab ({e.code}).' if e.code in (400, 404) else
                          f'Google answered {e.code}. Try again in a moment.'))
        return
    except TimeoutError:
        ss.sheet_note = 'Could not read the sheet: Google did not answer within 30 seconds. Try again in a moment.'
        return
    except Exception as e:  # shown to the reviewer as is
        ss.sheet_note = f'Could not read the sheet ({e}).' + ('' if share in str(e) else f' {share}')
        return
    key = f'{"e:" if pub else ""}{m.group(1)}-{gid.group(1) if gid else 0}'
    others = [n for n, _ in ss.get('uploads', [])] + [sh['name'] for sh in ss.get('sheets', []) if sh['key'] != key]
    stem, n = name[:-4], 2
    while name in others:  # one name per source, in load order: the list, the table and the File filter agree
        name, n = f'{stem} ({n}).csv', n + 1
    ss.sheets = [sh for sh in ss.get('sheets', []) if sh['key'] != key] + [
        # keyed on the content, so loading an unchanged sheet again leaves the mapping and filters as they are
        {'key': key, 'name': name, 'data': body, 'rows': rows, 'loaded': hashlib.sha1(body).hexdigest()}]
    ss.sheet_link = ''


def remove_sheet(key):
    """A sheet's ✕: the review is read again without it."""
    ss.sheets = [sh for sh in ss.get('sheets', []) if sh['key'] != key]
    unload_if_empty()


def uploads_changed():
    """The uploader's own change: files dropped, or removed with their ✕. Only the reviewer's change reaches here;
    the uploader coming back empty after a visit to another step does not, so that leaves the files loaded."""
    ups = ss.get('uploads_widget') or []
    ss.upload_id = tuple(u.file_id for u in ups)
    ss.uploads = [(u.name, u.getvalue()) for u in ups]
    unload_if_empty()


def unload_if_empty():
    """With every file and sheet removed, by the reviewer's own hand, nothing is loaded: step 1 starts empty."""
    if not ss.get('sheets') and not ss.get('uploads'):
        for k in ('file', 'mapping', 'source_key'):
            ss.pop(k, None)
        ss.packed = None


def step1():
    st.markdown(look.step_label(1), unsafe_allow_html=True)
    st.header('🎒 Upload a comment export')
    st.write("Drop in ATC's FarOut comment exports, one file or several. We'll match their columns, check the data, "
             'then flag comments that point hikers to stealth sites.')
    ups = st.file_uploader('Drag one or more CSV or Excel files here, or a zip of them', type=['csv', 'xlsx', 'zip'],
                           accept_multiple_files=True, key='uploads_widget', on_change=uploads_changed)
    if ss.get('uploads') and not ups:  # back from another step: the uploader is empty, the files are still loaded
        st.caption('Files loaded earlier: ' + ', '.join(look.md_literal(n) for n, _ in ss.uploads) +
                   '. Files dropped here take their place; their sheets stay.')
    c1, c2 = st.columns([5, 1], vertical_alignment='bottom')
    c1.text_input('Or add a Google Sheet by its link', placeholder='https://docs.google.com/spreadsheets/d/…',
                  key='sheet_link')
    c2.button('Load', width='stretch', on_click=load_sheet)
    if ss.get('sheet_note'):
        st.error(ss.pop('sheet_note'))
    st.caption('Each sheet must be shared as "Anyone with the link can view". Sheets and files dropped above are read '
               'together.')
    for sh in ss.get('sheets', []):  # one at a time, each removable (the maintainer's choice, 2026-12-10, #2098)
        a, b = st.columns([12, 1], vertical_alignment='center')
        a.markdown(f'📄 **{look.md_literal(sh["name"])}** · {sh["rows"]:,} rows')
        b.button('✕', key=f'rm_sheet_{sh["key"]}', on_click=remove_sheet, args=(sh['key'],), help='Remove this sheet')
    # every file and sheet is one review (the maintainer's choice, #2098): read again whenever the set changes
    sources = list(ss.get('uploads', [])) + [(sh['name'], sh['data']) for sh in ss.get('sheets', [])]
    key = (ss.get('upload_id'), tuple((sh['key'], sh['loaded']) for sh in ss.get('sheets', [])))
    if sources and ss.get('source_key') != key:
        ss.source_key = key
        if len(sources) == 1:
            new_file(sources[0][1], sources[0][0])
        else:
            new_file(atc_export.bundle(sources), f'{len(sources)} files.zip')
    if 'file' not in ss:
        return

    data, name = ss.file
    try:
        raw = read_file(data, name)
    except Exception as e:  # any reader's error, not only ValueError: openpyxl raises BadZipFile; shown as is
        st.error(f'Could not read {look.md_literal(name)} as a CSV or Excel file ({e}).')
        return
    if raw.empty:  # step 2's checks need at least one row
        st.error(f'{look.md_literal(name)} has column headers but no rows, so there are no comments to check.')
        return
    columns = [c for c in raw.columns if c != atc_export.SOURCE_COL]  # the bundle's own column is not the export's
    guess = atc_export.guess_mapping(columns)
    saved = A.load_mapping()
    use_saved = bool(saved) and all(c is None or c in columns for c in saved.values())
    dates = pd.to_datetime(raw[guess['date'][0]], errors='coerce') if guess['date'][0] else pd.Series(dtype='datetime64[ns]')
    span = f' · {dates.min():%b %Y} – {dates.max():%b %Y}' if dates.notna().any() else ''
    with st.container(border=True, key='loaded'):
        a, b = st.columns([4, 1])
        a.markdown(f'**{look.md_literal(name)}**  \n{len(raw):,} comments · {len(columns)} columns{span}')
        b.markdown(':gray-badge[ATC export]' if guess['comment_id'][1] == 'Exact' else ':gray-badge[spreadsheet]')
        if use_saved:
            st.caption('✓ Saved mapping from your last run applied')
        # filled in below, once the column picks are known: the per-file table reads them, not a guess
        per_file_box = st.container() if atc_export.is_bundle(raw) else None
        if raw.attrs.get('left_out'):
            st.warning('Not read, as not a CSV or Excel (.xlsx) file, or empty: ' + ', '.join(raw.attrs['left_out']) +
                       '.')

    with st.container(border=True, key='card_map'):
        st.subheader('Match your columns')
        st.caption('If ATC renames a column, just pick the new name here.')
        cols = ['(none)'] + columns
        h = st.columns([1.3, 1.7, 1.9, 0.8, 2])
        for col, t in zip(h, ['Field', 'Used for', 'Column in your file', 'Match', 'First value']):
            col.caption(t.upper())
        chosen, counts = {}, {'Exact': 0, 'Guessed': 0, 'Saved': 0, 'Missing': 0}
        labels = {'text': 'Comment text', 'comment_id': 'Comment ID', 'waypoint': 'Waypoint', 'mile': 'Trail mile',
                  'date': 'Comment date', 'category': 'Category', 'hidden': 'Already hidden', 'score': 'Score'}
        for f, (used_for, _) in atc_export.FIELDS.items():
            g_col, g_match = guess[f]
            # a field saved as (none) does not override a column whose header matches exactly: the saved mapping
            # came from another file, which may simply not have had that column
            start = saved.get(f) if use_saved and (saved.get(f) is not None or g_match != 'Exact') else g_col
            r = st.columns([1.3, 1.7, 1.9, 0.8, 2], vertical_alignment='center')
            r[0].markdown(f'**{labels[f]}**' + (' :red[*]' if f == 'text' else ''))
            r[1].caption(used_for + (' · type read from the ID' if f == 'waypoint' else ''))
            pick = r[2].selectbox(labels[f], cols, index=cols.index(start) if start in cols else 0,
                                  key=f'map_{f}_{name}', label_visibility='collapsed')
            pick = None if pick == '(none)' else pick
            if pick is None:
                match = 'Missing'
            elif use_saved and pick == saved.get(f):
                match = 'Saved' if pick != g_col or g_match != 'Exact' else 'Exact'
            elif pick == g_col:
                match = g_match
            else:
                match = 'Chosen'
            counts[match] = counts.get(match, 0) + 1
            badge = {'Exact': ':green-badge[Exact]', 'Guessed': ':orange-badge[Guessed]', 'Saved': ':blue-badge[Saved]',
                     'Chosen': ':blue-badge[Chosen]', 'Missing': ':red-badge[Missing]'}[match]
            r[3].markdown(badge)
            first = raw[pick].dropna().iloc[0] if pick and raw[pick].notna().any() else ''
            r[4].markdown(f'<span style="color:#666;font-size:0.85rem">{look.md_literal(str(first)[:60])}</span>',
                          unsafe_allow_html=True)
            chosen[f] = (pick, match)
        matched = counts['Exact'] + counts.get('Saved', 0) + counts.get('Chosen', 0)
        st.caption(f'{matched} matched · {counts["Guessed"]} guessed · {counts["Missing"]} missing')
    if per_file_box is not None:
        per_file = atc_export.bundle_summary(raw, chosen)
        per_file_box.dataframe(per_file, width='stretch')
        per_file_box.caption(f'{len(per_file)} files, reviewed together. Each comment keeps its file: step 3 can '
                             'filter by it, and the hide list says which file each comment came from.')
        empty = per_file.index[per_file.Comments.eq(0)].tolist()
        if empty:
            per_file_box.warning('No comments in ' + ', '.join(empty) + ': only its column headers were read.')
        short = per_file[per_file['Missing columns'].ne('') & per_file.Comments.gt(0)]
        if len(short):
            per_file_box.warning('Some files lack columns the others have, so their comments go without them: ' +
                                 '; '.join(f'{f} has no {m}' for f, m in short['Missing columns'].items()) + '.')
    remember = st.checkbox('Remember this mapping for the next run', value=True, key='remember')
    ok = chosen['text'][0] is not None
    if not ok:
        st.error('Pick the column that holds the comment text: every rule reads it.')

    def run():
        if ss.get('mapping') not in (None, chosen):
            # another Date or mile column makes other ranges: a range kept from the last mapping could fall outside
            # the new one (Streamlit raises) or sit inside it and quietly narrow the hide list (#2094)
            for k in [k for k in ss.keys() if k.startswith((f'f_dates_{name}', f'f_miles_{name}'))]:
                del ss[k]
            ss.filter_full_ranges = {}
        ss.mapping = chosen
        if remember:
            A.save_mapping({f: c for f, (c, _) in chosen.items()})
        ss.step = 2

    st.button('Run data checks', icon='🧭', type='primary', disabled=not ok, on_click=run)


# ------------------------------------------------------------------ step 2

def step2():
    need_file()
    c, checks, edition = prepared(*ss.file, mapping_items())
    checks = checks + scale_check()
    data, name = ss.file
    n_file = len(read_file(data, name))
    ready = int(c.hidden.eq(0).sum())
    st.markdown(look.step_label(2, name), unsafe_allow_html=True)
    st.header('🧭 Check the data before we classify')
    st.write("Nothing here stops the run. Warnings tell you which rows get skipped or which rules can't run.")
    m = st.columns(4)
    m[0].container(border=True, key='card_rows').metric('Rows in file', f'{n_file:,}')
    m[1].container(border=True, key='card_ready').metric('Ready to classify', f'{ready:,}')
    m[2].container(border=True, key='card_warn').metric('Warnings', sum(ch['level'] == 'WARNING' for ch in checks))
    m[3].container(border=True, key='card_block').metric('Blockers', sum(ch['level'] == 'BLOCKER' for ch in checks))
    if edition and isinstance(edition, dict) and len(edition) > 1:
        old = {k: v for k, v in edition.items() if k != 'reference_year'}
        for yr, e in old.items():
            if e.get('skipped'):
                st.caption(f'Trail miles from {yr} comments stay on their own edition: only {e["waypoints_in_both"]} '
                           f'waypoints were seen in both {yr} and {edition["reference_year"]}, and 3 are needed.')
                continue
            st.caption(f'Trail miles from {yr} comments were moved onto the {edition["reference_year"]} FarOut scale '
                       f'(median shift {e["median_shift"]} mi, at most {e["max_shift"]} mi, '
                       f'{e["waypoints_in_both"]} waypoints seen in both editions).')
    for i, ch in enumerate(checks):
        with st.container(border=True, key=f'card_chk{"w" if ch["level"] == "WARNING" else ""}_{i}'):
            a, b = st.columns([5, 1.3], vertical_alignment='center')
            a.markdown(f'**{LEVEL_ICON[ch["level"]]}  {ch["name"]}** &nbsp; {LEVEL_BADGE[ch["level"]]}')
            a.caption(ch['detail'])
            rows = ch.get('rows')
            if ch['level'] != 'PASS' and rows is not None and len(rows):
                b.download_button('Download rows', lambda rows=rows: rows.to_csv(index=False).encode(), key=f'dl_check_{i}',
                                  file_name=f'check_{re.sub(r"[^a-z0-9]+", "_", ch["name"].lower())}.csv')
    with st.container(key='bar'):
        t, a, b = st.columns([3, 1.3, 1.6], vertical_alignment='center')
        t.markdown(f'#### {ready:,} comments ready')
        t.caption('After removing duplicates and comments already hidden.')
        a.button('Back to mapping', on_click=go, args=(1,), width='stretch')
        b.button('Classify comments', icon='🔦', type='primary', on_click=go, args=(3,), width='stretch')


def scale_check():
    """Step 2's line on the mile scale, once OurHike's sites have arrived: how many of the export's Shelter and
    Campsite waypoints anchor it (app_support.fit_mile_scale)."""
    ref = reference()
    if ref is None:
        return []
    a = ref.anchors
    if len(a) < 2:
        return [dict(name='Mile scale: no anchors', level='WARNING', rows=a,
                     detail="Fewer than two of this export's Shelter or Campsite waypoints matched an OurHike site, so "
                            'FarOut miles are read as OurHike miles as they are. Where the sample export could compare '
                            'them the two agreed within 0.50 mi.')]
    return [dict(name=f'Mile scale: {len(a)} anchors', level='PASS', rows=a,
                 detail=f"Shelter and Campsite waypoints matched to OurHike's official sites, miles "
                        f'{a.farout_mile.min():.1f}–{a.farout_mile.max():.1f}; FarOut sits '
                        f'{a.offset_mi.min():+.2f} to {a.offset_mi.max():+.2f} mi from OurHike between them.')]


# ------------------------------------------------------------------ step 3

@st.cache_resource
def review_table():
    """Step 3's review table as real HTML (review_table/table.css and table.js), registered once per server.

    Streamlit's own grid draws on a canvas, so a cell there cannot hold a highlight, a chip or a hover with the
    whole comment; this can. Ticks come back as a "toggle" event {id, value}, the pager as a "page" event, and a
    header click as a "sort" event {key: 'mile' | 'date', dir: 'asc' | 'desc'}."""
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'review_table')
    read = lambda f: open(os.path.join(here, f), encoding='utf-8').read()  # noqa: E731
    return st.components.v2.component('stealth_review_table', html='<div class="rt"></div>',
                                      css=read('table.css'), js=read('table.js'))


def step3():
    need_file()
    need_trail()
    with timed('pipeline'):
        c, checks, _ = pipeline()
    with timed('csi'):
        c = c.join(csi_for(*ss.file, mapping_items(), ourhike_key(), csi_key()))
    key = rules_key()
    if key is None and not data_cache.finished(list(DATA_SOURCES)):
        st.info("ATC's land managers and camping rules are still downloading (see DATA in the sidebar). The camping "
                'rule, land manager and CSI columns fill in when they arrive.')
    if key is not None:  # until ATC's land managers and rules are loaded, every rule reads "Rule not confirmed"
        with timed('rules'):
            c = c.drop(columns=[x for x in RULE_COLS if x in c.columns]).join(
                rules_for(*ss.file, mapping_items(), ourhike_key(), key))
    with timed('decisions'):
        d = decisions(c)
    vis = d[d.hidden.eq(0)]
    counts = d.tab.value_counts()
    corrections = d[d.comment_id.isin(ss.session_ids) & d.stealth.ne(d.rule_says)]

    st.markdown(look.step_label(3, ss.file[1]), unsafe_allow_html=True)
    st.header('🔦 Review flagged comments')
    st.write("Untick any comment that isn't really about a stealth site. On the \"Not flagged\" tab, tick any the "
             'rules missed. Your changes go into the hide list and teach the classifier.')
    m = [c.container(border=True, key=f'card_{k}') for c, k in zip(st.columns(4), ['flag', 'look', 'not', 'mine'])]
    n_flag = int(counts.get('Flagged', 0))
    m[0].metric('🔥 Flagged as stealth', f'{n_flag:,}', help='Comments the rules flag as pointing to an unsanctioned site.')
    m[0].caption(f'{n_flag / max(len(vis), 1):.1%} of comments')
    m[1].metric('👀 Needs a look', f'{int(counts.get("Needs a look", 0)):,}')
    m[1].caption('Tagged camping, no clear spot')
    m[2].metric('🌲 Not flagged', f'{int(counts.get("Not flagged", 0)):,}')
    m[2].caption('Includes official-site mentions')
    m[3].metric('✏️ Your corrections', len(corrections))
    m[3].caption('Not saved yet' if not ss.saved else 'Saved')

    # the filters narrow the tabs, the table, the map and the hide list below; the metrics above stay whole
    with timed('filters'):
        keep, filtered = draw_filters(d)
        shown = keep(d)
    fcounts = shown.tab.value_counts()

    st.segmented_control('Tab', TABS, key='tab', label_visibility='collapsed',
                         format_func=lambda t: f'{look.TAB_ICON[t]} {t} · {int(fcounts.get(t, 0)):,}')
    # the Table/Map switch sits at the end of the search row, not beside the tabs: at 1280 wide with the 300px sidebar
    # the tabs take 692px of an 868px column and the switch needs 185 (measured 2026-12-10)
    with st.container(horizontal=True, horizontal_alignment='distribute', vertical_alignment='center'):
        search = st.text_input('Search comments', placeholder='Search comment or waypoint',
                               label_visibility='collapsed', width=300, key='search')
        st.segmented_control('View', ['Table', 'Map'], key='view', label_visibility='collapsed',
                             format_func=lambda v: f'{look.VIEW_ICON[v]} {v}')
    tab = ss.tab or 'Flagged'
    n_tab = int(counts.get(tab, 0))
    rows = shown[shown.tab.eq(tab)]
    if search:
        s = search.lower()
        rows = rows[rows.text.str.lower().str.contains(s, regex=False, na=False)
                    | rows.waypoint.str.lower().str.contains(s, regex=False, na=False)]
    if ss.focus and tuple(ss.focus[4:]) != (tab, ss.file[1]):  # a map cluster belongs to one tab of one file
        ss.focus = None
    if ss.focus:
        a_, b_, wp, bin_ = ss.focus[:4]
        # the cluster's own comments: its CLUSTER_MI bin among those the map can place, as draw_map counted them. The
        # bin's mile range would also take in comments with no map position, and its rounded ends can cut some off.
        rows = rows[rows.lon.notna() & (rows.est_mile // CLUSTER_MI).eq(bin_)]
        x, y = st.columns([6, 1])
        x.info(f'Showing the {len(rows)} comment{"s" if len(rows) != 1 else ""} near **{look.md_literal(wp)}** '
               f'(mile {a_}–{b_}) from the map.')
        y.button('Show all', on_click=lambda: ss.update(focus=None))

    with timed('view'):
        if (ss.view or 'Table') == 'Map':
            draw_map(rows, shown, tab)
        else:
            draw_table(rows, tab, search, n_tab, filtered or bool(search) or bool(ss.focus))

    _bar_t = time.perf_counter()
    # The hide list is the checked comments that pass the filter box (the maintainer, 2026-12-10, #2094), so a
    # reviewer who narrows step 3 to one club or one state downloads what they reviewed there. The tab, the search
    # and a map cluster only change what is shown (the maintainer's choice, the same day): search is for finding
    # one comment, and would quietly shrink the list. With no filter set, `shown` is the whole export.
    fvis = shown[shown.hidden.eq(0)]
    unticked = int((fvis.rule_says & ~fvis.stealth).sum())
    added = int((~fvis.rule_says & fvis.stealth).sum())
    hide = fvis[fvis.stealth]
    left_out = int(vis.stealth.sum()) - len(hide)  # checked comments the filters leave out of the list
    bar = st.container(key='bar')
    a, btns = bar.columns([1.1, 2], vertical_alignment='center')
    x = y = z = btns.container(horizontal=True, horizontal_alignment='right', gap='small')  # one row, three buttons
    a.markdown(f'#### 🧹 {len(hide):,} comments to pack out')
    a.caption(f'{int(fvis.rule_says.sum()):,} flagged − {unticked} you unticked + {added} you added' +
              ((f' · your filters leave out {left_out:,} more' if left_out else ' · your filters leave none out')
               if filtered else ''))
    # with several files loaded, each row says which one it came from (#2095); one file's CSVs are as they were
    by_file = ['source_file'] if 'source_file' in d.columns else []
    cols_out = ['comment_id', 'waypoint', 'mile', 'est_mile', 'category', 'date', 'score', 'text', 'group',
                'classification', 'why', 'confidence', 'matched_terms', 'camping_rule', 'land_unit', 'land_manager',
                'club', 'rule_says', 'stealth', 'hidden'] + by_file
    # each download's CSV is written when its button is clicked (a callable `data`), not on every rerun: encoding
    # them took 0.07 s of each 0.13-0.18 s step-3 rerun (measured 2026-12-10)
    x.download_button('Download all results', data=lambda d=d: d[cols_out].to_csv(index=False).encode(), width='content',
                      file_name=f'stealth_results_{dt.date.today()}.csv', icon='📦')

    def save():
        save_corrections()

    tag = filter_tag() if filtered else ''

    def packed_out(n, which, tag):
        # The hide list is the record that goes to ATC, so the labels that produced it are saved with it: a later
        # run then reproduces the same list instead of losing the corrections when the browser tab closes. The flags
        # the reviewer kept are labeled too (keep_as_labels), which is what step 4 measures agreement on.
        if keep_as_labels(hide[hide.rule_says]) or not ss.saved:
            save_corrections()
        ss.packed = {**(ss.get('packed') or {}), (ss.file[1], which): (n, tag)}
        st.toast('Packed out. Leave No Trace! 🥾', icon='🧹')

    # "downloaded" means this very file was: a filter changed since then, or the rules arriving and filling in its
    # camping rule, makes another file, which is offered again. Every list downloaded is remembered, so a reviewer
    # going file by file or state by state sees each one done, not only the last.
    hide_cols = ['comment_id', 'waypoint', 'mile', 'category', 'text', 'why', 'camping_rule', 'land_unit'] + by_file
    which = int(pd.util.hash_pandas_object(hide[hide_cols], index=False).sum()) if len(hide) else 0
    p = ss.get('packed') if isinstance(ss.get('packed'), dict) else {}
    done = (ss.file[1], which) in p
    n_c = len(corrections)
    pending = len(ss.get('kept_pending', []))  # kept labels a failed write left unsaved
    y.button('Corrections saved' if ss.saved and n_c else
             f'Save {n_c} correction{"" if n_c == 1 else "s"}' + (f' and {pending:,} kept' if pending else ''),
             icon='💾', on_click=save, width='content', disabled=ss.saved)
    # a filter that leaves nothing checked is not offered an empty file, which would read as done; with no filter an
    # empty list is a true answer (nothing to hide) and can be downloaded
    empty_filtered = filtered and not len(hide)
    z.download_button('Download hide list' if not done else 'Download it again', icon='🧹', on_click=packed_out,
                      args=(len(hide), which, tag),
                      data=lambda hide=hide: hide[hide_cols].to_csv(index=False).encode(),
                      type='secondary' if done or empty_filtered else 'primary', width='content',
                      disabled=empty_filtered, help='No comment is checked within your filters.' if empty_filtered else None,
                      file_name=f'hide_list_{dt.date.today()}{"_" + tag if tag else ""}.csv')

    if done:
        n_done, tag_done = p[(ss.file[1], which)]
        st.success(f'🧹 Hide list downloaded: {n_done:,} comments{f" ({tag_done})" if tag_done else ""}, and your '
                   'corrections are saved. Next, see how the rules did against them and what changes.')
    else:
        st.caption('Download the hide list when you are done reviewing; your corrections are saved with it. '
                   'Then go on to step 4.')
    nav = st.container(horizontal=True, horizontal_alignment='distribute')
    nav.button('Back to data checks', on_click=go, args=(2,), width='content')
    nav.button('Next: improve the classifier', icon='🪓', on_click=go, args=(4,), width='content',
               type='primary' if done else 'secondary')
    if TIMING:
        _SECTIONS.append(f'bar+downloads {time.perf_counter() - _bar_t:.2f}')


FILTERS = [('Confidence', 'confidence'), ('State', 'state'), ('Camping rule', 'camping_rule'), ('Club', 'club'),
           ('Land manager', 'land_manager'), ('Nearest CSI site', 'csi_band'),
           ('File', 'source_file')]  # only with several files loaded (#2095): one export has no source_file
PILLS = {'confidence', 'camping_rule', 'csi_band'}  # few options each, so they show as buttons; the rest dropdowns
CSI_PILL = {'poor': f'🟥 Poor (CSI ≤ {csi.POOR_MAX})', 'middle': f'Middle ({csi.POOR_MAX + 1}–{csi.GOOD_MIN - 1})',
            'good': f'🟩 Good (≥ {csi.GOOD_MIN})', 'none': f'No user-created site within {csi.WINDOW_MI} mi'}
SHOW = {'camping_rule': look.rule, 'csi_band': CSI_PILL.get}  # a rule pill wears the table chip's icon
NONE = '(none)'
# pill order: confidence high to low; camping rules strictest first
ORDER = {'High': 0, 'Medium': 1, 'Low': 2,
         'No dispersed camping': 0, 'Allowed with conditions': 1, 'Rule not confirmed': 2, 'No trail mile': 3,
         'poor': 0, 'middle': 1, 'good': 2, 'none': 3}
AT_STATES = ['GA', 'NC', 'TN', 'VA', 'WV', 'MD', 'PA', 'NJ', 'NY', 'CT', 'MA', 'VT', 'NH', 'ME']  # Springer to Katahdin


@st.cache_data(show_spinner=False)
def club_list(folder, mtime):
    """Every club on the trail, south to north, as {acronym: name}: OurHike's club_sections.json, the file the
    Club column comes from, so every option can match a comment."""
    out = {}
    for _, _, acr, name in A.ourhike_clubs(folder):  # sorted by start mile, so a club's first stretch places it
        out.setdefault(acr, name)
    return out


def all_clubs():
    trail = (ss.get('data_status') or {}).get('ourhike')
    f = os.path.join(trail.path, 'club_sections.json') if trail and trail.usable else None
    return club_list(str(trail.path), os.path.getmtime(f)) if f and os.path.exists(f) else {}


TAG = {'confidence': 'conf', 'state': 'state', 'camping_rule': 'rule', 'club': 'club', 'land_manager': 'land',
       'csi_band': 'csi', 'source_file': 'file'}  # each filter's prefix in filter_tag, so its picks cannot be confused


def filter_tag(limit=80):
    """The filters set, as a file name's last part: hide_list_<date>_state-NY.csv rather than one more
    hide_list_<date>_filtered.csv that the browser saves as (1) and (2). Each filter is named by its TAG prefix, its
    picks sorted (two orders of the same picks are one tag, and conf-none is not csi-none), file names keep their
    extension, mile ranges their decimals. Past `limit` characters each filter's picks become their count
    (state-3) rather than being cut off, so a range is never the part that goes."""
    whole = ss.get('filter_full_ranges') or {}
    ranges = []
    for key, fmt in ((f'f_miles_{ss.file[1]}', 'mi{:g}-{:g}'), (f'f_dates_{ss.file[1]}', 'written{:%Y%m%d}-{:%Y%m%d}')):
        v = ss.get(key)
        if isinstance(v, (tuple, list)) and len(v) == 2 and key in whole and tuple(v) != tuple(whole[key]):
            ranges.append(fmt.format(*v))
    picks = {k: sorted(str(v) for v in ss.get(f'f_{k}') or []) for _, k in FILTERS}

    def clean(part):  # letters, digits and dots, which a Windows file name takes, the rest one '-'
        return re.sub(r'[^A-Za-z0-9.]+', '-', part).strip('-.')
    picks['source_file'] = [v.replace('.', '-') for v in picks['source_file']]  # south-csv: no second extension
    full = [clean(f'{TAG[k]}-{"-".join(v)}') for k, v in picks.items() if v] + [clean(r) for r in ranges]
    tag = '_'.join(full)
    if len(tag) > limit:
        tag = '_'.join([f'{TAG[k]}-{len(v)}' for k, v in picks.items() if v] + [clean(r) for r in ranges])
    return tag[:limit].rstrip('-_.') or 'filtered'


def as_option(col):
    """A filter column as the strings the filters offer: a missing or blank value is "(none)"."""
    return col.astype(object).where(col.notna(), '').astype(str).replace('', NONE)


def clear_filters():
    # the two ranges are set back to their full extent, not dropped from session state: a dropped key resets the
    # value Python reads but leaves the slider drawn where it was, and its next touch would send the old range back
    # (seen in the browser on 2026-12-10)
    for _, k in FILTERS:
        ss[f'f_{k}'] = []
    ss.update(ss.get('filter_full_ranges', {}))


def draw_filters(d):
    """Filters over the whole export, in a box above the tabs. Returns (keep, active): keep(rows) applies them."""
    picked = {}
    box = st.container(border=True, key='card_filters')
    # Confidence and Camping rule are pills, State, Club and Land manager dropdowns (owner's choice, 2026-12-10): a
    # whole-A.T. export brings 14 states and 30 clubs, too many for pills. Three rows, because at 1280 wide with the
    # 300px sidebar the panel holds 852px (measured 2026-12-10) and the four camping-rule pills need 708px of it.
    r1 = box.columns([1.8, 2.2, 2.75], vertical_alignment='bottom')
    r2 = box.columns([5.6, 1.0], vertical_alignment='bottom')
    r3 = box.columns([2.2, 2.0, 1.8], vertical_alignment='bottom')  # Club wide enough for "GATC · Georgia Appalachian Trail Club"
    r4 = box.columns([5.6, 1.0], vertical_alignment='bottom')  # the CSI bands: four pills, about 560px
    clubs = all_clubs()
    # State and Club offer the whole trail, Springer to Katahdin, whatever stretch the export covers (the owner's
    # request, 2026-12-10); a value the export has outside these lists (and "(none)") follows them
    whole = {'state': AT_STATES, 'club': list(clubs)}
    show = SHOW | {'club': lambda v: f'{v} · {clubs[v]}' if v in clubs else v}
    r5 = box.columns([2.2, 4.75], vertical_alignment='bottom') if 'source_file' in d.columns else [None]
    for (label, k), col in zip(FILTERS, [r1[0], r1[1], r2[0], r3[0], r3[1], r4[0], r5[0]]):
        if k not in d.columns:
            continue
        opts = sorted(as_option(d[k]).unique(), key=lambda v: (v == NONE, ORDER.get(v, 9), v))
        if whole.get(k):
            opts = whole[k] + [v for v in opts if v not in whole[k]]
        if k in PILLS:
            picked[k] = col.pills(label, opts, selection_mode='multi', key=f'f_{k}', format_func=show.get(k, str)) or []
        else:
            picked[k] = col.multiselect(label, opts, key=f'f_{k}', placeholder='All', format_func=show.get(k, str))

    # trail mile: est_mile, the FarOut 2026 scale the table and the map show, over the whole trail, Springer to
    # Katahdin (the owner's request, 2026-12-10: "Allow the entire trail"), not just the export's own stretch. A
    # narrowed range leaves out the comments with no trail mile (799 in the sample export), since nothing places
    # them inside it.
    miles = d.est_mile.dropna()
    m_lo, m_hi = 0.0, float(np.ceil(10 * max(trail_end_mile(), miles.max() if len(miles) else 0.0)) / 10)
    span = (m_lo, m_hi)
    kept = ss.get(f'f_miles_{ss.file[1]}')
    was_whole = (ss.get('filter_full_ranges') or {}).get(f'f_miles_{ss.file[1]}')  # last run's full range
    if kept is not None and not m_lo <= kept[0] <= kept[1] <= m_hi:
        # a range kept from an earlier visit that the trail's end no longer reaches (it moves when ATC's land
        # managers arrive, trail_end_mile): Streamlit raises on a value past a slider's max, so it goes back to whole
        del ss[f'f_miles_{ss.file[1]}']
    elif kept is not None and was_whole is not None and tuple(kept) == tuple(was_whole) != (m_lo, m_hi):
        # a range nobody narrowed stays the whole trail when the trail's end moves: kept as it was, it would become a
        # filter by itself, and the hide list (#2094) would quietly lose the comments with no trail mile
        ss[f'f_miles_{ss.file[1]}'] = (m_lo, m_hi)
    if m_hi > m_lo:
        # the full range is the default only for a first draw: a range already in session state (Clear filters,
        # or a filter kept across steps) is the value, and passing both makes Streamlit log a warning
        mkey = f'f_miles_{ss.file[1]}'
        span = r1[2].slider('Trail mile', m_lo, m_hi, **({} if mkey in ss else {'value': (m_lo, m_hi)}), step=0.1,
                            format='%.1f', key=mkey,
                            help='FarOut 2026 miles, as the table shows them. Narrowing the range leaves out the '
                                 'comments that have no trail mile.')
    by_mile = span[0] > m_lo or span[1] < m_hi

    # an export with no usable date (none mapped, or none that parses) gets no date filter: its range would be
    # missing at both ends, which st.date_input cannot draw
    by_date, full = False, {}
    if d.date.notna().any():
        lo, hi = d.date.min().date(), d.date.max().date()
        dkey = f'f_dates_{ss.file[1]}'  # the full range is the default only for a first draw, as for the slider
        kept_d, whole_d = ss.get(dkey), (ss.get('filter_full_ranges') or {}).get(dkey)
        if isinstance(kept_d, (tuple, list)) and len(kept_d) == 2:
            if not lo <= kept_d[0] <= kept_d[1] <= hi:  # past the dates this export has: the widget would raise
                del ss[dkey]
            elif whole_d is not None and tuple(kept_d) == tuple(whole_d) != (lo, hi):  # never narrowed: stays whole
                ss[dkey] = (lo, hi)
        dates = r3[2].date_input('Date written', **({} if dkey in ss else {'value': (lo, hi)}), min_value=lo,
                                 max_value=hi, format='MM/DD/YYYY', key=dkey)
        # while a range is half-picked the widget returns one date: keep the full range until the second click
        a, b = (dates[0], dates[1]) if isinstance(dates, (tuple, list)) and len(dates) == 2 else (lo, hi)
        by_date = a > lo or b < hi
        full[f'f_dates_{ss.file[1]}'] = (lo, hi)
    active = by_date or by_mile or any(picked.values())
    ss.filter_full_ranges = full | (
        {f'f_miles_{ss.file[1]}': (m_lo, m_hi)} if m_hi > m_lo else {})  # what Clear filters puts back
    r2[1].button('Clear filters', on_click=clear_filters, width='stretch', disabled=not active)

    def keep(rows):
        m = pd.Series(True, index=rows.index)
        for k, v in picked.items():
            if v:
                m &= as_option(rows[k]).isin(v)
        if by_mile:
            m &= rows.est_mile.between(*span)  # inclusive at both ends; a missing mile is never between
        if by_date:
            m &= (rows.date >= pd.Timestamp(a)) & (rows.date < pd.Timestamp(b) + pd.Timedelta(days=1))
        return rows[m]
    return keep, active


PAGE_ROWS = 50  # comments per page of the review table; the 8,814-row "Not flagged" tab pages through
SORTS = {'mile': ['est_mile', 'date'], 'date': ['date', 'est_mile']}  # the table's two sorts, each with a tie-break
RULE_KIND = {'No dispersed camping': 'prohibited', 'Allowed with conditions': 'allowed'}
ss.setdefault('hl', True)


def nice_date(v):
    d = pd.to_datetime(v, errors='coerce')
    return '' if pd.isna(d) else f'{d:%b} {d.day}, {d.year}'  # not '%-d': Windows' strftime refuses it


def text_or_blank(v):
    return '' if A.is_missing(v) else str(v).strip()


def table_rows(order, hl):
    """One dict per comment, the way review_table/table.js draws it."""
    fixed = order.comment_id.isin(ss.session_ids) & order.stealth.ne(order.rule_says)  # as "Your corrections" counts
    out = []
    for r, mine in zip(order.itertuples(index=False), fixed):
        text = text_or_blank(r.text)
        rule = text_or_blank(r.camping_rule)
        out.append(dict(
            id=str(r.comment_id), stealth=bool(r.stealth), fixed=bool(mine),
            note=('You marked: stealth · missed' if r.stealth else 'You marked: not stealth · false positive') if mine else '',
            text=text, spans=classifier.highlight_spans(text, r.matched_terms, r.offset_text) if hl else [],
            date=nice_date(r.date), mile=f'{r.est_mile:.1f}' if pd.notna(r.est_mile) else '',
            wp=look.waypoint(text_or_blank(getattr(r, 'wtype', '')), text_or_blank(r.waypoint)),
            sub=' · '.join(x for x in (text_or_blank(r.state), text_or_blank(r.club)) if x),
            rule=look.rule(rule), rule_kind=RULE_KIND.get(rule, 'unknown'),
            unit=text_or_blank(r.land_unit) or text_or_blank(r.land_manager),
            why=text_or_blank(r.why), conf=text_or_blank(r.confidence), csi=csi_line(r)))
    return out


def csi_line(r):
    """The CSI line under a comment's waypoint, {band, score, text}, or None when the comment has no mile."""
    if not hasattr(r, 'csi_band') or pd.isna(r.est_mile):
        return None
    both = ' · looked both ways' if getattr(r, 'csi_both_ways', False) else ''
    if r.csi_n == 0:
        far = f' · nearest {r.csi_far_mi:.2f} mi' if pd.notna(r.csi_far_mi) else ''
        return {'band': 'none', 'score': '', 'text': f'No user-created CSI site within {csi.WINDOW_MI} mi{far}{both}'}
    score = f'CSI {r.csi_low:.0f} · {r.csi_band}'
    if r.csi_n == 1:
        return {'band': r.csi_band, 'score': score,
                'text': f'Near {r.csi_name} ({r.csi_kind}) · {r.csi_dist_mi:.2f} mi{both}'}
    return {'band': r.csi_band, 'score': score,
            'text': f'{r.csi_n} CSI sites within {csi.WINDOW_MI} mi · nearest {r.csi_name} ({r.csi_kind}), '
                    f'{r.csi_dist_mi:.2f} mi{both}'}


def draw_table(rows, tab, search, n_tab, narrowed):
    if rows.empty:
        st.info('Nothing here.' + (' The filters, search or map selection may be hiding comments.' if narrowed else ''))
        return
    hl = st.toggle('Highlight the matched words', key='hl',
                   help='Highlights what the rules matched inside each comment: the camping words and any distance.')
    # sorted by trail mile, low to high, until a sort button says otherwise; "Not flagged" starts in the file's own
    # order. A comment with no mile (or no date) goes last either way. The sort is the whole tab's, done before the
    # tab is cut into pages; the tie-break (date under mile, mile under date) always runs low to high.
    skey, pkey = f'sort_{tab}', f'page_{tab}'
    sort = ss.get(skey, None if tab == 'Not flagged' else {'key': 'mile', 'dir': 'asc'})
    order = rows if sort is None else rows.sort_values(SORTS[sort['key']], ascending=[sort['dir'] == 'asc', True],
                                                        na_position='last')
    pages = -(-len(order) // PAGE_ROWS)
    page = min(max(1, int(ss.get(pkey, 1))), pages)
    part = order.iloc[(page - 1) * PAGE_ROWS: page * PAGE_ROWS]
    tkey = f'rt_{tab}'

    # The table's events are answered in callbacks, which Streamlit runs before the next run of the script, so that
    # run draws the metrics, the table and the bar from the new answer. Read after the table was drawn, each event
    # needed an st.rerun() to redraw what sat above the table: two step-3 runs per click. Each callback looks the
    # comment up on `part`, the page this run draws, which is the page the reviewer clicked on, so a tick that arrives
    # with a search or filter change still finds its comment.
    def on_toggle():
        ev = ss[tkey].get('toggle')
        if not ev:
            return
        value = bool(ev.get('value'))
        row = part[part.comment_id.astype(str).eq(str(ev.get('id')))]
        # compared with the labels as they are now, not as this run drew them: a second tick can arrive before the run
        # the first one started has drawn the table again. A repeated event changes nothing.
        pick = row[decisions(row).stealth.ne(value).to_numpy()]
        if len(pick):
            set_label(pick, value)

    def on_page():
        p = ss[tkey].get('page')
        if p and int(p) != page:
            ss[pkey] = int(p)

    def on_sort():
        new = ss[tkey].get('sort')
        if (isinstance(new, dict) and new.get('key') in SORTS and new.get('dir') in ('asc', 'desc')
                and new != sort):  # a new order starts again at page 1
            ss[skey], ss[pkey] = {'key': new['key'], 'dir': new['dir']}, 1

    review_table()(key=tkey, on_toggle_change=on_toggle, on_page_change=on_page, on_sort_change=on_sort, data=dict(
        rows=table_rows(part, hl), hl=hl, page=page, pages=pages, total=len(order),
        first=(page - 1) * PAGE_ROWS + 1, sort=sort))
    st.caption((f'{len(order):,} of {n_tab:,} comments on this tab. ' if len(order) != n_tab else '') +
               'Hover a comment to read all of it; click it to open it in place.')


# ------------------------------------------------------------------ map (step 3b)

# An empty MapLibre style: Streamlit swaps map_style=None for its own Carto basemap, and this is the
# way to draw no basemap at all, so the browser asks no tile server about the area on screen.
NO_BASEMAP = 'data:application/json;charset=utf-8,' + urllib.parse.quote(json.dumps(
    {'version': 8, 'sources': {}, 'layers': [{'id': 'bg', 'type': 'background', 'paint': {'background-color': '#f7f6f2'}}]}))
CLUSTER_MI = 4
# the club bands' colours, handed out in turn to the clubs in trail order (draw_map), so two clubs that meet differ.
# Measured 2026-12-10 on OurHike release 2026-11-04-2's club_sections.json (30 clubs, 62 stretches): handed out this
# way, none of the 35 places where two clubs meet draws both sides in one colour, with 3, 4 or 5 colours; the four
# fixed NJ-MA colours this replaces left 53 stretches on one fallback colour and 28 of those places in one colour.
CLUB_BANDS = [[120, 90, 170, 90], [60, 90, 160, 90], [40, 150, 160, 90], [150, 110, 60, 90]]
CLUB_SHORT = {'NYNJTC': 'NYNJTC', 'AMC-CT': 'AMC Connecticut', 'AMC-WMA': 'AMC Berkshire', 'AMC-DV': 'AMC Del. Valley'}


def draw_map(rows, d, tab):
    ref = reference()
    # 2/7 of the row for the Layers column, not 1/5: at 1280 wide with the 300px sidebar 1/5 gave it 169px and cut
    # 'Official shelters & campsites' (188px of text) with an ellipsis; 5:2 gives 245px and cuts no label (measured in
    # a browser by the review, 2026-12-10). The labels are the owner's wording, so the column grows, not the label.
    a, b = st.columns([5, 2])
    with b:
        st.markdown('**Layers**')
        layers_on = [k for k, on in [('Flagged comments', True), ('Camping rules', True),
                                     ('Official shelters & campsites', True), ('Club sections', False)]
                     if st.checkbox(k if k != 'Flagged comments' else f'{tab} comments', value=on, key=f'layer_{k}')]
        basemap = st.toggle('Background map', value=False,
                            help='Off by default: with it on, your browser asks Carto for map tiles of the area '
                                 'you are looking at.')
    pts = rows[rows.lon.notna()].copy()
    layers = []
    tr = trail_rules(rules_key()) if rules_key() is not None else None
    if tr is None:
        st.info("ATC's land managers and camping rules are not loaded yet (see DATA in the sidebar), so there is no "
                'map to draw.')
        return
    span = map_range(rows, ref)
    if span is None:
        st.info('No comment in this export has a trail mile, so none can be placed on the map.')
        return
    lo, hi = span
    # trail, always: the plain line under everything, over the comments' stretch with 3 miles either side
    trail = [{'path': map_path(tr.route, lo, hi)}]
    layers.append(pdk.Layer('PathLayer', trail, id='trail', get_path='path', get_color=[120, 120, 120],
                            width_min_pixels=2, joint_rounded=True, cap_rounded=True))
    states, labels = map_states(trail[0]['path'])
    layers.append(pdk.Layer('GeoJsonLayer', states, id='states', stroked=True, filled=False,
                            get_line_color=[170, 170, 170], line_width_min_pixels=1))
    layers.append(pdk.Layer('TextLayer', labels, id='state_labels', get_position='p', get_text='t', get_size=13,
                            get_color=[110, 110, 110], font_weight=600))
    if 'Club sections' in layers_on:
        # OurHike publishes clubs as mile ranges on the trail, not polygons: drawn as a wide band under
        # the rule lines, one colour per club; runs OurHike leaves unattributed get no band
        band = {acr: CLUB_BANDS[i % len(CLUB_BANDS)]
                for i, acr in enumerate(dict.fromkeys(acr for _, _, acr, _ in tr.clubs))}  # tr.clubs: in trail order
        clubs = [{'path': map_path(tr.route, max(a, lo), min(b, hi)), 'club': acr, 'label': name,
                  'line2': 'Maintaining club (OurHike club sections)',
                  'line3': 'mile {:.1f}–{:.1f}'.format(*ref.scale.to_farout([max(a, lo), min(b, hi)])),
                  'color': band[acr]}
                 for a, b, acr, name in tr.clubs if b > lo and a < hi]
        layers.append(pdk.Layer('PathLayer', clubs, id='clubs', get_path='path', get_color='color',
                                width_min_pixels=14, joint_rounded=True, cap_rounded=True, pickable=True))
    if 'Camping rules' in layers_on:
        segs = [{'path': map_path(tr.route, s['start'], s['end']), 'color': A.RULE_COLOR[s['rule']],
                 'label': A.RULE_LABEL[s['rule']], 'line2': s['land_unit'] or s['land_manager'],
                 'line3': 'mile {:.1f}–{:.1f}'.format(*ref.scale.to_farout([s['start'], s['end']]))}
                for s in tr.stretches(lo, hi)]
        # rounded joints: a switchback narrower than a pixel otherwise draws as a mitre spike
        layers.append(pdk.Layer('PathLayer', segs, id='rules', get_path='path', get_color='color',
                                width_min_pixels=5, joint_rounded=True, cap_rounded=True, pickable=True))
    if 'Official shelters & campsites' in layers_on:
        sites = ref.sites[ref.sites.lon.notna() & ref.sites.raw_mile.between(lo, hi)].assign(
            label=lambda s: s.name, line2=lambda s: np.where(s.kind.eq('shelter'), '🛖 Official shelter', '⛺ Official campsite'),
            line3=lambda s: 'mile ' + s.mile.round(1).astype(str), icon=lambda s: s.kind.map(look.marker))
        # sizeUnits is left at its default, pixels: pydeck turns a 'pixels' string into an expression
        layers.append(pdk.Layer('IconLayer', sites[['lon', 'lat', 'label', 'line2', 'line3', 'icon']], id='sites',
                                get_position=['lon', 'lat'], get_icon='icon', get_size=17, pickable=True))
    clusters = pd.DataFrame()
    if 'Flagged comments' in layers_on and len(pts):
        # @unvalidated: 4 mi bins keep circles from piling up at the whole-trail zoom; picked by eye
        pts['bin'] = (pts.est_mile // CLUSTER_MI).astype(int)
        g = pts.groupby('bin')
        clusters = pd.DataFrame({
            'n': g.size(), 'lon': g.lon.median(), 'lat': g.lat.median(), 'mile': g.est_mile.median().round(1),
            'a': g.est_mile.min().round(1), 'b': g.est_mile.max().round(1),
            'waypoint': g.waypoint.agg(lambda s: s.mode().iloc[0]),
            'text': g.text.first().str.slice(0, 160), 'rule': g.rule.agg(lambda s: s.mode().iloc[0] if s.notna().any() else 'unknown'),
            'unit': g.land_unit.agg(lambda s: s.mode().iloc[0] if s.notna().any() else ''),
            'club': g.club.agg(lambda s: s.mode().iloc[0] if s.notna().any() else '')}).reset_index()
        clusters['color'] = clusters.rule.map(A.RULE_COLOR).apply(lambda c: c if isinstance(c, list) else A.RULE_COLOR['unknown'])
        clusters['rule_label'] = A.lookup(clusters.rule, A.RULE_LABEL, 'Rule not confirmed')
        clusters['count'] = clusters.n.astype(str)
        clusters['radius'] = 500 * np.sqrt(clusters.n)  # metres; clamped to 9–26 px below
        clusters['label'] = look.TAB_ICON.get(tab, '') + ' ' + clusters.n.astype(str) + ' ' + tab.lower() + ' near ' + clusters.waypoint
        clusters['line2'] = clusters.rule_label.map(look.rule) + ' · ' + clusters.unit
        # not html.escape'd: Streamlit 1.68's deck tooltip escapes every {field} it fills into the html (its bundle's
        # DeckGlJsonChart passes each value through a replace of & < > " '), so escaping here showed &#x27; on screen
        clusters['line3'] = '“' + clusters.text.fillna('') + '”'
        layers.append(pdk.Layer('ScatterplotLayer', clusters, id='clusters', get_position=['lon', 'lat'],
                                get_fill_color='color', get_line_color=[255, 255, 255], stroked=True,
                                line_width_min_pixels=2, get_radius='radius', radius_min_pixels=9, radius_max_pixels=26,
                                pickable=True))
        layers.append(pdk.Layer('TextLayer', clusters[['lon', 'lat', 'count']], id='counts', get_position=['lon', 'lat'], get_text='count',
                                get_size=12, get_color=[255, 255, 255], font_weight=700))
    tooltip = {'html': '<b>{label}</b><br/>{line2}<br/>{line3}',
               'style': {'fontSize': '12px', 'maxWidth': '320px'}}
    deck = CompactDeck(layers=layers, initial_view_state=map_view(trail[0]['path']),
                    map_provider='carto', map_style='light' if basemap else NO_BASEMAP,
                    tooltip=tooltip)
    with a:
        ev = st.pydeck_chart(deck, height=560, on_select='rerun', selection_mode='single-object',
                             key=f'map_{tab}', width='stretch')
    picked = (ev.selection.get('objects', {}) or {}).get('clusters') if ev and ev.selection else None
    with b:
        if picked:
            p = picked[0]
            with st.container(border=True):
                # what a comment or export says goes through md_literal: shown as written, never read as Markdown
                st.markdown(f'**{look.TAB_ICON.get(tab, "")} {p["n"]} {tab.lower()} near {look.md_literal(p["waypoint"])}**')
                st.caption(f'mile {p["a"]}–{p["b"]} · “{look.md_literal(p["text"])}”')
                st.markdown(f'**{look.rule(p["rule_label"])}**  \n{look.md_literal(p["unit"])}  \n'
                            f'🥾 {look.md_literal(p["club"])} · mile {p["mile"]}')
                st.button(f'Review these {p["n"]} in the table →', on_click=lambda q=p: ss.update(
                    focus=(q['a'], q['b'], q['waypoint'], int(q['bin']), tab, ss.file[1]), view='Table'))
        else:
            st.caption('🔥 Click a fire ring to see its comments.')
        legend = ''.join(f'<div><span style="display:inline-block;width:18px;height:4px;background:rgb{tuple(c)};'
                         f'margin-right:6px;vertical-align:middle"></span>{A.RULE_LABEL[k] if k != "unknown" else "Rule not confirmed"}</div>'
                         for k, c in A.RULE_COLOR.items())
        legend = legend.replace('No dispersed camping', 'Dispersed camping prohibited')
        legend += (f'<div>{look.img(look.SHELTER)}Official shelter</div>'
                   f'<div>{look.img(look.CAMPSITE)}Official campsite</div>')
        st.markdown(f'<div style="font-size:0.8rem;line-height:1.7">{legend}</div>', unsafe_allow_html=True)
    strip(pts, tab, tr, lo, hi)


TRAIL_END_OURHIKE = 2197.9  # OurHike's mile axis ends here (release 2026-11-04-2, measured 2026-12-10); only used
                            # until ATC's land managers are loaded, when the downloaded trail says where it ends


def trail_end_mile():
    """Katahdin on the FarOut 2026 scale the table shows: the end of OurHike's downloaded trail, through the export's
    mile scale."""
    key = rules_key()
    end = float(trail_rules(key).miles[-1]) + 0.1 if key is not None else TRAIL_END_OURHIKE
    return float(reference().scale.to_farout([end])[0])


class CompactDeck(pdk.Deck):
    """pydeck's Deck, serialised without whitespace: pydeck writes its JSON with indent=2, which puts every coordinate
    on a line of its own. The browser parses the same object either way."""

    def to_json(self):
        from pydeck.bindings.json_tools import default_serialize
        return json.dumps(self, sort_keys=True, default=default_serialize, separators=(',', ':'))


MAP_STEP_M = 160  # the map's trail lines are simplified to a quarter of this, 40 m: about a pixel at zoom 12, the
                  # deepest map_view opens at, and half the points of the 15 m the strip and rules page use
MAP_DIGITS = 5    # lon/lat decimals sent to the browser: 1e-5 degree is about 1 m. With the outlines rounded too,
                  # this took the map's JSON for the sample export from 929 kB to 560 kB, and CompactDeck's
                  # whitespace-free JSON from there to 166 kB (measured 2026-12-10)


def map_path(route, a, b):
    """The route between two OurHike miles as the map draws it: simplified to MAP_STEP_M / 4, rounded to MAP_DIGITS."""
    return np.round(np.asarray(route.substring_ll(a, b, step_m=MAP_STEP_M), float), MAP_DIGITS).tolist()


def _rounded(geometry, digits):
    """A GeoJSON geometry with every coordinate rounded, for drawing only."""
    def r(c):
        return [round(c[0], digits), round(c[1], digits)] if isinstance(c[0], (int, float)) else [r(x) for x in c]
    return {**geometry, 'coordinates': r(geometry['coordinates'])}


def map_range(rows, ref, pad=3.0):
    """The OurHike miles the map and strip cover: the comments' own stretch, with `pad` miles either side. None when
    no comment in the export has a trail mile (an export without a mile column), so there is nothing to place."""
    est = pd.to_numeric(rows.est_mile, errors='coerce').dropna()
    if est.empty:
        est = pd.to_numeric(pipeline()[0].est_mile, errors='coerce').dropna()
    if est.empty:
        return None
    oh = ref.scale.to_raw(est.to_numpy(float))
    return float(np.min(oh)) - pad, float(np.max(oh)) + pad


@st.cache_resource(show_spinner=False)
def state_shapes(f, mtime):
    """[(feature for drawing, outline)] for the Census states, read once per download and prepared for map_states'
    distance test. It used to buffer each outline by 0.05° instead: 0.38-0.39 s on the first map of a server
    (measured 2026-12-10), where a prepared outline and shapely.dwithin answer the same question without one."""
    import shapely
    from shapely.geometry import shape
    if f is None:  # ATC's land managers not loaded yet: no outlines to draw
        return []
    with open(f, encoding='utf-8') as fh:
        fc = json.load(fh)
    out = []
    for x in fc['features']:
        g = shape(x['geometry'])
        shapely.prepare(g)
        # drawn with coordinates to 4 decimals (about 10 m); map_states tests the outline as downloaded
        out.append(({**x, 'geometry': _rounded(x['geometry'], 4)}, g))
    return out


def map_states(path):
    """The Census state outlines (saved with ATC's land managers) that the drawn trail touches, and a label for each."""
    from shapely.geometry import LineString
    lands = (ss.get('data_status') or {}).get('atlands')
    f = os.path.join(lands.path, 'states.geojson') if lands and lands.usable else None
    f = f if f and os.path.exists(f) else None
    line = LineString(path)
    import shapely
    keep = [(x, g) for x, g in state_shapes(f, os.path.getmtime(f) if f else 0) if shapely.dwithin(g, line, 0.05)]
    labels = []
    # the band is buffered around a simplified line: buffering every drawn vertex took 0.22 s for 240 miles and
    # 2.76 s for the whole trail; simplified, 0.007 s and 0.053 s, and the labels move 0.024° at most
    # (measured 2026-12-10), a few pixels at the zoom that shows that much trail
    around = line.simplify(0.01).buffer(0.3)
    for x, g in keep:
        part = g.intersection(around)  # label each state where the trail runs through it
        p = (part if not part.is_empty else g).representative_point()
        labels.append({'t': x['properties']['STUSAB'], 'p': [p.x, p.y]})
    return {'type': 'FeatureCollection', 'features': [x for x, _ in keep]}, labels


def map_view(path):
    """Centre and zoom that fit the drawn trail: zoom 7.3 fits the NJ-MA sample's 2.5 degrees, as the fixed view did."""
    xs, ys = [p[0] for p in path], [p[1] for p in path]
    span = max(max(xs) - min(xs), (max(ys) - min(ys)) * 1.3, 0.05)
    return pdk.ViewState(longitude=(min(xs) + max(xs)) / 2, latitude=(min(ys) + max(ys)) / 2,
                         zoom=float(np.clip(np.log2(360 / span) - 0.05, 4, 12)))


def strip(pts, tab, tr, lo_oh, hi_oh):
    ref = reference()
    runs_ = tr.stretches(lo_oh, hi_oh)
    s = pd.DataFrame(runs_)
    s['mile_start'], s['mile_end'] = ref.scale.to_farout(s.start.to_numpy()), ref.scale.to_farout(s.end.to_numpy())
    s['rule'] = s.rule.map(A.RULE_LABEL)
    lo, hi = float(s.mile_start.min()), float(s.mile_end.max())
    inside = pts[pts.rule.eq('prohibited')]
    st.markdown(f'**Along the trail, mile {lo:.0f} – {hi:.0f}** · {len(inside)} of {len(pts)} '
                f'{tab.lower()} comments are in no-camping stretches')
    dom = ['No dispersed camping', 'Allowed with conditions', 'Rule not confirmed']
    rng = [f'rgb{tuple(A.RULE_COLOR[k])}' for k in ('prohibited', 'allowed with conditions', 'unknown')]  # same order as dom
    x = alt.X('mile_start:Q', scale=alt.Scale(domain=[lo, hi]), title=None)
    bars = alt.Chart(s).mark_bar(height=14).encode(
        x=x, x2='mile_end:Q', color=alt.Color('rule:N', scale=alt.Scale(domain=dom, range=rng), legend=None),
        tooltip=['mile_start', 'mile_end', 'rule', 'land_unit', 'land_manager'])
    # only the columns the ticks encode: with every column of every comment (the whole text included) the chart took
    # 26 ms and 318 kB on the sample export's 210 placed Flagged comments, and 37 ms and 776 kB on its 481 Not flagged;
    # with these three, 9 ms and 20 kB, and 9 ms and 44 kB (measured 2026-12-10)
    ticks = alt.Chart(pts[['waypoint', 'est_mile', 'camping_rule']]).mark_tick(color='black', thickness=1, size=22).encode(
        x=alt.X('est_mile:Q', scale=alt.Scale(domain=[lo, hi])), tooltip=['waypoint', 'est_mile', 'camping_rule'])
    st.altair_chart((bars + ticks).properties(height=40), width='stretch')
    runs = pd.DataFrame([{'a': float(ref.scale.to_farout([max(a, lo_oh)])[0]), 'b': float(ref.scale.to_farout([min(b, hi_oh)])[0]),
                          'club': acr} for a, b, acr, _ in tr.clubs if b > lo_oh and a < hi_oh])
    runs['name'] = [CLUB_SHORT.get(c, c) for c in runs.club]
    runs['mid'] = (runs.a + runs.b) / 2
    cb = alt.Chart(runs).mark_bar(height=16, color='#e8ecf4', stroke='white').encode(
        x=alt.X('a:Q', scale=alt.Scale(domain=[lo, hi]), title='FarOut 2026 trail mile'), x2='b:Q', tooltip=['name', 'a', 'b'])
    ct = alt.Chart(runs[runs.b - runs.a > 8]).mark_text(fontSize=11, color='#334').encode(
        x=alt.X('mid:Q', scale=alt.Scale(domain=[lo, hi])), text='name:N')
    st.altair_chart((cb + ct).properties(height=46), width='stretch')


# ------------------------------------------------------------------ step 4

def step4():
    need_file()
    need_trail()
    c, _, _ = pipeline()
    st.markdown(look.step_label(4, ss.file[1]), unsafe_allow_html=True)
    st.header('🪓 Improve the classifier')
    st.write("Every correction you make is kept as a label, and so is every flagged comment you leave ticked in a "
             "hide list you download. Labeled comments keep your answer from then on, and they're the test set the "
             "accuracy below is measured on.")

    def label_set(include_session=True):
        lab = ss.labels if include_session else ss.labels[~ss.labels.comment_id.isin(ss.session_ids)]
        allp = pd.DataFrame({'comment_id': lab.comment_id, 'label': lab.label, 'text_key': None, 'src': lab.source})
        return allp.drop_duplicates('comment_id', keep='last')

    now, before = label_set(True), label_set(False)
    s_now = evaluate.score(evaluate.attach(c, now)[0])
    s_before = evaluate.score(evaluate.attach(c, before)[0])
    # one decimal: on a few hundred labels one untick is 0.2 points, and 99.8% shown as 100% would claim none
    pct = lambda x: '–' if x is None or (isinstance(x, float) and np.isnan(x)) else f'{x:.1%}'
    m = [c.container(border=True, key=f'card_s4_{i}') for i, c in enumerate(st.columns(3))]
    tp, fp, fn = s_now['tp'], s_now['fp'], s_now['fn']
    # no delta on the two rates: a hide list downloaded this run adds its kept labels to one side only, and the jump
    # read as the rules improving when only the labels had changed (review of #2097)
    m[0].metric('🎯 When it flags, reviewers agree', pct(s_now['precision']),
                help='Of the flagged comments with a label, the share labeled stealth. A flag left ticked in a hide list '
                     'you downloaded counts as agreeing, whether or not it was read; an untick counts against.')
    m[0].caption(f'Precision · {tp:,} of {tp + fp:,} labeled flags were stealth · {fp:,} marked not stealth')
    m[1].metric('🔦 Stealth comments it catches', pct(s_now['recall']),
                help='Of the comments labeled stealth, the share the rules flagged. Only the misses someone found count: '
                     'a stealth comment nobody looked at is not in the sum, so the true share can be lower.')
    new_miss = fn - s_before['fn']
    m[1].caption(f'Recall · {tp:,} of {tp + fn:,} comments labeled stealth were flagged · {fn:,} missed' +
                 (f', {new_miss} new this run' if new_miss > 0 else ''))
    by_src = now.src.astype(object).fillna('other labels').replace(
        {'reviewer (this session)': 'corrections', KEPT: 'kept in the hide list you downloaded'}).value_counts()
    this_run = len(ss.session_ids) + len(ss.get('kept_ids', []))
    m[2].metric('🏷️ Labeled comments', f'{s_now["n"]:,}', f'+{this_run:,} this run' if this_run else None)
    m[2].caption(' · '.join(f'{v:,} {k}' for k, v in by_src.items()))
    if ss.labels.empty:
        st.info('No labels yet, so there is nothing to measure against. Correct a few flags on step 3, or upload a '
                'labels file below (any CSV with a comment ID and a 0/1 label).')

    st.subheader("✏️ This run's corrections")
    st.caption('What the rules got wrong, and why.')
    d = decisions(c)
    corr = d[d.comment_id.isin(ss.session_ids) & d.stealth.ne(d.rule_says)]
    if corr.empty:
        st.caption('No corrections yet. Untick or tick comments on step 3.')
    else:
        fp = corr[corr.rule_says]
        st.markdown(f':red-badge[{len(fp)} false positive{"" if len(fp) == 1 else "s"}] '
                    f':orange-badge[{len(corr) - len(fp)} missed]')
        st.dataframe(pd.DataFrame({
            'Correction': np.where(corr.rule_says, 'False positive', 'Missed'),
            'Comment': corr.text.str.slice(0, 200),
            'What the rules did': [what_rules_did(r) for r in corr.itertuples()],
            'Status': 'Overridden'}), hide_index=True, width='stretch')
    a, b, cc = st.columns(3)
    with a.container(key='how_a'):
        st.markdown('**🥾 Right away**')
        st.caption('A labeled comment keeps your answer in every future run, whatever the rules say.')
    with b.container(key='how_b'):
        st.markdown('**🔁 Every run**')
        st.caption('The rules are re-scored against all labels, so a dip in accuracy shows up here.')
    with cc.container(key='how_cc'):
        st.markdown('**🗓️ Periodically**')
        st.caption('The misses get reviewed and the rules tuned, then a new rule set ships.')
    bar = st.container(key='bar')
    t, b = bar.columns([4, 1.4], vertical_alignment='center')
    t.markdown('#### 📜 Rule set history')
    t.markdown('- **Oct 2026** first draft: 72% precision → **v2026.12**: 98% precision, 95% recall on 80 hand labels '
                '(measured on the rebuild\'s rules, before the additions classifier.py lists)\n'
                f'- **{classifier.RULESET}** (Dec 10, 2026): adapted to the ATC export. On the 77 rows ATC already hid: '
                '100% precision, 92% recall. Claude read all 211 flagged comments: about 96% are stealth sites '
                '(`out/evaluation.md`).')
    b.download_button('Download labels', data=lambda labels=ss.labels: labels.to_csv(index=False).encode(), width='stretch',
                      file_name=f'stealth_labels_{dt.date.today()}.csv', icon='🏷️', type='primary')
    # read in a callback, before the script runs: read below the cards, an upload reached them only on the next click
    st.file_uploader('Upload saved labels', type=['csv'], key='labels_upload', on_change=labels_uploaded,
                     help='A labels CSV from this app, or any CSV with a comment ID (or text) column and a 0/1 label.')
    kind, text = ss.pop('labels_note', (None, None))
    if kind == 'error':
        st.error(text)
    elif kind == 'success':
        st.success(text)


def labels_uploaded():
    """Step 4's labels upload, read as it arrives, so the cards above it count the new labels on this very run."""
    up = ss.get('labels_upload')
    if up is None or ss.get('_last_upload') == hashlib.sha1(up.getvalue()).hexdigest():
        return
    try:
        new, unmatched = A.labels_from_upload(up, pipeline()[0])
    except ValueError as e:  # read_labels' own, and pandas' parser, empty-file and UnicodeDecodeError: all ValueError
        ss.labels_note = ('error', f'Could not read labels from {up.name}: {e}')
        return
    # an uploaded row replaces a stored label only when it is as new or newer (app_support.merge_upload), so an older
    # file uploaded again does not undo a later correction
    ss.labels, kept_out = A.merge_upload(ss.labels, new)
    ss._last_upload = hashlib.sha1(up.getvalue()).hexdigest()  # by content: an edited file of the same size is new
    ss.packed = None  # the new labels change step 3's hide list, so the one downloaded no longer matches
    if not save_corrections(new.comment_id.tolist()):  # this session's corrections are written too
        ss.labels_note = ('error', f'The labels from {look.md_literal(up.name)} were read but could not be saved; '
                                   'they are kept for this session. Save again once state/labels.csv can be written.')
        return
    ss.labels_note = ('success', f'Added {len(new) - kept_out:,} labels' +
                      (f'; {kept_out} kept the later label already stored' if kept_out else '') +
                      (f'; {unmatched} matched no comment in this export.' if unmatched else '.'))


def what_rules_did(r):
    if r.rule_says:
        words = f'"{r.matched_terms}" matched. ' if r.matched_terms else ''
        return words + (r.why or r.classification)
    if not r.camping_related:
        return 'No rule fired: no camping words the rules know.'
    return f'Camping words found ("{r.matched_terms}"), but the rules read it as: {r.classification}.'


# ------------------------------------------------------------------ camping rules (a reference page)

@st.cache_resource
def rules_table():
    """The Camping rules page's strip and table (rules_table/table.css and table.js), registered once per server."""
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules_table')
    read = lambda f: open(os.path.join(here, f), encoding='utf-8').read()  # noqa: E731
    return st.components.v2.component('stealth_rules_table', html='<div class="rules"></div>',
                                      css=read('table.css'), js=read('table.js'))


@st.cache_data(show_spinner='Placing ATC\'s camping rules on the trail…')
def placed_rules(grid_file, grid_mtime, page_file, page_mtime, ruleset_mtime, trail_dir, trail_mtime):
    """ATC's rows placed on the trail's tenth-miles. Cached on the files' modification times, so a click on this
    page does not redo the work. Reviewing the rows happens outside the app (the maintainer, 2026-12-10: "We wont
    use streamlit to manage that"), on the CSV this page downloads; a correction lands in the rules file.

    trail_dir is OurHike's download: its trail line re-places each anchored span end on this year's miles
    (atc_rules.resolve), and its elevation_profile.json places the above-treeline rule."""
    grid = json.load(open(grid_file))
    page = atc_rules.parse_page(open(page_file, encoding='utf-8').read()) if page_file else None
    route = trail_route(trail_dir, trail_mtime)
    entries, check = atc_rules.resolve(atc_rules.load_ruleset(), route)
    miles = [g['mile'] for g in grid]
    prof = os.path.join(trail_dir, 'elevation_profile.json')
    elev = atc_rules.elevation_at(miles, json.load(open(prof))) if os.path.exists(prof) else None
    placed = atc_rules.place(miles, [g['admin'] for g in grid], [g.get('state') for g in grid], entries, page, elev)
    return placed, entries, page, [g.get('state') for g in grid], check


@st.cache_data(show_spinner=False)
def rules_page_rows(key):
    """The Camping rules page's rows, one per ATC row, sorted by where each first applies. Cached on the rules' key:
    working out each row's stretches and states walks every tenth of a mile once per row (72 x 21,979), about 0.15 s
    of every visit before (measured 2026-12-10)."""
    placed, entries, page, states, _check = placed_rules(*key)
    live = {f"{r['table']}#{r['row']}": r for r in page or []}
    miles = placed.miles
    rows = []
    for e in entries:
        k = atc_rules.row_key(e)
        hit = [k in m for m in placed.matched]
        secs = atc_rules.sections(miles, hit)
        total = sum(b - a for a, b in secs)
        cat = e['rules'][0]['category'] if e['rules'] else 'unknown'
        rows.append({
            'key': k, 'table': e['table'], 'area': e['area'], 'where': where_text(e), 'rule': cat,
            'changed': k in placed.changed,
            'sections': [[round(a, 1), round(b, 1)] for a, b in secs],
            'miles': (f'{secs[0][0]:.1f} – {secs[-1][1]:.1f}' if secs else '—'),
            'miles_sub': (f'{total:.1f} mi' if len(secs) == 1 else f'{len(secs)} stretches · {total:.1f} mi' if secs
                          else 'not on the trail'),
            'state': ' · '.join(dict.fromkeys(s for s, keep in zip(states, hit) if keep and s)) or '',
            'words': live.get(k, {}).get('camping', ''),
            'start': secs[0][0] if secs else 1e9})
    rows.sort(key=lambda r: r['start'])
    return rows


@st.cache_data(show_spinner=False)
def rules_page_segments(key):
    """The strip over the whole trail: [start, end, category] for each run of one category."""
    placed = placed_rules(*key)[0]
    miles, cat = placed.miles, placed.category
    segs, start = [], 0
    for i in range(1, len(miles) + 1):
        if i == len(miles) or cat[i] != cat[start]:
            segs.append([float(miles[start]), float(miles[i - 1]) + 0.1, cat[start]])
            start = i
    return segs


@st.cache_resource
def how_page():
    """The "How it works" page (how_it_works/page.html, .css, .js), registered once per server."""
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'how_it_works')
    read = lambda f: open(os.path.join(here, f), encoding='utf-8').read()  # noqa: E731
    return st.components.v2.component('stealth_how_it_works', html=read('page.html'), css=read('page.css'),
                                      js=read('page.js'))


def page_how():
    st.markdown('<p class="step-label">HOW IT WORKS</p>', unsafe_allow_html=True)
    st.header('📖 How the screener decides')
    loaded = 'file' in ss and 'mapping' in ss and ourhike_key() is not None
    # key 'hiw_page', not 'how…': look.CSS gives every st-key-how* container the pale-green explainer card
    how_page()(key='hiw_page', data={'numbers': H.numbers(),
                                     'funnel': H.funnel(pipeline()[0], ss.file[1]) if loaded else None})


def where_text(e):
    out = []
    for r in e['rules'][:1]:
        if r['kind'] == 'state_default':
            out.append(f"State default · the {r.get('state', '')} miles no other row decides")
        elif r['kind'] == 'admin':
            lim = f", miles {r['from_mile']:.1f}–{r['to_mile']:.1f}" if r.get('from_mile') is not None else ''
            out.append(f"Manager: {', '.join(r.get('admin') or [])}" + (f" in {r['state']}" if r.get('state') else '') + lim)
        else:
            out.append(f"Landmarks: {r.get('from_landmark') or '?'} → {r.get('to_landmark') or '?'}")
    subs = e['rules'][1:]
    high = [r for r in subs if r['kind'] == 'elevation']
    for r in high:
        out.append(f"above {r['min_ft']:,} ft (treeline): {atc_rules.LABEL[r['category']]}")
    subs = [r for r in subs if r['kind'] != 'elevation']
    if subs:
        kinds = {atc_rules.LABEL[r['category']] for r in subs}
        out.append(f"+ {len(subs)} sub-area{'s' * (len(subs) != 1)} ({', '.join(sorted(kinds))})")
    if any(r.get('ruling') for r in e['rules']):
        out.append('maintainer ruling')
    return ' · '.join(out)


def state_ticks(miles, states, min_run=5.0):
    """Where each state's first stretch of at least `min_run` miles starts, for the strip's labels (the trail
    touches WV at mile 644 on Peters Mountain long before Harpers Ferry; a touch is not where WV starts)."""
    ticks, seen, start = [], set(), 0
    for i in range(1, len(states) + 1):
        if i == len(states) or states[i] != states[start]:
            st_ = states[start]
            if st_ and st_ not in seen and miles[i - 1] - miles[start] >= min_run:
                ticks.append((st_, float(miles[start])))
                seen.add(st_)
            start = i
    return ticks


def page_rules():
    st.markdown('<p class="step-label">CAMPING RULES</p>', unsafe_allow_html=True)
    st.header('📜 What each stretch of the A.T. allows')
    data = ss.get('data_status') or {}
    lands = data.get('atlands')
    if not (lands and lands.usable):
        st.info("ATC's land managers are not loaded yet (see DATA in the sidebar), so the rows cannot be placed on "
                'the trail.')
        return
    if not os.path.exists(atc_rules.RULESET):
        st.error('research/atc_camping_rules.json is missing: no row has been placed.')
        return
    if not ruleset_readable(os.path.getmtime(atc_rules.RULESET)):
        st.error('research/atc_camping_rules.json could not be read as a list of rows, so no row has been placed. '
                 'Check the file, or take it again from the repository.')
        return
    key = rules_key()
    if key is None:
        st.info("OurHike's trail is not loaded yet (see DATA in the sidebar), so the rows cannot be placed.")
        return
    # the same key as step 3's trail_rules, so a visit here after step 3 finds the rows already placed (it used the
    # trail file's time while step 3 used saved.json's, and placed every row a second time: 0.5 s, measured 2026-12-10)
    placed, entries, page, states, check = placed_rules(*key)
    rows = rules_page_rows(key)
    miles = placed.miles
    if check:
        st.warning(f'The trail has moved near {len(check)} span end(s) since the rules were placed, so check '
                   'these rows: ' + '; '.join(f"{c['area']} ({c['end']}, {c['moved_m']} m off the trail now)"
                                              for c in check))
    st.write(f"{len(entries)} rows from ATC's camping-regulations page, each placed on OurHike's trail miles. Where "
             'rows overlap, the most restrictive wins, as the page itself asks. To review the rows, download them '
             'as a CSV.')

    c1, c2 = st.columns([2, 1.4], vertical_alignment='bottom')
    tables = sorted({r['table'] for r in rows}, key=lambda t: min(r['start'] for r in rows if r['table'] == t))
    pick_t = c1.selectbox('Table on ATC\'s page', ['All'] + tables, key='rules_table_f')
    shown = [r for r in rows if pick_t == 'All' or r['table'] == pick_t]
    # the miles are OurHike's, the axis the rows are placed on, and the column names say so: step 3 shows FarOut's,
    # and a mile in this file read as FarOut's would put a rule's ends in the wrong place
    out = pd.DataFrame([{'table': r['table'], 'area': r['area'], 'states': r['state'],
                         'first_mile_ourhike': r['sections'][0][0] if r['sections'] else None,
                         'last_mile_ourhike': r['sections'][-1][1] if r['sections'] else None,
                         'stretches_ourhike_miles': ' ; '.join(f'{a:.1f}-{b:.1f}' for a, b in r['sections']),
                         'where_it_applies': r['where'], 'rule': atc_rules.LABEL[r['rule']], 'atc_words': r['words'],
                         'atc_changed_since_placed': r['changed']} for r in rows])
    c2.download_button('⬇ Download as CSV', lambda out=out: out.to_csv(index=False).encode(), 'atc_camping_rules.csv', 'text/csv',
                       width='stretch')

    picked = ss.get('rule_pick')
    shown = [r | {'picked': r['key'] == picked} for r in shown]  # rules_page_rows' list is cached: not changed here
    segs = rules_page_segments(key)
    pick_secs = next((r['sections'] for r in rows if r['key'] == picked), [])
    by_key = {r['key']: r for r in rows}

    def on_pick():  # answered before the next run, as draw_table's events are, so a pick costs one run, not two
        p = ss['rules_tbl'].get('pick')
        if p and p != picked and p in by_key:
            ss.rule_pick = p

    rules_table()(key='rules_tbl', on_pick_change=on_pick, data=dict(
        strip={'segments': segs, 'ticks': state_ticks(miles, states), 'hi': float(miles[-1]) + 0.1,
               'picked': pick_secs},
        rows=[{k: v for k, v in r.items() if k not in ('start', 'table')} for r in shown],
        empty='No row matches these filters.'))
    if placed.missing:
        st.warning(f"ATC's page has {len(placed.missing)} row(s) no rule places yet: " +
                   '; '.join(f"{m['table']}: {m['area']}" for m in placed.missing))


if ss.get('labels_moved'):  # app_support.read_saved_labels set the unreadable store aside rather than crash
    st.warning(f'state/labels.csv could not be read, so it was kept as {os.path.basename(ss.labels_moved)} and this '
               'session starts with no saved labels. Upload a good labels file on step 4 to carry on.')
with timed(f'page{ss.step}'):
    {1: step1, 2: step2, 3: step3, 4: step4, 5: page_rules, 6: page_how}[ss.step]()
if TIMING:
    print(f'[timing] step {ss.step} view {ss.get("view")} total {time.perf_counter() - _T0:.2f} s | '
          + ' | '.join(_SECTIONS), file=sys.stderr, flush=True)
