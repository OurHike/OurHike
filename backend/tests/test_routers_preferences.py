"""Tests for GET/PUT /preferences/me, via the real FastAPI TestClient.

See ../../../features/IDENTITY_AND_PRIVACY.md for the canonical
UserPreferences model this syncs. `show_closures` is deliberately never part
of it (Map Options: closures are always shown, never hideable) - several
tests below exist specifically to pin that down at the API boundary.
"""

import uuid

from sqlalchemy import select

from app.models.preferences import UserPreferences
from tests.tokens import auth_headers


def _valid_preferences(**overrides) -> dict:
    body = {
        "trail_name": "Switchback",
        "theme": "dark",
        "unit_system": "imperial",
        "background_source": "usgs_topo_offline",
        "max_background_zoom": 12,
        "hiking_detail_level": "fine",
        "map_style": "field",
        "red_light_enabled": False,
        "show_roads": False,
        "drought_layer_shown": False,
        "blaze_colors_shown": False,
        "waypoint_types_shown": ["water", "shelter"],
        "layer_detail_level": "standard",
        "auto_rotate_enabled": False,
        "anonymity_window_days": 14,
        "onboarding_completed": True,
        "download_choice_made": True,
        "location_permission_requested": True,
    }
    body.update(overrides)
    return body


def test_get_preferences_me_requires_authentication(client):
    response = client.get("/preferences/me")

    assert response.status_code == 401


def test_put_preferences_creates_a_row_on_first_call(client):
    user_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"

    put_response = client.put("/preferences/me", json=_valid_preferences(), headers=auth_headers(user_id))
    assert put_response.status_code == 200
    body = put_response.json()
    assert body["trail_name"] == "Switchback"
    assert body["theme"] == "dark"
    assert body["max_background_zoom"] == 12
    assert "updated_at" in body

    get_response = client.get("/preferences/me", headers=auth_headers(user_id))
    assert get_response.status_code == 200
    assert get_response.json()["trail_name"] == "Switchback"


def test_put_preferences_upserts_on_a_second_call(client, db_session):
    user_id = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"

    first = client.put("/preferences/me", json=_valid_preferences(theme="light"), headers=auth_headers(user_id))
    assert first.status_code == 200

    second = client.put("/preferences/me", json=_valid_preferences(theme="dark"), headers=auth_headers(user_id))
    assert second.status_code == 200
    assert second.json()["theme"] == "dark"

    get_response = client.get("/preferences/me", headers=auth_headers(user_id))
    assert get_response.status_code == 200
    assert get_response.json()["theme"] == "dark"

    # Upsert, not a duplicate row - exactly one row exists for this profile.
    rows = db_session.execute(select(UserPreferences).where(UserPreferences.profile_id == user_id)).scalars().all()
    assert len(rows) == 1


def test_put_preferences_rejects_an_invalid_theme_value(client):
    user_id = "cccccccc-cccc-cccc-cccc-cccccccccccc"

    response = client.put(
        "/preferences/me",
        json=_valid_preferences(theme="solarized"),
        headers=auth_headers(user_id),
    )

    assert response.status_code == 422


def test_put_preferences_rejects_an_out_of_range_max_background_zoom(client):
    user_id = "dddddddd-dddd-dddd-dddd-dddddddddddd"

    response = client.put(
        "/preferences/me",
        json=_valid_preferences(max_background_zoom=14),
        headers=auth_headers(user_id),
    )

    assert response.status_code == 422


def _harriman() -> dict:
    return {
        "id": "oprhp_park_polygons:1",
        "name": "Harriman State Park",
        "kind": "park",
        "lon": -74.1,
        "lat": 41.25,
        "state": "NY",
        "bbox": [-74.2, 41.2, -74.0, 41.3],
    }


def test_the_default_place_round_trips_so_a_second_device_opens_on_it(client):
    """Where the hiker hikes syncs with the rest of the blob (#1374, the
    maintainer's decision of 2026-09-10): a place named by the hiker, never
    a GPS fix, snapshotted in full. The optional fields the client did not
    send come back as null, which its normaliser reads as absent."""
    user_id = str(uuid.uuid4())

    put = client.put(
        "/preferences/me",
        json=_valid_preferences(default_place=_harriman()),
        headers=auth_headers(user_id),
    )
    assert put.status_code == 200
    got = client.get("/preferences/me", headers=auth_headers(user_id))
    assert got.status_code == 200
    place = got.json()["default_place"]
    assert place["name"] == "Harriman State Park"
    assert place["kind"] == "park"
    assert place["bbox"] == [-74.2, 41.2, -74.0, 41.3]
    assert place["within"] is None


