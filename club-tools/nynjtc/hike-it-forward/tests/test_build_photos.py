"""tools/build_photos.py: cropping, rendering, the Commons lookup, polite fetching and the build, on invented images.

Every image here is drawn by Pillow in the test; nothing is downloaded and no photo file is committed.
"""

from __future__ import annotations

import copy
import email.utils
import http.client
import io
import json
import urllib.error

import build_photos as bp
import pytest
from PIL import Image

COMMONS_FILE = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Invented_test_photo.jpg/1280px-x.jpg"


def image_bytes(size=(1600, 1200), colour=(40, 120, 60), fmt="JPEG", mode="RGB", exif=None):
    image = Image.new(mode, size, colour)
    out = io.BytesIO()
    options = {"exif": exif} if exif is not None else {}
    image.save(out, fmt, **options)
    return out.getvalue()


def opened(data):
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def load_content(fixtures):
    return json.loads((fixtures / "challenges.json").read_text(encoding="utf-8"))


# --- cropping and rendering ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("size", "box"),
    [
        ((1600, 1200), (0, 0, 1600, 1200)),  # already 4:3
        ((1920, 1080), (240, 0, 1680, 1080)),  # wider: sides trimmed equally
        ((1000, 1000), (0, 125, 1000, 875)),  # square: top and bottom trimmed equally
        ((600, 1000), (0, 275, 600, 725)),  # portrait
    ],
)
def test_crop_box_is_the_largest_centred_4_by_3(size, box):
    assert bp.crop_box(*size) == box
    left, top, right, bottom = box
    assert (right - left) * 3 == (bottom - top) * 4


def test_crop_box_of_an_empty_image_is_an_error():
    with pytest.raises(bp.PhotoError):
        bp.crop_box(0, 10)


def test_render_photo_writes_800x600_and_400x300_jpegs():
    rendered = bp.render_photo(image_bytes((1920, 1080)))
    large, small = opened(rendered.large), opened(rendered.small)
    assert (large.format, large.size) == ("JPEG", (800, 600))
    assert (small.format, small.size) == ("JPEG", (400, 300))
    assert rendered.source_size == (1920, 1080)
    assert rendered.crop_size == (1440, 1080)
    assert not rendered.upscaled


def test_render_photo_crops_from_the_centre():
    # A wide image: red side bands, green middle. The 4:3 crop must cut the red bands away entirely.
    image = Image.new("RGB", (1600, 900), (200, 0, 0))
    image.paste((0, 160, 0), (200, 0, 1400, 900))
    out = io.BytesIO()
    image.save(out, "PNG")
    large = opened(bp.render_photo(out.getvalue()).large).convert("RGB")
    for x in (2, 400, 797):
        r, g, _ = large.getpixel((x, 300))
        assert g > 120 and r < 40


def test_render_photo_with_a_crop_takes_its_4_by_3_from_that_part_of_the_image():
    # Left third blue, the rest green. Centred, the 4:3 crop of 1600x900 runs x 200..1400 and is mostly green; a crop
    # of the left third keeps only blue.
    image = Image.new("RGB", (1500, 900), (0, 160, 0))
    image.paste((0, 0, 200), (0, 0, 500, 900))
    out = io.BytesIO()
    image.save(out, "PNG")
    large = opened(bp.render_photo(out.getvalue(), [0, 0, 1 / 3, 1]).large).convert("RGB")
    for x, y in ((2, 2), (400, 300), (797, 597)):
        r, g, b = large.getpixel((x, y))
        assert b > 150 and g < 40
    assert bp.render_photo(out.getvalue(), [0, 0, 1 / 3, 1]).source_size == (1500, 900)


@pytest.mark.parametrize(
    "crop",
    [[0, 0, 1], "0,0,1,1", [0.5, 0, 0.5, 1], [0, 0.6, 1, 0.2], [0, 0, 1.2, 1], [-0.1, 0, 1, 1], [0, 0, True, 1]],
)
def test_check_photo_refuses_a_crop_that_is_not_a_box_inside_the_image(crop):
    photo = {"source": "nynjtc.org", "url": "https://x", "credit": "x", "licence": "y", "crop": crop}
    with pytest.raises(bp.PhotoError, match="'crop' must be"):
        bp.check_photo("H99", photo)


