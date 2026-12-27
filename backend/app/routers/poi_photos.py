"""`/waypoints/{poi_id}/photos` - the community photo gallery behind rung 2.

See ../../../features/POI_PHOTOS.md ("Source 3: sharing, and becoming the
default") and #576. Browsing needs no account, matching every other browsing
endpoint; sharing and withdrawing require the identity the attribution and
the withdrawal promise both hang off.

The write path is the outbox's two-phase flush, the same shape report photos
use (#369): POST creates or replaces the caller's share row, PUT lands the
bytes. Either half retries safely - the row upserts on its (poi, contributor)
identity, and the object overwrites at its derived key. Order matters: a POST
re-run after the PUT clears `uploaded_at`, so the photo leaves the gallery until
the PUT is sent again (#1767 item 5).

What a hiker can do here: share, upload, withdraw, and report somebody
else's photo (#579's report path - the mechanism that keeps the rolling
twelve safe without pre-approval). The moderator's half - pin, unpin,
review, refuse - lives with the rest of the moderation workflow in
app/routers/moderation.py, the one review mechanism this app has.

Screening (#837) is not a gate anywhere by decision. What this path carries
of it is the phone's own flag arriving with a share, and the one narrow
consequence the queue mockups drew: a nudity flag holds the photo from the
gallery until one human glance. Held is not refused - the share succeeded,
the queue has it, and a moderator decides.
"""

import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import Date, cast, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, still_signed_in
from app.core.orm import release_before_waiting
from app.core.photos import (
    ALLOWED_CONTENT_TYPE,
    JPEG_MAGIC,
    MAX_PHOTO_BYTES,
    PhotoStorageUnavailable,
    delete_photo_object,
    discard_refused_upload,
    photo_storage_configured,
    photo_uploads_enabled,
    poi_photo_key,
    presigned_object_url,
    store_photo_object,
    stored_poi_photo_key,
)
from app.core.time import utc_now
from app.db.session import get_db
from app.models.poi_photo import PoiPhoto, PoiPhotoStatus
from app.models.preferences import UserPreferences
from app.models.profile import Profile
from app.routers.reports import read_capped_body
from app.schemas.poi_photo import PoiPhotoOut, PoiPhotoReport, PoiPhotoShare

router = APIRouter(prefix="/waypoints/{poi_id}/photos", tags=["poi-photos"])

# The gallery's shape (POI_PHOTOS.md, decided 2026-08-09): at most 3 pinned
# by the maintaining club, the 12 most recent community photos rolling
# beneath them, 15 total. The 12 ROLL so a gallery of a burned-down shelter
# heals within a season; a hard first-come cap would hold fifteen photographs
# of a building that no longer exists. PINNED_MAX is enforced where pinning
# happens (#579); ROLLING_WINDOW is enforced here, at upload, where the
# thirteenth photo arrives.
PINNED_MAX = 3
ROLLING_WINDOW = 12

# The cooling-off window (#577, drawn in the maintainer-adopted share-sheet
# mockups and settled here): a shared photo goes public TWO HOURS after its
# bytes land. Inside the window a withdrawal is a true undo - nobody ever
# saw the photo, so no copy exists and the CC licence has reached no one;
# after it, withdrawal remains available forever but stops being an undo.
# POI_PHOTOS.md sketched "hours, not days... a delay nobody would notice,
# since moderation already sits in that path", and two hours is that shape:
# the doc's own regret case is minutes-scale, and a gallery two hours
# behind the newest snapshot is a lag no hiker's decision turns on.
# Photos are never safety-relevant, so nothing time-critical is delayed.
COOLING_OFF_HOURS = 2

# What a POI id may look like before it goes into an object key. The real
# ids are the pipeline's "source:identifier" strings ("atc_shelters:abc");
# the guard exists because this is client-supplied text entering
# `poi-photos/{poi_id}/...`, and a slash or a dot-dot in it would let a
# caller address objects outside their derived key. Refused as not-found
# rather than catalogued: an id this store would never hold has no photos.
_POI_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9:_\-.]{0,127}")


