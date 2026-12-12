"""Fetch each challenge's photo into ``web/data/photos/``, cropped to 4:3, and write ``web/data/credits.json``.

    python tools/build_photos.py               # fetch every photo not already on disk
    python tools/build_photos.py --force       # fetch every photo again
    python tools/build_photos.py --only H44    # just one (add --force to replace it)

For every challenge in ``content/challenges.json`` with a ``photo``, by its ``source``:

- ``ourhike-r2``: GET ``https://data.ourhike.org/environments/ua/<key>``;
- ``nynjtc.org``: GET its ``url``;
- ``wikimedia``: ask the Commons API (``prop=imageinfo``) for the file behind its ``page``, then GET that file.

Each is centre-cropped to 4:3 (or, where the entry has a ``crop``, cut to that part of the image first and then
centre-cropped) and written twice as JPEG: ``<id>.jpg`` at 800x600 and ``<id>-sm.jpg`` at 400x300
(SPEC.md, "Tools"). A photo whose two files already exist, and which the last run's ``credits.json`` says came from
the same ``source_url`` and ``crop`` challenges.json names now, is not fetched again unless ``--force`` is given.

A photo whose source has changed in challenges.json since its files were made has those files deleted before it is
fetched again, so a fetch that fails leaves no photo rather than the old one under the new photo's credit. A missing
or unreadable ``credits.json`` counts as every source having changed: the cost is a full re-fetch, never a mis-credit.

``credits.json`` is ``{id: {credit, licence, source_url}}`` (plus ``crop`` where the entry has one) for every photo
whose two files exist when the run ends and are known to come from that source, so it doubles as the list of photos
the app actually has. ``source_url`` is where a person can see the original: the Commons page, the nynjtc.org file,
or the R2 file.

Every request carries the User-Agent ``ourhike-club-tools/0.1`` and waits at least ``--interval`` seconds (default 1)
after the last request to the same site (``upload.`` and ``commons.wikimedia.org`` count as one), which keeps Wikimedia
at about one request a second, as the build task asked (#2102). A 429 or 503 with a Retry-After of up to two minutes
is waited out and asked again. Wikimedia's User-Agent policy asks for a way to reach the operator; if it keeps
refusing, pass ``--user-agent "ourhike-club-tools/0.1 (<a contact URL or address>)"``.

Nothing written here is committed: the photos are other people's, each under its own licence, and ``web/data/`` is
gitignored. The pure steps (``crop_box``, ``render_photo``, ``commons_title``, ``commons_file_url``, ``credit_for``)
touch no network; ``build_photos`` takes its ``get`` function as an argument, so tests/test_build_photos.py drives it
with invented images.
"""

from __future__ import annotations

import argparse
import http.client
import io
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from pathlib import Path

from PIL import Image, ImageOps

USER_AGENT = "ourhike-club-tools/0.1"
R2_BASE = "https://data.ourhike.org/environments/ua"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"

HIKE_IT_FORWARD = Path(__file__).resolve().parent.parent
DEFAULT_CONTENT = HIKE_IT_FORWARD / "content" / "challenges.json"
DEFAULT_OUT_DIR = HIKE_IT_FORWARD / "web" / "data"

LARGE = (800, 600)  # SPEC.md, "Tools"
SMALL = (400, 300)  # SPEC.md, "Tools"
ASPECT = (4, 3)

# JPEG quality for both sizes. Picked as a common web default, not tested against anything else. Measured
# 2026-12-11 on the 61 photos challenges.json then named: the 800x600 files came to a median of 95 KB (largest
# 182 KB), the 400x300 ones 33 KB, 8 MB for all 122. Whether 85 looks right is @unvalidated: q=85 beside q=92 on a
# phone would settle it, though most of these photos are enlarged (below), and that, not the quality, limits them.
JPEG_QUALITY = 85

