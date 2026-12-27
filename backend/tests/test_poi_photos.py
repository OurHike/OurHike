"""Community waypoint photos - share, upload, list, withdraw (#576).

S3 is doubled in-process with moto, the same convention as
test_report_photos.py, and what is under test is the same kind of thing:
this app's decisions, not boto3's. The properties most cases below exist to
hold:

  - **The row's identity is the rule.** One photo per person per POI is the
    unique constraint; a re-share replaces rather than refuses, and the
    replacement clears the club's pin because it is a different photograph.
  - **The gallery serves only what is really there.** A share whose bytes
    have not landed is invisible; a dismissed photo is invisible; an
    unconfigured deployment serves an empty gallery, never unsignable URLs.
  - **The caps are the design's, and the twelve roll.** Pins first and
    exempt; beyond the newest twelve unpinned photos, the oldest are
    deleted - row and object - because "at most 15" is a claim about the
    store, not just the screen.
  - **Withdrawal really withdraws.** Row and object both gone, idempotent,
    because the outbox retries and a promise kept twice is still kept.
  - **Masking is a stored fact.** The anonymity window is computed at share
    time and the public credit honours it, per POI_PHOTOS.md's licence
    reasoning.
"""

import threading
from datetime import date, timedelta
from urllib.parse import unquote

import boto3
import pytest
from botocore.exceptions import EndpointConnectionError
from moto import mock_aws
from sqlalchemy import event

from app.config import settings
from app.core import photos as photos_core
from app.core.photos import STORAGE_UNAVAILABLE_DETAIL, legacy_poi_photo_key, poi_photo_key
from app.core.time import utc_now
from app.models.poi_photo import PoiPhoto, PoiPhotoDismissal, PoiPhotoStatus
from app.models.preferences import UserPreferences
from app.models.profile import Role
from app.routers import poi_photos as poi_photos_router
from tests.factories import make_profile
from tests.tokens import auth_headers

_BUCKET = "ourhike-test"
_JPEG = b"\xff\xd8\xff\xe0" + b"pretend jpeg bytes" * 4
_POI = "atc_shelters:abc123"


@pytest.fixture()
def r2(monkeypatch):
    """A configured, empty bucket, with uploads switched on. Same double and
    same reasoning as test_report_photos.py's fixture."""
    with mock_aws():
        monkeypatch.setattr(settings, "r2_photo_endpoint_url", "https://s3.amazonaws.com")
        monkeypatch.setattr(settings, "r2_photo_bucket", _BUCKET)
        monkeypatch.setattr(settings, "r2_photo_access_key_id", "test-key")
        monkeypatch.setattr(settings, "r2_photo_secret_access_key", "test-secret")
        monkeypatch.setattr(settings, "r2_photo_write_enabled", True)
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=_BUCKET)
        yield s3


@pytest.fixture()
def no_cooling_off(monkeypatch):
    """Publish immediately. The cooling-off window (#577) is two hours of a
    shared photo being nobody's but its photographer's; the cases below are
    about everything AFTER that, so they zero it and the dedicated
    cooling-off cases put it back."""
    monkeypatch.setattr(poi_photos_router, "COOLING_OFF_HOURS", 0)


def _hiker(db_session, name="Sawyer"):
    return make_profile(db_session, Role.hiker, display_name=name)


def _share(client, profile, poi=_POI, taken=None):
    payload = {} if taken is None else {"taken": taken}
    return client.post(f"/waypoints/{poi}/photos", json=payload, headers=auth_headers(profile.id))


def _upload(client, profile, poi=_POI, body=_JPEG, content_type="image/jpeg"):
    return client.put(
        f"/waypoints/{poi}/photos/mine",
        content=body,
        headers={**auth_headers(profile.id), "Content-Type": content_type},
    )


def _gallery(client, poi=_POI):
    response = client.get(f"/waypoints/{poi}/photos")
    assert response.status_code == 200
    return response.json()


# --- sharing ---------------------------------------------------------------


def test_share_needs_a_trail_name_to_credit(client, db_session, r2):
    anonymous = make_profile(db_session, Role.hiker)  # no display_name

    response = _share(client, anonymous)

    assert response.status_code == 409
    assert "trail name" in response.json()["detail"]


def test_share_records_attribution_licence_and_capture_month(client, db_session, r2):
    hiker = _hiker(db_session)

    response = _share(client, hiker, taken="2026-06-18")

    assert response.status_code == 201
    body = response.json()
    assert body["attribution"] == "Sawyer"
    assert body["license"] == "CC BY-SA 4.0"
    assert body["taken_month"] == "2026-06"
    assert body["pinned"] is False


def test_a_share_without_bytes_is_not_in_the_gallery(client, db_session, r2):
    hiker = _hiker(db_session)
    _share(client, hiker)

    assert _gallery(client) == []


def test_second_share_replaces_the_first_and_clears_the_pin(client, db_session, r2):
    hiker = _hiker(db_session)
    moderator = make_profile(db_session, Role.club_admin, display_name="Ridge")
    _share(client, hiker, taken="2020-01-10")
    _upload(client, hiker)

    # The club pins it (directly on the row - the pin ACTION is #579's).
    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()
    row.pinned_at = utc_now()
    row.pinned_by = moderator.id
    db_session.commit()

    response = _share(client, hiker, taken="2026-02-20")

    assert response.status_code == 201
    rows = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).all()
    assert len(rows) == 1
    db_session.refresh(rows[0])
    assert rows[0].taken == date(2026, 2, 20)
    assert rows[0].pinned_at is None
    # And the replacement is invisible until ITS bytes land.
    assert _gallery(client) == []