def test_a_row_without_a_default_place_reads_back_as_none(client):
    user_id = str(uuid.uuid4())

    client.put("/preferences/me", json=_valid_preferences(), headers=auth_headers(user_id))
    got = client.get("/preferences/me", headers=auth_headers(user_id))

    assert got.json()["default_place"] is None


def test_a_default_place_off_the_globe_or_of_an_unknown_kind_is_refused(client):
    user_id = str(uuid.uuid4())

    off = client.put(
        "/preferences/me",
        json=_valid_preferences(default_place={**_harriman(), "lat": 95}),
        headers=auth_headers(user_id),
    )
    assert off.status_code == 422

    unknown = client.put(
        "/preferences/me",
        json=_valid_preferences(default_place={**_harriman(), "kind": "summit"}),
        headers=auth_headers(user_id),
    )
    assert unknown.status_code == 422

    extra = client.put(
        "/preferences/me",
        json=_valid_preferences(default_place={**_harriman(), "fix_at": "2026-09-10"}),
        headers=auth_headers(user_id),
    )
    assert extra.status_code == 422


def test_put_preferences_does_not_accept_a_show_closures_field(client):
    user_id = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"

    response = client.put(
        "/preferences/me",
        json=_valid_preferences(show_closures=False),
        headers=auth_headers(user_id),
    )

    # extra="forbid" means an unknown field is a real validation error (422),
    # not the field being silently dropped and the request otherwise
    # succeeding (which would be a 200) - assert the real behavior, not just
    # "not silently accepted."
    assert response.status_code == 422
    body = response.json()
    assert any("show_closures" in str(error.get("loc")) for error in body["detail"])


def test_get_repairs_a_stored_background_the_enum_no_longer_carries(client, db_session):
    """`usgs_topo_live` was a valid value when rows were written; the enum
    dropped it. The client's own repair runs on PUT - a GET that arrives
    first used to read the row straight into PreferencesOut and 500, at the
    exact client that could not do anything about it. The read side now
    makes the same move the phone makes: unknown becomes the default."""
    from datetime import UTC, datetime

    from app.models.profile import Profile, Role

    user_id = "cccccccc-cccc-cccc-cccc-cccccccccccc"
    legacy = _valid_preferences(background_source="usgs_topo_live")
    db_session.add(Profile(id=user_id, role=Role.hiker))
    db_session.commit()
    db_session.add(UserPreferences(profile_id=user_id, data=legacy, updated_at=datetime.now(UTC)))
    db_session.commit()

    response = client.get("/preferences/me", headers=auth_headers(user_id))

    assert response.status_code == 200
    assert response.json()["background_source"] == "hiking_topo_live"


def test_get_leaves_a_current_background_alone(client):
    user_id = "dddddddd-dddd-dddd-dddd-dddddddddddd"
    client.put(
        "/preferences/me",
        json=_valid_preferences(background_source="usgs_topo_offline"),
        headers=auth_headers(user_id),
    )

    response = client.get("/preferences/me", headers=auth_headers(user_id))

    assert response.status_code == 200
    assert response.json()["background_source"] == "usgs_topo_offline"


def test_put_preferences_rejects_an_unknown_hiking_detail_level(client):
    user_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"

    response = client.put(
        "/preferences/me",
        json=_valid_preferences(hiking_detail_level="ultra"),
        headers=auth_headers(user_id),
    )

    assert response.status_code == 422


def test_get_defaults_hiking_detail_for_a_blob_written_before_it_existed(client, db_session):
    """Rows synced before #276 have no hiking_detail_level key at all, and a
    stored blob is not a client that can be asked to re-sync first. The read
    side answers with Standard - the documented recommendation, and the level
    a hiker who never made the choice should get."""
    from datetime import UTC, datetime

    from app.models.profile import Profile, Role

    user_id = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"
    legacy = _valid_preferences()
    del legacy["hiking_detail_level"]
    db_session.add(Profile(id=user_id, role=Role.hiker))
    db_session.commit()
    db_session.add(UserPreferences(profile_id=user_id, data=legacy, updated_at=datetime.now(UTC)))
    db_session.commit()

    response = client.get("/preferences/me", headers=auth_headers(user_id))

    assert response.status_code == 200
    assert response.json()["hiking_detail_level"] == "standard"


