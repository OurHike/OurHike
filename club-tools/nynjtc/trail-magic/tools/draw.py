"""The Trail Magic Challenge prize drawing, reproducible by anyone from the same CSV and the same announced phrase.

    python tools/draw.py exports/drawing.csv --seed "the announced phrase"

The input is the Sheet's Drawing tab saved as CSV (File > Download > Comma-separated values): a header row, then
one row per person who reached a finish line. apps-script/Code.gs creates that tab empty and never writes to it, so
the organiser fills it, from the Entries tab, with these columns:

    vid     the person's id: the 18-character ContactId the app sends, copied from the Entries tab's vid column.
            One row per person: a vid on two rows is an error, because it would give that person two chances. The
            match is exact, so the 15-character form of the same ContactId, which a Salesforce report can show,
            would count as somebody else; copy vids from Entries, not from a report.
    name    the name to announce.
    tier    trail_legs or triple_crowner: the highest finish line they reached ("Trail Legs" and "Triple Crowner"
            are read the same way).
    group   volunteer or staff.

Any other column is ignored, and header names are matched ignoring case and surrounding spaces. Demo entries go to
the Demo tab, not Entries (SPEC.md, "Identity"), and carry no vid; a row without a vid is refused, so one copied in
by mistake stops the drawing rather than entering it.

The drawings, in this order, one prize per person (SPEC.md, "Tools"):

1. **Grand prizes** (3): from every Triple Crowner.
2. **Volunteer prizes** (10): from every volunteer at Trail Legs or beyond who has not already won.
3. **Staff prizes** (5): from every staff member at Trail Legs or beyond who has not already won.

Triple Crowner takes five hikes and five trail work, so every Triple Crowner has also reached Trail Legs (three of
each): one not drawn for a grand prize goes into the Trail Legs drawing with everyone else, which is SPEC.md's "from
everyone left". SPEC.md does not say whether staff can win a grand prize; this reads it literally and lets them.
``--grand-from volunteers`` keeps the grand prizes for volunteers, if the organiser decides that instead.

Why anyone can re-run it and get the same winners:

- People are sorted by vid before every drawing, so the CSV's row order changes nothing.
- The phrase is tidied before it seeds anything: Unicode NFC, and every run of whitespace (a non-breaking space
  pasted from an email included) made one plain space, with none at either end. "Trail  magic" typed with two
  spaces, or an accented letter typed as two code points, then draws what the announced phrase draws.
- The generator is Python's ``random.Random`` seeded with the phrase, and every pick uses only its ``random()``
  method. The ``random`` module's "Notes on Reproducibility" (read 2026-12-11, Python 3.13 docs) guarantee exactly
  two things across versions: a backward-compatible seeder stays available, and ``random()`` keeps producing the same
  sequence from it for the same seed. ``sample()``, ``shuffle()`` and ``choice()`` carry no such guarantee, so none of
  them is used, and the seeder is named (``version=2``, the default for a string since Python 3.2) rather than left
  to whatever a later default becomes.
- The output prints the phrase, the CSV's SHA-256 and the counts, which is everything a re-run needs.

The phrase is announced before the draw, so nobody can try phrases until one gives the winners they want.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import platform
import random
import shlex
import sys
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

TIERS = ("trail_legs", "triple_crowner")
GROUPS = ("volunteer", "staff")
COLUMNS = ("vid", "name", "tier", "group")

# SPEC.md, "Tools": 3 grand prizes, 10 volunteer prizes, 5 staff prizes.
GRAND_PRIZES = 3
VOLUNTEER_PRIZES = 10
STAFF_PRIZES = 5


class DrawingError(Exception):
    """The CSV cannot be drawn from as it stands; the message names the line and what is wrong."""


@dataclass(frozen=True, order=True)
class Person:
    vid: str
    name: str
    tier: str
    group: str


@dataclass(frozen=True)
class Drawing:
    key: str
    title: str
    pool: str  # who could win, in words
    prizes: int
    eligible: tuple[Person, ...]
    winners: tuple[Person, ...]


class RandomSource(Protocol):
    def random(self) -> float: ...


def _word(value: str) -> str:
    """'Triple Crowner' and ' triple-crowner ' both become 'triple_crowner'."""
    return "_".join(value.strip().lower().replace("-", " ").split())


def tidy_phrase(phrase: str) -> str:
    """The phrase as it seeds the generator: NFC, whitespace runs made one space, nothing at either end."""
    return " ".join(unicodedata.normalize("NFC", phrase).split())


def read_people(text: str) -> list[Person]:
    """Every person in the Drawing tab's CSV text, checked: known tier and group, a vid and a name, no repeats."""
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise DrawingError("the CSV is empty: it needs a header row with vid, name, tier and group")
    header = {_word(name): name for name in reader.fieldnames if name is not None}
    missing = [column for column in COLUMNS if column not in header]
    if missing:
        raise DrawingError(f"the CSV has no {', '.join(missing)} column (its header is {reader.fieldnames})")

    people: list[Person] = []
    seen: dict[str, int] = {}
    for row in reader:
        line = reader.line_num
        values = {column: (row.get(header[column]) or "").strip() for column in COLUMNS}
        if not any(values.values()):
            continue
        if not values["vid"]:
            raise DrawingError(f"line {line}: no vid")
        if not values["name"]:
            raise DrawingError(f"line {line}: no name for vid {values['vid']}")
        tier, group = _word(values["tier"]), _word(values["group"])
        if tier not in TIERS:
            raise DrawingError(f"line {line}: tier {values['tier']!r} is not one of {', '.join(TIERS)}")
        if group not in GROUPS:
            raise DrawingError(f"line {line}: group {values['group']!r} is not one of {', '.join(GROUPS)}")
        if values["vid"] in seen:
            raise DrawingError(
                f"line {line}: vid {values['vid']} is already on line {seen[values['vid']]}; one row per person, "
                "or they would have two chances"
            )
        seen[values["vid"]] = line
        people.append(Person(vid=values["vid"], name=values["name"], tier=tier, group=group))
    return people


