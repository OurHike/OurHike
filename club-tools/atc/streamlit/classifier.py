"""Stealth (unsanctioned) campsite classifier, adapted to ATC's FarOut comment export.

The text rules (CAMP, NEG, REF, STRONG, GEAR, REFNEAR, PAID_*, the offset parser) are
stealth_classifier.py's (Dec 2026 rebuild of the Oct 2026 rules) with words added, each marked CHANGED
where it is made: CAMP also reads 'cowboy camp'; STRONG also reads cowboy, tent site(s), tentsite(s),
unmarked and unofficial; GEAR also reads find/finds; and a dot inside a word is dropped before any rule
reads the text (DEOBFUSCATE). Accuracy figures quoted for the rebuild (v2026.12) are the rebuild's own,
so they say nothing about these additions.
What else changed, because the export has no lat/lon, no waypoint names and no FarOut waypoint types:

  1. Waypoint type comes from the Waypoint ID ('<ST> Shelter <nn>' -> Shelter). Business = the types
     in atc_export.BUSINESS_TYPES (Town, Church, Shuttle, Transportation, Welcome Center). The old
     'no FarOut mile and more than 400 m off the centerline' test has no distance to test, so a
     row without a mile is no longer business on that ground; it just skips the distance rule.
  2. Distances are FarOut 2026 miles (atc_export.normalize_miles) against the official-site list:
     ATC's shelters and campsites, as OurHike publishes them, placed on the FarOut 2026 scale.
     The REF/SHIFT centerline anchors are gone.
  3. No name- or waypoint-keyed special cases: the October script's were keyed to particular
     comments, and the maintainer dropped them (2026-12-10). Every waypoint is read by the rules.
  4. Category 'Stealth Camping' is new in the export and is a rule of its own: a comment its
     author tagged Stealth Camping is flagged whatever the text says. It is checked before the
     negative-language rule, because a comment can say camping is not permitted and still tell
     hikers where to do it.
  5. No 'FarOut tenting waypoint' rows: the export has no such type.

classify(frame, sites) -> frame with classification, group, why, confidence, matched terms.
"""
import re

import numpy as np
import pandas as pd

import atc_export

RULESET = 'v2026.12-atc1'

# ------------------------------------------------------------------ name matching (unchanged logic)
def norm_name(n):
    n = n.lower().replace('mtn', 'mountain').replace('mt.', 'mount').replace('’', "'")
    n = re.sub(r"\b(shelters?|campsites?|group|tent ?sites?|tenting area|camping area|area|lean-?tos?|\d)\b", " ", n)
    return " ".join(re.findall(r"[a-z']+", n))


GENERIC = {'mountain', 'mount', 'brook', 'pond', 'hill', 'road', 'rd', 'river', 'gap', 'notch', 'lake', 'hollow', 'swamp', 'spring', 'springs',
           'falls', 'ridge', 'upper', 'lower', 'north', 'south', 'east', 'west', 'memorial', 'creek', 'stream', 'the', 'of', 'a', 'cabin',
           'caretaker', 's', 'big', 'little', 'glen'}


def core_name(n):
    return ' '.join(t for t in norm_name(n).split() if t not in GENERIC)


def name_variants(n):
    v = {norm_name(n), core_name(n)}
    v |= {x.replace("'", '') for x in v} | {x.replace(' ', '') for x in v if ' ' in x}
    v |= {x + 's' for x in v if not x.endswith('s')} | {x[:-1] for x in v if x.endswith('s')}
    v |= {x.replace('ten ', '10 ') for x in v if 'ten ' in x}
    return {x for x in v if len(x) >= 4}


KIND = r"(?:campsites?|camp ?sites?|camp|campground|shelters?|lean-?tos?|tent ?sites?|tenting area|site)"
FILL = r"(?:\s+(?:mountain|mtn|mt\.?|brook|pond|hill|falls|ridge|springs?|river|hollow|swamp|road|rd|group|south|north|1|2))*"
EXTRA = ['shb', 'shs', 'scaghticoke', 'ten mile', '10 mile', 'sages', "sage's", 'race brook', 'racebrook', 'congdon', 'seth warner',
         'beartown state forest', 'beartown', 'fahnestock', 'canopus lake', 'canopus beach', 'thru ?hiker', 'thru-hiker', 'designated',
         'official', r'a\.t\.?', 'hiker']

