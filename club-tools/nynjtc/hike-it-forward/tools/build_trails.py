"""Build ``web/data/trails.json``: the Appalachian Trail, the Long Path and the Highlands Trail as lines for the map.

    python tools/build_trails.py                    # fetch all three, clip, simplify, write
    python tools/build_trails.py --tolerance 20     # coarser lines, smaller file
    python tools/build_trails.py --at-geojson at.geojson --lp-geojson lp.geojson --ht-geojson ht.geojson

The last form reads files already on disk and makes no request, for rebuilding with a different tolerance without
fetching 11 MB again.

Where each line comes from (checked 2026-12-11):

- **Appalachian Trail**: OurHike's own published ``trails.geojson`` on R2, from the release that
  ``https://data.ourhike.org/environments/ua/latest.json`` names in its ``release`` field. Only features whose
  ``source`` is ``centerline`` are the AT; the rest of that file is ``side_trails`` (1,196 of its 1,661 features in
  release 2026-11-04-2), which this map does not draw.
- **Long Path**: the Trail Conference's ArcGIS layer ``Long_Path_2023`` (ArcGIS Online item "Long Path - 2025
  Fall", owner ``nynjtrail``; its layer 0 is named ``Long_Path_2025Sep``), 43 features.
- **Highlands Trail**: the Trail Conference's ``NYNJTC_HighlandsTrail2021sections`` (item "Highlands Trail in NY &
  NJ - Fall 2025", owner ``nynjtrail``), 12 features.

Both ArcGIS layers were found by searching ArcGIS Online by name (``https://www.arcgis.com/sharing/rest/search
?q=name:NYNJTC_HighlandsTrail2021sections&f=json``; the Long Path's item has no ``name``, so search
``"Long Path" type:"Feature Service"`` and take the ``nynjtrail`` one). Neither is a documented API: they are what the
Trail Conference's own maps load. If one moves, the error says which search finds it again and which flag
(``--lp-url``, ``--ht-url``) takes the new layer URL.

The output is ``{"AT": [line, ...], "LP": [...], "HT": [...]}``, each line ``[[lon, lat], ...]`` in WGS84. It is
other organisations' data, so it is written to ``web/data/``, which is gitignored, and never committed.

The pure steps (``lines_of``, ``clip_line``, ``simplify``, ``shape_lines``, ``build_trail``) take plain lists and
touch no network, so tests/test_build_trails.py runs them on invented lines; the fetching is separate and takes its
``fetch`` function as an argument.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

USER_AGENT = "ourhike-club-tools/0.1"
R2_BASE = "https://data.ourhike.org/environments/ua"
ARCGIS_SERVICES = "https://services7.arcgis.com/G1WTEJ6UVRUTvh9C/arcgis/rest/services"
LP_LAYER_URL = f"{ARCGIS_SERVICES}/Long_Path_2023/FeatureServer/0"
HT_LAYER_URL = f"{ARCGIS_SERVICES}/NYNJTC_HighlandsTrail2021sections/FeatureServer/0"

HIKE_IT_FORWARD = Path(__file__).resolve().parent.parent
DEFAULT_OUT = HIKE_IT_FORWARD / "web" / "data" / "trails.json"

# (west, south, east, north) in degrees. Only the AT leaves New York and New Jersey, so only the AT is really cut.
#
# The longitudes are the ones the build task gave (#2102). A box is not a state line: measured 2026-12-11 on the
# 10 m output, of 336 km of AT drawn, about 25 km lie west of -75.13 below latitude 41.1 (Pennsylvania, past the
# Delaware Water Gap crossing) and about 66 km east of -73.53 above 41.6 (Connecticut and Massachusetts, past the
# New York line). Those two cuts are rough stand-ins for the borders, so the figures are good to a few km. North of
# 41.8 the AT wanders back and forth across -73.4, so that last stretch is drawn as fragments with gaps. No
# challenge sits there. Cutting at the state lines needs their polygons, not a box; whether to is the organiser's.
#
# The task's latitudes were 40.7..42.8 and are widened, because measured against the three sources above, 40.7 cut
# off the south end of the Highlands Trail (it runs to 40.588 at Riegelsville; challenges H17, H18 and H49 sit at
# 40.595, 40.633 and 40.697) and 42.8 cut off the north end of the Long Path (it runs to 43.234). The AT has no
# point inside these longitudes between latitudes 40.55 and 40.7 or between 42.8 and 43.3, so the wider box keeps
# both Trail Conference trails whole and draws exactly the same AT.
NY_NJ_BOX: tuple[float, float, float, float] = (-75.3, 40.55, -73.4, 43.3)

# Douglas-Peucker tolerance, metres: no dropped point is further than this from the simplified line. Picked, then
# checked against the file it makes. Measured 2026-12-11 on the three sources above (AT release 2026-11-04-2),
# clipped to NY_NJ_BOX, trails.json comes to 1,718 KB at 0 m (every point), 379 KB at 5 m, 235 KB at 10 m and
# 142 KB at 20 m. At 10 m the error is under 3 screen pixels up to MapLibre zoom 14 at this latitude (78,272 m per
# pixel at zoom 0 for 512-px tiles, times cos 41.5 deg, halved per zoom: 3.6 m/px at zoom 14). Whether that is close
# enough is @unvalidated: the web app's own max zoom, and whether a line 3 px off the basemap's own trail looks wrong
# on a phone, settle it.
DEFAULT_TOLERANCE_M = 10.0

# 5 decimal places is 1.1 m of latitude and 0.83 m of longitude at 41.5 deg N, well inside the simplification
# tolerance, so rounding adds no error anyone could see (reasoned). It takes the 10 m file from 420 KB at full
# precision to 235 KB (measured 2026-12-11, same sources as above).
COORD_DECIMALS = 5

# Mean Earth radius (IUGG), metres. The distance below is an equirectangular approximation, flattened at each line's
# own mean latitude, so its east-west error grows with how far a point sits north or south of that mean. Measured
# 2026-12-11 on the 10 m output's 101 lines: the longest spans 0.28 deg of latitude and the worst point is about
# 0.3% off in east-west scale, 0.03 m on a 10 m tolerance. One line spanning the whole box (2.75 deg) would be 2.2%
# off at its ends (reasoned, from cos 40.55 and cos 43.3 against cos 41.9), still a fifth of a metre at 10 m.
EARTH_RADIUS_M = 6_371_008.8

TRAILS = ("AT", "LP", "HT")
TRAIL_NAMES = {"AT": "Appalachian Trail", "LP": "Long Path", "HT": "Highlands Trail"}

Point = list[float]
Line = list[Point]
Box = tuple[float, float, float, float]


class BuildError(Exception):
    """A source could not be read; the message says what to do about it."""


# --- pure steps ------------------------------------------------------------------------------------------------


def lines_of(geometry: dict | None) -> list[Line]:
    """The lines in one GeoJSON geometry: one for a LineString, each part of a MultiLineString, none otherwise.

    Coordinates are cut to ``[lon, lat]``, dropping any height.
    """
    if not geometry:
        return []
    kind = geometry.get("type")
    if kind == "LineString":
        parts = [geometry.get("coordinates") or []]
    elif kind == "MultiLineString":
        parts = geometry.get("coordinates") or []
    else:
        return []
    return [[[float(p[0]), float(p[1])] for p in part] for part in parts]


def lines_from_features(features: Iterable[dict], keep: Callable[[dict], bool] | None = None) -> list[Line]:
    """Every line in a list of GeoJSON features, keeping only features ``keep`` accepts when it is given."""
    lines: list[Line] = []
    for feature in features:
        if keep is not None and not keep(feature):
            continue
        lines.extend(lines_of(feature.get("geometry")))
    return lines


def is_at_centerline(feature: dict) -> bool:
    """True for the AT itself in OurHike's ``trails.geojson``; false for its side trails."""
    return (feature.get("properties") or {}).get("source") == "centerline"


