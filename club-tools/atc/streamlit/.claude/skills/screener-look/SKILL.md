---
name: screener-look
description: Keep the Stealth Site Screener (this folder's Streamlit app) looking like its wireframes, and make any new screen, card, button or table look like it belongs. Use before changing app.py's layout, look.py, .streamlit/config.toml or static/, when adding a step, card, bar, tab or table, after a Streamlit upgrade, or when the owner says the app looks off. Covers the design tokens, how a stylesheet reaches a Streamlit element (keyed containers), what Streamlit 1.68 cannot be made to do, the owner's fixed choices, and the screenshot loop that proves the look held.
---

# Make the screener look like its wireframes, and prove it

The app is a local Streamlit tool. Its look was designed first as wireframes (one per step: Main, Checks,
Results, ResultsMap, Improve), which the maintainer holds. The app is built to match them, and the tokens and
choices below are what was taken from them. When you are unsure what something should look like, ask the
maintainer for the wireframe of that step, unless something under "Fixed choices" settles it.

## Fixed choices: do not undo these

- **Icons and wording are the owner's.** Emoji on steps and pages (🎒 🧭 🔦 🪓, then 📜 Camping rules and 📖 How
  it works: `look.STEP_ICON`), tabs, buttons and toasts, and the
  trail-crew voice ("Packed out. Leave No Trace!"), live in `look.py` and `app.py`. The owner, 2026-12-10:
  "Leave the icons and wordchoice though." A redesign changes colour, type, spacing and shape. It never changes
  an icon or a sentence.
- **Additions the wireframes lack stay:** step 3's filter box, the "Highlight the matched words" toggle, the
  "Next: improve the classifier" button and the success message after the hide-list download. Style them.
  Do not remove them.
- **Nothing leaves the machine.** No CDN, no Google Fonts, no remote stylesheet, no remote image, no basemap
  by default. Fonts are files in `static/fonts/` (Inter and Space Grotesk, OFL, from the npm Fontsource
  packages), served because `server.enableStaticServing = true`. Icons and map markers are emoji or `data:`
  URLs. `shoot.py` fails if the page asks any host but localhost for anything.
- **The output is stealth-site locations, and every screenshot of a loaded export holds real data.** Step 1's
  "First value" column prints the export's first comment, comment ID and waypoint, steps 3 and 4 show
  comments, and the map shows where people camp. They stay on this machine, like `out/` and `state/`. Never put
  them in a public repository, a public artifact or an issue.

## Where the look lives