def test_put_preferences_round_trips_the_hiking_detail_level(client):
    user_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"

    put_response = client.put("/preferences/me", json=_valid_preferences(), headers=auth_headers(user_id))
    assert put_response.status_code == 200
    assert put_response.json()["hiking_detail_level"] == "fine"

    get_response = client.get("/preferences/me", headers=auth_headers(user_id))
    assert get_response.json()["hiking_detail_level"] == "fine"


def test_put_preferences_rejects_an_unknown_map_style(client):
    """All five specced styles are shipped and accepted; a style outside the
    set - a typo, or a future style syncing from a newer client - must 422
    rather than store as a preference that comes back unrenderable."""
    user_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"

    response = client.put(
        "/preferences/me",
        json=_valid_preferences(map_style="sepia"),
        headers=auth_headers(user_id),
    )

    assert response.status_code == 422


def test_put_preferences_round_trips_every_shipped_map_style(client):
    user_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"

    for style in ["quiet_pine", "field", "night_hike", "parchment", "ridgeline"]:
        response = client.put(
            "/preferences/me",
            json=_valid_preferences(map_style=style),
            headers=auth_headers(user_id),
        )
        assert response.status_code == 200
        assert response.json()["map_style"] == style


def test_get_defaults_map_style_for_a_blob_written_before_it_existed(client, db_session):
    """Rows synced before the map-style keys have neither, and the read side
    answers Field with red light off - the reviewed default, and never the
    red sheet."""
    from datetime import UTC, datetime

    from app.models.profile import Profile, Role

    user_id = "99999999-9999-9999-9999-999999999999"
    legacy = _valid_preferences()
    del legacy["map_style"]
    del legacy["red_light_enabled"]
    db_session.add(Profile(id=user_id, role=Role.hiker))
    db_session.commit()
    db_session.add(UserPreferences(profile_id=user_id, data=legacy, updated_at=datetime.now(UTC)))
    db_session.commit()

    response = client.get("/preferences/me", headers=auth_headers(user_id))

    assert response.status_code == 200
    assert response.json()["map_style"] == "field"
    assert response.json()["red_light_enabled"] is False


def test_put_preferences_round_trips_night_hike_with_red_light(client):
    user_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"

    put_response = client.put(
        "/preferences/me",
        json=_valid_preferences(map_style="night_hike", red_light_enabled=True),
        headers=auth_headers(user_id),
    )
    assert put_response.status_code == 200
    assert put_response.json()["map_style"] == "night_hike"
    assert put_response.json()["red_light_enabled"] is True

    get_response = client.get("/preferences/me", headers=auth_headers(user_id))
    assert get_response.json()["map_style"] == "night_hike"
    assert get_response.json()["red_light_enabled"] is True


def test_get_defaults_blaze_colors_for_a_blob_written_before_it_existed(client, db_session):
    """Rows synced before the legend's Blaze colors switch existed
    (OurHike/OurHike#1575) carry no `blaze_colors_shown`, and the read side
    answers False - one red line for every trail, the client's own default -
    rather than a ValidationError."""
    from datetime import UTC, datetime

    from app.models.profile import Profile, Role

    user_id = "15751575-1575-4575-8575-157515751575"
    legacy = _valid_preferences()
    del legacy["blaze_colors_shown"]
    db_session.add(Profile(id=user_id, role=Role.hiker))
    db_session.commit()
    db_session.add(UserPreferences(profile_id=user_id, data=legacy, updated_at=datetime.now(UTC)))
    db_session.commit()

    response = client.get("/preferences/me", headers=auth_headers(user_id))

    assert response.status_code == 200
    assert response.json()["blaze_colors_shown"] is False


def test_put_preferences_round_trips_blaze_colors_shown(client):
    """A hiker who switched the hues on syncs that, and reads it back on the
    next device (OurHike/OurHike#1575)."""
    user_id = "15751575-1575-4575-8575-157515751576"

    put_response = client.put(
        "/preferences/me",
        json=_valid_preferences(blaze_colors_shown=True),
        headers=auth_headers(user_id),
    )
    assert put_response.status_code == 200
    assert put_response.json()["blaze_colors_shown"] is True

    get_response = client.get("/preferences/me", headers=auth_headers(user_id))
    assert get_response.json()["blaze_colors_shown"] is True


