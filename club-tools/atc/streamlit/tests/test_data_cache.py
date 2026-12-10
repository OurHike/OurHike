"""data_cache: what the sidebar's DATA block reports in each of the mock's four states (2026-12-10).

A local HTTP server stands in for data.ourhike.org: it serves a synthetic `latest.json` and release files,
gzip-encoded the way the bucket serves them (measured 2026-12-10: Content-Encoding gzip, Content-Length equal to
the manifest's transfer_bytes). Nothing here touches the network.
"""
import gzip
import hashlib
import http.server
import json
import threading

import pytest

import data_cache as dc


def _artifacts(files):
    out = {}
    for name, body in files.items():
        out[name] = {'sha256': hashlib.sha256(body).hexdigest(), 'size_bytes': len(body),
                     'transfer_bytes': len(gzip.compress(body))}
    return out


def _release(tag, n=1):
    """Five small files standing in for OurHike's; n changes their contents between releases."""
    return {f: json.dumps({'file': f, 'release': tag, 'n': n}).encode() for f in dc.OURHIKE_FILES}


class Bucket:
    """A fake bucket: `latest.json` names `self.release`; `self.files` are served under releases/<tag>/."""

    def __init__(self):
        self.release, self.files, self.broken, self.requests = '2026-11-04-2', _release('2026-11-04-2'), set(), []
        bucket = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - the stdlib's name
                bucket.requests.append(self.path)
                name = self.path.rsplit('/', 1)[-1]
                if self.path.endswith('/latest.json'):
                    body = json.dumps({'release': bucket.release, 'artifacts': _artifacts(bucket.files)}).encode()
                elif f'/releases/{bucket.release}/' in self.path and name in bucket.files:
                    body = bucket.files[name]
                    if name in bucket.broken:
                        body = body + b' corrupted'
                else:
                    self.send_error(404)
                    return
                z = gzip.compress(body)
                self.send_response(200)
                self.send_header('Content-Encoding', 'gzip')
                self.send_header('Content-Length', str(len(z)))
                self.end_headers()
                self.wfile.write(z)

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.base = f'http://127.0.0.1:{self.server.server_port}/environments/ua'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def bucket():
    b = Bucket()
    yield b
    b.server.shutdown()


DOWN = 'http://127.0.0.1:9/environments/ua'  # port 9 (discard): nothing listens, so the connection is refused


def test_first_start_downloads_every_file_and_reports_up_to_date(bucket, tmp_path):
    seen = []
    s = dc.ourhike(seen.append, cache=tmp_path, base=bucket.base)
    assert (s.state, s.word) == ('ok', 'Up to date')
    assert s.detail.startswith('release 2026-11-04-2 · checked ')
    assert sorted(s.extra['downloaded']) == sorted(dc.OURHIKE_FILES)
    for f in dc.OURHIKE_FILES:
        assert (tmp_path / 'ourhike' / f).read_bytes() == bucket.files[f]
    # the sidebar saw the check first, then a progress bar that only moved forward and ended at 100%
    assert seen[0].word == 'Checking'
    fractions = [x.fraction for x in seen if x.word == 'Downloading']
    assert fractions == sorted(fractions) and fractions[-1] == pytest.approx(1.0)


def test_second_start_downloads_nothing_when_every_hash_matches(bucket, tmp_path):
    dc.ourhike(cache=tmp_path, base=bucket.base)
    bucket.requests.clear()
    s = dc.ourhike(cache=tmp_path, base=bucket.base)
    assert (s.state, s.extra['downloaded']) == ('ok', [])
    assert bucket.requests == ['/environments/ua/latest.json']


def test_a_new_release_downloads_only_the_files_that_changed(bucket, tmp_path):
    dc.ourhike(cache=tmp_path, base=bucket.base)
    bucket.release = '2026-12-01-1'
    bucket.files = dict(bucket.files, **{'trails.geojson': b'{"new": true}'})
    s = dc.ourhike(cache=tmp_path, base=bucket.base)
    assert s.extra == {'release': '2026-12-01-1', 'downloaded': ['trails.geojson']}
    assert json.loads((tmp_path / 'ourhike' / 'saved.json').read_text())['release'] == '2026-12-01-1'


def test_offline_with_a_saved_copy_is_amber_and_still_usable(bucket, tmp_path):
    dc.ourhike(cache=tmp_path, base=bucket.base)
    s = dc.ourhike(cache=tmp_path, base=DOWN)
    assert (s.state, s.word, s.usable) == ('warn', 'Saved copy', True)
    assert "Couldn't reach data.ourhike.org (no connection). Using release 2026-11-04-2, saved " in s.detail
    assert s.extra['retry']