# The width asked of Commons: it renders a thumbnail this wide rather than sending the original, which for a camera
# photo can run to tens of megabytes. 1280 is reasoned from the 800 px output with room for the crop, and it is one of
# Wikimedia's standard thumbnail widths (20, 40, 60, 120, 250, 330, 500, 960, 1280, 1920, 3840), checked 2026-12-11
# against mediawiki.org's "Common thumbnail sizes" page (edited 2026-10-20), which also says a direct request for a
# width off that list is refused. Measured 2026-12-11: H44, the one Commons photo in challenges.json, came back as a
# 1280x646 thumbnail on the first try.
COMMONS_WIDTH = 1280

# The most one download may be: 30 MB. Reasoned as far above any photo meant for a web page and low enough that a
# wrong URL pointing at something huge fails quickly instead of filling memory.
MAX_BYTES = 30 * 1024 * 1024

# A site that answers 429 or 503 with a Retry-After up to this many seconds is waited for and asked again, at most
# RETRIES more times; longer waits are reported as failures for a later run. Both picked, not tuned: they decide only
# how long a run sits waiting before it gives up on a photo, and a later run fetches whatever this one missed.
MAX_RETRY_WAIT_S = 120
RETRIES = 2

SOURCES = ("ourhike-r2", "nynjtc.org", "wikimedia")
IMAGE_FORMATS = ["JPEG", "PNG", "WEBP"]


class PhotoError(Exception):
    """One photo could not be fetched or made; the message says which and why."""


# --- pure steps ------------------------------------------------------------------------------------------------


def photo_challenges(content: dict) -> list[tuple[str, dict]]:
    """``(id, photo)`` for every challenge that has a photo, in the file's order."""
    return [(c["id"], c["photo"]) for c in content.get("challenges", []) if c.get("photo")]


def check_photo(challenge_id: str, photo: dict) -> None:
    """Raise PhotoError if a photo entry is missing what its source needs, or its credit or licence."""
    source = photo.get("source")
    if source not in SOURCES:
        raise PhotoError(f"{challenge_id}: unknown photo source {source!r} (expected one of {', '.join(SOURCES)})")
    needed = {"ourhike-r2": "key", "nynjtc.org": "url", "wikimedia": "page"}[source]
    for name in (needed, "credit", "licence"):
        if not str(photo.get(name) or "").strip():
            raise PhotoError(f"{challenge_id}: a {source} photo needs {name!r}")
    if "crop" in photo and not is_crop(photo["crop"]):
        raise PhotoError(
            f"{challenge_id}: 'crop' must be [left, top, right, bottom] as fractions of the image, "
            f"0 <= left < right <= 1 and 0 <= top < bottom <= 1; got {photo['crop']!r}"
        )


def is_crop(crop: object) -> bool:
    """True for ``[left, top, right, bottom]``: four fractions of the image's width and height, a box inside it.

    A crop picks the part of a photo its subject is in, where the centre would cut it off (a hand holding a map at
    one side of the frame). The 4:3 box is then taken from the centre of that part, so a crop need not be 4:3."""
    if not isinstance(crop, list) or len(crop) != 4:
        return False
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in crop):
        return False
    left, top, right, bottom = crop
    return 0 <= left < right <= 1 and 0 <= top < bottom <= 1


def region_box(width: int, height: int, crop: list[float]) -> tuple[int, int, int, int]:
    """``crop``'s fractions as a pixel box in a width x height image, at least one pixel each way."""
    left, top = round(crop[0] * width), round(crop[1] * height)
    right, bottom = max(left + 1, round(crop[2] * width)), max(top + 1, round(crop[3] * height))
    return left, top, min(right, width), min(bottom, height)


def r2_url(key: str, r2_base: str = R2_BASE) -> str:
    return f"{r2_base.rstrip('/')}/{urllib.parse.quote(key.lstrip('/'))}"


