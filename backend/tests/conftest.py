"""Shared pytest fixtures.

Each test gets a clean-schema engine, plus a FastAPI TestClient wired to use
that same engine via a dependency override. Nothing here talks to a real
network - a local Postgres is not the network, and is the only thing these
fixtures connect to.

That database is Postgres everywhere: locally (via
`backend/scripts/local-postgres.sh`) and in CI (a `postgres:16` service
container, see ../.github/workflows/backend-tests.yml). The engine the suite
runs against is the engine production runs on, so a passing run means
something about Supabase's Postgres rather than about a local stand-in.

It is one shared database per *worker* rather than a fresh one per test, so
isolation comes from dropping every table the test created before the next
test starts (see `_reset_schema` below). Serially that is one database for
the whole run; under `pytest -n` it is one each, for the reason
`_worker_database_url` gives.
"""

import os

# app.config.Settings requires SUPABASE_URL (no default - see app/config.py) so
# a missing one fails loudly in any real environment. SUPABASE_JWT_SECRET and
# SUPABASE_ANON_KEY default to empty, which switches off what reads them:
# HS256 tokens, which tests/tokens.py signs, the console embed's own tokens
# (app/core/console_tokens.py), and the call that asks Supabase for a GitHub
# login. setdefault here supplies harmless placeholders for all
# three - only if the real environment hasn't already set them - so `pytest`
# needs no live Supabase credentials. This must run before the `from app...`
# imports below, which is why it's at the top of this file ahead of them.
os.environ.setdefault("SUPABASE_JWT_SECRET", "test-only-placeholder-secret")
os.environ.setdefault("SUPABASE_URL", "https://test-only-placeholder.supabase.co")
os.environ.setdefault("SUPABASE_ANON_KEY", "test-only-placeholder-anon-key")

# The suite gets its own database, never the dev one app/config.py defaults
# to: `_reset_schema` below drops every table it finds, and pointing that at a
# database someone was working in would be a nasty way to find that out. Same
# setdefault posture as above - CI exports DATABASE_URL for its service
# container and that always wins.
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://ourhike:ourhike@localhost:5432/ourhike_test")

import jwt  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import MetaData, create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.exc import ProgrammingError  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402


def _worker_database_url(url: str, worker: str) -> str:
    """`url` with the running xdist worker's name appended to the database.

    The isolation model in this file's docstring is "drop every table between
    tests", and that is only safe while one process is doing it. Point four
    `pytest -n` workers at one database and they drop each other's tables
    mid-test: measured here, that is not a handful of failures but a
    deadlock - workers block on locks held by tables another worker is in the
    middle of dropping, and a run that takes 60s serially took 1785s before
    it was killed.

    So parallelism is bought with a database per worker rather than by
    weakening the isolation. Each worker still runs its own tests serially
    against its own database, which is exactly the model that was there
    before - `gw0` simply cannot see `gw1`'s tables to drop them.
    """
    parsed = make_url(url)
    return parsed.set(database=f"{parsed.database}_{worker}").render_as_string(hide_password=False)


def _require_disposable_database(url: str) -> None:
    """Refuse to run unless the database this suite is about to wipe is named `*_test`.

    `_reset_schema` below drops every table in whatever database `url` names,
    before and after each test. The test database differs from the dev default
    (app/config.py) by four characters, so one stray `export DATABASE_URL` is
    the whole distance between "ran the suite" and "dropped every table in
    `ourhike_dev`" (#320). The naming convention is the only thing that marks
    a database as disposable, so it is the thing this checks.

    Runs against the URL as configured, before `_worker_database_url` appends
    any `_gw<N>` suffix - so the rule stays "the database you point the suite
    at ends in `_test`", for serial and parallel runs alike.
    """
    database = make_url(url).database or ""
    if not database.endswith("_test"):
        raise RuntimeError(
            "Refusing to run the backend test suite against database "
            f"{database!r}: the suite drops every table in the database "
            "DATABASE_URL names, before and after each test, so it only runs "
            "against a database whose name ends in '_test'. Set DATABASE_URL "
            "to a disposable test database, e.g. "
            "postgresql+psycopg://ourhike:ourhike@localhost:5432/ourhike_test "
            "(backend/scripts/local-postgres.sh creates that one), or unset it "
            "to use that default."
        )


