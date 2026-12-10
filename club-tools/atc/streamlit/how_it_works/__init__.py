"""The "How it works" page: page.html (the explanation and its two diagrams), page.css, page.js (fills in the numbers
and the loaded export's counts). app.py's page_how mounts it as a components-v2 component.

What the page says is pinned to what the code does: its thresholds come from the code's constants (numbers()), its
outcome list follows classifier.classify_row (OUTCOMES; tests/test_how_it_works.py fails when a new outcome appears
or a threshold moves), and its counts are the loaded export's own (funnel()), never a comment.
"""
import app_support
import classifier
import csi

# classifier.classify_row's outcomes in the order it tests them, as the page names them
OUTCOMES = [('tagged Stealth Camping', 'Tagged Stealth Camping'), ('negative mention', 'Negative mention'),
            ('private/business (legal hiker camping)', 'Private or business'),
            ('refers to official/legal site by name', 'Refers to an official site'),
            ('tag only at official site', 'Tag only, at a shelter or campsite'),
            ('tag only - review', 'Tag only, anywhere else'),
            ('directs to official site', 'Directs to an official site'),
            ('within 0.1 mi of official site', 'At an official site'),
            ('generic campsite mention near official site', 'Generic mention'),
            ('parent is shelter/campsite', 'About its own site'),
            ('CANDIDATE unsanctioned site', 'Describes a spot of its own')]


def numbers():
    """The thresholds the page quotes, from the constants the code runs on."""
    num = lambda x: f'{x:g}'  # noqa: E731
    return {'cite': num(classifier.CITE_WINDOW_MI), 'near': num(app_support.NEAR_EXPORT_MI), 'win': num(csi.WINDOW_MI),
            'poor': num(csi.POOR_MAX), 'good': num(csi.GOOD_MIN)}


def funnel(c, name):
    """The page's dark band for a classified export: comments not already hidden, how many are about camping, how
    many are flagged or need a look, and how many end at each check. Counts only."""
    vis = c[c.hidden.eq(0)]
    by = vis.classification.value_counts()
    group = dict(zip(vis.classification, vis.group))
    return {'file': name, 'total': int(len(vis)), 'camping': int(vis.camping_related.sum()),
            'flagged': int(vis.group.eq('Flagged').sum()), 'look': int(vis.group.eq('Needs a look').sum()),
            'outcomes': [[label, group.get(k, 'Not flagged'), int(by.get(k, 0))] for k, label in OUTCOMES]}
