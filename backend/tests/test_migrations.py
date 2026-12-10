"""The migrations actually run, against the database they target.

tests/test_migration_rls.py opens by noting that "migrations are the one
part of this backend nothing else exercises" - the suite builds its schema
with `Base.metadata.create_all`, so no test had ever run one. That was true
while local dev ran on an embedded database that could not execute this
revision's `ALTER TABLE ... ENABLE ROW LEVEL SECURITY` at all. It is not
true any more: the test database is Postgres now (see conftest.py), so the
migration chain can simply be run.

What that buys, beyond the pure-function checks in test_migration_rls.py:
`rls_statements` returning the right strings is not the same claim as
Postgres accepting them, and `upgrade()` emitting DDL is not the same claim
as the DDL leaving row-level security switched on. This asserts the state of
the real database afterward, read back out of `pg_class`.

These tests deliberately do not use the `db_engine` fixture - the whole
point is to build the schema the way a deploy does, not the way the rest of
the suite does.
"""

from pathlib import Path

import pytest
import sqlalchemy
from alembic.config import Config
from alembic.script import ScriptDirectory

from alembic import command
from app.config import settings
from app.db.base import Base
from tests.conftest import _reset_schema

BACKEND_DIR = Path(__file__).resolve().parents[1]

RLS_QUERY = sqlalchemy.text(
    "select relname, relrowsecurity, relforcerowsecurity "
    "from pg_class "
    "where relnamespace = 'public'::regnamespace and relkind = 'r'"
)


def _alembic_config() -> Config:
    """Alembic's own config, resolved absolutely.

    `alembic/env.py` already overrides `sqlalchemy.url` from
    `app.config.settings` - the same single source of truth the app uses -
    so nothing here has to say which database to run against, and nothing
    here can disagree with the app about it.

    The paths are made absolute because the ini's `script_location` is
    relative to the working directory Alembic is normally invoked from
    (backend/), and pytest can be invoked from anywhere.
    """
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


VERSION_TABLE = "alembic_version"


def _public_tables(engine) -> dict[str, tuple[bool, bool]]:
    """Every ordinary table in `public`, with its RLS flags.

    `alembic_version` is dropped here because it is Alembic's, not this
    schema's - the tests below are about the tables the revisions create,
    and the version table's own lifecycle is Alembic's business.

    That exclusion used to mean nothing checked its RLS at all, which is a
    different claim and was wrong: PostgREST serves every table in `public`
    to anyone holding the anon key, and does not care which tool created
    them. Supabase's advisors found it on UA within minutes of the first
    real migration. `test_the_version_table_is_locked_too` is the assertion
    that gap needed, and revision e5b2f7c1a903 is the fix.
    """
    with engine.connect() as connection:
        rows = connection.execute(RLS_QUERY).all()
    return {name: (rls, force) for name, rls, force in rows if name != VERSION_TABLE}


def _version_table_flags(engine) -> tuple[bool, bool] | None:
    with engine.connect() as connection:
        rows = connection.execute(RLS_QUERY).all()
    for name, rls, force in rows:
        if name == VERSION_TABLE:
            return rls, force
    return None


@pytest.fixture()
def migration_engine():
    """A connection to the test database, with the schema torn down around it.

    Both directions matter. Before: the rest of the suite leaves the database
    empty, but a run interrupted mid-test does not, and `upgrade head` onto a
    half-built schema fails in a way that has nothing to do with the
    migration. After: whatever revision the test left applied is undone, so
    the next test starts from the empty database every other fixture assumes.

    `_reset_schema` reflects the live schema rather than working from
    `Base.metadata`, which is what makes it drop Alembic's own
    `alembic_version` table too - the one table these tests create that the
    models know nothing about.
    """
    engine = sqlalchemy.create_engine(settings.database_url)
    _reset_schema(engine)
    try:
        yield engine
    finally:
        _reset_schema(engine)
        engine.dispose()


