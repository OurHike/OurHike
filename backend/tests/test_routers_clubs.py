"""Tests for `/clubs` - registering an organization and running one (#1539).

What these hold, in the order the design cares about them:

- **Registering names you as the first admin**, so there is no anonymous
  path and the domain check runs against a *verified* address rather than a
  typed one.
- **A decline is reversible and is never a rejection.** The pair of tests at
  the bottom is the whole of that promise: declining pauses, approving after
  declining clears the refusal.
- **A contested claim freezes and waits for a person.** No automatic exit,
  because a timer resolves the contest in favour of whoever was patient.
- **Deleting an organization does not delete its volunteers' records**, which
  belong to them and survive the org winding up.
"""

import re
import uuid

import pytest

from app.core.time import utc_now
from app.models.club import Club, OrgAdmin, OrgState, VerifiedBy
from app.models.org_role import RoleInvite
from app.models.profile import Role
from app.models.volunteer_hours import HoursActivity, VolunteerHoursRecord
from app.schemas.org import PUBLIC_EMAIL_DOMAINS, address_is_at_domain, normalise_domain, why_domain_proves_nothing
from tests.factories import make_admin, make_assignment, make_org, make_profile, make_section
from tests.tokens import auth_headers

_REGISTRATION = {
    "name": "Ramapo Trail Conference",
    "slug": "ramapo-trail-conference",
    "domain": "ramapotrails.org",
    "website": "https://ramapotrails.org",
    "membership_url": "https://ramapotrails.org/join",
    "donation_url": "https://ramapotrails.org/give",
    "admins": [{"email": "joseph@ramapotrails.org", "title": "Crew lead"}],
}


def _register(client, user_id, *, email="maria@ramapotrails.org", **overrides):
    return client.post(
        "/clubs",
        json={**_REGISTRATION, **overrides},
        headers=auth_headers(user_id, email=email),
    )


def test_registering_requires_an_account(client):
    assert client.post("/clubs", json=_REGISTRATION).status_code == 401


def test_registering_makes_the_caller_an_approved_admin(client, db_session):
    user_id = str(uuid.uuid4())

    response = _register(client, user_id)

    assert response.status_code == 201
    body = response.json()
    assert body["slug"] == "ramapo-trail-conference"
    assert body["state"] == "claimed"
    seats = db_session.query(OrgAdmin).all()
    assert [seat.person_id for seat in seats] == [user_id]
    assert seats[0].approved_at is not None


def test_the_other_admins_become_invites_rather_than_seats(client, db_session):
    """OurHike cannot create a user, so a named admin who has never signed in
    is a pending grant rather than a row claiming they agreed to anything."""
    _register(client, str(uuid.uuid4()))

    invites = db_session.query(RoleInvite).all()
    assert [invite.email for invite in invites] == ["joseph@ramapotrails.org"]
    assert invites[0].claimed_at is None


def test_nobody_can_register_an_organization_they_have_no_address_at(client):
    response = _register(
        client,
        str(uuid.uuid4()),
        email="somebody@gmail.com",
        admins=[{"email": "friend@gmail.com"}],
    )

    assert response.status_code == 422
    assert "ramapotrails.org" in response.json()["detail"]


def test_a_public_webmail_domain_cannot_be_registered_as_an_organizations_own(client):
    """#1641 finding 3: `gmail.com` passed the domain proof, because anybody
    can get an address there - the registrant's own gmail.com address
    trivially "held" gmail.com, which proves nothing about who runs an
    organization. This has to fail before the domain-holds check ever runs,
    because a registrant with a gmail.com address always holds gmail.com."""
    response = _register(
        client,
        str(uuid.uuid4()),
        email="somebody@gmail.com",
        domain="gmail.com",
        admins=[],
    )

    assert response.status_code == 422
    assert "public email provider" in response.json()["detail"][0]["msg"]


def test_an_invited_admin_on_the_domain_gets_the_registration_accepted(client):
    """The caller does not personally have to hold the address - one of the
    three does, which is what an org whose chair uses a personal email needs.

    Accepted, but see the test below for what it is accepted AS. The address
    here is one the registrant typed, and typing it proves nothing.
    """
    response = _register(
        client,
        str(uuid.uuid4()),
        email="chair@gmail.com",
        admins=[{"email": "secretary@ramapotrails.org"}],
    )

    assert response.status_code == 201


def test_a_registration_proved_only_by_a_typed_address_is_held(client, db_session):
    """An address the registrant typed for somebody else is a CLAIM about
    that person, not evidence about the registrant.

    Taking it as evidence let anybody register any organization under any
    domain - type one address at it, and the real org is locked out of its
    own slug with a stranger recorded as its first admin. So the row is
    written and the registration is accepted, but nothing about it is called
    verified: `pending`, and `verified_by` stays null because nobody has
    verified anything yet. `approve_seat` is where that changes.
    """
    response = _register(
        client,
        str(uuid.uuid4()),
        email="chair@gmail.com",
        admins=[{"email": "secretary@ramapotrails.org"}],
    )

    assert response.status_code == 201
    assert response.json()["state"] == "pending"
    club = db_session.query(Club).one()
    assert club.state == OrgState.pending
    assert club.verified_by is None


def test_a_registration_the_registrant_can_prove_is_claimed_outright(client, db_session):
    """The other side of the same fork, pinned so the two cannot drift: when
    the signed-in account itself holds the domain, the provider has already
    verified that address, and there is nothing left to wait for."""
    _register(client, str(uuid.uuid4()), email="maria@ramapotrails.org")

    club = db_session.query(Club).one()
    assert club.state == OrgState.claimed
    assert club.verified_by == VerifiedBy.email


def test_a_held_organization_is_not_in_the_public_list(client, db_session):
    """`unclaimed` is public because it is a real organization whose trails
    hikers already walk. A held registration is not that - nobody at the
    organization has confirmed it exists here, so publishing it would put
    our word behind a row a stranger typed."""
    _register(
        client,
        str(uuid.uuid4()),
        email="chair@gmail.com",
        admins=[{"email": "secretary@ramapotrails.org"}],
    )

    listed = client.get("/clubs").json()

    assert [org["slug"] for org in listed] == []


def test_a_subdomain_counts_as_the_organizations_domain(client):
    response = _register(client, str(uuid.uuid4()), email="maria@trails.ramapotrails.org")

    assert response.status_code == 201


def test_a_taken_address_is_refused_by_name(client):
    _register(client, str(uuid.uuid4()))

    response = _register(client, str(uuid.uuid4()))

    assert response.status_code == 409
    assert "/org/ramapo-trail-conference" in response.json()["detail"]


def test_a_reserved_slug_is_refused(client):
    response = _register(client, str(uuid.uuid4()), slug="volunteers")

    assert response.status_code == 422


def test_a_slug_with_spaces_is_refused(client):
    response = _register(client, str(uuid.uuid4()), slug="Ramapo Trail Conference")

    assert response.status_code == 422


def test_anybody_can_read_a_published_organization(client, db_session):
    make_org(db_session)

    response = client.get("/clubs/ramapo-trail-conference")

    assert response.status_code == 200
    assert response.json()["name"] == "Ramapo Trail Conference"


def test_a_deleted_organization_answers_404_rather_than_410(client, db_session):
    """A person who should not know an org ever existed learns nothing from a
    404, and the people entitled to know already have its export."""
    make_org(db_session, state=OrgState.deleted)

    assert client.get("/clubs/ramapo-trail-conference").status_code == 404


def test_the_sidebar_reads_its_own_permissions_from_the_server(client, db_session):
    org = make_org(db_session, state=OrgState.claimed)
    admin = make_profile(db_session)
    make_admin(db_session, org, admin)

    response = client.get("/clubs/ramapo-trail-conference/access", headers=auth_headers(admin.id))

    assert response.status_code == 200
    assert response.json()["is_admin"] is True
    assert response.json()["can_touch_registry"] is True


def test_a_signed_in_stranger_gets_every_flag_false_rather_than_a_403(client, db_session):
    """The public org page and the claim flow both need this to resolve rather
    than refuse - and the console's sidebar reads it to draw nothing."""
    make_org(db_session, state=OrgState.claimed)

    response = client.get("/clubs/ramapo-trail-conference/access", headers=auth_headers(str(uuid.uuid4())))

    assert response.status_code == 200
    assert response.json()["is_admin"] is False
    assert response.json()["can_manage_volunteers"] is False


