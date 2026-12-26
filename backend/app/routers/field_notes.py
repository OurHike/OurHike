"""`/field-notes` endpoints - dated observations about a place.

See ../../../features/FIELD_NOTES.md. Browsing (`GET`) needs no account,
matching every other browsing endpoint; writing (`POST`) requires a real
identity, because §4's corroboration rule counts *distinct accounts* and an
anonymous note cannot be counted, rate-limited, or hidden as part of a
pattern.

The moderation posture is the reverse of reports', argued in §5: a note is
visible the moment it lands, and moderators see only what is flagged. The
flag-and-hide endpoints at the bottom are that surface - and they also
answer SAYING_THANKS.md's deferred "abuse handling specifics", which asked
for exactly this shape and wanted it built once.
"""

import enum
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.assignments import stood_behind
from app.core.auth import get_current_user, get_current_user_optional, require_role, still_signed_in
from app.core.disputes import DISPUTE_DECAY_DAYS, DisputeInput, dispute_state
from app.core.edge_cache import shared_at_edge
from app.core.orm import commit_and_refresh, get_or_404, release_before_waiting
from app.core.photos import (
    ALLOWED_CONTENT_TYPE,
    JPEG_MAGIC,
    MAX_PHOTO_BYTES,
    PhotoStorageUnavailable,
    discard_refused_upload,
    note_photo_key,
    photo_uploads_enabled,
    store_photo_object,
)
from app.core.time import to_naive_utc, utc_now
from app.db.session import get_db
from app.models.club import Club
from app.models.field_note import FieldNote, NoteFlag, Observation
from app.models.maintainer_assignment import MaintainerAssignment
from app.models.profile import MODERATOR_ROLES, Profile
from app.models.waypoint_mile import WaypointMile
from app.routers.reports import read_capped_body
from app.schemas.dispute import DisputeOut
from app.schemas.field_note import (
    FieldNoteCreate,
    FieldNoteOut,
    FlaggedNoteOut,
    NoteFlagCreate,
)

router = APIRouter(tags=["field-notes"])

# How far back the unfiltered list reaches, and how many notes per place it
# carries. These mirror the bake's own bounds (pipeline/export_conditions.py)
# because the live read and the baseline must be the same document from two
# doors - an artifact that grows without bound is a download that eventually
# fails on the trail, and a live list with no bound is the same failure with
# a spinner in front of it.
#
# @unvalidated - both numbers. FIELD_NOTES.md's own open question: "K, and
# the time window... A number with a download size on one side and an
# offline hiker's context on the other; measurable once there is volume,
# guessable only badly before then." 90 days spans a season and 5 notes
# outlasts a contested weekend; what would settle them is real note volume
# per POI once hikers are writing any.
NOTES_WINDOW_DAYS = 90
NOTES_PER_POI = 5

# A card wants the place's whole recent story, not the map's cap - but still
# bounded, because "the full history is a live-only read" must not mean "an
# unbounded response" (same 50 MB reasoning as schemas/common.NoteText).
NOTES_PER_POI_DETAIL = 50


def _already_filed(db: Session, note_id: str, current_user: Profile) -> FieldNote | None:
    """The caller's own note under this id, if it is already stored.

    Same contract and same refusal as reports' `_already_filed`: a row
    belonging to somebody else raises rather than returns, so a guessed UUID
    is not a way to read another person's note (with its reporter_id) back.
    """
    existing = db.get(FieldNote, note_id)
    if existing is None:
        return None
    if existing.reporter_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That note id belongs to someone else.",
        )
    return existing