def test_a_capture_date_in_the_future_dates_the_photo_by_its_share(client, db_session, r2):
    """`taken` is a claim the server can check at one end: a photo cannot
    have been taken after it was shared. On the unfixed tree a share claiming
    9999-12-31 came back `taken_month: "9999-12"` and the card printed it."""
    hiker = _hiker(db_session)

    response = _share(client, hiker, taken="9999-12-31")

    assert response.status_code == 201
    assert response.json()["taken_month"] == utc_now().strftime("%Y-%m")
    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()
    assert row.taken is None, "dropped, not clamped - the share month is the one date the server can stand behind"


def test_tomorrow_is_still_a_capture_date_because_the_phone_has_its_own_midnight(client, db_session, r2):
    hiker = _hiker(db_session)
    tomorrow = utc_now().date() + timedelta(days=1)

    response = _share(client, hiker, taken=tomorrow.isoformat())

    assert response.status_code == 201
    assert response.json()["taken_month"] == tomorrow.strftime("%Y-%m")


def test_a_future_capture_date_cannot_hold_the_top_of_the_gallery(client, db_session, r2, no_cooling_off):
    """The window orders by `coalesce(taken, shared_at)`, so an accepted
    9999-12-31 listed first for ever and held one of the twelve slots against
    every later photo. Measured on the unfixed tree: the liar's photo came
    back ahead of one shared after it."""
    liar = _hiker(db_session, name="Liar")
    honest = _hiker(db_session, name="Honest")
    _share(client, liar, taken="9999-12-31")
    _upload(client, liar)
    _share(client, honest)
    _upload(client, honest)

    assert [entry["attribution"] for entry in _gallery(client)] == ["Honest", "Liar"]


# --- uploading -------------------------------------------------------------


def test_upload_before_share_is_refused(client, db_session, r2):
    hiker = _hiker(db_session)

    response = _upload(client, hiker)

    assert response.status_code == 404


def test_upload_checks_the_bytes_not_the_header(client, db_session, r2):
    hiker = _hiker(db_session)
    _share(client, hiker)

    mislabelled = _upload(client, hiker, body=b"not a jpeg at all")
    assert mislabelled.status_code == 415

    wrong_header = _upload(client, hiker, content_type="image/png")
    assert wrong_header.status_code == 415


def test_shared_and_uploaded_photo_is_served_with_a_signed_url(client, db_session, r2, no_cooling_off):
    hiker = _hiker(db_session)
    _share(client, hiker, taken="2026-06-18")
    response = _upload(client, hiker)
    assert response.status_code == 200

    gallery = _gallery(client)
    assert len(gallery) == 1
    entry = gallery[0]
    assert entry["attribution"] == "Sawyer"
    assert entry["taken_month"] == "2026-06"
    assert entry["url"].startswith("http")
    # The object really is under the derived key, byte for byte.
    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()
    stored = r2.get_object(Bucket=_BUCKET, Key=poi_photo_key(_POI, row.id))
    assert stored["Body"].read() == _JPEG


def test_a_photos_signed_url_names_its_row_and_never_its_contributor(client, db_session, r2, no_cooling_off):
    """#1918 item 2: the key is in the URL, so a key naming the account let
    anyone join a photo shared inside the anonymity window to the same
    hiker's credited ones."""
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)
    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()

    [entry] = _gallery(client)

    assert hiker.id not in entry["url"]
    assert row.id in entry["url"]
    assert row.keyed_by_id is True


def _back_onto_the_legacy_key(db_session, r2, hiker):
    """Make an uploaded share look like one uploaded before #1918: its
    bytes at the contributor's key and the row's flag off."""
    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()
    r2.put_object(Bucket=_BUCKET, Key=legacy_poi_photo_key(_POI, hiker.id), Body=_JPEG)
    r2.delete_object(Bucket=_BUCKET, Key=poi_photo_key(_POI, row.id))
    row.keyed_by_id = False
    db_session.commit()
    return row


def test_a_photo_uploaded_before_the_row_id_key_is_still_served_from_where_it_is(client, db_session, r2, no_cooling_off):
    """Nothing moved the bucket's existing objects, so a row with the flag
    off must still sign the key its bytes are really at."""
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)
    _back_onto_the_legacy_key(db_session, r2, hiker)

    [entry] = _gallery(client)

    assert legacy_poi_photo_key(_POI, hiker.id) in unquote(entry["url"])


def test_uploading_again_moves_a_legacy_photo_off_the_contributors_key(client, db_session, r2, no_cooling_off):
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)
    row = _back_onto_the_legacy_key(db_session, r2, hiker)

    assert _upload(client, hiker).status_code == 200

    listed = r2.list_objects_v2(Bucket=_BUCKET, Prefix=f"poi-photos/{_POI}/")
    keys = {obj["Key"] for obj in listed.get("Contents", [])}
    assert keys == {poi_photo_key(_POI, row.id)}
    db_session.refresh(row)
    assert row.keyed_by_id is True
    [entry] = _gallery(client)
    assert hiker.id not in entry["url"]


def test_sharing_again_before_uploading_still_takes_the_legacy_object_out(client, db_session, r2, no_cooling_off):
    """The app's own order: POST the share, then PUT its bytes. The POST
    clears `uploaded_at`, and the upload used to read that as "nothing at the
    old key", so the old photo stayed in the bucket under the hiker's account
    id, past the withdrawal that promises OurHike stops holding it."""
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)
    row = _back_onto_the_legacy_key(db_session, r2, hiker)

    _share(client, hiker)
    assert _upload(client, hiker, body=_JPEG + b"different bytes").status_code == 200

    listed = r2.list_objects_v2(Bucket=_BUCKET, Prefix=f"poi-photos/{_POI}/")
    assert {obj["Key"] for obj in listed.get("Contents", [])} == {poi_photo_key(_POI, row.id)}


