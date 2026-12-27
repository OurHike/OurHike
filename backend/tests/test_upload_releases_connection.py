"""A photo upload holds no database connection while it waits: for the phone's bytes, or for R2.

#1915 - A photo upload holds a pooled database connection inside an open
transaction while the phone sends the bytes, so fifteen slow uploads make every
other read 500. Each upload route looked its row up, then awaited the request
body. The lookups (and `get_current_user` before them) open a transaction, and
the session kept it open while a phone on one bar sent up to 2 MiB: the
connection sat `idle in transaction` for as long as the phone took. Measured
2026-10-27 against a local Postgres with the app's default pool: fifteen slow
uploads held all fifteen connections, and an anonymous `GET /closures` failed
with a 500 after 30.1 s.

The review of #1925 - Hand the database connection back before a photo upload
waits for its bytes - found the same outage one step further on: the R2 put
ran inside the transaction the re-check had opened, so a slow R2 held the
connection where a slow phone had. Each route now checks, hands the connection
back, reads the body, checks again, puts the photo, and only then records it,
in one short transaction on a locked row. What is asserted here:

  - **No connection is checked out while the bytes arrive, or while R2 stores
    them**, on every route, at the moment each wait begins, nor while R2
    deletes a waypoint photo's old-address copy - and the issue's
    second acceptance criterion as a scenario: uploads parked on slow bodies,
    then on a slow put, with `GET /closures` answered throughout.
  - **The record step checks again, on the row as it is after the put.** A
    slow put cannot take the photo count back, and a waypoint share withdrawn
    mid-upload - a hard delete the API really can make while an upload is in
    flight - is a 404 that leaves nothing in the bucket, not a 500 that leaves
    the withdrawn photograph there. An account deleted mid-upload records
    nothing either: deletion keeps the hiker's rows, so ownership alone
    still passed.
  - **A refused upload deletes the object it put**, because nothing else
    would: no sweep exists (app/core/photos.py).
"""

import asyncio
import threading
import uuid
from datetime import date

import boto3
import httpx
import pytest
from botocore.exceptions import EndpointConnectionError
from moto import mock_aws
from sqlalchemy import create_engine
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.core import photos as photos_core
from app.core.auth import ACCOUNT_DELETED_DETAIL
from app.core.photos import legacy_poi_photo_key, photo_key, poi_photo_key
from app.core.time import utc_now
from app.db.session import get_db
from app.main import app
from app.models.club import OrgState
from app.models.field_note import FieldNote
from app.models.inventory import InventoryEnrollment
from app.models.poi_photo import PoiPhoto
from app.models.profile import Role
from app.models.report import Report, ReporterType, ReportStatus, ReportType, Visibility
from app.routers import field_notes as field_notes_router
from app.routers import inventory as inventory_router
from app.routers import poi_photos as poi_photos_router
from app.routers import reports as reports_router
from tests.factories import make_org, make_profile
from tests.tokens import auth_headers

_BUCKET = "ourhike-test"
_JPEG = b"\xff\xd8\xff\xe0" + b"pretend jpeg bytes" * 4
_POI = "atc_shelters:abc123"
_R2_ENDPOINT = "https://0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com/ourhike-report-photos"


@pytest.fixture()
def r2(monkeypatch):
    """A configured, empty bucket with uploads on - test_report_photos.py's double."""
    with mock_aws():
        monkeypatch.setattr(settings, "r2_photo_endpoint_url", "https://s3.amazonaws.com")
        monkeypatch.setattr(settings, "r2_photo_bucket", _BUCKET)
        monkeypatch.setattr(settings, "r2_photo_access_key_id", "test-key")
        monkeypatch.setattr(settings, "r2_photo_secret_access_key", "test-secret")
        monkeypatch.setattr(settings, "r2_photo_write_enabled", True)
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=_BUCKET)
        yield s3


def _stored(r2) -> list[str]:
    """Every key in the bucket."""
    return [entry["Key"] for entry in r2.list_objects_v2(Bucket=_BUCKET).get("Contents", [])]


def _watch_the_body_read(monkeypatch, module, db_engine, while_waiting=None) -> list[int]:
    """Record how many pooled connections are checked out when `module` starts reading a body.

    `while_waiting`, if given, runs at that moment too: it is what a second
    request does while this one's bytes are still arriving.
    """
    seen: list[int] = []
    read = module.read_capped_body

    async def watched(request, limit):
        seen.append(db_engine.pool.checkedout())
        if while_waiting is not None:
            while_waiting()
        return await read(request, limit)

    monkeypatch.setattr(module, "read_capped_body", watched)
    return seen