@router.post("/field-notes", response_model=FieldNoteOut, status_code=status.HTTP_201_CREATED)
def create_field_note(
    payload: FieldNoteCreate,
    response: Response,
    current_user: Profile = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FieldNoteOut:
    """File a note. Visible to every reader the moment this returns - the
    publish-now decision FIELD_NOTES.md §5 argues, not an oversight.

    Idempotent on `id`, exactly as `POST /reports` is (#243): re-sending a
    note that already arrived returns the stored one with `200` instead of
    filing a second copy, because the outbox's ordinary path is a send whose
    response never came back.
    """
    note_id = str(payload.id) if payload.id is not None else None

    if note_id is not None:
        settled = _already_filed(db, note_id, current_user)
        if settled is not None:
            response.status_code = status.HTTP_200_OK
            return FieldNoteOut.for_viewer(settled, current_user)

    now = utc_now()
    observed = to_naive_utc(payload.observed_at)

    note = FieldNote(
        **({"id": note_id} if note_id is not None else {}),
        reporter_id=current_user.id,
        poi_id=payload.poi_id,
        lat=payload.lat,
        lon=payload.lon,
        mile=payload.mile,
        observation=payload.observation,
        note=payload.note,
        observed_at=observed if observed is not None else now,
        posted_at=now,
        reporter_type=payload.reporter_type,
        # The phone's own verdict, stored with the note rather than with the
        # bytes (#879): the note flushes first, and a hold that arrived after
        # the photo would be applied to something already public.
        photo_flagged=payload.photo_flagged,
    )
    db.add(note)
    try:
        return FieldNoteOut.for_viewer(commit_and_refresh(db, note), current_user)
    except IntegrityError:
        # Two concurrent sends of the same id both saw "not filed yet" - the
        # exact race the retry path exists to produce (#265's lesson, applied
        # here from the start rather than after the 500).
        db.rollback()
        settled = _already_filed(db, note_id, current_user) if note_id is not None else None
        if settled is None:
            raise
        response.status_code = status.HTTP_200_OK
        return FieldNoteOut.for_viewer(settled, current_user)


@router.get("/field-notes", response_model=list[FieldNoteOut])
def list_field_notes(
    poi_id: str | None = None,
    db: Session = Depends(get_db),
    current_user: Profile | None = Depends(get_current_user_optional),
) -> list[FieldNoteOut]:
    """Visible notes, newest observation first.

    With `poi_id`: that place's recent story, for the card. Without: the
    map's working set - every place's most recent few inside the window,
    which is what the client rolls `last_confirmed_at` up from at render
    time (derive-don't-duplicate, FIELD_NOTES.md §3).

    Hidden notes are excluded for every caller, the author included. Unlike
    a submitted report - which has a "waiting" state its author watches - a
    hidden note has been removed by a person, and continuing to render it to
    its author would show them a map nobody else is seeing. Moderators read
    hidden notes through their own queue below, where hiding is reviewable
    and reversible.

    Ordering by `observed_at` leaks nothing the rows don't already say -
    every row carries it - which is why this list may be meaningfully
    ordered where `GET /reports` deliberately is not (see its comment on
    array order as a covert clock).
    """
    visible = FieldNote.hidden_at.is_(None)

    if poi_id is not None:
        rows = (
            db.query(FieldNote)
            .filter(visible, FieldNote.poi_id == poi_id)
            .order_by(FieldNote.observed_at.desc(), FieldNote.id)
            .limit(NOTES_PER_POI_DETAIL)
            .all()
        )
        return [FieldNoteOut.for_viewer(row, current_user) for row in rows]

    cutoff = utc_now() - timedelta(days=NOTES_WINDOW_DAYS)
    # Each place's most recent K. Notes with no poi_id get a partition each
    # (coalesced onto their own id) rather than sharing one bucket - they are
    # pin-less anchor notes, and five of them TOTAL would be a cap on the
    # wrong thing.
    ranked = (
        db.query(
            FieldNote.id.label("note_id"),
            func.row_number()
            .over(
                partition_by=func.coalesce(FieldNote.poi_id, FieldNote.id),
                order_by=(FieldNote.observed_at.desc(), FieldNote.id),
            )
            .label("recency_rank"),
        )
        .filter(visible, FieldNote.observed_at >= cutoff)
        .subquery()
    )
    rows = (
        db.query(FieldNote)
        .join(ranked, FieldNote.id == ranked.c.note_id)
        .filter(ranked.c.recency_rank <= NOTES_PER_POI)
        .order_by(FieldNote.observed_at.desc(), FieldNote.id)
        .all()
    )
    return [FieldNoteOut.for_viewer(row, current_user) for row in rows]


@router.post("/field-notes/{note_id}/flag", status_code=status.HTTP_201_CREATED)
def flag_field_note(
    note_id: str,
    payload: NoteFlagCreate,
    response: Response,
    current_user: Profile = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Ask for a moderator's eyes on a note.

    Auth required - a flag is testimony too, and an anonymous flood of them
    would be the cheapest way to get every note on a stretch pulled into the
    queue. One flag per account per note: flagging twice returns 200 and
    changes nothing, because the queue counts people, not taps.

    404 for a hidden note the same as for a missing one - it is already in
    front of a moderator, and distinguishing the two would confirm a removal
    to whoever caused it.
    """
    note = db.get(FieldNote, note_id)
    if note is None or note.hidden_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")

    if _existing_flag(db, note_id, current_user.id) is not None:
        response.status_code = status.HTTP_200_OK
        return {"status": "already flagged"}

    flag = NoteFlag(note_id=note_id, flagged_by=current_user.id, reason=payload.reason)
    db.add(flag)
    try:
        db.commit()
    except IntegrityError:
        # The lookup above and this insert are two statements, so two
        # concurrent flags from one account both see "not flagged yet" and
        # both insert - the #265 shape, at the one seam where losing the race
        # used to be silently counted rather than refused: before
        # `uq_note_flags_note_flagger` (#1545) both rows landed and the queue
        # sorted by taps. Now the loser's row is refused by the database, and
        # the winner's is exactly the row this account wanted, so the answer
        # is the same 200 a plain second tap gets.
        db.rollback()
        if _existing_flag(db, note_id, current_user.id) is None:
            raise
        response.status_code = status.HTTP_200_OK
        return {"status": "already flagged"}
    return {"status": "flagged"}


def _existing_flag(db: Session, note_id: str, flagger_id: str) -> NoteFlag | None:
    """This account's flag on this note, if it already holds one.

    A seam as much as a query: the race in `flag_field_note` is two requests
    inside one round trip, which a test cannot stage, so the test makes this
    lookup miss instead and lets the constraint refuse the insert for real.
    """
    return db.query(NoteFlag).filter(NoteFlag.note_id == note_id, NoteFlag.flagged_by == flagger_id).first()


@router.get("/disputes", response_model=list[DisputeOut], dependencies=[Depends(shared_at_edge)])
def list_disputes(db: Session = Depends(get_db)) -> list[DisputeOut]:
    """Places the field says are not there (#876, FIELD_NOTES.md §4).

    No auth, like every other browsing read: a hiker deciding whether to
    count on a spring needs this most when they have no account and no
    signal to make one.

    **Only corroborated disputes are served.** A single uncorroborated
    "it is gone" is already public as a NOTE - it is in the feed, on the
    card, in the hiker's own words - and that is the right weight for one
    person's observation. What this endpoint answers is the stronger claim
    the pin and the headline make, and one claim must never be able to
    make it: `core/disputes.py` is where that line sits.

    The identities never leave this process. `reporter_id` is what makes
    corroboration mean anything and is exactly what FieldNoteOut withholds
    (§6, #252) - so the rule runs here and a verdict goes out.
    """
    now = utc_now()
    # The window is applied here as well as in `dispute_state` (#1757): a note
    # older than DISPUTE_DECAY_DAYS can neither dispute (decay) nor clear (a
    # confirmation only clears a dispute older than itself, and every dispute
    # that still counts is inside the window), so dropping it changes no
    # verdict - `test_core_disputes.py` pins the rule - and keeps the scan from
    # growing with every note ever written.
    window_start = now - timedelta(days=DISPUTE_DECAY_DAYS)
    #
    # Only the five columns the rule reads, as plain rows rather than ORM
    # objects (#1918 — Backend findings the 2026-10-27 pre-launch review filed
    # together, item 11): a full FieldNote carries its text, photo key and
    # moderation columns, none of which a verdict reads, and building one per
    # note was most of this read's time and memory.
    notes = (
        db.query(
            FieldNote.poi_id,
            FieldNote.observation,
            FieldNote.reporter_id,
            FieldNote.observed_at,
            FieldNote.mile,
        )
        .filter(
            FieldNote.hidden_at.is_(None),
            FieldNote.poi_id.isnot(None),
            FieldNote.observation.isnot(None),
            FieldNote.observed_at >= window_start,
        )
        .all()
    )

    # Every current assignment, once, rather than a query per note: a
    # maintainer's word outweighs the count and the covering test is a range
    # check, so the whole table is cheaper than N lookups and stays correct
    # as it grows to a few hundred rows.
    #
    # Only the assignments something other than their own organization
    # stands behind (`core/assignments.py`'s `stood_behind`, #1635): one
    # note from a covering maintainer is enough to put "reported missing" on
    # a pin, so a self-registered organization's own row must not buy it.
    #
    # Grouped by maintainer, so `covers` reads only the reporter's own
    # stretches rather than every assignment for every note (#1918 item 11):
    # the answer is the same, since an assignment of anybody else's never
    # covered this reporter.
    today = utc_now().date()
    assignments = (
        db.query(MaintainerAssignment.maintainer_id, MaintainerAssignment.start_mile, MaintainerAssignment.end_mile)
        .join(Club, Club.id == MaintainerAssignment.club_id)
        .filter(
            stood_behind(),
            MaintainerAssignment.effective_from <= today,
            (MaintainerAssignment.effective_to.is_(None)) | (MaintainerAssignment.effective_to >= today),
        )
        .all()
    )
    stretches_by_maintainer: dict[str, list[tuple[float, float]]] = {}
    for maintainer_id, start_mile, end_mile in assignments:
        stretches_by_maintainer.setdefault(maintainer_id, []).append((start_mile, end_mile))

    # WHERE EACH WAYPOINT IS, not where its notes say they were written
    # (#1917 - A maintainer's note settles a water dispute anywhere on the
    # trail, because the covering check reads the mile the note's author
    # typed, not where the waypoint is). A note's `mile` is whatever the
    # author's client sent, so covering used to be a claim a maintainer could
    # make about any waypoint by typing a mile inside their own stretch.
    # `waypoint_miles` is loaded from the published export instead
    # (`load_waypoint_miles.py`).
    #
    # The whole table rather than an `IN` over this window's ids: it is one
    # row per published waypoint (3,024 in release 2026-10-10-2), and `IN`
    # binds a parameter per id, which Postgres caps at 65,535 - so a window
    # holding that many distinct `poi_id`s, which nothing stops one account
    # writing, would turn this read into a 500.
    waypoint_mile = dict(db.query(WaypointMile.poi_id, WaypointMile.mile).all())

    def covers(reporter_id: str, mile: float | None) -> bool:
        """Whether this reporter looks after the stretch this waypoint is on.

        No mile at all - an unloaded waypoint's confirmation, or a
        `not_found` that carried none - cannot be covered by anybody: an
        assignment is a range along the centerline, and treating "no mile" as
        covered would hand every maintainer a veto over every unplaced
        waypoint in the country. Such a note counts as anybody's, so it takes
        two people's notes to put a dispute on or take one off
        (`app/core/disputes.py`).
        """
        if mile is None:
            return False
        return any(start_mile <= mile <= end_mile for start_mile, end_mile in stretches_by_maintainer.get(reporter_id, ()))

    by_poi: dict[str, list[DisputeInput]] = {}
    for note in notes:
        disputes = note.observation is Observation.not_found
        mile = waypoint_mile.get(note.poi_id)
        # A WAYPOINT WITH NO LOADED MILE - every waypoint until the first load,
        # and each one a release adds until the next - is where the two
        # directions part. A maintainer's `not_found` may still put "reported
        # missing" on it from the mile they typed: the worst a wrong one does
        # is send a hiker on with extra water, the error app/core/disputes.py
        # accepts by design. Their confirmation may not take one off: that is
        # #1917's harm, a warning gone from a spring two people could not
        # find. Without this, a covering maintainer's lone `not_found` on an
        # unloaded waypoint said nothing at all - the missing warning, which
        # is the dangerous half.
        if mile is None and disputes:
            mile = note.mile
        by_poi.setdefault(note.poi_id, []).append(
            DisputeInput(
                reporter_id=note.reporter_id,
                observed_at=note.observed_at,
                disputes=disputes,
                maintainer=covers(note.reporter_id, mile),
            )
        )

    out: list[DisputeOut] = []
    for poi_id, inputs in sorted(by_poi.items()):
        state = dispute_state(inputs, now)
        if not state.reported_missing:
            continue
        out.append(
            DisputeOut(
                poi_id=poi_id,
                accounts=state.accounts,
                latest_at=state.latest,
                maintainer_said=state.maintainer_said,
            )
        )
    return out


@router.put("/field-notes/{note_id}/photo", response_model=FieldNoteOut)
async def upload_note_photo(
    note_id: str,
    request: Request,
    current_user: Profile = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FieldNoteOut:
    """Land the bytes for a note's photo (#879).

    The second half of the same two-phase flush every photo in this app uses
    (#369): the row, then the bytes, each retry-safe on its own. The row is
    what carries the observation, so a photo that never lands costs the
    picture and never the sentence.

    **The author only.** A note's photo is a claim about what THEY saw, and a
    second person's bytes under it would be a fabrication with a real
    person's reporter_type on it. Refused as 403 rather than 404: the note is
    public, so pretending it does not exist would be a lie about a row the
    caller can already read.

    The same checks the report and waypoint uploads run, for #379's reasons:
    the body is capped as it streams, and JPEG is decided by the bytes' own
    magic rather than by a header the client writes.
    """
    # The checks, then the connection handed back before the wait for the
    # bytes (`release_before_waiting` says why). `_record_stored_note_photo`
    # looks the note up again once the photo is in the bucket.
    uploader_id = await run_in_threadpool(_note_checked_then_released, db, note_id, current_user)

    if request.headers.get("content-type", "").split(";")[0].strip() != ALLOWED_CONTENT_TYPE:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Note photos must be {ALLOWED_CONTENT_TYPE}.",
        )

    body = await read_capped_body(request, MAX_PHOTO_BYTES)
    if not body:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No photo in the request body.")
    if not body.startswith(JPEG_MAGIC):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Note photos must be {ALLOWED_CONTENT_TYPE}.",
        )

    # The R2 put and the commit are blocking, so they run off the event loop;
    # `read_capped_body` is the only awaited part (#1753).
    return await run_in_threadpool(_store_then_record_note_photo, db, note_id, body, uploader_id)


def _note_checked_then_released(db: Session, note_id: str, current_user: Profile) -> str:
    """The checks, then the connection handed back; the caller's id, as a
    plain string for the reason `reports._checked_then_released` gives."""
    uploader_id = current_user.id
    _note_this_caller_may_upload_to(db.get(FieldNote, note_id), uploader_id)
    release_before_waiting(db)
    return uploader_id


def _note_this_caller_may_upload_to(note: FieldNote | None, uploader_id: str) -> FieldNote:
    """The note, if it exists, this caller wrote it, and there is a bucket.

    Handed the row, because it is looked up plainly before the body is read
    and locked once the photo is in the bucket (`_record_stored_note_photo`).
    """
    if note is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")

    if note.reporter_id != uploader_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A note's photo can only be added by whoever wrote the note.",
        )

    if not photo_uploads_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Photo storage is not configured on this server.",
        )
    return note


def _store_then_record_note_photo(db: Session, note_id: str, body: bytes, uploader_id: str) -> FieldNoteOut:
    """The checks again now that the bytes are here, the put, holding no
    database connection, then the record step - the order
    `reports._store_then_record_photo` explains."""
    note = db.get(FieldNote, note_id, with_for_update=True, populate_existing=True)
    still_signed_in(db, uploader_id)
    _forget_the_glance(_note_this_caller_may_upload_to(note, uploader_id))
    release_before_waiting(db)

    key = note_photo_key(note_id)
    try:
        store_photo_object(key, body)
    except PhotoStorageUnavailable as error:
        # `error.detail`, never `str(error)` - the message names the endpoint
        # and the endpoint names the account (app/core/photos.py).
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=error.detail) from error

    return _record_stored_note_photo(db, note_id, key, uploader_id)


def _forget_the_glance(note: FieldNote) -> None:
    """New bytes are a different picture from the one a moderator cleared, so
    a flagged note's photo is held until somebody looks again.

    Called on both sides of the put, for the reasons
    `poi_photos._forget_the_pin_and_the_glance` gives. The cost: the same
    photo sent twice is held again, and so is the old one after a put that
    fails. `read_note_queue` lists a note only once a hiker has flagged it or
    a moderator has hidden it, so nobody is asked to look.
    """
    note.photo_reviewed_at = None
    note.photo_reviewed_by = None


def _record_stored_note_photo(db: Session, note_id: str, key: str, uploader_id: str) -> FieldNoteOut:
    """Record a photo already in the bucket, in one short transaction on the
    locked note, or refuse it and take the object back out.

    The same step as `reports._record_stored_photo`, which argues the lock,
    the account check and the refusal; account deletion keeps a hiker's notes
    as it keeps their reports. The object stays only where a recorded photo
    is still using it: `notes/{id}.jpg` has one photo per note, so a refused
    upload to a note whose photo already landed has overwritten that photo.
    """
    note = db.get(FieldNote, note_id, with_for_update=True, populate_existing=True)
    try:
        uploader = still_signed_in(db, uploader_id)
        _note_this_caller_may_upload_to(note, uploader_id)
    except HTTPException:
        unrecorded = note is None or note.photo_uploaded_at is None
        db.rollback()
        if unrecorded:
            discard_refused_upload(key)
        raise

    _forget_the_glance(note)
    note.photo_uploaded_at = utc_now()
    commit_and_refresh(db, note)
    return FieldNoteOut.for_viewer(note, uploader)


@router.post("/field-notes/{note_id}/photo/review", response_model=FieldNoteOut)
def review_note_photo(
    note_id: str,
    current_user: Profile = Depends(require_role(*MODERATOR_ROLES)),
    db: Session = Depends(get_db),
) -> FieldNoteOut:
    """One human looked, and the photo is fine where it is.

    The glance a nudity hold is waiting for, and the whole reason the hold is
    defensible: #837 decided the on-device check flags and never decides, so
    "held" has to mean "held until somebody looks" rather than "refused by a
    model". Same verb and same meaning as the waypoint queue's `review`.

    Set once per picture: new bytes clear it (`_forget_the_glance`). Who FIRST
    cleared the picture now showing is the fact an audit needs, and a second
    call is a no-op rather than a rewrite - moderation.py's rule for every
    grant in this codebase.

    Deliberately NOT a takedown: a photo that should come down comes down
    with its note, through `hide`, because a note whose photo was the problem
    is a note somebody wrote to carry that photo.
    """
    note = get_or_404(db, FieldNote, note_id, detail="Note not found")

    if note.photo_reviewed_at is None:
        note.photo_reviewed_at = utc_now()
        note.photo_reviewed_by = current_user.id
    return FieldNoteOut.for_viewer(commit_and_refresh(db, note), current_user)


class QueueScope(str, enum.Enum):
    """What the moderation list covers - see read_note_queue."""

    flagged = "flagged"
    hidden = "hidden"
    all = "all"


def _queue_entry(db: Session, note: FieldNote, viewer: Profile) -> FlaggedNoteOut:
    flags = db.query(NoteFlag).filter(NoteFlag.note_id == note.id).order_by(NoteFlag.created_at, NoteFlag.id).all()
    return FlaggedNoteOut(
        note=FieldNoteOut.for_viewer(note, viewer),
        flag_count=len(flags),
        reasons=[flag.reason for flag in flags if flag.reason is not None and flag.reason.strip() != ""],
        hidden=note.hidden_at is not None,
    )


@router.get("/moderation/field-notes", response_model=list[FlaggedNoteOut])
def read_note_queue(
    scope: QueueScope = QueueScope.all,
    current_user: Profile = Depends(require_role(*MODERATOR_ROLES)),
    db: Session = Depends(get_db),
) -> list[FlaggedNoteOut]:
    """The notes needing or bearing a decision: flagged ones, and hidden ones.

    Flagged-and-visible is the work; hidden is the record, listed so a wrong
    removal is findable and reversible (§5: "a flagged note is hidden, never
    deleted, so a wrong removal is recoverable"). Most-flagged first within
    each, because three people saying so outranks one.
    """
    flagged_ids = db.query(NoteFlag.note_id).distinct()

    query = db.query(FieldNote)
    if scope is QueueScope.flagged:
        query = query.filter(FieldNote.hidden_at.is_(None), FieldNote.id.in_(flagged_ids))
    elif scope is QueueScope.hidden:
        query = query.filter(FieldNote.hidden_at.is_not(None))
    else:
        query = query.filter(FieldNote.hidden_at.is_not(None) | FieldNote.id.in_(flagged_ids))

    notes = query.all()
    entries = [_queue_entry(db, note, current_user) for note in notes]
    # Visible work before the archive of removals; most corroborated first;
    # id last so the order is deterministic under test.
    entries.sort(key=lambda entry: (entry.hidden, -entry.flag_count, entry.note.id))
    return entries


@router.post("/field-notes/{note_id}/hide", response_model=FlaggedNoteOut)
def hide_field_note(
    note_id: str,
    current_user: Profile = Depends(require_role(*MODERATOR_ROLES)),
    db: Session = Depends(get_db),
) -> FlaggedNoteOut:
    """Remove a note from every public read and from the next bake.

    Latest-wins on the trail columns, the dismissal convention (#658): "who
    took this down" means the operative removal. The row is kept - see the
    model. The bake clears it from the published baseline within a day,
    which is the honest cost CONDITIONS_DELIVERY.md already accepts.
    """
    note = get_or_404(db, FieldNote, note_id, detail="Note not found")
    note.hidden_at = utc_now()
    note.hidden_by = current_user.id
    return _queue_entry(db, commit_and_refresh(db, note), current_user)


@router.post("/field-notes/{note_id}/unhide", response_model=FlaggedNoteOut)
def unhide_field_note(
    note_id: str,
    current_user: Profile = Depends(require_role(*MODERATOR_ROLES)),
    db: Session = Depends(get_db),
) -> FlaggedNoteOut:
    """Put a wrongly-removed note back - the recoverability §5 promises.

    The flags stay: they are the record of why somebody looked, and a note
    unhidden over them reads in the queue as reviewed rather than as never
    questioned.
    """
    note = get_or_404(db, FieldNote, note_id, detail="Note not found")
    note.hidden_at = None
    note.hidden_by = None
    return _queue_entry(db, commit_and_refresh(db, note), current_user)