def test_claiming_needs_an_address_at_the_organizations_domain(client, db_session):
    make_org(db_session)
    claimer = make_profile(db_session)

    response = client.post(
        "/clubs/ramapo-trail-conference/claim",
        json={"title": "Trails chair"},
        headers=auth_headers(claimer.id, email="someone@gmail.com"),
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    ("domain", "proves_nothing"),
    [
        ("ramapotrails.org", False),
        ("trails.example.org", False),
        ("RamapoTrails.org.", False),
        ("gmail.com", True),
        ("GMAIL.COM", True),
        ("Gmail.com", True),
        ("gmail.com ", True),
        (" gmail.com", True),
        ("gmail.com\n", True),
        ("gmail.com.", True),
        ("com", True),
        ("com.", True),
        ("", True),
        (" ", True),
        (".", True),
        ("mallory.fastmail.com", True),
        ("www.gmail.com", True),
        ("trails.hotmail.co.uk", True),
        ("co.uk", True),
        ("CO.UK.", True),
        ("org.au", True),
        ("ny.us", True),
        ("k12.ny.us", True),
        ("on.ca", True),
        # Somebody's own name, on or under the same words.
        ("ramblers.org.uk", False),
        ("trails.ramblers.org.uk", False),
        ("dec.ny.us", False),
        ("org.com", False),
        ("nynjtc.us", False),
        # A real public suffix the word list does not name, so it still
        # passes: closing this needs the Public Suffix List (item 5 of #1918).
        ("oslo.no", False),
    ],
)
def test_one_rule_says_which_domains_prove_nothing_about_who_runs_an_organization(domain, proves_nothing):
    """The rule registering, nominating and claiming all ask (#1909 - A
    nomination and a claim make a free webmail account the codeowner of any
    organization name, the seat #1635 closed on POST /clubs). It normalises
    before it judges - stripped, lowercased, no trailing dot - so no spelling
    the address check would still match an address against gets through."""
    assert (why_domain_proves_nothing(domain) is not None) is proves_nothing


# The 2026-11-04 security review's probes of `OrgCreate`: none is a hostname,
# and the old validator stored each one (the last cut down to
# `ramapotrails.org/trails`) because it refused only a missing dot and a space.
# Each pair is what was typed and what the old validator stored.
_NOT_A_HOSTNAME = [
    ("ramapotrails.org/foo", "ramapotrails.org/foo"),
    ("ramapotrails.org:443", "ramapotrails.org:443"),
    ("ramapotrails.org\tfoo", "ramapotrails.org\tfoo"),
    ("https://ramapotrails.org/trails/", "ramapotrails.org/trails"),
]

# gmail.com, spelled so that a strip-and-lowercase rule read some other
# domain, while the UTS #46 fold `normalise_domain` applies reads gmail.com.
_GMAIL_IN_DISGUISE = [
    "gmail.com​",  # a zero-width space after it
    "gm​ail.com",  # and inside it
    "﻿gmail.com",  # a byte-order mark before it
    "ｇｍａｉｌ.com",  # fullwidth letters
    "gmail。com",  # an ideographic full stop for the dot
]


@pytest.mark.parametrize(("typed", "stored_before"), _NOT_A_HOSTNAME)
def test_a_domain_that_is_not_a_bare_hostname_proves_nothing(typed, stored_before):
    """`why_domain_proves_nothing` returned None for all four, and
    `OrgCreate` stored each one; claiming and releasing a held registration
    then compared addresses against what it stored. Nominating never reached
    these: its old `_domain_of` read the host with `urlsplit`, which drops a
    path, a port and a scheme and deletes a tab, so a tab inside the name
    came back as `ramapotrails.orgfoo` (both replayed against the code
    before `normalise_domain`, 2026-11-04)."""
    assert normalise_domain(typed) is None
    assert normalise_domain(stored_before) is None
    assert "is not a bare domain name" in (why_domain_proves_nothing(typed) or "")
    assert "is not a bare domain name" in (why_domain_proves_nothing(stored_before) or "")


@pytest.mark.parametrize("disguised", _GMAIL_IN_DISGUISE)
def test_gmail_spelled_with_invisible_or_fullwidth_characters_still_proves_nothing(disguised):
    """The rule stripped and lowercased, and none of these five is
    `gmail.com` to `str.strip` and `str.lower`, so each returned None."""
    assert normalise_domain(disguised) == "gmail.com"
    assert "gmail.com is a public email provider" in (why_domain_proves_nothing(disguised) or "")


@pytest.mark.parametrize(
    ("value", "normalised"),
    [
        ("ramapotrails.org", "ramapotrails.org"),
        (" RamapoTrails.ORG. ", "ramapotrails.org"),
        ("trails.ramapotrails.org", "trails.ramapotrails.org"),
        ("bücher.de", "xn--bcher-kva.de"),
        ("xn--bcher-kva.de", "xn--bcher-kva.de"),
        ("ramapotrails.org..", None),
        (".ramapotrails.org", None),
        ("ramapo_trails.org", None),
        ("-ramapotrails.org", None),
        ("ramapotrails", None),
        ("gmail.com‍", None),
        ("", None),
        (None, None),
    ],
)
def test_normalise_domain_answers_one_spelling_or_none(value, normalised):
    """What every door stores and compares: one trailing dot is the same
    name, a second is not; a real non-ASCII label is its `xn--` form, so a
    Unicode address and the stored domain meet in one spelling."""
    assert normalise_domain(value) == normalised


@pytest.mark.parametrize(
    ("address", "domain", "at_it"),
    [
        ("maria@ramapotrails.org", "ramapotrails.org", True),
        ("maria@trails.ramapotrails.org", "ramapotrails.org", True),
        ("Maria@RamapoTrails.ORG", " ramapotrails.org. ", True),
        ("maria@xn--bcher-kva.de", "bücher.de", True),
        ("maria@notramapotrails.org", "ramapotrails.org", False),
        ("maria@ramapotrails.org.evil.com", "ramapotrails.org", False),
        ("maria@ramapotrails.org", "trails.ramapotrails.org", False),
        *[(f"sec@{stored}", stored, False) for _, stored in _NOT_A_HOSTNAME],
        ("not-an-address", "ramapotrails.org", False),
        (None, "ramapotrails.org", False),
        ("maria@ramapotrails.org", None, False),
    ],
)
def test_an_address_is_at_a_domain_or_a_subdomain_of_it_and_nothing_else(address, domain, at_it):
    """The subdomain rule registering, claiming and nominating all ask, in
    one function. An invitation typed at a string that is not a hostname
    used to "hold" that string, because both sides were compared as typed."""
    assert address_is_at_domain(address, domain) is at_it


@pytest.mark.parametrize(("typed", "stored_before"), _NOT_A_HOSTNAME)
def test_registering_refuses_a_domain_that_is_not_a_bare_hostname(client, db_session, typed, stored_before):
    """`OrgCreate` stored each of these, and an invitation typed at the
    stored string "held" it, so the registration came back 201 `pending`
    on a domain no mailbox is at - and held the slug."""
    response = _register(client, str(uuid.uuid4()), domain=typed, admins=[{"email": f"sec@{stored_before}"}])

    assert response.status_code == 422, response.text
    assert "give the bare domain" in response.json()["detail"][0]["msg"]
    assert db_session.query(Club).count() == 0


@pytest.mark.parametrize("disguised", _GMAIL_IN_DISGUISE)
def test_registering_gmail_spelled_in_disguise_is_refused_as_a_public_provider(client, db_session, disguised):
    """The same door, the other half of the probe: `OrgCreate` asked the rule
    about the spelling as typed, the rule said nothing, and an invitation
    typed at that spelling held it."""
    response = _register(
        client, str(uuid.uuid4()), email="mallory@gmail.com", domain=disguised, admins=[{"email": f"sec@{disguised}"}]
    )

    assert response.status_code == 422, response.text
    assert "gmail.com is a public email provider" in response.json()["detail"][0]["msg"]
    assert db_session.query(Club).count() == 0


