"""Download the data the screener needs at run time, into a local cache folder that is never committed.

Four sources, each reported to the sidebar's DATA block as a `Status` (a dot colour, a word, a detail line):

OurHike trail data
    The route, its miles, shelters, campsites, club sections and elevation profile (OURHIKE_FILES; the profile places
    'No camping above treeline'), from OurHike's public bucket (https://data.ourhike.org, UA environment). Checked
    once per app start, as the maintainer chose (2026-12-10): `latest.json` is OurHike's release manifest and carries
    a SHA-256 for every file, so a file is downloaded only when its hash differs from the saved copy. A file that
    fails its hash is not saved. Checked 2026-12-10 for five of the six: every file but elevation_profile.json
    matched the copies fetched by hand; elevation_profile.json has passed only this module's own hash check.
    `latest.json` is 858 KB, 272 KB compressed, fetched in 0.47 s from here (measured 2026-12-10).

ATC land managers
    ATC's AT_Lands layer (at_lands.py): the manager (ADMIN) of the land under every 0.1 mi of the trail, which the
    camping rules hang on. It carries no release number but publishes when its data was last edited, so it is
    downloaded again whenever that date moves (checked once per app start, like OurHike's files). The table is in
    OurHike's miles, so a new OurHike release places the saved parcels again on the new release's miles. Each
    download also fetches the 14 A.T. states' outlines from the Census Bureau's TIGERweb (tigerweb.geo.census.gov,
    at_lands.fetch_states), which put each tenth-mile in a state and draw the map's state outlines.

ATC camping rules
    ATC's camping-regulations page (atc_rules.parse_page), read every start and checked against the placed rules:
    a row whose Camping words or Area changed reads 'Rule not confirmed' until the rules file is updated.

ATC campsite index
    ATC's Campsite Sustainability Index (csi.py), downloaded again when the layer's edit date moves or OurHike
    publishes a new release (the saved sites keep only the OurHike mile each was placed at, not where it is).

The hosts these reach: data.ourhike.org, ATC's map servers (services1.arcgis.com for AT_Lands, services9.arcgis.com
for the index), appalachiantrail.org and tigerweb.geo.census.gov. Outside this module (app.py), the app reaches
docs.google.com only when the reviewer pastes a Google Sheets link on step 1, and the reviewer's browser asks Carto
for map tiles only when the map's 'Background map' toggle is on.

Nothing is ever written back to any source. The cache folder (default `cache/` beside this file,
or $SCREENER_CACHE) is listed in .gitignore; on a hosted copy it is the server's temporary disk and
is simply downloaded again after a restart.

Requests send a generic User-Agent: data.ourhike.org answers Python's default one with 403
(measured 2026-12-10), and nothing identifying a person or a club goes in it.
"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

CACHE = Path(os.environ.get('SCREENER_CACHE', Path(__file__).resolve().parent / 'cache'))
OURHIKE = os.environ.get('SCREENER_OURHIKE_BASE', 'https://data.ourhike.org/environments/ua')
OURHIKE_FILES = ['trails.geojson', 'trail_miles.json', 'poi_shelter.geojson', 'poi_campsite.geojson',
                 'club_sections.json', 'elevation_profile.json']  # the last places 'No camping above treeline'
USER_AGENT = 'ourhike-club-tools/0.1'
CHECK_TIMEOUT_S = 15   # @unvalidated: long enough for latest.json on a slow link (0.47 s here), short enough
                       # that an offline start falls back to the saved copy before the reviewer gives up.
FILE_TIMEOUT_S = 120   # @unvalidated: trails.geojson is 4 MB on the wire; 120 s allows ~33 KB/s.

Progress = Callable[['Status'], None]


@dataclass
class Status:
    """What the sidebar shows for one source. `state` picks the dot: ok, warn, bad, busy or wait."""
    name: str
    state: str
    word: str
    detail: str = ''
    fraction: float | None = None   # 0..1 while downloading, else None
    path: Path | None = None        # the folder to read from, when there is a usable copy
    extra: dict = field(default_factory=dict)

    @property
    def usable(self):
        return self.path is not None


def _get(url, timeout, on_bytes=None):
    """GET a URL and return its body, decompressed. on_bytes(n) is called as the body arrives."""
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept-Encoding': 'gzip'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        chunks, n = [], 0
        while chunk := r.read(256 * 1024):
            chunks.append(chunk)
            n += len(chunk)
            if on_bytes:
                on_bytes(n)
        body = b''.join(chunks)
        return gzip.decompress(body) if r.headers.get('Content-Encoding') == 'gzip' else body


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _reason(e):
    """One short phrase for why a request failed, for the detail line."""
    if isinstance(e, TimeoutError) or 'timed out' in str(e):
        return 'timed out'
    if isinstance(e, urllib.error.HTTPError):
        return f'HTTP {e.code}'
    if isinstance(e, urllib.error.URLError):
        return 'no connection'
    return type(e).__name__


def _when(ts):
    d = dt.datetime.fromtimestamp(ts)
    return f'{d:%b} {d.day}'  # not '%-d': Windows' strftime refuses it (the owner runs Windows)


def _day(ms):
    """An ArcGIS edit time (ms since 1970) as 'Apr 15, 2026'."""
    d = dt.datetime.fromtimestamp(ms / 1000)
    return f'{d:%b} {d.day}, {d.year}'


# ------------------------------------------------------------------ OurHike

def ourhike(progress: Progress | None = None, cache: Path = CACHE, base: str = OURHIKE) -> Status:
    """Make sure cache/ourhike holds the files `latest.json` names, and say how that went."""
    name, folder = 'OurHike trail data', cache / 'ourhike'
    saved = _read_json(folder / 'saved.json')  # {release, saved_at}, written last, so it names a complete set
    have = saved and all((folder / f).exists() for f in OURHIKE_FILES)
    tell = progress or (lambda s: None)
    tell(Status(name, 'busy', 'Checking', 'Asking data.ourhike.org for the latest release'))
    try:
        latest = json.loads(_get(f'{base}/latest.json', CHECK_TIMEOUT_S))
        release, arts = latest['release'], latest['artifacts']
        stale = [f for f in OURHIKE_FILES if not (folder / f).exists() or _sha256(folder / f) != arts[f]['sha256']]
    except Exception as e:  # noqa: BLE001 - any failure to check falls back to the saved copy
        if have:
            return Status(name, 'warn', 'Saved copy',
                          f"Couldn't reach data.ourhike.org ({_reason(e)}). Using release {saved['release']}, "
                          f"saved {_when(saved['saved_at'])}.", path=folder, extra={'retry': True})
        return Status(name, 'bad', 'Not loaded',
                      f"Couldn't reach data.ourhike.org ({_reason(e)}). Steps 2 and 3 need it.", extra={'retry': True})

    if stale:
        total = sum(arts[f].get('transfer_bytes', 0) for f in stale) or 1
        done, part = 0, folder / '.part'
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir(parents=True, exist_ok=True)
        try:
            for f in stale:
                def on_bytes(n, f=f):
                    tell(Status(name, 'busy', 'Downloading', f'{f} · {(done + n) / 1e6:.1f} of {total / 1e6:.1f} MB',
                                fraction=min(1.0, (done + n) / total)))
                body = _get(f'{base}/releases/{release}/{f}', FILE_TIMEOUT_S, on_bytes)
                if hashlib.sha256(body).hexdigest() != arts[f]['sha256']:
                    raise ValueError(f'{f} did not match its SHA-256 in latest.json')
                (part / f).write_bytes(body)
                done += arts[f].get('transfer_bytes', 0)
            for f in stale:  # only now that every file arrived whole does any saved file change
                os.replace(part / f, folder / f)
        # A failed download leaves the saved copy as it was. A failure inside the os.replace loop can leave some
        # of the new release's files in place, but saved.json still names the old release, and the next start's
        # hash check downloads whatever does not match.
        except Exception as e:  # noqa: BLE001
            shutil.rmtree(part, ignore_errors=True)
            if have:
                return Status(name, 'warn', 'Saved copy',
                              f"Download of release {release} failed ({_reason(e)}). Using release "
                              f"{saved['release']}, saved {_when(saved['saved_at'])}.", path=folder,
                              extra={'retry': True})
            return Status(name, 'bad', 'Not loaded', f'Download failed ({_reason(e)}). Steps 2 and 3 need it.',
                          extra={'retry': True})
        shutil.rmtree(part, ignore_errors=True)
        _write_json(folder / 'saved.json', {'release': release, 'saved_at': time.time()})
    elif not saved or saved.get('release') != release:
        _write_json(folder / 'saved.json', {'release': release, 'saved_at': time.time()})

    return Status(name, 'ok', 'Up to date', f'release {release} · checked {dt.datetime.now():%H:%M}', path=folder,
                  extra={'release': release, 'downloaded': stale})


# ------------------------------------------------------------------ ATC land managers

MAX_UNPLACED = 0.01  # @unvalidated: the share of tenth-miles allowed to find no land manager before a placed table is
                     # refused as a short answer from ATC's server. 13 of 21,979 (0.06%) found none on 2026-12-10
                     # (cache/atlands/per_mile.json); a short answer was never observed, so how many it would leave is
                     # not known. A tenth-mile with no manager is not the cautious case: no manager row matches it, so
                     # a state's own row can decide it, and Maine's and Georgia's read 'allowed with conditions'.


def _per_mile(layer, route, fc, states):
    """layer.per_mile, refused when more than MAX_UNPLACED of the trail found no manager, so a short answer is
    never saved as a complete table (and then trusted until ATC next edits the layer)."""
    rows = layer.per_mile(route, fc, states)
    unplaced = sum(r.get('admin') is None for r in rows)
    if not rows or unplaced > MAX_UNPLACED * len(rows):
        raise ValueError(f'{unplaced:,} of {len(rows):,} tenth-miles found no land manager')
    return rows


def atlands(progress: Progress | None = None, cache: Path = CACHE, ourhike_dir: Path | None = None, layer=None) -> Status:
    """Make sure cache/atlands holds ATC's AT_Lands polygons on the trail and their manager at every 0.1 mi.

    The layer carries no release number, but it publishes when its data was last edited (editingInfo); a copy
    saved under an older edit date is downloaded again. The download needs OurHike's trail to know which
    polygons the trail crosses, so it runs after ourhike() and is skipped while that has no usable copy.

    per_mile.json is keyed by OurHike mile, so it belongs to one OurHike release. A copy placed on another release
    is placed again from the saved parcels and state outlines, with nothing downloaded: app_support.TrailRules
    looks the table up by the current release's miles, so a stale one would put each manager beside the wrong mile.
    """
    import at_lands  # here, not at the top: the tests pass their own `layer`
    layer = layer or at_lands
    name, folder = 'ATC land managers', cache / 'atlands'
    saved = _read_json(folder / 'saved.json')  # {edited, release, saved_at}, written last: it names a complete set
    have = saved and (folder / 'per_mile.json').exists()
    tell = progress or (lambda s: None)
    when = _day
    if ourhike_dir is None:
        return Status(name, 'wait', 'Waiting', 'Needs the OurHike trail first.')
    release = (_read_json(Path(ourhike_dir) / 'saved.json') or {}).get('release')  # whose miles per_mile is on
    tell(Status(name, 'busy', 'Checking', "Asking ATC's map server when the layer was last edited"))
    try:
        edited = layer.last_edited()
    except Exception as e:  # noqa: BLE001 - any failure to check falls back to the saved copy
        if have:
            return Status(name, 'warn', 'Saved copy', f"Couldn't reach ATC's map server ({_reason(e)}). Using the "
                          f"copy of {when(saved['edited'])} data, saved {_when(saved['saved_at'])}.", path=folder,
                          extra={'retry': True})
        return Status(name, 'bad', 'Not loaded', f"Couldn't reach ATC's map server ({_reason(e)}). Camping rules "
                      "read 'Rule not confirmed' until it loads; flags still work.", extra={'retry': True})
    moved = have and saved.get('release') != release  # OurHike's miles may have moved under the saved table
    # states.geojson is only the map's state outlines (per_mile.json already carries each tenth-mile's state), but
    # nothing else would ever fetch it again: a saved copy without it is downloaded again rather than drawn without
    outlines = (folder / 'states.geojson').exists()
    kept = (folder / 'parcels.geojson').exists() and outlines
    if not have or saved.get('edited') != edited or not outlines or (moved and not kept):
        try:
            import geo
            route = geo.Route.from_ourhike(str(ourhike_dir))
            fc = layer.fetch(route, lambda f, what: tell(Status(name, 'busy', 'Downloading', what, fraction=f)))
            tell(Status(name, 'busy', 'Downloading', 'state outlines (Census TIGERweb)', fraction=1.0))
            states = layer.fetch_states()
            tell(Status(name, 'busy', 'Placing', 'a manager and a state on every 0.1 mi of the trail', fraction=1.0))
            rows = _per_mile(layer, route, fc, states)
            folder.mkdir(parents=True, exist_ok=True)
            _write_json(folder / 'parcels.geojson', fc)
            _write_json(folder / 'per_mile.json', rows)
            _write_json(folder / 'states.geojson', states)  # the map draws the states the comments are in
            _write_json(folder / 'saved.json', {'edited': edited, 'release': release, 'saved_at': time.time()})
        except Exception as e:  # noqa: BLE001 - a failed update leaves the saved copy as it was
            if have:
                return Status(name, 'warn', 'Saved copy', f'Download of the {when(edited)} edit failed '
                              f"({_reason(e)}). Using the copy of {when(saved['edited'])} data.", path=folder,
                              extra={'retry': True})
            return Status(name, 'bad', 'Not loaded', f"Download failed ({_reason(e)}). Camping rules read 'Rule not "
                          "confirmed' until it loads; flags still work.", extra={'retry': True})
    elif moved:
        try:
            import geo
            tell(Status(name, 'busy', 'Placing', f'the saved parcels on OurHike release {release}', fraction=1.0))
            route = geo.Route.from_ourhike(str(ourhike_dir))
            rows = _per_mile(layer, route, _read_json(folder / 'parcels.geojson'), _read_json(folder / 'states.geojson'))
            _write_json(folder / 'per_mile.json', rows)
            _write_json(folder / 'saved.json', {**saved, 'release': release})
        except Exception as e:  # noqa: BLE001 - a failed placing leaves the saved copy as it was
            return Status(name, 'warn', 'Saved copy', f'Placing the saved parcels on OurHike release {release} failed '
                          f"({_reason(e)}). Using them on the miles of release {saved.get('release') or 'unknown'}.",
                          path=folder, extra={'retry': True})
    return Status(name, 'ok', 'Up to date', f'edited {when(edited)} · checked {dt.datetime.now():%H:%M}',
                  path=folder, extra={'edited': edited})


# ------------------------------------------------------------------ ATC campsite index

def csi(progress: Progress | None = None, cache: Path = CACHE, ourhike_dir: Path | None = None, layer=None) -> Status:
    """Make sure cache/csi holds ATC's Campsite Sustainability Index sites, placed on the trail's miles.

    Same pattern as atlands(): the layer publishes when its data was last edited, and a copy saved under an older
    date is downloaded again. The sites include user-created campsites, which the app never sends anywhere (csi.py)."""
    import csi as csi_layer  # here, not at the top: the tests pass their own `layer`
    layer = layer or csi_layer
    name, folder = 'ATC campsite index', cache / 'csi'
    saved = _read_json(folder / 'saved.json')  # {edited, release, saved_at, sites}, written last
    have = saved and (folder / 'sites.json').exists()
    tell = progress or (lambda s: None)
    when = _day
    if ourhike_dir is None:
        return Status(name, 'wait', 'Waiting', 'Needs the OurHike trail first.')
    release = (_read_json(Path(ourhike_dir) / 'saved.json') or {}).get('release')  # whose miles the sites are on
    tell(Status(name, 'busy', 'Checking', "Asking ATC's map server when the index was last edited"))
    try:
        edited = layer.last_edited()
    except Exception as e:  # noqa: BLE001 - any failure to check falls back to the saved copy
        if have:
            return Status(name, 'warn', 'Saved copy', f"Couldn't reach ATC's map server ({_reason(e)}). Using the "
                          f"{saved['sites']:,} sites of {when(saved['edited'])}.", path=folder, extra={'retry': True})
        return Status(name, 'bad', 'Not loaded', f"Couldn't reach ATC's map server ({_reason(e)}). Comments show "
                      'no CSI site until it loads.', extra={'retry': True})
    # sites.json keeps each site's OurHike mile but not where the site is, so a new OurHike release means a fresh
    # download (about 1 s, csi.fetch) rather than placing the saved sites again
    if not have or saved.get('edited') != edited or saved.get('release') != release:
        try:
            import geo
            rows = layer.fetch(lambda n: tell(Status(name, 'busy', 'Downloading', f'{n:,} sites')))
            route = geo.Route.from_ourhike(str(ourhike_dir))
            placed = layer.place(route, rows)
            folder.mkdir(parents=True, exist_ok=True)
            _write_json(folder / 'sites.json', json.loads(placed.to_json(orient='records')))
            saved = {'edited': edited, 'release': release, 'saved_at': time.time(), 'sites': len(placed)}
            _write_json(folder / 'saved.json', saved)
        except Exception as e:  # noqa: BLE001 - a failed update leaves the saved copy as it was
            if have:
                return Status(name, 'warn', 'Saved copy', f'Download of the {when(edited)} edit failed '
                              f"({_reason(e)}). Using the {saved['sites']:,} sites of {when(saved['edited'])}.",
                              path=folder, extra={'retry': True})
            return Status(name, 'bad', 'Not loaded', f'Download failed ({_reason(e)}). Comments show no CSI site '
                          'until it loads.', extra={'retry': True})
    return Status(name, 'ok', 'Up to date', f"{saved['sites']:,} sites · edited {when(edited)}", path=folder,
                  extra={'edited': edited})


# ------------------------------------------------------------------ ATC camping regulations

def regs(progress: Progress | None = None, cache: Path = CACHE, url: str | None = None, ruleset=None) -> Status:
    """Read ATC's camping-regulations page and say whether its rows still match the placed rules.

    The rules themselves (which miles each row covers, and its category) come from atc_rules.RULESET and apply
    with or without the page; the page supplies ATC's own words for the Camping rules page and the check that a
    row has not been reworded or renamed since it was placed (atc_rules.row_changed). So an unreachable page is
    amber, never red.
    """
    import atc_rules
    name, folder = 'ATC camping rules', cache / 'regs'
    url = url or atc_rules.PAGE_URL
    tell = progress or (lambda s: None)
    try:
        ruleset = ruleset if ruleset is not None else atc_rules.load_ruleset()
    # ValueError: JSONDecodeError, a file cut off mid-write. KeyError and TypeError: valid JSON without a 'rows' list
    # at the top (`{}` raises KeyError, `[]` TypeError), which load_ruleset indexes into.
    except (OSError, ValueError, KeyError, TypeError) as e:
        return Status(name, 'bad', 'Not placed', f'research/atc_camping_rules.json is missing or unreadable '
                      f"({_reason(e)}), so no row is placed on the trail and every camping rule reads 'Rule not "
                      "confirmed'.")
    saved = _read_json(folder / 'saved.json')
    tell(Status(name, 'busy', 'Checking', "Reading ATC's camping-regulations page"))
    try:
        page = _get(url, CHECK_TIMEOUT_S).decode('utf-8')
        rows = atc_rules.parse_page(page)
        if len(rows) < 10:  # the page's 16 tables held 72 rows on 2026-12-10; a handful means a different page
            raise ValueError(f'only {len(rows)} rows found')
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'page.html').write_text(page, encoding='utf-8')
        _write_json(folder / 'saved.json', {'saved_at': time.time(), 'rows': len(rows)})
    except Exception as e:  # noqa: BLE001 - the rules still apply without the page
        if saved and (folder / 'page.html').exists():
            return Status(name, 'warn', 'Saved copy', f"Couldn't reach appalachiantrail.org ({_reason(e)}). ATC's "
                          f"words are from the page saved {_when(saved['saved_at'])}.", path=folder,
                          extra={'retry': True, 'rows': len(ruleset)})
        return Status(name, 'warn', 'Not loaded', f"Couldn't reach appalachiantrail.org ({_reason(e)}). The "
                      f"{len(ruleset)} placed rows still apply; ATC's words and the change check need the page.",
                      extra={'retry': True, 'rows': len(ruleset)})
    live = {f"{r['table']}#{r['row']}": r for r in rows}
    changed = [e for e in ruleset if atc_rules.row_changed(e, live.get(atc_rules.row_key(e)))]  # no hash: changed
    new = [k for k in live if k not in {atc_rules.row_key(e) for e in ruleset}]
    if changed or new:
        bits = ([f'changed {len(changed)} row{"s" * (len(changed) != 1)}'] if changed else []) + \
               ([f'added {len(new)}'] if new else [])
        return Status(name, 'warn', 'Changed', f"ATC {' and '.join(bits)} since the rules were placed; "
                      "those read 'Rule not confirmed' until the rules file places them again.", path=folder,
                      extra={'changed': len(changed), 'new': len(new)})
    return Status(name, 'ok', 'Up to date', f'{len(rows)} rows match · checked {dt.datetime.now():%H:%M}',
                  path=folder, extra={'rows': len(rows)})


# ------------------------------------------------------------------ once per app start

_lock = threading.Lock()
_done: dict[str, Status] = {}


def ensure(key: str, progress: Progress | None = None) -> Status:
    """Run a source's check once per server process: Streamlit re-runs app.py on every click, but this
    module is imported once, so `_done` lasts until the app is restarted or `forget` is called.

    The lock guards the dictionary only, never a download: a check can take minutes on a slow link, and a
    Try again click (forget) must not wait for it."""
    with _lock:
        if key in _done:
            return _done[key]
        trail = _done.get('ourhike')
    try:
        if key in ('atlands', 'csi'):
            result = {'atlands': atlands, 'csi': csi}[key](progress,
                                                          ourhike_dir=trail.path if trail and trail.usable else None)
        else:
            result = {'ourhike': ourhike, 'regs': regs}[key](progress)
    except Exception as e:  # noqa: BLE001 - an unforeseen failure is a red row with Try again, never a dead thread
        # Without this, the exception ended _run's thread before _done was set: this source and every one after it
        # read Waiting for good, with no Try again, and each rerun's start() began a thread that died the same way.
        result = Status(NAMES.get(key, key), 'bad', 'Failed', f'{type(e).__name__}: {e}'[:200], extra={'retry': True})
    with _lock:
        _done[key] = result
        _live.pop(key, None)
    return result


NEEDS = {'atlands': 'ourhike', 'csi': 'ourhike'}  # a source that answers Waiting until the other has a usable copy


def forget(key: str):
    """The sidebar's Try again: the next `ensure` checks this source afresh, and every source left Waiting on it
    too. A Waiting row has no Try again of its own, and `ensure` keeps its answer, so without this the land managers
    and the campsite index would read Waiting until the app restarted, after a failed first OurHike check."""
    with _lock:
        for k in [key] + [d for d, on in NEEDS.items() if on == key and d in _done and _done[d].state == 'wait']:
            _done.pop(k, None)
            _live.pop(k, None)


# ------------------------------------------------------------------ in the background

ORDER = ('ourhike', 'regs', 'csi', 'atlands')  # the trail first (csi and atlands need it), the slow one last
NAMES = {'ourhike': 'OurHike trail data', 'atlands': 'ATC land managers', 'regs': 'ATC camping rules',
         'csi': 'ATC campsite index'}
_live: dict[str, Status] = {}
_thread: threading.Thread | None = None
_start_lock = threading.Lock()


def start(keys=ORDER):
    """Check every source in a background thread, in ORDER, and return at once.

    The owner asked to upload and run the data checks while the downloads run (2026-12-10: "Donwloading the land
    managers is extremely slow"); steps 1 and 2 use none of the downloads. One thread per server process: a call
    while it runs does nothing, and a call after Try again (forget) starts it again for what is missing."""
    global _thread
    with _start_lock:
        if _thread is not None and _thread.is_alive():
            return
        if all(k in _done for k in keys):
            return
        _thread = threading.Thread(target=_run, args=(tuple(keys),), name='screener-downloads', daemon=True)
        _thread.start()


def _run(keys):
    # in ORDER whatever order the caller passed: a land-manager or campsite check run before the trail's would answer
    # Waiting, with no Try again of its own, until the next forget('ourhike')
    for key in sorted(keys, key=lambda k: ORDER.index(k) if k in ORDER else len(ORDER)):
        if key in _done:
            continue
        phases, t0 = [], time.perf_counter()

        def progress(s, k=key, phases=phases):
            _live[k] = s
            step = (s.detail or s.word).split(' · ')[0] if s.word == 'Downloading' else s.word
            if not phases or phases[-1][0] != step:
                phases.append((step, time.perf_counter()))

        _report(NAMES.get(key, key), ensure(key, progress=progress), phases, t0)


def _report(name, status, phases, t0):
    """One line per source in the window the app was started from, with how long each part took, so a slow first
    start on somebody's own connection says which download was slow. The owner's took several minutes (2026-12-10)
    where this folder's sandbox took 13.4 s from an empty cache, so the difference is the link or the machine."""
    end = time.perf_counter()
    parts = [f'{step} {b - a:.1f} s' for (step, a), (_, b) in zip(phases, [*phases[1:], (None, end)])]
    print(f'[downloads] {name}: {status.word} in {end - t0:.1f} s' + (f" ({' · '.join(parts)})" if parts else ''),
          file=sys.stderr, flush=True)


def current(key: str) -> Status:
    """A source's answer once its check has finished, else its latest progress, else Waiting."""
    return _done.get(key) or _live.get(key) or Status(NAMES.get(key, key), 'wait', 'Waiting')


def finished(keys=ORDER) -> bool:
    return all(k in _done for k in keys)


def _read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def _write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.part')
    tmp.write_text(json.dumps(obj))
    os.replace(tmp, path)