def _ensure_database(url: str) -> None:
    """Create `url`'s database if it is not there yet.

    `scripts/local-postgres.sh` creates `ourhike_test`; it cannot create the
    per-worker ones because how many there are is decided by the `-n` on the
    command line. Creating them here keeps that script's contract intact and
    means a parallel run needs no setup step of its own.

    CREATE DATABASE has no IF NOT EXISTS, and two workers racing on the same
    name is the normal case rather than an edge one, so the duplicate is
    caught instead of tested for.
    """
    parsed = make_url(url)
    admin = create_engine(parsed.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            already_there = connection.execute(
                text("select 1 from pg_database where datname = :name"), {"name": parsed.database}
            ).scalar()
            if not already_there:
                try:
                    connection.execute(text(f'create database "{parsed.database}"'))
                except ProgrammingError:
                    # Another worker got there between the check and the
                    # create. Its database is as good as this one would be.
                    pass
    finally:
        admin.dispose()


# Before anything connects, and before the worker rewrite below - the guard
# checks the name as configured, and the rewrite only ever appends to a name
# that has already passed it.
_require_disposable_database(os.environ["DATABASE_URL"])

# Before `from app.config import settings` below, because that reads
# DATABASE_URL once at import and every other reader in the codebase - the
# module-level engine in app/db/session.py, alembic/env.py, and the tests that
# call `settings.database_url` directly - goes through that one object. Setting
# the variable is therefore the whole change; nothing else has to learn about
# workers.
_XDIST_WORKER = os.environ.get("PYTEST_XDIST_WORKER")
if _XDIST_WORKER:
    os.environ["DATABASE_URL"] = _worker_database_url(os.environ["DATABASE_URL"], _XDIST_WORKER)
    _ensure_database(os.environ["DATABASE_URL"])

from app.config import settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402


def _reset_schema(engine) -> None:
    """Drop every table currently in the database.

    Covers both app.db.base's Base.metadata and any throwaway tables a test
    defined directly on its own declarative base (see
    tests/test_db_session.py) - reflecting the live schema rather than
    trusting a fixed metadata object catches both.
    """
    live_metadata = MetaData()
    live_metadata.reflect(bind=engine)
    live_metadata.drop_all(bind=engine)


@pytest.fixture()
def db_engine():
    """A clean-schema engine per test, against DATABASE_URL's Postgres.

    Built up and torn down around every test rather than shared, because the
    database itself is shared: one local (or CI) Postgres serves the whole
    run, so a test that left tables behind would be the next test's starting
    state. The teardown drops what the setup created, in both directions of
    that trade.

    A connection failure here is almost always "no local Postgres running" -
    `backend/scripts/local-postgres.sh` is the fix, and README.md's Setup
    section says so.
    """
    engine = create_engine(settings.database_url)
    # Ahead of create_all rather than only afterward: a previous run that died
    # mid-test (or a Ctrl-C) leaves tables behind, and create_all would then
    # quietly reuse a schema this test never built.
    _reset_schema(engine)
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        _reset_schema(engine)
        engine.dispose()


@pytest.fixture(autouse=True)
def _supabase_identities_from_the_test_token(monkeypatch):
    """Stands in for Supabase's `GET /auth/v1/user` (#1765): answers with the
    GitHub identity `make_token(github_login=...)` recorded as the provider's
    own, ignoring `user_metadata`, which the real endpoint's identities do not
    read from. A test that wants the call to fail patches the seam itself."""

    def identities(token):
        app_metadata = jwt.decode(token, options={"verify_signature": False}).get("app_metadata") or {}
        login = app_metadata.get("test_identity")
        return [{"provider": "github", "identity_data": {"user_name": login}}] if login else []

    monkeypatch.setattr("app.core.auth.fetch_supabase_identities", identities)


@pytest.fixture(autouse=True)
def _database_size_pinned_to_nothing(request, monkeypatch):
    """`database_near_quota` reads every database on the server, as Supabase's
    quota does (app/core/analytics_storage.py), and the server under these
    tests holds others - a developer's own, each xdist worker's. Measured
    2026-10-27 in a web session: 357 MB, which is past four-fifths of the
    500 MB quota before a test has written a row. Pinned to nothing, so the
    warning fires only in a test that sets the size itself; a test marked
    `real_database_size` reads the server as it is."""
    if request.node.get_closest_marker("real_database_size") is None:
        monkeypatch.setattr("app.core.analytics_storage.database_bytes", lambda db: 0)


@pytest.fixture()
def db_session(db_engine):
    """A SQLAlchemy session bound to the per-test engine."""
    testing_session_local = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)
    session = testing_session_local()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db_engine):
    """A FastAPI TestClient with `get_db` overridden to use the test engine.

    Each request gets its own session (matching the real `get_db`'s
    per-request lifecycle), all bound to the same per-test engine.
    """
    testing_session_local = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)

    def override_get_db():
        session: Session = testing_session_local()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


#: The bucket `photo_bucket` makes, for a test that lists what landed in it.
PHOTO_BUCKET = "ourhike-test"


@pytest.fixture()
def photo_bucket(monkeypatch):
    """A configured, empty R2 bucket with uploads on, doubled in-process by moto.

    One copy for the survey's photo tests (#1986 — Observation photos use
    the report pipeline with a key of their own and no table), which had
    been about to add the fifth and sixth copies of the fixture
    test_poi_photos.py started. The older copies in the report, note and
    waypoint photo tests are left as they are; moving them is a separate
    change. moto and boto3 are imported here, not at the top, so tests that
    never touch a bucket do not pay for them.
    """
    import boto3
    from moto import mock_aws

    with mock_aws():
        monkeypatch.setattr(settings, "r2_photo_endpoint_url", "https://s3.amazonaws.com")
        monkeypatch.setattr(settings, "r2_photo_bucket", PHOTO_BUCKET)
        monkeypatch.setattr(settings, "r2_photo_access_key_id", "test-key")
        monkeypatch.setattr(settings, "r2_photo_secret_access_key", "test-secret")
        monkeypatch.setattr(settings, "r2_photo_write_enabled", True)
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=PHOTO_BUCKET)
        yield s3