def test_every_listed_mail_provider_is_a_plain_lowercase_hostname():
    """`why_domain_proves_nothing` compares a normalised hostname against
    `PUBLIC_EMAIL_DOMAINS` exactly, and a nominated website loses its `www.`
    before it gets there. So an entry with a capital, a stray comma, a
    trailing dot or a leading `www.` could never match, and would refuse
    nothing without anybody noticing."""
    misspelled = [domain for domain in PUBLIC_EMAIL_DOMAINS if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domain)]
    assert misspelled == []
    assert [domain for domain in PUBLIC_EMAIL_DOMAINS if normalise_domain(domain) != domain] == []
    assert not [domain for domain in PUBLIC_EMAIL_DOMAINS if domain.startswith("www.")]


# Five free mail providers the first list of 22 missed. Before they were
# listed, an address at each registered or claimed an organization on it.
_PROVIDERS_THE_FIRST_LIST_MISSED = ["duck.com", "hotmail.co.uk", "web.de", "gmx.de", "email.com"]


@pytest.mark.parametrize("provider", _PROVIDERS_THE_FIRST_LIST_MISSED)
def test_registering_an_organization_on_a_provider_the_first_list_missed_is_refused(client, db_session, provider):
    """`POST /clubs` takes whatever domain the registrant types, and an
    address at a free provider holds that domain the moment it is typed: the
    registration came back `claimed`, verified by email, under any name."""
    response = _register(client, str(uuid.uuid4()), email=f"mallory@{provider}", domain=provider, admins=[])

    assert response.status_code == 422
    assert "public email provider" in response.json()["detail"][0]["msg"]
    assert db_session.query(Club).count() == 0


@pytest.mark.parametrize(
    ("domain", "email"),
    [("co.uk", "mallory@hotmail.co.uk"), ("ny.us", "mallory@anytown.ny.us"), ("k12.ny.us", "mallory@anyschool.k12.ny.us")],
)
def test_registering_an_organization_on_a_registry_suffix_is_refused(client, db_session, domain, email):
    """Item 5 of #1918 - Backend findings the 2026-10-27 pre-launch review
    filed together: none blocks the launch on its own, and each says what it
    rests on. The registration came back `claimed`, verified by email,
    because an address at a subdomain counts as at the domain."""
    response = _register(client, str(uuid.uuid4()), email=email, domain=domain, admins=[])

    assert response.status_code == 422
    assert "a suffix many organizations' domains end in" in response.json()["detail"][0]["msg"]
    assert db_session.query(Club).count() == 0


@pytest.mark.parametrize(
    ("domain", "address"),
    [
        ("gmail.com", "mallory@gmail.com"),
        ("com", "mallory@anything.com"),
        # At a subdomain of `co.uk`, as every address in the country's
        # companies is.
        ("co.uk", "mallory@anything.co.uk"),
        *[(provider, f"mallory@{provider}") for provider in _PROVIDERS_THE_FIRST_LIST_MISSED],
        # Under a provider rather than at it: Fastmail delivers
        # anything@mallory.fastmail.com to the account mallory@fastmail.com.
        ("mallory.fastmail.com", "anything@mallory.fastmail.com"),
    ],
)
def test_an_organization_whose_stored_domain_proves_nothing_cannot_be_claimed(client, db_session, domain, address):
    """#1909: the second half of the side door. A row a nomination wrote
    before nominations refused such a website still carries the domain, and
    the caller's verified address IS at it. Refused before the address check,
    so nobody is seated."""
    make_org(db_session, domain=domain)
    claimer = make_profile(db_session)

    response = client.post(
        "/clubs/ramapo-trail-conference/claim",
        json={"title": "Trails chair"},
        headers=auth_headers(claimer.id, email=address),
    )

    assert response.status_code == 409
    assert "a person has to pick it up" in response.json()["detail"]
    assert db_session.query(OrgAdmin).count() == 0
    db_session.expire_all()
    assert db_session.query(Club).one().state == OrgState.unclaimed


@pytest.mark.parametrize("stored", ["GMAIL.COM", "Gmail.com", "gmail.com ", " gmail.com", "gmail.com\n", *_GMAIL_IN_DISGUISE])
def test_a_stored_webmail_domain_in_another_spelling_still_cannot_be_claimed(client, db_session, stored):
    """`claim_org` asks `why_domain_proves_nothing` about the domain AS
    STORED, and then `_somebody_holds_the_domain` matches the caller's
    address against it, both sides folded through `normalise_domain` now
    (`address_is_at_domain`). The first five spellings are the ones a rule
    that read the row as stored passed while the address check stripped and
    lowercased: `mallory@gmail.com` matched each one and was seated as
    codeowner. The other five are gmail.com in disguise, which the rule and
    the address check both missed before `normalise_domain`, so nobody was
    seated but each was refused for the wrong reason: a 403 "Claiming this
    organization needs an email at" the disguised spelling, or for
    `gmail。com` a 409 calling it a top-level domain (replayed 2026-11-04).
    Today's writers normalise, so a row like this is hand-written or older
    than they are - which is the row this check is for."""
    make_org(db_session, domain=stored)
    claimer = make_profile(db_session)

    response = client.post(
        "/clubs/ramapo-trail-conference/claim",
        json={"title": "Trails chair"},
        headers=auth_headers(claimer.id, email="mallory@gmail.com"),
    )

    assert response.status_code == 409
    assert "gmail.com is a public email provider" in response.json()["detail"]
    assert db_session.query(OrgAdmin).count() == 0
    db_session.expire_all()
    assert db_session.query(Club).one().state == OrgState.unclaimed


def test_a_claim_against_a_domain_that_proves_nothing_never_freezes_the_organization(client, db_session):
    """`frozen` has no automatic exit, so a freeze anybody at gmail.com could
    trigger would be a way to take a claimed organization offline. The refusal
    comes before the freeze, as the address check always has."""
    make_org(db_session, domain="gmail.com", state=OrgState.claimed)
    claimer = make_profile(db_session)

    response = client.post(
        "/clubs/ramapo-trail-conference/claim",
        json={"title": "Trails chair"},
        headers=auth_headers(claimer.id, email="mallory@gmail.com"),
    )

    assert response.status_code == 409
    db_session.expire_all()
    assert db_session.query(Club).one().state == OrgState.claimed


def test_claiming_an_unclaimed_organization_makes_you_its_first_codeowner(client, db_session):
    make_org(db_session)
    claimer = make_profile(db_session)

    response = client.post(
        "/clubs/ramapo-trail-conference/claim",
        json={"title": "Trails chair"},
        headers=auth_headers(claimer.id, email="maria@ramapotrails.org"),
    )

    assert response.status_code == 200
    assert response.json()["state"] == "claimed"
    seat = db_session.query(OrgAdmin).one()
    assert seat.person_id == claimer.id
    assert seat.is_codeowner is True


def test_a_second_claim_freezes_the_organization_for_a_person(client, db_session):
    """Two people at one domain claiming one org is not a race to be won."""
    make_org(db_session)
    first = make_profile(db_session)
    second = make_profile(db_session)
    client.post(
        "/clubs/ramapo-trail-conference/claim",
        json={},
        headers=auth_headers(first.id, email="maria@ramapotrails.org"),
    )

    response = client.post(
        "/clubs/ramapo-trail-conference/claim",
        json={},
        headers=auth_headers(second.id, email="joseph@ramapotrails.org"),
    )

    assert response.status_code == 409
    assert db_session.query(Club).one().state == OrgState.frozen


def test_an_invited_admin_gets_a_seat_the_first_time_they_sign_in(client, db_session):
    """The registration's other admins become `RoleInvite` rows, because
    OurHike cannot create a user (#1169's problem 3). Nothing turned one into
    a seat, so an organization registered through the product had exactly one
    admin forever - and `is_codeowner`'s three-approvals rule, which every
    registry change needs, could never be satisfied by anybody.

    The seat arrives un-approved: being invited is not agreeing, and
    `approve_seat` is where the person says yes.
    """
    _register(client, str(uuid.uuid4()))
    invitee = str(uuid.uuid4())

    # No profile row for them yet - this request is their first sign-in, and
    # `/access` is what the console calls when somebody opens an org.
    client.get(
        "/clubs/ramapo-trail-conference/access",
        headers=auth_headers(invitee, email="joseph@ramapotrails.org"),
    )

    seat = db_session.query(OrgAdmin).filter(OrgAdmin.person_id == invitee).one_or_none()
    assert seat is not None
    assert seat.approved_at is None