def _checked_poi_id(poi_id: str) -> str:
    if _POI_ID_PATTERN.fullmatch(poi_id) is None or ".." in poi_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such waypoint.")
    return poi_id


# The longest anonymity window a share honours, in days.
#
# @unvalidated - ten years is a ceiling picked to be longer than any hike and
# far shorter than the arithmetic's own limit, not a design decision about
# how long a name may be withheld. It exists because `PreferencesIn` stores
# `anonymity_window_days` as an unbounded int (a bound there would be a new
# request constraint, which scripts/check_openapi_compat.py refuses), and
# `share_photo` used to add it to the clock unclamped: a stored 10**9 raised
# OverflowError out of `timedelta`, and the share came back a 500 instead of a
# photo. What would settle the number is the settings screen's own maximum,
# once the "Hide my name on reports for..." control (Settings.tsx, disabled
# today) offers one; until then any stored value past this masks for ten
# years, which is indistinguishable from "for ever" on this surface.
MAX_ANONYMITY_WINDOW_DAYS = 3650


def _anonymity_window_days(db: Session, profile_id: str) -> int:
    """The sharer's anonymity window, in days. Zero when unset - masking is
    opt-in, and the client's own default is 0 (lib/userPreferences.ts).
    Clamped at `MAX_ANONYMITY_WINDOW_DAYS`, so the value that reaches the
    clock arithmetic is always one it can do."""
    stored = db.get(UserPreferences, profile_id)
    if stored is None or not isinstance(stored.data, dict):
        return 0
    days = stored.data.get("anonymity_window_days", 0)
    # `bool` first, because it IS an int to `isinstance` and `True` read as a
    # one-day window (#1545). A bool is not a count of days; it is the unset
    # value's shape, and gets the unset value's answer.
    if isinstance(days, bool) or not isinstance(days, int) or days < 0:
        return 0
    return min(days, MAX_ANONYMITY_WINDOW_DAYS)


def _recency():
    """The rolling window's ordering key: capture date where claimed, else
    the share date. The same date the card prints, so what the gallery
    serves and what it evicts cannot disagree about which photo is newer."""
    return func.coalesce(PoiPhoto.taken, cast(PoiPhoto.shared_at, Date))


def _held():
    """A nudity flag waiting on its one human glance (#837): the photo
    exists, the queue can see it, and the gallery may not - the narrow hold
    the decided posture allows, reaching only what the phone itself
    flagged."""
    return (PoiPhoto.flagged == "nudity") & PoiPhoto.reviewed_at.is_(None)


def _not_held():
    """The gallery-side complement, spelled out rather than `~_held()`.

    NOT of the expression above is a three-valued-logic trap: for an
    unflagged row `flagged == 'nudity'` is NULL, the AND is NULL, and NOT
    NULL is still NULL - which a WHERE treats as false, silently filtering
    out every ordinary photo. Each disjunct here is null-safe.
    """
    return or_(
        PoiPhoto.flagged.is_(None),
        PoiPhoto.flagged != "nudity",
        PoiPhoto.reviewed_at.isnot(None),
    )


def _public_from():
    """When an upload becomes the gallery's to serve: its bytes landed at
    least the cooling-off window ago."""
    return utc_now() - timedelta(hours=COOLING_OFF_HOURS)