def test_a_build_that_predates_a_field_does_not_reset_it_on_another_device(client):
    """#1641 finding 7: `real_name` (#1563) and `blaze_colors_shown` (#1575)
    did not exist in every released client's own local model. A v1.3.1
    build's PUT body has no such keys at all - not a hiker clearing them,
    just a schema its own app has never heard of - and a full-replace PUT
    used to write today's defaults over whatever a newer phone had synced,
    silently. `_valid_preferences()` itself never includes `real_name`,
    which is already every other test in this file exercising the same
    shape; this test is the one that checks the value survives.
    """
    user_id = str(uuid.uuid4())
    current_build = _valid_preferences(real_name="Priya Raghavan", blaze_colors_shown=True)
    client.put("/preferences/me", json=current_build, headers=auth_headers(user_id))

    old_build_payload = _valid_preferences()
    assert "real_name" not in old_build_payload
    del old_build_payload["blaze_colors_shown"]
    response = client.put("/preferences/me", json=old_build_payload, headers=auth_headers(user_id))
    assert response.status_code == 200

    got = client.get("/preferences/me", headers=auth_headers(user_id)).json()
    assert got["real_name"] == "Priya Raghavan"
    assert got["blaze_colors_shown"] is True


def test_a_field_a_client_does_know_about_still_overwrites_when_reset(client):
    """The other half: a client that DOES declare the field is allowed to
    turn it back off, and that choice is not mistaken for the case above -
    the field is present in the body, just set to its own default value."""
    user_id = str(uuid.uuid4())
    client.put("/preferences/me", json=_valid_preferences(blaze_colors_shown=True), headers=auth_headers(user_id))

    response = client.put(
        "/preferences/me",
        json=_valid_preferences(blaze_colors_shown=False),
        headers=auth_headers(user_id),
    )
    assert response.status_code == 200
    assert response.json()["blaze_colors_shown"] is False

    got = client.get("/preferences/me", headers=auth_headers(user_id)).json()
    assert got["blaze_colors_shown"] is False


def test_get_before_any_put_is_a_404_naming_the_state(client):
    """The documented pre-first-PUT state (#322): a hiker who has never
    synced has no row, and the 404's detail says so - "no preferences yet"
    and "wrong endpoint" must not be the same blank answer."""
    response = client.get("/preferences/me", headers=auth_headers(str(uuid.uuid4())))

    assert response.status_code == 404
    assert "No synced preferences yet" in response.json()["detail"]


def _store_row_with_a_retired_key(db_session, user_id):
    from datetime import UTC, datetime

    from app.models.profile import Profile, Role

    stored = _valid_preferences(removed_in_a_later_release=True)
    db_session.add(Profile(id=user_id, role=Role.hiker))
    db_session.commit()
    db_session.add(UserPreferences(profile_id=user_id, data=stored, updated_at=datetime.now(UTC)))
    db_session.commit()


def test_get_ignores_a_stored_key_the_schema_no_longer_declares(client, db_session):
    """#1868: PreferencesOut forbids extra keys, so a row written before a
    release dropped a field used to 500 on GET."""
    user_id = "dddddddd-dddd-dddd-dddd-dddddddddddd"
    _store_row_with_a_retired_key(db_session, user_id)

    response = client.get("/preferences/me", headers=auth_headers(user_id))

    assert response.status_code == 200
    assert "removed_in_a_later_release" not in response.json()


def test_put_keeps_a_stored_key_this_release_does_not_declare_and_leaves_it_out_of_the_answer(client, db_session):
    """#1868: the response built from the committed row used to 500 after the
    commit. The key itself stays stored: from here a retired setting and one a
    newer release saved before a rollback look the same, and dropping the
    second would lose a hiker's setting for good."""
    user_id = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"
    _store_row_with_a_retired_key(db_session, user_id)

    response = client.put("/preferences/me", json=_valid_preferences(), headers=auth_headers(user_id))

    assert response.status_code == 200
    assert "removed_in_a_later_release" not in response.json()
    db_session.expire_all()
    assert db_session.get(UserPreferences, user_id).data["removed_in_a_later_release"] is True