def test_an_invite_reaches_somebody_who_already_had_an_account(client, db_session):
    """Invites were applied only on the branch that CREATED a profile row, so
    an invite written after that person's first sign-in never applied at all
    - which is every invite to somebody who already uses OurHike, and the
    common case for an organization naming colleagues who are already hikers.
    """
    _register(client, str(uuid.uuid4()))
    # They already have a profile: they are a hiker who signed in last year.
    invitee = make_profile(db_session)

    client.get(
        "/clubs/ramapo-trail-conference/access",
        headers=auth_headers(invitee.id, email="joseph@ramapotrails.org"),
    )

    seat = db_session.query(OrgAdmin).filter(OrgAdmin.person_id == invitee.id).one_or_none()
    assert seat is not None


def test_a_held_organization_is_released_by_somebody_who_holds_its_domain(client, db_session):
    """What `pending` is waiting for, and the only thing that ends it.

    Approving is the act that carries the meaning, rather than merely signing
    in: signing in proves somebody controls the address, and approving proves
    they agree this organization's registration is theirs. An org verified by
    a sign-in alone would be verified by a secretary who opened OurHike to
    look at a trail.
    """
    _register(
        client,
        str(uuid.uuid4()),
        email="chair@gmail.com",
        admins=[{"email": "secretary@ramapotrails.org"}],
    )
    secretary = make_profile(db_session)
    headers = auth_headers(secretary.id, email="secretary@ramapotrails.org")
    client.get("/clubs/ramapo-trail-conference/access", headers=headers)
    seat = db_session.query(OrgAdmin).filter(OrgAdmin.person_id == secretary.id).one()

    response = client.post(f"/clubs/ramapo-trail-conference/admins/{seat.id}/approve", headers=headers)

    assert response.status_code == 200
    db_session.expire_all()
    club = db_session.query(Club).one()
    assert club.state == OrgState.claimed
    assert club.verified_by == VerifiedBy.email


def test_a_held_organization_stays_held_when_the_approver_is_not_on_its_domain(client, db_session):
    """The registrant approving their own invitation to their own squat is
    the attack this state exists to stop, so approving from off the domain
    releases nothing - the seat is theirs, the verification is not."""
    registrant = str(uuid.uuid4())
    _register(
        client,
        registrant,
        email="chair@gmail.com",
        admins=[{"email": "secretary@ramapotrails.org"}],
    )
    seat = db_session.query(OrgAdmin).filter(OrgAdmin.person_id == registrant).one()

    client.post(
        f"/clubs/ramapo-trail-conference/admins/{seat.id}/approve",
        headers=auth_headers(registrant, email="chair@gmail.com"),
    )

    db_session.expire_all()
    club = db_session.query(Club).one()
    assert club.state == OrgState.pending
    assert club.verified_by is None


def test_approving_a_seat_does_not_release_a_held_organization_on_a_domain_that_proves_nothing(client, db_session):
    """`approve_seat` is the second way out of `pending`, and it rests on the
    proof `claim_org` takes: a verified address at the org's domain. A held
    registration on gmail.com can still be in the table - v1.3.2 to v1.3.4
    held registrations and checked their domain against no list - and the
    registrant's own typed invite to a second gmail.com address released it,
    `claimed` with `verified_by: email`, the moment that address approved.
    Refused the way the claim is, and before the seat or the org is written."""
    registrant = make_profile(db_session)
    org = make_org(db_session, domain="gmail.com", state=OrgState.pending, created_by=registrant.id)
    make_admin(db_session, org, registrant)
    db_session.add(RoleInvite(club_id=org.id, email="mallory2@gmail.com", invited_by=registrant.id, grants_admin_seat=True))
    db_session.commit()
    accomplice = make_profile(db_session)
    headers = auth_headers(accomplice.id, email="mallory2@gmail.com")
    client.get("/clubs/ramapo-trail-conference/access", headers=headers)
    seat = db_session.query(OrgAdmin).filter(OrgAdmin.person_id == accomplice.id).one()

    response = client.post(f"/clubs/ramapo-trail-conference/admins/{seat.id}/approve", headers=headers)

    assert response.status_code == 409
    assert "a person has to pick it up" in response.json()["detail"]
    db_session.expire_all()
    club = db_session.query(Club).one()
    assert club.state == OrgState.pending
    assert club.verified_by is None
    assert db_session.query(OrgAdmin).filter(OrgAdmin.person_id == accomplice.id).one().approved_at is None
    assert db_session.query(OrgAdmin).filter(OrgAdmin.person_id == registrant.id).one_or_none() is not None


def test_the_real_organization_can_still_claim_a_held_registration(client, db_session):
    """The recourse, and the reason holding is enough rather than refusing.

    A stranger registering somebody else's organization does not lock them
    out of it: `pending` is not `claimed`, so the ordinary claim flow is open
    to anybody who holds an address at the domain, and taking it makes them a
    codeowner of the org that was sitting in their name - and #1641 finding
    3's third bullet is why the squatter's own seat has to be gone by the
    time this returns, not merely outnumbered: a permanent, unverified
    codeowner seat over somebody else's organization is exactly what
    `pending` existed to prevent.
    """
    squatter = str(uuid.uuid4())
    _register(
        client,
        squatter,
        email="squatter@gmail.com",
        admins=[{"email": "secretary@ramapotrails.org"}],
    )
    maria = make_profile(db_session)

    response = client.post(
        "/clubs/ramapo-trail-conference/claim",
        json={},
        headers=auth_headers(maria.id, email="maria@ramapotrails.org"),
    )

    assert response.status_code == 200
    db_session.expire_all()
    club = db_session.query(Club).one()
    assert club.state == OrgState.claimed
    seat = db_session.query(OrgAdmin).filter(OrgAdmin.person_id == maria.id).one()
    assert seat.is_codeowner is True
    assert db_session.query(OrgAdmin).filter(OrgAdmin.person_id == squatter).one_or_none() is None


def test_approving_an_invited_admins_seat_also_revokes_the_squatters(client, db_session):
    """The other door to the same release - #1641 finding 3's third bullet,
    reached through `approve_seat` rather than `claim_org`. The invited
    secretary saying yes is what the codebase already calls "the one thing
    that releases a held registration" (see the comment in approve_seat);
    the registrant's own codeowner seat, granted at registration with no
    domain check at all, has to go the same moment - not stay a permanent,
    unverified admin over an organization they never proved anything about.
    """
    squatter = str(uuid.uuid4())
    _register(
        client,
        squatter,
        email="squatter@gmail.com",
        admins=[{"email": "secretary@ramapotrails.org"}],
    )
    secretary = make_profile(db_session)
    headers = auth_headers(secretary.id, email="secretary@ramapotrails.org")
    client.get("/clubs/ramapo-trail-conference/access", headers=headers)
    seat = db_session.query(OrgAdmin).filter(OrgAdmin.person_id == secretary.id).one()

    response = client.post(f"/clubs/ramapo-trail-conference/admins/{seat.id}/approve", headers=headers)

    assert response.status_code == 200
    db_session.expire_all()
    club = db_session.query(Club).one()
    assert club.state == OrgState.claimed
    assert db_session.query(OrgAdmin).filter(OrgAdmin.person_id == squatter).one_or_none() is None
    remaining = db_session.query(OrgAdmin).filter(OrgAdmin.person_id == secretary.id).one()
    assert remaining.approved_at is not None


