"""build_water_distance.py - the CSI join, its gates, and its refusals.

The judgement calls live in three places and each gets its tests: the name
normalisation (CSI's names are mile prefixes, pad numbers and abbreviations
around the words that matter), the match order (name agreement from further
away beats a nearer stranger; bare proximity only within the tight gate), and
the refusals (a 0 ft distance and a missing row both publish nothing, with the
reason written down). The network functions are exercised nowhere here -
TESTING.md, never the real data - and the fetch itself is pinned only for the
one property that is a policy rather than plumbing: the WHERE clause that
keeps user-created sites from ever being requested.
"""

from __future__ import annotations

import json

import build_water_distance as bwd
import export_poi


def csi_row(location, lat, lon, distance=100.0, provenance="NHDP_HR_Stream", rims="R1", site_type="Shelter"):
    return {
        "RIMS_ID": rims,
        "Location": location,
        "Site_Type": site_type,
        "Proximity_Water_ft": distance,
        "Nearest_Water_Source": provenance,
        "Latitude": lat,
        "Longitude": lon,
    }


def atc_feature(name, lat=40.0, lon=-76.0, global_id="g1"):
    return {"global_id": global_id, "name": name, "lat": lat, "lon": lon}


# At 40°N one degree of longitude is ~85.2 km, so this is ~44 m - inside
# the proximity gate. Distances below are built from this unit.
DEGREES_44_M = 0.00052


# --- normalise / names_agree ------------------------------------------------


def test_normalise_drops_type_words_digits_and_expands_abbreviations():
    """The three habits CSI and ATC do not share: ATC writes "Mtn" and pad-
    less names; CSI writes mile prefixes, pad numbers, and its own "Sh"."""
    assert bwd.normalise("Springer Mtn Shelter Campsite 1") == "springer mountain"
    assert bwd.normalise("Springer mountain shelter site 9") == "springer mountain"
    assert bwd.normalise("1088.1 Quarry Gap Shelters Campsite 2") == "quarry gap"
    assert bwd.normalise("West Mountain Sh tent site 1") == "west mountain"


def test_normalise_keeps_a_name_that_is_only_a_number():
    """PA's 501 Shelter is a digit string once "shelter" goes. Dropping the
    digit too would leave nothing, and nothing must never match everything -
    so the digits stay exactly when they are all the identity there is."""
    assert bwd.normalise("501 Shelter") == "501"


def test_names_agree_on_containment_but_never_on_emptiness():
    assert bwd.names_agree("Springer Mtn Shelter Campsite 1", "Springer mountain shelter site 9")
    assert bwd.names_agree("Wise Shelter", "Wise Shelter spring side")
    # "Campsite @ mile 1924.3" normalises to nothing and must not thereby
    # agree with every campsite on the trail.
    assert not bwd.names_agree("Leroy A. Smith Shelter", "Campsite @ mile 1924.3")
    assert not bwd.names_agree("Campbell Shelter", "Catawba Shelter")


# --- match_csi_row -----------------------------------------------------------


def test_a_name_match_beats_a_nearer_stranger():
    """The privy lesson from lib/poi_sites.py, applied to this join: the name
    is the better evidence, so the row ATC's feature is actually named for
    wins over an anonymous pad ten metres closer."""
    feature = atc_feature("Quarry Gap Shelters Campsite")
    stranger = csi_row("Campsite @ mile 1088.4", 40.0001, -76.0, rims="stranger")
    named = csi_row("1088.1 Quarry Gap Shelters Campsite 2", 40.0008, -76.0, rims="named")

    row, how, _ = bwd.match_csi_row(feature, [stranger, named])

    assert row["RIMS_ID"] == "named"
    assert how == "name"


def test_the_nearest_of_several_name_matches_wins():
    """CSI records individual pads, so several rows can honestly agree with
    one campsite - the nearest is the one surveyed closest to where ATC put
    the feature."""
    feature = atc_feature("Lance Creek Campsite")
    far_pad = csi_row("Lance creek 2", 40.0009, -76.0, rims="far", distance=200.0)
    near_pad = csi_row("Lance creek 1", 40.0003, -76.0, rims="near", distance=120.0)

    row, how, _ = bwd.match_csi_row(feature, [far_pad, near_pad])

    assert row["RIMS_ID"] == "near"
    assert how == "name"


