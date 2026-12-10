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
from shapely.geometry import LineString, Point, box, shape
from shapely.ops import transform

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

    def __init__(self, xy_m, miles):
        self.miles = np.asarray(miles, float)
        self.line = LineString(xy_m)
        seg = np.hypot(*np.diff(np.asarray(xy_m), axis=0).T)
        self.cum = np.concatenate([[0.0], np.cumsum(seg)])
        self.lo, self.hi = float(self.miles[0]), float(self.miles[-1])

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
            g = shape(f['geometry'])
            if not g.intersects(bbox):
                continue
            mi = np.asarray(axis[fid], float)
            xy = np.asarray(transform(TO_M, g).coords)[:, :2]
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

    def mile_of(self, lon, lat):
        """OurHike mile of the nearest point on the route, and the distance to it in metres."""
        p = Point(TO_M(lon, lat))
        return float(np.interp(self.line.project(p), self.cum, self.miles)), self.line.distance(p)

    def points_m(self, miles):
        """Shapely points (EPSG:5070) on the route at OurHike miles.

        Interpolated from the vertices' cumulative distance, not with shapely.line_interpolate_point: that walks
        the 216,000-vertex whole-trail line from its start for every point, and placing the 21,979 tenth-mile
        points took 37.9 s of at_lands.per_mile's 38.6 s (measured 2026-12-10). Both are linear along each
        segment, so the points are the same."""
        import shapely
        d = np.atleast_1d(np.asarray(self._d(miles), float))
        xy = np.asarray(self.line.coords)[:, :2]
        return shapely.points(np.interp(d, self.cum, xy[:, 0]), np.interp(d, self.cum, xy[:, 1]))

    def points(self, miles):
        """lon, lat arrays on the route at OurHike miles."""
        import shapely
        xy = shapely.get_coordinates(self.points_m(np.atleast_1d(miles)))
        lon, lat = TO_LL(xy[:, 0], xy[:, 1])
        return np.asarray(lon), np.asarray(lat)

    def substring_ll(self, a, b, step_m=60):
        """The route between two OurHike miles as a list of [lon, lat], simplified for drawing."""
        from shapely.ops import substring
        seg = substring(self.line, float(self._d(a)), float(self._d(b))).simplify(step_m / 4)
        return [list(TO_LL(x, y)) for x, y in seg.coords]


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
