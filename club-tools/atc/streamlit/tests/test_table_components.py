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


def test_each_stealth_box_names_the_comment_it_is_for(tmp_path):
    rows = [comment(1), comment(2, mile=''), comment(3)]
    out = run(tmp_path, 'review_table', f'''
        render({lit(review(rows))});
        return $$('input').map((b) => b.getAttribute('aria-label'));''')
    assert out == ['Stealth site, mile 101.0, Invented waypoint 1', 'Stealth site, no trail mile, Invented waypoint 2',
                   'Stealth site, mile 103.0, Invented waypoint 3']


def test_a_comment_opens_and_closes_from_the_keyboard_as_a_click_does(tmp_path):
    out = run(tmp_path, 'review_table', f'''
        render({lit(review(SIX))});
        const q = $$('.quote')[2];
        const seen = () => [q.getAttribute('role'), q.getAttribute('aria-expanded'), q.classList.contains('open')];
        q.focus();
        const states = [seen()];
        press(q, 'Enter'); states.push(seen());
        press(q, ' '); states.push(seen());
        q.click(); states.push(seen());
        return states;''')
    assert out == [['button', 'false', False], ['button', 'true', True], ['button', 'false', False],
                   ['button', 'true', True]]


def test_only_the_mile_column_says_it_is_sorted_and_the_date_button_says_its_own_order(tmp_path):
    # aria-sort on a header says that column's cells are in order; the date's button sits in the Comment header,
    # whose cells are not ordered by their text
    out = run(tmp_path, 'review_table', f'''
        const seen = () => ({{sorted: $$('th[aria-sort]').map((t) => [t.textContent, t.getAttribute('aria-sort')]),
                              date: $$('button.sort')[1].getAttribute('aria-label')}});
        render({lit(review(SIX, sort={'key': 'date', 'dir': 'desc'}))});
        const byDate = seen();
        render({lit(review(SIX, sort={'key': 'date', 'dir': 'asc'}))});
        const byDateUp = seen();
        render({lit(review(SIX, sort={'key': 'mile', 'dir': 'asc'}))});
        return [byDate, byDateUp, seen()];''')
    assert out == [{'sorted': [], 'date': 'Date, sorted newest first'},
                   {'sorted': [], 'date': 'Date, sorted oldest first'},
                   {'sorted': [['Mile ▲', 'ascending']], 'date': 'Sort by date'}]


def test_a_long_unbroken_link_stays_inside_its_cell_and_inside_the_tooltip(tmp_path):
    # 260 characters with no space: the longest such run in the sample export, where 17 comments hold a run over 40
    # characters (measured 2026-12-10)
    token = 'https://example.invalid/' + 'x' * 236
    assert len(token) == 260
    text = f'Directions at {token} then walk on.'
    out = run(tmp_path, 'review_table', f'''
        render({lit(review([comment(1, text=text)]))});
        const q = $('.quote'), tip = $('.tip');
        hover(q);  // shows the tooltip
        const shut = [q.scrollWidth, q.clientWidth], shown = [tip.hidden, tip.scrollWidth, tip.clientWidth];
        q.click();  // opens the comment in place
        return {{shut, shown, open: [q.scrollWidth, q.clientWidth]}};''')
    for name in ('shut', 'open'):
        scroll, client = out[name]
        assert scroll <= client, (name, out)
    hidden, scroll, client = out['shown']
    assert not hidden and scroll <= client, out


# ------------------------------------------------------------------ review table: focus across a rerun


def test_ticking_a_box_from_the_keyboard_keeps_focus_on_that_box_after_the_rerun(tmp_path):
    after = [dict(r, stealth=r['id'] == 'c4') for r in SIX]
    out = run(tmp_path, 'review_table', f'''
        render({lit(review(SIX))});
        const box = $$('input')[3];
        box.focus();
        box.click();  // ticks it, as Space does
        render({lit(review(after))});  // the rerun's redraw
        return {{events, at: $$('input').indexOf(focused()), ticked: $$('input')[3].checked}};''')
    assert out == {'events': [['toggle', {'id': 'c4', 'value': True}]], 'at': 3, 'ticked': True}


def test_paging_from_the_keyboard_keeps_focus_on_the_pager_and_lands_on_previous_at_the_last_page(tmp_path):
    out = run(tmp_path, 'review_table', f'''
        render({lit(review(SIX, page=1, pages=3))});
        $$('.pager button')[1].focus();
        focused().click();
        render({lit(review(SIX, page=2, pages=3))});
        const second = focused() && focused().textContent;
        $$('.pager button')[1].click();
        render({lit(review(SIX, page=3, pages=3))});  // Next is disabled here
        return {{events, second, last: focused() && focused().textContent}};''')
    assert out == {'events': [['page', 2], ['page', 3]], 'second': 'Next →', 'last': '← Previous'}


def test_sorting_from_the_keyboard_keeps_focus_on_the_sort_button(tmp_path):
    out = run(tmp_path, 'review_table', f'''
        render({lit(review(SIX))});
        $$('button.sort')[1].focus();
        focused().click();
        render({lit(review(SIX, sort={'key': 'date', 'dir': 'desc'}))});
        return {{events, onDate: focused() === $$('button.sort')[1]}};''')
    assert out == {'events': [['sort', {'key': 'date', 'dir': 'desc'}]], 'onDate': True}


def test_a_redraw_takes_focus_only_when_the_table_had_it(tmp_path):
    # the rest of the page (Streamlit's own widgets) keeps its focus when the table is drawn again
    out = run(tmp_path, 'review_table', f'''
        const outside = document.createElement('button');
        document.body.appendChild(outside);
        render({lit(review(SIX))});
        outside.focus();
        render({lit(review(SIX, page=1, pages=2))});
        return {{inTable: focused() !== null, outside: document.activeElement === outside}};''')
    assert out == {'inTable': False, 'outside': True}


# ------------------------------------------------------------------ the Camping rules page's table


def rule_row(i, **kw):
    """One Camping rules row as app.rules_page_rows builds it, every value invented."""
    r = dict(key=f'k{i}', miles=f'{10 * i:.1f} – {10 * i + 5:.1f}', miles_sub='', sections=[[10 * i, 10 * i + 5]],
             state='XX', area=f'Invented area {i}', where='Invented place', rule='unknown', changed=False,
             words='Invented words.', picked=False)
    r.update(kw)
    return r


def test_picking_a_rule_row_from_the_keyboard_keeps_focus_on_that_row_after_the_rerun(tmp_path):
    rows = [rule_row(i) for i in range(1, 5)]
    after = [dict(r, picked=r['key'] == 'k2') for r in rows]
    out = run(tmp_path, 'rules_table', f'''
        render({{rows: {lit(rows)}, empty: ''}});
        const tr = $$('tbody tr')[1];
        tr.focus();
        press(tr, 'Enter');
        render({{rows: {lit(after)}, empty: ''}});
        return {{events, at: $$('tbody tr').indexOf(focused())}};''')
    assert out == {'events': [['pick', 'k2']], 'at': 1}
