"""Write an invented comment export in the shape of ATC's FarOut export, for timing and trying the app without one.

usage:  python perf/make_synthetic_export.py [--rows 9500] [--from-mile 1300] [--to-mile 1520] [--id-prefix synthetic]
                                             [--out out/synthetic_export.xlsx]

Nothing in it comes from FarOut or from any hiker: the comments are filled in from the templates below, the comment
IDs are counters, and the waypoints are named the way the export names them ('<ST> <Type> <nn>') but numbered here.
The Shelter and Campsite waypoints sit at OurHike's own shelters and campsites (the app's cache/ourhike download,
which must exist: start the app once first), each moved by a small invented offset, so the app's mile scale finds
anchors as it would on a real export. Two editions are written, 2025 and 2026, the 2026 miles 0.4 mi higher, as the
sample export's are (atc_export.normalize_miles).

The output goes to out/, which is gitignored. A file this makes is still not a fixture to commit: commit the script.
"""
import argparse
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent.parent
STATES = [(0, 'GA'), (78, 'NC'), (240, 'TN'), (470, 'VA'), (1020, 'WV'), (1030, 'MD'), (1070, 'PA'), (1298, 'NJ'),
          (1370, 'NY'), (1460, 'CT'), (1513, 'MA'), (1604, 'VT'), (1754, 'NH'), (1915, 'ME')]  # rough, invented here

STEALTH = ['Flat tent spot about {d} mi {dir} on the {side}, room for two tents.',
           'Nice stealth site {d} mi past the stream, {side} side of the trail.',
           'We camped here, a level spot {d} {unit} {dir} of the sign.',
           'Good hammock trees and a flat area {d} mi {dir}, just off trail to the {side}.',
           'Small clearing that fits one tent, {d} mi {dir} of here.']
CAMPING = ['The shelter was full so we tented behind it.', 'Lots of tent sites at the campsite, privy is clean.',
           'Camping here was great, water is a short walk.', 'No good places to camp in this stretch.']
OTHER = ['Water is flowing well.', 'Steep climb, take your time.', 'Great view at sunset.', 'Trail magic at the road!',
         'Blowdowns cleared last week.', 'Spring is a trickle, filter well.', 'Rocky section, watch your step.',
         'Parking lot was full on Saturday.', 'Bugs were bad in the evening.', 'Pretty stream crossing, rocks hop fine.']
TYPES = ['Water', 'Viewpoint', 'Road', 'Trail Junction', 'Parking', 'Stream']


def state_at(mile):
    return [s for m, s in STATES if m <= max(mile, 0)][-1]  # a site near Springer, moved by its offset, can fall below 0


def ourhike_sites(cache):
    rows = []
    for kind, f in (('Shelter', 'poi_shelter.geojson'), ('Campsite', 'poi_campsite.geojson')):
        path = Path(cache) / 'ourhike' / f
        with open(path, encoding='utf-8') as fh:
            rows += [(kind, x['properties']['mile']) for x in json.load(fh)['features'] if x['properties'].get('mile')]
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rows', type=int, default=9500)
    ap.add_argument('--from-mile', type=float, default=1300.0)
    ap.add_argument('--to-mile', type=float, default=1520.0)
    ap.add_argument('--cache', default=os.environ.get('SCREENER_CACHE', str(HERE / 'cache')))
    ap.add_argument('--seed', type=int, default=7)
    ap.add_argument('--id-prefix', default='synthetic',
                    help='comment IDs are <prefix>-00001 and up: give each file of a set its own, or step 2 drops them as '
                         'duplicates')
    ap.add_argument('--out', default='out/synthetic_export.xlsx')
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)

    # waypoints: the OurHike sites in range, slightly moved, then other kinds spread between them
    wps, seq = [], {}

    def add(kind, mile):
        st = state_at(mile)
        seq[(st, kind)] = seq.get((st, kind), 0) + 1
        wps.append((f'{st} {kind} {seq[(st, kind)]:02d}', kind, round(mile, 1)))
    for kind, m in sorted(ourhike_sites(a.cache), key=lambda x: x[1]):
        if a.from_mile <= m <= a.to_mile:
            add(kind, m + rng.normal(0, 0.05))
    for m in np.sort(rng.uniform(a.from_mile, a.to_mile, max(40, int((a.to_mile - a.from_mile) * 1.5)))):
        add(str(rng.choice(TYPES)), m)
    if not wps:
        raise SystemExit(f'no waypoints between mile {a.from_mile} and {a.to_mile}: is {a.cache} the app cache?')

    rows = []
    for i in range(a.rows):
        wid, kind, mile = wps[int(rng.integers(len(wps)))]
        r = rng.random()
        if r < 0.03:
            text = str(rng.choice(STEALTH)).format(d=rng.choice([0.1, 0.2, 0.3, 0.5]), dir=rng.choice(['north', 'south']),
                                                   side=rng.choice(['left', 'right']), unit=rng.choice(['mi', 'miles']))
            cat = rng.choice(['Camping', 'Stealth Camping', None])
        elif r < 0.12:
            text, cat = str(rng.choice(CAMPING)), rng.choice(['Camping', None])
        else:
            text, cat = str(rng.choice(OTHER)), None
        year = 2025 if rng.random() < 0.55 else 2026
        when = pd.Timestamp(f'{year}-04-01') + pd.Timedelta(days=int(rng.integers(0, 200)))
        rows.append({'Comment Id': f'{a.id_prefix}-{i + 1:05d}', 'Waypoint ID': wid,
                     'Trail Distance (miles)': round(mile - (0.4 if year == 2025 else 0.0), 1),
                     'Date Written': when.date().isoformat(), 'Text': text, 'Category': cat,
                     'Hidden': int(rng.random() < 0.008), 'Score': int(rng.integers(0, 6))})
    out = HERE / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_excel(out, index=False)
    print(f'{len(rows):,} invented comments on {len(wps)} waypoints, miles {a.from_mile:g}-{a.to_mile:g}: {out}')


if __name__ == '__main__':
    main()