def test_withdrawing_a_legacy_photo_takes_its_object_out(client, db_session, r2, no_cooling_off):
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)
    _back_onto_the_legacy_key(db_session, r2, hiker)

    assert client.delete(f"/waypoints/{_POI}/photos/mine", headers=auth_headers(hiker.id)).status_code == 204

    assert "Contents" not in r2.list_objects_v2(Bucket=_BUCKET, Prefix=f"poi-photos/{_POI}/")


def test_replacing_a_pinned_legacy_photo_clears_the_pin_and_moves_the_photo(client, db_session, r2, no_cooling_off):
    """#1918 items 1 and 2 on one row. The new bytes land beside the legacy
    object instead of over it, and the pin still has to go: the gallery now
    serves a photograph no moderator has seen."""
    moderator = _moderator(db_session)
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)
    row = _back_onto_the_legacy_key(db_session, r2, hiker)
    client.post(f"/moderation/poi-photos/{row.id}/pin", headers=auth_headers(moderator.id))
    db_session.refresh(row)
    assert row.pinned_at is not None

    assert _upload(client, hiker, body=_JPEG + b"different bytes").status_code == 200

    db_session.refresh(row)
    assert (row.pinned_at, row.pinned_by, row.reviewed_at, row.reviewed_by) == (None, None, None, None)
    assert row.keyed_by_id is True
    listed = r2.list_objects_v2(Bucket=_BUCKET, Prefix=f"poi-photos/{_POI}/")
    assert {obj["Key"] for obj in listed.get("Contents", [])} == {poi_photo_key(_POI, row.id)}


def test_gallery_is_empty_where_storage_is_not_configured(client, db_session, r2, no_cooling_off, monkeypatch):
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)

    monkeypatch.setattr(settings, "r2_photo_endpoint_url", None)

    assert _gallery(client) == []


def test_a_dismissed_photo_is_not_served(client, db_session, r2, no_cooling_off):
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)

    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()
    row.status = PoiPhotoStatus.dismissed
    db_session.commit()

    assert _gallery(client) == []


def test_poi_id_that_could_escape_the_key_is_refused(client, db_session, r2):
    hiker = _hiker(db_session)

    response = client.post("/waypoints/..%2Freports/photos", json={}, headers=auth_headers(hiker.id))

    assert response.status_code == 404


# --- the caps --------------------------------------------------------------


def test_the_rolling_window_evicts_the_oldest_beyond_twelve(client, db_session, r2, no_cooling_off):
    # Thirteen hikers photograph one shelter, oldest capture date first.
    hikers = [_hiker(db_session, name=f"Hiker {n}") for n in range(13)]
    for n, hiker in enumerate(hikers):
        _share(client, hiker, taken=(date(2026, 1, 1) + timedelta(days=n)).isoformat())
        assert _upload(client, hiker).status_code == 200

    gallery = _gallery(client)
    assert len(gallery) == 12
    months = {entry["attribution"] for entry in gallery}
    assert "Hiker 0" not in months  # the oldest rolled out

    # Rolled out of the STORE, not just the screen: row and object both gone.
    assert db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hikers[0].id).one_or_none() is None
    listed = r2.list_objects_v2(Bucket=_BUCKET, Prefix=f"poi-photos/{_POI}/")
    keys = {obj["Key"] for obj in listed.get("Contents", [])}
    assert not any(hikers[0].id in key for key in keys)
    assert len(keys) == 12


def test_pins_are_exempt_from_the_window_and_served_first(client, db_session, r2, no_cooling_off):
    moderator = make_profile(db_session, Role.club_admin, display_name="Ridge")
    pinned_hiker = _hiker(db_session, name="Pinned")
    _share(client, pinned_hiker, taken="2019-05-05")  # older than everything below
    _upload(client, pinned_hiker)
    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=pinned_hiker.id).one()
    row.pinned_at = utc_now()
    row.pinned_by = moderator.id
    db_session.commit()

    hikers = [_hiker(db_session, name=f"Hiker {n}") for n in range(13)]
    for n, hiker in enumerate(hikers):
        _share(client, hiker, taken=(date(2026, 1, 1) + timedelta(days=n)).isoformat())
        _upload(client, hiker)

    gallery = _gallery(client)
    # The pin survives thirteen fresher photos and leads the gallery.
    assert gallery[0]["attribution"] == "Pinned"
    assert gallery[0]["pinned"] is True
    assert len(gallery) == 13  # 1 pinned + the rolling 12


# --- the anonymity window --------------------------------------------------


def test_the_window_masks_the_credit_and_is_stored_with_the_photo(client, db_session, r2, no_cooling_off):
    hiker = _hiker(db_session)
    db_session.add(UserPreferences(profile_id=hiker.id, data={"anonymity_window_days": 7}))
    db_session.commit()

    _share(client, hiker)
    _upload(client, hiker)

    gallery = _gallery(client)
    assert gallery[0]["attribution"] is None
    # The request is recorded with the photo - the licence-compliance fact
    # POI_PHOTOS.md requires - not evaluated against live preferences.
    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()
    assert row.masked_until is not None
    assert row.attribution_name == "Sawyer"


