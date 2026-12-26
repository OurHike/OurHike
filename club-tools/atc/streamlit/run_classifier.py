"""Classify an ATC export from the command line (the app does the same steps).

usage:  python run_classifier.py --export <export.xlsx> [--ourhike cache/ourhike] [--out out]
        --export takes a .zip of several exports too (atc_export.read_bundle): one run over all of them
writes  out/classified.csv (every row, hidden ones included), out/flagged.csv

--ourhike is OurHike's download as the app keeps it (data_cache.ourhike): its shelters and campsites are the official
sites, and the export's own Shelter/Campsite waypoints fit the mile scale to them (app_support.fit_mile_scale).
"""
import argparse
import os

import app_support
import atc_export
import classifier
import data_cache
import geo


def prepare(export_path):
    raw = atc_export.read_any(export_path)
    mapping = atc_export.guess_mapping(raw.columns)
    d = atc_export.apply_mapping(raw, mapping)
    d, checks = atc_export.data_checks(d)
    d, edition = atc_export.normalize_miles(d)
    return d, checks, edition, mapping


def run(export_path, ourhike_dir=None, stealth_tag_rule=True):
    ourhike_dir = ourhike_dir or str(data_cache.CACHE / 'ourhike')
    d, checks, edition, mapping = prepare(export_path)
    ref = app_support.Reference.build(d, ourhike_dir, geo.Route.from_ourhike(ourhike_dir))
    return classifier.classify(d, ref.sites_near(d), stealth_tag_rule=stealth_tag_rule), checks, edition, mapping


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--export', required=True)
    ap.add_argument('--ourhike', default=None, help='OurHike download folder (default: the app\'s cache/ourhike)')
    ap.add_argument('--out', default='out')
    a = ap.parse_args()
    c, checks, edition, mapping = run(a.export, a.ourhike)
    os.makedirs(a.out, exist_ok=True)
    c.to_csv(f'{a.out}/classified.csv', index=False)
    c[c.group.eq('Flagged')].to_csv(f'{a.out}/flagged.csv', index=False)
    print('mapping:', dict(mapping))
    print('edition:', edition)
    for ch in checks:
        print(f"  [{ch['level']}] {ch['name']}: {ch['detail']}")
    vis = c[c.hidden.eq(0)]
    print(f'\nrows after de-duplication {len(c):,}; not hidden {len(vis):,}')
    print(vis.classification.value_counts().to_string())
    print(vis.group.value_counts().to_string())