# ------------------------------------------------------------------ text rules (the rebuild's, additions marked CHANGED)
# CHANGED: CAMP adds 'cowboy ?camp\w*'.
CAMP = re.compile(r"\b(tent|tents|tenting|tentsites?|tent ?sites?|tent ?spots?|tent ?pads?|flat (spot|spots|area|space)|"
                  r"camp ?spots?|campsites?|camp sites?|camping (spot|area)|stealth|(could|can|did|we|i) camp(ed)?|camp(ed)? (here|nearby|off|beside|near|along|by the)|hammock(ing)?|place to camp|spot to camp|"
                  r"room for \d|space for \d|fits? \d|bivy|cowboy ?camp\w*|level (spot|spots))\b")
NEG = re.compile(r"((aren'?t|are not|not|isn'?t) (supposed|allowed|permitted) to (camp|tent)|camping is prohibited|(horrible|terrible|awful) campsites?|campsites? (are|is) (horrible|terrible|awful)|no (good |flat |level )?(camping|tent|flat|place to camp|spots?|campsites?)|camping (is )?(prohibited|not allowed|illegal|banned)|"
                 r"do not camp|don'?t camp|no camping|nowhere to (camp|tent)|not (a )?(good|great) (place|spot) (to|for) (camp|tent)|"
                 r"too (rocky|steep|sloped|uneven) (to|for) (camp|tent)|wouldn'?t (tent|camp)|is there (anywhere|any place)|any (good )?(camp|tent)\w* (spots? )?(near|around)\??)")
REF = re.compile(r"\b(this|the|next|previous|last|that|official|designated|past|before|after|from|beyond|behind|below|above) (campsite|camp site|campground|shelter|tenting area|camping area|tent sites?)\b")
# CHANGED: STRONG adds cowboy, tent ?sites?, tentsites?, unmarked and unofficial; GEAR adds find|finds.
STRONG = re.compile(r"\b(tents?|tenting|tented|flat|level|spots?|room for|space for|fits?|stealth|camped|camp here|hammock\w*|bivy|cowboy|place to camp|dispersed|tent ?sites?|tentsites?|unmarked|unofficial)\b")
GEAR = re.compile(r"\b(find|finds|found|lost|left|forgot|carried|dropped) (a |my |his |her |their |the )?tent\b(?! ?(spots?|sites?|pads?|space|area))|\btent (stakes?|stacks?|poles?|bags?|footprint)\b")
REFNEAR = re.compile(r"\b(in|into|to|toward|at|bridge to|spring in|way to|crossing into) (the )?(actual )?campsites?\b|campsite'?s (spring|water|privy)")
PAID_SENT = re.compile(r"\$\s?\d|\bfee\b|\bpay\b|paid|rangers?|campground|community center|\bcenter\b|church|deli|hostel|drive.?in|theat(er|re)|reservation|tent pads? next to|behind the (store|deli|church|post office)")
PAID_ANY = re.compile(r"\bdeli\b|\bhostel\b|\bchurch\b|campground|\$\s?\d|\bfee\b|\bstore\b|\bmotel\b|\binn\b|fields farm|farm (offers|allows|permits)")

DEOBFUSCATE = re.compile(r"(?<=[A-Za-z])\.(?=[a-z]{1,4}\b(?!\.))")  # c.amp, ten.ts; not 'Mt. Algo' (space) or 'a.m.'
UNIT = r"(?:mi(?:les?)?|m\b|yds?|yards?|ft|feet)"
DIRW = r"(sobo|nobo|north(?:bound)?|south(?:bound)?|ahead|past|beyond|before|back|after)"
OFF1 = re.compile(r"(\d*\.?\d+)\s*" + UNIT + r"?\s*(?:to the |further |farther |more )?" + DIRW)
OFF2 = re.compile(DIRW + r"\s*(?:about |~|approx\.? )?(\d*\.?\d+)\s*" + UNIT)
JUST = re.compile(r"just (north|south|past|before|after|ahead|beyond) (of|the)?")
SIGN = {'sobo': -1, 'south': -1, 'southbound': -1, 'before': -1, 'back': -1, 'nobo': 1, 'north': 1, 'northbound': 1, 'ahead': 1, 'past': 1, 'beyond': 1, 'after': 1}
MI = 1609.344