@router.post("", response_model=PoiPhotoOut, status_code=status.HTTP_201_CREATED)
def share_photo(
    poi_id: str,
    payload: PoiPhotoShare,
    db: Session = Depends(get_db),
    current_user: Profile = Depends(get_current_user),
):
    """Share (or replace) the caller's photo of this waypoint.

    One per person per POI is the row's identity, so a second share by the
    same hiker REPLACES their first rather than being refused - the design's
    self-healing rule, free here because the upsert and the overwriting
    object key are the same fact. Replacement clears any pin: a pin is a
    club's judgement about one photograph, and this is a different
    photograph.

    Refused without a trail name, because there is nothing to attribute:
    CC BY-SA's condition of use is the credit, and "usable, uncredited" is
    not a state the store admits. The sheet asks for the trail name before
    it offers the share, so an ordinary client never sees this.

    Two first shares by one hiker at the same moment both find no row and both
    insert one, and `uq_poi_photos_poi_contributor` refuses the second. That
    was a 500 (#2124 - Backend, pipeline and tool findings the 2026-12-25
    batch review filed together, item 6). The refused one now runs again,
    finds the row the other stored, and replaces it, which is what a second
    share does anyway.
    """
    poi_id = _checked_poi_id(poi_id)

    if current_user.display_name is None or current_user.display_name.strip() == "":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sharing a photo needs a trail name to credit it to. Set one first.",
        )

    # Plain values, because the rollback below expires `current_user`.
    contributor_id, trail_name = current_user.id, current_user.display_name
    try:
        return _record_the_share(db, poi_id, payload, contributor_id, trail_name)
    except IntegrityError:
        db.rollback()
        return _record_the_share(db, poi_id, payload, contributor_id, trail_name)


def _record_the_share(db: Session, poi_id: str, payload: PoiPhotoShare, contributor_id: str, trail_name: str) -> PoiPhotoOut:
    """Create or replace the share, and answer with it as stored.

    The row is read under its lock, so a withdrawal cannot delete it between
    this read and the commit, which was a 500. A withdrawal that got there
    first leaves no row, and this makes a new one. The answer is built before
    the commit because a withdrawal waiting for the lock deletes the row
    straight after it.
    """
    now = utc_now()
    window_days = _anonymity_window_days(db, contributor_id)
    masked_until = now + timedelta(days=window_days) if window_days > 0 else None

    photo = _the_callers_share(db, poi_id, contributor_id, lock=True)
    if photo is None:
        photo = PoiPhoto(poi_id=poi_id, contributor_id=contributor_id)
        db.add(photo)

    photo.taken = payload.taken
    photo.shared_at = now
    # The bytes for THIS share have not landed yet, whatever the previous
    # share had - serving the old photograph under the new date would be the
    # gallery lying about what it is showing.
    photo.uploaded_at = None
    photo.attribution_name = trail_name
    photo.masked_until = masked_until
    photo.status = PoiPhotoStatus.live
    photo.pinned_at = None
    photo.pinned_by = None
    photo.dismissed_at = None
    photo.dismissed_by = None
    # A replacement is a different photograph, so nothing decided about the
    # old one carries: not the pin (above), not a hiker's report against it,
    # not the human glance that cleared it, and not the old flag. What the
    # phone found in THIS photo is what arrives with this share.
    photo.flagged = payload.flagged
    photo.reported_at = None
    photo.reported_by = None
    photo.reported_reason = None
    photo.reviewed_at = None
    photo.reviewed_by = None

    db.flush()
    answer = PoiPhotoOut.from_row(photo, url=_url_or_placeholder(photo))
    db.commit()
    return answer


def _url_or_placeholder(photo: PoiPhoto) -> str:
    """A signed URL where storage is configured, else an empty string.

    Only the write path's own response ever carries the empty form - the
    public list refuses to serve rows it cannot sign at all. The sharer just
    sent the bytes themselves; an unusable URL costs them nothing, where a
    refused share would strand the outbox.
    """
    if not photo_storage_configured():
        return ""
    return presigned_object_url(stored_poi_photo_key(photo))


