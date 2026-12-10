"""Who manages the land under each mile of the A.T., from ATC's own AT_Lands layer.

ATC's "Appalachian National Scenic Trail (APPA) Lands and Management Areas" (AT_Lands/FeatureServer/1, on ATC's
ArcGIS Online, the same organisation OurHike reads the centerline and shelters from). The maintainer pointed to it
on 2026-12-10: its ADMIN field names the land manager. Measured that day: 8,706 polygons from Georgia to Maine,
208 ADMIN values, data last edited 2026-04-15; 2,540 polygons cross OurHike's trail line, and every 0.1 mi of the
trail but 15 points (1.5 mi; the longest gap 0.3 mi) falls in one, 221 of them by snapping within 30 m because the
trail runs along a boundary there.

Only the fields that describe the land are requested. The layer also carries OWNER, DEED, DEED_LINK, PARCEL,
COMMENTS and Editor, which can name people; they are never requested (FIELDS below is an allowlist). No ADMIN value
names a private person: private parcels read 'PRIVATE / UNKNOWN' (318 polygons), the rest are agencies, land
trusts, towns, counties and a few companies (read 2026-12-10).

Two passes, so a large polygon such as a national forest crosses the wire once:
  1. the trail in chunks as polylines, asking only for the ids of the polygons each chunk touches;
  2. those polygons, simplified to about 20 m (maxAllowableOffset 0.0002 degrees).
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request

import numpy as np

URL = 'https://services1.arcgis.com/fBc8EJBxQRMcHlei/arcgis/rest/services/AT_Lands/FeatureServer/1'
FIELDS = 'FID,ADMIN,LEGEND2,APPA_LAND,ESTATE,NPS_PART,STATUS'  # an allowlist: never OWNER, DEED*, PARCEL, COMMENTS, Editor
USER_AGENT = 'ourhike-club-tools/0.1'
CHUNK_MI = 20     # trail per pass-1 query: 110 queries for the whole trail
STEP_MI = 0.05    # vertex spacing of the pass-1 query line, about 80 m
BATCH = 100       # polygons per pass-2 query
PARALLEL = 6      # @unvalidated: queries in flight at once. Enough to hide a slow round trip, few enough not to
                  # load ATC's server; nobody has asked ATC what it tolerates.
SNAP_M = 30       # @unvalidated: a point on no polygon takes the nearest within this; the trail often runs on a
                  # boundary, and 30 m is about the simplification (20 m) plus OurHike's line-to-ATC-line offset.
                  # What would settle it: the distance at which a snapped point's ADMIN stops matching the one a
                  # club would name for that spot.
STATES_URL = 'https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/0/query'
AT_STATES = ('GA', 'NC', 'TN', 'VA', 'WV', 'MD', 'PA', 'NJ', 'NY', 'CT', 'MA', 'VT', 'NH', 'ME')
ESTATE_ORDER = {'FEE': 0, 'RIGHT-OF-WAY': 1, 'AGREEMENT': 2, 'EASEMENT': 3, 'PRIVATE': 4}  # who owns it beats who
                                                                                         # holds an easement on it


def _request(path, params, timeout=120, tries=4):
    body = urllib.parse.urlencode({**params, 'f': 'json'}).encode()
    for i in range(tries):
        try:
            req = urllib.request.Request(URL + path, data=body, headers={'User-Agent': USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.load(r)
            if 'error' in d:
                raise RuntimeError(d['error'])
            return d
        except Exception:  # noqa: BLE001 - retried, then raised
            if i == tries - 1:
                raise
            time.sleep(2 * (i + 1))


def last_edited(timeout=15):
    """The layer's own 'data last edited' time, in ms since 1970: the marker that says a new download is due."""
    return int(_request('', {}, timeout=timeout, tries=1)['editingInfo']['dataLastEditDate'])