def test_offline_with_nothing_saved_is_red_and_not_usable(tmp_path):
    s = dc.ourhike(cache=tmp_path, base=DOWN)
    assert (s.state, s.word, s.usable) == ('bad', 'Not loaded', False)
    assert 'Steps 2 and 3 need it' in s.detail and s.extra['retry']


def test_a_file_that_fails_its_hash_changes_nothing_on_disk(bucket, tmp_path):
    dc.ourhike(cache=tmp_path, base=bucket.base)
    before = {f: (tmp_path / 'ourhike' / f).read_bytes() for f in dc.OURHIKE_FILES}
    bucket.release, bucket.files = '2026-12-01-1', _release('2026-12-01-1', n=2)
    bucket.broken = {'poi_shelter.geojson'}  # the fourth file arrives corrupted, after three good ones
    s = dc.ourhike(cache=tmp_path, base=bucket.base)
    assert (s.state, s.word) == ('warn', 'Saved copy')
    assert 'Download of release 2026-12-01-1 failed (ValueError)' in s.detail
    assert {f: (tmp_path / 'ourhike' / f).read_bytes() for f in dc.OURHIKE_FILES} == before
    assert not (tmp_path / 'ourhike' / '.part').exists()


def test_ensure_checks_once_per_process_until_try_again(bucket, tmp_path, monkeypatch):
    calls = []
    dc._done.clear()
    monkeypatch.setattr(dc, 'ourhike', lambda progress=None: calls.append(1) or dc.Status('x', 'ok', 'Up to date'))
    dc.ensure('ourhike')
    dc.ensure('ourhike')
    assert len(calls) == 1
    dc.forget('ourhike')
    dc.ensure('ourhike')
    assert len(calls) == 2
    dc._done.clear()


class FakeLayer:
    """Stands in for at_lands: an edit date, polygons and a per-mile table, with no network."""

    def __init__(self, edited=1776282384698):
        self.edited, self.down, self.broken, self.fetches, self.placings = edited, False, False, 0, 0

    def last_edited(self):
        if self.down:
            raise OSError('no route to host')
        return self.edited

    def fetch(self, route, progress):
        self.fetches += 1
        progress(0.5, 'finding parcels on the trail · 1 of 1')
        if self.broken:
            raise TimeoutError('timed out')
        return {'type': 'FeatureCollection', 'features': []}

    def fetch_states(self):
        return {'type': 'FeatureCollection', 'features': []}

    def per_mile(self, route, fc, states):
        self.placings += 1
        return [{'mile': 0.0, 'admin': 'UNITED STATES FOREST SERVICE - CHATTAHOOCHEE', 'state': 'GA'}]


@pytest.fixture
def trail(bucket, tmp_path, monkeypatch):
    """A saved OurHike copy for atlands() to read the route from; geo.Route is stubbed, the files are synthetic."""
    import geo
    monkeypatch.setattr(geo.Route, 'from_ourhike', classmethod(lambda cls, folder, bbox=None: object()))
    return dc.ourhike(cache=tmp_path, base=bucket.base).path


def test_atlands_waits_for_the_trail(tmp_path):
    s = dc.atlands(cache=tmp_path, ourhike_dir=None, layer=FakeLayer())
    assert (s.state, s.word) == ('wait', 'Waiting')


def test_atlands_first_start_downloads_and_names_the_edit_date(trail, tmp_path):
    layer = FakeLayer()
    s = dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert (s.state, s.word, layer.fetches) == ('ok', 'Up to date', 1)
    assert s.detail.startswith('edited Apr 15, 2026 · checked ')
    assert json.loads((tmp_path / 'atlands' / 'per_mile.json').read_text())[0]['admin'].startswith('UNITED STATES')


def test_atlands_downloads_again_only_when_the_edit_date_moves(trail, tmp_path):
    layer = FakeLayer()
    dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert layer.fetches == 1
    layer.edited += 86_400_000  # ATC edits the layer a day later
    s = dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert (layer.fetches, s.extra['edited']) == (2, layer.edited)


def test_atlands_offline_with_a_saved_copy_is_amber(trail, tmp_path):
    layer = FakeLayer()
    dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    layer.down = True
    s = dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert (s.state, s.word, s.usable) == ('warn', 'Saved copy', True)
    assert "Couldn't reach ATC's map server (OSError). Using the copy of Apr 15, 2026 data, saved " in s.detail