def test_a_second_address_named_at_registration_does_not_outlive_the_honest_claim(client, db_session):
    """The squatter's accomplice: a second address the registrant typed beside
    the real employee's. Revoking only the founder's seat left that
    invitation standing, so after the secretary's honest claim the
    accomplice could accept it and sit as an admin of an org that has proved
    ramapotrails.org - which is what a challenge's entries, names and home
    addresses are given to (features/CHALLENGES.md, "On the server")."""
    squatter = str(uuid.uuid4())
    _register(
        client,
        squatter,
        email="squatter@gmail.com",
        admins=[{"email": "secretary@ramapotrails.org"}, {"email": "accomplice@gmail.com"}],
    )
    secretary = make_profile(db_session)
    headers = auth_headers(secretary.id, email="secretary@ramapotrails.org")
    client.get("/clubs/ramapo-trail-conference/access", headers=headers)
    seat = db_session.query(OrgAdmin).filter(OrgAdmin.person_id == secretary.id).one()
    assert client.post(f"/clubs/ramapo-trail-conference/admins/{seat.id}/approve", headers=headers).status_code == 200

    accomplice = make_profile(db_session)
    accomplice_headers = auth_headers(accomplice.id, email="accomplice@gmail.com")
    client.get("/clubs/ramapo-trail-conference/access", headers=accomplice_headers)

    db_session.expire_all()
    assert db_session.query(OrgAdmin).filter(OrgAdmin.person_id == accomplice.id).one_or_none() is None
    assert db_session.query(OrgAdmin).filter(OrgAdmin.person_id == secretary.id).one().approved_at is not None


def test_a_registrant_who_really_does_hold_the_domain_keeps_their_own_seat(client, db_session):
    """The guard that stops the fix from punishing the ordinary case: an org
    whose own founder signs up, invites a colleague, and later proves the
    domain themselves - nothing here revokes the seat of the person who just
    did the proving."""
    founder = str(uuid.uuid4())
    _register(
        client,
        founder,
        email="chair@ramapotrails.org",
        admins=[{"email": "secretary@ramapotrails.org"}],
    )
    club = db_session.query(Club).one()
    assert club.state == OrgState.claimed  # the registrant's own address already proved it

    seat = db_session.query(OrgAdmin).filter(OrgAdmin.person_id == founder).one_or_none()
    assert seat is not None
    assert seat.is_codeowner is True


def test_a_claim_from_off_the_domain_leaves_a_claimed_organization_alone(client, db_session):
    """The freeze is for two people at one domain, not for whoever asks.

    `frozen` has no automatic exit, by design - a timer would resolve a
    contested claim in favour of whoever was patient. That makes the freeze
    an irreversible act, so nothing may reach it before the caller's address
    has been checked against the org's domain. One signed-in account walking
    the public list would otherwise take every organization on it offline.
    """
    make_org(db_session, state=OrgState.claimed)
    stranger = make_profile(db_session)

    response = client.post(
        "/clubs/ramapo-trail-conference/claim",
        json={},
        headers=auth_headers(stranger.id, email="somebody@gmail.com"),
    )

    assert response.status_code == 403
    assert db_session.query(Club).one().state == OrgState.claimed


def test_a_frozen_organization_has_no_automatic_way_out(client, db_session):
    make_org(db_session, state=OrgState.frozen)
    claimer = make_profile(db_session)

    response = client.post(
        "/clubs/ramapo-trail-conference/claim",
        json={},
        headers=auth_headers(claimer.id, email="maria@ramapotrails.org"),
    )

    assert response.status_code == 409
    assert db_session.query(Club).one().state == OrgState.frozen


def test_only_the_person_invited_can_answer_their_own_invitation(client, db_session):
    org = make_org(db_session, state=OrgState.claimed)
    invited = make_profile(db_session)
    seat = make_admin(db_session, org, invited, approved=False)

    response = client.post(
        f"/clubs/ramapo-trail-conference/admins/{seat.id}/approve",
        headers=auth_headers(str(uuid.uuid4())),
    )

    assert response.status_code == 403


def test_declining_pauses_and_is_never_a_rejection(client, db_session):
    org = make_org(db_session, state=OrgState.claimed)
    invited = make_profile(db_session)
    seat = make_admin(db_session, org, invited, approved=False)

    declined = client.post(
        f"/clubs/ramapo-trail-conference/admins/{seat.id}/decline",
        json={"reason": "I do not know what this is - ask Joseph"},
        headers=auth_headers(invited.id),
    )

    assert declined.status_code == 200
    db_session.refresh(seat)
    assert seat.declined_at is not None
    assert seat.approved_at is None


def test_approving_after_declining_clears_the_refusal(client, db_session):
    """The recoverable case must not look final: the common cause of a decline
    is somebody who did not know what OurHike was when they were asked."""
    org = make_org(db_session, state=OrgState.claimed)
    invited = make_profile(db_session)
    seat = make_admin(db_session, org, invited, approved=False)
    # The admin invitation the seat came from: accepting a seat needs one
    # behind it (#1635), and an invited person is who this test is about.
    db_session.add(
        RoleInvite(
            club_id=org.id,
            email="invited@ramapotrails.org",
            grants_admin_seat=True,
            claimed_by=invited.id,
            claimed_at=utc_now(),
        )
    )
    db_session.commit()
    client.post(
        f"/clubs/ramapo-trail-conference/admins/{seat.id}/decline",
        json={"reason": "not now"},
        headers=auth_headers(invited.id),
    )

    response = client.post(
        f"/clubs/ramapo-trail-conference/admins/{seat.id}/approve",
        headers=auth_headers(invited.id),
    )

    assert response.status_code == 200
    db_session.refresh(seat)
    assert seat.approved_at is not None
    assert seat.declined_at is None
    assert seat.decline_reason is None


def test_the_address_in_every_route_cannot_be_edited_away(client, db_session):
    """`slug` has no field on the update model, so sending one changes nothing
    rather than breaking every embed an organization has already pasted."""
    org = make_org(db_session, state=OrgState.claimed)
    admin = make_profile(db_session)
    make_admin(db_session, org, admin)

    response = client.patch(
        "/clubs/ramapo-trail-conference",
        json={"name": "Ramapo Trails", "slug": "something-else"},
        headers=auth_headers(admin.id),
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Ramapo Trails"
    assert response.json()["slug"] == "ramapo-trail-conference"


def test_a_volunteers_hours_survive_the_organization_deleting_itself(client, db_session):
    """They belong to the person, not the organization. An org winding up is
    not an event that erases somebody else's logbook."""
    org = make_org(db_session, state=OrgState.claimed)
    admin = make_profile(db_session)
    make_admin(db_session, org, admin)
    volunteer = make_profile(db_session)
    hours = VolunteerHoursRecord(
        user_id=volunteer.id,
        club_id=org.id,
        worked_on="2026-08-18",
        hours=5.5,
        activity=HoursActivity.maintenance,
    )
    db_session.add(hours)
    db_session.commit()

    response = client.delete("/clubs/ramapo-trail-conference", headers=auth_headers(admin.id))

    assert response.status_code == 204
    assert db_session.query(VolunteerHoursRecord).count() == 1


def test_an_organization_can_take_everything_it_has_here(client, db_session):
    org = make_org(db_session, state=OrgState.claimed)
    admin = make_profile(db_session)
    make_admin(db_session, org, admin)

    response = client.get("/clubs/ramapo-trail-conference/export", headers=auth_headers(admin.id))

    assert response.status_code == 200
    body = response.json()
    assert body["org"]["slug"] == "ramapo-trail-conference"
    assert set(body) >= {"org", "parks", "trails", "sections", "roles", "workdays", "admins"}


def test_the_export_is_not_a_public_read(client, db_session):
    make_org(db_session, state=OrgState.claimed)

    response = client.get("/clubs/ramapo-trail-conference/export", headers=auth_headers(str(uuid.uuid4())))

    assert response.status_code == 403


# NOMINATING AN ORG IS TESTED WHERE IT LIVES NOW,
# tests/test_routers_nominations.py. This asserted that `POST /clubs/nominations`
# created an unclaimed org a maintainer could read; it now also reads the
# club's own pages, lets the hiker review what was found, stores only what the
# hiker kept, and refuses outright for a club that has said never again -
# none of which this file is the home for.


def test_an_unclaimed_organization_still_appears_in_the_list(client, db_session):
    """It is exactly what the claim flow has to be able to find, and its trails
    are already on phones."""
    make_org(db_session)

    slugs = [org["slug"] for org in client.get("/clubs").json()]

    assert "ramapo-trail-conference" in slugs


# --------------------------------------------------------------------- #
# The links an organization gives us are rendered as hrefs on THEIR site,
# in the console, and on every one of their sections in the hiker's app.
# --------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "hostile",
    [
        "javascript:alert(document.cookie)",
        "JavaScript:alert(1)",
        "  javascript:alert(1)  ",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "jar:http://x!/",
        "//evil.example/looks-relative",
    ],
)
def test_a_donation_link_a_browser_would_execute_is_refused_at_registration(client, db_session, hostile):
    """The card that renders this is in a hiker's hand, on a trail.

    An allow-list, so a scheme nobody here has heard of is refused rather
    than waited for.
    """
    registrar = make_profile(db_session)

    response = client.post(
        "/clubs",
        json={
            "name": "Ramapo Trail Conference",
            "slug": "ramapo-trail-conference",
            "domain": "ramapotrails.org",
            "donation_url": hostile,
            "admins": [],
        },
        headers=auth_headers(registrar.id, email="chair@ramapotrails.org"),
    )

    assert response.status_code == 422