| File | What it does | Restart needed after an edit? |
|---|---|---|
| `.streamlit/config.toml` `[theme]`, `[theme.sidebar]`, `[[theme.fontFaces]]` | page and sidebar colours, accent, borders, radius, fonts, metric size | yes, the theme is read at start |
| `look.py` `CSS` | what a theme cannot do: cards, stripes, the dark action bar, explainer cards, the dashed dropzone, sidebar rows | restart: whether a rerun re-imports an edited look.py was not checked, and a restart costs seconds |
| `look.py` constants | `GREEN` (also the map's shelter and campsite markers, `look.marker`), `STRIPE` (the step 2 and 3 cards only) and the icons | as above |
| `app.py` | which container gets which key. The key is how CSS finds an element | no, a rerun picks it up |
| `review_table/table.css`, `table.js` | step 3's table, drawn in its own shadow root | yes: `review_table()` reads the files once per server (`@st.cache_resource`), so a rerun keeps the old ones (reasoned from the decorator, not timed) |
| `rules_table/table.css`, `table.js` | the Camping rules page's strip and table, in its own shadow root | yes, the same way (`rules_table()`) |
| `how_it_works/page.html`, `page.css`, `page.js` | the How it works page, in its own shadow root | yes, the same way (`how_page()`) |
| `app_support.RULE_COLOR` | the camping-rule colours on the map, its legend and step 3's mile strip | restart, as for `look.py` |

`app.py` injects the stylesheet once, right after `st.set_page_config`, with `st.html(look.CSS)`.

## Design tokens (read from the wireframes' HTML)

| Token | Value | Used for |
|---|---|---|
| page | `#F4F3EE` | app background |
| ink / muted | `#1B2A22` / `#4A5751`, `#5A6660` | text / secondary text, table headers |
| forest | `#1F3A2E` | sidebar, action bar |
| accent | `#2F5D46` (hover `#1B3A2A`) | primary buttons, links, the "STEP n OF 4" label, active nav |
| sidebar text / muted / divider | `#E8EFE9` / `#A9BDB1` / `#36574A` | |
| mint | `#9FD3B2` | the sidebar's primary and link colour (`[theme.sidebar]`) |
| DATA block (sidebar) | dots: up to date `#7FCB9A`, amber `#E8B04B`, red `#EF7F72`, waiting `#5E7D6D`, working `#A9BDB1`; progress track `#2C4B3D` | `look.CSS` `.ddot`, `.dbar`, `.dsub` |
| camping rule | no dispersed camping `#B4471C`, allowed with conditions `#2F7D57`, not confirmed `#8C958F` | map, legend and mile strip (`app_support.RULE_COLOR`, as RGB), and the Camping rules page (`rules_table/table.js` `COLOR` and `table.css`): change one, change all three. Step 3's rule chips use the pills instead, with `#FBE6DC`/`#8E3412` for no camping (`review_table/table.css`) |
| card | white, border `#E2E1D9`, radius 14px | every card |
| step 3 stripes (4px top border) | flagged `#9A5212`, needs a look `#2A5180`, not flagged `#8C958F`, yours `#2F5D46` | metric cards |
| warning row | `#FFFBF4` | a step 2 check that warns |
| pale green | `#EAF2EC` (border `#C7DCCD`) | loaded-file banner, step 4 explainers |
| dropzone | 2px dashed `#B9C9BF` on `#F5F9F6` | file uploader |
| highlight | `#FCE3BF` | matched words and distance phrases in the review table (`review_table/table.css`) |
| pills | green `#E3F0E7`/`#1F5A3A`, amber `#FDF0DC`/`#8A4B0F`, blue `#E6EEF6`/`#2A5180` | badges |
| table header | `#F7F7F3`, 12px uppercase, letter-spacing .04em, `#5A6660` | |
| type | Inter for text; Space Grotesk 700 for headings and big numbers (32–36px) | |

Use a token. A new hex value needs a reason: the colour means something no token means yet.

## How a stylesheet reaches a Streamlit element

Streamlit's own class names (`st-emotion-cache-…`) change between releases, so never select on them. There are
two stable hooks:

1. **A keyed container.** `st.container(key='card_flag', border=True)` renders a `div.stVerticalBlock` with the
   extra class `st-key-card_flag`. That div is also the one that draws the border. Our key conventions are:
   - `card_*` is a white card. `card_flag`, `card_look`, `card_not` and `card_mine` add step 3's stripes.
     `card_ready` and `card_warn` colour step 2's numbers. `card_chkw_*` is a warning check row.
   - `how_*` is a pale-green explainer.
   - `bar` is the dark action bar at the foot of steps 2–4.
   - `loaded` is the pale-green "file loaded" banner.
   - `retry_<source>` is a sidebar DATA row's "Try again" button (`data_block()` in app.py).
   Give a new element a key that fits one of these, and it is styled already. The prefixes match loosely
   (`[class*="st-key-how"]`), which is why the How it works component is keyed `hiw_page` and not `how…`.
2. **A `data-testid`.** For example `stMetricValue`, `stFileUploaderDropzone`, `stSidebar`,
   `stBaseButton-primary` / `stBaseButton-secondary` and `stCaptionContainer`. These are more stable than
   classes. Check them after an upgrade, because `shoot.py`'s look checks will fail if one moved.

**Specificity trap (it bit once).** `div[class*="st-key-card"]` scores 0,1,1 (an attribute and a type), so it
beats a bare `.st-key-card_flag` (0,1,0), and both carry `!important` borders. The stripes did not show until
they were written `div.st-key-card_flag` (0,1,1, and later in the sheet, so it wins). When a rule "does nothing",
read the computed style in the browser before changing anything else.

**Streamlit 1.68 markup this stylesheet depends on** (read from the running page on 2026-12-10; recheck after
an upgrade, and `shoot.py` fails if one moved):
- `st.caption` sets `opacity:.6` on `stCaptionContainer`, which fades any colour you give a caption. `look.CSS`
  sets it back to 1, so caption colours render as written.
- A keyed widget, for example `st.segmented_control(key='tab')`, gets `st-key-tab` on its `stElementContainer`.
  Its options are `button[data-variant="segmented_control"]`, and the chosen one has `aria-checked="true"`. No
  data-testid separates them.
- A radio option is `label[data-testid="stRadioOption"]` > a hidden `input` + a `div` holding the dot (a plain
  div) and the label's `stMarkdownContainer`. The chosen one is `:has(input:checked)`.
- The page scrolls inside `[data-testid="stMain"]`. The content column is `stMainBlockContainer`, and its 80px
  side padding has no config key, so `look.CSS` sets 48px.

**Config does more than it looks like.** In `.streamlit/config.toml`:
- `client.toolbarMode = "viewer"` removes the Deploy button.
- `theme.paddingTop` sets the top gap, on top of Streamlit's own 3.75rem header row.
- `headingFontSizes` and `headingFontWeights` set the h1–h4 scale.
- The `green|orange|blue|gray` `BackgroundColor`/`TextColor` keys recolour every badge, `st.success`,
  `st.info` and metric delta at once.
- `st.set_page_config(initial_sidebar_state=300)` sets the sidebar's starting width (an int is a width). It was the
  wireframes' 240 until the owner found the 14px steps hard to read: the steps are 17px now, and 300 is the narrowest
  width at which all four sit on one line.

Reach for these before writing CSS.

**The review table is a component, not the grid.** Step 3's table is `review_table/` (html, `table.css`,
`table.js`), registered once by `review_table()` in app.py through `st.components.v2.component` and fed 50
rows a page (`PAGE_ROWS`). What it sends back: a `toggle` trigger `{id, value}` when a checkbox changes, a
`page` trigger with the page number, and a `sort` trigger `{key: 'mile' | 'date', dir: 'asc' | 'desc'}` from the
Mile and Date header buttons (Python sorts the whole tab; the table only ever holds one page). `draw_table` reruns
only when the value differs from what Python already holds, so a trigger cannot loop. Its styles live in its own
shadow DOM: `look.CSS` does not reach inside, and `table.css` does not leak out. The same holds for the two
reference pages: **Camping rules** is `rules_table/`, registered by `rules_table()` and sending a `pick` trigger
with a row's key, and **How it works** is `how_it_works/`, registered by `how_page()`.

