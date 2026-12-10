"""Shared geometry: the A.T. route and its miles from OurHike's published data, and the scale between
OurHike's miles and FarOut's 2026 trail miles (the miles the ATC export's 'Trail Distance' carries for
comments written in 2026).

"raw mile" everywhere in this folder means OurHike's calibrated trail mile (Route below). Until
2026-12-10 it meant distance along ATC's centerline as this folder chained it (stealth_classifier.py's
build_route); the maintainer asked for OurHike's own data instead.
"""
import json

import numpy as np
from pyproj import Transformer
from shapely.geometry import LineString, box

TO_M = Transformer.from_crs(4326, 5070, always_xy=True).transform  # equal-area metres
TO_LL = Transformer.from_crs(5070, 4326, always_xy=True).transform
BBOX = box(-75.35, 40.85, -72.85, 42.85)
MI = 1609.344


OURHIKE = 'data/ourhike_ua'  # OurHike's UA build of main; data_cache.py downloads the same files into cache/ourhike


class Route:
    """The A.T. through the box, as OurHike draws it, measured in OurHike's trail miles.

    Built from OurHike's own published files (data_cache.ourhike): trails.geojson's `centerline:chain:N`
    lines and trail_miles.json, which gives every vertex of every chain its mile on OurHike's calibrated
    axis (pipeline/export_trails.py's write_trail_miles: centerline distance pinned to ATC's half-mile
    points, so it reads in ATC's miles from Springer). This file adds no measuring of its own: a position
    between two vertices takes the mile linearly interpolated between theirs.

    Chains come in either direction; each is turned to run south to north (by its own miles) and they
    are laid end to end in mile order. A chain wholly inside the miles already covered (79 chains in
    the box, 9 of them; the longest 0.06 mi) is dropped, and where two chains overlap, the later one's
    vertices at or below the covered mile are dropped. Measured 2026-12-10 on UA release 2026-11-04-2:
    the largest gap left between chains is 0.45 mi at OurHike mile 1404.0, which a straight line bridges.
    """

    PART = 256  # vertices per piece of locate()'s index; any size a few hundred long gives the same answers

    def __init__(self, xy_m, miles):
        self.miles = np.asarray(miles, float)
        self.xy = np.asarray(xy_m, float)[:, :2]
        self.line = LineString(self.xy)
        seg = np.hypot(*np.diff(self.xy, axis=0).T)
        self.cum = np.concatenate([[0.0], np.cumsum(seg)])
        self.lo, self.hi = float(self.miles[0]), float(self.miles[-1])
        self._parts = None

    @classmethod
    def from_ourhike(cls, folder=OURHIKE, bbox=None):
        bbox = BBOX if bbox is None else bbox
        trails = json.load(open(f'{folder}/trails.geojson'))
        axis = json.load(open(f'{folder}/trail_miles.json'))['miles']
        chains = []
        for f in trails['features']:
            fid = f['properties']['id']
            if f['properties'].get('source') != 'centerline' or fid not in axis:
                continue
            ll = np.asarray(f['geometry']['coordinates'], float)[:, :2]  # every centerline chain is a LineString
            # a chain wholly inside the box needs no shapely line built to test it; that and transforming the arrays
            # directly, rather than through shapely.ops.transform, took this read from 0.56 s to about 0.2 s
            # (whole trail, measured 2026-12-10)
            inside = bbox.contains(box(*ll.min(axis=0), *ll.max(axis=0)))
            if not inside and not LineString(ll).intersects(bbox):
                continue
            mi = np.asarray(axis[fid], float)
            xy = np.column_stack(TO_M(ll[:, 0], ll[:, 1]))
            if len(mi) != len(xy):
                raise ValueError(f'{fid}: {len(xy)} vertices but {len(mi)} miles in trail_miles.json')
            if mi[0] > mi[-1]:
                mi, xy = mi[::-1], xy[::-1]
            chains.append((mi, xy))
        chains.sort(key=lambda c: (c[0][0], -c[0][-1]))
        xs, ms, end = [], [], -np.inf
        for mi, xy in chains:
            keep = mi > end
            if not keep.any():
                continue
            xs.append(xy[keep]); ms.append(mi[keep]); end = mi[keep][-1]
        xy, mi = np.vstack(xs), np.concatenate(ms)
        # two vertices a chain draws out of order (two in the box, the larger 0.17 mi back) are held
        # level, so a mile names one place
        mi = np.maximum.accumulate(mi)
        return cls(xy, mi)

    def _d(self, miles):
        return np.interp(np.asarray(miles, float), self.miles, self.cum)

    def locate(self, x, y):
        """For points in EPSG:5070 metres: the distance along the route (m) of the nearest point on it, and how far
        off the route each point is (m).

        The answer shapely.line_locate_point gives on the whole line, without its cost: that walks all 215,182
        vertices for every point, 8 ms each, so re-anchoring the rules' 192 span ends took 1.58 s of the first
        step-3 render (measured 2026-12-10). Here the line is cut into pieces of PART vertices held in an STRtree;
        each point finds its nearest piece and is located on that piece alone. Where a point is exactly as near two
        places on the trail, the two methods can pick different ones."""
        import shapely
        from shapely import STRtree
        if self._parts is None:
            starts = np.arange(0, len(self.xy) - 1, self.PART)
            parts = np.array([LineString(self.xy[a:a + self.PART + 1]) for a in starts], dtype=object)
            self._parts = (parts, starts, STRtree(parts))
        parts, starts, tree = self._parts
        pts = shapely.points(np.atleast_1d(np.asarray(x, float)), np.atleast_1d(np.asarray(y, float)))
        which = np.empty(len(pts), int)
        i, j = tree.query_nearest(pts, all_matches=False)
        which[i] = j
        along = self.cum[starts[which]] + shapely.line_locate_point(parts[which], pts)
        return along, shapely.distance(parts[which], pts)

    def mile_of(self, lon, lat):
        """OurHike mile of the nearest point on the route, and the distance to it in metres."""
        d, off = self.locate(*TO_M(lon, lat))
        return float(np.interp(d[0], self.cum, self.miles)), float(off[0])

    def points_m(self, miles):
        """Shapely points (EPSG:5070) on the route at OurHike miles.

        Interpolated from the vertices' cumulative distance, not with shapely.line_interpolate_point: that walks
        the 216,000-vertex whole-trail line from its start for every point, and placing the 21,979 tenth-mile
        points took 37.9 s of at_lands.per_mile's 38.6 s (measured 2026-12-10). Both are linear along each
        segment, so the points are the same."""
        import shapely
        d = np.atleast_1d(np.asarray(self._d(miles), float))
        return shapely.points(np.interp(d, self.cum, self.xy[:, 0]), np.interp(d, self.cum, self.xy[:, 1]))

    def points(self, miles):
        """lon, lat arrays on the route at OurHike miles."""
        import shapely
        xy = shapely.get_coordinates(self.points_m(np.atleast_1d(miles)))
        lon, lat = TO_LL(xy[:, 0], xy[:, 1])
        return np.asarray(lon), np.asarray(lat)

    def substring_ll(self, a, b, step_m=60):
        """The route between two OurHike miles as a list of [lon, lat], simplified for drawing.

        Cut from the vertex array by cumulative distance rather than with shapely.ops.substring, which walks the
        whole line in Python: 45 ms a cut whatever its length, and the map makes one per rule stretch (19 stretches
        took 0.90 s, measured 2026-12-10). The ends are interpolated the same way, so the line is the same."""
        da, db = float(self._d(a)), float(self._d(b))
        lo, hi = min(da, db), max(da, db)
        if lo == hi:  # a point, as shapely.ops.substring gives
            lon, lat = TO_LL(np.interp(lo, self.cum, self.xy[:, 0]), np.interp(lo, self.cum, self.xy[:, 1]))
            return [[float(lon), float(lat)]]
        i, j = np.searchsorted(self.cum, lo, side='right'), np.searchsorted(self.cum, hi, side='left')
        ends = np.column_stack([np.interp([lo, hi], self.cum, self.xy[:, 0]), np.interp([lo, hi], self.cum, self.xy[:, 1])])
        xy = np.vstack([ends[:1], self.xy[i:j], ends[1:]])
        if db < da:
            xy = xy[::-1]
        seg = LineString(xy).simplify(step_m / 4)
        x, y = np.asarray(seg.coords).T
        lon, lat = TO_LL(x, y)
        return np.column_stack([lon, lat]).tolist()