def test_the_revision_chain_has_one_head():
    """`alembic upgrade head` refuses to run against two heads, and `main`
    carried two for 25 minutes on 2026-11-02: **#1936 — Move each closed
    month's unlinked usage rows to Parquet in a private R2 bucket, nightly
    before the rollup** (8f6794da722d) merged at 20:37 and **#1927 — Keep who
    wrote an org's row in clubs.maintainer_written, which account deletion
    cannot null** (c3a9e5d27f18) at 20:40, each revising 897b71ad5fff, until
    **#1950 — Re-point clubs.maintainer_written's migration onto the usage
    archive's, so main has one Alembic head again** landed at 21:05 (times
    -05:00, `git log --first-parent main`; the issue was #1945 — main has two
    Alembic heads since #1927 merged after #1936, so migrate.yml cannot give
    UA clubs.maintainer_written). migrate.yml's UA run on that push would have
    failed at `upgrade head`.

    This goes red on the first run that sees both heads: `main`'s post-merge
    run, or a pull request's or merge-queue entry's run that starts after the
    other head has landed. backend-tests.yml runs on `pull_request`, whose
    checkout is the branch merged into `main` as `main` stood when the run
    started, and on `merge_group`. On 2026-11-02 neither pull request's run
    could: each one's last Backend tests run started on 2026-10-29, days
    before either merged (the Actions API, read 2026-11-04), so `main`'s run
    was the first. migrate.yml runs only on a push touching alembic/versions,
    and this test names the two heads where Alembic says only "Multiple head
    revisions are present".
    Checked to have teeth with a throwaway revision beside the head
    (2026-11-04: red with it, green without). Needs no database: the heads
    are read from the files in alembic/versions.
    """
    heads = ScriptDirectory.from_config(_alembic_config()).get_heads()

    assert len(heads) == 1, (
        f"alembic/versions declares {len(heads)} heads, {sorted(heads)}: two branches revised the same parent, "
        "and `alembic upgrade head` refuses to choose. Re-point the newer one onto the other, as "
        "#1950 — Re-point clubs.maintainer_written's migration onto the usage archive's, so main has one Alembic head "
        "again - did."
    )


def test_upgrade_head_builds_the_schema_with_rls_on(migration_engine):
    command.upgrade(_alembic_config(), "head")

    tables = _public_tables(migration_engine)

    assert set(tables) == set(Base.metadata.tables), (
        "The migrations and the models disagree about which tables exist. "
        "`alembic revision --autogenerate` is the fix, not editing this test."
    )
    for table, (rls_enabled, rls_forced) in sorted(tables.items()):
        # Enabled, and specifically NOT forced: forcing applies RLS to the
        # table owner, which is the role the backend connects as, and would
        # break every endpoint at once while looking like a tightening.
        # test_migration_rls.py asserts the word never appears in the DDL;
        # this asserts the database ended up in that state.
        assert rls_enabled, f"{table} was created without row level security"
        assert not rls_forced, f"{table} has FORCE row level security"


def test_the_version_table_is_locked_too(migration_engine):
    """The eighth table, and the one nothing was asserting about.

    `alembic_version` is created by Alembic rather than by any revision
    here, which is why it sat outside `_public_tables` and outside
    `supabase_keepalive.py`'s sweep of the seven. PostgREST exposes it
    regardless. Reading it leaks only which revision is deployed; writing it
    is the real hazard - change the row and the next `upgrade head` re-runs
    or skips migrations, delete it and the database reads as EMPTY and an
    upgrade tries to create tables that already exist.

    Not forced, for a reason sharper here than anywhere else: forcing
    applies RLS to the owner, which is what Alembic connects as, and would
    lock it out of its own bookkeeping - breaking every future migration.
    """
    command.upgrade(_alembic_config(), "head")

    flags = _version_table_flags(migration_engine)

    assert flags is not None, f"{VERSION_TABLE} does not exist after upgrade head - has Alembic renamed it?"
    rls_enabled, rls_forced = flags
    assert rls_enabled, (
        f"{VERSION_TABLE} was left without row level security, so anyone holding the anon key can read and rewrite "
        f"the revision pointer over PostgREST. Revision e5b2f7c1a903 is what locks it."
    )
    assert not rls_forced, f"{VERSION_TABLE} has FORCE row level security, which locks Alembic out of its own table"


def test_migrations_still_run_against_the_locked_version_table(migration_engine):
    """The risk the lock introduces, exercised rather than reasoned about.

    RLS on the table Alembic uses to know where it is would be a poor place
    to be wrong: every future migration fails at once. It is safe because
    RLS does not apply to a table's owner and Alembic connects as the owner
    - but that is an argument, and this is a second `upgrade head` against a
    database whose version table is already locked, which is the thing the
    argument claims works.
    """
    command.upgrade(_alembic_config(), "head")
    assert _version_table_flags(migration_engine)[0], "precondition: the lock is on"

    command.upgrade(_alembic_config(), "head")  # a no-op that still reads and writes alembic_version

    command.downgrade(_alembic_config(), "base")
    assert _public_tables(migration_engine) == {}