def inside(point: Sequence[float], box: Box) -> bool:
    west, south, east, north = box
    return west <= point[0] <= east and south <= point[1] <= north


def clip_segment(p: Sequence[float], q: Sequence[float], box: Box) -> tuple[float, float] | None:
    """The part of the segment p->q inside the box, as fractions (t0, t1) along it; None if it misses the box.

    Liang-Barsky: each of the four box edges narrows the [0, 1] interval of the segment that can be inside.
    """
    west, south, east, north = box
    x0, y0 = p[0], p[1]
    dx, dy = q[0] - x0, q[1] - y0
    t0, t1 = 0.0, 1.0
    for edge_p, edge_q in ((-dx, x0 - west), (dx, east - x0), (-dy, y0 - south), (dy, north - y0)):
        if edge_p == 0:
            if edge_q < 0:
                return None
            continue
        r = edge_q / edge_p
        if edge_p < 0:
            if r > t1:
                return None
            t0 = max(t0, r)
        else:
            if r < t0:
                return None
            t1 = min(t1, r)
    return t0, t1


def _along(p: Sequence[float], q: Sequence[float], t: float) -> Point:
    return [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]


def clip_line(line: Sequence[Sequence[float]], box: Box) -> list[Line]:
    """The pieces of a line inside the box, each ending exactly on the box edge where the line leaves it.

    A line that leaves the box and comes back in becomes two pieces, so the map never draws a straight chord across
    the part that was cut away.
    """
    pieces: list[Line] = []
    current: Line = []
    for p, q in pairwise(line):
        span = clip_segment(p, q, box)
        if span is None:
            if current:
                pieces.append(current)
                current = []
            continue
        t0, t1 = span
        start = [p[0], p[1]] if t0 == 0 else _along(p, q, t0)
        end = [q[0], q[1]] if t1 == 1 else _along(p, q, t1)
        if t0 > 0 or not current:
            if current:
                pieces.append(current)
            current = [start]
        current.append(end)
        if t1 < 1:
            pieces.append(current)
            current = []
    if current:
        pieces.append(current)
    return [piece for piece in pieces if len(piece) >= 2]