TAGS = ('Camping', 'Stealth Camping')


def to_miles(v, u):
    u = u or 'mi'
    if u.startswith('y'):
        return v / 1760
    if u in ('ft', 'feet'):
        return v / 5280
    if u == 'm':
        return v / MI if v > 3 else v  # "0.6m" usually means miles
    return v


def parse_offset(sent):
    m = OFF1.search(sent)
    if m:
        unit = re.search(UNIT, m.group(0)); d = m.group(2)
        return to_miles(float(m.group(1)), unit.group(0) if unit else None) * SIGN[d.split('bound')[0] if d.endswith('bound') else d], m.group(0)
    m = OFF2.search(sent)
    if m:
        unit = re.search(UNIT, m.group(0))
        return to_miles(float(m.group(2)), unit.group(0)) * SIGN[m.group(1).replace('bound', '')], m.group(0)
    m = JUST.search(sent)
    if m:
        return 0.05 * SIGN[m.group(1)], m.group(0)
    return None, ''


class Rules:
    """Everything that depends on the official-site list, built once per run."""

    def __init__(self, sites):
        s = sites.dropna(subset=['mile'])
        self.off_m = s.mile.values.astype(float)
        self.off_n = s.name.values
        self.OFF_PHRASES = [(m, ph) for m, ph in ((m, norm_name(n)) for m, n in zip(self.off_m, self.off_n)) if len(ph) >= 3]
        self.OFF_CORE = [(m, c) for m, c in ((m, core_name(n)) for m, n in zip(self.off_m, self.off_n)) if len(c) >= 4]
        # Compiled once here, not per sentence: re caches only 512 patterns (re._MAXCACHE), and OurHike's 512 sites
        # make 1,010. Measured on the sample export (2026-12-10, best of 3): classify with every OurHike site took
        # 3.50 s built per call and 1.12 s compiled here, with identical output.
        self.PHRASE_RE = [(m, re.compile(r"\b" + re.escape(ph) + r"\b")) for m, ph in self.OFF_PHRASES]
        self.CORE_RE = [(m, re.compile(r"\b" + re.escape(c) + r"(?:'s)?" + FILL + r"\s+" + KIND + r"\b")) for m, c in self.OFF_CORE]
        all_names = sorted({x for n in self.off_n for x in name_variants(n)}, key=len, reverse=True)
        self.NAMEREF = re.compile(r"\b(?:" + '|'.join([re.escape(x) for x in all_names] + EXTRA) + r")(?:'s)?" + FILL + r"\s+" + KIND
                                  + r"(?:\s*(?:and|/|&|or)\s*" + KIND + r")?\b")

    def names_official(self, sent, mile):
        if mile is None or np.isnan(mile):
            # CHANGED: the rebuild compared abs(m - mile) <= 8 alone; for a comment with no mile that is
            # abs(m - NaN) <= 8, which is never true, so such a comment matched no site. Here any named site counts.
            mile_ok = lambda m: True  # noqa: E731 - no mile: any named site counts
        else:
            # @unvalidated: 8 mi is the rebuild's, with no recorded origin. Settle it against hand labels: how far
            # from a named site do the comments that name it actually sit.
            mile_ok = lambda m: abs(m - mile) <= 8  # noqa: E731
        s2 = sent.replace('mtn', 'mountain')
        if any(mile_ok(m) and p.search(s2) for m, p in self.PHRASE_RE):
            return True
        return any(mile_ok(m) and p.search(sent) for m, p in self.CORE_RE)

    def nearest_official(self, m):
        if m is None or np.isnan(m) or not len(self.off_m):
            return np.nan, ''
        i = int(np.argmin(np.abs(self.off_m - m)))
        return abs(self.off_m[i] - m), self.off_n[i]