def test_downgrade_base_removes_everything_it_created(migration_engine):
    command.upgrade(_alembic_config(), "head")
    assert _public_tables(migration_engine)  # precondition, not the assertion

    command.downgrade(_alembic_config(), "base")

    assert _public_tables(migration_engine) == {}


def test_the_models_match_the_migrations(migration_engine):
    """No pending autogenerate diff - `alembic check`, as a test.

    A model changed without a matching revision is the failure this catches,
    and it is one that otherwise surfaces at deploy time as a column the
    application queries and the database does not have.
    """
    command.upgrade(_alembic_config(), "head")

    # `alembic check` exits non-zero by raising AutogenerateDiffsDetected,
    # whose message lists the diffs - which is exactly the failure message
    # this test wants, so it is left to propagate rather than caught and
    # re-raised as something less informative.
    command.check(_alembic_config())


def test_the_flag_constraint_revision_collapses_duplicates_keeping_the_earliest(migration_engine):
    """b1e4c7a9d2f6 (#1545) cannot add `uq_note_flags_note_flagger` over rows
    that already violate it, so it deletes the later of each duplicate pair
    first. Staged by upgrading to the revision before it, planting a pair
    and a bystander, and upgrading the rest of the way - the operation a
    deploy performs on a database that has been taking flags for weeks.

    The downgrade is exercised too, because tests/test_migration_expand_contract.py
    pairs columns and tables and knows nothing about constraints: a
    `drop_constraint` forgotten here would roll back cleanly to base and
    leave the constraint behind on a one-revision rollback.
    """
    config = _alembic_config()
    command.upgrade(config, "c9d1a7f48b62")
    with migration_engine.begin() as connection:
        connection.execute(
            sqlalchemy.text(
                "insert into profiles (id, role, created_at) values ('flagger', 'hiker', now()), ('other', 'hiker', now())"
            )
        )
        connection.execute(
            sqlalchemy.text(
                "insert into field_notes (id, reporter_id, observed_at, posted_at, reporter_type) "
                "values ('note', 'other', now(), now(), 'thru')"
            )
        )
        connection.execute(
            sqlalchemy.text(
                "insert into note_flags (id, note_id, flagged_by, reason, created_at) values "
                "('later', 'note', 'flagger', 'second tap', now()), "
                "('earlier', 'note', 'flagger', 'first tap', now() - interval '1 minute'), "
                "('bystander', 'note', 'other', null, now())"
            )
        )

    command.upgrade(config, "head")

    with migration_engine.connect() as connection:
        kept = connection.execute(sqlalchemy.text("select id from note_flags order by id")).scalars().all()
        constraints = (
            connection.execute(sqlalchemy.text("select conname from pg_constraint where conname = 'uq_note_flags_note_flagger'"))
            .scalars()
            .all()
        )
    assert kept == ["bystander", "earlier"], "the first tap is the one that put the note in the queue"
    assert constraints == ["uq_note_flags_note_flagger"]

    command.downgrade(config, "c9d1a7f48b62")

    with migration_engine.connect() as connection:
        constraints = (
            connection.execute(sqlalchemy.text("select conname from pg_constraint where conname = 'uq_note_flags_note_flagger'"))
            .scalars()
            .all()
        )
    assert constraints == []


def test_the_slug_backfill_suffixes_two_names_that_share_one_slug(migration_engine):
    """d1c4f8a06b93 backfills `clubs.slug` and then builds the unique
    `ix_clubs_slug` over it, so any two rows the backfill gives the same slug
    fail the whole upgrade. Its collision test used to compare `lower(name)`,
    which calls "Ramapo Trail Conf." and "Ramapo Trail Conf" different while
    the slug rule turns both into `ramapo-trail-conf` - found in the v1.3.2
    release review, where this exact pair failed `upgrade head`.
    """
    config = _alembic_config()
    command.upgrade(config, "d2f5a8c17b64")
    with migration_engine.begin() as connection:
        connection.execute(
            sqlalchemy.text(
                "insert into clubs (id, name) values "
                "('aaaaaaaa-1', 'Ramapo Trail Conf.'), "
                "('bbbbbbbb-2', 'Ramapo Trail Conf'), "
                "('cccccccc-3', 'Solo Club')"
            )
        )

    command.upgrade(config, "head")

    with migration_engine.connect() as connection:
        slugs = dict(connection.execute(sqlalchemy.text("select id, slug from clubs")).tuples().all())
    assert slugs == {
        "aaaaaaaa-1": "ramapo-trail-conf-aaaaaaaa",
        "bbbbbbbb-2": "ramapo-trail-conf-bbbbbbbb",
        "cccccccc-3": "solo-club",
    }


