"""A club's review of its survey records: the queue and its four verbs.

#1989 — The club's chain reviews: accept, send back, merge, not ours, each
with a note and an audit column, and a section supervisor sees only their
sections.

Who reaches each endpoint at all is test_org_permission_matrix.py's job.
This file holds what the issue's acceptance line asks for - a supervisor
reviewing a record in a section that is not under their role gets 403 - and
the behaviour behind each verb: what accept places and numbers, that merge
joins structures and never edits a record, and that each record leaves
`submitted` once.

The world is one club with two drawn sections a few miles apart. The
supervisor's role reaches `north` and not `south`; the Chair (an approved
admin) reaches both.
"""

from __future__ import annotations

import datetime
import json
import uuid

import pytest

from app.core.time import utc_now
from app.models.club import OrgState
from app.models.inventory import (
    Condition,
    InventoryClubSettings,
    InventoryEnrollment,
    InventoryObservation,
    InventoryStructure,
    Repair,
    ReviewState,
    StructureKind,
    StructureStatus,
)
from tests.factories import make_admin, make_assignment, make_org, make_profile, make_role, make_section
from tests.tokens import auth_headers

# Two straight east-west lines near Harriman, about 1.04 mi each, 0.2 degrees
# of latitude (about 14 mi) apart: far enough that a point on one is past
# trail_axis's 3 mi gate from the other.
NORTH_LAT, SOUTH_LAT = 41.44, 41.24
WEST_LON, EAST_LON, MID_LON = -74.10, -74.08, -74.09


def _line(lat: float) -> str:
    return json.dumps({"type": "LineString", "coordinates": [[WEST_LON, lat], [EAST_LON, lat]]})


@pytest.fixture
def world(db_session):
    club = make_org(db_session, state=OrgState.claimed)
    north = make_section(db_session, club, name="North", start_mile=10.0, end_mile=11.0, geometry=_line(NORTH_LAT))
    south = make_section(db_session, club, name="South", start_mile=20.0, end_mile=21.0, geometry=_line(SOUTH_LAT))

    chair_role = make_role(db_session, club, name="Trails chair")
    crew_role = make_role(db_session, club, name="Maintainer", reports_to_role_id=chair_role.id)

    chair = make_profile(db_session)
    supervisor = make_profile(db_session)
    crew = make_profile(db_session)
    lonely_supervisor = make_profile(db_session)
    volunteer = make_profile(db_session)
    make_admin(db_session, club, chair, is_codeowner=False)
    make_assignment(db_session, club, supervisor, role=chair_role, section=north)
    make_assignment(db_session, club, crew, role=crew_role, section=north)

    # A supervisor of a role whose crews hold no section yet.
    lead_role = make_role(db_session, club, name="Crew lead")
    make_role(db_session, club, name="Crew", reports_to_role_id=lead_role.id)
    make_assignment(db_session, club, lonely_supervisor, role=lead_role)

    db_session.add(InventoryClubSettings(club_id=club.id, waiver_text="Words.", waiver_version="2026-1"))
    db_session.add(
        InventoryEnrollment(
            club_id=club.id,
            person_id=volunteer.id,
            waiver_version="2026-1",
            typed_name="Pat R.",
            training_completed_at=utc_now(),
        )
    )
    db_session.commit()
    return {
        "club": club,
        "north": north,
        "south": south,
        "chair": chair,
        "supervisor": supervisor,
        "lonely_supervisor": lonely_supervisor,
        "volunteer": volunteer,
        "base": f"/clubs/{club.slug}/inventory",
    }


def _structure(db_session, world, *, section=None, lat=NORTH_LAT, kind=StructureKind.bridge, **fields):
    structure = InventoryStructure(
        club_id=world["club"].id,
        kind=kind,
        lat=lat,
        lon=MID_LON,
        section_id=section.id if section is not None else None,
        created_by=world["volunteer"].id,
        **fields,
    )
    db_session.add(structure)
    db_session.commit()
    return structure


def _record(db_session, world, structure, *, lat=None, lon=MID_LON, **fields):
    lat = structure.lat if lat is None else lat
    observation = InventoryObservation(
        **{
            "structure_id": structure.id,
            "club_id": structure.club_id,
            "volunteer_id": world["volunteer"].id,
            "captured_at": datetime.datetime(2026, 11, 2, 10, 14),
            "lat": lat,
            "lon": lon,
            "accuracy_m": 4.3,
            "readings_count": 1,
            "readings_seconds": 0,
            "readings": [{"lat": lat, "lon": lon, "acc": 4.3, "t": 0}],
            "condition": Condition.poor,
            "repair": Repair.major,
            **fields,
        }
    )
    db_session.add(observation)
    db_session.commit()
    return observation


def _verb(client, world, who, record, verb, body=None):
    return client.post(
        f"{world['base']}/observations/{record.id}/{verb}",
        json={} if body is None else body,
        headers=auth_headers(world[who].id),
    )


def _queue(client, world, who, **params):
    return client.get(f"{world['base']}/queue", params=params, headers=auth_headers(world[who].id))


def _ids(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["observation_id"] for item in response.json()["items"]]


# --- The issue's acceptance line ------------------------------------------


@pytest.mark.parametrize(
    ("verb", "body"),
    [
        ("accept", {}),
        ("return", {"note": "Which brook is this?"}),
        ("not-ours", {}),
    ],
)
def test_a_supervisor_reviewing_a_record_in_a_section_not_under_their_role_gets_403(client, db_session, world, verb, body):
    record = _record(db_session, world, _structure(db_session, world, section=world["south"], lat=SOUTH_LAT))

    response = _verb(client, world, "supervisor", record, verb, body)

    assert response.status_code == 403
    db_session.refresh(record)
    assert record.review_state == ReviewState.submitted
    assert record.reviewed_by is None


def test_a_supervisor_cannot_merge_a_record_from_a_section_not_under_their_role(client, db_session, world):
    record = _record(db_session, world, _structure(db_session, world, section=world["south"], lat=SOUTH_LAT))
    into = _structure(db_session, world, section=world["south"], lat=SOUTH_LAT)

    response = _verb(client, world, "supervisor", record, "merge", {"into_structure_id": into.id})

    assert response.status_code == 403


def test_a_supervisor_reviews_a_record_in_their_own_section(client, db_session, world):
    record = _record(db_session, world, _structure(db_session, world, section=world["north"]))

    response = _verb(client, world, "supervisor", record, "accept")

    assert response.status_code == 200
    assert response.json()["review_state"] == "accepted"


def test_a_record_whose_structure_has_no_section_is_the_chairs_alone(client, db_session, world):
    """Nothing places it under anybody's role, so no supervisor can claim it."""
    record = _record(db_session, world, _structure(db_session, world, section=None, lat=41.0))

    assert _verb(client, world, "supervisor", record, "accept").status_code == 403
    assert _verb(client, world, "chair", record, "accept").status_code == 200


def test_another_clubs_record_is_a_404_even_to_this_clubs_chair(client, db_session, world):
    other = make_org(db_session, slug="other-club", state=OrgState.claimed)
    stranger = _structure(db_session, world, section=None)
    stranger.club_id = other.id
    db_session.commit()
    record = _record(db_session, world, stranger)

    assert _verb(client, world, "chair", record, "accept").status_code == 404
    response = client.post(
        f"{world['base']}/observations/{uuid.uuid4()}/accept", json={}, headers=auth_headers(world["chair"].id)
    )
    assert response.status_code == 404


# --- The queue ---------------------------------------------------------------


def test_a_supervisors_queue_holds_only_the_sections_under_their_role(client, db_session, world):
    north = _record(db_session, world, _structure(db_session, world, section=world["north"]))
    south = _record(db_session, world, _structure(db_session, world, section=world["south"], lat=SOUTH_LAT))
    unplaced = _record(db_session, world, _structure(db_session, world, section=None, lat=41.0))

    assert _ids(_queue(client, world, "supervisor")) == [north.id]
    assert set(_ids(_queue(client, world, "chair"))) == {north.id, south.id, unplaced.id}


def test_a_supervisor_naming_a_section_outside_their_role_gets_403_and_the_chair_does_not(client, db_session, world):
    south = _record(db_session, world, _structure(db_session, world, section=world["south"], lat=SOUTH_LAT))

    assert _queue(client, world, "supervisor", section=world["south"].id).status_code == 403
    assert _ids(_queue(client, world, "chair", section=world["south"].id)) == [south.id]


def test_a_supervisor_whose_crews_hold_no_section_has_an_empty_queue_rather_than_an_error(client, db_session, world):
    _record(db_session, world, _structure(db_session, world, section=world["north"]))

    response = _queue(client, world, "lonely_supervisor")

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0}


def test_unsafe_sorts_first_and_the_rest_wait_oldest_upload_first(client, db_session, world):
    structure = _structure(db_session, world, section=world["north"])
    now = utc_now()
    oldest = _record(db_session, world, structure, created_at=now - datetime.timedelta(hours=3))
    middle = _record(db_session, world, structure, created_at=now - datetime.timedelta(hours=2))
    unsafe = _record(db_session, world, structure, created_at=now - datetime.timedelta(hours=1), condition=Condition.unsafe)

    assert _ids(_queue(client, world, "chair")) == [unsafe.id, oldest.id, middle.id]


def test_the_queue_reads_one_review_state_at_a_time_submitted_by_default(client, db_session, world):
    structure = _structure(db_session, world, section=world["north"])
    waiting = _record(db_session, world, structure)
    sent_back = _record(db_session, world, structure, review_state=ReviewState.returned)

    assert _ids(_queue(client, world, "chair")) == [waiting.id]
    assert _ids(_queue(client, world, "chair", state="returned")) == [sent_back.id]


def test_the_queue_pages_and_counts_every_match(client, db_session, world):
    structure = _structure(db_session, world, section=world["north"])
    for _ in range(3):
        _record(db_session, world, structure)

    response = _queue(client, world, "chair", limit=2)

    assert len(response.json()["items"]) == 2
    assert response.json()["total"] == 3


# --- Accept --------------------------------------------------------------------


def test_accept_places_the_record_writes_the_audit_columns_and_leaves_the_recorded_point_alone(client, db_session, world):
    structure = _structure(db_session, world, section=world["north"])
    record = _record(db_session, world, structure, lat=NORTH_LAT + 0.0003)

    response = _verb(client, world, "chair", record, "accept", {"note": "Matches the 2017 list."})

    assert response.status_code == 200
    db_session.refresh(record)
    assert record.review_state == ReviewState.accepted
    assert record.reviewed_by == world["chair"].id
    assert record.reviewed_at is not None
    assert record.review_note == "Matches the 2017 list."
    assert record.lat == NORTH_LAT + 0.0003
    # Halfway along a line from mile 10 to mile 11, about 109 ft north of it.
    assert record.mile == pytest.approx(10.5, abs=0.001)
    assert 100 <= record.off_line_ft <= 120
    assert response.json()["mile"] == record.mile


def test_accept_moves_the_structure_to_its_latest_visit_and_places_it_from_there(client, db_session, world):
    """A structure logged in the north section whose accepted visit is in the
    south one moves there: the volunteer's point is the evidence."""
    structure = _structure(db_session, world, section=world["north"])
    record = _record(db_session, world, structure, lat=SOUTH_LAT)

    _verb(client, world, "chair", record, "accept")

    db_session.refresh(structure)
    assert (structure.lat, structure.lon) == (SOUTH_LAT, MID_LON)
    assert structure.section_id == world["south"].id
    assert structure.mile == pytest.approx(20.5, abs=0.001)


def test_accepting_an_older_visit_after_a_newer_one_leaves_the_structure_at_the_newer(client, db_session, world):
    structure = _structure(db_session, world, section=world["north"])
    newer = _record(db_session, world, structure, lat=NORTH_LAT + 0.0002, captured_at=datetime.datetime(2026, 11, 5, 9, 0))
    older = _record(db_session, world, structure, lat=NORTH_LAT - 0.0002, captured_at=datetime.datetime(2026, 11, 1, 9, 0))

    _verb(client, world, "chair", newer, "accept")
    _verb(client, world, "chair", older, "accept")

    db_session.refresh(structure)
    assert structure.lat == NORTH_LAT + 0.0002


def test_a_structures_first_accept_numbers_it_per_kind_and_a_later_accept_keeps_the_number(client, db_session, world):
    bridge = _structure(db_session, world, section=world["north"])
    second_bridge = _structure(db_session, world, section=world["north"])
    sign = _structure(db_session, world, section=world["north"], kind=StructureKind.sign)

    first = _verb(client, world, "chair", _record(db_session, world, bridge), "accept").json()
    again = _verb(client, world, "chair", _record(db_session, world, bridge), "accept").json()
    second = _verb(client, world, "chair", _record(db_session, world, second_bridge), "accept").json()
    signed = _verb(client, world, "chair", _record(db_session, world, sign), "accept").json()

    assert first["structure_code"] == "BR-001"
    assert again["structure_code"] == "BR-001"
    assert second["structure_code"] == "BR-002"
    assert signed["structure_code"] == "SG-001"


def test_a_reviewer_given_long_form_code_is_kept_and_the_numbering_continues_past_it(client, db_session, world):
    first = _structure(db_session, world, section=world["north"])
    then = _structure(db_session, world, section=world["north"])

    given = _verb(client, world, "chair", _record(db_session, world, first), "accept", {"code": "AT-NY-BR-014"}).json()
    numbered = _verb(client, world, "chair", _record(db_session, world, then), "accept").json()

    assert given["structure_code"] == "AT-NY-BR-014"
    assert numbered["structure_code"] == "BR-015"


def test_a_code_another_structure_holds_is_refused_and_nothing_is_accepted(client, db_session, world):
    _structure(db_session, world, section=world["north"], code="AT-NY-BR-014")
    record = _record(db_session, world, _structure(db_session, world, section=world["north"]))

    response = _verb(client, world, "chair", record, "accept", {"code": "AT-NY-BR-014"})

    assert response.status_code == 409
    db_session.refresh(record)
    assert record.review_state == ReviewState.submitted


def test_a_coded_structure_keeps_its_code_and_a_different_one_on_accept_is_refused(client, db_session, world):
    structure = _structure(db_session, world, section=world["north"], code="BR-007")

    response = _verb(client, world, "chair", _record(db_session, world, structure), "accept", {"code": "BR-008"})

    assert response.status_code == 409


@pytest.mark.parametrize("code", ["br-001", "BR 001", "BR--001", "-BR-001", ""])
def test_a_code_that_is_not_capital_letters_and_digits_in_dashed_parts_is_a_422(client, db_session, world, code):
    record = _record(db_session, world, _structure(db_session, world, section=world["north"]))

    assert _verb(client, world, "chair", record, "accept", {"code": code}).status_code == 422


def test_a_record_on_a_merged_structure_cannot_be_accepted_onto_it(client, db_session, world):
    into = _structure(db_session, world, section=world["north"])
    merged = _structure(db_session, world, section=world["north"], status=StructureStatus.merged, merged_into_id=into.id)

    response = _verb(client, world, "chair", _record(db_session, world, merged), "accept")

    assert response.status_code == 409
    assert "Merge this record" in response.json()["detail"]


# --- Each record leaves `submitted` once ------------------------------------


@pytest.mark.parametrize(
    ("verb", "body"),
    [("accept", {}), ("return", {"note": "Again?"}), ("not-ours", {})],
)
def test_a_second_verb_on_a_reviewed_record_is_a_409_naming_its_state(client, db_session, world, verb, body):
    record = _record(db_session, world, _structure(db_session, world, section=world["north"]))
    assert _verb(client, world, "chair", record, "accept").status_code == 200

    response = _verb(client, world, "supervisor", record, verb, body)

    assert response.status_code == 409
    assert "accepted" in response.json()["detail"]
    db_session.refresh(record)
    assert record.reviewed_by == world["chair"].id


# --- Send back ---------------------------------------------------------------


def test_send_back_records_the_note_its_volunteer_will_read(client, db_session, world):
    record = _record(db_session, world, _structure(db_session, world, section=world["north"]))

    response = _verb(client, world, "supervisor", record, "return", {"note": "Two bridges here - which one?"})

    assert response.status_code == 200
    db_session.refresh(record)
    assert record.review_state == ReviewState.returned
    assert record.review_note == "Two bridges here - which one?"
    assert record.reviewed_by == world["supervisor"].id


@pytest.mark.parametrize("body", [{}, {"note": ""}, {"note": "   "}])
def test_send_back_without_a_note_is_a_422(client, db_session, world, body):
    record = _record(db_session, world, _structure(db_session, world, section=world["north"]))

    assert _verb(client, world, "chair", record, "return", body).status_code == 422


# --- Merge -------------------------------------------------------------------


def test_merge_joins_the_structures_and_never_edits_the_record(client, db_session, world):
    existing = _structure(db_session, world, section=world["north"], code="AT-NY-BR-014")
    logged_new = _structure(db_session, world, section=world["north"])
    record = _record(db_session, world, logged_new)

    response = _verb(client, world, "chair", record, "merge", {"into_structure_id": existing.id, "note": "Same bridge."})

    assert response.status_code == 200
    db_session.refresh(record)
    db_session.refresh(logged_new)
    assert record.structure_id == logged_new.id
    assert record.review_state == ReviewState.merged
    assert record.review_note == "Same bridge."
    assert (record.lat, record.condition) == (NORTH_LAT, Condition.poor)
    assert logged_new.status == StructureStatus.merged
    assert logged_new.merged_into_id == existing.id
    assert response.json()["merged_into_id"] == existing.id


def test_merging_into_a_structure_since_merged_lands_on_the_one_it_finally_is(client, db_session, world):
    final = _structure(db_session, world, section=world["north"])
    middle = _structure(db_session, world, section=world["north"], status=StructureStatus.merged, merged_into_id=final.id)
    logged_new = _structure(db_session, world, section=world["north"])

    _verb(client, world, "chair", _record(db_session, world, logged_new), "merge", {"into_structure_id": middle.id})

    db_session.refresh(logged_new)
    assert logged_new.merged_into_id == final.id


def test_a_record_cannot_be_merged_into_its_own_structure(client, db_session, world):
    structure = _structure(db_session, world, section=world["north"])

    response = _verb(client, world, "chair", _record(db_session, world, structure), "merge", {"into_structure_id": structure.id})

    assert response.status_code == 409


def test_a_structure_at_another_club_or_nowhere_is_not_somewhere_to_merge_into(client, db_session, world):
    other = make_org(db_session, slug="other-club", state=OrgState.claimed)
    theirs = _structure(db_session, world, section=None)
    theirs.club_id = other.id
    db_session.commit()
    record = _record(db_session, world, _structure(db_session, world, section=world["north"]))

    assert _verb(client, world, "chair", record, "merge", {"into_structure_id": theirs.id}).status_code == 422
    assert _verb(client, world, "chair", record, "merge", {"into_structure_id": str(uuid.uuid4())}).status_code == 422


def test_a_supervisor_cannot_merge_their_record_into_a_structure_outside_their_sections(client, db_session, world):
    record = _record(db_session, world, _structure(db_session, world, section=world["north"]))
    elsewhere = _structure(db_session, world, section=world["south"], lat=SOUTH_LAT)

    response = _verb(client, world, "supervisor", record, "merge", {"into_structure_id": elsewhere.id})

    assert response.status_code == 403
    db_session.refresh(record)
    assert record.review_state == ReviewState.submitted


# --- Not ours ----------------------------------------------------------------


def test_not_ours_marks_the_record_and_leaves_its_structure_as_it_was(client, db_session, world):
    structure = _structure(db_session, world, section=world["north"])
    record = _record(db_session, world, structure)

    response = _verb(client, world, "chair", record, "not-ours", {"note": "That is the Long Path's bridge."})

    assert response.status_code == 200
    db_session.refresh(record)
    db_session.refresh(structure)
    assert record.review_state == ReviewState.not_ours
    assert structure.status == StructureStatus.active
    assert structure.code is None


# --- Upload places a new structure, so its supervisor can see it ----------


def test_a_new_structure_is_placed_in_its_section_on_upload_so_it_reaches_that_sections_supervisor(client, db_session, world):
    """PR #2030 left this to #1989: placed only on accept, a new structure
    would have no section and reach the Chair alone."""
    record_id = str(uuid.uuid4())
    body = {
        "id": record_id,
        "structure_id": str(uuid.uuid4()),
        "kind": "bridge",
        "captured_at": "2026-11-02T10:14:00Z",
        "readings": [{"lat": NORTH_LAT, "lon": MID_LON, "acc": 4.3, "t": 0}],
        "readings_seconds": 1,
        "condition": "poor",
        "repair": "major",
    }
    upload = client.post(f"{world['base']}/observations", json=body, headers=auth_headers(world["volunteer"].id))
    assert upload.status_code == 201
    # The record's own mile still waits for accept.
    assert upload.json()["mile"] is None

    assert _ids(_queue(client, world, "supervisor")) == [record_id]
    item = _queue(client, world, "supervisor").json()["items"][0]
    assert item["section_id"] == world["north"].id