`table.js` writes comment text with `textContent` only, never `innerHTML`. A FarOut comment is text a stranger
wrote. The highlight is `<mark>` elements built around the `(start, end)` spans from
`classifier.highlight_spans()`: every matched term plus the distance phrase (`offset_text`), matched loosely
(`ft.` and `ft`, curly quotes), checked on 2026-12-10 against the sample export (325 of 325 terms, 84 of 84
distance phrases found). That check ran in Python. The spans count code points, and `table.js` cuts the text by
code point too (`Array.from`), not by JavaScript's UTF-16 units: cut by units, every mark after an emoji outside
the Basic Multilingual Plane lands early (`tests/test_table_components.py` holds that case).

**Editing look.CSS by hand: count the rules before and after.** On 2026-12-10 a find-and-replace that ran "to
`</style>`" silently deleted the 26 original rules below it. `shoot.py` caught it as 16 look misses. A quick
count is `python -c "import re, look; print(re.sub(r'/\*.*?\*/', '', look.CSS, flags=re.S).count('{'))"`.

**Markdown keeps classes.** `st.markdown('<div class="ref-row">…</div>', unsafe_allow_html=True)` keeps the
class, and `look.CSS` styles it. The sidebar's reference-data rows work this way.

## What Streamlit 1.68 cannot do, and what we do instead

| Wireframe | Not reachable because | What the app does |
|---|---|---|
| the 4-step nav with numbered circles and ticks | it is an `st.radio`; the ticks would mean "done", which this app has no notion of (steps can be visited in any order) | the radio drawn as pills: dot hidden, the chosen step in accent green |

The highlighted words, hover tooltip, pills and amber "High" were on this list until the review table became a
component (the owner chose it by poll on 2026-12-10, from `table_mock_hover.png`).

## The loop: picture, change, picture, compare

1. **See the target.** The tokens and fixed choices in this file, and the wireframe for the step from the
   maintainer.
2. **Change** `config.toml`, `look.py` or a container key in `app.py`.
3. **Restart** the app (`streamlit run app.py`), then run
   `python .claude/skills/screener-look/shoot.py --url http://localhost:8501 --upload <export.xlsx> --out out/look_shots`.
   It walks steps 1→4, then the sidebar's Camping rules and How it works pages, and writes full-page PNGs. It
   exits 1 on any Streamlit exception, console error, request to a non-local host, missing font, a page too tall
   to photograph whole, or a computed style that no longer matches a token (`LOOK` at the top of the file; add a
   line when you add a styled element). A `LOOK` selector is also looked for inside the three components' shadow
   roots, so `.rt th` or `.rules .card` works as written. A deliberately wrong stripe colour was run through it
   on 2026-12-10 and it exited 1, so a pass means something.
4. **Compare** each `out/look_shots/stepN.png` with its `wf_*.png`, side by side and at the same width
   (1280px). Look first at what reads at a glance: colour blocks, type scale, card shapes and the bar. Then look
   at spacing. Check that the screenshot's file time is after your change. A stale picture has fooled this
   loop before. So has a cut-off one: Streamlit scrolls inside its `stMain` panel, so a plain full-page
   capture stops at the window's edge, and starts wherever the panel was left scrolled. `shoot.py` scrolls
   `stMain` to the top and grows the window to its height first, up to 16,000 px (step 3's table view on the
   sample export is 10,446, measured 2026-12-10), and fails on a taller page. Any other capture must do the same.
5. **Show the owner** the pair before calling a visual change done. A picture beats a description.

## What "beautiful" means here

- **One accent.** Forest and accent green carry the brand. Amber, blue and grey appear only as meaning: the
  step 3 categories and warnings. Never use them as decoration.
- **Numbers are the headline.** Big counts are Space Grotesk 700. Captions under them are muted and short.
- **Cards share one shape:** white, a 1px `#E2E1D9` border, 14px radius, the same inner padding. A card that is
  "almost" the others reads as a bug.
- **One dark bar per step,** near the foot, holding that step's primary action: only the step's status line and
  its Back/Next row sit below it (step 4's labels upload also does, for now: moving it above the bar is the
  owner's call). The primary button is white on forest there and accent everywhere else.
- **Even rhythm.** Gaps between blocks come from Streamlit's own gap. Do not stack `st.write('')` spacers. If a
  gap is wrong, fix it in CSS on the keyed container.
- **Nothing truncated at 1280px.** That means tab labels, column headers and pills. If a label cannot fit,
  widen its column or shorten the layout. Never cut the label.