def text_features(t, rules, mile):
    """The per-comment text half of the October loop. It returns a dict, and reads a de-obfuscated copy of the text
    (CHANGED below); the rest is the loop as it was."""
    t = (t or '').replace('’', "'").replace('‘', "'")
    # CHANGED: a dot inside a word is removed first, so 'c.amp' and 'ten.ts' read as camp and tents.
    # ATC's hidden rows include one written that way, plainly to get past a filter.
    t = DEOBFUSCATE.sub('', t)
    sents = [x for x in re.split(r'(?<=[.!?\n])\s+|\n+', t.lower()) if x.strip()]
    sents = [GEAR.sub(' ', x) for x in sents]
    raw_hits = [x for x in sents if CAMP.search(x)]
    # one subn pass, not a search and then a sub: a sentence names a site exactly when subn replaced something
    named = [rules.NAMEREF.subn(' namedsite ', x.replace('mtn', 'mountain')) for x in sents]
    named_any = any(n for _, n in named)
    sents = [REF.sub(' ', x) for x, _ in named]
    left = [x for x in sents if CAMP.search(x) and not NEG.search(x)]
    named_ref = bool(raw_hits) and (not any(CAMP.search(x) for x in sents) or (named_any and not any(STRONG.search(x) for x in left)))
    hits = [x for x in sents if CAMP.search(x)]
    pos_hits = [x for x in hits if not NEG.search(x)]
    neg = bool(hits) and not pos_hits
    points_official = any(rules.names_official(x, mile) for x in pos_hits)
    off_mi, off_txt = None, ''
    for x in pos_hits:
        o, ot = parse_offset(x)
        # @unvalidated: an offset over 2 mi is ignored, the rebuild's cap with no recorded origin. Settle it against
        # hand labels.
        if o is not None and abs(o) <= 2:
            off_mi, off_txt = o, ot
            break
    paid = any(PAID_SENT.search(x) for x in pos_hits)
    paid = paid or (off_mi is None and bool(PAID_ANY.search(t.lower())))
    terms = sorted({m.group(0) for x in raw_hits for m in CAMP.finditer(x)})
    return dict(raw_hit=bool(raw_hits), offset_mi=off_mi, offset_text=off_txt, negative=neg, text_hit=bool(pos_hits),
                points_to_official=points_official, named_ref=named_ref, strong=any(STRONG.search(x) for x in left), paid=paid,
                matched_terms='; '.join(terms))


FLAGGED = ('CANDIDATE unsanctioned site', 'tagged Stealth Camping')


# A trail mile quoted in a comment ('the tentsite at mile NNNN.N'): three or four digits and one decimal, so 100.0 and
# up, anywhere on the trail. It read only 1200.0-1699.9, the sample export's states, until the screener took exports
# from the whole trail. Reasoned: a figure under 100 ('0.3 mi', '2.5 liters') is left out because only in the trail's
# first 100 miles could CITE_WINDOW_MI fail to reject it, and there it would be taken for a mile; the cost is that a
# real cite in those miles is not placed. @unvalidated: how often another three- or four-digit decimal (an elevation,
# a road number) lands inside the window and is read as a mile has not been counted outside the sample export's
# stretch; settle it by reading the cites a whole-trail export places.
MILE_CITE = r'(?<![\d.])(\d{3,4}\.\d)(?!\d)'
CITE_WINDOW_MI = 3.0