class _WatchedR2:
    """The moto client every upload talks to, with a hook in front of
    `put_object` and, if asked for, one in front of `delete_object`.

    `deletes_fail` makes every delete fail the way an unreachable R2 does,
    with the endpoint in botocore's message, as test_report_photos.py's
    `_UnreachableR2` does for puts.
    """

    def __init__(self, real, before_put, deletes_fail, before_delete=lambda: None):
        self._real = real
        self._before_put = before_put
        self._deletes_fail = deletes_fail
        self._before_delete = before_delete

    def put_object(self, **kwargs):
        self._before_put()
        return self._real.put_object(**kwargs)

    def delete_object(self, **kwargs):
        self._before_delete()
        if self._deletes_fail:
            raise EndpointConnectionError(endpoint_url=_R2_ENDPOINT)
        return self._real.delete_object(**kwargs)

    def __getattr__(self, name):
        return getattr(self._real, name)


def _watch_the_put(monkeypatch, db_engine, during_the_put=None, deletes_fail=False) -> list[int]:
    """Record how many pooled connections are checked out as each R2 put begins.

    `during_the_put`, if given, runs inside the first put, before its bytes
    land: what another request does while R2 is still storing this one's
    photo. Only the first, so the requests it makes can upload photos of
    their own.
    """
    seen: list[int] = []
    pending = [during_the_put] if during_the_put is not None else []
    real_client = photos_core._client

    def before_put():
        seen.append(db_engine.pool.checkedout())
        if pending:
            pending.pop()()

    monkeypatch.setattr(photos_core, "_client", lambda: _WatchedR2(real_client(), before_put, deletes_fail))
    return seen


def _watch_the_deletes(monkeypatch, db_engine, during_the_delete=None) -> list[int]:
    """Record how many pooled connections are checked out as each R2 delete begins.

    `during_the_delete`, if given, runs inside the first one."""
    seen: list[int] = []
    pending = [during_the_delete] if during_the_delete is not None else []
    real_client = photos_core._client

    def before_delete():
        seen.append(db_engine.pool.checkedout())
        if pending:
            pending.pop()()

    monkeypatch.setattr(
        photos_core,
        "_client",
        lambda: _WatchedR2(real_client(), before_put=lambda: None, deletes_fail=False, before_delete=before_delete),
    )
    return seen


def _jpeg(user_id: str) -> dict[str, str]:
    return {**auth_headers(user_id), "Content-Type": "image/jpeg"}


def _file_report(client, user_id: str) -> str:
    report_id = str(uuid.uuid4())
    payload = {"id": report_id, "type": "blowdown", "reporter_type": "thru", "mile": 10.0}
    assert client.post("/reports", json=payload, headers=auth_headers(user_id)).status_code == 201
    return report_id


def _file_note(client, user_id: str) -> str:
    note_id = str(uuid.uuid4())
    payload = {"id": note_id, "poi_id": _POI, "observation": "dry", "reporter_type": "thru"}
    assert client.post("/field-notes", json=payload, headers=auth_headers(user_id)).status_code == 201
    return note_id


def _share(client, db_session) -> str:
    """A hiker with a share at `_POI` whose bytes have not been sent. They have
    a trail name, because a share needs one to credit."""
    hiker = make_profile(db_session, Role.hiker, display_name="Sawyer").id
    # Reading `.id` reloaded the committed row, which checked a connection out;
    # closing hands it back, so the pool counts below see only the request.
    db_session.close()
    assert client.post(f"/waypoints/{_POI}/photos", json={}, headers=auth_headers(hiker)).status_code == 201
    return hiker


def _withdraw(client, hiker: str):
    """The hiker's own withdrawal, through the route their phone uses."""

    def withdraw():
        assert client.delete(f"/waypoints/{_POI}/photos/mine", headers=auth_headers(hiker)).status_code == 204

    return withdraw


def _survey_record(client, db_session) -> tuple[str, str]:
    """A trained survey volunteer's record, and the photo URL under it, for
    #1986 — Observation photos use the report pipeline with a key of their own and no table.

    The rows are written and the test's own session closed before the
    request, so the pool counts below see only the request.
    """
    org = make_org(db_session, slug="survey-club", state=OrgState.claimed)
    volunteer = make_profile(db_session)
    db_session.add(
        InventoryEnrollment(
            club_id=org.id, person_id=volunteer.id, waiver_version="1", typed_name="Pat R.", training_completed_at=utc_now()
        )
    )
    db_session.commit()
    volunteer_id, slug = volunteer.id, org.slug
    db_session.close()
    record_id = str(uuid.uuid4())
    body = {
        "id": record_id,
        "structure_id": str(uuid.uuid4()),
        "kind": "bridge",
        "captured_at": "2026-11-02T10:14:00Z",
        "readings": [{"lat": 41.43, "lon": -73.88, "acc": 4.3, "t": 0}],
        "readings_seconds": 1,
        "condition": "poor",
        "repair": "major",
    }
    url = f"/clubs/{slug}/inventory/observations"
    assert client.post(url, json=body, headers=auth_headers(volunteer_id)).status_code == 201
    return volunteer_id, f"{url}/{record_id}/photos/1"


# --- No connection while the bytes arrive ------------------------------------


