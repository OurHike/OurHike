"""Walk the running screener through its four steps and its two reference pages (Camping rules, How it works),
photograph each, and check the look held.

    python .claude/skills/screener-look/shoot.py --upload EXPORT.xlsx      # app already running on :8501
    python .claude/skills/screener-look/shoot.py --url http://localhost:8518 --upload EXPORT.xlsx --out out/look_shots

Needs Playwright for Python and a Chromium it can drive (`pip install playwright` then
`python -m playwright install chromium`; or point PLAYWRIGHT_BROWSERS_PATH at an existing one).

What it does, and does not do:
- Clicks only navigation: it uploads --upload FILE, then clicks Run data checks, Classify comments, the Map view,
  Next, and the sidebar's Camping rules and How it works. It never ticks or unticks a comment, so it writes no
  labels.
- Writes full-page PNGs plus report.json into --out. Those PNGs show real comments (step 1's "First value" column
  holds the export's first comment) and, on the map, stealth-site locations: they stay on this machine, like out/
  and state/. Never attach them to anything public.
- Fails (exit 1) if Streamlit shows an exception, the console logs an error, the page asks any host other
  than localhost for anything, one of the look checks below does not hold, or a page is taller than the
  TALLEST px a shot holds (so its picture would be cut).
"""
import argparse
import json
import re
import pathlib
import sys
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

# Computed styles the wireframes fix. Each is (selector, CSS property, expected substring). A miss means a
# stylesheet rule stopped matching: usually a renamed container key or a Streamlit upgrade that moved a
# data-testid. A selector is looked for in the page and then inside every open shadow root (FIND below): the three
# HTML components (review_table/, rules_table/, how_it_works/) draw into shadow roots, which document.querySelector
# does not enter. The keys are what shot() is called with: a step's number (5 and 6 are the sidebar's Camping rules
# and How it works), and 'table' for step 3's table view alone (the map view has no .rt, so those lines would miss).
LOOK = {
    1: [('section[data-testid="stSidebar"]', 'background-color', 'rgb(31, 58, 46)'),
        ('section[data-testid="stSidebar"]', 'width', '300px'),
        ('[data-testid="stMainBlockContainer"]', 'padding-left', '48px'),
        ('[data-testid="stCaptionContainer"]', 'opacity', '1'),
        ('[data-testid="stFileUploaderDropzone"]', 'border-top-style', 'dashed'),
        ('.step-label', 'color', 'rgb(47, 93, 70)'),
        ('.step-label', 'font-size', '13px'),
        ('section[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked)', 'background-color',
         'rgb(47, 93, 70)'),
        ('.ddot', 'border-radius', '50%')],
    2: [('div.st-key-card_ready', 'background-color', 'rgb(255, 255, 255)'),
        ('.st-key-bar', 'background-color', 'rgb(31, 58, 46)')],
    3: [('div.st-key-card_flag', 'border-top', '4px solid rgb(154, 82, 18)'),
        ('div.st-key-card_look', 'border-top', '4px solid rgb(42, 81, 128)'),
        ('div.st-key-card_not', 'border-top', '4px solid rgb(140, 149, 143)'),
        ('div.st-key-card_mine', 'border-top', '4px solid rgb(47, 93, 70)'),
        ('.st-key-bar', 'border-radius', '14px'),
        ('.ref-row', 'display', 'flex'),
        ('.st-key-tab button[aria-checked="true"]', 'background-color', 'rgb(255, 255, 255)')],
    'table': [('.rt th', 'background-color', 'rgb(247, 247, 243)'), ('.rt .card', 'border-radius', '14px')],
    4: [('div[class*="st-key-how"]', 'background-color', 'rgb(234, 242, 236)')],
    5: [('.rules th', 'background-color', 'rgb(247, 247, 243)'), ('.rules .card', 'border-radius', '14px')],
    6: [('.hiw .card', 'border-radius', '14px')],
}
# document.querySelector that also searches open shadow roots, depth first; the first match wins
FIND = ('(s) => { const find = root => { const e = root.querySelector(s); if (e) return e; '
        'for (const h of root.querySelectorAll("*")) if (h.shadowRoot) { const f = find(h.shadowRoot); '
        'if (f) return f; } return null; }; return find(document); }')