def test_the_challenge_entry_backfill_names_the_owner_and_freezes_the_tags(migration_engine):
    """d922b35687d9 adds `club_id`, `hand_item_ids` and `untagged_item_ids` to
    entries 8944239ee32a had already been taking on UA, and backfills them:
    the club owning the id now, and the tags as the old live CSV would have
    read them at this moment. An entry whose id no club owns keeps a NULL
    club - downloadable by nobody, as before - and still gets its tag lists.

    Staged as a deploy meets it: upgrade to the revision before, plant the
    rows, upgrade the rest of the way. Then down again, because
    test_migration_expand_contract.py pairs columns but not the foreign key
    or the index.
    """
    config = _alembic_config()
    command.upgrade(config, "8944239ee32a")
    with migration_engine.begin() as connection:
        connection.execute(
            sqlalchemy.text(
                "insert into profiles (id, role, created_at) values ('hiker', 'hiker', now()), ('other', 'hiker', now())"
            )
        )
        connection.execute(sqlalchemy.text("insert into clubs (id, name, slug) values ('club-1', 'Club One', 'club-one')"))
        connection.execute(
            sqlalchemy.text(
                "insert into club_challenges (challenge_id, club_id, definition, takes_entries, updated_at) "
                "values ('club-one-list', 'club-1', '{}', true, now())"
            )
        )
        connection.execute(
            sqlalchemy.text(
                "insert into challenge_tags (id, user_id, challenge_id, item_id, how, authored_at, received_at) values "
                "('t1', 'hiker', 'club-one-list', 'walked', 'gps', now(), now()), "
                "('t2', 'hiker', 'club-one-list', 'pressed', 'hand', now(), now()), "
                "('t3', 'other', 'club-one-list', 'never', 'hand', now(), now())"
            )
        )
        connection.execute(
            sqlalchemy.text(
                "insert into challenge_entries "
                "(id, user_id, challenge_id, name, item_ids, finished_only, consented_at, sent_at) values "
                "('owned', 'hiker', 'club-one-list', 'Jo', '[\"walked\", \"pressed\", \"never\"]', false, now(), now()), "
                "('orphan', 'other', 'nobody-list', 'Al', '[\"x\"]', false, now(), now())"
            )
        )

    command.upgrade(config, "d922b35687d9")

    with migration_engine.connect() as connection:
        rows = {
            row.id: row
            for row in connection.execute(
                sqlalchemy.text("select id, club_id, hand_item_ids, untagged_item_ids from challenge_entries")
            ).all()
        }
    assert rows["owned"].club_id == "club-1"
    assert rows["owned"].hand_item_ids == ["pressed"]
    # 'never' is another hiker's tag, so this hiker sent none for it.
    assert rows["owned"].untagged_item_ids == ["never"]
    assert rows["orphan"].club_id is None
    assert rows["orphan"].untagged_item_ids == ["x"]

    command.downgrade(config, "8944239ee32a")

    with migration_engine.connect() as connection:
        columns = {
            name
            for (name,) in connection.execute(
                sqlalchemy.text("select column_name from information_schema.columns where table_name = 'challenge_entries'")
            ).all()
        }
        foreign_keys = (
            connection.execute(
                sqlalchemy.text("select conname from pg_constraint where conname = 'fk_challenge_entries_club_id_clubs'")
            )
            .scalars()
            .all()
        )
    assert {"club_id", "hand_item_ids", "untagged_item_ids"}.isdisjoint(columns)
    assert foreign_keys == []