def test_the_same_link_is_refused_when_edited_in_afterwards(client, db_session):
    """The links usually arrive after the trails do, so the settings form is
    the one an organization actually uses. A gate only on registration would
    be a gate that only looked like one."""
    org = make_org(db_session, state=OrgState.claimed)
    person = make_profile(db_session)
    make_admin(db_session, org, person)

    response = client.patch(
        f"/clubs/{org.slug}",
        json={"membership_url": "javascript:alert(1)"},
        headers=auth_headers(person.id),
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "fine",
    ["https://ramapotrails.org/join", "http://ramapotrails.org/give", "  https://x.org/a  "],
)
def test_an_ordinary_membership_page_still_goes_through(client, db_session, fine):
    org = make_org(db_session, state=OrgState.claimed)
    person = make_profile(db_session)
    make_admin(db_session, org, person)

    response = client.patch(f"/clubs/{org.slug}", json={"membership_url": fine}, headers=auth_headers(person.id))

    assert response.status_code == 200
    assert response.json()["membership_url"] == fine.strip()


def test_an_organization_with_no_donation_page_has_no_donation_link(client, db_session):
    """Absent is a real answer. A blank field must not become a dead link."""
    org = make_org(db_session, state=OrgState.claimed)
    person = make_profile(db_session)
    make_admin(db_session, org, person)

    response = client.patch(f"/clubs/{org.slug}", json={"donation_url": "   "}, headers=auth_headers(person.id))

    assert response.status_code == 200
    assert response.json()["donation_url"] is None


def test_the_export_carries_the_roster_the_settings_screen_promises(client, db_session):
    """Everything else in the file is already published.

    An export without the roster would be a file an organization could have
    rebuilt from the map, sitting behind an admin check with nothing left to
    protect - and the settings screen shows a Roster tile beside the button.
    """
    org = make_org(db_session, state=OrgState.claimed)
    person = make_profile(db_session)
    make_admin(db_session, org, person)

    body = client.get(f"/clubs/{org.slug}/export", headers=auth_headers(person.id)).json()

    assert "roster" in body
    assert isinstance(body["roster"], list)


def test_a_supervisor_can_read_the_roster_screen_and_cannot_download_it(client, db_session):
    """`can_read_roster` is enough for the screen and deliberately not enough
    for the file. A screen is one org's supervisor looking something up; a
    file is a copy of everybody's name and address leaving the building."""
    org = make_org(db_session, state=OrgState.claimed)
    supervisor = make_profile(db_session)

    response = client.get(f"/clubs/{org.slug}/export", headers=auth_headers(supervisor.id))

    assert response.status_code == 403


def test_the_export_does_not_carry_a_volunteers_own_hours(client, db_session):
    """Hours belong to the person, travel with them when the organization is
    deleted, and are theirs to export from their own account."""
    org = make_org(db_session, state=OrgState.claimed)
    person = make_profile(db_session)
    make_admin(db_session, org, person)

    body = client.get(f"/clubs/{org.slug}/export", headers=auth_headers(person.id)).json()

    assert "hours" not in body
    assert "reports" not in body


def test_a_challenge_publishers_org_id_is_not_a_slug_a_stranger_may_register(client, db_session):
    """`atc` is the directory the ATC's reviewed list lives in; registering it
    with another domain would hold the ATC's challenge ids
    (app/core/trail_challenge.py's PUBLISHER_DOMAINS)."""
    response = _register(client, str(uuid.uuid4()), email="maria@evil.example", slug="atc", domain="evil.example")

    assert response.status_code == 409
    assert db_session.query(Club).filter(Club.slug == "atc").one_or_none() is None


def test_listing_orgs_reads_every_orgs_seats_in_one_query(client, db_session):
    """#1758: `GET /clubs` used to run one `club_admins` SELECT per org.

    Counted on the three orgs this test builds, so it says the number of seat
    queries does not grow with the number of orgs - not what production's
    club count does to latency, which nobody has measured.
    """
    from sqlalchemy import event

    for n in range(3):
        club = make_org(db_session, slug=f"club-{n}", state=OrgState.claimed)
        make_admin(db_session, club, make_profile(db_session))
    db_session.commit()

    seat_selects = []

    def count(conn, cursor, statement, *args):
        if statement.lstrip().upper().startswith("SELECT") and "FROM club_admins" in statement:
            seat_selects.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        listed = client.get("/clubs").json()
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert [len(org["admins"]) for org in listed] == [1, 1, 1]
    assert len(seat_selects) == 1


# --- whose seat it is, and why they declined (#1914) ---------------------------


def _a_seat_declined_with_a_reason(client, *, founder_email="chair@ramapotrails.org") -> tuple[str, str, dict]:
    """The review's reproduction for #1914 (GET /clubs publishes every admin's
    account id and decline reason to anyone, and an account id is all it takes
    to write into that person's private thanks inbox): a founder, and a
    colleague who signs in, finds the seat waiting for them and declines it
    with a reason meant for their own organization.

    A `founder_email` off the domain makes the registration a held one
    (`pending`), because the colleague's is then the only address at it.
    Returns both account ids and the decline's own response body."""
    founder, colleague = str(uuid.uuid4()), str(uuid.uuid4())
    registered = _register(
        client,
        founder,
        email=founder_email,
        admins=[{"email": "sec@ramapotrails.org", "title": "Secretary"}],
    )
    assert registered.status_code == 201, registered.text
    colleague_headers = auth_headers(colleague, email="sec@ramapotrails.org")
    assert client.get("/clubs/ramapo-trail-conference/access", headers=colleague_headers).status_code == 200
    # The colleague finds their own seat by their own id, which they are shown.
    seats = client.get("/clubs/ramapo-trail-conference", headers=colleague_headers).json()["admins"]
    mine = next(seat for seat in seats if seat["person_id"] == colleague)
    declined = client.post(
        f"/clubs/ramapo-trail-conference/admins/{mine['id']}/decline",
        json={"reason": "Personal: I am stepping back for a while"},
        headers=colleague_headers,
    )
    assert declined.status_code == 200, declined.text
    return founder, colleague, declined.json()


@pytest.mark.parametrize("path", ["/clubs/ramapo-trail-conference", "/clubs"])
def test_nobody_outside_the_organization_reads_a_seats_holder_or_decline_reason(client, path):
    _a_seat_declined_with_a_reason(client)

    for headers in ({}, auth_headers(str(uuid.uuid4()))):  # anonymous, then a stranger signed in
        body = client.get(path, headers=headers).json()
        seats = body["admins"] if path != "/clubs" else body[0]["admins"]
        assert len(seats) == 2, "the seats are still listed, with their titles"
        assert {seat["person_id"] for seat in seats} == {None}
        assert {seat["decline_reason"] for seat in seats} == {None}


@pytest.mark.parametrize("path", ["/clubs/ramapo-trail-conference", "/clubs"])
def test_nobody_outside_the_organization_reads_when_a_seat_was_offered_or_answered(client, path):
    """#1914 asked for the seats' dates to reach the console only, and nothing
    outside the console reads them - the site's embed reads an org's name and
    giving links. With the dates public, anybody could read that the seat
    titled Secretary had declined, and when."""
    _a_seat_declined_with_a_reason(client)

    for headers in ({}, auth_headers(str(uuid.uuid4()))):  # anonymous, then a stranger signed in
        body = client.get(path, headers=headers).json()
        seats = body["admins"] if path != "/clubs" else body[0]["admins"]
        assert len(seats) == 2, "the seats are still listed, with their titles"
        for field in ("invited_at", "approved_at", "declined_at"):
            assert {seat[field] for seat in seats} == {None}, field