def test_no_window_means_the_credit_shows(client, db_session, r2, no_cooling_off):
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)

    assert _gallery(client)[0]["attribution"] == "Sawyer"


def test_a_stored_true_is_not_a_one_day_window(client, db_session, r2, no_cooling_off):
    # `isinstance(True, int)` holds, so a bool in the blob used to read as one
    # day (#1545). A bool is not a count of days; it gets the unset answer.
    hiker = _hiker(db_session)
    db_session.add(UserPreferences(profile_id=hiker.id, data={"anonymity_window_days": True}))
    db_session.commit()

    _share(client, hiker)
    _upload(client, hiker)

    assert _gallery(client)[0]["attribution"] == "Sawyer"
    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()
    assert row.masked_until is None


def test_an_absurd_window_is_clamped_rather_than_crashing_the_share(client, db_session, r2, no_cooling_off):
    """A stored `anonymity_window_days` of 10**9 raised OverflowError out of
    `timedelta` and answered the share with a 500 on the unfixed tree (the
    schema stores the int unbounded - MAX_ANONYMITY_WINDOW_DAYS says why the
    bound lives on the read side). Clamped, the share lands and the name is
    withheld for the longest window this surface honours."""
    hiker = _hiker(db_session)
    db_session.add(UserPreferences(profile_id=hiker.id, data={"anonymity_window_days": 10**9}))
    db_session.commit()

    response = _share(client, hiker)

    assert response.status_code == 201
    _upload(client, hiker)
    assert _gallery(client)[0]["attribution"] is None
    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()
    ceiling = utc_now() + timedelta(days=poi_photos_router.MAX_ANONYMITY_WINDOW_DAYS)
    assert timedelta(0) <= ceiling - row.masked_until < timedelta(minutes=5)


# --- withdrawal ------------------------------------------------------------


def test_withdrawal_removes_the_row_and_the_object_and_is_idempotent(client, db_session, r2, no_cooling_off):
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)
    assert len(_gallery(client)) == 1

    first = client.delete(f"/waypoints/{_POI}/photos/mine", headers=auth_headers(hiker.id))
    assert first.status_code == 204

    assert _gallery(client) == []
    assert db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one_or_none() is None
    listed = r2.list_objects_v2(Bucket=_BUCKET, Prefix=f"poi-photos/{_POI}/")
    assert listed.get("KeyCount", 0) == 0

    # The outbox retries; a wish already granted is granted again quietly.
    second = client.delete(f"/waypoints/{_POI}/photos/mine", headers=auth_headers(hiker.id))
    assert second.status_code == 204


def test_withdrawing_someone_elses_photo_is_impossible_by_construction(client, db_session, r2, no_cooling_off):
    owner = _hiker(db_session, name="Owner")
    other = _hiker(db_session, name="Other")
    _share(client, owner)
    _upload(client, owner)

    # `/mine` scopes the delete to the CALLER's row; the other hiker's
    # "withdrawal" deletes their own (absent) photo and touches nothing.
    response = client.delete(f"/waypoints/{_POI}/photos/mine", headers=auth_headers(other.id))
    assert response.status_code == 204
    assert len(_gallery(client)) == 1


# --- the cooling-off window (#577) ------------------------------------------


def _backdate_upload(db_session, hiker, hours=3):
    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()
    row.uploaded_at = row.uploaded_at - timedelta(hours=hours)
    db_session.commit()


def test_a_fresh_upload_waits_out_the_cooling_off_window(client, db_session, r2):
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)

    # Uploaded, live, unflagged - and not public yet. Inside the window a
    # withdrawal is a true undo, which is only true if nobody could see it.
    assert _gallery(client) == []

    _backdate_upload(db_session, hiker)
    assert len(_gallery(client)) == 1


def test_withdrawal_inside_the_window_leaves_nothing(client, db_session, r2):
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)

    response = client.delete(f"/waypoints/{_POI}/photos/mine", headers=auth_headers(hiker.id))

    assert response.status_code == 204
    assert db_session.query(PoiPhoto).count() == 0
    listed = r2.list_objects_v2(Bucket=_BUCKET, Prefix="poi-photos/")
    assert listed.get("KeyCount", 0) == 0


# --- the nudity hold and the flag (#837's narrow consequence) ---------------


def _moderator(db_session, name="Ridge"):
    return make_profile(db_session, Role.club_admin, display_name=name)


def test_a_nudity_flag_holds_the_photo_until_one_human_glance(client, db_session, r2, no_cooling_off):
    hiker = _hiker(db_session)
    moderator = _moderator(db_session)
    response = client.post(f"/waypoints/{_POI}/photos", json={"flagged": "nudity"}, headers=auth_headers(hiker.id))
    assert response.status_code == 201
    _upload(client, hiker)

    # Held: live, uploaded, and not in the gallery.
    assert _gallery(client) == []

    # The queue sees it, held and first.
    queue = client.get("/moderation/poi-photos", headers=auth_headers(moderator.id)).json()
    assert queue[0]["held"] is True
    assert queue[0]["flagged"] == "nudity"

    # One human glance releases it.
    review = client.post(f"/moderation/poi-photos/{queue[0]['id']}/review", headers=auth_headers(moderator.id))
    assert review.status_code == 200
    assert len(_gallery(client)) == 1


def test_a_faces_flag_is_friction_not_a_hold(client, db_session, r2, no_cooling_off):
    hiker = _hiker(db_session)
    client.post(f"/waypoints/{_POI}/photos", json={"flagged": "faces"}, headers=auth_headers(hiker.id))
    _upload(client, hiker)

    assert len(_gallery(client)) == 1