def commons_title(page_url: str) -> str:
    """``File:Name.jpg`` from a Commons page URL, either ``/wiki/File:Name.jpg`` or ``?title=File:Name.jpg``."""
    parts = urllib.parse.urlsplit(page_url)
    title = ""
    if parts.path.startswith("/wiki/"):
        title = urllib.parse.unquote(parts.path[len("/wiki/") :])
    else:
        title = urllib.parse.parse_qs(parts.query).get("title", [""])[0]
    title = title.replace("_", " ").strip()
    if not title.lower().startswith("file:"):
        raise PhotoError(f"{page_url} is not a Commons File: page")
    return title


def commons_api_url(title: str, width: int = COMMONS_WIDTH) -> str:
    params = {
        "action": "query",
        "titles": title,
        "prop": "imageinfo",
        "iiprop": "url|size|mime",
        "iiurlwidth": str(width),
        "format": "json",
        "formatversion": "2",
    }
    return f"{COMMONS_API}?{urllib.parse.urlencode(params)}"


def commons_file_url(answer: dict) -> str:
    """The image URL in a Commons ``imageinfo`` answer: the thumbnail asked for, else the original file."""
    pages = (answer.get("query") or {}).get("pages") or []
    if isinstance(pages, dict):  # formatversion=1 keys pages by id
        pages = list(pages.values())
    for page in pages:
        if page.get("missing") or page.get("invalid"):
            raise PhotoError(f"Commons has no file {page.get('title')!r}")
        for info in page.get("imageinfo") or []:
            url = info.get("thumburl") or info.get("url")
            if url:
                return url
    raise PhotoError("the Commons answer carries no image URL")


def source_page(photo: dict, r2_base: str = R2_BASE) -> str:
    """Where a person can see the original photo, for credits.json."""
    source = photo["source"]
    if source == "ourhike-r2":
        return r2_url(photo["key"], r2_base)
    if source == "nynjtc.org":
        return photo["url"]
    return photo["page"]


def credit_for(photo: dict, r2_base: str = R2_BASE) -> dict:
    credit = {"credit": photo["credit"], "licence": photo["licence"], "source_url": source_page(photo, r2_base)}
    if "crop" in photo:
        credit["crop"] = photo["crop"]
    return credit


def _made_from(source_url: str, crop: object) -> str:
    """One string for "these files were made from this source with this crop", so a changed crop counts as a
    changed source and the photo is made again."""
    if not is_crop(crop):
        return source_url
    return f"{source_url}#crop={','.join(f'{v:g}' for v in crop)}"


def made_from(photo: dict, r2_base: str = R2_BASE) -> str:
    """What a photo's files are made from now, by challenges.json: its source and its crop."""
    return _made_from(source_page(photo, r2_base), photo.get("crop"))


def crop_box(width: int, height: int, aspect: tuple[int, int] = ASPECT) -> tuple[int, int, int, int]:
    """The largest ``aspect`` box centred in a width x height image, as (left, top, right, bottom)."""
    if width <= 0 or height <= 0:
        raise PhotoError(f"an image of {width}x{height} has nothing to crop")
    aw, ah = aspect
    if width * ah > height * aw:  # wider than the aspect: keep the full height
        crop_w, crop_h = round(height * aw / ah), height
    else:  # taller (or exact): keep the full width
        crop_w, crop_h = width, round(width * ah / aw)
    left = (width - crop_w) // 2
    top = (height - crop_h) // 2
    return left, top, left + crop_w, top + crop_h


@dataclass(frozen=True)
class Rendered:
    large: bytes
    small: bytes
    source_size: tuple[int, int]
    crop_size: tuple[int, int]

    @property
    def upscaled(self) -> bool:
        return self.crop_size[0] < LARGE[0] or self.crop_size[1] < LARGE[1]

    @property
    def enlargement(self) -> float:
        """How many times the 4:3 crop was stretched to reach 800 px wide; 1 or less means it was not."""
        return LARGE[0] / self.crop_size[0]


