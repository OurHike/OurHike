"""Every org endpoint against every kind of person, in one table.

WHY A MATRIX AND NOT MORE INDIVIDUAL TESTS. The per-router files each check
the case that router is about, which catches a wrong guard on one endpoint and
cannot catch the shape of mistake this file exists for: a guard that is right
on nine endpoints and absent on the tenth, or a permission that quietly widens
because `can_manage_volunteers` grew a third disjunct. Written as a table, a
missing row is visible; written as prose, it is not.

THE FIVE PEOPLE, and what makes each one different:

  admin        an approved seat. Everything: the registry, the org's own
               details, the roster, the budget.
  codeowner    an admin who also signs the registry. Only sign-off tells the
               two apart, which is why it is the only row where they differ.
  supervisor   holds a role another live role reports to. Runs crews and reads
               the roster; does not touch the registry and cannot spend the
               assist budget. Derived from the reporting line rather than
               stored - `core/org_access.py` says why.
  maintainer   a live assignment and nothing above them. A volunteer here,
               with no management of anybody.
  outsider     signed in, with an account, and no seat at THIS organization.
               The case a test suite is likeliest to skip and an attacker is
               likeliest to be.
  signed out   no token at all.

WHAT 401 AND 403 MEAN HERE, kept apart on purpose. 401 is "we do not know who
you are"; 403 is "we do and you may not". An endpoint answering 403 to a
signed-out caller would be telling them the resource exists, and one answering
401 to a signed-in one would send them to sign in again to no effect.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.console_tokens import hash_secret, new_key_pair
from app.core.time import utc_now
from app.models.club import OrgState
from app.models.console_key import ConsoleKey
from app.models.inventory import InventoryClubSettings, InventoryEnrollment, InventoryObservation, InventoryStructure
from app.models.org_registry import OrgPark, OrgSection, OrgTrail
from app.models.org_role import OrgRole
from app.models.trail_challenge import ClubChallenge
from app.models.work_project import WorkProjectSignup
from tests.factories import (
    make_admin,
    make_assignment,
    make_org,
    make_profile,
    make_role,
    make_section,
    make_workday,
)
from tests.tokens import auth_headers

ADMIN = "admin"
CODEOWNER = "codeowner"
SUPERVISOR = "supervisor"
MAINTAINER = "maintainer"
OUTSIDER = "outsider"
SIGNED_OUT = "signed out"

EVERYBODY = (ADMIN, CODEOWNER, SUPERVISOR, MAINTAINER, OUTSIDER, SIGNED_OUT)


@pytest.fixture
def org_world(db_session):
    """One organization with one of each kind of person at it.

    The supervisor is built from the reporting line rather than a flag,
    because that is the only way to get one: a chair role, a maintainer role
    that reports to it, and a live assignment on each.
    """
    org = make_org(db_session, state=OrgState.claimed)
    section = make_section(db_session, org)

    chair = make_role(db_session, org, name="Trails chair")
    under = make_role(db_session, org, name="Maintainer", reports_to_role_id=chair.id)

    people = {
        ADMIN: make_profile(db_session),
        CODEOWNER: make_profile(db_session),
        SUPERVISOR: make_profile(db_session),
        MAINTAINER: make_profile(db_session),
        OUTSIDER: make_profile(db_session),
    }
    make_admin(db_session, org, people[ADMIN], is_codeowner=False)
    make_admin(db_session, org, people[CODEOWNER], is_codeowner=True)
    make_assignment(db_session, org, people[SUPERVISOR], role=chair, section=section)
    make_assignment(db_session, org, people[MAINTAINER], role=under, section=section)
    db_session.commit()

    trail = db_session.get(OrgTrail, section.trail_id)
    return {
        "org": org,
        "people": people,
        "section": section,
        "role": under,
        "trail_id": trail.id,
        "park_id": trail.park_id,
    }


def _headers(world, who):
    if who == SIGNED_OUT:
        return {}
    return auth_headers(world["people"][who].id)


def _call(client, world, who, method, path, body=None):
    url = path.replace("{slug}", world["org"].slug)
    kwargs = {"headers": _headers(world, who)}
    if body is not None:
        kwargs["json"] = body
    return getattr(client, method)(url, **kwargs)


def _expected(allowed, who):
    """The status a person not in `allowed` should get.

    Signed out is 401 and everybody else is 403, everywhere. Keeping the two
    apart is the point: 401 says "we do not know who you are" and 403 says
    "we do".
    """
    if who in allowed:
        return None
    return 401 if who == SIGNED_OUT else 403


# ------------------------------------------------------------------ #
# Reads
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("who", EVERYBODY)
def test_anybody_at_all_can_read_an_organizations_public_face(client, org_world, who):
    """The org record, its registry and its coverage are what a hiker sees on
    the map. Putting a gate on them would gate the map."""
    for path in ("/clubs/{slug}", "/clubs/{slug}/registry"):
        response = _call(client, org_world, who, "get", path)
        assert response.status_code == 200, f"{who} could not read {path}"


@pytest.mark.parametrize("who", EVERYBODY)
def test_the_roster_reaches_admins_and_supervisors_and_nobody_else(client, org_world, who):
    """Names, emails and assignments - everything rule 4 keeps unpublished.

    A maintainer is deliberately outside this. They are a volunteer here, and
    a volunteer having every colleague's address because they hold a section
    is not a permission anybody asked for.
    """
    response = _call(client, org_world, who, "get", "/clubs/{slug}/roster")
    expected = _expected({ADMIN, CODEOWNER, SUPERVISOR}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_the_export_reaches_admins_only(client, org_world, who):
    """A supervisor reads the roster SCREEN and cannot download the FILE.

    One is a supervisor looking somebody up; the other is a copy of every
    name and address leaving the building.
    """
    response = _call(client, org_world, who, "get", "/clubs/{slug}/export")
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_the_console_keys_reach_admins_only(client, org_world, who):
    """A key mints tokens that render a roster on a third-party site."""
    response = _call(client, org_world, who, "get", "/clubs/{slug}/console-keys")
    expected = _expected({ADMIN, CODEOWNER}, who)

    if expected is None:
        assert response.status_code in (200, 503)
    else:
        assert response.status_code == expected


# ------------------------------------------------------------------ #
# Writes
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("who", EVERYBODY)
def test_the_registry_is_an_admins_to_touch(client, org_world, who):
    """Not a supervisor's. The registry is what reaches a hiker's phone, and
    running crews is a different job from publishing trails."""
    response = _call(
        client,
        org_world,
        who,
        "post",
        "/clubs/{slug}/gis-source",
        {"url": "https://gis.example.org/FeatureServer/0", "kind": "arcgis"},
    )
    expected = _expected({ADMIN, CODEOWNER}, who)

    # 202, exactly. "< 400 or 422" was the first version of this line and it
    # would have passed on almost anything, which makes it a test that cannot
    # fail rather than one that has not.
    assert response.status_code == (202 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_signing_off_the_registry_is_a_codeowners_act_alone(client, org_world, who):
    """The one row where an admin and a codeowner differ.

    An admin who is not a codeowner runs the organization and does not sign
    for what its trails say - that is the whole of what `is_codeowner` buys.
    """
    response = _call(client, org_world, who, "post", "/clubs/{slug}/registry/signoff")
    expected = _expected({CODEOWNER}, who)

    assert response.status_code == (202 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_the_organizations_own_details_are_an_admins_to_change(client, org_world, who):
    response = _call(client, org_world, who, "patch", "/clubs/{slug}", {"region": "Harriman"})
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_defining_a_role_is_an_admins_act(client, org_world, who):
    """A role is a claim about who is responsible for a stretch of trail.

    A supervisor proposes people for roles and does not invent the roles -
    otherwise a supervisor could define one that reports to nobody and
    escape their own reporting line.
    """
    response = _call(
        client,
        org_world,
        who,
        "post",
        "/clubs/{slug}/roles",
        {"name": "Corridor monitor", "category": "trail_maintenance"},
    )
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (201 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_running_crews_reaches_supervisors_too(client, org_world, who):
    """The one permission a supervisor has that a maintainer does not.

    Workdays, signup replies, hours confirmation and roster loading are a job
    supervisors and chairs already do off-app.
    """
    response = _call(
        client,
        org_world,
        who,
        "post",
        "/clubs/{slug}/workdays",
        {
            "title": "Blowdown sweep",
            "starts_on": "2026-10-03",
            "ends_on": "2026-10-03",
            "signup_mode": "in_app",
        },
    )
    expected = _expected({ADMIN, CODEOWNER, SUPERVISOR}, who)

    if expected is None:
        assert response.status_code in (200, 201)
    else:
        assert response.status_code == expected


@pytest.mark.parametrize("who", EVERYBODY)
def test_inviting_a_volunteer_reaches_supervisors_too(client, org_world, who):
    response = _call(
        client,
        org_world,
        who,
        "post",
        "/clubs/{slug}/invites",
        {"email": "newcomer@example.org"},
    )
    expected = _expected({ADMIN, CODEOWNER, SUPERVISOR}, who)

    if expected is None:
        assert response.status_code in (200, 201)
    else:
        assert response.status_code == expected


@pytest.mark.parametrize("who", EVERYBODY)
def test_confirming_an_assignment_is_an_admins_act_not_a_supervisors(client, org_world, who):
    """Supervisors propose, admins confirm.

    The replacement guardrail for the no-HTTP-writes rule
    (features/ORG_ONBOARDING.md): a wrong section assignment sends a hiker's
    report to the wrong person for as long as nobody notices, so the person
    who proposed it is not the person who makes it live.
    """
    response = _call(client, org_world, who, "post", "/clubs/{slug}/assignments/does-not-exist/confirm")
    expected = _expected({ADMIN, CODEOWNER}, who)

    # A 404 for the made-up assignment id is the PASS here: it means the
    # guard let them through to look for it. Anybody refused never got that
    # far, which is exactly the distinction being asserted.
    assert response.status_code == (404 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_deleting_the_organization_is_an_admins_act(client, org_world, who):
    response = _call(client, org_world, who, "delete", "/clubs/{slug}")
    expected = _expected({ADMIN, CODEOWNER}, who)

    if expected is None:
        assert response.status_code in (200, 202, 204)
    else:
        assert response.status_code == expected


@pytest.mark.parametrize("who", EVERYBODY)
def test_spending_the_assist_budget_is_an_admins_act(client, org_world, who, monkeypatch):
    """A supervisor who could spend it could exhaust it before an admin
    reached the screen. 503 for an admin means the panels are off, which is
    the default - and is still the guard having let them through."""
    response = _call(
        client,
        org_world,
        who,
        "post",
        "/clubs/{slug}/assist",
        {"panel": "registry", "question": "what is on our server?"},
    )
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (503 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_deciding_whether_a_model_may_read_the_registry_is_an_admins_act(client, org_world, who):
    """The same gate as spending the budget, for the decision behind it.

    A supervisor runs crews. Whether this organization's section names, trail
    names and mileages may be read by a third party is the organization's
    decision, and it sits with the people whose seat says they speak for it.
    """
    response = _call(
        client,
        org_world,
        who,
        "put",
        "/clubs/{slug}/assist-consent",
        {"opted_in": True},
    )
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_who_agreed_to_the_assistant_is_not_a_public_reading(client, org_world, who):
    """The boolean is public on the org; the name and the date are not.

    `GET /clubs/{slug}` carries `assist_opted_in` to anybody, because whether
    an organization uses the panels is a fact about the organization. Which of
    its admins clicked the button on which afternoon is a fact about a person.
    """
    response = _call(client, org_world, who, "get", "/clubs/{slug}/assist-consent")
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


# ------------------------------------------------------------------ #
# The rows #1643 found missing
#
# The v1.3.2 release review's test-gap pass (#1643 - The org console's
# permission matrix skips ten endpoints, and the position mark and outbox
# drain have no end-to-end test) read the org writes in `app/routers/`
# against this file and found these with no row. Each is written in the same
# shape as the rows above: the exact success status for the people allowed,
# and `_expected` for everybody else.
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("who", EVERYBODY)
def test_inviting_another_admin_is_an_admins_act(client, org_world, who):
    """A seat is the whole of the organization's authority, so offering one is too."""
    response = _call(client, org_world, who, "post", "/clubs/{slug}/admins", {"email": "secretary@example.org"})
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (201 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_editing_a_role_is_an_admins_act(client, db_session, org_world, who):
    """Editing a role can move its reporting line, so it has `POST /roles`'s
    gate for `POST /roles`'s reason."""
    role = make_role(db_session, org_world["org"], name="Corridor monitor")
    response = _call(client, org_world, who, "patch", f"/clubs/{{slug}}/roles/{role.id}", {"name": "Boundary monitor"})
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_retiring_a_role_is_an_admins_act(client, db_session, org_world, who):
    role = make_role(db_session, org_world["org"], name="Corridor monitor")
    response = _call(client, org_world, who, "delete", f"/clubs/{{slug}}/roles/{role.id}")
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_adding_a_park_to_the_registry_is_an_admins_act(client, org_world, who):
    """Every registry tier reaches a hiker's phone, the same as the
    `gis-source` row above - so each tier gets its own row rather than being
    assumed to share that one's guard."""
    response = _call(client, org_world, who, "post", "/clubs/{slug}/registry/parks", {"name": "Harriman State Park"})
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (201 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_adding_a_trail_to_the_registry_is_an_admins_act(client, org_world, who):
    path = f"/clubs/{{slug}}/registry/parks/{org_world['park_id']}/trails"
    response = _call(client, org_world, who, "post", path, {"name": "Suffern-Bear Mountain"})
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (201 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_adding_a_section_to_the_registry_is_an_admins_act(client, org_world, who):
    path = f"/clubs/{{slug}}/registry/trails/{org_world['trail_id']}/sections"
    body = {"name": "Pine Meadow South", "start_mile": 14.3, "end_mile": 16.0}
    response = _call(client, org_world, who, "post", path, body)
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (201 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_putting_somebody_on_a_stretch_reaches_supervisors_too(client, org_world, who):
    """Supervisors propose: the write is let through and lands unconfirmed,
    and `test_confirming_an_assignment_is_an_admins_act_not_a_supervisors` is
    the other half. A maintainer proposes nobody."""
    body = {
        "person_id": org_world["people"][MAINTAINER].id,
        "section_id": org_world["section"].id,
        "start_mile": 11.5,
        "end_mile": 12.0,
    }
    response = _call(client, org_world, who, "post", "/clubs/{slug}/assignments", body)
    expected = _expected({ADMIN, CODEOWNER, SUPERVISOR}, who)

    assert response.status_code == (201 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_loading_a_roster_reaches_supervisors_too(client, org_world, who):
    """Roster loading is one of the crew jobs `test_running_crews_reaches_supervisors_too`
    names. A maintainer allowed to load one could deactivate every colleague."""
    body = {"source": "uploaded roster.csv", "entries": [{"email": "ana@ramapotrails.org"}]}
    response = _call(client, org_world, who, "post", "/clubs/{slug}/roster/sync", body)
    expected = _expected({ADMIN, CODEOWNER, SUPERVISOR}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_revoking_a_console_key_is_an_admins_act(client, db_session, org_world, who):
    """Listing keys is admin-only (the row above); revoking one is the write
    that switches off an organization's own embedded roster page."""
    public_key, secret = new_key_pair()
    key = ConsoleKey(club_id=org_world["org"].id, public_key=public_key, secret_hash=hash_secret(secret))
    db_session.add(key)
    db_session.commit()

    response = _call(client, org_world, who, "delete", f"/clubs/{{slug}}/console-keys/{key.id}")
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_calling_off_a_workday_reaches_supervisors_too(client, db_session, org_world, who):
    """`/workdays/{id}/cancel` carries no slug, so its guard is resolved from
    the workday's own organization inside the handler, not by the
    `require_*` dependencies every slug route above goes through."""
    project = make_workday(db_session, org_world["org"])

    response = _call(client, org_world, who, "post", f"/workdays/{project.id}/cancel")
    expected = _expected({ADMIN, CODEOWNER, SUPERVISOR}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_recording_attendance_reaches_supervisors_too(client, db_session, org_world, who):
    """Attendance pre-fills an hours claim an organization reports onward, so a
    volunteer recording their own is the case this row refuses."""
    project = make_workday(db_session, org_world["org"])
    signup = WorkProjectSignup(work_project_id=project.id, person_id=org_world["people"][MAINTAINER].id)
    db_session.add(signup)
    db_session.commit()

    path = f"/workdays/{project.id}/signups/{signup.id}/attendance"
    response = _call(client, org_world, who, "post", path, {"attended": 1})
    expected = _expected({ADMIN, CODEOWNER, SUPERVISOR}, who)

    assert response.status_code == (200 if expected is None else expected)


# ------------------------------------------------------------------ #
# Challenges (#1780, features/CHALLENGES.md)
#
# Five org routes, all admin-only: the list and the counts are a club's
# unpublished work, the CSV carries the names and home addresses hikers sent
# it, and saving or publishing decides where hikers' entries go. A supervisor
# runs crews and does none of these - `/clubs/{slug}/export`'s line.
# ------------------------------------------------------------------ #

# `<slug>-<name>`, the shape the save route requires of an id.
CHALLENGE = "ramapo-trail-conference-fire-towers-2027"


def _challenge_definition() -> dict:
    return {
        "id": CHALLENGE,
        "org": "ramapo-trail-conference",
        "trail": "LP",
        "name": "Fire towers of the Ramapos",
        "status": "draft",
        "window": {"opens": None, "closes": None},
        "items": [],
    }


def _owned_challenge(db_session, world) -> None:
    db_session.add(ClubChallenge(challenge_id=CHALLENGE, club_id=world["org"].id, definition=_challenge_definition()))
    db_session.commit()


@pytest.mark.parametrize("who", EVERYBODY)
def test_the_challenges_list_reaches_admins_only(client, org_world, who):
    response = _call(client, org_world, who, "get", "/clubs/{slug}/challenges")
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_a_challenges_counts_reach_admins_only(client, db_session, org_world, who):
    _owned_challenge(db_session, org_world)

    response = _call(client, org_world, who, "get", f"/clubs/{{slug}}/challenges/{CHALLENGE}/counts")
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_a_challenges_entries_csv_reaches_admins_only(client, db_session, org_world, who):
    """Names, emails and home addresses hikers sent this club. A supervisor
    reads the roster screen; a drawing's entrants are not a crew."""
    _owned_challenge(db_session, org_world)

    response = _call(client, org_world, who, "get", f"/clubs/{{slug}}/challenges/{CHALLENGE}/entries")
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_saving_a_challenge_is_an_admins_act(client, org_world, who):
    """Saving claims the id, which is what routes hikers' entries to this club."""
    response = _call(
        client,
        org_world,
        who,
        "put",
        f"/clubs/{{slug}}/challenges/{CHALLENGE}",
        {"definition": _challenge_definition()},
    )
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", EVERYBODY)
def test_putting_a_challenge_up_for_review_is_an_admins_act(client, db_session, org_world, who):
    """200 with `pull_request: null` for an admin: the opener is off by
    default, and the guard still let them through to find that out."""
    _owned_challenge(db_session, org_world)

    response = _call(client, org_world, who, "post", f"/clubs/{{slug}}/challenges/{CHALLENGE}/publish")
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


def test_ids_from_another_organization_are_404_here(client, db_session, org_world):
    """An admin of B, naming A's role, key, park or trail under B's own slug.

    B's admin passes B's gate honestly - they ARE an admin there - so the
    only thing standing between them and A's rows is each handler filtering
    the id by `club_id`. 404 rather than 403, because a 403 would confirm the
    id exists somewhere. A's rows are read back afterwards: a handler that
    answered 404 after writing would pass the status check alone.
    """
    a = org_world["org"]
    role = make_role(db_session, a, name="Corridor monitor")
    public_key, secret = new_key_pair()
    key = ConsoleKey(club_id=a.id, public_key=public_key, secret_hash=hash_secret(secret))
    db_session.add(key)
    db_session.commit()
    role_id, key_id = role.id, key.id

    _owned_challenge(db_session, org_world)

    b = make_org(db_session, slug="another-conference", state=OrgState.claimed)
    b_admin = make_profile(db_session)
    make_admin(db_session, b, b_admin, is_codeowner=True)
    db_session.commit()

    for method, path, body in (
        ("get", f"/clubs/{b.slug}/challenges/{CHALLENGE}/counts", None),
        ("get", f"/clubs/{b.slug}/challenges/{CHALLENGE}/entries", None),
        ("post", f"/clubs/{b.slug}/challenges/{CHALLENGE}/publish", None),
        ("patch", f"/clubs/{b.slug}/roles/{role_id}", {"name": "Taken over"}),
        ("delete", f"/clubs/{b.slug}/roles/{role_id}", None),
        ("delete", f"/clubs/{b.slug}/console-keys/{key_id}", None),
        ("post", f"/clubs/{b.slug}/registry/parks/{org_world['park_id']}/trails", {"name": "Planted"}),
        ("post", f"/clubs/{b.slug}/registry/trails/{org_world['trail_id']}/sections", {"name": "Planted"}),
    ):
        kwargs = {"headers": auth_headers(b_admin.id)}
        if body is not None:
            kwargs["json"] = body
        assert getattr(client, method)(path, **kwargs).status_code == 404, f"{method} {path}"

    db_session.expire_all()
    role_after = db_session.get(OrgRole, role_id)
    assert role_after is not None and role_after.name == "Corridor monitor"
    assert role_after.retired_at is None
    assert db_session.get(ConsoleKey, key_id).revoked_at is None
    assert db_session.query(OrgTrail).filter(OrgTrail.park_id == org_world["park_id"]).count() == 1
    assert db_session.query(OrgSection).filter(OrgSection.trail_id == org_world["trail_id"]).count() == 1
    assert db_session.query(OrgPark).filter(OrgPark.club_id == b.id).count() == 0


# ------------------------------------------------------------------ #
# The outsider, on their own
# ------------------------------------------------------------------ #


def test_a_seat_at_one_organization_is_not_a_seat_at_another(client, db_session, org_world):
    """The mistake a permission model makes once and cannot make quietly.

    Somebody who is a codeowner at their own organization has no standing at
    anybody else's, and the check has to be per-organization rather than per
    person.
    """
    theirs = make_org(db_session, slug="another-conference", state=OrgState.claimed)
    stranger = make_profile(db_session)
    make_admin(db_session, theirs, stranger, is_codeowner=True)
    db_session.commit()

    for method, path, body in (
        ("get", "/clubs/{slug}/roster", None),
        ("get", "/clubs/{slug}/export", None),
        ("get", "/clubs/{slug}/challenges", None),
        ("patch", "/clubs/{slug}", {"region": "nope"}),
        ("delete", "/clubs/{slug}", None),
    ):
        url = path.replace("{slug}", org_world["org"].slug)
        kwargs = {"headers": auth_headers(stranger.id)}
        if body is not None:
            kwargs["json"] = body
        assert getattr(client, method)(url, **kwargs).status_code == 403, f"{method} {path}"


def test_an_invited_admin_who_has_not_approved_is_not_an_admin_yet(client, db_session, org_world):
    """`approved_at` is the gate, not the invitation.

    An invited secretary who has not answered cannot publish a registry -
    otherwise naming somebody as an admin would grant the access before they
    had agreed to hold it.
    """
    invited = make_profile(db_session)
    make_admin(db_session, org_world["org"], invited, approved=False)
    db_session.commit()

    response = client.get(f"/clubs/{org_world['org'].slug}/export", headers=auth_headers(invited.id))

    assert response.status_code == 403


def test_the_access_endpoint_tells_each_person_the_truth_about_themselves(client, org_world):
    """The rail draws from this, so a wrong answer here is a screen offering
    somebody a door that is locked."""
    expected = {
        ADMIN: {"is_admin": True, "is_codeowner": False, "can_touch_registry": True},
        CODEOWNER: {"is_admin": True, "is_codeowner": True, "can_touch_registry": True},
        SUPERVISOR: {"is_admin": False, "is_supervisor": True, "can_read_roster": True},
        MAINTAINER: {"is_admin": False, "is_supervisor": False, "is_volunteer": True},
        OUTSIDER: {"is_admin": False, "is_supervisor": False, "is_volunteer": False},
    }

    for who, wanted in expected.items():
        body = _call(client, org_world, who, "get", "/clubs/{slug}/access").json()
        for key, value in wanted.items():
            assert body[key] is value, f"{who}: {key} was {body[key]}, wanted {value}"


def test_a_maintainer_can_read_the_roster_of_nothing_and_still_walk_their_miles(client, org_world):
    """The point of separating `is_volunteer` from the management flags.

    A maintainer is refused the roster and is NOT refused the organization -
    they hold a section here, and a model that answered 403 to everything
    would lock a volunteer out of their own trails.
    """
    assert _call(client, org_world, MAINTAINER, "get", "/clubs/{slug}/roster").status_code == 403
    assert _call(client, org_world, MAINTAINER, "get", "/clubs/{slug}").status_code == 200

    body = _call(client, org_world, MAINTAINER, "get", "/clubs/{slug}/access").json()
    assert body["is_volunteer"] is True
    assert body["can_manage_volunteers"] is False


# ------------------------------------------------------------------ #
# The structure survey: #1984 — A club's enrolment, settings and waiver have
# endpoints, and an enrolled volunteer is a person `org_access` did not know
# about (features/STRUCTURE_INVENTORY.md)
# ------------------------------------------------------------------ #
#
# One more kind of person, and only for these rows: somebody enrolled in the
# club's survey who holds no seat, no role and no assignment. A roving
# volunteer is not a maintainer of anything, so every row above would treat
# them as an outsider - which is right, and is why EVERYBODY is left as it
# is rather than widened under rows that never asked about them.

ENROLLED_VOLUNTEER = "enrolled volunteer"
SURVEY_PEOPLE = (*EVERYBODY, ENROLLED_VOLUNTEER)
SIGNED_IN = set(SURVEY_PEOPLE) - {SIGNED_OUT}

WAIVER = {
    "waiver_text": "I walk at my own risk and will not repair anything I log.",
    "waiver_version": "2026-1",
    "claim_days_ahead": 14,
    "coverage_window_days": 90,
    "coverage_min_records": 3,
    "stale_days": 365,
}


@pytest.fixture
def survey_world(db_session, org_world):
    """`org_world`, with a written waiver and one enrolled, trained volunteer."""
    org = org_world["org"]
    volunteer = make_profile(db_session)
    db_session.add(
        InventoryClubSettings(club_id=org.id, waiver_text=WAIVER["waiver_text"], waiver_version=WAIVER["waiver_version"])
    )
    db_session.add(
        InventoryEnrollment(
            club_id=org.id,
            person_id=volunteer.id,
            waiver_version=WAIVER["waiver_version"],
            typed_name="Pat R.",
            training_completed_at=utc_now(),
        )
    )
    db_session.commit()
    return {**org_world, "people": {**org_world["people"], ENROLLED_VOLUNTEER: volunteer}}


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_a_clubs_survey_settings_are_readable_by_anybody_signed_in(client, survey_world, who):
    """The waiver has to be readable before it is signed, by somebody who
    holds nothing at the club yet."""
    response = _call(client, survey_world, who, "get", "/clubs/{slug}/inventory/settings")
    expected = _expected(SIGNED_IN, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_a_clubs_survey_settings_are_an_admins_to_change(client, survey_world, who):
    """The waiver and the thresholds are the club's rules. Not a supervisor's,
    and not the volunteers' who sign them."""
    response = _call(client, survey_world, who, "put", "/clubs/{slug}/inventory/settings", WAIVER)
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_anybody_signed_in_can_join_a_clubs_survey(client, survey_world, who):
    """A roving volunteer need not hold anything at the club. The one already
    enrolled gets their enrolment back rather than an error."""
    response = _call(
        client,
        survey_world,
        who,
        "post",
        "/clubs/{slug}/inventory/enrollments",
        {"typed_name": "Somebody", "waiver_version": WAIVER["waiver_version"]},
    )
    expected = _expected(SIGNED_IN, who)

    if expected is not None:
        assert response.status_code == expected
    else:
        assert response.status_code == (200 if who == ENROLLED_VOLUNTEER else 201)


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_anybody_signed_in_can_read_their_own_survey_enrolment(client, survey_world, who):
    response = _call(client, survey_world, who, "get", "/clubs/{slug}/inventory/enrollments/me")
    expected = _expected(SIGNED_IN, who)

    assert response.status_code == (200 if expected is None else expected)
    if expected is None:
        assert (response.json() is not None) is (who == ENROLLED_VOLUNTEER)


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_only_an_enrolled_volunteer_can_finish_the_field_guide(client, survey_world, who):
    """Everybody signed in reaches the endpoint; only somebody enrolled has a
    field guide to finish, and the rest are told so with a 404 - their own
    enrolment does not exist, which is not a permission refused."""
    response = _call(client, survey_world, who, "patch", "/clubs/{slug}/inventory/enrollments/me", {"training_completed": True})
    expected = _expected(SIGNED_IN, who)

    if expected is not None:
        assert response.status_code == expected
    else:
        assert response.status_code == (200 if who == ENROLLED_VOLUNTEER else 404)


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_only_an_enrolled_volunteer_can_upload_a_survey_record(client, survey_world, who):
    """#1985 — An observation uploads once, idempotent on its id, creates its structure when the structure is new, and keeps every GPS reading it was given.

    An admin who has not joined the survey cannot file a record as
    if they had walked it; the waiver and the field guide come first for
    everybody."""
    body = {
        "id": str(uuid.uuid4()),
        "structure_id": str(uuid.uuid4()),
        "kind": "bridge",
        "captured_at": "2026-11-02T10:14:00Z",
        "readings": [{"lat": 41.4321, "lon": -73.8765, "acc": 4.3, "t": 0}],
        "readings_seconds": 1,
        "condition": "good",
        "repair": "leave",
    }
    response = _call(client, survey_world, who, "post", "/clubs/{slug}/inventory/observations", body)
    expected = _expected({ENROLLED_VOLUNTEER}, who)

    assert response.status_code == (201 if expected is None else expected)


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_only_an_enrolled_volunteer_can_start_a_survey_walk(client, survey_world, who):
    """#1991 — A survey pass records where a walk really started and ended, including when it ended early.

    A walk is the frame records are logged in, so it takes what logging a
    record takes: the waiver and the field guide, for the admin too."""
    body = {"id": str(uuid.uuid4()), "trail_id": survey_world["trail_id"], "started_at": "2026-11-02T08:00:00Z"}
    response = _call(client, survey_world, who, "post", "/clubs/{slug}/inventory/passes", body)
    expected = _expected({ENROLLED_VOLUNTEER}, who)

    assert response.status_code == (201 if expected is None else expected)


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_only_the_volunteer_who_started_a_walk_can_finish_it(client, survey_world, who):
    """#1991. Everybody else here is refused at the door, since only the
    walker is enrolled. Another enrolled volunteer gets past the door and
    finds no walk (404); test_routers_inventory_passes.py holds that case."""
    volunteer = survey_world["people"][ENROLLED_VOLUNTEER]
    pass_id = str(uuid.uuid4())
    started = client.post(
        f"/clubs/{survey_world['org'].slug}/inventory/passes",
        json={"id": pass_id, "trail_id": survey_world["trail_id"], "started_at": "2026-11-02T08:00:00Z"},
        headers=auth_headers(volunteer.id),
    )
    assert started.status_code == 201

    response = _call(
        client, survey_world, who, "patch", f"/clubs/{{slug}}/inventory/passes/{pass_id}", {"finished_at": "2026-11-02T11:00:00Z"}
    )
    expected = _expected({ENROLLED_VOLUNTEER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.fixture
def survey_photo(client, db_session, survey_world, photo_bucket):
    """`survey_world` with a bucket, and one record of the enrolled
    volunteer's, in the world's section, carrying photo 1 (#1986 —
    Observation photos use the report pipeline with a key of their own and
    no table)."""
    volunteer = survey_world["people"][ENROLLED_VOLUNTEER]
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
    base = f"/clubs/{survey_world['org'].slug}/inventory/observations"
    assert client.post(base, json=body, headers=auth_headers(volunteer.id)).status_code == 201
    photo = {**auth_headers(volunteer.id), "Content-Type": "image/jpeg"}
    assert client.put(f"{base}/{record_id}/photos/1", content=b"\xff\xd8\xff\xe0 jpeg", headers=photo).status_code == 200
    structure_id = db_session.get(InventoryObservation, record_id).structure_id
    db_session.get(InventoryStructure, structure_id).section_id = survey_world["section"].id
    db_session.commit()
    return {**survey_world, "record": record_id}


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_only_the_volunteer_who_logged_a_record_can_add_its_photos(client, survey_photo, who):
    """#1986 — Observation photos use the report pipeline with a key of their own and no table.

    Everybody else is refused before a byte is read: 403 for the
    people the survey's volunteer check turns away."""
    path = f"/clubs/{{slug}}/inventory/observations/{survey_photo['record']}/photos/2"
    url = path.replace("{slug}", survey_photo["org"].slug)
    headers = {**_headers(survey_photo, who), "Content-Type": "image/jpeg"}
    response = client.put(url, content=b"\xff\xd8\xff\xe0 jpeg", headers=headers)
    expected = _expected({ENROLLED_VOLUNTEER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_a_records_photo_reaches_its_volunteer_and_its_reviewers_and_is_a_404_to_everybody_else(client, survey_photo, who):
    """#1986 — Observation photos use the report pipeline with a key of their own and no table.

    The volunteer, the club's admins, and the supervisor whose role
    reaches the record's section. A maintainer and an outsider get the same
    404 a missing photo gets - a 403 would confirm the record exists."""
    response = _call(
        client, survey_photo, who, "get", f"/clubs/{{slug}}/inventory/observations/{survey_photo['record']}/photos/1/link"
    )
    if who == SIGNED_OUT:
        assert response.status_code == 401
    elif who in {ADMIN, CODEOWNER, SUPERVISOR, ENROLLED_VOLUNTEER}:
        assert response.status_code == 200
    else:
        assert response.status_code == 404


@pytest.mark.parametrize("path", ["/clubs/{slug}/inventory/export.csv", "/clubs/{slug}/inventory/export.geojson"])
@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_the_inventory_exports_reach_admins_only(client, survey_world, who, path):
    """#1993 — The inventory exports as CSV and GeoJSON for the club's GIS,
    admin-only, with every estimate labelled as one.

    The permissions table in features/STRUCTURE_INVENTORY.md: a club admin,
    as `download_entries`. Not a supervisor, and not the volunteers who
    walked the records."""
    response = _call(client, survey_world, who, "get", path)
    expected = _expected({ADMIN, CODEOWNER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_only_an_enrolled_volunteer_can_see_where_a_walk_is_needed(client, survey_world, who):
    """#1988 — Priority areas are sections scored by the records in them, and a claim is a day a volunteer means to walk one.

    The design's permissions table puts the priority areas with the survey's
    volunteer, beside claiming a day and uploading a record."""
    path = f"/clubs/{{slug}}/inventory/areas?trail={survey_world['trail_id']}"
    response = _call(client, survey_world, who, "get", path)
    expected = _expected({ENROLLED_VOLUNTEER}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_only_an_enrolled_volunteer_can_claim_a_day_on_a_section(client, survey_world, who):
    body = {"section_id": survey_world["section"].id, "walk_on": utc_now().date().isoformat()}
    response = _call(client, survey_world, who, "post", "/clubs/{slug}/inventory/claims", body)
    expected = _expected({ENROLLED_VOLUNTEER}, who)

    assert response.status_code == (201 if expected is None else expected)


@pytest.fixture
def survey_record(db_session, survey_world):
    """`survey_world` with one submitted record of the enrolled volunteer's,
    on a structure in the world's section, which the supervisor's role
    reaches."""
    volunteer = survey_world["people"][ENROLLED_VOLUNTEER]
    structure = InventoryStructure(
        club_id=survey_world["org"].id,
        section_id=survey_world["section"].id,
        kind="bridge",
        lat=41.43,
        lon=-73.88,
        created_by=volunteer.id,
    )
    db_session.add(structure)
    db_session.flush()
    record = InventoryObservation(
        structure_id=structure.id,
        club_id=survey_world["org"].id,
        volunteer_id=volunteer.id,
        captured_at=utc_now(),
        lat=41.43,
        lon=-73.88,
        accuracy_m=4.3,
        readings_count=1,
        readings_seconds=0,
        readings=[{"lat": 41.43, "lon": -73.88, "acc": 4.3, "t": 0}],
        condition="poor",
        repair="major",
    )
    db_session.add(record)
    db_session.commit()
    return {**survey_world, "record": record.id}


@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_the_review_queue_reaches_the_local_chair_and_section_supervisors_only(client, survey_record, who):
    """#1989 — The club's chain reviews: accept, send back, merge, not ours, each with a note and an audit column, and a section supervisor sees only their sections.

    The Local Chair is any approved club admin (decided 2026-11-04). The
    volunteer who logged a record does not review it, and neither does a
    maintainer whose assignment is on the same section."""
    response = _call(client, survey_record, who, "get", "/clubs/{slug}/inventory/queue")
    expected = _expected({ADMIN, CODEOWNER, SUPERVISOR}, who)

    assert response.status_code == (200 if expected is None else expected)


@pytest.mark.parametrize("verb", ["accept", "return", "not-ours"])
@pytest.mark.parametrize("who", SURVEY_PEOPLE)
def test_only_the_local_chair_and_the_records_section_supervisor_can_review_it(client, survey_record, who, verb):
    """#1989 — The club's chain reviews: accept, send back, merge, not ours, each with a note and an audit column, and a section supervisor sees only their sections."""
    path = f"/clubs/{{slug}}/inventory/observations/{survey_record['record']}/{verb}"
    response = _call(client, survey_record, who, "post", path, {"note": "Checked against the 2017 list."})
    expected = _expected({ADMIN, CODEOWNER, SUPERVISOR}, who)

    assert response.status_code == (200 if expected is None else expected)