def test_an_approved_admin_and_a_moderator_read_every_seat(client, db_session):
    founder, colleague, _ = _a_seat_declined_with_a_reason(client)
    moderator = make_profile(db_session, Role.maintainer).id

    for viewer in (founder, moderator):
        seats = client.get("/clubs/ramapo-trail-conference", headers=auth_headers(viewer)).json()["admins"]
        assert {seat["person_id"] for seat in seats} == {founder, colleague}
        assert "stepping back" in next(seat["decline_reason"] for seat in seats if seat["person_id"] == colleague)


def test_a_seat_holder_who_is_not_an_approved_admin_reads_only_their_own_seat(client):
    founder, colleague, _ = _a_seat_declined_with_a_reason(client)

    seats = client.get("/clubs/ramapo-trail-conference", headers=auth_headers(colleague)).json()["admins"]

    assert {seat["person_id"] for seat in seats} == {colleague, None}
    assert founder not in {seat["person_id"] for seat in seats}


def test_every_seat_holder_reads_where_every_seat_stands(client):
    """The dates go wider than the holders, on purpose: the approval screen
    shows an invited admin where the other seats stand, and the setup hub and
    sign-off screen count approvals from `approved_at`, for viewers who are
    not approved admins yet. The colleague who declined still reads that the
    founder approved."""
    _, colleague, _ = _a_seat_declined_with_a_reason(client)

    seats = client.get("/clubs/ramapo-trail-conference", headers=auth_headers(colleague)).json()["admins"]

    assert all(seat["invited_at"] is not None for seat in seats)
    assert sum(seat["approved_at"] is not None for seat in seats) == 1, "the founder's"
    assert sum(seat["declined_at"] is not None for seat in seats) == 1, "the colleague's own"


def test_a_held_registrations_registrant_reads_only_their_own_seat(client):
    """The review of #1926's scenario. A stranger registers ramapotrails.org
    from an address elsewhere, naming the secretary's; the org is held at
    `pending`. The secretary signs in and declines with a personal reason.
    Registering approved the stranger's own seat, so "an approved admin reads
    every seat" handed them the secretary's account id and that reason - and
    with it, which account the address they typed belongs to."""
    stranger, secretary, _ = _a_seat_declined_with_a_reason(client, founder_email="stranger@gmail.com")
    # A held registration is not anybody's to read by slug (the test below);
    # the registrant's own read is this test's subject.
    assert client.get("/clubs/ramapo-trail-conference").status_code == 404

    read = client.get("/clubs/ramapo-trail-conference", headers=auth_headers(stranger))

    assert read.status_code == 200, read.text
    assert read.json()["state"] == "pending"
    seats = read.json()["admins"]
    assert {seat["person_id"] for seat in seats} == {stranger, None}
    assert secretary not in {seat["person_id"] for seat in seats}
    assert {seat["decline_reason"] for seat in seats} == {None}


def test_nobody_outside_a_held_registration_can_read_it_by_slug(client, db_session):
    """The 2026-11-04 security review: `club_by_slug` refused only `deleted`,
    so `GET /clubs/{slug}` served a `pending` org's name, domain, website and
    typed links to anybody with the slug, while `GET /clubs` hid the same
    row because listing it "puts our word behind a row a stranger typed".

    Anonymous and a signed-in account with no seat get the 404 a slug nobody
    registered gets, word for word. The registrant reads it with their own
    seat only (the test above); a moderator reads it whole."""
    registrant, secretary, _ = _a_seat_declined_with_a_reason(client, founder_email="stranger@gmail.com")
    nobody_registered = client.get("/clubs/no-such-organization").json()

    for headers in ({}, auth_headers(str(uuid.uuid4()), email="hiker@example.org")):
        response = client.get("/clubs/ramapo-trail-conference", headers=headers)
        assert response.status_code == 404, response.text
        assert response.json() == nobody_registered
        assert "ramapotrails.org" not in response.text

    own = client.get("/clubs/ramapo-trail-conference", headers=auth_headers(registrant))
    assert own.status_code == 200, own.text
    assert {seat["person_id"] for seat in own.json()["admins"]} == {registrant, None}

    moderator = make_profile(db_session, Role.maintainer)
    whole = client.get("/clubs/ramapo-trail-conference", headers=auth_headers(moderator.id))
    assert whole.status_code == 200, whole.text
    assert whole.json()["domain"] == "ramapotrails.org"
    assert {seat["person_id"] for seat in whole.json()["admins"]} == {registrant, secretary}


def test_nobody_outside_a_held_registration_can_read_its_registry(client, db_session):
    """`GET /clubs/{slug}/registry` asked `club_by_slug` too, so a held
    registration's parks, trails and sections - typed by a registrant
    nobody at the domain has confirmed - were public by slug."""
    registrant, _, _ = _a_seat_declined_with_a_reason(client, founder_email="stranger@gmail.com")
    make_section(db_session, db_session.query(Club).one(), name="Typed By A Stranger")
    path = "/clubs/ramapo-trail-conference/registry"

    for headers in ({}, auth_headers(str(uuid.uuid4()), email="hiker@example.org")):
        response = client.get(path, headers=headers)
        assert response.status_code == 404, response.text
        assert "Typed By A Stranger" not in response.text

    for viewer in (registrant, make_profile(db_session, Role.maintainer).id):
        read = client.get(path, headers=auth_headers(viewer))
        assert read.status_code == 200, read.text
        assert read.json()[0]["trails"][0]["sections"][0]["name"] == "Typed By A Stranger"


def test_a_held_registration_has_no_public_scoreboard(client, db_session):
    """`GET /clubs/{slug}/scoreboard` is the badge an organization puts on its
    own donate page, and it served a held registration's totals by slug
    while `GET /workdays` already hid that org's workdays from the same
    embed."""
    registrant, _, _ = _a_seat_declined_with_a_reason(client, founder_email="stranger@gmail.com")
    make_section(db_session, db_session.query(Club).one(), miles=13.8)
    path = "/clubs/ramapo-trail-conference/scoreboard"

    for headers in ({}, auth_headers(str(uuid.uuid4()), email="hiker@example.org")):
        assert client.get(path, headers=headers).status_code == 404

    for viewer in (registrant, make_profile(db_session, Role.maintainer).id):
        read = client.get(path, headers=auth_headers(viewer))
        assert read.status_code == 200, read.text
        assert read.json()["miles_maintained"] == 13.8


def test_an_invited_admin_reads_a_held_registration_before_their_seat_is_written(client, db_session):
    """The console fetches `GET /clubs/{slug}` and `GET /clubs/{slug}/access`
    together, and `/access` is what turns a waiting admin invitation into a
    seat for somebody who already had an account. So the read can arrive
    first, and refusing it failed the whole console for the person whose
    approval releases the registration. Their waiting invitation reads as
    the seat it is about to become; an address nobody invited does not."""
    _register(client, str(uuid.uuid4()), email="chair@gmail.com", admins=[{"email": "sec@ramapotrails.org"}])
    secretary = make_profile(db_session)  # an account from before the invitation

    early = client.get("/clubs/ramapo-trail-conference", headers=auth_headers(secretary.id, email="sec@ramapotrails.org"))

    assert early.status_code == 200, early.text
    assert db_session.query(OrgAdmin).filter(OrgAdmin.person_id == secretary.id).count() == 0, "no seat written yet"
    uninvited = auth_headers(make_profile(db_session).id, email="treasurer@ramapotrails.org")
    assert client.get("/clubs/ramapo-trail-conference", headers=uninvited).status_code == 404


@pytest.mark.parametrize(
    "invitation",
    [{"grants_admin_seat": False}, {"claimed_at": utc_now()}],
    ids=["offers-no-seat", "claimed-and-no-seat-written"],
)
def test_an_invitation_that_will_write_no_seat_does_not_read_a_held_registration(client, db_session, invitation):
    """An invitation reads a held registration only as the seat `_seat_from`
    is about to write. One with `grants_admin_seat` false writes no seat
    (`_seat_from` returns early on it), and a claimed one has already written
    whatever it was going to, so neither reads - a 404, where with
    `_reads_a_held_registration`'s two filters on them deleted each read the
    org whole."""
    _register(client, str(uuid.uuid4()), email="chair@gmail.com", admins=[{"email": "sec@ramapotrails.org"}])
    db_session.query(RoleInvite).update(invitation)
    db_session.commit()
    secretary = make_profile(db_session)  # an account from before the invitation

    read = client.get("/clubs/ramapo-trail-conference", headers=auth_headers(secretary.id, email="sec@ramapotrails.org"))

    assert read.status_code == 404, read.text
    assert db_session.query(OrgAdmin).filter(OrgAdmin.person_id == secretary.id).count() == 0