def fetch(route, progress=None):
    """The AT_Lands polygons that cross the trail, as a GeoJSON FeatureCollection in EPSG:4326.

    The queries go PARALLEL at a time rather than one after another: on a link where each round trip is slow, 110
    sequential pass-1 queries and 26 pass-2 queries were most of a first start (128 of 173 s here, measured
    2026-12-10; the owner found it "extremely slow")."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    def ids_near(a):
        miles = np.arange(a, min(a + CHUNK_MI, route.hi) + STEP_MI, STEP_MI)
        lon, lat = route.points(miles)
        line = {'paths': [[[round(x, 6), round(y, 6)] for x, y in zip(lon, lat)]], 'spatialReference': {'wkid': 4326}}
        d = _request('/query', {'where': '1=1', 'geometry': json.dumps(line), 'geometryType': 'esriGeometryPolyline',
                                'inSR': 4326, 'spatialRel': 'esriSpatialRelIntersects', 'returnIdsOnly': 'true'})
        return d.get('objectIds') or []

    def outlines(batch):
        d = _request('/query', {'objectIds': ','.join(map(str, batch)), 'outFields': FIELDS, 'returnGeometry': 'true',
                                'outSR': 4326, 'maxAllowableOffset': 0.0002, 'geometryPrecision': 6})
        if d.get('exceededTransferLimit'):  # ArcGIS's flag for an answer it cut short: refuse it rather than save
            raise RuntimeError(f'ATC returned part of a batch of {len(batch)} parcels')  # part of the trail as no manager
        return [{'type': 'Feature', 'properties': f['attributes'], 'geometry': _polygon(f['geometry']['rings'])}
                for f in d.get('features', []) if (f.get('geometry') or {}).get('rings')]

    starts = list(np.arange(route.lo, route.hi, CHUNK_MI))
    ids = set()
    with ThreadPoolExecutor(PARALLEL) as pool:
        for n, fut in enumerate(as_completed([pool.submit(ids_near, a) for a in starts]), 1):
            ids.update(fut.result())
            if progress:
                progress(n / len(starts) / 2, f'finding parcels on the trail · {n} of {len(starts)}')
        ids = sorted(ids)
        batches = [ids[i:i + BATCH] for i in range(0, len(ids), BATCH)]
        feats, done = [], 0
        for fut in as_completed([pool.submit(outlines, b) for b in batches]):
            got = fut.result()
            feats += got
            done += len(got)
            if progress:
                progress(0.5 + min(done, len(ids)) / max(len(ids), 1) / 2, f'parcel outlines · {done:,} of {len(ids):,}')
    feats.sort(key=lambda f: f['properties'].get('FID') or 0)  # the same order whatever finished first
    return {'type': 'FeatureCollection', 'features': feats}


def fetch_states(timeout=60):
    """The 14 A.T. states' outlines from the Census Bureau's TIGERweb (public domain), simplified to about 50 m
    (maxAllowableOffset 0.0005 degrees): 379 KB in 1.2 s, measured 2026-12-10. The state decides which of ATC's
    state-wide rows ("Sections in Maine not listed below") applies at a mile."""
    q = urllib.parse.urlencode({'where': f"STUSAB IN ({','.join(repr(s) for s in AT_STATES)})", 'outFields': 'STUSAB',
                                'f': 'geojson', 'outSR': 4326, 'maxAllowableOffset': 0.0005})
    req = urllib.request.Request(f'{STATES_URL}?{q}', headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        fc = json.load(r)
    got = {f['properties']['STUSAB'] for f in fc.get('features', [])}
    if got != set(AT_STATES):
        raise RuntimeError(f'TIGERweb returned {sorted(got)}, not the 14 A.T. states')
    return fc


def _polygon(rings):
    """Esri rings (outer rings clockwise, holes counter-clockwise) as a GeoJSON MultiPolygon.

    Where no ring is clockwise, every ring is read as an outline rather than a hole: 3 of the 2,540 parcels saved
    on 2026-12-10 came out empty here, so the trail across them found no manager. A hole read as an outline at
    worst names that parcel's manager over land another parcel also covers, where per_mile's ESTATE order decides."""
    from shapely.geometry import LinearRing, MultiPolygon, Polygon, mapping
    ccw = [LinearRing(r).is_ccw for r in rings]
    outers = [Polygon(r) for r, c in zip(rings, ccw) if not c]
    holes = [r for r, c in zip(rings, ccw) if c]
    if not outers:
        outers, holes = [Polygon(r) for r in rings], []
    for h in holes:
        hp = Polygon(h)
        for i, p in enumerate(outers):
            if p.contains(hp.representative_point()):
                outers[i] = Polygon(p.exterior.coords, [*(x.coords for x in p.interiors), h])
                break
    return mapping(MultiPolygon(outers))


def per_mile(route, fc, states=None, step=0.1):
    """ADMIN and state at every `step` miles of the trail: [{mile, admin, estate, legend2, all, state}], admin None
    where no polygon is within SNAP_M. Where polygons overlap, the owner (ESTATE FEE) is named before an easement
    holder. state is the state polygon the point is in, else the nearest (the trail walks the NC/TN line)."""
    import shapely
    from shapely.geometry import shape

    import geo
    geoms = [shapely.transform(shape(f['geometry']), lambda xy: np.column_stack(geo.TO_M(xy[:, 0], xy[:, 1])))
             for f in fc['features']]
    geoms = [g if g.is_valid else g.buffer(0) for g in geoms]
    props = [f['properties'] for f in fc['features']]
    tree = shapely.STRtree(geoms)
    miles = np.round(np.arange(route.lo, route.hi, step), 3)
    pts = route.points_m(miles)
    hits = {}
    for i, j in zip(*tree.query(pts, predicate='intersects')):
        hits.setdefault(int(i), []).append(int(j))
    for i in range(len(miles)):
        if i not in hits:
            j = int(tree.nearest(pts[i]))
            if geoms[j].distance(pts[i]) <= SNAP_M:
                hits[i] = [j]
    out = []
    for i, m in enumerate(miles):
        js = sorted(hits.get(i, []), key=lambda j: ESTATE_ORDER.get(props[j].get('ESTATE'), 9))
        top = props[js[0]] if js else {}
        out.append({'mile': float(m), 'admin': top.get('ADMIN'), 'estate': top.get('ESTATE'),
                    'legend2': top.get('LEGEND2'), 'all': list(dict.fromkeys(props[j]['ADMIN'] for j in js))})
    if states:
        sg = [shapely.transform(shape(f['geometry']), lambda xy: np.column_stack(geo.TO_M(xy[:, 0], xy[:, 1])))
              for f in states['features']]
        codes = [f['properties']['STUSAB'] for f in states['features']]
        st_tree = shapely.STRtree(sg)
        where = {}
        for i, j in zip(*st_tree.query(pts, predicate='intersects')):
            where.setdefault(int(i), codes[int(j)])
        for i, row in enumerate(out):
            row['state'] = where.get(i) or codes[int(st_tree.nearest(pts[i]))]
    return out