def test_atlands_offline_with_nothing_saved_is_red_and_says_flags_still_work(trail, tmp_path):
    layer = FakeLayer()
    layer.down = True
    s = dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert (s.state, s.word, s.usable) == ('bad', 'Not loaded', False)
    assert "'Rule not confirmed'" in s.detail and 'flags still work' in s.detail


class ShortAnswer(FakeLayer):
    """A layer whose download places a manager on only 1 tenth-mile in 50: what a short answer would leave."""

    def per_mile(self, route, fc, states):
        self.placings += 1
        return [{'mile': i / 10, 'admin': 'INVENTED MANAGER' if i % 50 == 0 else None, 'state': 'GA'} for i in range(500)]


def test_atlands_refuses_a_table_where_most_of_the_trail_found_no_manager(trail, tmp_path):
    s = dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=ShortAnswer())
    assert (s.state, s.word, s.usable) == ('bad', 'Not loaded', False)
    assert not (tmp_path / 'atlands' / 'per_mile.json').exists()


def test_atlands_keeps_the_saved_table_when_a_new_download_comes_back_short(trail, tmp_path):
    dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=FakeLayer())
    before = (tmp_path / 'atlands' / 'per_mile.json').read_bytes()
    short = ShortAnswer(edited=FakeLayer().edited + 1)
    s = dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=short)
    assert (s.state, s.word, s.usable) == ('warn', 'Saved copy', True)
    assert (tmp_path / 'atlands' / 'per_mile.json').read_bytes() == before


def test_atlands_a_failed_update_keeps_the_saved_copy(trail, tmp_path):
    layer = FakeLayer()
    dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    before = (tmp_path / 'atlands' / 'per_mile.json').read_bytes()
    layer.edited += 1
    layer.broken = True
    s = dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert (s.state, s.word) == ('warn', 'Saved copy') and 'failed (timed out)' in s.detail
    assert (tmp_path / 'atlands' / 'per_mile.json').read_bytes() == before


def _new_ourhike_release(folder, release='2026-12-01-1'):
    """What ourhike() leaves after a new release: saved.json names it (the files themselves are synthetic here)."""
    saved = json.loads((folder / 'saved.json').read_text())
    (folder / 'saved.json').write_text(json.dumps({**saved, 'release': release}))


def test_atlands_places_the_saved_parcels_again_on_a_new_ourhike_release_without_downloading(trail, tmp_path):
    layer = FakeLayer()
    dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert (layer.fetches, layer.placings) == (1, 1)
    _new_ourhike_release(trail)
    s = dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert (s.state, s.word, layer.fetches, layer.placings) == ('ok', 'Up to date', 1, 2)
    assert json.loads((tmp_path / 'atlands' / 'saved.json').read_text())['release'] == '2026-12-01-1'
    dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert (layer.fetches, layer.placings) == (1, 2)   # placed once per release, not every start


def test_atlands_downloads_again_on_a_new_release_when_the_parcels_were_not_kept(trail, tmp_path):
    layer = FakeLayer()
    dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    (tmp_path / 'atlands' / 'parcels.geojson').unlink()
    _new_ourhike_release(trail)
    dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert layer.fetches == 2