def test_proximity_alone_matches_only_inside_the_tight_gate():
    """CSI misspells freely ("Governer Clement", "Limstone Spring"), so a row
    at the feature's own location matches without name agreement - but only
    within PROXIMITY_RADIUS_M. Past that, geometry alone is not evidence."""
    feature = atc_feature("Governor Clement Shelter")
    typo_at_site = csi_row("Governer Clement Shelter", 40.0 + DEGREES_44_M, -76.0)

    row, how, _ = bwd.match_csi_row(feature, [typo_at_site])
    assert row is not None
    assert how == "proximity"

    # The same stranger at ~110 m: inside the name radius, outside the
    # proximity one, and carrying no name evidence - no match.
    typo_further = csi_row("Governer Clement Shelter Annex Xyz", 40.0 + 2.5 * DEGREES_44_M, -76.0)
    row, how, _ = bwd.match_csi_row(atc_feature("Campbell Shelter"), [typo_further])
    assert row is None


def test_no_row_inside_the_name_radius_is_no_match():
    feature = atc_feature("West Carry Pond Lean-to Shelter")
    maine_gap = csi_row("Speck Pond Shelter tent 5", 41.0, -76.0)  # ~111 km away

    assert bwd.match_csi_row(feature, [maine_gap]) == (None, None, None)


# --- resolve_layer: the complete-statement shape ------------------------------


def test_every_feature_is_listed_and_blanks_carry_reasons():
    """The shelter_capacity.json shape: a feature that resolves nothing still
    appears, so a match lost on a later run is a changed line in a diff
    rather than a disappearance."""
    matched = atc_feature("Wise Shelter", global_id="g-matched")
    unmatched = atc_feature("Pierce Pond Lean-to Shelter", lat=45.0, global_id="g-unmatched")
    rows = [csi_row("Wise Shelter spring side", 40.0001, -76.0, distance=385.7)]

    records = bwd.resolve_layer("shelters", [matched, unmatched], rows)

    assert [record["poi_id"] for record in records] == ["atc_shelters:g-matched", "atc_shelters:g-unmatched"]
    resolved, missing = records
    assert resolved["distance_ft"] == 386
    assert resolved["listed_distance_ft"] == 385.7
    assert resolved["provenance"] == "NHDP_HR_Stream"
    assert resolved["csi_location"] == "Wise Shelter spring side"
    assert "unresolved" not in resolved
    assert missing["distance_ft"] is None
    assert missing["unresolved"] == bwd.NO_ROW_NEARBY


def test_resolve_layer_keys_a_re_keyed_feature_by_the_ledger_id_it_carried():
    """#1729: ATC re-keys a shelter, reconcile_poi_identity.py carries
    `atc_shelters:g-old` onto the new GlobalID, and the export keeps publishing
    the old id. A rebuild has to write that id, or the distance names a POI
    nothing publishes. A feature the ledger does not carry gets
    `{source}:{GlobalID}`, the id the ledger would mint for it."""
    re_keyed = atc_feature("Wise Shelter", global_id="g-new")
    fresh = atc_feature("Pierce Pond Lean-to Shelter", lat=45.0, global_id="g-fresh")
    ledger_ids = {("atc_shelters", "g-new"): "atc_shelters:g-old", ("atc_campsites", "g-fresh"): "atc_campsites:elsewhere"}

    records = bwd.resolve_layer("shelters", [re_keyed, fresh], [], ledger_ids)

    assert [record["poi_id"] for record in records] == ["atc_shelters:g-old", "atc_shelters:g-fresh"]


def test_poi_id_for_reads_the_ledger_as_export_poi_publishes_under_it(tmp_path):
    """The ledger read through export_poi.live_ledger_ids(), which main()
    uses: a live row's id wins, and a retired row is ignored exactly as
    apply_ledger_ids ignores it, so the feature keeps its composed id."""
    ledger = tmp_path / "poi_identity.json"
    ledger.write_text(
        __import__("json").dumps(
            {
                "pois": {
                    "atc_campsites:carried": {"source": "atc_campsites", "source_feature_id": "c-now"},
                    "atc_shelters:gone": {"source": "atc_shelters", "source_feature_id": "s-1", "retired": "2026-08-19"},
                }
            }
        )
    )
    ledger_ids = bwd.live_ledger_ids(ledger)

    assert bwd.poi_id_for("campsites", "c-now", ledger_ids) == "atc_campsites:carried"
    assert bwd.poi_id_for("shelters", "s-1", ledger_ids) == "atc_shelters:s-1"


