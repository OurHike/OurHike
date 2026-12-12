"""tools/draw.py: the drawing is reproducible, gives one prize per person, and draws the pools SPEC.md names.

DRAWING_CSV below is 30 invented people: 8 Triple Crowners (6 volunteers, 2 staff) and 22 at Trail Legs, 24
volunteers and 6 staff in all. It lives here rather than as a .csv under fixtures/ because
.github/tests/test_no_committed_data.py treats every tracked .csv outside a top-level tests/fixtures/ as data.
"""

from __future__ import annotations

import random
import shlex

import draw as dr
import pytest

PHRASE = "Trail magic, 2027"


DRAWING_CSV = """\
vid,name,tier,group,finished_on
003TEST00000000001,Ada Cairn,trail_legs,volunteer,2027-04-11
003TEST00000000002,Ben Switchback,triple_crowner,volunteer,2027-05-12
003TEST00000000003,Cora Ridge,trail_legs,volunteer,2027-06-13
003TEST00000000004,Dev Hollow,trail_legs,volunteer,2027-07-14
003TEST00000000005,Eli Notch,triple_crowner,staff,2027-08-15
003TEST00000000006,Fay Ledge,trail_legs,volunteer,2027-03-16
003TEST00000000007,Gus Spring,trail_legs,volunteer,2027-04-17
003TEST00000000008,Hal Bog,trail_legs,volunteer,2027-05-18
003TEST00000000009,Ivy Col,triple_crowner,volunteer,2027-06-10
003TEST00000000010,Jo Blaze,trail_legs,volunteer,2027-07-11
003TEST00000000011,Kit Cairn,triple_crowner,volunteer,2027-08-12
003TEST00000000012,Lou Switchback,trail_legs,volunteer,2027-03-13
003TEST00000000013,Max Ridge,trail_legs,volunteer,2027-04-14
003TEST00000000014,Nell Hollow,triple_crowner,volunteer,2027-05-15
003TEST00000000015,Oz Notch,trail_legs,volunteer,2027-06-16
003TEST00000000016,Pia Ledge,trail_legs,volunteer,2027-07-17
003TEST00000000017,Quin Spring,triple_crowner,volunteer,2027-08-18
003TEST00000000018,Rae Bog,trail_legs,volunteer,2027-03-10
003TEST00000000019,Sid Col,trail_legs,volunteer,2027-04-11
003TEST00000000020,Tess Blaze,trail_legs,volunteer,2027-05-12
003TEST00000000021,Uma Cairn,triple_crowner,staff,2027-06-13
003TEST00000000022,Vic Switchback,trail_legs,volunteer,2027-07-14
003TEST00000000023,Wren Ridge,trail_legs,staff,2027-08-15
003TEST00000000024,Xan Hollow,trail_legs,staff,2027-03-16
003TEST00000000025,Yuri Notch,trail_legs,volunteer,2027-04-17
003TEST00000000026,Zoe Ledge,triple_crowner,volunteer,2027-05-18
003TEST00000000027,Abe Spring,trail_legs,staff,2027-06-10
003TEST00000000028,Bea Bog,trail_legs,volunteer,2027-07-11
003TEST00000000029,Cy Col,trail_legs,volunteer,2027-08-12
003TEST00000000030,Di Blaze,trail_legs,staff,2027-03-13
"""


@pytest.fixture
def csv_text():
    return DRAWING_CSV


@pytest.fixture
def drawing_csv(tmp_path):
    path = tmp_path / "drawing.csv"
    path.write_text(DRAWING_CSV, encoding="utf-8")
    return path


@pytest.fixture
def people(csv_text):
    return dr.read_people(csv_text)


def winners(drawings):
    return {d.key: [p.vid for p in d.winners] for d in drawings}


def all_winning_vids(drawings):
    return [p.vid for d in drawings for p in d.winners]


# --- reproducibility -------------------------------------------------------------------------------------------


def test_the_fixture_and_phrase_draw_these_exact_winners(people):
    """Pinned: if this changes, a re-run of a real drawing would no longer give the announced winners."""
    assert winners(dr.draw(people, PHRASE)) == {
        "grand": ["003TEST00000000021", "003TEST00000000002", "003TEST00000000017"],
        "volunteer": [
            "003TEST00000000010",
            "003TEST00000000028",
            "003TEST00000000016",
            "003TEST00000000008",
            "003TEST00000000004",
            "003TEST00000000013",
            "003TEST00000000011",
            "003TEST00000000014",
            "003TEST00000000018",
            "003TEST00000000012",
        ],
        "staff": [
            "003TEST00000000027",
            "003TEST00000000005",
            "003TEST00000000030",
            "003TEST00000000023",
            "003TEST00000000024",
        ],
    }


def test_the_same_phrase_draws_the_same_winners_every_time(people):
    assert winners(dr.draw(people, PHRASE)) == winners(dr.draw(people, PHRASE))


def test_the_csvs_row_order_changes_nothing(csv_text, people):
    header, *rows = csv_text.strip().splitlines()
    shuffled = rows[:]
    random.Random(1).shuffle(shuffled)
    assert shuffled != rows
    reordered = dr.read_people("\n".join([header, *reversed(shuffled)]) + "\n")
    assert winners(dr.draw(reordered, PHRASE)) == winners(dr.draw(people, PHRASE))