def test_the_maintainer_written_backfill_marks_only_rows_no_person_wrote(migration_engine):
    """c3a9e5d27f18 adds `clubs.maintainer_written` and fills it once (#1913 -
    Deleting the registrant's account turns a self-registered organization
    into a maintainer-written one, and lets an accomplice keep an admin seat).
    `created_by IS NULL` alone is what account deletion fakes, so the rows a
    deleted account left behind - a registration claimed or held, a
    nomination - must come out false, and only a maintainer's row true. Rows
    after the upgrade default to false, which a maintainer's path has to
    change."""
    config = _alembic_config()
    command.upgrade(config, "897b71ad5fff")
    with migration_engine.begin() as connection:
        connection.execute(
            sqlalchemy.text(
                "insert into profiles (id, role, created_at) values "
                "('person-1', 'hiker', now()), ('accomplice', 'hiker', now()), ('nominator', 'hiker', now())"
            )
        )
        connection.execute(
            sqlalchemy.text(
                "insert into clubs (id, name, created_by, state) values "
                "('loaded', 'Loaded Club', null, 'unclaimed'), "
                "('registered', 'Registered Club', 'person-1', 'claimed'), "
                # Registrants who deleted their accounts: deletion nulls
                # `created_by` and takes their own seat, not the accomplice's.
                "('claimed-then-deleted', 'Evil Trails', null, 'claimed'), "
                "('held-then-deleted', 'Ramapo', null, 'pending'), "
                "('seated-then-deleted', 'Seated', null, 'unclaimed'), "
                "('nominated-then-deleted', 'Nominated', null, 'unclaimed')"
            )
        )
        connection.execute(
            sqlalchemy.text(
                "insert into club_admins (id, club_id, person_id, is_codeowner, invited_at) values "
                "('seat-1', 'held-then-deleted', 'accomplice', true, now()), "
                "('seat-2', 'seated-then-deleted', 'accomplice', true, now())"
            )
        )
        connection.execute(
            sqlalchemy.text(
                "insert into org_nominations (id, club_id, nominated_by, website, state, proposal_token, "
                "token_expires_at, pages_read, created_at) values "
                "('nom-1', 'nominated-then-deleted', 'nominator', 'https://nominated.example', 'proposed', 'tok-1', "
                "now() + interval '1 day', 0, now())"
            )
        )

    command.upgrade(config, "head")

    with migration_engine.begin() as connection:
        connection.execute(sqlalchemy.text("insert into clubs (id, name) values ('after', 'After the upgrade')"))
        flags = dict(connection.execute(sqlalchemy.text("select id, maintainer_written from clubs")).tuples().all())
    assert flags == {
        "loaded": True,
        "registered": False,
        "claimed-then-deleted": False,
        "held-then-deleted": False,
        "seated-then-deleted": False,
        "nominated-then-deleted": False,
        "after": False,
    }


def test_the_suppression_rekey_collapses_one_inbox_and_keeps_a_complaint_over_an_unsubscribe(migration_engine):
    """a6d3e9f1c482 (#1918, item 8) rekeys `email_suppressions` from the old
    lowercase spelling to `mailbox()`. Staged the way a deploy meets it: rows
    written under the old key, then the rest of the chain.

    Without the rekey a stored `v.ictim+x@gmail.com` would match no lookup at
    all once lookups use the new key - the change would have unsuppressed it.
    Two spellings of one inbox collapse to one row, and a complaint is never
    replaced by an unsubscribe, the one reason a hiker can lift.
    """
    config = _alembic_config()
    command.upgrade(config, "f2b9d4c7e1a3")
    with migration_engine.begin() as connection:
        connection.execute(
            sqlalchemy.text(
                "insert into email_suppressions (address, reason, created_at, note) values "
                "('v.ictim+x@gmail.com', 'unsubscribed', now() - interval '2 days', 'switch'), "
                "('victim@googlemail.com', 'complained', now() - interval '1 day', 'from the provider'), "
                "('maps+a@club.org', 'refused', now() - interval '3 days', 'no thank you'), "
                "('maps+b@club.org', 'bounced', now(), null), "
                "('plain@club.org', 'manual', now(), null)"
            )
        )

    command.upgrade(config, "head")

    with migration_engine.connect() as connection:
        rows = connection.execute(sqlalchemy.text("select address, reason, note from email_suppressions order by address")).all()
    assert [tuple(row) for row in rows] == [
        ("maps@club.org", "refused", "no thank you"),
        ("plain@club.org", "manual", None),
        ("victim@gmail.com", "complained", "from the provider"),
    ]

    command.downgrade(config, "f2b9d4c7e1a3")
    with migration_engine.connect() as connection:
        count = connection.execute(sqlalchemy.text("select count(*) from email_suppressions")).scalar_one()
    assert count == 3, "the downgrade leaves the rekeyed rows: each still suppresses the bare spelling"