def test_a_zero_distance_publishes_nothing_with_the_reason_stated():
    """35 of the 1,013 official rows say 0 ft. Zero reads as at-the-source or
    as unmeasured, and the row does not say which - so the record refuses,
    out loud, instead of publishing a number nobody stands behind."""
    feature = atc_feature("Zeroed Shelter")
    rows = [csi_row("Zeroed Shelter", 40.0001, -76.0, distance=0)]

    [record] = bwd.resolve_layer("shelters", [feature], rows)

    assert record["distance_ft"] is None
    assert record["csi_location"] == "Zeroed Shelter"  # the row WAS read
    assert "0 ft" in record["unresolved"]


def test_a_farout_measured_row_publishes_since_the_maintainer_authorised_it():
    """#668 first shipped with the 218 FarOut-measured rows held back, so the
    call WATER_SOURCES.md §4/§7 flagged stayed visible instead of being made
    in code. The maintainer made it on 2026-08-13 - "anything from the ATC is
    reusable", restated for these rows specifically (#688) - recorded as
    sources.json's atc_licence block. The distance is ATC's own derived fact
    in ATC's own public layer, and it publishes like any other."""
    feature = atc_feature("Hurd Brook Lean-to Shelter")
    rows = [csi_row("Hurd Brook Lean-to", 40.0001, -76.0, distance=120.0, provenance="FarOut")]

    [record] = bwd.resolve_layer("shelters", [feature], rows)

    assert record["distance_ft"] == 120
    assert record["provenance"] == "FarOut"
    assert "unresolved" not in record


def test_an_unknown_provenance_still_refuses_with_its_evidence_kept():
    """The allowlist outlived the holdback on purpose: a provenance value ATC
    introduces later says nothing about what it derives from, so it publishes
    nothing until a human reads it and adds it deliberately. The join
    evidence and the listed value stay - a reviewer has to see what is held,
    and the value is one public query away on ATC's own service regardless."""
    feature = atc_feature("Hurd Brook Lean-to Shelter")
    rows = [csi_row("Hurd Brook Lean-to", 40.0001, -76.0, distance=120.0, provenance="SomeNewApp_2027")]

    [record] = bwd.resolve_layer("shelters", [feature], rows)

    assert record["distance_ft"] is None
    assert "SomeNewApp_2027" in record["unresolved"]
    assert "PUBLISHABLE_PROVENANCES" in record["unresolved"]
    assert record["listed_distance_ft"] == 120.0
    assert record["provenance"] == "SomeNewApp_2027"
    assert record["csi_location"] == "Hurd Brook Lean-to"


def test_the_publishable_provenances_are_the_four_authorised_ones():
    """Pinned as data because it is the licence decision itself: NHD is
    public domain, a field estimate is ATC's steward speaking, and FarOut
    joined on the maintainer's 2026-08-13 authorisation (#688). A fifth value
    lands here only with a decision like that behind it."""
    assert bwd.PUBLISHABLE_PROVENANCES == frozenset({"NHDP_HR_Stream", "NHDP_HR_Pond", "OSA_Field_Estimate", "FarOut"})


def test_a_sub_metre_distance_rounds_up_to_a_foot_rather_than_to_zero():
    """round() alone would turn 0.4 ft into the 0 this file just refused to
    publish - a rounding artifact wearing the refusal's clothes."""
    feature = atc_feature("Waterside Shelter")
    rows = [csi_row("Waterside Shelter", 40.0001, -76.0, distance=0.4)]

    [record] = bwd.resolve_layer("shelters", [feature], rows)

    assert record["distance_ft"] == 1


# --- build: the document ------------------------------------------------------


def test_build_counts_per_layer_and_records_the_licence_position():
    """The counts are what a reviewer of the next diff reads first, and the
    source block is CONTRIBUTING.md's licence note made a field: the terms
    question is recorded in the artifact itself, not left to be rediscovered."""
    shelters = [atc_feature("Wise Shelter", global_id="s1")]
    campsites = [atc_feature("Lance Creek Campsite", lat=41.0, global_id="c1")]
    rows = [csi_row("Wise Shelter", 40.0001, -76.0)]

    document = bwd.build(rows, {"shelters": shelters, "campsites": campsites})

    assert document["counts"] == {
        "features": 2,
        "with_distance": 1,
        "shelters": 1,
        "shelters_with_distance": 1,
        "campsites": 1,
        "campsites_with_distance": 0,
    }
    assert "unstated" in document["source"]["licence"]
    assert "atc_licence" in document["source"]["licence"]
    assert "User Created" not in str(document["sites"])