@router.put("/mine", response_model=PoiPhotoOut)
async def upload_shared_photo(
    poi_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: Profile = Depends(get_current_user),
):
    """Land the bytes for the caller's share of this waypoint.

    The same checks the report-photo upload runs, for the same reasons
    (#379): the body is capped as it streams, and JPEG is decided by the
    bytes' own magic rather than a header the client writes. The client
    re-encodes to 640px before upload (lib/poiPhotos.ts CARD_PHOTO_EDGE),
    so a body near the cap is a client that skipped the resize.

    Completing an upload is when the rolling window is enforced: beyond the
    newest ROLLING_WINDOW unpinned photos, the oldest are withdrawn from
    the gallery and the store - the self-healing eviction POI_PHOTOS.md
    chose over refusing the thirteenth share.
    """
    poi_id = _checked_poi_id(poi_id)
    # The checks, then the connection handed back before the wait for the
    # bytes (`release_before_waiting` says why). `_record_stored_share` looks
    # the share up again once the photo is in the bucket.
    uploader_id, photo_id = await run_in_threadpool(_share_checked_then_released, db, poi_id, current_user)

    if request.headers.get("content-type", "").split(";")[0].strip() != ALLOWED_CONTENT_TYPE:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Waypoint photos must be {ALLOWED_CONTENT_TYPE}.",
        )

    body = await read_capped_body(request, MAX_PHOTO_BYTES)
    if not body:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No photo in the request body.")
    if not body.startswith(JPEG_MAGIC):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Waypoint photos must be {ALLOWED_CONTENT_TYPE}.",
        )

    # The R2 put, the commits and the eviction's deletes are all blocking, so
    # they run off the event loop; `read_capped_body` is the only awaited part
    # (#1753).
    return await run_in_threadpool(_store_then_record, db, poi_id, body, uploader_id, photo_id)


def _share_checked_then_released(db: Session, poi_id: str, current_user: Profile) -> tuple[str, str]:
    """The checks, then the connection handed back; the caller's id and
    their share's id, as plain strings for the reason
    `reports._checked_then_released` gives. The share's id is what the
    object is keyed by (core/photos.py `poi_photo_key`)."""
    uploader_id = current_user.id
    photo = _photo_this_caller_may_upload(_the_callers_share(db, poi_id, uploader_id))
    photo_id = photo.id
    release_before_waiting(db)
    return uploader_id, photo_id


def _the_callers_share(db: Session, poi_id: str, uploader_id: str, *, lock: bool = False) -> PoiPhoto | None:
    """The caller's share row at this waypoint, if there is one; read `FOR
    UPDATE` when `lock`, so a withdrawal cannot delete it under the write."""
    query = db.query(PoiPhoto).filter(PoiPhoto.poi_id == poi_id, PoiPhoto.contributor_id == uploader_id)
    if lock:
        query = query.with_for_update().populate_existing()
    return query.one_or_none()


def _photo_this_caller_may_upload(photo: PoiPhoto | None) -> PoiPhoto:
    if not photo_uploads_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Photo storage is not configured on this server.",
        )

    if photo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Share the photo before uploading its bytes.",
        )
    return photo


def _store_then_record(db: Session, poi_id: str, body: bytes, uploader_id: str, photo_id: str) -> PoiPhotoOut:
    """The checks again now that the bytes are here, the put, holding no
    database connection, then the record step - the order
    `reports._store_then_record_photo` explains.

    The account is checked because the put overwrites, and how long the bytes
    took was the sender's choice: deletion keeps a shared photo and its pin,
    so a deleted account's bytes would otherwise be served as pinned
    (reproduced 2026-12-25; tests/test_upload_releases_connection.py). The
    share is checked because a photo withdrawn while its bytes arrive is
    better never stored than stored and taken back out, which R2 can fail to
    do."""
    photo = _the_callers_share(db, poi_id, uploader_id, lock=True)
    still_signed_in(db, uploader_id)
    _forget_the_pin_and_the_glance(_share_this_upload_began_on(photo, photo_id))
    release_before_waiting(db)

    key = poi_photo_key(poi_id, photo_id)
    try:
        store_photo_object(key, body)
    except PhotoStorageUnavailable as error:
        # `error.detail`, never `str(error)` - the message names the endpoint
        # and the endpoint names the account (app/core/photos.py).
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=error.detail) from error

    answer = _record_stored_share(db, poi_id, key, uploader_id, photo_id)

    _evict_beyond_rolling_window(db, poi_id)

    return answer