def classify_row(r, rules):
    if isinstance(r.category, str) and r.category == 'Stealth Camping':
        return 'tagged Stealth Camping'
    if r.negative:
        return 'negative mention'
    # CHANGED: a comment at a business waypoint is still read as trail when it gives a distance and a
    # direction, reads as a tent spot and names no payment.
    if (r.business and not (pd.notna(r.offset_mi) and r.offset_mi != 0 and r.paid is False and r.strong)) or r.paid is True:
        return 'private/business (legal hiker camping)'
    if r.named_ref is True:
        return 'refers to official/legal site by name'
    if not r.text_hit:
        # CHANGED: a Camping-tagged comment with no camping words at a shelter or campsite waypoint is a
        # review of that site (105 of the first 143 'tag only' rows, read 2026-12-10), not a lead.
        return 'tag only at official site' if r.official_wp else 'tag only - review'
    if r.points_to_official:
        return 'directs to official site'
    # @unvalidated: 0.1 mi is the rebuild's, with no recorded origin, and it decides what is not flagged. Settle it by
    # the error in placing an official site on the export's miles (each of app_support.fit_mile_scale's anchors
    # predicted from the others): the gate should sit just above that error.
    if r.dist_to_official_mi <= 0.1:
        return 'within 0.1 mi of official site'
    # @unvalidated: 0.5 mi is the rebuild's, with no recorded origin. Settle it by sweeping it against step 4's labels.
    if r.dist_to_official_mi <= 0.5 and r.strong is False and pd.isna(r.offset_mi) and REFNEAR.search(str(r.text).lower()):
        return 'generic campsite mention near official site'
    if r.official_wp and not (pd.notna(r.offset_mi) and r.offset_mi != 0 and r.strong):
        # CHANGED: a comment at a shelter/campsite waypoint that gives a distance away from it and reads
        # as a tent spot is about somewhere else; its estimated position already failed the 0.1 mi test above.
        return 'parent is shelter/campsite'
    return 'CANDIDATE unsanctioned site'



def classify(d, sites, stealth_tag_rule=True):
    """d: the frame atc_export makes (deduplicated, miles normalized). Returns a copy with the
    rule outputs. Every row is classified, hidden ones too; the app decides what to show."""
    rules = Rules(sites)
    out = d.copy()
    feats = [text_features(t, rules, m) if (_camp_related(t, c)) else None for t, c, m in zip(out.text, out.category, out.mile)]
    keep = np.array([f is not None for f in feats])
    blank = dict(raw_hit=False, offset_mi=None, offset_text='', negative=False, text_hit=False, points_to_official=False,
                 named_ref=False, strong=False, paid=False, matched_terms='')
    F = pd.DataFrame([f or blank for f in feats], index=out.index)
    out = pd.concat([out, F], axis=1)
    # the October loop's inclusion test: a camping word after gear phrases are removed, or a tag
    out['camping_related'] = keep & (out.raw_hit | out.category.isin(TAGS).fillna(False))
    out['business'] = out.wtype.isin(atc_export.BUSINESS_TYPES)
    out['official_wp'] = out.wtype.isin(atc_export.SITE_TYPES)
    # CHANGED: a comment that cites a trail mile instead of a distance ('the tentsite at mile NNNN.N') is
    # placed there. The cited figure is read on the comment's own edition, so it moves to
    # the 2026 scale by the same shift as the comment's waypoint. Only figures within CITE_WINDOW_MI of the
    # waypoint count, so a mile quoted for a town or a resupply plan is ignored. @unvalidated: 3 mi is picked.
    # Every figure in the text is tried and the first inside the window is used, so a town's mile quoted ahead of the
    # tentsite's does not hide it. Worked by row position, so a frame whose index repeats still lines up.
    cites = out.text.astype(str).reset_index(drop=True).str.extractall(MILE_CITE)[0].astype(float).droplevel(1)
    gap = (cites - out.mile_raw.to_numpy(float, na_value=np.nan)[cites.index.to_numpy(int)]).abs()
    first = cites[gap.le(CITE_WINDOW_MI) & gap.gt(0.05)].groupby(level=0).first()
    cited = pd.Series(first.reindex(range(len(out))).to_numpy(float), index=out.index)
    use = out.camping_related & pd.to_numeric(out.offset_mi, errors='coerce').isna() & cited.notna()
    out.loc[use, 'offset_mi'] = (cited - out.mile_raw)[use].round(2)
    # a list, not 'mile ' + a Series: when no comment cites a mile the Series is empty and float64, and adding a
    # string to it raises; an empty list assigns nothing
    out.loc[use, 'offset_text'] = [f'mile {v:.1f}' for v in cited[use]]
    out['est_mile'] = out.mile + pd.to_numeric(out.offset_mi, errors='coerce').fillna(0)
    nd = [rules.nearest_official(m) for m in out.est_mile]
    out['dist_to_official_mi'] = [round(x[0], 2) if not np.isnan(x[0]) else np.nan for x in nd]
    out['nearest_official'] = [x[1] for x in nd]
    # only the camping-related rows are walked (801 of the sample export's 9,139, counted 2026-12-10); the rest are
    # 'not camping-related'
    rel = out.camping_related.to_numpy(bool)
    cls = np.full(len(out), 'not camping-related', dtype=object)
    cls[rel] = [_classify(r, rules, stealth_tag_rule) for r in out[rel].itertuples(index=False)]
    out['classification'] = list(cls)
    out['group'] = np.select([out.classification.isin(FLAGGED), out.classification.eq('tag only - review')],
                             ['Flagged', 'Needs a look'], 'Not flagged')
    off = pd.to_numeric(out.offset_mi, errors='coerce')
    out['confidence'] = np.select([out.classification.eq('tagged Stealth Camping'), off.notna() & off.ne(0)],
                                  ['High', 'High'], 'Medium')
    out.loc[out.group.ne('Flagged'), 'confidence'] = ''
    # _why returns the classification itself for every class but WHY_OWN, so only those rows are walked
    out['why'] = out.classification
    own = out.classification.isin(WHY_OWN).to_numpy(bool)
    out.loc[own, 'why'] = [_why(r) for r in out[own].itertuples(index=False)]
    return out