def test_a_held_photo_neither_fills_nor_falls_out_of_the_window(client, db_session, r2, no_cooling_off):
    held_hiker = _hiker(db_session, name="Held")
    client.post(
        f"/waypoints/{_POI}/photos",
        json={"flagged": "nudity", "taken": "2019-01-01"},
        headers=auth_headers(held_hiker.id),
    )
    _upload(client, held_hiker)

    hikers = [_hiker(db_session, name=f"Hiker {n}") for n in range(12)]
    for n, hiker in enumerate(hikers):
        _share(client, hiker, taken=(date(2026, 1, 1) + timedelta(days=n)).isoformat())
        _upload(client, hiker)

    # Twelve visible, and the held photo - oldest of all - was not evicted:
    # it is a queue item waiting on a person, not a gallery slot.
    assert len(_gallery(client)) == 12
    assert db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=held_hiker.id).one_or_none() is not None


# --- reporting a photo (#579) ----------------------------------------------


def test_reporting_surfaces_a_photo_and_person_sorts_first(client, db_session, r2, no_cooling_off):
    moderator = _moderator(db_session)
    first = _hiker(db_session, name="First")
    second = _hiker(db_session, name="Second")
    _share(client, first, taken="2026-03-01")
    _upload(client, first)
    _share(client, second, poi="atc_shelters:other", taken="2026-04-01")
    _upload(client, second, poi="atc_shelters:other")

    gallery = _gallery(client)
    reporter = _hiker(db_session, name="Reporter")
    reported = client.post(
        f"/waypoints/{_POI}/photos/{gallery[0]['id']}/report",
        json={"reason": "person"},
        headers=auth_headers(reporter.id),
    )
    assert reported.status_code == 204

    queue = client.get("/moderation/poi-photos", headers=auth_headers(moderator.id)).json()
    assert queue[0]["reported_reason"] == "person"
    # Reported but not held: the photo stays on the card until a person has
    # looked - the report sheet says so to the reporter's face.
    assert len(_gallery(client)) == 1


def test_the_same_account_reporting_again_after_a_review_does_not_resurface_the_photo(client, db_session, r2, no_cooling_off):
    """#1762: the reviewed photo stays reviewed when its reporter repeats the report."""
    moderator = _moderator(db_session)
    sharer = _hiker(db_session, name="Sharer")
    reporter = _hiker(db_session, name="Reporter")
    other = _hiker(db_session, name="Other")
    _share(client, sharer, taken="2026-03-01")
    _upload(client, sharer)
    photo_id = _gallery(client)[0]["id"]
    report = f"/waypoints/{_POI}/photos/{photo_id}/report"

    assert client.post(report, json={"reason": "person"}, headers=auth_headers(reporter.id)).status_code == 204
    reviewed = client.post(f"/moderation/poi-photos/{photo_id}/review", headers=auth_headers(moderator.id))
    assert reviewed.status_code == 200

    assert client.post(report, json={"reason": "person"}, headers=auth_headers(reporter.id)).status_code == 204
    row = db_session.query(PoiPhoto).filter_by(id=photo_id).one()
    db_session.refresh(row)
    assert row.reviewed_at is not None and row.reviewed_by == moderator.id

    # A different account is new eyes: it still puts the photo back in front of a person.
    assert client.post(report, json={"reason": "person"}, headers=auth_headers(other.id)).status_code == 204
    db_session.refresh(row)
    assert row.reviewed_at is None and row.reported_by == other.id


def test_reporting_a_missing_photo_is_a_404(client, db_session, r2):
    reporter = _hiker(db_session)
    response = client.post(
        f"/waypoints/{_POI}/photos/no-such-id/report",
        json={"reason": "other"},
        headers=auth_headers(reporter.id),
    )
    assert response.status_code == 404


# --- the moderator's verbs (#579) ------------------------------------------


def test_pin_enforces_the_cap_with_the_collision_spelled_out(client, db_session, r2, no_cooling_off):
    moderator = _moderator(db_session)
    hikers = [_hiker(db_session, name=f"Hiker {n}") for n in range(4)]
    ids = []
    for n, hiker in enumerate(hikers):
        _share(client, hiker, taken=(date(2026, 1, 1) + timedelta(days=n)).isoformat())
        _upload(client, hiker)
    for entry in _gallery(client):
        ids.append(entry["id"])

    for photo_id in ids[:3]:
        assert client.post(f"/moderation/poi-photos/{photo_id}/pin", headers=auth_headers(moderator.id)).status_code == 200

    fourth = client.post(f"/moderation/poi-photos/{ids[3]}/pin", headers=auth_headers(moderator.id))
    assert fourth.status_code == 409
    assert "three pins" in fourth.json()["detail"] or "3 pins" in fourth.json()["detail"]

    # Unpin one and the fourth pin goes through.
    assert client.post(f"/moderation/poi-photos/{ids[0]}/unpin", headers=auth_headers(moderator.id)).status_code == 200
    assert client.post(f"/moderation/poi-photos/{ids[3]}/pin", headers=auth_headers(moderator.id)).status_code == 200


def test_pinning_is_the_human_glance(client, db_session, r2, no_cooling_off):
    moderator = _moderator(db_session)
    hiker = _hiker(db_session)
    client.post(f"/waypoints/{_POI}/photos", json={"flagged": "nudity"}, headers=auth_headers(hiker.id))
    _upload(client, hiker)
    assert _gallery(client) == []

    queue = client.get("/moderation/poi-photos", headers=auth_headers(moderator.id)).json()
    pinned = client.post(f"/moderation/poi-photos/{queue[0]['id']}/pin", headers=auth_headers(moderator.id))
    assert pinned.status_code == 200
    assert pinned.json()["held"] is False

    gallery = _gallery(client)
    assert len(gallery) == 1
    assert gallery[0]["pinned"] is True