# The tallest shot, in px. Chromium's texture limit is 16,384; step 3's table view on the sample export is
# 10,446 (measured 2026-12-10). A taller page is reported as cut rather than photographed short in silence.
TALLEST = 16_000
# Families that must have loaded from ./static/fonts. (document.fonts.check() is no test: it answers true for
# a family nobody declared.)
FONTS = ['Inter', 'Space Grotesk']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default='http://localhost:8501')
    ap.add_argument('--out', default='out/look_shots')
    ap.add_argument('--width', type=int, default=1280)
    ap.add_argument('--upload', required=True, help='the export to upload on step 1')
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    report = {'shots': [], 'external_hosts': [], 'console_errors': [], 'exceptions': {}, 'look_misses': [],
              'cut': []}

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={'width': a.width, 'height': 1000})
        page.on('request', lambda r: urlparse(r.url).hostname not in ('localhost', '127.0.0.1', None)
                and not r.url.startswith('data:') and report['external_hosts'].append(urlparse(r.url).hostname))
        page.on('console', lambda m: m.type == 'error' and report['console_errors'].append(m.text))
        page.on('pageerror', lambda e: report['console_errors'].append(f'pageerror {e}'))

        def settle():
            page.wait_for_timeout(800)
            page.wait_for_function('() => !document.querySelector(\'[data-testid="stStatusWidget"]\')',
                                   timeout=180_000)
            page.wait_for_timeout(1200)

        def shot(name, *steps):
            # Streamlit scrolls inside its own panel (data-testid stMain in 1.68), so full_page alone stops at
            # the window's edge. Scroll that panel to the top first (after Classify comments it was left 329px
            # down on 2026-12-10, and the shot started there), grow the window to the panel's content,
            # photograph, then put the window back.
            page.evaluate('() => { const m = document.querySelector(\'[data-testid="stMain"]\'); '
                          'if (m) m.scrollTop = 0 }')
            tall = page.evaluate('() => (document.querySelector(\'[data-testid="stMain"]\') '
                                 '|| document.documentElement).scrollHeight')
            if tall > TALLEST:
                report['cut'].append({'shot': name, 'page_px': tall, 'cut_at_px': TALLEST})
            page.set_viewport_size({'width': a.width, 'height': max(1000, min(tall, TALLEST))})
            page.wait_for_timeout(1500)
            path = out / f'{name}.png'
            page.screenshot(path=path, full_page=True)
            page.set_viewport_size({'width': a.width, 'height': 1000})
            report['shots'].append(str(path))
            report['exceptions'][name] = page.locator('[data-testid="stException"]').count()
            for sel, prop, want in [c for s in steps for c in LOOK.get(s, [])]:
                got = page.evaluate('([s, p]) => { const e = (' + FIND + ')(s); '
                                    'return e ? getComputedStyle(e).getPropertyValue(p) : null }', [sel, prop])
                if got is None or want not in got:
                    report['look_misses'].append({'shot': name, 'selector': sel, 'property': prop,
                                                  'want': want, 'got': got})

        page.goto(a.url, wait_until='networkidle')
        settle()
        page.locator('input[type="file"]').first.set_input_files(a.upload)
        settle()
        report['fonts'] = {f: page.evaluate('f => [...document.fonts].some(x => x.family.replace(/"/g, "") === f '
                                           '&& x.status === "loaded")', f) for f in FONTS}
        shot('step1', 1)
        page.get_by_role('button', name='Run data checks').click()
        settle()
        shot('step2', 2)
        page.get_by_role('button', name='Classify comments').click()
        settle()
        shot('step3_table', 3, 'table')
        page.get_by_text(re.compile(r'Map$')).first.click()  # a segmented control, not a button
        settle()
        shot('step3_map', 3)
        page.get_by_role('button', name='Next: improve the classifier').click()
        settle()
        shot('step4', 4)
        for name, step, label in [('rules', 5, 'Camping rules'), ('how_it_works', 6, 'How it works')]:
            page.locator('section[data-testid="stSidebar"] [data-testid="stRadioOption"]').filter(
                has_text=label).click()
            settle()
            shot(name, step)
        browser.close()

    report['external_hosts'] = sorted(set(report['external_hosts']))
    (out / 'report.json').write_text(json.dumps(report, indent=1))
    bad = (report['external_hosts'] or report['console_errors'] or any(report['exceptions'].values())
           or report['look_misses'] or report['cut'] or not all(report['fonts'].values()))
    print(json.dumps({k: v for k, v in report.items() if k != 'shots'}, indent=1))
    print(f'{len(report["shots"])} shots in {out}' + (' -- PROBLEMS ABOVE' if bad else ' -- look holds'))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
