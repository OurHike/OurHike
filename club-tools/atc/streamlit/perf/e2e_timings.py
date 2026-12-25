"""Time the screener end to end in a real browser: how long a reviewer waits after each click.

usage:  python perf/e2e_timings.py --upload <export.xlsx> [--runs 3] [--port 8590] [--out out/e2e_timings.md]

Starts the app itself with SCREENER_TIMING=1, so the server's own time for each rerun (app.py's [timing] line) is
read beside the browser's, waits until every download is up to date, then drives one review per run: upload, data
checks, classify, a filter, a tab, the next page, a search, the map, step 4 and the Camping rules page. Run 1 meets a
server whose caches are empty (what a reviewer gets the first time after starting the app); the later runs open a
fresh browser session against the same server, as a second export of the same day would.

An action's time runs from the click until the page has settled: the server has finished the rerun the click caused
(its [timing] line has arrived), Streamlit's running indicator is gone, and the action's own sign is on the page
(the map's canvas, the review table's rows, a step's header), all of them held for SETTLE_MS. The hold is not counted.

Needs Playwright for Python and a Chromium it can launch. It takes no screenshot and prints no comment: every screen
of this tool shows hikers' comments.
"""
import argparse
import os
import re
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent.parent
SETTLE_MS = 250  # the page must stay settled this long to count as settled; not part of the time reported
POLL_S = 0.025
TIMEOUT_S = 300


class Server:
    """The app on a port of its own, its stderr read line by line so each rerun's [timing] line can be counted."""

    def __init__(self, port, cache=None):
        env = dict(os.environ, SCREENER_TIMING='1')
        if cache:
            env['SCREENER_CACHE'] = cache
        self.proc = subprocess.Popen([sys.executable, '-m', 'streamlit', 'run', 'app.py', '--server.port', str(port),
                                      '--server.headless', 'true'], cwd=HERE, env=env, stderr=subprocess.PIPE,
                                     stdout=subprocess.DEVNULL, text=True, bufsize=1)
        self.timing, self.downloads, self.errors = [], [], []
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stderr:
            if line.startswith('[timing]'):
                self.timing.append(line.strip())
            elif line.startswith('[downloads]'):
                self.downloads.append(line.strip())
            elif 'Traceback' in line or 'Error' in line:
                self.errors.append(line.strip())

    def stop(self):
        self.proc.terminate()
        self.proc.wait(timeout=30)


def server_seconds(lines):
    """The summed 'total N s' of the [timing] lines one action caused."""
    return sum(float(m.group(1)) for line in lines if (m := re.search(r'total ([\d.]+) s', line)))


def settle(page, server, before, sign=None):
    """Seconds from now until settled (see the module docstring), or raise after TIMEOUT_S."""
    start, since = time.perf_counter(), None
    while time.perf_counter() - start < TIMEOUT_S:
        ok = (len(server.timing) > before
              and page.locator('[data-testid="stStatusWidget"]').count() == 0
              and (sign is None or sign()))
        now = time.perf_counter()
        if ok:
            since = since or now
            if now - since >= SETTLE_MS / 1000:
                return since - start
        else:
            since = None
        time.sleep(POLL_S)
    raise TimeoutError('the page did not settle')