def test_region_box_turns_fractions_into_pixels_and_never_an_empty_box():
    assert bp.region_box(1240, 680, [0.05, 0, 0.8, 1]) == (62, 0, 992, 680)
    assert bp.region_box(100, 100, [0.5, 0.5, 0.501, 0.501]) == (50, 50, 51, 51)


def test_render_photo_turns_a_sideways_photo_upright_and_drops_its_exif():
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 degrees clockwise to display
    exif[0x8825] = {2: (41.0, 0.0, 0.0)}  # a GPS block that must not survive
    rendered = bp.render_photo(image_bytes((1200, 1600), exif=exif))  # stored 1200 wide, shown 1600 wide
    assert rendered.source_size == (1600, 1200)
    assert len(opened(rendered.large).getexif()) == 0


def test_render_photo_carries_no_comment_or_xmp_from_the_source_into_either_file():
    """Pillow 12 copies a source JPEG's comment into a saved JPEG unless told not to; XMP can hold GPS too."""
    xmp = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:Description exif:GPSLatitude="41,0.0N"/></x:xmpmeta>'
    source = io.BytesIO()
    Image.new("RGB", (1600, 1200), (40, 120, 60)).save(source, "JPEG", comment=b"invented camera note", xmp=xmp)
    rendered = bp.render_photo(source.getvalue())
    for data in (rendered.large, rendered.small):
        assert b"invented camera note" not in data
        assert b"GPSLatitude" not in data
        assert not {"comment", "xmp", "exif"} & set(opened(data).info)


def test_render_photo_lays_a_transparent_png_on_white():
    rendered = bp.render_photo(image_bytes((800, 600), colour=(0, 0, 0, 0), fmt="PNG", mode="RGBA"))
    r, g, b = opened(rendered.large).convert("RGB").getpixel((400, 300))
    assert min(r, g, b) > 245


def test_render_photo_flags_an_image_too_small_to_fill_800x600_and_says_how_far_it_stretched():
    rendered = bp.render_photo(image_bytes((640, 480)))
    assert rendered.upscaled
    assert rendered.enlargement == pytest.approx(1.25)
    assert opened(rendered.large).size == (800, 600)


def test_a_thin_panorama_is_stretched_by_its_crop_not_its_width():
    # 640x108: the 4:3 crop is 144x108, so reaching 800 px wide stretches it 5.6 times.
    rendered = bp.render_photo(image_bytes((640, 108)))
    assert rendered.crop_size == (144, 108)
    assert rendered.enlargement == pytest.approx(800 / 144)


def test_render_photo_refuses_something_that_is_not_an_image():
    with pytest.raises(bp.PhotoError, match="not an image"):
        bp.render_photo(b"<html>Not found</html>")


# --- the photo entries -----------------------------------------------------------------------------------------


def test_photo_challenges_skips_a_challenge_without_a_photo(fixtures):
    assert [cid for cid, _ in bp.photo_challenges(load_content(fixtures))] == ["H01", "H44", "W02"]


@pytest.mark.parametrize(
    ("photo", "message"),
    [
        ({"source": "flickr", "credit": "x", "licence": "y"}, "unknown photo source"),
        ({"source": "ourhike-r2", "credit": "x", "licence": "y"}, "'key'"),
        ({"source": "nynjtc.org", "url": "https://x", "licence": "y"}, "'credit'"),
        ({"source": "wikimedia", "page": "https://x", "credit": "x", "licence": " "}, "'licence'"),
    ],
)
def test_check_photo_names_what_an_entry_is_missing(photo, message):
    with pytest.raises(bp.PhotoError, match=message):
        bp.check_photo("H99", photo)


def test_credit_for_points_at_where_a_person_can_see_the_original(fixtures):
    photos = dict(bp.photo_challenges(load_content(fixtures)))
    assert bp.credit_for(photos["H01"]) == {
        "credit": "ATC",
        "licence": "© ATC, used with permission",
        "source_url": "https://data.ourhike.org/environments/ua/photos/0000test.jpg",
    }
    assert bp.credit_for(photos["H44"])["source_url"] == photos["H44"]["page"]
    assert bp.credit_for(photos["W02"])["source_url"] == photos["W02"]["url"]


