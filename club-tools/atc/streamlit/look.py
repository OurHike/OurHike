"""The icons and the trail-crew voice app.py draws, in one place.

Nothing here is fetched. The map markers are SVG written out as data: URLs, and the emoji come from
the viewer's own font, so none of this asks a server for anything (the map's privacy rule, app.py's
NO_BASEMAP, still holds).
"""
import base64
import html

STEP_ICON = {1: '🎒', 2: '🧭', 3: '🔦', 4: '🪓', 5: '📜', 6: '📖'}
TAB_ICON = {'Flagged': '🔥', 'Needs a look': '👀', 'Not flagged': '🌲', 'Already hidden': '🙈'}
VIEW_ICON = {'Table': '📋', 'Map': '🗺️'}
RULE_ICON = {'No dispersed camping': '🚫', 'Allowed with conditions': '🟠', 'Rule not confirmed': '❔',
             'No trail mile': '·'}
WAYPOINT_ICON = {
    'Stream': '💧', 'Spring': '💧', 'Water': '💧', 'Temp Water': '💧', 'Road': '🛣️', 'Town': '🏘️',
    'Shelter': '🛖', 'Campsite': '⛺', 'View': '🏞️', 'Landmark': '📍', 'Junction': '🪧', 'Peak': '⛰️',
    'Temporary': '🚧', 'Welcome Center': 'ℹ️', 'Parking': '🅿️', 'Church': '⛪', 'Shuttle': '🚐',
    'Transportation': '🚌',
}
TAGLINE = 'Pack it in, pack it out: sweeping FarOut for stealth sites so ATC can hide them.'

GREEN = '#2F5D46'  # the wireframes' accent green, as in .streamlit/config.toml


def _badge(inner):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
           f'<circle cx="32" cy="32" r="28" fill="{GREEN}" stroke="#ffffff" stroke-width="5"/>{inner}</svg>')
    return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode()).decode()


# a tent: white canvas, green door
CAMPSITE = _badge('<path d="M32 15 L50 45 H14 Z" fill="#ffffff"/><path d="M32 27 L39.5 45 H24.5 Z" fill="%s"/>' % GREEN)
# a lean-to: roof, back wall, open front
SHELTER = _badge('<path d="M13 31 L32 16 L51 31 V46 H44 V33 H20 V46 H13 Z" fill="#ffffff"/>'
                 '<rect x="20" y="40" width="24" height="3" fill="#ffffff"/>')
MARKER = {'shelter': SHELTER, 'campsite': CAMPSITE}


def marker(kind):
    """pydeck IconLayer icon for an official site kind (anything unknown gets the tent)."""
    return {'url': MARKER.get(str(kind).lower(), CAMPSITE), 'width': 64, 'height': 64, 'anchorY': 32}


def img(url, px=16):
    return f'<img src="{url}" width="{px}" height="{px}" style="vertical-align:middle;margin-right:6px"/>'


def waypoint(wtype, name):
    return f'{WAYPOINT_ICON.get(wtype, "📍")} {name}'


def rule(label):
    return f'{RULE_ICON.get(label, "❔")} {label}' if label else ''


# every character Markdown, inline HTML, KaTeX ($) or Streamlit's :directive[] syntax can act on
_MD_LITERAL = {c: f'&#{ord(c)};' for c in '\\`*_{}[]()#+-.!|~$:<>&"\'='}


def md_literal(s):
    """Text for st.markdown, st.caption or st.info that is shown exactly as written, whoever wrote it.

    Each character above becomes a numeric character reference, which CommonMark renders as that character and
    reads as no syntax (spec 0.31, "Entity and numeric character references"): a hiker's comment cannot become an
    image the reviewer's browser fetches from another host, a link, a heading or math. It also covers what
    html.escape does, so it is safe inside an unsafe_allow_html span."""
    return ''.join(_MD_LITERAL.get(c, c) for c in str(s))


# ------------------------------------------------------------------ the wireframes' look

# The colours of the wireframes (which the maintainer holds; see .claude/skills/screener-look/SKILL.md). The theme in
# .streamlit/config.toml sets the page, sidebar, accent and fonts; this stylesheet does only what a theme cannot:
# cards, the stripes on step 3's counts, and the dark action bar. It hooks onto containers by their key
# (Streamlit gives a keyed container the class "st-key-<key>"), so a card is any container keyed card_*,
# an explainer card how_*, and the action bar bar.
INK, MUTED, LINE = '#1B2A22', '#4A5751', '#E2E1D9'
FOREST, PALE = '#1F3A2E', '#EAF2EC'
STRIPE = {'flag': '#9A5212', 'look': '#2A5180', 'not': '#8C958F', 'mine': GREEN}

