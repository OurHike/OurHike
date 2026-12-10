"""Classify an ATC export from the command line (the app does the same steps).

usage:  python run_classifier.py --export inputs/AT07NJNYCT.xlsx [--out out]
writes  out/classified.csv (every row, hidden ones included), out/flagged.csv
"""
import argparse, os


import atc_export
import classifier


def run(export_path, reference='reference', stealth_tag_rule=True):
    raw = atc_export.read_any(export_path)
    mapping = atc_export.guess_mapping(raw.columns)
    d = atc_export.apply_mapping(raw, mapping)
    d, checks = atc_export.data_checks(d)
    d, edition = atc_export.normalize_miles(d)
    sites = classifier.load_sites(reference)
    return classifier.classify(d, sites, stealth_tag_rule=stealth_tag_rule), checks, edition, mapping


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--export', required=True)
    ap.add_argument('--reference', default='reference')
    ap.add_argument('--out', default='out')
    a = ap.parse_args()
    c, checks, edition, mapping = run(a.export, a.reference)
    os.makedirs(a.out, exist_ok=True)
    c.to_csv(f'{a.out}/classified.csv', index=False)
    c[c.group.eq('Flagged')].to_csv(f'{a.out}/flagged.csv', index=False)
    print('mapping:', {k: v for k, v in mapping.items()})
    print('edition:', edition)
    for ch in checks:
        print(f"  [{ch['level']}] {ch['name']}: {ch['detail']}")
    vis = c[c.hidden.eq(0)]
    print(f'\nrows after de-duplication {len(c):,}; not hidden {len(vis):,}')
    print(vis.classification.value_counts().to_string())
    print(vis.group.value_counts().to_string())