def drive(page, server, upload, base):
    """One review, start to finish. Returns [(action, browser seconds, server seconds)]."""
    out = []

    def act(name, do, sign=None):
        before = len(server.timing)
        t0 = time.perf_counter()
        do()
        click = time.perf_counter() - t0
        took = click + settle(page, server, before, sign)
        out.append((name, took, server_seconds(server.timing[before:])))
        if page.locator('[data-testid="stException"]').count():
            raise RuntimeError(f'Streamlit raised an exception after "{name}"')

    page.goto(base)
    page.wait_for_function('() => { const s = document.querySelector(\'section[data-testid="stSidebar"]\'); '
                           'return s && (s.innerText.match(/Up to date/g) || []).length >= 4 }', timeout=TIMEOUT_S * 1000)
    table_rows = lambda: page.locator('.rt tbody tr').count() > 0  # noqa: E731
    act('Upload the export', lambda: page.locator('input[type="file"]').first.set_input_files(upload),
        lambda: page.get_by_text('Match your columns').count() > 0)
    act('Run data checks', lambda: page.get_by_role('button', name='Run data checks').click(),
        lambda: page.get_by_text('Check the data before we classify').count() > 0)
    act('Classify comments (step 3)', lambda: page.get_by_role('button', name='Classify comments').click(), table_rows)
    act('Filter: No dispersed camping', lambda: page.get_by_role('button', name=re.compile('No dispersed camping')).first.click(),
        table_rows)
    act('Clear filters', lambda: page.get_by_role('button', name='Clear filters').click(), table_rows)
    act('Tab: Not flagged', lambda: page.get_by_text(re.compile(r'Not flagged · ')).first.click(), table_rows)
    act('Next page', lambda: page.locator('.rt .pager button', has_text='Next').click(), table_rows)
    act('Search the comments', lambda: (page.get_by_label('Search comments').fill('tent'),
                                        page.get_by_label('Search comments').press('Enter')), table_rows)
    act('Tab: Flagged', lambda: page.get_by_text(re.compile(r'Flagged · ')).first.click(), table_rows)
    act('Map view', lambda: page.get_by_text('Map', exact=True).click(),
        lambda: page.locator('[data-testid="stDeckGlJsonChart"] canvas').count() > 0)
    act('Back to the table', lambda: page.get_by_text('Table', exact=True).click(), table_rows)
    act('Step 4', lambda: page.get_by_role('button', name=re.compile('Next: improve the classifier')).click(),
        lambda: page.get_by_text('Improve the classifier').count() > 0)
    act('Camping rules page', lambda: page.get_by_text('Camping rules').first.click(),
        lambda: page.locator('.rules tbody tr').count() > 0)
    act('Back to step 3', lambda: page.get_by_text('3 · Review flags').click(), table_rows)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--upload', required=True, help='the export to upload on step 1')
    ap.add_argument('--runs', type=int, default=3)
    ap.add_argument('--port', type=int, default=8590)
    ap.add_argument('--cache', help='SCREENER_CACHE for the app (default: its own cache/)')
    ap.add_argument('--out', default='out/e2e_timings.md')
    a = ap.parse_args()
    upload = str(Path(a.upload).resolve())
    server = Server(a.port, a.cache)
    runs = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for _ in range(a.runs):
                ctx = browser.new_context(viewport={'width': 1280, 'height': 1000})
                page = ctx.new_page()
                for _ in range(120):  # the server takes a few seconds to come up
                    try:
                        page.goto(f'http://localhost:{a.port}/')
                        break
                    except Exception:  # noqa: BLE001 - not listening yet
                        time.sleep(0.5)
                runs.append(drive(page, server, upload, f'http://localhost:{a.port}/'))
                ctx.close()
            browser.close()
    finally:
        server.stop()

    names = [r[0] for r in runs[0]]
    lines = ['| Action | Run 1, cold server: browser s | server s | Later runs, warm: browser s (median) | server s |',
             '|---|---|---|---|---|']
    for i, name in enumerate(names):
        cold = runs[0][i]
        warm = [r[i] for r in runs[1:]]
        wb = f'{statistics.median(w[1] for w in warm):.2f}' if warm else '–'
        ws = f'{statistics.median(w[2] for w in warm):.2f}' if warm else '–'
        lines.append(f'| {name} | {cold[1]:.2f} | {cold[2]:.2f} | {wb} | {ws} |')
    note = (f'\n{a.runs} runs against one server, {time.strftime("%Y-%m-%d")}. Browser time: click to settled '
            f'(module docstring of perf/e2e_timings.py). Server time: the [timing] totals of the reruns the click caused.')
    if server.errors:
        note += f'\n\nThe server logged {len(server.errors)} error lines; the first: {server.errors[0]}'
    report = '\n'.join(lines) + '\n' + note + '\n'
    os.makedirs(os.path.dirname(os.path.join(HERE, a.out)), exist_ok=True)
    (HERE / a.out).write_text(report, encoding='utf-8')
    print(report)


if __name__ == '__main__':
    main()