def _flatten(image: Image.Image) -> Image.Image:
    """RGB, with any transparency laid on white rather than on whatever colour the hidden pixels happen to hold."""
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return image.convert("RGB")


def _jpeg(image: Image.Image, icc_profile: bytes | None) -> bytes:
    """The image as a JPEG carrying only its pixels and its colour profile.

    No ``exif=`` argument, so camera EXIF, GPS included, is not carried over. ``image.info`` is emptied first because
    Pillow 12 copies some of it into the file unasked: measured 2026-12-11 with Pillow 12.3.0, a source JPEG's
    comment survived crop, resize and save into the output until this line was added.
    """
    out = io.BytesIO()
    options = {"quality": JPEG_QUALITY, "optimize": True, "progressive": True}
    if icc_profile:
        options["icc_profile"] = icc_profile
    image.info = {}
    image.save(out, "JPEG", **options)
    return out.getvalue()


def render_photo(data: bytes, crop: list[float] | None = None) -> Rendered:
    """The 800x600 and 400x300 JPEGs for one downloaded image, turned upright first if its EXIF says so, and cut to
    ``crop`` (fractions of the upright image; see is_crop) before the 4:3 centre crop."""
    try:
        with Image.open(io.BytesIO(data), formats=IMAGE_FORMATS) as opened:
            opened.load()
            icc_profile = opened.info.get("icc_profile")
            upright = ImageOps.exif_transpose(opened)
    except (OSError, ValueError, Image.DecompressionBombError) as err:
        raise PhotoError(f"not an image Pillow can read as {', '.join(IMAGE_FORMATS)}: {err}") from err
    image = _flatten(upright)
    source_size = image.size
    if crop is not None:
        image = image.crop(region_box(*image.size, crop))
    box = crop_box(*image.size)
    cropped = image.crop(box)
    large = cropped.resize(LARGE, Image.Resampling.LANCZOS)
    small = cropped.resize(SMALL, Image.Resampling.LANCZOS)
    return Rendered(
        large=_jpeg(large, icc_profile),
        small=_jpeg(small, icc_profile),
        source_size=source_size,
        crop_size=cropped.size,
    )


# --- fetching --------------------------------------------------------------------------------------------------


def site_of(url: str) -> str:
    """The last two labels of the host: upload.wikimedia.org and commons.wikimedia.org are one site, wikimedia.org."""
    host = urllib.parse.urlsplit(url).hostname or ""
    return ".".join(host.split(".")[-2:])


