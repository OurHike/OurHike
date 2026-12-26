"""Request and response models for a club's review of its survey records.

#1989 — The club's chain reviews: accept, send back, merge, not ours, each
with a note and an audit column, and a section supervisor sees only their
sections. `app/routers/inventory_review.py` is the behaviour; this is what
the wire carries.

**Nothing a reviewer sends edits what the volunteer recorded.** Every
request body here is a note and, for two verbs, one more field: the code a
structure is known by on accept, and the structure a record joins on merge.
There is no field for a condition, a size, a point or a mile, so a reviewer
who disagrees with a record sends it back rather than rewriting it (rule 1,
"nothing is overwritten").
"""

from __future__ import annotations

import uuid
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.time import UtcDatetime
from app.models.inventory import (
    Condition,
    FixSource,
    Repair,
    RepairTiming,
    ReviewState,
    SizeMethod,
    StructureKind,
    StructureStatus,
)
from app.schemas.common import NoteText

# A structure's readable code, like `AT-NY-BR-014`: capital letters and
# digits in dash-separated parts. 40 characters is a bound on input, not a
# finding about codes; the design's own example is 12.
StructureCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=40, pattern=r"^[A-Z0-9]+(-[A-Z0-9]+)*$"),
]

# A note the volunteer will read when their record comes back, so it has to
# say something: whitespace alone is refused.
RequiredNote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AcceptIn(_Body):
    note: NoteText | None = None
    # Only read on a structure's first accept, and only to replace the code
    # the server would assign (`app/routers/inventory_review.py`,
    # `next_code`). A structure that already has a code keeps it.
    code: StructureCode | None = None


class ReturnIn(_Body):
    """Send back: the record goes to its volunteer with this note, so the
    note is required."""

    note: RequiredNote


class MergeIn(_Body):
    into_structure_id: uuid.UUID
    note: NoteText | None = None


class NotOursIn(_Body):
    note: NoteText | None = None


class ReviewOut(BaseModel):
    """What a verb did, to the record and to its structure."""

    observation_id: str
    structure_id: str
    review_state: ReviewState
    reviewed_by: str
    reviewed_at: UtcDatetime
    review_note: str | None
    # The server's, from the club's own section line. Null when the club has
    # drawn none near the point: absent means unknown, never zero.
    mile: float | None
    off_line_ft: float | None
    structure_code: str | None
    structure_status: StructureStatus
    merged_into_id: str | None


class QueueItem(BaseModel):
    """One record in the review queue, with the structure it is a visit to.

    `size_method` travels beside every size so a bucket is never read as a
    tape measurement (rule 3).
    """

    observation_id: str
    structure_id: str
    structure_kind: StructureKind
    structure_code: str | None
    structure_status: StructureStatus
    section_id: str | None
    volunteer_id: str
    captured_at: UtcDatetime
    uploaded_at: UtcDatetime
    offline: bool
    lat: float
    lon: float
    accuracy_m: float
    readings_count: int
    fix_source: FixSource
    same_as_structure_id: str | None
    condition: Condition
    problems: list[str]
    repair: Repair
    timing: RepairTiming | None
    size_bucket: str | None
    size_measured: float | None
    size_unit: str | None
    size_method: SizeMethod | None
    railings: bool | None
    notes: str | None
    photo_count: int
    report_id: str | None
    mile: float | None
    off_line_ft: float | None
    review_state: ReviewState
    reviewed_by: str | None
    reviewed_at: UtcDatetime | None
    review_note: str | None


class QueueOut(BaseModel):
    items: list[QueueItem]
    # Every record matching the filters, not only this page's.
    total: int