# --- Wikimedia Commons -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "page",
    [
        "https://commons.wikimedia.org/wiki/File:Bear_Mountain_Inn_after_reconstruction.jpg",
        "https://commons.wikimedia.org/wiki/File%3ABear_Mountain_Inn_after_reconstruction.jpg",
        "https://commons.wikimedia.org/w/index.php?title=File:Bear_Mountain_Inn_after_reconstruction.jpg",
    ],
)
def test_commons_title_reads_the_file_name_from_a_page_url(page):
    assert bp.commons_title(page) == "File:Bear Mountain Inn after reconstruction.jpg"


def test_commons_title_refuses_a_page_that_is_not_a_file():
    with pytest.raises(bp.PhotoError):
        bp.commons_title("https://commons.wikimedia.org/wiki/Category:Bear_Mountain")


def test_commons_api_url_asks_imageinfo_for_a_thumbnail_url():
    url = bp.commons_api_url("File:Invented test photo.jpg")
    assert url.startswith("https://commons.wikimedia.org/w/api.php?")
    assert "prop=imageinfo" in url and "iiurlwidth=1280" in url and "titles=File%3AInvented+test+photo.jpg" in url


def test_commons_file_url_prefers_the_thumbnail_and_falls_back_to_the_original():
    page = {
        "title": "File:X.jpg",
        "imageinfo": [{"url": "https://upload.wikimedia.org/o.jpg", "thumburl": "https://t"}],
    }
    assert bp.commons_file_url({"query": {"pages": [page]}}) == "https://t"
    del page["imageinfo"][0]["thumburl"]
    assert bp.commons_file_url({"query": {"pages": [page]}}) == "https://upload.wikimedia.org/o.jpg"
    assert bp.commons_file_url({"query": {"pages": {"123": page}}}) == "https://upload.wikimedia.org/o.jpg"


def test_commons_file_url_for_a_missing_file_says_so():
    with pytest.raises(bp.PhotoError, match="no file"):
        bp.commons_file_url({"query": {"pages": [{"title": "File:Gone.jpg", "missing": True}]}})


# --- polite fetching -------------------------------------------------------------------------------------------


def test_site_of_groups_wikimedias_hosts_into_one_site():
    assert bp.site_of("https://upload.wikimedia.org/a.jpg") == bp.site_of("https://commons.wikimedia.org/w/api.php")
    assert bp.site_of("https://www.nynjtc.org/x.png") == "nynjtc.org"


def test_retry_after_reads_seconds_and_http_dates():
    assert bp.retry_after_seconds("41") == 41.0
    date = email.utils.formatdate(1_000_030, usegmt=True)
    assert bp.retry_after_seconds(date, now=1_000_000) == pytest.approx(30)
    assert bp.retry_after_seconds("soon") is None
    assert bp.retry_after_seconds(None) is None


class FakeResponse:
    def __init__(self, data, final_url=None):
        self.data = data
        self.final_url = final_url

    def geturl(self):
        return self.final_url

    def read(self, limit=-1):
        return self.data if limit < 0 else self.data[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeClock:
    def __init__(self):
        self.now = 100.0
        self.slept = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def getter(answers, clock, **kwargs):
    """A PoliteGetter whose 'network' pops the next answer: bytes, or an HTTPError to raise."""
    requests = []

    def opener(request, timeout):
        requests.append(request)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, FakeResponse):
            return answer
        return FakeResponse(answer, final_url=request.full_url)

    return bp.PoliteGetter(opener=opener, clock=clock.clock, sleep=clock.sleep, **kwargs), requests


def http_error(code, retry_after=None):
    headers = {"Retry-After": retry_after} if retry_after else {}
    return urllib.error.HTTPError("https://commons.wikimedia.org/w/api.php", code, "x", headers, None)


def test_polite_getter_sends_the_user_agent_and_waits_a_second_between_requests_to_one_site():
    clock = FakeClock()
    get, requests = getter([b"a", b"b", b"c"], clock)
    get("https://commons.wikimedia.org/w/api.php?x")
    get("https://upload.wikimedia.org/a.jpg")
    get("https://data.ourhike.org/environments/ua/photos/a.jpg")  # another site: no wait
    assert clock.slept == [1.0]
    assert {r.get_header("User-agent") for r in requests} == {"ourhike-club-tools/0.1"}


def test_polite_getter_waits_out_a_429_and_asks_again():
    clock = FakeClock()
    get, requests = getter([http_error(429, "41"), b"ok"], clock)
    assert get("https://commons.wikimedia.org/w/api.php?x") == b"ok"
    assert 41.0 in clock.slept
    assert len(requests) == 2