def test_the_fetch_asks_only_for_official_site_types():
    """The one property of the fetch that is policy rather than plumbing
    (SOURCE_SURVEY.md §3b): the 2,333 user-created campsites are excluded by
    the WHERE clause itself, so their locations never reach this machine.
    Pinned as data - the tuple this module builds its query from."""
    assert bwd.OFFICIAL_SITE_TYPES == ("Shelter", "A.T. Club or Agency Created Campsite")
    assert "User Created Campsite" not in bwd.OFFICIAL_SITE_TYPES


# --- the layer's edit date (#2046) -------------------------------------------


def test_build_records_which_edit_of_the_layer_the_rows_came_from():
    """check_freshness.py's recorded side for the CSI layer: without it an
    edit that moved no distance left no trace anywhere."""
    document = bwd.build([], {"shelters": [], "campsites": []}, csi_edit_date=1787239681299)

    assert document["source"]["data_last_edit_date"] == 1787239681299


def test_the_edit_date_is_the_layer_s_own_editing_info(requests_mock):
    requests_mock.get(f"{bwd.CSI_LAYER_URL}?f=json", json={"editingInfo": {"dataLastEditDate": 1787239681299}})

    assert bwd.fetch_csi_edit_date() == 1787239681299


def test_a_layer_that_states_no_edit_date_records_none_rather_than_a_guess(requests_mock):
    requests_mock.get(f"{bwd.CSI_LAYER_URL}?f=json", json={"name": "Overnight_Site"})

    assert bwd.fetch_csi_edit_date() is None


def test_check_ignores_a_moved_edit_date_when_no_row_moved():
    """An ATC edit that changed no distance is the freshness row's to report;
    a daily `--check` red over one date would say "review the diff" about
    nothing a hiker reads."""
    rows = [csi_row("Wise Shelter", 40.0001, -76.0)]
    layers = {"shelters": [atc_feature("Wise Shelter", global_id="s1")], "campsites": []}
    on_disk = bwd.render(bwd.build(rows, layers, csi_edit_date=1))

    assert not bwd.differs_from(bwd.build(rows, layers, csi_edit_date=2), on_disk)


def test_check_still_catches_a_moved_distance():
    layers = {"shelters": [atc_feature("Wise Shelter", global_id="s1")], "campsites": []}
    on_disk = bwd.render(bwd.build([csi_row("Wise Shelter", 40.0001, -76.0, distance=100.0)], layers, csi_edit_date=1))
    moved = bwd.build([csi_row("Wise Shelter", 40.0001, -76.0, distance=250.0)], layers, csi_edit_date=1)

    assert bwd.differs_from(moved, on_disk)


def test_check_reads_an_unparseable_file_as_different():
    document = bwd.build([], {"shelters": [], "campsites": []}, csi_edit_date=1)

    assert bwd.differs_from(document, "")
    assert bwd.differs_from(document, "[]")


# --- the checked-in file ------------------------------------------------------


def test_the_checked_in_reference_file_is_complete_and_internally_consistent():
    """Not a re-derivation (that is `--check`, and it needs the network) -
    structural honesty of what is committed: every record either states a
    distance or states why not, layers and counts agree with the rows, and
    only the two registered layers appear."""
    document = __import__("json").loads(bwd.OUT_PATH.read_text(encoding="utf-8"))

    records = document["sites"]
    assert document["counts"]["features"] == len(records)
    assert {record["layer"] for record in records} == set(bwd.ATC_LAYERS)
    for record in records:
        stated = record["distance_ft"] is not None
        refused = bool(record.get("unresolved"))
        assert stated != refused, f"{record['atc_name']}: a record states a distance or a reason, never both or neither"
        if stated:
            assert record["distance_ft"] >= 1
            assert record["provenance"], f"{record['atc_name']}: a distance with no provenance"
    assert document["counts"]["with_distance"] == sum(1 for record in records if record["distance_ft"] is not None)


def test_a_negative_distance_publishes_nothing_and_keeps_the_evidence():
    """-999 is how a GIS table often spells unknown, and `max(1, round(-999))`
    would have published it as one foot from water. Measured 2026-09-17: the
    checked-in file's smallest listed value is 0.77 ft, so this refusal is
    written before the layer needs it rather than after."""
    feature = atc_feature("Gravel Spring Hut")
    rows = [csi_row("Gravel Spring Hut", 40.0, -76.0, distance=-999)]

    [record] = bwd.resolve_layer("shelters", [feature], rows)

    assert record["distance_ft"] is None
    assert record["listed_distance_ft"] == -999
    assert "sentinel" in record["unresolved"]
    assert record["match"] == "name"