def test_new_bytes_under_a_pin_clear_the_pin_and_the_glance(client, db_session, r2, no_cooling_off):
    """#1918 item 1: `PUT .../photos/mine` replaced the bytes under a
    moderator's pin, and the pin stayed. Here the pin is also the human
    glance that released a nudity-flagged photo, so keeping it would serve
    unseen bytes publicly. New bytes clear both, and the photo is held again."""
    moderator = _moderator(db_session)
    hiker = _hiker(db_session)
    client.post(f"/waypoints/{_POI}/photos", json={"flagged": "nudity"}, headers=auth_headers(hiker.id))
    _upload(client, hiker)
    queue = client.get("/moderation/poi-photos", headers=auth_headers(moderator.id)).json()
    client.post(f"/moderation/poi-photos/{queue[0]['id']}/pin", headers=auth_headers(moderator.id))
    assert _gallery(client)[0]["pinned"] is True

    assert _upload(client, hiker, body=_JPEG + b"different bytes").status_code == 200

    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()
    db_session.refresh(row)
    assert (row.pinned_at, row.pinned_by, row.reviewed_at, row.reviewed_by) == (None, None, None, None)
    assert _gallery(client) == []


def test_a_glance_before_a_shares_bytes_arrive_does_not_release_them(client, db_session, r2, no_cooling_off):
    """The app shares again before it uploads, and a moderator can press
    "Leave it in the twelve" in between, on a queue page drawn before the
    second share. That glance was at the first picture."""
    moderator = _moderator(db_session)
    hiker = _hiker(db_session)
    flagged = {"json": {"flagged": "nudity"}, "headers": auth_headers(hiker.id)}
    client.post(f"/waypoints/{_POI}/photos", **flagged)
    _upload(client, hiker)
    [on_the_page] = client.get("/moderation/poi-photos", headers=auth_headers(moderator.id)).json()

    client.post(f"/waypoints/{_POI}/photos", **flagged)
    glance = client.post(f"/moderation/poi-photos/{on_the_page['id']}/review", headers=auth_headers(moderator.id))
    uploaded = _upload(client, hiker, body=_JPEG + b"different bytes")

    assert (glance.status_code, uploaded.status_code) == (200, 200)
    assert _gallery(client) == []


def test_the_first_bytes_of_an_unflagged_share_need_no_glance(client, db_session, r2, no_cooling_off):
    hiker = _hiker(db_session)
    _share(client, hiker)

    assert _upload(client, hiker).status_code == 200

    assert len(_gallery(client)) == 1


def test_dismiss_takes_the_photo_down_and_deletes_the_bytes(client, db_session, r2, no_cooling_off):
    moderator = _moderator(db_session)
    hiker = _hiker(db_session)
    _share(client, hiker)
    _upload(client, hiker)
    photo_id = _gallery(client)[0]["id"]

    dismissed = client.post(f"/moderation/poi-photos/{photo_id}/dismiss", headers=auth_headers(moderator.id))
    assert dismissed.status_code == 200

    assert _gallery(client) == []
    # The row remains as the moderation trail; the object does not.
    row = db_session.query(PoiPhoto).filter_by(id=photo_id).one()
    db_session.refresh(row)
    assert row.status == PoiPhotoStatus.dismissed
    assert row.dismissed_by == moderator.id
    listed = r2.list_objects_v2(Bucket=_BUCKET, Prefix="poi-photos/")
    assert listed.get("KeyCount", 0) == 0


def test_the_photo_queue_is_for_moderators_only(client, db_session, r2):
    hiker = _hiker(db_session)
    response = client.get("/moderation/poi-photos", headers=auth_headers(hiker.id))
    assert response.status_code == 403


def test_replacement_resets_the_moderation_state(client, db_session, r2, no_cooling_off):
    hiker = _hiker(db_session)
    reporter = _hiker(db_session, name="Reporter")
    _share(client, hiker)
    _upload(client, hiker)
    photo_id = _gallery(client)[0]["id"]
    client.post(
        f"/waypoints/{_POI}/photos/{photo_id}/report",
        json={"reason": "other"},
        headers=auth_headers(reporter.id),
    )

    # A re-share is a different photograph: the report against the old one
    # does not carry, and the new flag is whatever THIS photo's check found.
    client.post(f"/waypoints/{_POI}/photos", json={}, headers=auth_headers(hiker.id))
    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()
    db_session.refresh(row)
    assert row.reported_at is None
    assert row.reported_reason is None
    assert row.flagged is None


# --- what the sharer is told when R2 itself is the problem ------------------


class _UnreachableR2:
    """Every write fails the way an unreachable R2 fails: with the endpoint
    URL - account id, bucket, key - in the message. test_report_photos.py
    has the measurement; this is the same `store_photo_object`, reached
    from the waypoint upload."""

    def put_object(self, **_kwargs):
        raise EndpointConnectionError(
            endpoint_url="https://0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com/ourhike-photos"
        )