def _classify(r, rules, stealth_tag_rule):
    c = classify_row(r, rules)
    if c == 'tagged Stealth Camping' and not stealth_tag_rule:  # for the with/without comparison
        c = classify_row(r._replace(category='Camping'), rules)
    return c


def _camp_related(text, category):
    t = DEOBFUSCATE.sub('', text or '').lower()
    return bool(CAMP.search(t)) or (isinstance(category, str) and category in TAGS)


WHY_OWN = ('tagged Stealth Camping', 'CANDIDATE unsanctioned site', 'tag only - review')  # the classes _why words


def _why(r):
    if r.classification == 'tagged Stealth Camping':
        return 'Tagged "Stealth Camping"' + (f'; "{r.offset_text}"' if r.offset_text else '')
    if r.classification == 'CANDIDATE unsanctioned site':
        if r.offset_text:
            return f'Spot + distance ("{r.offset_text}")'
        return 'Spot at waypoint' if r.strong else 'Camping words at waypoint'
    if r.classification == 'tag only - review':
        return 'Tagged Camping, no clear spot'
    return r.classification


def _loose(phrase):
    """A pattern for a phrase the rules matched, as it can appear in the comment as written. The rules read a
    cleaned copy (lower case, straight apostrophes, a dot inside a word dropped so 'c.amp' reads as 'camp'),
    so letters may carry that dot, apostrophes may be curly and spaces may be any run of white space."""
    out = []
    for ch in phrase:
        if ch.isalpha():
            out.append(re.escape(ch) + r'\.?')
        elif ch.isspace():
            out.append(r'\s+')
        elif ch == "'":
            out.append("['\u2018\u2019]")
        else:
            out.append(re.escape(ch))
    return re.compile(r'(?<!\w)' + ''.join(out).removesuffix(r'\.?') + r'(?!\w)', re.I)


def highlight_spans(text, matched_terms='', offset_text=''):
    """Every place in the comment the rules matched, as (start, end) character ranges, sorted and merged:
    each camping word (matched_terms) and the distance phrase that placed the spot (offset_text, e.g.
    "0.2 mi north" or "just south of"). A cited trail mile is stored as "mile NNNN.N"; the comment holds
    only the figure, so the figure is what is found."""
    t = str(text or '')
    phrases = [x.strip() for x in str(matched_terms or '').split(';') if x.strip()]
    off = '' if offset_text is None or offset_text != offset_text else str(offset_text).strip()  # NaN -> ''
    if off:
        phrases.append(off[5:] if off.startswith('mile ') else off)
    spans = sorted(m.span() for ph in phrases for m in _loose(ph).finditer(t))
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged
