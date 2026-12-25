"""The structure inventory's CSV and GeoJSON exports.

#1993 — The inventory exports as CSV and GeoJSON for the club's GIS,
admin-only, with every estimate labelled as one.

Who may download is test_org_permission_matrix.py's job. This file holds
what is in the files: one row per reviewed structure carrying its latest
accepted observation, and rule 3 - a size recorded as a bucket never appears
as a number in either export.

Rows are written straight to the tables because the review queue that sets
`accepted` (#1989 — The club's chain reviews: accept, send back, merge, not
ours) is not built yet.
"""

import csv
import io
import json
import uuid
from datetime import datetime

import pytest

from app.models.club import OrgState
from app.models.inventory import (
    Condition,
    FixSource,
    InventoryObservation,
    InventoryStructure,
    Repair,
    RepairTiming,
    ReviewState,
    SizeMethod,
    StructureKind,
    StructureStatus,
)
from tests.factories import make_admin, make_org, make_profile, make_section
from tests.tokens import auth_headers


@pytest.fixture
def club(db_session):
    org = make_org(db_session, state=OrgState.claimed)
    admin = make_profile(db_session)
    make_admin(db_session, org, admin)
    db_session.commit()
    return {"org": org, "admin": admin, "volunteer": make_profile(db_session)}


def _structure(db_session, club, **fields):
    row = InventoryStructure(
        id=str(uuid.uuid4()),
        club_id=club["org"].id,
        kind=fields.pop("kind", StructureKind.bridge),
        lat=fields.pop("lat", 41.4321),
        lon=fields.pop("lon", -73.8765),
        created_by=club["volunteer"].id,
        **fields,
    )
    db_session.add(row)
    db_session.commit()
    return row


def _observation(db_session, club, structure, **fields):
    row = InventoryObservation(
        id=fields.pop("id", str(uuid.uuid4())),
        structure_id=structure.id,
        club_id=club["org"].id,
        volunteer_id=club["volunteer"].id,
        captured_at=fields.pop("captured_at", datetime(2026, 11, 2, 15, 14)),
        lat=fields.pop("lat", structure.lat),
        lon=fields.pop("lon", structure.lon),
        accuracy_m=fields.pop("accuracy_m", 4.3),
        readings_count=1,
        readings_seconds=1,
        readings=[{"lat": structure.lat, "lon": structure.lon, "acc": 4.3, "t": 0}],
        condition=fields.pop("condition", Condition.poor),
        repair=fields.pop("repair", Repair.major),
        review_state=fields.pop("review_state", ReviewState.accepted),
        **fields,
    )
    db_session.add(row)
    db_session.commit()
    return row


def _csv_rows(client, club):
    response = client.get(f"/clubs/{club['org'].slug}/inventory/export.csv", headers=auth_headers(club["admin"].id))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["cache-control"] == "private, no-store, max-age=0"
    assert response.text.startswith("﻿")
    return list(csv.DictReader(io.StringIO(response.text.lstrip("﻿"))))


def _features(client, club):
    response = client.get(f"/clubs/{club['org'].slug}/inventory/export.geojson", headers=auth_headers(club["admin"].id))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/geo+json")
    assert response.headers["cache-control"] == "private, no-store, max-age=0"
    body = json.loads(response.text)
    assert body["type"] == "FeatureCollection"
    return body["features"]


def test_a_bucket_size_is_never_a_number_in_either_export(client, db_session, club):
    """Rule 3. The row is built with a number beside its bucket - something
    `ObservationCreate` refuses at upload - so the test proves the export does
    not lean on that refusal."""
    structure = _structure(db_session, club)
    _observation(
        db_session,
        club,
        structure,
        size_method=SizeMethod.bucket,
        size_bucket="10_to_25_ft",
        size_measured=18.5,
        size_unit="ft",
    )

    [row] = _csv_rows(client, club)
    assert row["size_method"] == "bucket"
    assert row["size_bucket"] == "10_to_25_ft"
    assert row["size_measured"] == ""
    assert row["size_unit"] == ""
    assert "18.5" not in ",".join(row.values())

    [feature] = _features(client, club)
    props = feature["properties"]
    assert props["size_method"] == "bucket"
    assert props["size_bucket"] == "10_to_25_ft"
    assert props["size_measured"] is None
    assert props["size_unit"] is None


def test_a_taped_size_exports_as_its_number_and_unit(client, db_session, club):
    structure = _structure(db_session, club)
    _observation(db_session, club, structure, size_method=SizeMethod.tape, size_measured=18.5, size_unit="ft")

    [row] = _csv_rows(client, club)
    assert (row["size_method"], row["size_bucket"], row["size_measured"], row["size_unit"]) == ("tape", "", "18.5", "ft")

    [feature] = _features(client, club)
    assert feature["properties"]["size_measured"] == 18.5
    assert feature["properties"]["size_unit"] == "ft"


def test_a_record_with_no_size_says_no_method_rather_than_a_zero(client, db_session, club):
    _observation(db_session, club, _structure(db_session, club))

    [row] = _csv_rows(client, club)
    assert row["size_method"] == row["size_measured"] == ""
    [feature] = _features(client, club)
    assert "size_method" in feature["properties"]
    assert feature["properties"]["size_method"] is None


def test_each_structure_carries_its_latest_accepted_observation_and_nothing_unreviewed(client, db_session, club):
    """A newer record still waiting for review does not replace the accepted
    one, and a structure nobody has accepted yet is not in the file."""
    seen = _structure(db_session, club, code="AT-NY-BR-001")
    _observation(db_session, club, seen, captured_at=datetime(2026, 6, 1), condition=Condition.good)
    _observation(db_session, club, seen, captured_at=datetime(2026, 10, 1), condition=Condition.unsafe)
    _observation(
        db_session,
        club,
        seen,
        captured_at=datetime(2026, 11, 1),
        condition=Condition.fair,
        review_state=ReviewState.submitted,
    )
    waiting = _structure(db_session, club)
    _observation(db_session, club, waiting, review_state=ReviewState.submitted)

    rows = _csv_rows(client, club)
    assert [(row["code"], row["condition"], row["observed_at"]) for row in rows] == [
        ("AT-NY-BR-001", "unsafe", "2026-10-01T00:00:00Z")
    ]
    assert [feature["id"] for feature in _features(client, club)] == [seen.id]


@pytest.mark.parametrize(
    "review_state", [state for state in ReviewState if state not in (ReviewState.accepted, ReviewState.merged)]
)
def test_a_visit_no_reviewer_put_on_the_record_is_never_exported(client, db_session, club, review_state):
    """Every state but the two, so one added later has to be decided here."""
    structure = _structure(db_session, club, code="AT-NY-BR-001")
    _observation(db_session, club, structure, captured_at=datetime(2026, 6, 1), condition=Condition.good)
    newer = datetime(2026, 11, 1)
    _observation(db_session, club, structure, captured_at=newer, condition=Condition.unsafe, review_state=review_state)

    assert [row["condition"] for row in _csv_rows(client, club)] == ["good"]


def test_of_visits_at_one_moment_the_one_that_arrived_last_is_exported(client, db_session, club):
    """It is stored second and has the lowest id, so neither the order the
    rows come back in nor the id can pick it."""
    structure = _structure(db_session, club, code="AT-NY-BR-001")
    for record_id, arrived_on, condition in (("b", 2, Condition.good), ("a", 3, Condition.unsafe), ("c", 1, Condition.good)):
        _observation(
            db_session,
            club,
            structure,
            id=record_id,
            captured_at=datetime(2026, 6, 1),
            created_at=datetime(2026, 6, arrived_on),
            condition=condition,
        )

    assert [row["condition"] for row in _csv_rows(client, club)] == ["unsafe"]


def test_every_column_carries_its_own_value(client, db_session, club):
    """The whole row, so a column dropped, swapped with its neighbour or read
    from the wrong table shows up here."""
    section = make_section(db_session, club["org"])
    structure = _structure(
        db_session,
        club,
        code="AT-NY-BR-014",
        subkind="footbridge",
        trail_id=section.trail_id,
        section_id=section.id,
        mile=1.0,
        off_line_ft=900.0,
    )
    visit = _observation(
        db_session,
        club,
        structure,
        lat=41.44,
        lon=-73.87,
        accuracy_m=3.0,
        fix_source=FixSource.marked_from_here,
        mile=2.5,
        off_line_ft=12.0,
        condition=Condition.unsafe,
        problems=["rot", "loose_board"],
        repair=Repair.replace,
        timing=RepairTiming.now,
        size_method=SizeMethod.tape,
        size_measured=18.5,
        size_unit="ft",
        counts={"steps": 4, "risers": 2},
        railings=False,
        notes="North rail gone.",
        photo_count=2,
    )
    typed = {
        "code": "AT-NY-BR-014",
        "structure_id": structure.id,
        "kind": "bridge",
        "subkind": "footbridge",
        "status": "active",
        "trail_id": section.trail_id,
        "section_id": section.id,
        "lat": 41.44,
        "lon": -73.87,
        "mile": 2.5,
        "off_line_ft": 12.0,
        "observed_at": "2026-11-02T15:14:00Z",
        "observation_id": visit.id,
        "condition": "unsafe",
        "problems": ["rot", "loose_board"],
        "repair": "replace",
        "timing": "now",
        "size_method": "tape",
        "size_bucket": None,
        "size_measured": 18.5,
        "size_unit": "ft",
        "counts": {"steps": 4, "risers": 2},
        "railings": False,
        "notes": "North rail gone.",
        "photo_count": 2,
        "accuracy_m": 3.0,
        "fix_source": "marked_from_here",
    }

    [feature] = _features(client, club)
    [row] = _csv_rows(client, club)

    assert feature["properties"] == typed
    assert feature["geometry"]["coordinates"] == [-73.87, 41.44]
    in_a_cell = {"problems": "rot;loose_board", "counts": "risers=2;steps=4", "railings": "false", "size_bucket": ""}
    assert row == {name: in_a_cell.get(name, str(value)) for name, value in typed.items()}


def test_the_point_comes_from_the_visit_that_says_how_good_it_is(client, db_session, club):
    """A bridge first marked from the far bank, then stood at. The structure
    keeps its first upload's point, and the export used to print that point
    beside the later visit's `sampled` and 3.0 m: an estimate reading as a
    measurement (reproduced 2026-12-25)."""
    structure = _structure(db_session, club, lat=41.4300, lon=-73.8800)
    _observation(
        db_session,
        club,
        structure,
        captured_at=datetime(2026, 6, 1),
        accuracy_m=40.0,
        fix_source=FixSource.marked_from_here,
    )
    _observation(db_session, club, structure, captured_at=datetime(2026, 10, 1), lat=41.4309, lon=-73.8791, accuracy_m=3.0)

    [row] = _csv_rows(client, club)
    [feature] = _features(client, club)

    assert (row["lat"], row["lon"], row["accuracy_m"], row["fix_source"]) == ("41.4309", "-73.8791", "3.0", "sampled")
    assert feature["geometry"]["coordinates"] == [-73.8791, 41.4309]


@pytest.mark.parametrize("reviewed_as", [ReviewState.accepted, ReviewState.merged])
def test_a_visit_logged_under_a_duplicate_counts_for_the_structure_it_was_merged_into(client, db_session, club, reviewed_as):
    """A bridge last seen `unsafe` in October, under a duplicate, exported as
    `good` in June (reproduced 2026-12-25). The merges are chained, as a second
    merge leaves them."""
    kept = _structure(db_session, club, code="AT-NY-BR-001")
    _observation(db_session, club, kept, captured_at=datetime(2026, 6, 1), condition=Condition.good)
    middle = _structure(db_session, club, status=StructureStatus.merged, merged_into_id=kept.id)
    duplicate = _structure(db_session, club, status=StructureStatus.merged, merged_into_id=middle.id)
    _observation(
        db_session,
        club,
        duplicate,
        captured_at=datetime(2026, 10, 1),
        condition=Condition.unsafe,
        review_state=reviewed_as,
    )

    rows = _csv_rows(client, club)

    assert [(row["code"], row["structure_id"], row["condition"], row["observed_at"]) for row in rows] == [
        ("AT-NY-BR-001", kept.id, "unsafe", "2026-10-01T00:00:00Z")
    ]


def test_merges_that_loop_back_on_themselves_are_left_out(client, db_session, club):
    """Somebody's hand edit. The upload route refuses a loop; a download has
    to come to an end."""
    first = _structure(db_session, club, status=StructureStatus.merged)
    second = _structure(db_session, club, status=StructureStatus.merged, merged_into_id=first.id)
    first.merged_into_id = second.id
    db_session.commit()
    _observation(db_session, club, first)
    kept = _structure(db_session, club, code="AT-NY-BR-001")
    _observation(db_session, club, kept)

    assert [row["code"] for row in _csv_rows(client, club)] == ["AT-NY-BR-001"]


def test_a_merged_structure_is_left_out_and_a_removed_one_says_so(client, db_session, club):
    kept = _structure(db_session, club, code="AT-NY-BR-001")
    _observation(db_session, club, kept)
    gone = _structure(db_session, club, code="AT-NY-BR-002", status=StructureStatus.removed)
    _observation(db_session, club, gone)
    joined = _structure(db_session, club, code="AT-NY-BR-003", status=StructureStatus.merged, merged_into_id=kept.id)
    _observation(db_session, club, joined)

    assert [(row["code"], row["status"]) for row in _csv_rows(client, club)] == [
        ("AT-NY-BR-001", "active"),
        ("AT-NY-BR-002", "removed"),
    ]


def test_another_clubs_structures_are_not_in_this_clubs_export(client, db_session, club):
    other = {**club, "org": make_org(db_session, slug="another-club", state=OrgState.claimed)}
    _observation(db_session, other, _structure(db_session, other))

    assert _csv_rows(client, club) == []
    assert _features(client, club) == []


def test_the_geojson_point_is_lon_then_lat(client, db_session, club):
    _observation(db_session, club, _structure(db_session, club, lat=41.25, lon=-74.5))

    [feature] = _features(client, club)
    assert feature["geometry"] == {"type": "Point", "coordinates": [-74.5, 41.25]}


def test_a_typed_formula_is_text_and_a_western_longitude_is_still_a_number(client, db_session, club):
    """`spreadsheet_safe` quotes a leading `-`, which is right for a note and
    wrong for -73.88: the club's GIS has to read the column as numbers."""
    structure = _structure(db_session, club, subkind='=HYPERLINK("https://example.org","x")')
    _observation(db_session, club, structure, notes="-1 board, +2 loose")

    [row] = _csv_rows(client, club)
    assert row["subkind"].startswith("'=")
    assert row["notes"] == "'-1 board, +2 loose"
    assert row["lon"] == "-73.8765"
