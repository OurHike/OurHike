"""Step 3's review table (review_table/) and the Camping rules page's table (rules_table/), run in a real browser.

Each test builds one page holding a table's own table.css and table.js, mounts the table as Streamlit's components v2
does (inside a shadow root, called with {data, parentElement, setTriggerValue}, and called again with the new data
after each rerun), runs a few lines of JavaScript against it and reads back what they return. Headless Chrome's
--dump-dom runs the page, so nothing beyond a Chrome on the PATH is needed. Without one these tests skip on a
workstation but fail under CI (which sets CI), so the CI job cannot pass without running them. Every row is invented.
"""
import html
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import classifier

HERE = Path(__file__).resolve().parent.parent
CHROME = next(filter(None, map(shutil.which, ('google-chrome', 'google-chrome-stable', 'chromium',
                                              'chromium-browser'))), None)
ROOT_CLASS = {'review_table': 'rt', 'rules_table': 'rules'}


def lit(value):
    """value as a JavaScript literal that cannot end the <script> it sits in."""
    return json.dumps(value).replace('</', '<\\/')


def run(tmp_path, folder, script, width=1280):
    """Mount <folder>/table.js and run `script`, the body of a JavaScript function that may call render(data) and
    returns what the test reads; returns that, read back from JSON. In the script, $ and $$ query the table's shadow
    root, focused() is the element focused inside it (or null), press(e, key) and hover(e) send e a key or the mouse,
    and events lists every [name, value] the table sent."""
    if CHROME is None:
        if os.environ.get('CI'):
            pytest.fail('no Chrome on the PATH: the table tests would skip and the job would pass without them')
        pytest.skip('needs a Chrome on the PATH')
    js = (HERE / folder / 'table.js').read_text(encoding='utf-8')
    assert js.count('export default function') == 1 and '</script' not in js
    css = (HERE / folder / 'table.css').read_text(encoding='utf-8')
    page = ('<!doctype html><html><head><meta charset="utf-8"></head><body><div id="host"></div><pre id="out"></pre>'
            '<script>const shadow = document.getElementById("host").attachShadow({mode: "open"});'
            f'shadow.innerHTML = "<style>" + {lit(css)} + "</style><div class=\\"{ROOT_CLASS[folder]}\\"></div>";'
            '</script><script>' + js.replace('export default function', 'window.mount = function') + '</script>'
            '<script>const events = [];'
            'const render = (data) => window.mount({data, parentElement: shadow,'
            ' setTriggerValue: (name, value) => events.push([name, value])});'
            'const $ = (s) => shadow.querySelector(s); const $$ = (s) => [...shadow.querySelectorAll(s)];'
            'const focused = () => shadow.activeElement;'
            'const press = (e, key) => e.dispatchEvent(new KeyboardEvent("keydown", {key, bubbles: true,'
            ' cancelable: true}));'
            # the tooltip by hover, not by focus: headless Chrome fires a focus event only once its window has focus,
            # and the page's own script can run before that (opened by focus, the tooltip tests failed so in at
            # least 6 of 11 runs here, 2026-12-10)
            'const hover = (e) => e.dispatchEvent(new MouseEvent("mouseenter"));'
            f'let out; try {{ out = (() => {{ {script} }})(); }} catch (e) {{ out = {{error: String(e.stack || e)}}; }}'
            'document.getElementById("out").textContent = JSON.stringify(out);</script></body></html>')
    path = tmp_path / 'page.html'
    path.write_text(page, encoding='utf-8')
    res = subprocess.run([CHROME, '--headless', '--no-sandbox', '--disable-gpu',
                          f'--user-data-dir={tmp_path / "chrome"}', f'--window-size={width},900', '--dump-dom',
                          path.as_uri()],
                         capture_output=True, text=True, encoding='utf-8', timeout=120)
    m = re.search(r'<pre id="out">(.*?)</pre>', res.stdout, re.S)
    assert m, res.stderr[-2000:]
    out = json.loads(html.unescape(m.group(1)))
    assert not (isinstance(out, dict) and 'error' in out), out['error']
    return out


def comment(i, **kw):
    """One review-table row as app.table_rows builds it, every value invented."""
    r = dict(id=f'c{i}', stealth=False, fixed=False, note='', text=f'Invented comment number {i}.', spans=[],
             date='Mar 3, 2026', mile=f'{100 + i:.1f}', wp=f'Invented waypoint {i}', sub='', csi=None, rule='',
             rule_kind='unknown', unit='', why='', conf='Low')
    r.update(kw)
    return r


def review(rows, **kw):
    """The review table's data for one page, as app.draw_table sends it."""
    d = dict(rows=rows, hl=True, page=1, pages=1, total=len(rows), first=1, sort={'key': 'mile', 'dir': 'asc'})
    d.update(kw)
    return d


SIX = [comment(i) for i in range(1, 7)]


# ------------------------------------------------------------------ review table: what it draws


def test_a_highlight_after_an_emoji_marks_the_matched_words_in_the_table_and_the_tooltip(tmp_path):
    # classifier.highlight_spans counts code points; each emoji here is two UTF-16 units in JavaScript, so the table
    # sliced the string two units short and marked 'a ca' for 'camp' before this was fixed
    text = '🌲🌲 then a camp spot past the 🪨 big rock'
    spans = classifier.highlight_spans(text, 'camp; big rock')
    assert [text[a:b] for a, b in spans] == ['camp', 'big rock']
    out = run(tmp_path, 'review_table', f'''
        render({lit(review([comment(1, text=text, spans=spans)]))});
        hover($('.quote'));  // shows the whole comment in the tooltip, marked the same way
        return {{table: $$('.quote mark').map((m) => m.textContent), tip: $$('.tip mark').map((m) => m.textContent),
                 words: $('.quote').textContent}};''')
    assert out == {'table': ['camp', 'big rock'], 'tip': ['camp', 'big rock'], 'words': text}
