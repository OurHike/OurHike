"""look.py's pieces that need no Streamlit: md_literal, and the stylesheet's selectors. Every string here is invented."""
import html
import re

import look

ACTIVE = set('\\`*_{}[]()#+-.!|~$:<>&"\'=')
WRITTEN = ['![p](http://127.0.0.1:8659/x.png) see it', 'between $5 and $10 a night', '**loud** and _quiet_',
           ':red[warning] :material/home:', '<img src=x onerror=alert(1)>', '# not a heading', '> not a quote',
           '1. not a list', 'a | b | c', 'it\'s "quoted" & more', 'C:\\path\\to', 'plain words stay plain']


def test_md_literal_leaves_no_character_markdown_can_act_on():
    for s in WRITTEN:
        out = re.sub(r'&#\d+;', '', look.md_literal(s))  # what is left once the references are taken out
        assert not ACTIVE & set(out), s


def test_md_literal_reads_back_as_exactly_what_was_written():
    for s in WRITTEN:
        assert html.unescape(look.md_literal(s)) == s


def test_md_literal_leaves_letters_digits_spaces_and_emoji_alone():
    assert look.md_literal('Mile 12 at the 🛖 shelter') == 'Mile 12 at the 🛖 shelter'


def css_rules():
    """look.CSS as (selector list, declarations) pairs, comments and the <style> tag left out."""
    css = re.sub(r'/\*.*?\*/', '', look.CSS, flags=re.S).replace('<style>', '').replace('</style>', '')
    return [(m.group(1).strip(), m.group(2)) for m in re.finditer(r'([^{}]+)\{([^{}]*)\}', css)]


def test_the_44px_buttons_leave_streamlit_s_header_and_toolbar_buttons_alone():
    """quality-presentation-11: the touch-target rule matched every stBaseButton, Streamlit's own chrome too."""
    sel = [s for s, body in css_rules() if s.startswith('button[data-testid^="stBaseButton"]') and 'min-height:44px' in body]
    assert sel == ['button[data-testid^="stBaseButton"]:not([data-testid^="stBaseButton-header"])'
                   ':not([data-testid="stBaseButton-elementToolbar"])']


def test_no_bar_rule_names_a_heading_the_bars_never_hold():
    """quality-presentation-11: every action bar writes #### (h4); the h3 in the bar's colour rule never matched."""
    assert '.st-key-bar h3' not in look.CSS
    assert '.st-key-bar h4' in look.CSS