def test_an_upload_that_cannot_reach_the_bucket_does_not_say_where_it_is(client, db_session, r2, monkeypatch):
    hiker = _hiker(db_session)
    _share(client, hiker)
    monkeypatch.setattr(photos_core, "_client", lambda: _UnreachableR2())

    response = _upload(client, hiker)

    assert response.status_code == 503
    assert response.json()["detail"] == STORAGE_UNAVAILABLE_DETAIL
    assert "cloudflarestorage" not in response.text
    # The share row stands and still awaits its bytes - a retry lands them.
    row = db_session.query(PoiPhoto).filter_by(poi_id=_POI, contributor_id=hiker.id).one()
    assert row.uploaded_at is None


# --- the takedown ledger (#1551) --------------------------------------------
#
# The row a dismissal is recorded on is not a record: a re-share upserts over
# it and a withdrawal deletes it, and both used to take the decision with
# them. The ledger is what a moderator reads next time this person's photo of
# this place comes up.


def _dismiss(client, moderator, photo_id):
    return client.post(f"/moderation/poi-photos/{photo_id}/dismiss", headers=auth_headers(moderator.id))


def _ledger(db_session):
    return db_session.query(PoiPhotoDismissal).order_by(PoiPhotoDismissal.dismissed_at, PoiPhotoDismissal.id).all()


def test_a_takedown_is_recorded_with_who_decided_and_what_they_saw(client, db_session, r2, no_cooling_off):
    moderator = _moderator(db_session)
    hiker = _hiker(db_session)
    photo_id = _share(client, hiker).json()["id"]
    _upload(client, hiker)
    reporter = _hiker(db_session, name="Reporter")
    assert (
        client.post(
            f"/waypoints/{_POI}/photos/{photo_id}/report", json={"reason": "person"}, headers=auth_headers(reporter.id)
        ).status_code
        == 204
    )

    response = _dismiss(client, moderator, photo_id)

    assert response.status_code == 200
    assert response.json()["dismissal_count"] == 1
    line = _ledger(db_session)
    assert [(row.poi_id, row.contributor_id, row.photo_id, row.dismissed_by, row.reported_reason) for row in line] == [
        (_POI, hiker.id, photo_id, moderator.id, "person")
    ]


def test_the_ledger_survives_the_row_being_withdrawn_and_counts_the_next_photograph(client, db_session, r2, no_cooling_off):
    moderator = _moderator(db_session)
    hiker = _hiker(db_session)
    first_id = _share(client, hiker).json()["id"]
    _upload(client, hiker)
    assert _dismiss(client, moderator, first_id).status_code == 200

    # Withdrawn: the row goes, the line does not.
    assert client.delete(f"/waypoints/{_POI}/photos/mine", headers=auth_headers(hiker.id)).status_code == 204
    assert db_session.query(PoiPhoto).count() == 0
    assert len(_ledger(db_session)) == 1

    # Shared again and taken down again: a second photograph, a second line,
    # and the answer to the second takedown says two.
    second_id = _share(client, hiker).json()["id"]
    _upload(client, hiker)
    second = _dismiss(client, moderator, second_id)

    assert second.json()["dismissal_count"] == 2
    assert [row.photo_id for row in _ledger(db_session)] == [first_id, second_id]


def test_a_repeated_dismissal_of_the_same_row_is_one_takedown(client, db_session, r2, no_cooling_off):
    # The outbox retries, and two moderators can press the same button; the
    # count is photographs that came down, not presses.
    moderator = _moderator(db_session)
    hiker = _hiker(db_session)
    photo_id = _share(client, hiker).json()["id"]
    _upload(client, hiker)

    assert _dismiss(client, moderator, photo_id).status_code == 200
    again = _dismiss(client, moderator, photo_id)

    assert again.status_code == 200
    assert again.json()["dismissal_count"] == 1
    assert len(_ledger(db_session)) == 1


def test_a_previously_taken_down_contributor_sorts_between_the_reports_and_the_tail(client, db_session, r2, no_cooling_off):
    """Three shares of one place, ordered by the queue. Recency alone would
    put the newcomer's photo first; the ledger lifts the re-share of somebody
    whose photo of this place came down above it, and a live report still
    outranks both - a report is somebody saying something about THIS
    photograph."""
    moderator = _moderator(db_session)
    offender = _hiker(db_session, name="Offender")
    newcomer = _hiker(db_session, name="Newcomer")
    reported = _hiker(db_session, name="Reported")

    first_id = _share(client, offender, taken="2026-01-01").json()["id"]
    _upload(client, offender)
    assert _dismiss(client, moderator, first_id).status_code == 200
    _share(client, offender, taken="2026-01-02")
    _upload(client, offender)
    _share(client, newcomer, taken="2026-05-01")
    _upload(client, newcomer)
    reported_id = _share(client, reported, taken="2025-01-01").json()["id"]
    _upload(client, reported)
    someone = _hiker(db_session, name="Someone")
    client.post(f"/waypoints/{_POI}/photos/{reported_id}/report", json={"reason": "other"}, headers=auth_headers(someone.id))

    queue = client.get("/moderation/poi-photos", headers=auth_headers(moderator.id)).json()

    assert [entry["attribution"] for entry in queue] == ["Reported", "Offender", "Newcomer"]
    assert [entry["dismissal_count"] for entry in queue] == [0, 1, 0]


def test_the_bucket_put_for_a_waypoint_photo_runs_off_the_event_loop(client, db_session, r2, monkeypatch):
    """A 2 MiB R2 put on the loop thread stalls every other request (#1753)."""
    import asyncio

    on_loop: list[bool] = []
    real = poi_photos_router.store_photo_object

    def watching(*args, **kwargs):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return real(*args, **kwargs)

    monkeypatch.setattr(poi_photos_router, "store_photo_object", watching)
    hiker = _hiker(db_session)
    _share(client, hiker)

    assert _upload(client, hiker).status_code == 200
    assert on_loop == [False]


