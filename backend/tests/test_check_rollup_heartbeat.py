"""The rollup heartbeat monitor (#2024, scripts/check_rollup_heartbeat.py).

It must agree with the intake: the moment `POST /usage-events` starts
answering `paused` is the moment this reads `stale`, and not a day either
side. And what it prints lands in a public Actions log, so a database
error's text never does.
"""

import importlib.util
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.config import settings
from app.core.time import utc_now
from app.models.analytics import AnalyticsMonth, MonthStatus

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_rollup_heartbeat.py"


@pytest.fixture()
def script(db_session, monkeypatch):
    spec = importlib.util.spec_from_file_location("check_rollup_heartbeat", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    @contextmanager
    def session():
        yield db_session

    monkeypatch.setattr(module, "SessionLocal", session)
    return module


def _rolled_up(db_session, computed_at):
    db_session.add(
        AnalyticsMonth(month=date(2026, 11, 1), status=MonthStatus.provisional, definition_version=1, computed_at=computed_at)
    )
    db_session.commit()


def _outputs(path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text().splitlines())


def test_a_database_no_rollup_has_written_to_reads_never(script, tmp_path, capsys):
    output = tmp_path / "out"

    assert script.main(["--github-output", str(output)]) == 0

    assert _outputs(output) == {"state": "never", "ran_at": ""}
    assert "paused" in capsys.readouterr().out


def test_a_heartbeat_inside_the_limit_reads_fresh(script, db_session, tmp_path):
    ran_at = utc_now().replace(microsecond=0) - timedelta(days=settings.analytics_rollup_stale_days, minutes=-5)
    _rolled_up(db_session, ran_at)
    output = tmp_path / "out"

    script.main(["--github-output", str(output)])

    assert _outputs(output) == {"state": "fresh", "ran_at": ran_at.isoformat()}


def test_a_heartbeat_past_the_limit_reads_stale(script, db_session, tmp_path, capsys):
    ran_at = utc_now().replace(microsecond=0) - timedelta(days=settings.analytics_rollup_stale_days, minutes=5)
    _rolled_up(db_session, ran_at)
    output = tmp_path / "out"

    assert script.main(["--github-output", str(output)]) == 0

    assert _outputs(output)["state"] == "stale"
    assert "paused" in capsys.readouterr().out


def test_the_monitor_and_the_intake_agree_on_both_sides_of_the_limit(script):
    """`stale` is `heartbeat_stale`, the rule `rollup_paused` and the route
    apply, so the alarm and the pause cannot ring on different days."""
    from app.core.analytics_rollup import heartbeat_stale

    now = utc_now()
    limit = timedelta(days=settings.analytics_rollup_stale_days)
    for ran_at in (now - limit - timedelta(seconds=1), now - limit + timedelta(seconds=1), None):
        paused = heartbeat_stale(ran_at, now)
        assert (script.verdict(ran_at, now) in {"stale", "never"}) is paused


def test_an_unreadable_database_says_so_without_the_error_text(script, monkeypatch, tmp_path, capsys):
    """A database error's text can end in the values bound to the statement,
    and this log is public. The class name is what an operator needs."""

    def refuse():
        raise RuntimeError("password=hunter2 relation analytics_months does not exist")

    monkeypatch.setattr(script, "read_heartbeat", refuse)
    output = tmp_path / "out"

    assert script.main(["--github-output", str(output)]) == 0

    assert _outputs(output) == {"state": "unreadable", "ran_at": ""}
    printed = capsys.readouterr()
    assert "RuntimeError" in printed.out
    assert "hunter2" not in printed.out + printed.err