def retry_after_seconds(value: str | None, now: float | None = None) -> float | None:
    """Seconds to wait from a Retry-After header, given either as seconds or as an HTTP date; None if unreadable."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, when.timestamp() - (time.time() if now is None else now))


@dataclass
class PoliteGetter:
    """GET with a User-Agent, a minimum gap between requests to one site, a size cap, and a short wait on 429/503.

    ``opener``, ``clock`` and ``sleep`` are arguments so the tests can run it with no network and no real waiting.
    """

    user_agent: str = USER_AGENT
    interval_s: float = 1.0
    timeout_s: float = 60.0
    max_bytes: int = MAX_BYTES
    opener: Callable = urllib.request.urlopen
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    _last: dict[str, float] = field(default_factory=dict)

    def _wait_turn(self, site: str) -> None:
        last = self._last.get(site)
        if last is not None:
            gap = self.clock() - last
            if gap < self.interval_s:
                self.sleep(self.interval_s - gap)
        self._last[site] = self.clock()

    def __call__(self, url: str) -> bytes:
        if urllib.parse.urlsplit(url).scheme != "https":
            raise PhotoError(f"refusing a non-https URL: {url}")
        site = site_of(url)
        for attempt in range(RETRIES + 1):
            self._wait_turn(site)
            request = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
            try:
                with self.opener(request, timeout=self.timeout_s) as response:
                    # urllib follows a redirect from https to plain http without a word; the check above sees only
                    # the URL asked for, so the URL answered from is checked too.
                    final = response.geturl() if hasattr(response, "geturl") else url
                    if urllib.parse.urlsplit(final).scheme != "https":
                        raise PhotoError(f"{url} redirected to a non-https URL: {final}")
                    data = response.read(self.max_bytes + 1)
            except urllib.error.HTTPError as err:
                wait = retry_after_seconds(err.headers.get("Retry-After") if err.headers else None)
                if err.code in (429, 503) and attempt < RETRIES and wait is not None and wait <= MAX_RETRY_WAIT_S:
                    self.sleep(wait)
                    continue
                raise PhotoError(f"HTTP {err.code} from {url}") from err
            if len(data) > self.max_bytes:
                raise PhotoError(f"{url} is larger than {self.max_bytes:,} bytes")
            return data
        raise PhotoError(f"{url} kept answering 429/503")  # pragma: no cover - the loop returns or raises first


Get = Callable[[str], bytes]


def image_url(photo: dict, get: Get, r2_base: str = R2_BASE) -> str:
    """The URL of the image itself; for a Commons page that costs one API request."""
    source = photo["source"]
    if source == "ourhike-r2":
        return r2_url(photo["key"], r2_base)
    if source == "nynjtc.org":
        return photo["url"]
    answer = json.loads(get(commons_api_url(commons_title(photo["page"]))))
    return commons_file_url(answer)


# --- the build -------------------------------------------------------------------------------------------------


@dataclass
class Result:
    written: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    upscaled: dict[str, tuple[int, int]] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)
    credits: dict[str, dict[str, str]] = field(default_factory=dict)


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def previous_sources(credits_path: Path) -> dict[str, str]:
    """``{id: made_from}`` from the credits.json an earlier run wrote: where each photo on disk was fetched from, and
    with which crop (see made_from).
    Empty when there is no such file or it cannot be read, which makes every photo on disk count as unknown."""
    try:
        previous = json.loads(credits_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(previous, dict):
        return {}
    return {
        cid: _made_from(entry["source_url"], entry.get("crop"))
        for cid, entry in previous.items()
        if isinstance(entry, dict) and isinstance(entry.get("source_url"), str)
    }


# What one photo's fetch can raise without stopping the others. http.client.HTTPException is here because urllib
# lets it through unwrapped: InvalidURL for a URL with a space in it, IncompleteRead for a connection cut mid-file.
FETCH_ERRORS = (PhotoError, urllib.error.URLError, http.client.HTTPException, OSError, ValueError)


def build_photos(
    content: dict,
    out_dir: Path,
    get: Get,
    force: bool = False,
    only: Iterable[str] | None = None,
    r2_base: str = R2_BASE,
    log: Callable[[str], None] = lambda _line: None,
) -> Result:
    """Fetch and write every photo that needs it, then credits.json for every photo on disk whose source is known to
    match challenges.json. Never raises per photo: a failure is recorded in ``Result.failed`` and the rest carry on."""
    photos_dir = out_dir / "photos"
    photos_dir.mkdir(parents=True, exist_ok=True)
    wanted = set(only) if only else None
    result = Result()
    entries = photo_challenges(content)
    built_from = previous_sources(out_dir / "credits.json")

    for challenge_id, photo in entries:
        if wanted is not None and challenge_id not in wanted:
            continue
        large = photos_dir / f"{challenge_id}.jpg"
        small = photos_dir / f"{challenge_id}-sm.jpg"
        try:
            check_photo(challenge_id, photo)
        except PhotoError as err:
            result.failed[challenge_id] = str(err)
            log(f"{challenge_id}: FAILED, {err}")
            continue
        same_source = built_from.get(challenge_id) == made_from(photo, r2_base)
        if large.exists() and small.exists() and same_source and not force:
            result.kept.append(challenge_id)
            log(f"{challenge_id}: already on disk (--force fetches it again)")
            continue
        if (large.exists() or small.exists()) and not same_source:
            large.unlink(missing_ok=True)
            small.unlink(missing_ok=True)
            log(f"{challenge_id}: the files on disk are not known to come from its current source; deleted them")
        try:
            rendered = render_photo(get(image_url(photo, get, r2_base)), photo.get("crop"))
        except FETCH_ERRORS as err:
            result.failed[challenge_id] = str(err)
            log(f"{challenge_id}: FAILED, {err}")
            continue
        _write(large, rendered.large)
        _write(small, rendered.small)
        result.written.append(challenge_id)
        size = "x".join(map(str, rendered.source_size))
        if rendered.upscaled:
            result.upscaled[challenge_id] = rendered.crop_size
            crop = "x".join(map(str, rendered.crop_size))
            log(
                f"{challenge_id}: written, but stretched {rendered.enlargement:.1f}x from a {crop} crop of a {size} "
                "original, so it will look soft"
            )
        else:
            log(f"{challenge_id}: written (from {size})")

    for challenge_id, photo in entries:
        if not ((photos_dir / f"{challenge_id}.jpg").exists() and (photos_dir / f"{challenge_id}-sm.jpg").exists()):
            continue
        try:
            check_photo(challenge_id, photo)
        except PhotoError:
            continue
        # A photo outside --only keeps its credit only if the last run fetched it from the source named now.
        if challenge_id in result.written or built_from.get(challenge_id) == made_from(photo, r2_base):
            result.credits[challenge_id] = credit_for(photo, r2_base)
        else:
            log(f"{challenge_id}: on disk from another source, so left out of credits.json; fetch it again")
    _write(out_dir / "credits.json", (json.dumps(result.credits, indent=1, ensure_ascii=False) + "\n").encode())
    return result


# --- command line ----------------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None, get: Get | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--content", type=Path, default=DEFAULT_CONTENT, help="challenges.json to read")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="writes photos/ and credits.json here")
    parser.add_argument("--force", action="store_true", help="fetch photos already on disk again")
    parser.add_argument("--only", nargs="+", metavar="ID", help="only these challenge ids, e.g. H44 W02")
    parser.add_argument("--r2-base", default=R2_BASE, help=f"OurHike's published data (default {R2_BASE})")
    parser.add_argument("--user-agent", default=USER_AGENT, help=f"User-Agent for every request (default {USER_AGENT})")
    parser.add_argument(
        "--interval", type=float, default=1.0, help="seconds between two requests to one site (default 1)"
    )
    args = parser.parse_args(argv)

    try:
        content = json.loads(args.content.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        print(f"build_photos: cannot read {args.content}: {err}", file=sys.stderr)
        return 1
    ids = [cid for cid, _ in photo_challenges(content)]
    repeated = sorted({cid for cid in ids if ids.count(cid) > 1})
    if repeated:
        # Two photos for one id would both be written to <id>.jpg, and credits.json could name the other one's author.
        print(f"build_photos: {args.content} has more than one photo for {', '.join(repeated)}", file=sys.stderr)
        return 1
    if args.only:
        known = {cid for cid, _ in photo_challenges(content)}
        unknown = sorted(set(args.only) - known)
        if unknown:
            print(f"build_photos: no photo in {args.content} for {', '.join(unknown)}", file=sys.stderr)
            return 1
    if get is None:
        get = PoliteGetter(user_agent=args.user_agent, interval_s=args.interval)

    result = build_photos(content, args.out_dir, get, force=args.force, only=args.only, r2_base=args.r2_base, log=print)
    print(
        f"{len(result.written)} written, {len(result.kept)} already on disk, {len(result.failed)} failed; "
        f"credits.json lists {len(result.credits)} photos in {args.out_dir}"
    )
    if result.failed:
        print("Failed: " + ", ".join(sorted(result.failed)), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