# --- the ledger holds the file's ids ------------------------------------------


def test_a_water_distance_whose_poi_id_is_retired_is_dropped_not_rejoined(tmp_path):
    """The export joins the file on the id it publishes under, and nothing
    follows a retired id to its live successor: a file row keyed by a ledger
    id the ledger has since retired attaches to no record, and the shelter
    ships with no distance. load_water_distances() keys the row as the file
    wrote it, apply_ledger_ids() keeps the record on the live row's id
    (live_ledger_ids() reads no retired row, so a retired id is never one a
    record takes), and attach_water_distance() finds nothing under the file's
    key. The live-keyed row beside it attaches, so the drop is the id's.

    The drop is silent by design here - the export's job is to ship what
    joins - which is why it needs a loud check elsewhere: the dbt singular
    test assert_every_water_distance_in_the_file_lands_on_one_live_poi.sql on
    a build, and test_the_checked_in_file_names_only_live_ledger_ids below on
    the committed files, in the pytest job."""
    ledger = tmp_path / "poi_identity.json"
    ledger.write_text(
        json.dumps(
            {
                "pois": {
                    # The live row before the retired one on purpose: a ledger read
                    # that forgot to skip retired rows would take the later one and
                    # re-key the record onto the retired id, which is the rejoin this
                    # test refuses (shown red that way on 2026-11-04).
                    "atc_shelters:g1": {"source": "atc_shelters", "source_feature_id": "g1"},
                    "atc_shelters:g1-retired": {"source": "atc_shelters", "source_feature_id": "g1", "retired": "2026-08-19"},
                    "atc_shelters:g2": {"source": "atc_shelters", "source_feature_id": "g2"},
                }
            }
        )
    )
    distances = tmp_path / "water_distance.json"
    distances.write_text(
        json.dumps(
            {
                "sites": [
                    {"layer": "shelters", "poi_id": "atc_shelters:g1-retired", "distance_ft": 120, "provenance": "FarOut"},
                    {"layer": "shelters", "poi_id": "atc_shelters:g2", "distance_ft": 130, "provenance": "FarOut"},
                ]
            }
        )
    )
    records = [
        {"id": "atc_shelters:g1", "source": "atc_shelters", "source_feature_id": "g1", "poi_type": "shelter"},
        {"id": "atc_shelters:g2", "source": "atc_shelters", "source_feature_id": "g2", "poi_type": "shelter"},
    ]

    assert export_poi.apply_ledger_ids(records, ledger) == 0, "the live rows carry the ids the records already have"
    loaded = export_poi.load_water_distances(distances)
    assert set(loaded) == {"atc_shelters:g1-retired", "atc_shelters:g2"}, "the file's keys, as written"
    assert export_poi.attach_water_distance(records, loaded) == 1

    dropped, kept = records
    assert dropped["id"] == "atc_shelters:g1" and "water_distance_ft" not in dropped
    assert kept["water_distance_ft"] == 130


def test_the_checked_in_file_names_only_live_ledger_ids():
    """The committed reference/water_distance.json against the committed
    reference/poi_identity.json, with no warehouse: every record's poi_id is
    a LIVE ledger row whose source is the record's layer's. A retired id, or
    one the ledger never minted, is a regeneration made before the ledger was
    reconciled (build_water_distance.py's docstring on the order), and it
    drops that site's distance on every phone without a log line - the test
    above shows how. This goes red in the pytest job on the pull request that
    commits it, before any build.

    Measured 2026-11-04: 512 records, 305 with a distance, every one a live
    row - which is the whole claim, not a count to pin; the count below only
    refuses an empty file."""
    ledger = json.loads(export_poi.LEDGER_PATH.read_text(encoding="utf-8"))["pois"]
    records = json.loads(bwd.OUT_PATH.read_text(encoding="utf-8"))["sites"]
    assert records, "an empty file would hold nothing to the ledger"

    not_live = {}
    wrong_source = {}
    for record in records:
        row = ledger.get(record["poi_id"])
        if row is None:
            not_live[record["poi_id"]] = "not in the ledger"
        elif "retired" in row:
            not_live[record["poi_id"]] = f"retired {row['retired']}"
        elif row["source"] != export_poi.WATER_DISTANCE_SOURCES[record["layer"]]:
            wrong_source[record["poi_id"]] = f"{row['source']} for a {record['layer']} row"

    assert not_live == {}, "reconcile the ledger, then re-run build_water_distance.py and review the diff"
    assert wrong_source == {}
