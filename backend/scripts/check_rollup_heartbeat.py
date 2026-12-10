"""Say whether the usage rollup's heartbeat is fresh, from outside the rollup's own workflow (#2024).

    DATABASE_URL=... python scripts/check_rollup_heartbeat.py --github-output "$GITHUB_OUTPUT"

`POST /usage-events` turns every batch away as `paused` once the newest
`analytics_months.computed_at` is older than `analytics_rollup_stale_days`,
and so does the paid support count (`rollup_paused`). analytics-rollup.yml
reports its own runs to its tracking issue, so a rollup that runs and fails
is seen. **A rollup whose schedule stops is not:** no run, no report, and
three days later collection pauses with nobody told (#2024).

So this asks the same question from somewhere else: schema-drift.yml's
production job, which reads production's database every day already. It uses
the intake's own rule - `ROLLUP_RAN_AT_SQL` and `heartbeat_stale` from
app/core/analytics_rollup.py - rather than a copy, so "the monitor says
paused" and "the route answers paused" cannot drift apart. The alarm rings
when collection has already paused, not before: that is the rule the issue
asked for. Ringing earlier would need a second threshold nobody has chosen.

Four answers, written to `--github-output` as `state=`:

    fresh       the heartbeat is newer than `analytics_rollup_stale_days`
    stale       it is older: collection is paused right now
    never       no month has ever been rolled up: collection has never run
    unreadable  the query failed - no `analytics_months` table (a database
                behind the migration that made it, #2022) or no connection

`ran_at=` carries the heartbeat as an ISO timestamp when there is one. That is
when the job last ran, and nothing about traffic, so it may be printed in a
public log. A database error's text may not - it can end in bound values -
so `unreadable` prints the error's class name only (`describe_failure`).

Exits 0 on all four. The tracking issue is the alarm, as for every monitor
here; a red X on schema-drift.yml means its own finding, and this must not
borrow it.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app.config import settings  # noqa: E402
from app.core.analytics_rollup import ROLLUP_RAN_AT_SQL, heartbeat_stale  # noqa: E402
from app.core.logs import describe_failure  # noqa: E402
from app.core.time import utc_now  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402

FRESH = "fresh"
STALE = "stale"
NEVER = "never"
UNREADABLE = "unreadable"


def verdict(ran_at: datetime | None, now: datetime) -> str:
    """Which of the four answers a heartbeat gives. `unreadable` is main()'s, since it has no heartbeat."""
    if ran_at is None:
        return NEVER
    return STALE if heartbeat_stale(ran_at, now) else FRESH


def read_heartbeat() -> datetime | None:
    with SessionLocal() as db:
        return db.execute(text(ROLLUP_RAN_AT_SQL)).scalar()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--github-output", type=Path, default=None, help="Append state= and ran_at= to this file.")
    args = parser.parse_args(argv)

    ran_at: datetime | None = None
    try:
        ran_at = read_heartbeat()
    except Exception as failure:
        # Caught rather than left to print its traceback: this log is public.
        state = UNREADABLE
        print(f"The rollup's heartbeat could not be read: {describe_failure(failure)}.")
    else:
        state = verdict(ran_at, utc_now())
        limit = settings.analytics_rollup_stale_days
        if state == NEVER:
            print("No month has ever been rolled up, so POST /usage-events answers every batch `paused`.")
        elif state == STALE:
            print(
                f"The rollup last ran at {ran_at.isoformat()}, more than {limit} days ago, "
                "so POST /usage-events answers every batch `paused`."
            )
        else:
            print(f"The rollup last ran at {ran_at.isoformat()}, inside the {limit}-day limit.")

    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8") as output:
            output.write(f"state={state}\n")
            output.write(f"ran_at={ran_at.isoformat() if ran_at else ''}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