def _project(line: Sequence[Sequence[float]]) -> list[tuple[float, float]]:
    """Metres on a flat plane centred on the line's mean latitude (equirectangular)."""
    mean_lat = math.radians(sum(p[1] for p in line) / len(line))
    kx = EARTH_RADIUS_M * math.cos(mean_lat) * math.pi / 180
    ky = EARTH_RADIUS_M * math.pi / 180
    return [(p[0] * kx, p[1] * ky) for p in line]


def _distance_to_segment(pt: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.hypot(pt[0] - ax, pt[1] - ay)
    t = max(0.0, min(1.0, ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / length2))
    return math.hypot(pt[0] - (ax + t * dx), pt[1] - (ay + t * dy))


def simplify(line: Sequence[Sequence[float]], tolerance_m: float) -> Line:
    """Douglas-Peucker: drop every point that lies within ``tolerance_m`` metres of the simplified line.

    Both ends are always kept. Iterative rather than recursive, so a 40,000-point line cannot hit Python's recursion
    limit. A tolerance of 0 or less returns the line unchanged.
    """
    points = [[p[0], p[1]] for p in line]
    if len(points) < 3 or tolerance_m <= 0:
        return points
    xy = _project(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        farthest, worst = -1, 0.0
        for i in range(first + 1, last):
            d = _distance_to_segment(xy[i], xy[first], xy[last])
            if d > worst:
                farthest, worst = i, d
        if farthest >= 0 and worst > tolerance_m:
            keep[farthest] = True
            stack.append((first, farthest))
            stack.append((farthest, last))
    return [p for p, kept in zip(points, keep, strict=True) if kept]


def shape_lines(lines: Iterable[Sequence[Sequence[float]]], decimals: int = COORD_DECIMALS) -> list[Line]:
    """Round to ``decimals``, drop a point that rounds onto the one before it, and drop lines left shorter than 2."""
    shaped: list[Line] = []
    for line in lines:
        out: Line = []
        for p in line:
            point = [round(p[0], decimals), round(p[1], decimals)]
            if not out or point != out[-1]:
                out.append(point)
        if len(out) >= 2:
            shaped.append(out)
    return shaped


def build_trail(
    lines: Iterable[Sequence[Sequence[float]]],
    box: Box = NY_NJ_BOX,
    tolerance_m: float = DEFAULT_TOLERANCE_M,
    decimals: int = COORD_DECIMALS,
) -> list[Line]:
    """Clip, then simplify, then round: one trail's lines, ready for trails.json."""
    simplified = [simplify(piece, tolerance_m) for line in lines for piece in clip_line(line, box)]
    return shape_lines(simplified, decimals)


@dataclass(frozen=True)
class TrailReport:
    """What one trail lost and kept, printed after a build so a clip that cut too much is seen, not guessed at."""

    trail: str
    source_lines: int
    source_points: int
    points_inside: int
    lines_out: int
    points_out: int

    def text(self) -> str:
        share = self.points_inside / self.source_points if self.source_points else 0.0
        return (
            f"{self.trail}: {self.source_points:,} points in {self.source_lines:,} lines from the source, "
            f"{self.points_inside:,} ({share:.0%}) inside the box; wrote {self.points_out:,} points in "
            f"{self.lines_out:,} lines"
        )


def build_all(
    sources: dict[str, list[Line]],
    box: Box = NY_NJ_BOX,
    tolerance_m: float = DEFAULT_TOLERANCE_M,
    decimals: int = COORD_DECIMALS,
) -> tuple[dict[str, list[Line]], list[TrailReport]]:
    """trails.json's content for the three trails, and a report per trail. Every one of AT, LP and HT is required."""
    missing = [t for t in TRAILS if t not in sources]
    if missing:
        raise BuildError(f"no lines given for {', '.join(missing)}")
    out: dict[str, list[Line]] = {}
    reports: list[TrailReport] = []
    for trail in TRAILS:
        lines = sources[trail]
        built = build_trail(lines, box, tolerance_m, decimals)
        if not built:
            raise BuildError(
                f"the {TRAIL_NAMES[trail]} has no line inside the box {box}: the source is empty or the box is wrong"
            )
        out[trail] = built
        reports.append(
            TrailReport(
                trail=trail,
                source_lines=len(lines),
                source_points=sum(len(line) for line in lines),
                points_inside=sum(1 for line in lines for p in line if inside(p, box)),
                lines_out=len(built),
                points_out=sum(len(line) for line in built),
            )
        )
    return out, reports


def to_json(trails: dict[str, list[Line]]) -> str:
    """Compact JSON, keys in AT, LP, HT order."""
    return json.dumps({t: trails[t] for t in TRAILS}, separators=(",", ":"))


# --- sources ---------------------------------------------------------------------------------------------------


def features_of(doc: object, where: str) -> list[dict]:
    """The ``features`` of a GeoJSON FeatureCollection, or a BuildError naming ``where`` if it is not one."""
    if not isinstance(doc, dict) or not isinstance(doc.get("features", []), list):
        raise BuildError(f"{where} is not a GeoJSON FeatureCollection")
    return doc.get("features") or []


def release_from_latest(latest: dict) -> str:
    """The release name ``latest.json`` points at, e.g. ``2026-11-04-2``."""
    release = latest.get("release") if isinstance(latest, dict) else None
    if not isinstance(release, str) or not release.strip():
        raise BuildError("latest.json has no 'release' field: pass --release with the release to read the AT from")
    return release.strip()


def at_geojson_url(release: str, r2_base: str = R2_BASE) -> str:
    return f"{r2_base.rstrip('/')}/releases/{urllib.parse.quote(release, safe='')}/trails.geojson"


def arcgis_query_url(layer_url: str, offset: int = 0, page_size: int = 1000) -> str:
    """A GeoJSON query for every feature's geometry in WGS84, one page of ``page_size`` from ``offset``."""
    params = {
        "where": "1=1",
        "returnGeometry": "true",
        "outSR": "4326",
        "resultOffset": str(offset),
        "resultRecordCount": str(page_size),
        "f": "geojson",
    }
    return f"{layer_url.rstrip('/')}/query?{urllib.parse.urlencode(params)}"


def fetch_json(url: str, user_agent: str = USER_AGENT, timeout: float = 120) -> dict:
    """GET a URL and parse it as JSON. The only function here that touches the network."""
    request = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


Fetch = Callable[[str], dict]


def fetch_arcgis_features(layer_url: str, fetch: Fetch, page_size: int = 1000, max_pages: int = 50) -> list[dict]:
    """Every feature of an ArcGIS layer, following ``exceededTransferLimit`` from page to page.

    Both layers fit in one page today (43 and 12 features, against each layer's ``maxRecordCount`` of 2,000 per
    request, read from the layers 2026-12-11), so the paging is for a layer that grows, not for one that already
    needs it. Each next page starts after the features actually received, so a server that caps a page below
    ``page_size`` still loses nothing.
    """
    features: list[dict] = []
    offset = 0
    for _ in range(max_pages):
        doc = fetch(arcgis_query_url(layer_url, offset, page_size))
        if isinstance(doc, dict) and "error" in doc:
            raise BuildError(f"ArcGIS answered with an error: {doc['error']}")
        page = features_of(doc, layer_url)
        features.extend(page)
        exceeded = doc.get("exceededTransferLimit") or (doc.get("properties") or {}).get("exceededTransferLimit")
        if not exceeded or not page:
            return features
        offset += len(page)
    raise BuildError(f"stopped after {max_pages} pages of {page_size}: the layer is far larger than expected")


_MOVED_HINT = {
    "LP": 'search https://www.arcgis.com/sharing/rest/search?q="Long Path" type:"Feature Service"&f=json for the '
    "nynjtrail item and pass its URL with /0 added as --lp-url",
    "HT": "search https://www.arcgis.com/sharing/rest/search?q=name:NYNJTC_HighlandsTrail2021sections&f=json and "
    "pass its URL with /0 added as --ht-url",
}


def fetch_sources(
    fetch: Fetch,
    trails: Iterable[str] = TRAILS,
    release: str | None = None,
    r2_base: str = R2_BASE,
    lp_url: str = LP_LAYER_URL,
    ht_url: str = HT_LAYER_URL,
) -> tuple[dict[str, list[Line]], dict[str, str]]:
    """The raw lines of each trail asked for, from the network, and the URL each one came from."""
    sources: dict[str, list[Line]] = {}
    provenance: dict[str, str] = {}
    wanted = set(trails)
    if "AT" in wanted:
        try:
            if release is None:
                release = release_from_latest(fetch(f"{r2_base.rstrip('/')}/latest.json"))
            url = at_geojson_url(release, r2_base)
            at = fetch(url)
        except (urllib.error.URLError, OSError, ValueError) as err:
            raise BuildError(
                f"could not read the AT from {r2_base} (release {release or 'named by latest.json'}): {err}. "
                "Pass --release, --r2-base or --at-geojson to read it from somewhere else."
            ) from err
        sources["AT"] = lines_from_features(features_of(at, url), keep=is_at_centerline)
        provenance["AT"] = url
    for trail, url in (("LP", lp_url), ("HT", ht_url)):
        if trail not in wanted:
            continue
        try:
            features = fetch_arcgis_features(url, fetch)
        except (urllib.error.URLError, OSError, ValueError, BuildError) as err:
            raise BuildError(
                f"could not read the {TRAIL_NAMES[trail]} from {url}: {err}. "
                f"If the Trail Conference has moved it, {_MOVED_HINT[trail]}."
            ) from err
        sources[trail] = lines_from_features(features)
        provenance[trail] = url
    return sources, provenance


def read_geojson_lines(path: Path, keep: Callable[[dict], bool] | None = None) -> list[Line]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return lines_from_features(features_of(doc, str(path)), keep=keep)


# --- command line ----------------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None, fetch: Fetch | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"where to write (default {DEFAULT_OUT})")
    parser.add_argument(
        "--tolerance",
        type=float,
        default=DEFAULT_TOLERANCE_M,
        help=f"Douglas-Peucker tolerance in metres (default {DEFAULT_TOLERANCE_M:g}); 0 keeps every point",
    )
    parser.add_argument(
        "--box",
        type=float,
        nargs=4,
        metavar=("WEST", "SOUTH", "EAST", "NORTH"),
        default=list(NY_NJ_BOX),
        help="the clip box in degrees (default %(default)s)",
    )
    parser.add_argument("--release", help="the OurHike R2 release to read the AT from (default: latest.json's)")
    parser.add_argument("--r2-base", default=R2_BASE, help=f"OurHike's published data (default {R2_BASE})")
    parser.add_argument("--lp-url", default=LP_LAYER_URL, help="the Long Path's ArcGIS layer (FeatureServer/0)")
    parser.add_argument("--ht-url", default=HT_LAYER_URL, help="the Highlands Trail's ArcGIS layer (FeatureServer/0)")
    parser.add_argument("--at-geojson", type=Path, help="read the AT from this trails.geojson instead of R2")
    parser.add_argument("--lp-geojson", type=Path, help="read the Long Path from this GeoJSON instead of ArcGIS")
    parser.add_argument("--ht-geojson", type=Path, help="read the Highlands Trail from this GeoJSON instead of ArcGIS")
    parser.add_argument("--user-agent", default=USER_AGENT, help=f"User-Agent for every request (default {USER_AGENT})")
    args = parser.parse_args(argv)

    if args.tolerance < 0:
        parser.error("--tolerance cannot be negative")
    box: Box = tuple(args.box)  # type: ignore[assignment]
    if not (box[0] < box[2] and box[1] < box[3]):
        parser.error("--box must be WEST SOUTH EAST NORTH with WEST < EAST and SOUTH < NORTH")

    if fetch is None:

        def fetch(url: str) -> dict:
            return fetch_json(url, user_agent=args.user_agent)

    local = {"AT": args.at_geojson, "LP": args.lp_geojson, "HT": args.ht_geojson}
    try:
        sources, provenance = fetch_sources(
            fetch,
            trails=[t for t in TRAILS if not local[t]],
            release=args.release,
            r2_base=args.r2_base,
            lp_url=args.lp_url,
            ht_url=args.ht_url,
        )
        for trail, path in local.items():
            if path:
                sources[trail] = read_geojson_lines(path, keep=is_at_centerline if trail == "AT" else None)
                provenance[trail] = str(path)
        trails, reports = build_all(sources, box, args.tolerance)
    except (BuildError, OSError, ValueError) as err:
        print(f"build_trails: {err}", file=sys.stderr)
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(args.out.suffix + ".tmp")
    text = to_json(trails)
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(args.out)

    for report in reports:
        print(f"{report.text()}  [{provenance.get(report.trail, '?')}]")
    print(f"wrote {args.out} ({len(text.encode('utf-8')):,} bytes, tolerance {args.tolerance:g} m, box {list(box)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