def load_route(folder=OURHIKE):
    return Route.from_ourhike(folder)


class MileScale:
    """Piecewise-linear map from OurHike miles to FarOut 2026 miles, fitted on anchors
    (official shelters matched to the export's Shelter waypoints). Outside the anchors it
    extrapolates with the end anchors' offset."""

    def __init__(self, raw, farout):
        o = np.argsort(np.asarray(raw, float))
        self.raw = np.asarray(raw, float)[o]
        # two sites 0.1 mi apart can come out in the other order on the two scales (Glen Brook and
        # The Hemlocks); FarOut miles are made non-decreasing so the inverse map stays a function
        self.far = np.maximum.accumulate(np.asarray(farout, float)[o])

    def to_farout(self, raw_mile):
        r = np.asarray(raw_mile, float)
        off = np.interp(r, self.raw, self.far - self.raw)
        return r + off

    def to_raw(self, farout_mile):
        f = np.asarray(farout_mile, float)
        off = np.interp(f, self.far, self.far - self.raw)
        return f - off

    def to_json(self):
        return {'raw': self.raw.round(4).tolist(), 'farout': self.far.round(3).tolist()}

    @classmethod
    def from_json(cls, d):
        return cls(d['raw'], d['farout'])


def project(route, lon, lat):
    """-> (OurHike mile, metres off the route)."""
    return route.mile_of(lon, lat)


def point_at(route, raw_mile):
    """lon, lat of the route at an OurHike mile."""
    lon, lat = route.points([raw_mile])
    return float(lon[0]), float(lat[0])


def substring_ll(route, a_raw, b_raw, step_m=60):
    return route.substring_ll(a_raw, b_raw, step_m)