def _share_this_upload_began_on(photo: PoiPhoto | None, photo_id: str) -> PoiPhoto:
    """The share this upload began on, or the 404. A share withdrawn and made
    again while the bytes travelled is a new row with a new id."""
    return _photo_this_caller_may_upload(photo if photo is None or photo.id == photo_id else None)


def _forget_the_pin_and_the_glance(photo: PoiPhoto) -> None:
    """New bytes are a different picture from the one a moderator pinned or
    glanced at, so neither judgement carries. Without this the pin stayed on
    a photograph nobody had seen (#1918 — Backend findings the 2026-10-27
    pre-launch review filed together, item 1, measured there).

    Called on both sides of the put. Before it, because the put overwrites
    the picture they were about and the record step can still fail: the
    connection pool can be full, or the account deleted meanwhile. After it,
    because a click can land during the put, from a queue page drawn before
    it.

    A dismissal is left standing: it hides the photo, and new bytes do not
    earn it back. A retry of the same bytes clears a pin as well, and so does
    a put that then fails. That costs a moderator one more pin, or the photo
    itself where twelve newer ones have been shared since: without its pin,
    `_evict_beyond_rolling_window` counts it with the rest. The app never
    sends that bare retry. It shares again first.
    """
    photo.pinned_at = None
    photo.pinned_by = None
    photo.reviewed_at = None
    photo.reviewed_by = None


def _record_stored_share(db: Session, poi_id: str, key: str, uploader_id: str, photo_id: str) -> PoiPhotoOut:
    """Record a photo already in the bucket, in one short transaction on the
    locked share row, or refuse it and take the object back out.

    The same step as `reports._record_stored_photo`, which argues the lock
    and the refusal, and the one where the refusal is reachable through the
    API: `DELETE .../photos/mine` withdraws a share with a hard delete, and
    can land while the bytes are arriving or while R2 stores them. While the
    put ran between the check and the write, a withdrawal during it made the
    write an UPDATE of a deleted row - a 500 - and left the photograph its
    hiker had just withdrawn in the bucket. Now the write finds no row, the
    answer is a 404, and the object goes. Locked, because a withdrawal landing
    between this read and the write would otherwise be that 500 again.

    The account is checked again too (`still_signed_in`): account deletion
    keeps shared photos, with the trail name they were credited under, so a
    deleted account's in-flight upload used to land here and go public once
    its cooling-off window ended.

    The object stays only where a recorded photo is still using it: one key
    per share, so a refused upload to a share whose bytes already landed
    under that same key has overwritten them. A share withdrawn and made
    again while the bytes travelled is a new row with a new id, so this
    upload's key is nobody's, and the same 404 and discard apply.

    MOVING A PHOTO OFF THE LEGACY KEY (#1918 item 2). A row uploaded before
    the row-id key reads at the legacy key, which names its contributor.
    Recording this upload flips `keyed_by_id`, and the legacy object is then
    deleted, so a hiker's next upload is what takes their account id out of
    the bucket. A failed delete leaves it orphaned and unserved, the same as
    every other delete here.

    `keyed_by_id` alone decides that delete, never `uploaded_at`: the app
    shares again before it uploads, and that share clears `uploaded_at` while
    the old photo is still at the legacy key. The cost is one delete of a key
    that holds nothing, on the first upload of every new share.

    That delete comes straight after the commit and before anything that can
    fail, because no later upload would try it again. The commit has handed
    the connection back, so R2 is waited on with none held, and the answer is
    built before it, because a withdrawal can remove the row meanwhile.
    """
    photo = _the_callers_share(db, poi_id, uploader_id, lock=True)
    try:
        still_signed_in(db, uploader_id)
        _share_this_upload_began_on(photo, photo_id)
    except HTTPException:
        in_use = photo is not None and photo.id == photo_id and photo.keyed_by_id and photo.uploaded_at is not None
        db.rollback()
        if not in_use:
            discard_refused_upload(key)
        raise

    _forget_the_pin_and_the_glance(photo)
    legacy_key = None if photo.keyed_by_id else stored_poi_photo_key(photo)
    photo.uploaded_at = utc_now()
    photo.keyed_by_id = True
    answer = PoiPhotoOut.from_row(photo, url=_url_or_placeholder(photo))
    db.commit()
    if legacy_key is not None:
        try:
            delete_photo_object(legacy_key)
        except PhotoStorageUnavailable:
            pass
    return answer