def test_spaces_around_the_phrase_change_nothing_and_another_phrase_draws_differently(people):
    assert winners(dr.draw(people, f"  {PHRASE} ")) == winners(dr.draw(people, PHRASE))
    assert winners(dr.draw(people, "Trail magic, 2028")) != winners(dr.draw(people, PHRASE))


@pytest.mark.parametrize(
    "typed",
    [
        "Trail  magic,  2027",  # doubled spaces
        "Trail\u00a0magic, 2027",  # a non-breaking space, as pasted from an email
        "Trail magic,\t2027\n",  # a tab and a trailing newline
    ],
)
def test_whitespace_typed_differently_draws_what_the_announced_phrase_draws(people, typed):
    assert winners(dr.draw(people, typed)) == winners(dr.draw(people, PHRASE))


def test_an_accent_typed_as_two_code_points_draws_what_the_one_code_point_form_draws(people):
    composed, decomposed = "Caf\u00e9 at the shelter", "Cafe\u0301 at the shelter"
    assert composed != decomposed
    assert winners(dr.draw(people, decomposed)) == winners(dr.draw(people, composed))


def test_pick_uses_only_random_which_python_keeps_stable_across_versions():
    class OnlyRandom:
        """Has random() and nothing else: a call to sample, shuffle, choice or randrange would fail."""

        def __init__(self):
            self.values = iter([0.0, 0.99, 0.5])

        def random(self):
            return next(self.values)

    pool = [dr.Person(f"v{i}", f"N{i}", "trail_legs", "volunteer") for i in range(5)]
    assert [p.vid for p in dr.pick(pool, 3, OnlyRandom())] == ["v0", "v4", "v2"]


def test_the_empty_phrase_is_refused(people):
    with pytest.raises(dr.DrawingError, match="empty"):
        dr.draw(people, "   ")


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"grand": -1}, "grand prizes: the number of prizes cannot be negative"),
        ({"staff": -2}, "staff prizes: the number of prizes cannot be negative"),
        ({"grand_from": "staff"}, "grand_from must be everyone or volunteers"),
    ],
)
def test_draw_refuses_a_negative_prize_count_or_an_unknown_grand_pool(people, options, message):
    with pytest.raises(dr.DrawingError, match=message):
        dr.draw(people, PHRASE, **options)


# --- one prize per person, and who is in which pool ------------------------------------------------------------


@pytest.mark.parametrize("phrase", ["a", "b", "c", "Trail magic, 2027", "every minute"])
def test_nobody_wins_twice_and_every_prize_with_someone_left_to_win_it_is_awarded(people, phrase):
    drawings = dr.draw(people, phrase)
    vids = all_winning_vids(drawings)
    assert len(vids) == len(set(vids))
    assert [len(d.winners) for d in drawings] == [min(d.prizes, len(d.eligible)) for d in drawings]


def test_staff_triple_crowners_winning_grand_prizes_leave_fewer_staff_to_draw_from(people):
    """With this phrase both staff Triple Crowners win grand prizes, so only 4 of the 6 staff remain for 5 prizes."""
    grand, _, staff = dr.draw(people, "every minute")
    assert sum(p.group == "staff" for p in grand.winners) == 2
    assert len(staff.eligible) == len(staff.winners) == 4


def test_nobody_wins_twice_even_when_every_pool_is_smaller_than_its_prizes(people):
    drawings = dr.draw(people, PHRASE, grand=8, volunteer=30, staff=30)
    vids = all_winning_vids(drawings)
    assert len(vids) == len(set(vids)) == len(people)


def test_grand_prizes_go_only_to_triple_crowners(people):
    by_vid = {p.vid: p for p in people}
    for phrase in ("a", "b", "c", "d"):
        grand = dr.draw(people, phrase)[0]
        assert grand.key == "grand"
        assert {by_vid[p.vid].tier for p in grand.winners} == {"triple_crowner"}
        assert len(grand.eligible) == 8


def test_triple_crowners_not_drawn_for_a_grand_prize_are_in_the_trail_legs_drawing(people):
    grand, volunteer, staff = dr.draw(people, PHRASE)
    crowners_left = {p.vid for p in people if p.tier == "triple_crowner"} - {p.vid for p in grand.winners}
    in_trail_legs = {p.vid for p in volunteer.eligible} | {p.vid for p in staff.eligible}
    assert crowners_left and crowners_left <= in_trail_legs


def test_volunteer_and_staff_prizes_each_stay_in_their_own_group(people):
    _, volunteer, staff = dr.draw(people, PHRASE)
    assert {p.group for p in volunteer.eligible} == {"volunteer"}
    assert {p.group for p in staff.eligible} == {"staff"}
    assert len(volunteer.eligible) + len(staff.eligible) == len(people) - 3


def test_grand_from_volunteers_keeps_staff_out_of_the_grand_drawing(people):
    grand = dr.draw(people, PHRASE, grand_from="volunteers")[0]
    assert len(grand.eligible) == 6
    assert {p.group for p in grand.eligible} == {"volunteer"}