# --- A withdrawal landing between a route's read and its commit --------------
#
# #2124 - Backend, pipeline and tool findings the 2026-12-25 batch review filed
# together, item 6. `DELETE .../photos/mine` deletes the row outright, so a
# route that had read it unlocked then updated a row that was gone and
# answered 500.


def _after_the_first_photo_read(db_engine, act):
    """Run `act` once, straight after the first SELECT on `poi_photos`."""
    pending = [act]

    @event.listens_for(db_engine, "after_cursor_execute")
    def after(_conn, _cursor, statement, *_rest):
        if pending and statement.startswith("SELECT") and "FROM poi_photos" in statement:
            pending.pop()()


def _withdraw_during_the_next_request(client, db_engine, profile_id) -> threading.Thread:
    """The hiker's own withdrawal, sent from a second connection once the next
    request has read the photo. It gets half a second to finish, which is
    ample when nothing holds the row and is spent waiting when something does."""
    statuses = []
    url, headers = f"/waypoints/{_POI}/photos/mine", auth_headers(profile_id)
    thread = threading.Thread(target=lambda: statuses.append(client.delete(url, headers=headers).status_code))
    thread.statuses = statuses

    def start():
        thread.start()
        thread.join(0.5)

    _after_the_first_photo_read(db_engine, start)
    return thread


@pytest.mark.parametrize("verb", ["pin", "unpin", "review", "dismiss"])
def test_a_photo_withdrawn_as_a_moderator_decides_on_it_is_not_a_500(client, db_engine, db_session, r2, verb):
    hiker, moderator = _hiker(db_session).id, _moderator(db_session).id
    photo_id = client.post(f"/waypoints/{_POI}/photos", json={}, headers=auth_headers(hiker)).json()["id"]
    assert (
        client.put(
            f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers={**auth_headers(hiker), "Content-Type": "image/jpeg"}
        ).status_code
        == 200
    )
    db_session.close()
    withdrawal = _withdraw_during_the_next_request(client, db_engine, hiker)

    response = client.post(f"/moderation/poi-photos/{photo_id}/{verb}", headers=auth_headers(moderator))
    withdrawal.join(15)

    # The decision was first to the row, so it is stored and answered, and the
    # withdrawal that waited behind it still takes everything out.
    assert response.status_code == 200, response.text
    assert withdrawal.statuses == [204]
    assert db_session.query(PoiPhoto).count() == 0
    assert r2.list_objects_v2(Bucket=_BUCKET).get("Contents", []) == []


@pytest.mark.parametrize("verb", ["pin", "unpin", "review", "dismiss"])
def test_a_decision_on_a_photo_already_withdrawn_is_a_404(client, db_session, r2, verb):
    hiker, moderator = _hiker(db_session), _moderator(db_session)
    photo_id = _share(client, hiker).json()["id"]
    assert client.delete(f"/waypoints/{_POI}/photos/mine", headers=auth_headers(hiker.id)).status_code == 204

    response = client.post(f"/moderation/poi-photos/{photo_id}/{verb}", headers=auth_headers(moderator.id))

    assert response.status_code == 404
    assert response.json()["detail"] == "Photo not found"


def test_a_photo_withdrawn_as_another_hiker_reports_it_is_not_a_500(client, db_engine, db_session, r2):
    hiker, reporter = _hiker(db_session).id, _hiker(db_session, name="Dusty").id
    photo_id = client.post(f"/waypoints/{_POI}/photos", json={}, headers=auth_headers(hiker)).json()["id"]
    db_session.close()
    withdrawal = _withdraw_during_the_next_request(client, db_engine, hiker)

    response = client.post(
        f"/waypoints/{_POI}/photos/{photo_id}/report", json={"reason": "person"}, headers=auth_headers(reporter)
    )
    withdrawal.join(15)

    assert response.status_code == 204, response.text
    assert withdrawal.statuses == [204]
    assert db_session.query(PoiPhoto).count() == 0


def test_a_photo_withdrawn_as_its_hiker_shares_it_again_is_not_a_500(client, db_engine, db_session, r2):
    hiker = _hiker(db_session).id
    url = f"/waypoints/{_POI}/photos"
    assert client.post(url, json={}, headers=auth_headers(hiker)).status_code == 201
    db_session.close()
    withdrawal = _withdraw_during_the_next_request(client, db_engine, hiker)

    response = client.post(url, json={}, headers=auth_headers(hiker))
    withdrawal.join(15)

    assert response.status_code == 201, response.text
    assert withdrawal.statuses == [204]
    assert db_session.query(PoiPhoto).count() == 0


def test_two_first_shares_at_the_same_moment_are_both_201_and_leave_one_row(client, db_engine, db_session, r2):
    """Both read no row before either inserts one, so
    `uq_poi_photos_poi_contributor` refuses the second insert. That was a 500."""
    hiker = _hiker(db_session).id
    db_session.close()
    url, responses = f"/waypoints/{_POI}/photos", []

    def share():
        return client.post(url, json={}, headers=auth_headers(hiker))

    # The other share runs whole between this one's read and its insert.
    _after_the_first_photo_read(db_engine, lambda: responses.append(share()))
    responses.append(share())

    assert [response.status_code for response in responses] == [201, 201]
    assert responses[0].json()["id"] == responses[1].json()["id"]
    assert db_session.query(PoiPhoto).count() == 1