def test_a_volunteer_at_a_held_registration_reads_it_as_their_console_does(client, db_session):
    """`org_access` lets in anybody `resolve_access` gives a seat, and a live
    assignment is one (`is_volunteer`), so a volunteer can step back from it.
    The console fetches `GET /clubs/{slug}` beside `/access`, so the slug read
    has to agree, or the console fails for them while `/access` says yes."""
    _register(client, str(uuid.uuid4()), email="chair@gmail.com", admins=[{"email": "sec@ramapotrails.org"}])
    club = db_session.query(Club).filter(Club.slug == "ramapo-trail-conference").one()
    volunteer = make_profile(db_session)
    make_assignment(db_session, club, volunteer)
    headers = auth_headers(volunteer.id, email="hiker@example.org")

    assert client.get("/clubs/ramapo-trail-conference/access", headers=headers).status_code == 200
    read = client.get("/clubs/ramapo-trail-conference", headers=headers)
    assert read.status_code == 200, read.text


def test_a_held_registrations_access_answers_a_stranger_as_an_unknown_slug(client, db_session):
    """The 2026-11-04 security review: `GET /clubs/{slug}/access` resolved a
    held registration with `club_by_slug` and answered any signed-in account
    200 with every flag false, where a slug nobody registered is a 404 - so
    it told a stranger the slug was held. `org_access` now answers a caller
    with no seat that 404, word for word, and so does every route behind it
    (`/roster` here). It decides after `apply_pending_invites`, so the
    invited secretary's first `/access` - which
    `_a_seat_declined_with_a_reason` makes before their seat exists - still
    answers 200. A seat in any state, a live assignment and a moderator still
    read it."""
    registrant, secretary, _ = _a_seat_declined_with_a_reason(client, founder_email="stranger@gmail.com")
    stranger = auth_headers(str(uuid.uuid4()), email="hiker@example.org")

    for path in ("access", "roster"):
        nobody_registered = client.get(f"/clubs/no-such-organization/{path}", headers=stranger)
        response = client.get(f"/clubs/ramapo-trail-conference/{path}", headers=stranger)
        assert nobody_registered.status_code == 404
        assert response.status_code == 404, response.text
        assert response.json() == nobody_registered.json()

    volunteer = make_profile(db_session)
    make_assignment(db_session, db_session.query(Club).one(), volunteer)
    for viewer in (registrant, secretary, volunteer.id, make_profile(db_session, Role.maintainer).id):
        read = client.get("/clubs/ramapo-trail-conference/access", headers=auth_headers(viewer))
        assert read.status_code == 200, read.text


def test_a_claim_on_a_held_registration_answers_a_stranger_as_an_unknown_slug(client, db_session):
    """The 2026-11-04 security review: `claim_org` found a held registration
    with `club_by_slug` and answered an account with no address at its domain
    403 "Claiming this organization needs an email at ramapotrails.org." - the
    domain `GET /clubs/{slug}` hides - and a held row whose stored domain
    proves nothing a 409 naming that domain, to anybody. Each is now the 404 a
    slug nobody registered gets, word for word, and nothing is written;
    somebody at the domain still claims it."""
    _, secretary, _ = _a_seat_declined_with_a_reason(client, founder_email="stranger@gmail.com")
    make_org(db_session, slug="held-on-webmail", domain="gmail.com", state=OrgState.pending)
    stranger = auth_headers(str(uuid.uuid4()), email="hiker@example.org")
    nobody_registered = client.post("/clubs/no-such-organization/claim", json={}, headers=stranger)
    assert nobody_registered.status_code == 404

    for slug, headers in [
        ("ramapo-trail-conference", stranger),
        ("held-on-webmail", stranger),
        ("held-on-webmail", auth_headers(str(uuid.uuid4()), email="mallory@gmail.com")),
    ]:
        response = client.post(f"/clubs/{slug}/claim", json={}, headers=headers)
        assert response.status_code == 404, response.text
        assert response.json() == nobody_registered.json()

    db_session.expire_all()
    assert {club.state for club in db_session.query(Club)} == {OrgState.pending}
    claimed = client.post(
        "/clubs/ramapo-trail-conference/claim", json={}, headers=auth_headers(secretary, email="sec@ramapotrails.org")
    )
    assert claimed.status_code == 200, claimed.text


@pytest.mark.parametrize("answer", ["approve", "decline"])
def test_answering_a_seat_that_is_not_there_at_a_held_registration_answers_as_an_unknown_slug(client, answer):
    """The 2026-11-04 security review: `approve_seat` and `decline_seat` look
    the org up with `club_by_slug`, so a seat id that matched nothing
    answered "No such admin seat" at a held registration and "No such
    organization" at a slug nobody registered. At a held registration the
    miss is now the second, word for word."""
    _a_seat_declined_with_a_reason(client, founder_email="stranger@gmail.com")
    stranger = auth_headers(str(uuid.uuid4()), email="hiker@example.org")
    nobody_registered = client.post(f"/clubs/no-such-organization/admins/{uuid.uuid4()}/{answer}", json={}, headers=stranger)
    assert nobody_registered.status_code == 404

    response = client.post(f"/clubs/ramapo-trail-conference/admins/{uuid.uuid4()}/{answer}", json={}, headers=stranger)

    assert response.status_code == 404, response.text
    assert response.json() == nobody_registered.json()


def test_a_held_registrations_registrant_cannot_read_the_other_holders_from_the_org_export(client):
    """The same stranger passes `require_org_admin`, because registering
    approved their seat, so `GET /clubs/{slug}/export` answers them - and its
    `admins` section listed every seat's account id, the secretary's
    included, after GET /clubs/{slug} had stopped."""
    stranger, secretary, _ = _a_seat_declined_with_a_reason(client, founder_email="stranger@gmail.com")

    exported = client.get("/clubs/ramapo-trail-conference/export", headers=auth_headers(stranger))

    assert exported.status_code == 200, exported.text
    holders = {seat["person_id"] for seat in exported.json()["admins"]}
    assert holders == {stranger, None}
    assert secretary not in holders


def test_declining_answers_the_decliner_with_only_their_own_seat(client):
    """`decline_seat` is the one write here whose caller is never an approved
    admin, so its answer goes through the same rule as a read. The review of
    #1926 made it answer with every seat and the suite stayed green."""
    founder, colleague, answered = _a_seat_declined_with_a_reason(client)

    seats = answered["admins"]

    assert {seat["person_id"] for seat in seats} == {colleague, None}
    assert founder not in {seat["person_id"] for seat in seats}
    assert "stepping back" in next(seat["decline_reason"] for seat in seats if seat["person_id"] == colleague)


def test_listing_orgs_withholds_exactly_what_reading_each_org_withholds(client, db_session):
    """Where the one-query listing (#1758) meets #1914's rule on who reads a
    seat's holder, decline reason and dates: every org in `GET /clubs` reads
    exactly as `GET /clubs/{slug}` reads it, to the same viewer. A listing
    that dropped the viewer, or skipped the rule, would differ for one of
    these five."""
    founder, colleague, _ = _a_seat_declined_with_a_reason(client)
    another = make_org(db_session, slug="another-org", state=OrgState.claimed)
    make_admin(db_session, another, make_profile(db_session))
    db_session.commit()
    moderator = make_profile(db_session, Role.maintainer).id

    for viewer in (None, str(uuid.uuid4()), founder, colleague, moderator):
        headers = auth_headers(viewer) if viewer else {}
        listed = client.get("/clubs", headers=headers).json()
        assert len(listed) == 2
        for org in listed:
            assert org == client.get(f"/clubs/{org['slug']}", headers=headers).json(), (viewer, org["slug"])