CSS = f"""<style>
/* Streamlit 1.68 fades every caption to opacity .6, which would fade the colours below as well */
[data-testid="stCaptionContainer"] {{opacity:1}}
[data-testid="stMain"] [data-testid="stCaptionContainer"] {{color:#5A6660}}
/* the wireframes' 48px gutters (Streamlit's wide layout uses 80px); with the 300px sidebar, 884px of content at 1280 */
[data-testid="stMainBlockContainer"] {{padding-left:48px !important; padding-right:48px !important}}
[data-testid="stMarkdownContainer"] p.step-label {{font-size:13px; font-weight:600; color:{GREEN}; letter-spacing:.04em;
  margin:0 0 4px 0}}
.step-label .file-pill {{font-size:11px; font-weight:600; letter-spacing:0; padding:2px 8px; border-radius:99px;
  background:#E7E6DF; color:{MUTED}; margin-left:10px; vertical-align:1px}}
[data-testid="stMetricLabel"] p {{font-size:13px; color:#5A6660}}
/* tight label > value > sub-line inside cards, as the wireframes draw them */
div[class*="st-key-card_"]:has([data-testid="stMetric"]) {{gap:4px}}
/* a row of count cards stays one height when one card's sub-line wraps */
[data-testid="stColumn"]:has(> [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > div[class*="st-key-card_"]) > [data-testid="stVerticalBlock"],
[data-testid="stLayoutWrapper"]:has(> div[class*="st-key-card_"]), div[class*="st-key-card_"]:has([data-testid="stMetric"]) {{height:100%}}
div[class*="st-key-card_chk"] [data-testid="stColumn"] > [data-testid="stVerticalBlock"] {{gap:2px}}
div[class*="st-key-how"] {{gap:6px}}
div[class*="st-key-how"] strong {{font-family:'Space Grotesk', Inter, sans-serif; font-size:15px}}
/* the 44px touch target for the app's own buttons, not Streamlit's chrome: the sidebar's collapse button
   (stBaseButton-headerNoPadding) and a chart's toolbar (stBaseButton-elementToolbar) keep their own size */
button[data-testid^="stBaseButton"]:not([data-testid^="stBaseButton-header"]):not([data-testid="stBaseButton-elementToolbar"]) {{min-height:44px}}
button[data-testid^="stBaseButton"] p {{font-weight:600}}
/* the sidebar's step list: the radio drawn as the wireframes' nav pills (1.68 markup: stRadioGroup > div >
   label[stRadioOption] > hidden input + div > [the dot, the label's markdown]) */
/* 17px and #E3EBE6 rather than the wireframes' 14px #C9D6CE: the owner found the steps hard to read (2026-12-10) */
section[data-testid="stSidebar"] [data-testid="stRadioGroup"] {{gap:6px}}
section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div {{width:100%}}
section[data-testid="stSidebar"] [data-testid="stRadioOption"] {{width:100%; box-sizing:border-box; padding:12px 14px;
  border-radius:10px; color:#E3EBE6; margin:0}}
section[data-testid="stSidebar"] [data-testid="stRadioOption"] p {{color:inherit; font-size:17px; line-height:1.35}}
section[data-testid="stSidebar"] [data-testid="stRadioOption"]:hover {{background:#27493A}}
section[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) {{background:{GREEN}; color:#FFFFFF}}
section[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) p {{font-weight:600}}
section[data-testid="stSidebar"] [data-testid="stRadioOption"] > div > div:not([data-testid]) {{display:none}}
/* the fifth item, Camping rules, is a reference page rather than a step: set apart under a rule line */
section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(5) {{margin-top:8px; padding-top:12px;
  border-top:1px solid #3B5A4B}}
section[data-testid="stSidebar"] code {{color:#E8EFE9}}
.ref-label {{font-size:11px; font-weight:600; letter-spacing:.08em; color:#A9BDB1; margin:0 0 10px 0}}
/* step 3's tabs and view switch as the wireframes' tray: a grey track, the chosen item white */
.st-key-tab [data-testid="stButtonGroup"] > div, .st-key-view [data-testid="stButtonGroup"] > div {{background:#E7E6DF;
  padding:4px; border-radius:11px; gap:4px}}
.st-key-tab button[data-variant="segmented_control"],
.st-key-view button[data-variant="segmented_control"] {{border:none; background:transparent; color:{MUTED};
  min-height:40px; border-radius:8px}}
.st-key-tab button[data-variant="segmented_control"][aria-checked="true"],
.st-key-view button[data-variant="segmented_control"][aria-checked="true"] {{background:#FFFFFF; color:{INK};
  box-shadow:0 1px 2px rgba(0,0,0,.08)}}
.st-key-tab button[aria-checked="true"] p, .st-key-view button[aria-checked="true"] p {{font-weight:600}}
/* cards, stripes, the dark action bar, the sidebar rows */
[data-testid="stMetricValue"] {{font-family:'Space Grotesk', Inter, sans-serif}}
div[class*="st-key-card"] {{background:#FFFFFF; border:1px solid {LINE} !important; border-radius:14px !important}}
{''.join(f'div.st-key-card_{k} {{border-top:4px solid {c} !important}}' for k, c in STRIPE.items())}
.st-key-card_mine [data-testid="stMetricValue"], .st-key-card_ready [data-testid="stMetricValue"] {{color:{GREEN}}}
.st-key-card_warn [data-testid="stMetricValue"] {{color:{STRIPE['flag']}}}
div[class*="st-key-card_chkw"] {{background:#FFFBF4}}
.st-key-loaded {{background:{PALE}; border:1px solid #C7DCCD !important; border-radius:12px !important}}
div[class*="st-key-how"] {{background:{PALE}; border-radius:14px; padding:16px 18px}}
div[class*="st-key-how"] [data-testid="stCaptionContainer"] p {{color:#3D4A43}}
[data-testid="stFileUploaderDropzone"] {{border:2px dashed #B9C9BF; background:#F5F9F6; border-radius:12px}}
.st-key-bar {{background:{FOREST}; border-radius:14px; padding:18px 22px}}
.st-key-bar p, .st-key-bar h4, .st-key-bar li, .st-key-bar strong {{color:#FFFFFF}}
.st-key-bar [data-testid="stCaptionContainer"] p, .st-key-bar code {{color:#C9D6CE}}
.st-key-bar code {{background:#2F5D46}}
.st-key-bar button[data-testid="stBaseButton-secondary"] {{background:transparent; color:#FFFFFF;
  border:1px solid #6F8A7B}}
.st-key-bar button[data-testid="stBaseButton-secondary"]:hover {{border-color:#FFFFFF; color:#FFFFFF}}
.st-key-bar button[data-testid="stBaseButton-secondary"]:disabled {{color:#8FA699; border-color:#4C6A5C}}
.st-key-bar button[data-testid="stBaseButton-primary"] {{background:#FFFFFF; color:{FOREST}; border:none}}
.st-key-bar button[data-testid="stBaseButton-primary"]:hover {{background:#E8EFE9; color:{FOREST}}}
.st-key-bar button p {{color:inherit; font-weight:700}}
section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {{color:#A9BDB1}}
.ref-row {{display:flex; justify-content:space-between; gap:10px; font-size:13px; margin:0 0 .55rem 0}}
.ref-row b {{text-align:right; color:#FFFFFF}}
/* the DATA block's download rows: a dot, a status word, then a progress bar and/or a detail line under the name */
.ref-row b.nowrap {{white-space:nowrap}}
.ddot {{display:inline-block; width:8px; height:8px; border-radius:50%; margin-right:7px; vertical-align:1px}}
.ddot.ok {{background:#7FCB9A}} .ddot.warn {{background:#E8B04B}} .ddot.bad {{background:#EF7F72}}
.ddot.wait {{background:#5E7D6D}} .ddot.busy {{background:#A9BDB1; box-shadow:0 0 0 3px rgba(169,189,177,.25)}}
.dsub {{font-size:11.5px; line-height:1.4; color:#A9BDB1; margin:-.3rem 0 .7rem 15px}}
.dbar {{height:5px; background:#2C4B3D; border-radius:3px; margin:-.2rem 0 .45rem 15px; overflow:hidden}}
.dbar div {{height:100%; background:#7FCB9A}}
section[data-testid="stSidebar"] div[class*="st-key-retry_"] {{margin:-.35rem 0 .6rem 15px}}
section[data-testid="stSidebar"] div[class*="st-key-retry_"] button {{background:transparent; color:#FFFFFF;
  border:1px solid #6F8A7B; min-height:0; padding:3px 10px}}
section[data-testid="stSidebar"] div[class*="st-key-retry_"] button:hover {{border-color:#FFFFFF; color:#FFFFFF}}
section[data-testid="stSidebar"] div[class*="st-key-retry_"] button p {{font-size:12px; color:inherit}}
</style>"""


def data_row(s):
    """One download's row in the sidebar's DATA block (s is a data_cache.Status). The word beside the dot
    says the state in text too, so the colour is never the only signal."""
    bar = f'<div class="dbar"><div style="width:{100 * s.fraction:.0f}%"></div></div>' if s.fraction is not None else ''
    sub = f'<div class="dsub">{html.escape(s.detail)}</div>' if s.detail else ''
    return (f'<div class="ref-row"><span><i class="ddot {s.state}"></i>{html.escape(s.name)}</span>'
            f'<b class="nowrap">{html.escape(s.word)}</b></div>{bar}{sub}')


def step_label(n, name=None):
    """The green "STEP n OF 4" line over each step's heading, with the file's name as a pill beside it."""
    pill = f'<span class="file-pill">{html.escape(name)}</span>' if name else ''
    return f'<p class="step-label">STEP {n} OF 4{pill}</p>'
