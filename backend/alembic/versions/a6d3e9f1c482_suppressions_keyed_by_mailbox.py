"""suppressions keyed by mailbox

Revision ID: a6d3e9f1c482
Revises: c5e8a2f71b94
Create Date: 2026-12-02 07:30:00.000000

#1918, item 8: a suppression matched one spelling of an address, so after
`victim@gmail.com` complained, `victim+again@gmail.com` and `v.ictim@gmail.com`
were still mailable, though all three reach one inbox. app/core/mail.py now
stores and matches every suppression under `mailbox()`: lowercased, a `+tag`
dropped from the local part, and on gmail.com / googlemail.com the dots
dropped too, with googlemail.com folded onto gmail.com. That function's
docstring is the reasoning, including which way it rounds.

THIS REVISION REKEYS THE ROWS ALREADY STORED, which were written under the
old key (`normalise()`, lowercase only). Without it a row stored as
`v.ictim+x@gmail.com` would match nothing at all once lookups use the new
key - the change would have unsuppressed it. No schema changes.

Two stored spellings can now name one inbox. They collapse to one row,
choosing the way `suppress()` does when a second reason arrives: any reason
beats `unsubscribed` (the one reason a hiker may lift, so it must not stand
in for a complaint), and otherwise the earliest row is kept, since why
somebody first said stop is the more useful fact. Its `note` and
`created_at` travel with it.

`mailbox()` is copied below, not imported: a revision has to keep doing
what it did on the day it was written, whatever app/core/mail.py later says.
tests/test_mail.py holds the two copies to the same answers.

Run so far only against test databases: tests/test_migrations.py runs it over
rows it rewrites, and an empty table is left alone. Nobody has counted rows on
UA or production; mail sending is off in both (`settings.mail_enabled`
defaults to off), so the rows there come from the support email switches, if
any.

RUN IT BEFORE THE CODE THAT READS THE NEW KEY SERVES, and with nothing writing
suppressions. That code looks up `victim@gmail.com` and does not find a row
still stored as `v.ictim@gmail.com`; the code before it has the same trouble
the other way round, once this has run; and a row committed while this is
between its SELECT and its DELETE is lost. All three were reproduced in review
(2026-12-25). None can happen while no backend serves and mail is off.

Revises c5e8a2f71b94, the waypoint-photo key flag, because the two land in one
pull request. Each was written against f2b9d4c7e1a3, and leaving both there
would be two heads. The two touch different tables, so their order does not
matter to either.
"""

from email.utils import parseaddr
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "a6d3e9f1c482"
down_revision: Union[str, Sequence[str], None] = "c5e8a2f71b94"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DOTS_IGNORED = frozenset({"gmail.com", "googlemail.com"})


def mailbox(address: str) -> str:
    """app/core/mail.py's `mailbox()` as of this revision."""
    address = (parseaddr(address or "")[1] or "").strip().lower()
    local, at, domain = address.rpartition("@")
    if not at or not local:
        return address
    local = local.split("+", 1)[0] or local
    if domain in _DOTS_IGNORED:
        local = local.replace(".", "") or local
        domain = "gmail.com"
    return f"{local}@{domain}"


def _keeps(candidate: dict, held: dict) -> bool:
    """Whether `candidate` should be the row for its inbox instead of `held`."""
    if (held["reason"] == "unsubscribed") != (candidate["reason"] == "unsubscribed"):
        return held["reason"] == "unsubscribed"
    return (candidate["created_at"], candidate["address"]) < (held["created_at"], held["address"])


def upgrade() -> None:
    connection = op.get_bind()
    rows = [
        dict(row._mapping)
        for row in connection.execute(sa.text("SELECT address, reason, created_at, note FROM email_suppressions"))
    ]
    chosen: dict[str, dict] = {}
    for row in rows:
        key = mailbox(row["address"])
        if key not in chosen or _keeps(row, chosen[key]):
            chosen[key] = row
    if all(key == row["address"] for key, row in chosen.items()) and len(chosen) == len(rows):
        return
    connection.execute(sa.text("DELETE FROM email_suppressions"))
    if chosen:
        connection.execute(
            sa.text(
                "INSERT INTO email_suppressions (address, reason, created_at, note) "
                "VALUES (:address, :reason, :created_at, :note)"
            ),
            [{**row, "address": key} for key, row in chosen.items()],
        )


def downgrade() -> None:
    # Nothing to undo. A rekeyed row is still a valid suppression under the
    # old lookup - it suppresses the bare inbox spelling - and the tagged or
    # dotted spellings it replaced are not recorded anywhere to restore.
    pass