def _evict_beyond_rolling_window(db: Session, poi_id: str) -> None:
    """Withdraw the oldest unpinned photos past the rolling twelve.

    Deletion, not hiding: "a POI holds at most 15 shared photos" is a claim
    about the store as much as the gallery, and it is what bounds the
    moderation surface at 45,000 decisions rather than an unbounded backlog.
    The evicted contributor may share again any time - the window is not a
    ban, it is recency doing its job.

    Rows first, objects second, per the direction of truth: an object whose
    delete fails is an orphan, never a served row pointing at nothing. No
    sweep exists to reclaim it, so it stays until somebody deletes it by hand
    (`delete_photo_object` says what record of its key there is).
    """
    excess = (
        db.query(PoiPhoto)
        .filter(
            PoiPhoto.poi_id == poi_id,
            PoiPhoto.status == PoiPhotoStatus.live,
            PoiPhoto.uploaded_at.isnot(None),
            PoiPhoto.pinned_at.is_(None),
            # A held photo neither fills a window slot nor gets evicted by
            # recency: it is a queue item waiting on a person, and deleting
            # it here would erase the decision it is waiting for.
            _not_held(),
        )
        .order_by(_recency().desc(), PoiPhoto.shared_at.desc(), PoiPhoto.id)
        .offset(ROLLING_WINDOW)
        .all()
    )
    if not excess:
        return

    keys = [stored_poi_photo_key(photo) for photo in excess]
    for photo in excess:
        db.delete(photo)
    db.commit()

    for key in keys:
        try:
            delete_photo_object(key)
        except PhotoStorageUnavailable:
            # The row is gone, which is the authoritative half; the object
            # is now an orphan, and nothing reclaims it (see the docstring).
            pass


@router.get("", response_model=list[PoiPhotoOut])
def list_photos(poi_id: str, db: Session = Depends(get_db)):
    """This waypoint's gallery, in the order the card shows it.

    The club's pins first (their own order of pinning - an editorial
    judgement, not a queue position), then the newest ROLLING_WINDOW
    community photos by the same recency the card prints. Anonymous by
    design, like every browsing endpoint: a shared photo is published, and
    the anonymity window is honoured by masking the credit, not by hiding
    the photograph.

    Two things a live upload can still be excluded for, both temporary:
    the cooling-off window (COOLING_OFF_HOURS - inside it a withdrawal is
    a true undo, so nothing is public yet), and a nudity hold waiting on a
    moderator's glance (#837). Both apply to the pinned branch too - a pin
    inside a photographer's cooling-off window would publish early and
    break the undo the sheet promised.

    An unconfigured deployment serves an empty gallery rather than URLs
    that cannot be signed - offline and not-configured land on the same
    honest answer the card already has, which is falling through the
    ladder.
    """
    poi_id = _checked_poi_id(poi_id)

    if not photo_storage_configured():
        return []

    servable = db.query(PoiPhoto).filter(
        PoiPhoto.poi_id == poi_id,
        PoiPhoto.status == PoiPhotoStatus.live,
        PoiPhoto.uploaded_at.isnot(None),
        PoiPhoto.uploaded_at <= _public_from(),
        _not_held(),
    )

    pinned = (
        servable.filter(PoiPhoto.pinned_at.isnot(None)).order_by(PoiPhoto.pinned_at.asc(), PoiPhoto.id).limit(PINNED_MAX).all()
    )
    rolling = (
        servable.filter(PoiPhoto.pinned_at.is_(None))
        .order_by(_recency().desc(), PoiPhoto.shared_at.desc(), PoiPhoto.id)
        .limit(ROLLING_WINDOW)
        .all()
    )

    return [PoiPhotoOut.from_row(photo, url=presigned_object_url(stored_poi_photo_key(photo))) for photo in [*pinned, *rolling]]