def pick(pool: Sequence[Person], count: int, rng: RandomSource) -> list[Person]:
    """Draw up to ``count`` people from ``pool`` without replacement, in the order drawn, using only ``rng.random()``.

    ``int(random() * n)`` is an index in 0..n-1 because ``random()`` is below 1. Its bias is at most n / 2**53 per
    index, which for any pool a club could field is nothing (reasoned).
    """
    remaining = sorted(pool)
    winners: list[Person] = []
    while remaining and len(winners) < count:
        winners.append(remaining.pop(int(rng.random() * len(remaining))))
    return winners


def draw(
    people: Sequence[Person],
    phrase: str,
    grand: int = GRAND_PRIZES,
    volunteer: int = VOLUNTEER_PRIZES,
    staff: int = STAFF_PRIZES,
    grand_from: str = "everyone",
) -> list[Drawing]:
    """The three drawings, in order, from one generator seeded with the phrase."""
    seed = tidy_phrase(phrase)
    if not seed:
        raise DrawingError("the seed phrase is empty")
    if grand_from not in ("everyone", "volunteers"):
        raise DrawingError(f"grand_from must be everyone or volunteers, not {grand_from!r}")
    rng = random.Random()
    rng.seed(seed, version=2)
    won: set[str] = set()
    drawings: list[Drawing] = []

    plan = [
        (
            "grand",
            "Grand prizes",
            "Triple Crowners" + (" who are volunteers" if grand_from == "volunteers" else ""),
            grand,
            lambda p: p.tier == "triple_crowner" and (grand_from == "everyone" or p.group == "volunteer"),
        ),
        (
            "volunteer",
            "Volunteer prizes",
            "volunteers at Trail Legs or Triple Crowner not already drawn",
            volunteer,
            lambda p: p.group == "volunteer",
        ),
        (
            "staff",
            "Staff prizes",
            "staff at Trail Legs or Triple Crowner not already drawn",
            staff,
            lambda p: p.group == "staff",
        ),
    ]
    for key, title, pool_words, prizes, eligible_if in plan:
        if prizes < 0:
            raise DrawingError(f"{title.lower()}: the number of prizes cannot be negative")
        eligible = tuple(sorted(p for p in people if p.vid not in won and eligible_if(p)))
        winners = tuple(pick(eligible, prizes, rng))
        won.update(p.vid for p in winners)
        drawings.append(Drawing(key, title, pool_words, prizes, eligible, winners))
    return drawings