def test_atlands_downloads_again_when_the_saved_copy_has_no_state_outlines(trail, tmp_path):
    """Same edit date, same OurHike release, states.geojson gone: before, nothing fetched it again until ATC next
    edited the layer, and the map drew no state outlines meanwhile."""
    layer = FakeLayer()
    dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    (tmp_path / 'atlands' / 'states.geojson').unlink()
    s = dc.atlands(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert (s.word, layer.fetches) == ('Up to date', 2)
    assert (tmp_path / 'atlands' / 'states.geojson').exists()


def test_csi_downloads_again_on_a_new_ourhike_release(trail, tmp_path):
    layer = FakeCsi()
    s = dc.csi(cache=tmp_path, ourhike_dir=trail, layer=layer)
    dc.csi(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert (s.word, s.detail.split(' · ')[0], layer.fetches) == ('Up to date', '2 sites', 1)
    _new_ourhike_release(trail)
    dc.csi(cache=tmp_path, ourhike_dir=trail, layer=layer)
    assert layer.fetches == 2
    assert json.loads((tmp_path / 'csi' / 'saved.json').read_text())['release'] == '2026-12-01-1'


def test_downloads_run_in_the_background_and_report_progress_meanwhile(monkeypatch):
    """start() returns at once; current() shows Waiting or progress until a source's check finishes."""
    import threading
    gate = threading.Event()

    def slow(progress=None):
        progress(dc.Status('OurHike trail data', 'busy', 'Downloading', fraction=0.5))
        gate.wait(5)
        return dc.Status('OurHike trail data', 'ok', 'Up to date')
    monkeypatch.setattr(dc, 'ourhike', slow)
    dc._done.clear(); dc._live.clear()
    dc.start(['ourhike'])
    deadline = __import__('time').time() + 5
    while dc.current('ourhike').word != 'Downloading' and __import__('time').time() < deadline:
        __import__('time').sleep(0.01)
    assert dc.current('ourhike').word == 'Downloading' and not dc.finished(['ourhike'])
    gate.set()
    dc._thread.join(5)
    assert dc.current('ourhike').word == 'Up to date' and dc.finished(['ourhike'])
    dc._done.clear(); dc._live.clear()


class FakeCsi:
    """Stands in for csi: an edit date and two invented sites, with no network."""

    def __init__(self, edited=1787239681299):
        self.edited, self.fetches = edited, 0

    def last_edited(self):
        return self.edited

    def fetch(self, progress):
        self.fetches += 1
        progress(2)
        return [{'Location': 'Invented site A'}, {'Location': 'Invented site B'}]

    def place(self, route, rows):
        import pandas as pd
        return pd.DataFrame({'trail_mile': [1.0, 2.0], 'name': [r['Location'] for r in rows]})


def test_try_again_on_the_trail_also_rechecks_the_sources_left_waiting_for_it(bucket, tmp_path, monkeypatch):
    """OurHike unreachable at the first start leaves the land managers and the campsite index Waiting, with no Try
    again of their own; Try again on OurHike, once it answers, brings all three to Up to date."""
    import geo
    monkeypatch.setattr(geo.Route, 'from_ourhike', classmethod(lambda cls, folder, bbox=None: object()))
    real = {'ourhike': dc.ourhike, 'atlands': dc.atlands, 'csi': dc.csi}
    url = {'base': DOWN}
    monkeypatch.setattr(dc, 'ourhike', lambda progress=None: real['ourhike'](progress, cache=tmp_path, base=url['base']))
    monkeypatch.setattr(dc, 'atlands', lambda progress=None, ourhike_dir=None: real['atlands'](
        progress, cache=tmp_path, ourhike_dir=ourhike_dir, layer=FakeLayer()))
    monkeypatch.setattr(dc, 'csi', lambda progress=None, ourhike_dir=None: real['csi'](
        progress, cache=tmp_path, ourhike_dir=ourhike_dir, layer=FakeCsi()))
    keys = ['ourhike', 'atlands', 'csi']
    dc._done.clear(); dc._live.clear()
    try:
        for k in keys:
            dc.ensure(k)
        assert [dc.current(k).word for k in keys] == ['Not loaded', 'Waiting', 'Waiting']
        url['base'] = bucket.base
        dc.forget('ourhike')    # app.retry: forget, then start() runs ensure for whatever is missing
        for k in keys:
            dc.ensure(k)
        assert [dc.current(k).word for k in keys] == ['Up to date', 'Up to date', 'Up to date']
    finally:
        dc._done.clear(); dc._live.clear()


def test_start_checks_the_trail_first_whatever_order_the_caller_passes(monkeypatch, tmp_path):
    """start(['csi', 'atlands', 'ourhike']) used to check the two that need the trail before it, and leave them
    Waiting with no Try again."""
    monkeypatch.setattr(dc, 'ourhike', lambda progress=None: dc.Status('OurHike trail data', 'ok', 'Up to date',
                                                                        path=tmp_path))
    for key in ('atlands', 'csi'):
        monkeypatch.setattr(dc, key, lambda progress=None, ourhike_dir=None, key=key: dc.Status(
            dc.NAMES[key], 'ok' if ourhike_dir else 'wait', 'Up to date' if ourhike_dir else 'Waiting'))
    dc._done.clear(); dc._live.clear()
    try:
        dc.start(['csi', 'atlands', 'ourhike'])
        dc._thread.join(5)
        assert [dc.current(k).word for k in ('ourhike', 'atlands', 'csi')] == ['Up to date'] * 3
    finally:
        dc._done.clear(); dc._live.clear()


def test_try_again_on_the_trail_leaves_a_source_that_already_answered_alone(monkeypatch):
    calls = []
    monkeypatch.setattr(dc, 'ourhike', lambda progress=None: dc.Status('OurHike trail data', 'warn', 'Saved copy'))
    monkeypatch.setattr(dc, 'atlands', lambda progress=None, ourhike_dir=None: calls.append(1) or
                        dc.Status('ATC land managers', 'bad', 'Not loaded', extra={'retry': True}))
    dc._done.clear(); dc._live.clear()
    try:
        dc.ensure('ourhike'); dc.ensure('atlands')
        dc.forget('ourhike')
        dc.ensure('ourhike'); dc.ensure('atlands')
        assert len(calls) == 1   # a red row has its own Try again; only a Waiting row follows the trail's
    finally:
        dc._done.clear(); dc._live.clear()


def test_a_source_that_raises_is_a_red_row_with_try_again_and_the_next_source_still_runs(monkeypatch):
    def broken(progress=None):
        raise KeyError('transfer_bytes')
    monkeypatch.setattr(dc, 'ourhike', broken)
    monkeypatch.setattr(dc, 'regs', lambda progress=None: dc.Status('ATC camping rules', 'ok', 'Up to date'))
    dc._done.clear(); dc._live.clear()
    try:
        dc.start(['ourhike', 'regs'])
        dc._thread.join(5)
        s = dc.current('ourhike')
        assert (s.state, s.word, s.extra.get('retry')) == ('bad', 'Failed', True)
        assert s.detail == "KeyError: 'transfer_bytes'"
        assert dc.current('regs').word == 'Up to date' and dc.finished(['ourhike', 'regs'])
    finally:
        dc._done.clear(); dc._live.clear()


def _page(tmp_path, n=10):
    """An invented regulations page with n rows in one table, served as a file:// URL (urllib reads those too)."""
    import atc_rules
    rows = ''.join(f'<tr><td>Invented area {i}</td><td>Invented words {i}</td></tr>' for i in range(1, n + 1))
    f = tmp_path / 'page.html'
    f.write_text(f'<h3>Invented</h3><table><tr><th>Area</th><th>Camping</th></tr>{rows}</table>', encoding='utf-8')
    entries = [{'table': 'Invented', 'row': i, 'area': f'Invented area {i}',
                'camping_sha256': atc_rules.camping_hash(f'Invented words {i}'), 'rules': []} for i in range(1, n + 1)]
    return f.as_uri(), entries


def test_regs_reads_a_page_that_matches_every_row_as_up_to_date(tmp_path):
    url, entries = _page(tmp_path)
    s = dc.regs(cache=tmp_path / 'cache', url=url, ruleset=entries)
    assert (s.state, s.word) == ('ok', 'Up to date')


def test_regs_counts_a_ruleset_row_with_no_hash_as_changed_rather_than_crashing(tmp_path):
    url, entries = _page(tmp_path)
    del entries[3]['camping_sha256']
    s = dc.regs(cache=tmp_path / 'cache', url=url, ruleset=entries)
    assert (s.state, s.word, s.extra['changed']) == ('warn', 'Changed', 1)


def test_regs_counts_a_row_whose_area_atc_renamed_as_changed(tmp_path):
    url, entries = _page(tmp_path)
    entries[0]['area'] = 'An invented area the page no longer names'
    s = dc.regs(cache=tmp_path / 'cache', url=url, ruleset=entries)
    assert (s.state, s.word, s.extra['changed']) == ('warn', 'Changed', 1)
    assert s.detail.startswith('ATC changed 1 row since the rules were placed')


def test_regs_reads_a_ruleset_cut_off_mid_write_as_not_placed(tmp_path, monkeypatch):
    import json

    import atc_rules
    monkeypatch.setattr(atc_rules, 'load_ruleset', lambda: json.loads('{"rows": [{"table": "Invented"'))
    s = dc.regs(cache=tmp_path, url='http://127.0.0.1:9/never-read')
    assert (s.state, s.word) == ('bad', 'Not placed') and 'missing or unreadable' in s.detail


@pytest.mark.parametrize('text, reason', [('{"version": 1}', 'KeyError'), ('[]', 'TypeError')])
def test_regs_reads_a_ruleset_with_no_rows_list_as_not_placed(tmp_path, monkeypatch, text, reason):
    """Valid JSON without a top-level 'rows' list: before, KeyError or TypeError escaped regs() instead of the red
    'Not placed' row a file cut off mid-write gets."""
    import atc_rules
    f = tmp_path / 'invented_rules.json'
    f.write_text(text, encoding='utf-8')
    real = atc_rules.load_ruleset
    monkeypatch.setattr(atc_rules, 'load_ruleset', lambda: real(f))
    s = dc.regs(cache=tmp_path, url='http://127.0.0.1:9/never-read')
    assert (s.state, s.word) == ('bad', 'Not placed')
    assert f'missing or unreadable ({reason})' in s.detail