def test_fewer_eligible_than_prizes_awards_everyone_eligible(people):
    staff = dr.draw(people, PHRASE, staff=9, grand_from="volunteers")[2]
    assert len(staff.eligible) == len(staff.winners) == 6


# --- reading the CSV -------------------------------------------------------------------------------------------


def test_read_people_matches_headers_loosely_and_reads_spelled_out_tiers():
    text = "VID , Name,Tier,Group,notes\n003A,Ann Ridge,Triple Crowner,Volunteer,x\n003B,Bo Col, trail-legs ,STAFF,\n"
    assert dr.read_people(text) == [
        dr.Person("003A", "Ann Ridge", "triple_crowner", "volunteer"),
        dr.Person("003B", "Bo Col", "trail_legs", "staff"),
    ]


def test_read_people_skips_blank_rows():
    assert len(dr.read_people("vid,name,tier,group\n003A,Ann,trail_legs,volunteer\n,,,\n")) == 1


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "empty"),
        ("vid,name,tier\n003A,Ann,trail_legs\n", "no group column"),
        ("vid,name,tier,group\n003A,Ann,finisher,volunteer\n", "line 2: tier 'finisher'"),
        ("vid,name,tier,group\n003A,Ann,trail_legs,board\n", "line 2: group 'board'"),
        ("vid,name,tier,group\n,Ann,trail_legs,volunteer\n", "line 2: no vid"),
        ("vid,name,tier,group\n003A,,trail_legs,volunteer\n", "line 2: no name"),
        (
            "vid,name,tier,group\n003A,Ann,trail_legs,volunteer\n003A,Ann,triple_crowner,volunteer\n",
            "line 3: vid 003A is already on line 2",
        ),
    ],
)
def test_read_people_refuses_a_csv_it_cannot_draw_fairly_from(text, message):
    with pytest.raises(dr.DrawingError, match=message):
        dr.read_people(text)


# --- command line ----------------------------------------------------------------------------------------------


def test_main_prints_the_phrase_the_file_hash_and_each_drawings_winners(drawing_csv, capsys):
    assert dr.main([str(drawing_csv), "--seed", PHRASE]) == 0
    out = capsys.readouterr().out
    assert f'Seed phrase: "{PHRASE}"' in out
    assert "SHA-256 " in out
    assert "Grand prizes: 3 to draw from 8 Triple Crowners" in out
    assert "Volunteer prizes: 10 to draw from" in out
    assert "Staff prizes: 5 to draw from" in out
    assert "  1. Uma Cairn (003TEST00000000021)" in out
    assert f"--seed '{PHRASE}'" in out


def rerun_line(out):
    return next(line for line in out.splitlines() if line.startswith("To check it: ")).removeprefix("To check it: ")


def test_the_rerun_line_printed_is_a_command_that_draws_the_same_winners(tmp_path, capsys):
    """A phrase with quotes in it, and a folder with a space, must survive being pasted back into a shell."""
    folder = tmp_path / "Hike It Forward exports"
    folder.mkdir()
    csv_path = folder / "drawing.csv"
    csv_path.write_text(DRAWING_CSV, encoding="utf-8")
    phrase = 'Hike "hard", it\'s $HOME'
    assert dr.main([str(csv_path), "--seed", phrase, "--staff-prizes", "4"]) == 0
    first = capsys.readouterr().out

    argv = shlex.split(rerun_line(first))
    assert argv[:2] == ["python", "tools/draw.py"]
    assert dr.main(argv[2:]) == 0
    assert capsys.readouterr().out == first


def test_main_says_how_to_rerun_with_counts_that_are_not_the_default(drawing_csv, capsys):
    assert dr.main([str(drawing_csv), "--seed", PHRASE, "--staff-prizes", "9"]) == 0
    out = capsys.readouterr().out
    assert "--staff-prizes 9" in out
    assert "3 not awarded: fewer people eligible than prizes" not in out  # 5 staff left for 9: 4 not awarded
    assert "4 not awarded: fewer people eligible than prizes" in out


def test_main_needs_a_seed(drawing_csv):
    with pytest.raises(SystemExit):
        dr.main([str(drawing_csv)])


def test_main_reports_a_bad_csv_without_drawing(tmp_path, capsys):
    bad = tmp_path / "drawing.csv"
    bad.write_text("vid,name,tier,group\n003A,Ann,trail_legs,volunteer\n003A,Ann,trail_legs,volunteer\n")
    assert dr.main([str(bad), "--seed", PHRASE]) == 1
    captured = capsys.readouterr()
    assert "already on line 2" in captured.err
    assert "Grand prizes" not in captured.out


def test_main_reads_a_csv_saved_with_a_byte_order_mark(tmp_path, capsys):
    saved = tmp_path / "drawing.csv"
    saved.write_bytes("﻿vid,name,tier,group\n003A,Ann,triple_crowner,volunteer\n".encode())
    assert dr.main([str(saved), "--seed", PHRASE]) == 0
    assert "1. Ann (003A)" in capsys.readouterr().out