def test_polite_getter_gives_up_on_a_wait_longer_than_two_minutes():
    clock = FakeClock()
    get, requests = getter([http_error(429, "3600")], clock)
    with pytest.raises(bp.PhotoError, match="HTTP 429"):
        get("https://commons.wikimedia.org/w/api.php?x")
    assert len(requests) == 1


def test_polite_getter_reports_a_404_without_retrying():
    clock = FakeClock()
    get, requests = getter([http_error(404)], clock)
    with pytest.raises(bp.PhotoError, match="HTTP 404"):
        get("https://www.nynjtc.org/gone.jpg")
    assert len(requests) == 1


def test_polite_getter_refuses_plain_http_and_oversized_answers():
    clock = FakeClock()
    get, _ = getter([b"x" * 11], clock, max_bytes=10)
    with pytest.raises(bp.PhotoError, match="non-https"):
        get("http://www.nynjtc.org/x.jpg")
    with pytest.raises(bp.PhotoError, match="larger than"):
        get("https://www.nynjtc.org/x.jpg")


def test_polite_getter_refuses_an_https_url_that_redirects_to_plain_http():
    clock = FakeClock()
    get, _ = getter([FakeResponse(b"x", final_url="http://www.nynjtc.org/x.jpg")], clock)
    with pytest.raises(bp.PhotoError, match="redirected to a non-https URL"):
        get("https://www.nynjtc.org/x.jpg")


# --- the build -------------------------------------------------------------------------------------------------


class FakeGet:
    """Serves invented images for the fixture's three photos, and the Commons API answer for H44."""

    def __init__(self, fail=(), error=None):
        self.asked = []
        self.fail = set(fail)
        self.error = error
        self.answers = {
            "https://data.ourhike.org/environments/ua/photos/0000test.jpg": image_bytes((1600, 1200)),
            "https://commons.wikimedia.org/w/api.php?": json.dumps(
                {
                    "query": {
                        "pages": [{"title": "File:Invented test photo.jpg", "imageinfo": [{"thumburl": COMMONS_FILE}]}]
                    }
                }
            ).encode(),
            COMMONS_FILE: image_bytes((1280, 853)),
            "https://www.nynjtc.org/wp-content/uploads/2024/09/invented-crew.png": image_bytes((1024, 956), fmt="PNG"),
        }

    def __call__(self, url):
        self.asked.append(url)
        for prefix, answer in self.answers.items():
            if url.startswith(prefix):
                if prefix in self.fail:
                    raise self.error or bp.PhotoError(f"HTTP 404 from {url}")
                return answer
        raise AssertionError(f"unexpected request: {url}")


def test_build_photos_writes_both_sizes_and_a_credit_for_every_photo(fixtures, tmp_path):
    get = FakeGet()
    result = bp.build_photos(load_content(fixtures), tmp_path, get)
    assert sorted(result.written) == ["H01", "H44", "W02"]
    for cid in ("H01", "H44", "W02"):
        assert opened((tmp_path / "photos" / f"{cid}.jpg").read_bytes()).size == (800, 600)
        assert opened((tmp_path / "photos" / f"{cid}-sm.jpg").read_bytes()).size == (400, 300)
    credits = json.loads((tmp_path / "credits.json").read_text(encoding="utf-8"))
    assert sorted(credits) == ["H01", "H44", "W02"]
    assert credits["H44"]["licence"] == "CC BY-SA 3.0"
    assert set(credits["W02"]) == {"credit", "licence", "source_url"}


def test_a_wikimedia_photo_costs_an_api_request_then_the_file(fixtures, tmp_path):
    get = FakeGet()
    bp.build_photos(load_content(fixtures), tmp_path, get, only=["H44"])
    assert len(get.asked) == 2
    assert get.asked[0].startswith("https://commons.wikimedia.org/w/api.php?")
    assert get.asked[1] == COMMONS_FILE