def test_a_report_photo_holds_no_connection_while_its_bytes_arrive(client, db_engine, r2, monkeypatch):
    hiker = str(uuid.uuid4())
    report_id = _file_report(client, hiker)
    seen = _watch_the_body_read(monkeypatch, reports_router, db_engine)

    response = client.put(f"/reports/{report_id}/photos/1", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 200, response.text
    assert response.json()["photo_count"] == 1
    assert seen == [0], "a connection was checked out while the route waited for the photo"


def test_the_single_photo_route_holds_none_either(client, db_engine, r2, monkeypatch):
    hiker = str(uuid.uuid4())
    report_id = _file_report(client, hiker)
    seen = _watch_the_body_read(monkeypatch, reports_router, db_engine)

    response = client.put(f"/reports/{report_id}/photo", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 200, response.text
    assert seen == [0]


def test_a_field_note_photo_holds_no_connection_while_its_bytes_arrive(client, db_engine, r2, monkeypatch):
    hiker = str(uuid.uuid4())
    note_id = _file_note(client, hiker)
    seen = _watch_the_body_read(monkeypatch, field_notes_router, db_engine)

    response = client.put(f"/field-notes/{note_id}/photo", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 200, response.text
    assert seen == [0]


def test_a_waypoint_photo_holds_no_connection_while_its_bytes_arrive(client, db_engine, db_session, r2, monkeypatch):
    hiker = _share(client, db_session)
    seen = _watch_the_body_read(monkeypatch, poi_photos_router, db_engine)

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 200, response.text
    assert seen == [0]


# --- No connection while R2 stores them ---------------------------------------
#
# The review found the put inside the re-check's transaction on all three
# routes: `pool.checkedout()` 1 and the connection `idle in transaction` for
# as long as R2 took.


def test_a_report_photo_holds_no_connection_while_r2_stores_it(client, db_engine, r2, monkeypatch):
    hiker = str(uuid.uuid4())
    report_id = _file_report(client, hiker)
    seen = _watch_the_put(monkeypatch, db_engine)

    response = client.put(f"/reports/{report_id}/photos/1", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 200, response.text
    assert seen == [0], "a connection was checked out while R2 stored the photo"


def test_a_field_note_photo_holds_no_connection_while_r2_stores_it(client, db_engine, r2, monkeypatch):
    hiker = str(uuid.uuid4())
    note_id = _file_note(client, hiker)
    seen = _watch_the_put(monkeypatch, db_engine)

    response = client.put(f"/field-notes/{note_id}/photo", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 200, response.text
    assert seen == [0]


def test_a_waypoint_photo_holds_no_connection_while_r2_stores_it(client, db_engine, db_session, r2, monkeypatch):
    hiker = _share(client, db_session)
    seen = _watch_the_put(monkeypatch, db_engine)

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 200, response.text
    assert seen == [0]


def _an_old_address_photo(client, db_session, r2) -> str:
    """A hiker whose photo was uploaded before `keyed_by_id`, so it is served
    from the key that names them."""
    hiker = _share(client, db_session)
    assert client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker)).status_code == 200
    [new_key] = _stored(r2)
    r2.put_object(Bucket=_BUCKET, Key=legacy_poi_photo_key(_POI, hiker), Body=_JPEG)
    r2.delete_object(Bucket=_BUCKET, Key=new_key)
    db_session.query(PoiPhoto).update({"keyed_by_id": False})
    db_session.commit()
    db_session.close()
    return hiker


def test_a_new_waypoint_photo_holds_no_connection_while_r2_clears_its_old_address(client, db_engine, db_session, r2, monkeypatch):
    """A first upload deletes an old-address object that was never there,
    because nothing on the row says so (`_record_stored_share`)."""
    hiker = _share(client, db_session)
    seen = _watch_the_deletes(monkeypatch, db_engine)

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 200, response.text
    assert seen == [0]


def test_a_replaced_waypoint_photo_holds_no_connection_while_r2_deletes_the_old_one(
    client, db_engine, db_session, r2, monkeypatch
):
    hiker = _an_old_address_photo(client, db_session, r2)
    seen = _watch_the_deletes(monkeypatch, db_engine)

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 200, response.text
    assert seen == [0]
    assert _stored(r2) == [poi_photo_key(_POI, db_session.query(PoiPhoto).one().id)]


def test_a_dismissed_waypoint_photo_holds_no_connection_while_r2_deletes_it(client, db_engine, db_session, r2, monkeypatch):
    """#2124 - Backend, pipeline and tool findings the 2026-12-25 batch review
    filed together, item 3. The dismissal read the photo's key back from the
    row it had just committed, which took a connection out again, and held it
    for as long as R2 took to delete the object."""
    hiker = _share(client, db_session)
    photo_id = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker)).json()["id"]
    moderator = make_profile(db_session, Role.maintainer).id
    db_session.close()
    seen = _watch_the_deletes(monkeypatch, db_engine)

    response = client.post(f"/moderation/poi-photos/{photo_id}/dismiss", headers=auth_headers(moderator))

    assert response.status_code == 200, response.text
    # The answer counts the takedown it is reporting.
    assert response.json()["dismissal_count"] == 1
    assert seen == [0]
    assert _stored(r2) == []


def test_a_photo_withdrawn_while_r2_deletes_its_old_address_still_answers_the_upload(
    client, db_engine, db_session, r2, monkeypatch
):
    """The upload had landed, so its answer is the photo it stored, and the
    withdrawal that came after it leaves nothing behind."""
    hiker = _an_old_address_photo(client, db_session, r2)
    _watch_the_deletes(monkeypatch, db_engine, during_the_delete=_withdraw(client, hiker))

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 200, response.text
    assert _stored(r2) == []
    assert db_session.query(PoiPhoto).count() == 0


def test_an_old_address_photo_is_deleted_even_when_the_eviction_after_it_fails(client, db_engine, db_session, r2, monkeypatch):
    """The row already reads at its new key, so no later upload would delete
    the old object, and its key names the hiker's account."""
    hiker = _an_old_address_photo(client, db_session, r2)

    def full_pool(db, poi_id):
        raise PoolTimeoutError("QueuePool limit reached")

    monkeypatch.setattr(poi_photos_router, "_evict_beyond_rolling_window", full_pool)

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 503
    assert _stored(r2) == [poi_photo_key(_POI, db_session.query(PoiPhoto).one().id)]


def test_a_photo_withdrawn_while_an_older_one_is_evicted_still_answers_the_upload(client, db_engine, db_session, r2, monkeypatch):
    """The withdrawal deletes the row the answer used to be read from, which
    was a 500."""
    hiker = _share(client, db_session)
    url = f"/waypoints/{_POI}/photos/mine"
    assert client.put(url, content=_JPEG, headers=_jpeg(hiker)).status_code == 200
    for month in range(1, poi_photos_router.ROLLING_WINDOW + 1):
        someone = make_profile(db_session, Role.hiker, display_name=f"Hiker {month}").id
        db_session.add(
            PoiPhoto(
                poi_id=_POI,
                contributor_id=someone,
                attribution_name=f"Hiker {month}",
                license="CC BY-SA 4.0",
                taken=date(2020, month, 1),
                uploaded_at=utc_now(),
                keyed_by_id=True,
            )
        )
    db_session.commit()
    db_session.close()
    deletes = _watch_the_deletes(monkeypatch, db_engine, during_the_delete=_withdraw(client, hiker))

    response = client.put(url, content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 200, response.text
    # The evicted photo's delete, then the withdrawal's own.
    assert deletes == [0, 0]
    assert _stored(r2) == []


# --- The record step, on the row as it is after the put ----------------------


def test_a_survey_record_photo_holds_no_connection_while_its_bytes_arrive(client, db_engine, db_session, r2, monkeypatch):
    volunteer, url = _survey_record(client, db_session)
    seen = _watch_the_body_read(monkeypatch, inventory_router, db_engine)

    response = client.put(url, content=_JPEG, headers=_jpeg(volunteer))

    assert response.status_code == 200, response.text
    assert response.json()["photo_count"] == 1
    assert seen == [0], "a connection was checked out while the route waited for the photo"


def test_a_survey_record_photo_holds_no_connection_while_r2_stores_it(client, db_engine, db_session, r2, monkeypatch):
    volunteer, url = _survey_record(client, db_session)
    seen = _watch_the_put(monkeypatch, db_engine)

    response = client.put(url, content=_JPEG, headers=_jpeg(volunteer))

    assert response.status_code == 200, response.text
    assert seen == [0], "a connection was checked out while R2 stored the photo"


def test_a_slow_put_does_not_take_the_photo_count_back(client, db_engine, r2, monkeypatch):
    """Photo 2's first put is slow, and its retry and then photo 3 both land
    while R2 still has it. Recording from the copy of the row it read before
    the put, the slow one wrote `max(1, 2)` over the 3 already there, and
    photo 3 - in the bucket - stopped being shown. The record step now reads
    the count under a row lock, after the put."""
    hiker = str(uuid.uuid4())
    report_id = _file_report(client, hiker)
    assert client.put(f"/reports/{report_id}/photos/1", content=_JPEG, headers=_jpeg(hiker)).status_code == 200

    def the_retry_and_photo_3_land():
        for index in (2, 3):
            response = client.put(f"/reports/{report_id}/photos/{index}", content=_JPEG, headers=_jpeg(hiker))
            assert response.status_code == 200, response.text

    _watch_the_put(monkeypatch, db_engine, during_the_put=the_retry_and_photo_3_land)

    response = client.put(f"/reports/{report_id}/photos/2", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 200, response.text
    assert response.json()["photo_count"] == 3


def test_a_waypoint_photo_withdrawn_while_its_bytes_arrive_is_not_stored(client, db_engine, db_session, r2, monkeypatch):
    """The row change the API really can make mid-upload: `DELETE .../photos/mine`
    is a hard delete. On `main` this was a 500 - the write was an UPDATE of
    the deleted row - and the photograph its hiker had just withdrawn stayed
    in the bucket. R2 refuses every delete here, so what keeps the photo out
    is that it is never put, not that it is taken back out."""
    hiker = _share(client, db_session)
    puts = _watch_the_put(monkeypatch, db_engine, deletes_fail=True)
    _watch_the_body_read(monkeypatch, poi_photos_router, db_engine, while_waiting=_withdraw(client, hiker))

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 404
    assert puts == []
    assert _stored(r2) == []
    assert db_session.query(PoiPhoto).count() == 0


def test_a_waypoint_photo_withdrawn_while_r2_stores_it_leaves_nothing_behind(client, db_engine, db_session, r2, monkeypatch):
    """The same withdrawal, landing during the put. The review had it answer
    500, with no row and the withdrawn photograph still in the bucket: the
    copy the withdrawal promised not to keep."""
    hiker = _share(client, db_session)
    _watch_the_put(monkeypatch, db_engine, during_the_put=_withdraw(client, hiker))

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 404
    assert _stored(r2) == []
    assert db_session.query(PoiPhoto).count() == 0


def test_a_withdrawal_that_waits_behind_the_record_step_takes_the_new_photo_too(client, db_engine, db_session, r2, monkeypatch):
    """The withdrawal read the share, waited for the record step's lock to
    delete it, and then cleared the address the photo had before. The
    photograph its hiker had just withdrawn stayed in the bucket."""
    hiker = _share(client, db_session)
    withdrawal = threading.Thread(target=_withdraw(client, hiker))
    real = poi_photos_router.still_signed_in
    checks = []

    def the_withdrawal_arrives(db, uploader_id):
        checks.append(uploader_id)
        if len(checks) == 2:  # The record step's own check, on the locked row.
            withdrawal.start()
            # Long enough for an unlocked withdrawal to have read the share.
            withdrawal.join(0.5)
        return real(db, uploader_id)

    monkeypatch.setattr(poi_photos_router, "still_signed_in", the_withdrawal_arrives)

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker))
    withdrawal.join(15)

    assert response.status_code == 200, response.text
    assert db_session.query(PoiPhoto).count() == 0
    assert _stored(r2) == []


@pytest.mark.parametrize("moment", ["while its bytes arrive", "while R2 stores it"])
def test_an_upload_never_lands_on_a_share_made_after_it_began(client, db_engine, db_session, r2, monkeypatch, moment):
    """Withdrawn and shared again, the row has a new id and so a new key. This
    upload's bytes are at the old one, so recording them would show the new
    share with no photo behind it."""
    hiker = _share(client, db_session)

    def withdraw_and_share_again():
        _withdraw(client, hiker)()
        assert client.post(f"/waypoints/{_POI}/photos", json={}, headers=auth_headers(hiker)).status_code == 201

    if moment == "while its bytes arrive":
        _watch_the_body_read(monkeypatch, poi_photos_router, db_engine, while_waiting=withdraw_and_share_again)
    else:
        _watch_the_put(monkeypatch, db_engine, during_the_put=withdraw_and_share_again)

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 404
    assert _stored(r2) == []
    assert db_session.query(PoiPhoto).one().uploaded_at is None


def test_a_cleanup_delete_that_fails_is_logged_and_the_refusal_stands(client, db_engine, db_session, r2, monkeypatch):
    """When R2 will not delete the refused object, the hiker still hears the
    refusal - a 503 would say the photo did not land, when the trouble is
    that it did - and the orphan's key reaches the log, which is the only way
    anybody finds it again. That line carries the key and nothing of the
    endpoint botocore names in its error (app/core/logs.py)."""
    # The module's own logger rather than caplog, for the reason
    # test_report_photos.py gives: Alembic's `fileConfig` disables it.
    errors: list[str] = []
    monkeypatch.setattr(photos_core.logger, "error", lambda message, *args: errors.append(message % args))
    hiker = _share(client, db_session)
    # The share's id is the object's key (#1918 item 2). Read, then the
    # connection handed back, as `_share` does, so the pool counts below see
    # only the request.
    photo_id = db_session.query(PoiPhoto).one().id
    db_session.close()
    _watch_the_put(monkeypatch, db_engine, during_the_put=_withdraw(client, hiker), deletes_fail=True)

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 404
    key = poi_photo_key(_POI, photo_id)
    assert _stored(r2) == [key]
    assert [line for line in errors if key in line], errors
    assert not [line for line in errors if "cloudflarestorage" in line], errors


# --- An account deleted while its photo is in flight --------------------------
#
# Account deletion keeps a hiker's reports, notes and shared photos
# (app/core/account_deletion.py), so ownership still passes after it. The
# review sent the real `DELETE /profiles/me` while an upload's body
# was arriving: the deletion answered 200, and so did the upload, with the
# photo recorded and stored - and on the waypoint route served, once the
# cooling-off ended, under the deleted account's trail name. The record step
# now asks `still_signed_in` and answers what the account's next request would
# get anyway.


def _delete_the_account(client, hiker: str):
    """The hiker deleting their account, through the route Settings uses."""

    def delete():
        assert client.delete("/profiles/me", headers=auth_headers(hiker)).status_code == 200

    return delete


def test_a_report_photo_from_an_account_deleted_mid_upload_is_refused(client, db_engine, db_session, r2, monkeypatch):
    hiker = str(uuid.uuid4())
    report_id = _file_report(client, hiker)
    _watch_the_body_read(monkeypatch, reports_router, db_engine, while_waiting=_delete_the_account(client, hiker))

    response = client.put(f"/reports/{report_id}/photos/1", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 401
    assert response.json()["detail"] == ACCOUNT_DELETED_DETAIL
    assert _stored(r2) == []
    assert db_session.get(Report, report_id).photo_count == 0


def test_a_note_photo_from_an_account_deleted_mid_upload_is_refused(client, db_engine, db_session, r2, monkeypatch):
    hiker = str(uuid.uuid4())
    note_id = _file_note(client, hiker)
    _watch_the_body_read(monkeypatch, field_notes_router, db_engine, while_waiting=_delete_the_account(client, hiker))

    response = client.put(f"/field-notes/{note_id}/photo", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 401
    assert _stored(r2) == []
    assert db_session.get(FieldNote, note_id).photo_uploaded_at is None


def test_a_waypoint_photo_from_an_account_deleted_mid_upload_is_never_served(client, db_engine, db_session, r2, monkeypatch):
    # Publish at once, so "never served" is not just the two-hour window.
    monkeypatch.setattr(poi_photos_router, "COOLING_OFF_HOURS", 0)
    hiker = _share(client, db_session)
    _watch_the_body_read(monkeypatch, poi_photos_router, db_engine, while_waiting=_delete_the_account(client, hiker))

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 401
    assert _stored(r2) == []
    # The share row stays, as deletion keeps it, with no bytes recorded.
    assert db_session.query(PoiPhoto).one().uploaded_at is None
    assert client.get(f"/waypoints/{_POI}/photos").json() == []


# --- A photo already shown, replaced while its sender holds the upload open ----
#
# How long the bytes take is the sender's choice, and the put overwrites the
# object at a derived key. A check after the put can refuse the record; it
# cannot put the old bytes back. So each route checks once more between the
# last byte and the put. Without that check, a replacement below was refused
# with the right status and its bytes were served anyway (reproduced
# 2026-12-25).


def _verify(db_session, report_id: str):
    """A moderator verifying the report, as another request's commit."""

    def verify():
        db_session.query(Report).filter(Report.id == report_id).update({"status": ReportStatus.verified})
        db_session.commit()
        db_session.close()

    return verify


def _bytes_at(r2, key: str) -> bytes:
    return r2.get_object(Bucket=_BUCKET, Key=key)["Body"].read()


def test_a_report_verified_while_photo_1_is_replaced_keeps_the_bytes_the_moderator_saw(
    client, db_engine, db_session, r2, monkeypatch
):
    hiker = str(uuid.uuid4())
    report_id = _file_report(client, hiker)
    url = f"/reports/{report_id}/photos/1"
    assert client.put(url, content=_JPEG, headers=_jpeg(hiker)).status_code == 200
    _watch_the_body_read(monkeypatch, reports_router, db_engine, while_waiting=_verify(db_session, report_id))

    response = client.put(url, content=_JPEG + b"unseen", headers=_jpeg(hiker))

    assert response.status_code == 409
    assert _bytes_at(r2, photo_key(report_id, 1)) == _JPEG


def test_a_report_verified_while_r2_stores_photo_2_records_no_photo_2(client, db_engine, db_session, r2, monkeypatch):
    """The check on the locked row, which is the only one a decision landing
    during the put can meet."""
    hiker = str(uuid.uuid4())
    report_id = _file_report(client, hiker)
    assert client.put(f"/reports/{report_id}/photos/1", content=_JPEG, headers=_jpeg(hiker)).status_code == 200
    _watch_the_put(monkeypatch, db_engine, during_the_put=_verify(db_session, report_id))

    response = client.put(f"/reports/{report_id}/photos/2", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 409
    assert db_session.get(Report, report_id).photo_count == 1
    assert _stored(r2) == [photo_key(report_id, 1)]


def _a_report_photo(client, db_session):
    hiker = str(uuid.uuid4())
    return hiker, f"/reports/{_file_report(client, hiker)}/photos/1", reports_router


def _a_waypoint_photo(client, db_session):
    return _share(client, db_session), f"/waypoints/{_POI}/photos/mine", poi_photos_router


def _a_note_photo(client, db_session):
    hiker = str(uuid.uuid4())
    return hiker, f"/field-notes/{_file_note(client, hiker)}/photo", field_notes_router


def _a_survey_photo(client, db_session):
    return *_survey_record(client, db_session), inventory_router


@pytest.mark.parametrize("a_photo", [_a_report_photo, _a_waypoint_photo, _a_note_photo, _a_survey_photo])
def test_an_account_deleted_while_its_photo_is_replaced_keeps_the_photo_already_shown(
    client, db_engine, db_session, r2, monkeypatch, a_photo
):
    """Deletion keeps these photos, and any pin on a waypoint's, so bytes
    landing after it would be served with no account behind them."""
    hiker, url, router = a_photo(client, db_session)
    assert client.put(url, content=_JPEG, headers=_jpeg(hiker)).status_code == 200
    [key] = _stored(r2)
    _watch_the_body_read(monkeypatch, router, db_engine, while_waiting=_delete_the_account(client, hiker))

    response = client.put(url, content=_JPEG + b"unseen", headers=_jpeg(hiker))

    assert response.status_code == 401
    assert _bytes_at(r2, key) == _JPEG


@pytest.mark.parametrize(
    ("a_photo", "model", "judged"),
    [
        (_a_waypoint_photo, PoiPhoto, ("pinned_at", "reviewed_at")),
        (_a_note_photo, FieldNote, ("photo_reviewed_at",)),
    ],
)
def test_a_photo_replaced_as_its_account_is_deleted_loses_the_pin_and_the_glance(
    client, db_engine, db_session, r2, monkeypatch, a_photo, model, judged
):
    """The put overwrites the picture a moderator saw, and the upload is then
    refused, so nothing after the put can take the judgement back."""
    hiker, url, _router = a_photo(client, db_session)
    assert client.put(url, content=_JPEG, headers=_jpeg(hiker)).status_code == 200
    db_session.query(model).update(dict.fromkeys(judged, utc_now()))
    db_session.commit()
    db_session.close()
    _watch_the_put(monkeypatch, db_engine, during_the_put=_delete_the_account(client, hiker))

    response = client.put(url, content=_JPEG + b"unseen", headers=_jpeg(hiker))

    assert response.status_code == 401
    [key] = _stored(r2)
    assert _bytes_at(r2, key) == _JPEG + b"unseen"
    row = db_session.query(model).one()
    assert [getattr(row, column) for column in judged] == [None] * len(judged)


def test_a_refused_replacement_of_an_old_address_photo_leaves_only_the_old_object(client, db_engine, db_session, r2, monkeypatch):
    """A photo uploaded before `keyed_by_id` is served from its contributor's
    key, so a refused replacement landed beside it, under a key no row uses,
    and has to be taken back out."""
    hiker = _an_old_address_photo(client, db_session, r2)
    _watch_the_put(monkeypatch, db_engine, during_the_put=_delete_the_account(client, hiker))

    response = client.put(f"/waypoints/{_POI}/photos/mine", content=_JPEG + b"unseen", headers=_jpeg(hiker))

    assert response.status_code == 401
    assert _stored(r2) == [legacy_poi_photo_key(_POI, hiker)]


# --- Rows no route deletes ----------------------------------------------------
#
# Nothing in this backend deletes a report or a field note: no route, no
# cascade, no job (account deletion keeps both - app/core/account_deletion.py).
# So the two tests below delete one by SQL, and are kept for what they hold:
# a row gone by any means is a 404 with nothing left in the bucket, not the
# StaleDataError and stored object it used to be.


def test_a_report_deleted_while_its_photo_arrives_is_not_written_to(client, db_engine, db_session, r2, monkeypatch):
    """A state no route produces - see above - made by SQL. It once claimed
    to cover an account deleted mid-upload as well; account deletion keeps
    the report, so that is not this state."""
    hiker = str(uuid.uuid4())
    report_id = _file_report(client, hiker)

    def delete_it():
        db_session.query(Report).filter(Report.id == report_id).delete()
        db_session.commit()

    _watch_the_body_read(monkeypatch, reports_router, db_engine, while_waiting=delete_it)

    response = client.put(f"/reports/{report_id}/photos/1", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 404
    assert _stored(r2) == []


def test_a_note_deleted_while_its_photo_arrives_is_not_written_to(client, db_engine, db_session, r2, monkeypatch):
    """A state no route produces either, made by SQL."""
    hiker = str(uuid.uuid4())
    note_id = _file_note(client, hiker)

    def delete_it():
        db_session.query(FieldNote).filter(FieldNote.id == note_id).delete()
        db_session.commit()

    _watch_the_body_read(monkeypatch, field_notes_router, db_engine, while_waiting=delete_it)

    response = client.put(f"/field-notes/{note_id}/photo", content=_JPEG, headers=_jpeg(hiker))

    assert response.status_code == 404
    assert _stored(r2) == []


# --- The issue's second acceptance criterion ---------------------------------
#
# "The fifteen-upload scenario serves `GET /closures` normally." The issue's
# fifteen ran against the default pool - five plus ten overflow, a 30 s wait
# for a connection - and the review ran it again with the put slowed
# instead of the body. This is the same shape at a size that passes in about
# two seconds: a pool of 2 with no overflow, and 4 uploads, twice the pool, so
# if each upload held a connection the pool would be gone with uploads still
# queued behind it. The wait for a connection is cut to 10 s. Nothing in the
# passing run comes near it - while the uploads are parked it checks nothing
# out at all - and it bounds the failing run: measured 2026-10-29, 32 s with
# the routers from main (aad6cd17), 17 s with those from 6153efcb.
#
# Deterministic rather than timed: every body sends its first bytes and then
# waits on an event, every R2 put waits on another, and `GET /closures` is
# asked only once all four uploads are parked at one of them (or 5 s have
# passed, which happens only when some of them could not get that far).

_POOL_SIZE = 2
_UPLOADS = 2 * _POOL_SIZE
_CHECKOUT_TIMEOUT_SECONDS = 10
_PARKED_WITHIN_SECONDS = 5


async def _until(condition, within: float) -> None:
    """Wait until `condition()` holds or `within` seconds pass. Never raises:
    the assertions after it say what was true when it stopped."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + within
    while not condition() and loop.time() < deadline:
        await asyncio.sleep(0.01)


def test_get_closures_is_answered_while_uploads_wait_on_slow_phones_and_a_slow_r2(db_engine, db_session, r2, monkeypatch):
    uploads = []
    for _ in range(_UPLOADS):
        hiker = make_profile(db_session, Role.hiker).id
        report_id = str(uuid.uuid4())
        db_session.add(
            Report(
                id=report_id,
                reporter_id=hiker,
                type=ReportType.blowdown,
                reporter_type=ReporterType.thru,
                visibility=Visibility.public,
            )
        )
        db_session.commit()
        uploads.append((hiker, report_id))
    db_session.close()

    small_pool = create_engine(
        settings.database_url, pool_size=_POOL_SIZE, max_overflow=0, pool_timeout=_CHECKOUT_TIMEOUT_SECONDS
    )
    sessions = sessionmaker(autocommit=False, autoflush=False, bind=small_pool)

    def small_pool_db():
        session = sessions()
        try:
            yield session
        finally:
            session.close()

    monkeypatch.setitem(app.dependency_overrides, get_db, small_pool_db)

    # A slow R2: every put waits for the gate. Bounded, so a broken run
    # cannot hang the suite.
    put_gate = threading.Event()
    parked_puts: list[int] = []
    real_client = photos_core._client

    def slow_put():
        parked_puts.append(1)
        put_gate.wait(timeout=60)

    monkeypatch.setattr(photos_core, "_client", lambda: _WatchedR2(real_client(), slow_put, deletes_fail=False))

    async def scenario():
        body_gate = asyncio.Event()
        parked_bodies: list[int] = []

        async def slow_phone():
            yield _JPEG[:4]
            # The route has asked for more and is waiting, as it would on a
            # phone with one bar.
            parked_bodies.append(1)
            await body_gate.wait()
            yield _JPEG[4:]

        async def probe(parked: list[int]) -> tuple[int, int, int]:
            checked_out = small_pool.pool.checkedout()
            response = await http.get("/closures")
            return len(parked), checked_out, response.status_code

        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            sent = [
                asyncio.create_task(http.put(f"/reports/{report_id}/photos/1", content=slow_phone(), headers=_jpeg(hiker)))
                for hiker, report_id in uploads
            ]
            try:
                await _until(lambda: len(parked_bodies) == _UPLOADS, within=_PARKED_WITHIN_SECONDS)
                while_the_bodies_arrive = await probe(parked_bodies)
                body_gate.set()
                await _until(lambda: len(parked_puts) == _UPLOADS, within=_PARKED_WITHIN_SECONDS)
                while_r2_stores_them = await probe(parked_puts)
            finally:
                body_gate.set()
                put_gate.set()
                answers = await asyncio.gather(*sent, return_exceptions=True)
        return while_the_bodies_arrive, while_r2_stores_them, answers

    try:
        while_the_bodies_arrive, while_r2_stores_them, answers = asyncio.run(scenario())
    finally:
        small_pool.dispose()

    # (uploads parked, connections checked out, GET /closures status) at each
    # probe. The routers from main answered (2, 2, 500) at the first; those
    # from 6153efcb passed it and answered (2, 2, 500) at the second.
    assert while_the_bodies_arrive == (_UPLOADS, 0, 200)
    assert while_r2_stores_them == (_UPLOADS, 0, 200)
    assert [getattr(answer, "status_code", repr(answer)) for answer in answers] == [200] * _UPLOADS


# --- The R2 client ------------------------------------------------------------


def test_the_r2_client_uses_this_apps_timeouts_and_retries_not_botocores(r2):
    """botocore's defaults - 60 s to connect, 60 s per read, five tries - let a
    silent R2 hold an upload for minutes, and an upload in the put, though it
    holds no connection now, holds one of the forty worker threads every `def`
    route shares. The numbers and their basis are app/core/photos.py's; this
    holds that they are wired in."""
    config = photos_core._client().meta.config

    assert config.connect_timeout == photos_core.R2_CONNECT_TIMEOUT_SECONDS
    assert config.read_timeout == photos_core.R2_READ_TIMEOUT_SECONDS
    assert config.retries == {"mode": "standard", "total_max_attempts": photos_core.R2_ATTEMPTS}