def report(
    drawings: Sequence[Drawing],
    phrase: str,
    source: str,
    sha256: str,
    people: Sequence[Person],
    rerun: str,
) -> str:
    """The announcement: the phrase, what was drawn from, and each drawing's winners in the order drawn."""
    crowners = sum(1 for p in people if p.tier == "triple_crowner")
    volunteers = sum(1 for p in people if p.group == "volunteer")
    lines = [
        "Trail Magic Challenge prize drawing",
        f'Seed phrase: "{tidy_phrase(phrase)}"',
        f"Drawn from: {source} (SHA-256 {sha256})",
        f"  {len(people)} people: {crowners} Triple Crowners and {len(people) - crowners} at Trail Legs; "
        f"{volunteers} volunteers and {len(people) - volunteers} staff",
        f"Python {platform.python_version()}; random.Random seeded with the phrase (version=2), using only random()",
        f"To check it: {rerun}",
    ]
    for d in drawings:
        lines.append("")
        lines.append(f"{d.title}: {d.prizes} to draw from {len(d.eligible)} {d.pool}")
        if not d.winners:
            lines.append("  nobody to draw" if d.prizes else "  none offered")
        for i, person in enumerate(d.winners, start=1):
            lines.append(f"  {i}. {person.name} ({person.vid})")
        if len(d.winners) < d.prizes:
            lines.append(f"  {d.prizes - len(d.winners)} not awarded: fewer people eligible than prizes")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("csv", type=Path, help="the Drawing tab, saved as CSV")
    parser.add_argument("--seed", required=True, help="the phrase announced before the draw")
    parser.add_argument("--grand", type=int, default=GRAND_PRIZES, help=f"grand prizes (default {GRAND_PRIZES})")
    parser.add_argument("--volunteer-prizes", type=int, default=VOLUNTEER_PRIZES, help=f"default {VOLUNTEER_PRIZES}")
    parser.add_argument("--staff-prizes", type=int, default=STAFF_PRIZES, help=f"default {STAFF_PRIZES}")
    parser.add_argument(
        "--grand-from",
        choices=("everyone", "volunteers"),
        default="everyone",
        help="who can win a grand prize: every Triple Crowner (default), or only volunteers",
    )
    args = parser.parse_args(argv)

    try:
        raw = args.csv.read_bytes()
        people = read_people(raw.decode("utf-8-sig"))
        drawings = draw(
            people,
            args.seed,
            grand=args.grand,
            volunteer=args.volunteer_prizes,
            staff=args.staff_prizes,
            grand_from=args.grand_from,
        )
    except (OSError, UnicodeDecodeError, DrawingError) as err:
        print(f"draw: {err}", file=sys.stderr)
        return 1

    rerun = f"python tools/draw.py {shlex.quote(str(args.csv))} --seed {shlex.quote(tidy_phrase(args.seed))}"
    defaults = (GRAND_PRIZES, VOLUNTEER_PRIZES, STAFF_PRIZES, "everyone")
    if (args.grand, args.volunteer_prizes, args.staff_prizes, args.grand_from) != defaults:
        rerun += (
            f" --grand {args.grand} --volunteer-prizes {args.volunteer_prizes} --staff-prizes {args.staff_prizes}"
            f" --grand-from {args.grand_from}"
        )
    sys.stdout.write(report(drawings, args.seed, str(args.csv), hashlib.sha256(raw).hexdigest(), people, rerun))
    return 0


if __name__ == "__main__":
    sys.exit(main())
