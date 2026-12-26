"""`/clubs/{slug}/inventory/queue` and the four review verbs.

#1989 — The club's chain reviews: accept, send back, merge, not ours, each
with a note and an audit column, and a section supervisor sees only their
sections. features/STRUCTURE_INVENTORY.md's rule 5: **the club's own chain
reviews, not a global moderator.**

Who reviews is `require_inventory_reviewer` (app/core/inventory_access.py):
the Local Chair, meaning any approved club admin, reviews everything; a
section supervisor reviews the records whose structure sits in a section
under their role, and nothing else. A record whose structure has no section
is the Chair's alone.

**Refusals.** A record that does not exist, or is another club's, is a 404,
as a photo link is. A record at this club in a section the caller does not
supervise is a 403: they are a reviewer here, so saying the record exists
tells them nothing their own queue would not, and the issue's acceptance
line asks for exactly that status.

**Each verb moves a record out of `submitted` once.** A second verb on the
same record is a 409 naming the state it is in, so two reviewers acting at
once cannot both win: the row is locked for the decision. A record that was
sent back stays sent back here; the volunteer's corrected visit is a new
record, because nothing is overwritten (rule 1).

**Nothing here edits what the volunteer recorded.** Accept writes the
server's mile beside the point (#1987 — The server computes an observation's
mile and distance to the line from the club's own section geometry, and
stores both beside the raw point), and every verb writes the three audit
columns. Merge changes the *structure* the record was a visit to and never
the record (rule: "it joins two structures and never edits an observation").

**Nothing here notifies anybody.** OurHike sends no notifications
(client/src/test/noNotifications.test.ts). The Unsafe email is #1992 — An
Unsafe observation sends the Local Chair one email when mail is on, and
nothing else, and is sent on upload, not on review.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import case
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.inventory_access import InventoryReviewer, require_inventory_reviewer
from app.core.time import utc_now
from app.core.trail_axis import place_observation, place_structure
from app.db.session import get_db
from app.models.inventory import (
    Condition,
    InventoryObservation,
    InventoryStructure,
    ReviewState,
    StructureKind,
    StructureStatus,
)
from app.schemas.inventory_review import (
    AcceptIn,
    MergeIn,
    NotOursIn,
    QueueItem,
    QueueOut,
    ReturnIn,
    ReviewOut,
)

router = APIRouter(tags=["inventory"])

# The `<kind>` part of a structure's code. Seven are the design's own, read
# off the handoff's inventory mock (features/structure-inventory-handoff/
# copy/Inventory.txt: BR, PU, SH, PR, WS, ST, SG). The other five - CS, BL,
# KI, PK, OT - are @unvalidated picks made here: what would settle them is
# the club's own list, if it already numbers campsites or kiosks some way.
KIND_CODES: dict[StructureKind, str] = {
    StructureKind.bridge: "BR",
    StructureKind.puncheon: "PU",
    StructureKind.shelter: "SH",
    StructureKind.privy: "PR",
    StructureKind.campsite: "CS",
    StructureKind.water: "WS",
    StructureKind.blaze: "BL",
    StructureKind.sign: "SG",
    StructureKind.kiosk: "KI",
    StructureKind.parking: "PK",
    StructureKind.steps: "ST",
    StructureKind.other: "OT",
}

# The queue's page. 100 is a bound, not a measurement: the handoff's mock
# shows 14 to review and 118 accepted for one section-sized club.
QUEUE_PAGE_DEFAULT = 100
QUEUE_PAGE_MAX = 500

# A code taken by another accept between our read and our write is retried
# this many times against the codes as they now stand. Two is plenty for a
# club's reviewers; the number is a bound, not a finding.
CODE_RETRIES = 2


def next_code(db: Session, club_id: str, kind: StructureKind) -> str:
    """`<KIND>-<n>`, one past the highest number this club has used for the kind.

    **The design's code is `<trail>-<state>-<kind>-<n>`, and the server
    builds only the last two parts**, because the registry holds neither of
    the first two: `OrgTrail` has a name and no short code, and nothing in
    `app/models/org_registry.py` records a US state. Building `AT-NY-` from
    a trail's name and a point's latitude would be a guess written into an
    identifier, which is the worse thing for a code to be. A reviewer who
    wants the long form sends it as `code` on the first accept, and the
    numbering here counts those too: `AT-NY-BR-014` makes the next bridge
    `BR-015`, so a club mixing the two never reuses a number.

    Three digits, as the design's example has. A club past 999 of one kind
    gets four; nothing truncates.
    """
    prefix = KIND_CODES[kind]
    pattern = re.compile(rf"(?:^|-){prefix}-(\d+)$")
    used = 0
    for (code,) in db.query(InventoryStructure.code).filter(
        InventoryStructure.club_id == club_id,
        InventoryStructure.code.like(f"%{prefix}-%"),
    ):
        match = pattern.search(code or "")
        if match:
            used = max(used, int(match.group(1)))
    return f"{prefix}-{used + 1:03d}"


def _out(observation: InventoryObservation, structure: InventoryStructure) -> ReviewOut:
    return ReviewOut(
        observation_id=observation.id,
        structure_id=observation.structure_id,
        review_state=observation.review_state,
        reviewed_by=observation.reviewed_by,
        reviewed_at=observation.reviewed_at,
        review_note=observation.review_note,
        mile=observation.mile,
        off_line_ft=observation.off_line_ft,
        structure_code=structure.code,
        structure_status=structure.status,
        merged_into_id=structure.merged_into_id,
    )


def _reviewable(db: Session, reviewer: InventoryReviewer, observation_id: str) -> tuple[InventoryObservation, InventoryStructure]:
    """The record, locked for the decision, and its structure - or the refusal."""
    observation = db.get(InventoryObservation, observation_id, with_for_update=True, populate_existing=True)
    if observation is None or observation.club_id != reviewer.access.club.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such record at this organization")
    structure = db.get(InventoryStructure, observation.structure_id, with_for_update=True, populate_existing=True)
    if not reviewer.may_review(structure.section_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="That record is in a section outside the ones under your role",
        )
    if observation.review_state != ReviewState.submitted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"That record has already been reviewed: it is {observation.review_state.value}",
        )
    return observation, structure


def _stamp(observation: InventoryObservation, reviewer: InventoryReviewer, state: ReviewState, note: str | None) -> None:
    observation.review_state = state
    observation.reviewed_by = reviewer.access.person_id
    observation.reviewed_at = utc_now()
    observation.review_note = note


def _decide(db: Session, decision: Callable[[], tuple[InventoryObservation, InventoryStructure]]) -> ReviewOut:
    """Runs a verb and commits it, retrying when an accept's code was taken meanwhile.

    The unique constraint on (club, code) is the only thing that can collide
    between two reviewers on two different records, and only on accept; the
    retry re-reads the codes and assigns the next one. Anything else that
    raises IntegrityError is not a race this function knows about, so the
    last attempt lets it through.
    """
    for attempt in range(CODE_RETRIES + 1):
        try:
            observation, structure = decision()
            db.commit()
        except HTTPException:
            # A refusal releases the row locks it took, rather than holding
            # them until the session closes.
            db.rollback()
            raise
        except IntegrityError:
            db.rollback()
            if attempt == CODE_RETRIES:
                raise
            continue
        db.refresh(observation)
        db.refresh(structure)
        return _out(observation, structure)
    raise AssertionError("unreachable")  # pragma: no cover


def _latest_accepted(db: Session, structure_id: str) -> InventoryObservation | None:
    """The structure's latest accepted visit by when it was recorded on the phone.

    `captured_at`, not upload time: a record kept offline for three days and
    accepted today is still the older visit. The upload time then the id
    break a tie, so the answer is the same on every run.
    """
    return (
        db.query(InventoryObservation)
        .filter(
            InventoryObservation.structure_id == structure_id,
            InventoryObservation.review_state == ReviewState.accepted,
        )
        .order_by(
            InventoryObservation.captured_at.desc(),
            InventoryObservation.created_at.desc(),
            InventoryObservation.id.desc(),
        )
        .first()
    )


@router.post("/clubs/{slug}/inventory/observations/{observation_id}/accept", response_model=ReviewOut)
def accept_observation(
    observation_id: str,
    payload: AcceptIn,
    reviewer: InventoryReviewer = Depends(require_inventory_reviewer),
    db: Session = Depends(get_db),
) -> ReviewOut:
    """Accept a record: it becomes part of its structure's history.

    In order: the record's mile and distance off the line are placed from
    its own point (`place_observation`); the structure moves to its latest
    accepted visit's point and is placed again from there (`place_structure`),
    which can move it into another section; and a structure with no code
    gets one. A point the club's lines cannot place keeps a blank mile.

    **A record on a structure since merged is refused**, rather than
    accepted onto a structure the inventory no longer counts: merge it into
    the same structure instead, which keeps it as a visit to the thing it
    was.
    """

    def decision() -> tuple[InventoryObservation, InventoryStructure]:
        observation, structure = _reviewable(db, reviewer, observation_id)
        if structure.status == StructureStatus.merged:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="That record's structure was merged into another. Merge this record into it too.",
            )
        if payload.code is not None and structure.code is not None and payload.code != structure.code:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"That structure is already {structure.code}. A code is given once, on its first accept.",
            )
        _stamp(observation, reviewer, ReviewState.accepted, payload.note)
        place_observation(db, observation)
        db.flush()

        latest = _latest_accepted(db, structure.id)
        structure.lat, structure.lon = latest.lat, latest.lon
        place_structure(db, structure)

        if structure.code is None:
            if payload.code is not None:
                taken = (
                    db.query(InventoryStructure.id)
                    .filter(InventoryStructure.club_id == structure.club_id, InventoryStructure.code == payload.code)
                    .first()
                )
                if taken is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"{payload.code} is already another structure's code at this organization",
                    )
                structure.code = payload.code
            else:
                structure.code = next_code(db, structure.club_id, structure.kind)
        return observation, structure

    return _decide(db, decision)


@router.post("/clubs/{slug}/inventory/observations/{observation_id}/return", response_model=ReviewOut)
def return_observation(
    observation_id: str,
    payload: ReturnIn,
    reviewer: InventoryReviewer = Depends(require_inventory_reviewer),
    db: Session = Depends(get_db),
) -> ReviewOut:
    """Send a record back to its volunteer, with the note saying why."""

    def decision() -> tuple[InventoryObservation, InventoryStructure]:
        observation, structure = _reviewable(db, reviewer, observation_id)
        _stamp(observation, reviewer, ReviewState.returned, payload.note)
        return observation, structure

    return _decide(db, decision)


def _end_of_merges(db: Session, structure: InventoryStructure) -> InventoryStructure:
    """Follows a structure's merges to the one it finally is.

    Each structure is seen once, so a loop somebody made by hand is refused
    rather than followed forever - the upload's rule (app/routers/inventory.py,
    `_structure_for`).
    """
    seen = {structure.id}
    while structure.status == StructureStatus.merged and structure.merged_into_id is not None:
        target = db.get(InventoryStructure, structure.merged_into_id)
        if target is None or target.id in seen:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="That structure's merges do not end at a structure in the inventory",
            )
        seen.add(target.id)
        structure = target
    return structure


@router.post("/clubs/{slug}/inventory/observations/{observation_id}/merge", response_model=ReviewOut)
def merge_observation(
    observation_id: str,
    payload: MergeIn,
    reviewer: InventoryReviewer = Depends(require_inventory_reviewer),
    db: Session = Depends(get_db),
) -> ReviewOut:
    """The record's structure turned out to be another one: join them.

    The record's structure becomes `merged`, pointing at the one it is, and
    the record is marked `merged`. **The record itself is untouched**: its
    `structure_id` still names the structure the volunteer saw, which is
    what they recorded, and `merged_into_id` carries the join. Every other
    record on that structure joins with it, because they were visits to the
    same thing.

    The structure merged into must be this club's, must not be the record's
    own, and must be one the reviewer could review too: a supervisor cannot
    attach their section's record to a structure in somebody else's.
    """

    def decision() -> tuple[InventoryObservation, InventoryStructure]:
        observation, structure = _reviewable(db, reviewer, observation_id)
        if structure.status == StructureStatus.merged:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="That record's structure is already merged into another",
            )
        target = db.get(InventoryStructure, str(payload.into_structure_id))
        if target is None or target.club_id != structure.club_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="That structure is not in this organization's inventory",
            )
        target = _end_of_merges(db, target)
        if target.id == structure.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A record cannot be merged into its own structure",
            )
        if not reviewer.may_review(target.section_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="That structure is in a section outside the ones under your role",
            )
        structure.status = StructureStatus.merged
        structure.merged_into_id = target.id
        _stamp(observation, reviewer, ReviewState.merged, payload.note)
        return observation, structure

    return _decide(db, decision)


@router.post("/clubs/{slug}/inventory/observations/{observation_id}/not-ours", response_model=ReviewOut)
def not_ours_observation(
    observation_id: str,
    payload: NotOursIn,
    reviewer: InventoryReviewer = Depends(require_inventory_reviewer),
    db: Session = Depends(get_db),
) -> ReviewOut:
    """Not this club's to keep: another club's structure, or not a structure.

    The record stays, marked, and its structure is left as it is. Whether a
    structure whose only record is `not_ours` should leave the inventory is
    the inventory screens' question (#2007 — Inventory and history: worst
    first, a history per structure, the Chair's note, CSV and GeoJSON), not
    this verb's.
    """

    def decision() -> tuple[InventoryObservation, InventoryStructure]:
        observation, structure = _reviewable(db, reviewer, observation_id)
        _stamp(observation, reviewer, ReviewState.not_ours, payload.note)
        return observation, structure

    return _decide(db, decision)


def _queue_item(observation: InventoryObservation, structure: InventoryStructure) -> QueueItem:
    return QueueItem(
        observation_id=observation.id,
        structure_id=structure.id,
        structure_kind=structure.kind,
        structure_code=structure.code,
        structure_status=structure.status,
        section_id=structure.section_id,
        volunteer_id=observation.volunteer_id,
        captured_at=observation.captured_at,
        uploaded_at=observation.created_at,
        offline=observation.offline,
        lat=observation.lat,
        lon=observation.lon,
        accuracy_m=observation.accuracy_m,
        readings_count=observation.readings_count,
        fix_source=observation.fix_source,
        same_as_structure_id=observation.same_as_structure_id,
        condition=observation.condition,
        problems=list(observation.problems or []),
        repair=observation.repair,
        timing=observation.timing,
        size_bucket=observation.size_bucket,
        size_measured=observation.size_measured,
        size_unit=observation.size_unit,
        size_method=observation.size_method,
        railings=observation.railings,
        notes=observation.notes,
        photo_count=observation.photo_count,
        report_id=observation.report_id,
        mile=observation.mile,
        off_line_ft=observation.off_line_ft,
        review_state=observation.review_state,
        reviewed_by=observation.reviewed_by,
        reviewed_at=observation.reviewed_at,
        review_note=observation.review_note,
    )


@router.get("/clubs/{slug}/inventory/queue", response_model=QueueOut)
def read_review_queue(
    state: ReviewState = ReviewState.submitted,
    section: str | None = None,
    limit: int = Query(QUEUE_PAGE_DEFAULT, ge=1, le=QUEUE_PAGE_MAX),
    offset: int = Query(0, ge=0),
    reviewer: InventoryReviewer = Depends(require_inventory_reviewer),
    db: Session = Depends(get_db),
) -> QueueOut:
    """The club's records in one review state, **Unsafe first**.

    `submitted` by default: the records waiting for somebody. `returned` is
    the "Sent back" tab and `accepted` the "Accepted" one.

    **A supervisor sees only the sections under their role**, always: with
    no `section`, the queue is those sections' records; naming a section
    outside them is a 403. A record whose structure has no section is the
    Chair's alone and never appears in a supervisor's queue.

    After Unsafe, oldest upload first, so nothing waits behind a stream of
    newer records; the id breaks a tie. That order is a choice made here,
    not the design's - the handoff's mock lists one section's records
    newest first - and @unvalidated: what would settle it is a Chair working
    a real queue.
    """
    club_id = reviewer.access.club.id
    if section is not None and not reviewer.may_review(section):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="That section is outside the ones under your role",
        )
    query = (
        db.query(InventoryObservation, InventoryStructure)
        .join(InventoryStructure, InventoryObservation.structure_id == InventoryStructure.id)
        .filter(InventoryObservation.club_id == club_id, InventoryObservation.review_state == state)
    )
    if section is not None:
        query = query.filter(InventoryStructure.section_id == section)
    elif reviewer.section_ids is not None:
        if not reviewer.section_ids:
            return QueueOut(items=[], total=0)
        query = query.filter(InventoryStructure.section_id.in_(reviewer.section_ids))

    total = query.count()
    unsafe_last = case((InventoryObservation.condition == Condition.unsafe, 0), else_=1)
    rows = query.order_by(unsafe_last, InventoryObservation.created_at, InventoryObservation.id).offset(offset).limit(limit).all()
    return QueueOut(items=[_queue_item(observation, structure) for observation, structure in rows], total=total)