@router.delete("/mine", status_code=status.HTTP_204_NO_CONTENT)
def withdraw_photo(
    poi_id: str,
    db: Session = Depends(get_db),
    current_user: Profile = Depends(get_current_user),
):
    """Stop showing, and stop holding, the caller's photo of this waypoint.

    The product promise POI_PHOTOS.md splits from the licence: OurHike will
    stop showing the photo when asked - that half is kept here, by deleting
    the row and the object - while the CC BY-SA grant on copies already made
    is the half nobody can undo, and the share sheet said so before the
    photo was ever shared (#577).

    A hard delete, not a status: a withdrawal is the contributor's own act,
    and keeping a copy "for the record" of a photo someone asked us to stop
    holding would be the archive by another name. Idempotent - withdrawing
    a photo that is not there is a wish already granted, and the retrying
    outbox must be able to say it twice.

    The share is read under its lock, so a withdrawal that arrives while an
    upload is being recorded waits, and then deletes the key the photo has
    and not the one it had before.
    """
    poi_id = _checked_poi_id(poi_id)

    photo = _the_callers_share(db, poi_id, current_user.id, lock=True)
    if photo is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    key = stored_poi_photo_key(photo)
    db.delete(photo)
    db.commit()

    try:
        delete_photo_object(key)
    except PhotoStorageUnavailable:
        # Row gone, object orphaned. Half the promise is kept: "no longer
        # served" is true the moment the row is gone. "No longer held" is
        # broken until somebody deletes the object by hand, because no sweep
        # exists to do it (`delete_photo_object` says what record of its key
        # there is).
        pass

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{photo_id}/report", status_code=status.HTTP_204_NO_CONTENT)
def report_photo(
    poi_id: str,
    photo_id: str,
    payload: PoiPhotoReport,
    db: Session = Depends(get_db),
    current_user: Profile = Depends(get_current_user),
):
    """Flag a photo for the maintaining club (#579's report-this-photo path).

    This is the mechanism that makes the rolling twelve safe without
    pre-approval: the twelve go straight up, and they come down when
    somebody reports one and a moderator agrees. The photo STAYS on the
    card until that human look - the report sheet says so to the reporter's
    face, because promising it comes down sooner is a promise volunteer
    clubs cannot keep.

    Latest report wins and re-surfaces the row: a photo reviewed last month
    and reported again today is back in front of a person, because the
    second reporter may have seen what the first look missed. The exception
    is the same account reporting again after a moderator has looked (#1762):
    it has no new eyes to offer, so it changes nothing, and one account
    cannot put a decided photo back at the top of the queue by repeating
    itself. Two accounts taking turns still can; closing that needs a row
    per (photo, reporter), which this does not add. Requires an
    account, like every write - a report against somebody's photograph
    needs a reporter to weigh it by.
    """
    poi_id = _checked_poi_id(poi_id)

    photo = (
        db.query(PoiPhoto)
        .filter(
            PoiPhoto.id == photo_id,
            PoiPhoto.poi_id == poi_id,
            PoiPhoto.status == PoiPhotoStatus.live,
        )
        # Locked, so a withdrawal landing before the commit below waits for it
        # instead of deleting the row under it, which was a 500.
        .with_for_update()
        .one_or_none()
    )
    if photo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo not found")

    if photo.reported_by == current_user.id and photo.reviewed_at is not None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    photo.reported_at = utc_now()
    photo.reported_by = current_user.id
    photo.reported_reason = payload.reason
    photo.reviewed_at = None
    photo.reviewed_by = None
    db.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)