def test_build_photos_leaves_photos_already_on_disk_alone_unless_forced(fixtures, tmp_path):
    content = load_content(fixtures)
    bp.build_photos(content, tmp_path, FakeGet())

    again = FakeGet()
    result = bp.build_photos(content, tmp_path, again)
    assert again.asked == []
    assert sorted(result.kept) == ["H01", "H44", "W02"]
    assert sorted(result.credits) == ["H01", "H44", "W02"]

    forced = FakeGet()
    result = bp.build_photos(content, tmp_path, forced, force=True)
    assert sorted(result.written) == ["H01", "H44", "W02"]
    assert len(forced.asked) == 4


def test_one_photo_failing_does_not_stop_the_others_and_gets_no_credit(fixtures, tmp_path):
    get = FakeGet(fail={"https://www.nynjtc.org/wp-content/uploads/2024/09/invented-crew.png"})
    result = bp.build_photos(load_content(fixtures), tmp_path, get)
    assert sorted(result.written) == ["H01", "H44"]
    assert list(result.failed) == ["W02"]
    assert not (tmp_path / "photos" / "W02.jpg").exists()
    assert sorted(json.loads((tmp_path / "credits.json").read_text(encoding="utf-8"))) == ["H01", "H44"]


def test_build_photos_records_a_photo_that_had_to_be_enlarged(fixtures, tmp_path):
    get = FakeGet()
    get.answers["https://data.ourhike.org/environments/ua/photos/0000test.jpg"] = image_bytes((400, 300))
    result = bp.build_photos(load_content(fixtures), tmp_path, get, only=["H01"])
    assert result.upscaled == {"H01": (400, 300)}


@pytest.mark.parametrize(
    "error",
    [
        http.client.InvalidURL("URL can't contain control characters"),  # what urllib raises for a space in a URL
        http.client.IncompleteRead(b"partial"),  # a connection cut mid-file
        urllib.error.URLError("Name or service not known"),
        TimeoutError("timed out"),
    ],
)
def test_an_error_urllib_lets_through_fails_that_photo_and_not_the_run(fixtures, tmp_path, error):
    get = FakeGet(fail={"https://www.nynjtc.org/wp-content/uploads/2024/09/invented-crew.png"}, error=error)
    result = bp.build_photos(load_content(fixtures), tmp_path, get)
    assert list(result.failed) == ["W02"]
    assert sorted(result.written) == ["H01", "H44"]


def credited(tmp_path):
    return json.loads((tmp_path / "credits.json").read_text(encoding="utf-8"))


def test_a_photo_whose_source_changed_is_fetched_again_without_force_and_credited_to_the_new_one(fixtures, tmp_path):
    content = load_content(fixtures)
    bp.build_photos(content, tmp_path, FakeGet())

    changed = copy.deepcopy(content)
    changed["challenges"][0]["photo"].update(key="photos/0000new.jpg", credit="Another photographer")
    get = FakeGet()
    get.answers["https://data.ourhike.org/environments/ua/photos/0000new.jpg"] = image_bytes((1600, 1200), (9, 9, 9))
    result = bp.build_photos(changed, tmp_path, get)

    assert result.written == ["H01"]
    assert sorted(result.kept) == ["H44", "W02"]
    assert get.asked == ["https://data.ourhike.org/environments/ua/photos/0000new.jpg"]
    assert credited(tmp_path)["H01"]["credit"] == "Another photographer"
    assert opened((tmp_path / "photos" / "H01.jpg").read_bytes()).convert("RGB").getpixel((400, 300))[1] < 30


def test_a_photo_whose_crop_changed_is_made_again_without_force_and_its_crop_is_recorded(fixtures, tmp_path):
    content = load_content(fixtures)
    bp.build_photos(content, tmp_path, FakeGet())

    cropped = copy.deepcopy(content)
    cropped["challenges"][2]["photo"]["crop"] = [0, 0, 0.5, 1]
    result = bp.build_photos(cropped, tmp_path, FakeGet())
    assert result.written == ["W02"]
    assert credited(tmp_path)["W02"]["crop"] == [0, 0, 0.5, 1]
    assert "crop" not in credited(tmp_path)["H01"]

    again = bp.build_photos(cropped, tmp_path, FakeGet())
    assert again.written == [] and "W02" in again.kept


def test_a_changed_source_that_cannot_be_fetched_leaves_no_old_photo_under_the_new_credit(fixtures, tmp_path):
    """Omit rather than mis-credit: the old W02 files are deleted before the new source is tried."""
    content = load_content(fixtures)
    bp.build_photos(content, tmp_path, FakeGet())

    changed = copy.deepcopy(content)
    changed["challenges"][2]["photo"].update(url="https://www.nynjtc.org/moved.png", credit="A volunteer")
    get = FakeGet()
    get.answers["https://www.nynjtc.org/moved.png"] = b""
    get.fail.add("https://www.nynjtc.org/moved.png")
    result = bp.build_photos(changed, tmp_path, get)

    assert list(result.failed) == ["W02"]
    assert not (tmp_path / "photos" / "W02.jpg").exists()
    assert not (tmp_path / "photos" / "W02-sm.jpg").exists()
    assert "W02" not in credited(tmp_path)


def test_with_only_a_photo_left_out_keeps_its_credit_only_if_its_source_is_unchanged(fixtures, tmp_path):
    content = load_content(fixtures)
    bp.build_photos(content, tmp_path, FakeGet())

    changed = copy.deepcopy(content)
    changed["challenges"][2]["photo"]["url"] = "https://www.nynjtc.org/moved.png"
    bp.build_photos(changed, tmp_path, FakeGet(), only=["H01"])
    assert sorted(credited(tmp_path)) == ["H01", "H44"]


def test_photos_on_disk_with_no_credits_json_to_say_where_they_came_from_are_fetched_again(fixtures, tmp_path):
    content = load_content(fixtures)
    bp.build_photos(content, tmp_path, FakeGet())
    (tmp_path / "credits.json").unlink()

    get = FakeGet()
    result = bp.build_photos(content, tmp_path, get)
    assert sorted(result.written) == ["H01", "H44", "W02"]
    assert result.kept == []
    assert sorted(credited(tmp_path)) == ["H01", "H44", "W02"]


def test_previous_sources_reads_nothing_from_a_missing_or_broken_credits_json(tmp_path):
    assert bp.previous_sources(tmp_path / "credits.json") == {}
    (tmp_path / "credits.json").write_text("{not json", encoding="utf-8")
    assert bp.previous_sources(tmp_path / "credits.json") == {}
    (tmp_path / "credits.json").write_text('{"H01": {"source_url": "https://a"}, "H02": "x"}', encoding="utf-8")
    assert bp.previous_sources(tmp_path / "credits.json") == {"H01": "https://a"}
    (tmp_path / "credits.json").write_text('{"H01": {"source_url": "https://a", "crop": [0, 0, 0.5, 1]}}', "utf-8")
    assert bp.previous_sources(tmp_path / "credits.json") == {"H01": "https://a#crop=0,0,0.5,1"}


# --- command line ----------------------------------------------------------------------------------------------


def test_main_builds_into_the_given_folder_and_succeeds(fixtures, tmp_path, capsys):
    code = bp.main(["--content", str(fixtures / "challenges.json"), "--out-dir", str(tmp_path)], get=FakeGet())
    assert code == 0
    assert "3 written, 0 already on disk, 0 failed" in capsys.readouterr().out


def test_main_fails_when_any_photo_failed(fixtures, tmp_path, capsys):
    get = FakeGet(fail={COMMONS_FILE})
    code = bp.main(["--content", str(fixtures / "challenges.json"), "--out-dir", str(tmp_path)], get=get)
    assert code == 1
    assert "H44" in capsys.readouterr().err


def test_main_refuses_an_only_id_that_has_no_photo(fixtures, tmp_path, capsys):
    code = bp.main(
        ["--content", str(fixtures / "challenges.json"), "--out-dir", str(tmp_path), "--only", "W03"], get=FakeGet()
    )
    assert code == 1
    assert "W03" in capsys.readouterr().err


def test_main_refuses_content_with_two_photos_for_one_id(fixtures, tmp_path, capsys):
    content = load_content(fixtures)
    content["challenges"].append(copy.deepcopy(content["challenges"][0]))
    path = tmp_path / "challenges.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    get = FakeGet()
    assert bp.main(["--content", str(path), "--out-dir", str(tmp_path / "out")], get=get) == 1
    assert "more than one photo for H01" in capsys.readouterr().err
    assert get.asked == []


def test_every_photo_in_the_real_content_names_its_source_credit_and_licence(hike_it_forward):
    content = json.loads((hike_it_forward / "content" / "challenges.json").read_text(encoding="utf-8"))
    entries = bp.photo_challenges(content)
    assert entries
    for cid, photo in entries:
        bp.check_photo(cid, photo)
