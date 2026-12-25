"""Report photos, stored in Cloudflare R2 and keyed by the report they belong to.

See ../../../features/REPORT_A_PROBLEM.md ("v1 is just a note and an optional
photo") and issue #234, which decided R2 over Supabase Storage on **egress**:
R2 does not charge for it, and photos are the payload that makes egress grow.

R2 is not a new vendor here. `pipeline/publish.py` already syncs published
artifacts to it over boto3's S3-compatible API, reading the same four
environment variables and gating writes behind an explicit flag. This reuses
that pattern rather than inventing a second one - including the write gate,
which exists so that a process which should not upload cannot.

WHY THE KEY IS DERIVED FROM THE REPORT ID AND NEVER STORED SEPARATELY

`reports/{report_id}/{n}.jpg`, computed - not a random key written into a
column and looked up. Two stores with no transaction between them drift, and
the derived key is what decides whether that drift is a bookkeeping problem or
a structural one. It answers the two questions that would otherwise need a
database: *which objects belong to this report* (from the id alone) and *does
this object still have a report* (by parsing the key). Reconciliation could be
a set difference between `SELECT id FROM reports` and `ListObjectsV2` - a cron
job rather than a design problem, though nobody has written that job - and a
retry overwrites the same key instead of duplicating it, which matters because
on this trail a request that fails after committing is the normal case rather
than the edge one.

**The direction of truth, stated once so it is not re-litigated per bug: the
report row is authoritative, the R2 object is derived and disposable.** Never
the reverse. A missing object degrades to "no photo". An orphaned object stays
in the bucket until somebody deletes it by hand: no sweep exists to remove it,
which is why an upload refused after its put deletes what it stored
(`discard_refused_upload`).

WHY THE BUCKET IS PRIVATE

The original framing was that report photos are public anyway. That is not
uniformly true and the exceptions are the ones that matter: `bad_hikers` is
`internal_only` and those are photos *of people*; `thanks` is `club_only`; and
even for the six public types a photo is attached at CREATE time, before
moderation, which #229 established is not publicly visible. A public-read
bucket would reopen that hole one layer down.

So objects are written private, and reading them goes through an authorising
path that checks the owning report's own `visibility` and `status` first -
`GET /reports/{id}/photo` in app/routers/reports.py, which answers with a
redirect to a short-lived signed URL rather than the bytes.

There are two spellings of that answer and one check behind them (#385).
`/photo` redirects, for anything that can follow a hop. `/photo/link` returns
the URL as JSON, for the caller that cannot: an `<img>` carries no
`Authorization` header, so an anonymous request gets the public answer - a
404 for the `internal_only` photo, rendering as a broken image the moderation
queue could not tell from a report with no photo. Both go through
`_authorised_photo_url`, because a second copy of the check is a second place
for the rule about photos of people to drift.

WHY A SIGNED URL AND NOT A WORKER, WHICH IS A DEPARTURE FROM #234

#234 specified a Cloudflare Worker in front of the bucket. The property it was
bought for is real - the object is unreachable until something checks the
report - and that property is kept here. What changed is where the check runs,
for one reason: **the check needs the report row, and the report row is in
Postgres behind this backend.** A Worker would have had to either reach the
database from Cloudflare's edge (a new production dependency) or call back to
this backend per image - in which case the backend is in the authorising path
anyway and the Worker is a second runtime, a second deploy, and a second copy
of `_visible_to` written in another language. That rule has drifted once
already when it existed in two places (see the note on `_visible_to`), and it
is the rule that decides whether a photo of a person is readable.

So the check stays in the one place that already holds it, and the bytes still
never pass through this backend: the response is a 302 to a presigned R2 URL,
and R2 serves the object directly. Egress stays free, which is the reason R2
was chosen at all.

**The cost, named rather than discovered later.** A signed URL is a bearer
token for one object: whoever holds it can fetch it until it expires, with no
further check. A Worker re-checking per request would not have that property.
That is why the TTL below is minutes rather than hours, why the redirect is
`no-store` (a cached redirect would outlive both the signature and the
visibility decision behind it), and why this is written down - if the exposure
ever matters more than the second runtime costs, the endpoint's contract does
not change when a Worker replaces the redirect behind it.
"""

from __future__ import annotations

import logging
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.config import settings

logger = logging.getLogger(__name__)

# Where a report's numbering starts. It was numbered from the beginning
# against the day a second photo was allowed - "the alternative, `photo.jpg`,
# would have to be renamed the day a second one is allowed, and every stored
# key with it" - and #1439 is that day.
FIRST_PHOTO_INDEX = 1

# How many photos one report may hold.
#
# @unvalidated. Picked, and nothing measures it. The design's own example is
# "a blowdown is three trunks and one photo rarely shows it", so this is
# double the case it was argued from - which is a reason to think it is not
# too small, and no reason at all to think six is the right number.
#
# It exists because the alternative is unbounded: every photo is a write and
# up to MAX_PHOTO_BYTES of storage against a report nobody has moderated yet,
# and a cap the server does not hold is a cap a client can choose not to have.
#
# What would settle it is what moderators actually look at - whether a report
# with six photos gets read differently from one with three, and whether
# anybody ever hits the ceiling in the field. Neither is answerable from here.
#
# THE REFUSAL IS A SENTENCE, NOT A DEAD CONTROL. Past this the form drops the
# `+` tile and says why (D10); this constant is the server's half of the same
# rule, and it answers 409 with a reason rather than silently keeping five.
MAX_REPORT_PHOTOS = 6

# JPEG only, and it is the client that makes that true: #234 has it downscale
# and strip EXIF before upload, which means re-encoding anyway. Accepting
# whatever a phone produces would put HEIC and 12 MB PNGs in a bucket whose
# whole point is that egress is the cost that grows.
ALLOWED_CONTENT_TYPE = "image/jpeg"

# JPEG's start-of-image marker, plus the first byte of the segment that always
# follows it.
#
# The `Content-Type` header the uploader sends is a claim by the sender about
# the sender's own bytes, and it is not the claim that ends up stored: the
# object is written under a key ending `.jpg` with `ContentType: image/jpeg`
# set by `store_photo` - so a mislabelling is not merely recorded here, it is
# asserted by us, and `presigned_photo_url` later hands that assertion to a
# browser. Three bytes of comparison is what makes it true (#379).
JPEG_MAGIC = b"\xff\xd8\xff"

# Comfortably above a downscaled photo and far below an untouched one, so a
# client that skips the resize is refused rather than quietly billed for.
#
# Enforced against the bytes as they ARRIVE, not against the finished buffer -
# see `read_capped_body` in app/routers/reports.py. A limit measured after
# `await request.body()` has already allocated the whole upload has paid the
# exact cost it exists to avoid (#379).
MAX_PHOTO_BYTES = 2 * 1024 * 1024

# How long a signed photo URL stays good for.
#
# Five minutes, and both bounds are real. A signed URL is a bearer token (see
# the header), so the shorter the better - but it is handed to a phone that may
# be on one bar of EDGE, and a URL that expires mid-download turns into a
# broken image that a refresh fixes, which reads as the app being flaky.
# Minutes is enough for the fetch plus a retry, and short enough that a URL
# that leaks - out of a screenshot, a log line, a shared devtools trace - is a
# capability that has already expired by the time anyone acts on it.
#
# **Deliberately not raised for the moderation queue** (#385 asked, and this
# is the answer). A moderator works through twenty reports over an hour, so a
# link minted when the screen loaded is long dead by the time they reach the
# last row. The fix for that is the client asking again - one request, against
# a check that has to run on every view anyway for its answer to mean anything
# - and not a bearer token for a photo of a person that stays good for the
# length of a shift. A TTL nudged upward "because the queue is slow" would be
# the trade above being reversed by a number, without the sentence that
# reverses it ever being written down.
PHOTO_URL_TTL_SECONDS = 300

# How long one call to R2 may stall, and how many times it is tried.
#
# @unvalidated. Picked: nothing has timed an R2 call from the host this backend
# will run on, and that host does not exist yet (backend/HOSTING.md).
#
# What they replace is measured. boto3's defaults are 60 s to connect, 60 s per
# read and the "legacy" retry mode's five attempts. Against a local socket that
# accepts and never answers (2026-10-29), a put through a default client raised
# after 309.9 s, on its fifth connection; through this one, after 22.3 s, on its
# second: two attempts, each abandoned 10 s after the body is sent (5 s if the
# connection never opens, and botocore first waits a second for `100 Continue`),
# with under a second between them.
#
# Why that matters is reasoned. Since #1915 - A photo upload holds a pooled
# database connection inside an open transaction while the phone sends the
# bytes, so fifteen slow uploads make every other read 500 - the put holds no
# database connection, but it still holds a worker thread, and those are forty,
# shared with every `def` route (#1764 - The connection pool is the default
# five plus ten overflow under a forty-thread request pool, and no figure exists
# for what a cold-start outbox burst needs). Forty uploads waiting on a silent
# R2 stall the whole API for as long as R2 stays silent: five minutes with the
# defaults, about twenty seconds with these.
#
# Bounds on a stall, not on a call: botocore applies both timeouts to each
# socket operation, so an R2 that keeps trickling bytes back is not cut off.
#
# What would settle them: put and delete times for a 2 MiB object, measured
# from the production host to R2, with the read timeout set well above the
# slowest; and how often a first attempt fails in a way a second one fixes,
# which is what decides whether one retry is the right number.
R2_CONNECT_TIMEOUT_SECONDS = 5
R2_READ_TIMEOUT_SECONDS = 10
R2_ATTEMPTS = 2


# The two sentences a response may carry about the bucket. Fixed strings,
# because the exception's own message is not one of them - see the class.
STORAGE_NOT_CONFIGURED_DETAIL = "Photo storage is not configured on this server."
STORAGE_UNAVAILABLE_DETAIL = "Photo storage could not be reached. Try again later."


class PhotoStorageUnavailable(RuntimeError):
    """R2 is not configured, or refused the write.

    One exception for both, deliberately: from the caller's side they are the
    same event - the photo did not land - and the report itself is unaffected
    either way, because the row is the authoritative half.

    THE MESSAGE IS FOR THE LOG; `detail` IS FOR THE WIRE. botocore spells a
    connection failure out in full - `Could not connect to the endpoint URL:
    "https://<account id>.r2.cloudflarestorage.com/<bucket>/<key>"` - and the
    three upload endpoints used to hand that string to whoever sent the photo
    as the 503's `detail`. The R2 endpoint carries the Cloudflare account id
    and the bucket's name, which is this deployment's private storage
    configuration, told to any signed-in hiker who uploads while R2 is
    unreachable. So the endpoints answer with `detail`, one of the two
    constants above, and the reason stays in the exception for the log line
    `_unavailable` writes.
    """

    def __init__(self, reason: str, *, detail: str = STORAGE_UNAVAILABLE_DETAIL) -> None:
        super().__init__(reason)
        self.detail = detail


def _unavailable(operation: str, key: str, error: Exception) -> PhotoStorageUnavailable:
    """Log the real reason, return the exception that withholds it."""
    logger.warning("R2 %s failed for %s: %s", operation, key, error)
    return PhotoStorageUnavailable(f"R2 {operation} failed for {key}: {error}")


def photo_key(report_id: str, index: int = FIRST_PHOTO_INDEX) -> str:
    """The object key for a report's photo. Pure, and the only spelling of it.

    Every other module derives keys through this function rather than
    formatting the string itself: a second spelling is how the uploader and
    whatever lists the bucket by report (a sweep, if one is ever written)
    come to disagree about which objects belong to a report.
    """
    return f"reports/{report_id}/{index}.jpg"


def poi_photo_key(poi_id: str, photo_id: str) -> str:
    """The object key for a community waypoint photo (#576), keyed by the
    photo row's own random `id`. Pure, and the only spelling of it, same rule
    as `photo_key` above.

    WHY THE ROW'S ID AND NOT THE CONTRIBUTOR'S (#1918 item 2). The key used to
    be `poi-photos/{poi_id}/{contributor_id}.jpg`, and the public gallery's
    signed URL shows the key. A photo shared inside its hiker's anonymity
    window carries `attribution: null`, and its URL still named the same
    account id as that hiker's older, credited photos, so anyone could join
    them. The row's id is a uuid4 minted per share and names nobody.

    Still derived, never stored, for the module docstring's reasons, and
    still one key per hiker per waypoint: the row is unique on (POI,
    contributor) (`uq_poi_photos_poi_contributor`), a re-share updates that
    row, so a hiker's second photo of a place still overwrites their first.
    The caller validates `poi_id` before it reaches here - it is
    client-supplied text going into an object key, see the router's guard.
    """
    return f"poi-photos/{poi_id}/{photo_id}.jpg"


def legacy_poi_photo_key(poi_id: str, contributor_id: str) -> str:
    """Where a waypoint photo uploaded before #1918 item 2 still lives.

    Those objects were never moved, because moving them needs the private
    bucket and this code only ever touches one key at a time. So a row whose
    `keyed_by_id` is false reads here, and **its URL still names its
    contributor** until either that hiker uploads again (which moves it,
    `routers/poi_photos.py`) or somebody copies the bucket's legacy objects
    to their row-id keys and sets the flag.
    """
    return f"poi-photos/{poi_id}/{contributor_id}.jpg"


def stored_poi_photo_key(photo) -> str:
    """The key this waypoint photo row's object is actually at: the row-id
    key once its bytes were uploaded under it, the legacy one before.
    Every reader and deleter goes through here, so the two schemes are
    decided in one place."""
    if photo.keyed_by_id:
        return poi_photo_key(photo.poi_id, photo.id)
    return legacy_poi_photo_key(photo.poi_id, photo.contributor_id)


def inventory_photo_key(observation_id: str, index: int = FIRST_PHOTO_INDEX) -> str:
    """Where photo `index` of a structure-survey record lives. Pure,
    and the only spelling of it, `photo_key`'s rule.

    Keyed by the OBSERVATION, never the structure: a structure is visited
    again and again, and each visit's photographs say what it looked like
    that day. Keying by structure would let this week's photo of a sound
    bridge replace last year's of the scoured abutment, which is the
    overwrite the survey's first rule refuses. No table: `photo_count` on
    the observation says how far `inventory/{id}/{n}.jpg` runs, as it does
    for a report.
    """
    return f"inventory/{observation_id}/{index}.jpg"


def note_photo_key(note_id: str) -> str:
    """Where a field note's photo lives (#879).

    Keyed by the NOTE rather than by contributor-and-place, which is the one
    structural difference from `poi_photo_key` above and the reason a note
    photo is not simply a community photo. That store holds one photo per
    hiker per waypoint: a hiker who leaves a second note at the same spring
    would replace their first note's photo, so a note reading "dry" would end
    up illustrated by last week's photo of it flowing. A note's picture has
    to be what that hiker saw on that day or it is worse than no picture.
    """
    return f"notes/{note_id}.jpg"


def photo_storage_configured() -> bool:
    """Whether there is a bucket to talk to at all.

    A deployment with no R2 credentials is a normal state (every developer
    machine, every CI run), not a misconfiguration to raise about - it simply
    has no photos, and the endpoints say so rather than failing.
    """
    return bool(
        settings.r2_photo_endpoint_url
        and settings.r2_photo_bucket
        and settings.r2_photo_access_key_id
        and settings.r2_photo_secret_access_key
    )


def photo_uploads_enabled() -> bool:
    """Whether this deployment may WRITE photos.

    Configured, plus the same explicit gate `pipeline/publish.py` uses, for the
    same reason: a process that should not upload should be unable to, rather
    than merely unlikely to.

    Reading is deliberately not gated on the same flag - see
    `photo_storage_configured`. Turning uploads off is a decision about what
    this deployment may add to the bucket, not about whether a moderator may
    look at a photo that is already in it.
    """
    return bool(settings.r2_photo_write_enabled) and photo_storage_configured()


def _client():
    """The S3 client for R2 under today's four R2_PHOTO_* values.

    Shared rather than built per call (#1918 item 12). Building one is the
    expensive part of signing a URL: 4.7 ms a call with a fresh client against
    0.24 ms with a shared one, measured by the 2026-10-27 review in a sandbox,
    so a GET /field-notes carrying 500 photo notes spent about 2.4 s just
    building clients. botocore documents a low-level client as safe to share
    across threads, which every `def` route here needs it to be.

    Keyed on the values, not built once at import, which is what the earlier
    "not cached" answer was protecting: a client captured at import ignores a
    setting changed afterwards, so tests could not reconfigure it and a
    rotated key went unnoticed until a restart. Here a changed value is a
    different key and gets a client of its own.

    Its timeouts and retries are the constants above, never botocore's
    defaults; tests/test_upload_releases_connection.py holds that.
    """
    return _client_for(
        settings.r2_photo_endpoint_url,
        settings.r2_photo_access_key_id,
        settings.r2_photo_secret_access_key,
    )


# Four, not one: a key rotation, or a test suite reconfiguring the settings,
# keeps the previous client briefly reachable rather than thrashing. The
# number is small because only one set of values is live at a time.
@lru_cache(maxsize=4)
def _client_for(endpoint_url: str | None, access_key_id: str | None, secret_access_key: str | None):
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        # R2 ignores the region but boto3 insists on one; `auto` is what
        # Cloudflare's own documentation uses.
        region_name="auto",
        config=Config(
            signature_version="s3v4",
            connect_timeout=R2_CONNECT_TIMEOUT_SECONDS,
            read_timeout=R2_READ_TIMEOUT_SECONDS,
            # `total_max_attempts` counts the first try, so 2 is one retry.
            # "standard" mode waits under a second before it (botocore's
            # `ExponentialBackoff`: rand(0, 1) x 2^0 for the first retry).
            retries={"mode": "standard", "total_max_attempts": R2_ATTEMPTS},
        ),
    )


def store_photo(report_id: str, body: bytes, index: int = FIRST_PHOTO_INDEX) -> str:
    """Write one of a report's photos and return the key that was written.

    Returns the KEY, never a URL: a full URL bakes today's bucket domain into
    every row permanently, and the domain is the part most likely to change
    (the R2.dev subdomain is a documented stopgap - see LAUNCH_CHECKLIST.md).

    Overwrites by design. The key is derived, so a retry of an upload that
    already succeeded rewrites the same object rather than leaving a second
    one nobody can find - which is why `index` is the caller's and not a
    counter here: the outbox re-sends photo 2 as photo 2, and it lands on the
    object it landed on last time.
    """
    return store_photo_object(photo_key(report_id, index), body)


def store_photo_object(key: str, body: bytes) -> str:
    """Write one photo object under a derived key. Everything `store_photo`
    says holds here; the key's derivation is the caller's (`photo_key`,
    `poi_photo_key`), the write's mechanics are one code path."""
    if not photo_uploads_enabled():
        raise PhotoStorageUnavailable("R2 is not configured for photo uploads.", detail=STORAGE_NOT_CONFIGURED_DETAIL)

    try:
        _client().put_object(
            Bucket=settings.r2_photo_bucket,
            Key=key,
            Body=body,
            ContentType=ALLOWED_CONTENT_TYPE,
        )
    except (BotoCoreError, ClientError) as error:
        raise _unavailable("put_object", key, error) from error

    return key


def delete_photo_object(key: str) -> None:
    """Remove one photo object.

    This is the half of #576's withdrawal that touches the bucket. Gated on
    the same write flag as uploads - deleting is a write - and the caller
    deletes the ROW first: the row is the authoritative half, so a delete
    that fails here leaves an orphaned object, never a row pointing at
    nothing. Nothing removes that object later, because no sweep exists. When
    R2 refuses the delete, the warning `_unavailable` logs, which names the
    key, is the only record of it; when the write flag is off, the refusal
    below logs nothing at all.
    """
    if not photo_uploads_enabled():
        raise PhotoStorageUnavailable("R2 is not configured for photo uploads.", detail=STORAGE_NOT_CONFIGURED_DETAIL)

    try:
        _client().delete_object(Bucket=settings.r2_photo_bucket, Key=key)
    except (BotoCoreError, ClientError) as error:  # pragma: no cover - re-raised as one
        raise _unavailable("delete_object", key, error) from error


def discard_refused_upload(key: str) -> None:
    """Delete the object an upload stored before its row refused it. Best effort.

    The upload routes put the bytes first and record them second, and the
    record step checks the row again - the share may have been withdrawn, or
    the account deleted, while the phone was sending or R2 was storing. A
    refusal there finds the object already in the bucket, and nothing would
    ever remove it later, because no sweep exists. So it goes now, while the
    key is in hand: a withdrawn photograph left in the bucket is exactly the
    copy the withdrawal promised not to keep.

    The caller decides that the key is nobody's. Keys are derived and a retry
    overwrites, so "the object this upload put" can be a photo a row already
    serves; such a key is never passed here.

    A failed delete is never raised. The refusal is what the hiker needs to
    hear, and a failed delete turning it into a 503 would say their photo did
    not land when the trouble is that it did. A failure leaves one line naming
    the key, the only way the orphan can be found again, and nothing else: the
    reason is in the warning `_unavailable` has already written.
    """
    try:
        delete_photo_object(key)
    except PhotoStorageUnavailable:
        logger.error("refused upload left %s in the bucket: deleting it failed, and nothing else will", key)


def presigned_photo_url(
    report_id: str,
    index: int = FIRST_PHOTO_INDEX,
    expires_in: int = PHOTO_URL_TTL_SECONDS,
) -> str:
    """A short-lived URL that fetches a report's photo straight from R2.

    **Derived from the report id, never from a stored string**, and that is a
    guard rather than a convention. `photo_url` is settable on `POST /reports`,
    so a client can put any text it likes in it; a serving path that dereferenced
    that value would let a report point at any object in the bucket - another
    report's photo among them - and the visibility check in front of it would be
    checking the wrong report. Building the key here means the only object this
    can ever hand out is the one belonging to the report that was authorised.

    No round trip: presigning is a local signature, so this costs nothing and
    cannot fail for a network reason. It also does not prove the object exists -
    a report whose upload never landed signs a URL that R2 answers with a 404,
    which is the same "no photo" the caller would show anyway, one HEAD request
    cheaper on a connection that is the scarce thing here.
    """
    return presigned_object_url(photo_key(report_id, index), expires_in=expires_in)


def presigned_object_url(key: str, expires_in: int = PHOTO_URL_TTL_SECONDS) -> str:
    """A short-lived URL for one photo object, by its derived key.

    The signing mechanics and their reasoning live on `presigned_photo_url`
    above; community photos (#576) sign through here with `poi_photo_key`,
    and the derived-key guard holds for them the same way - the only object
    a caller can hand out is the one whose row was just authorised.
    """
    if not photo_storage_configured():
        raise PhotoStorageUnavailable("R2 is not configured for photos.", detail=STORAGE_NOT_CONFIGURED_DETAIL)

    try:
        return _client().generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.r2_photo_bucket, "Key": key},
            ExpiresIn=expires_in,
        )
    except (BotoCoreError, ClientError) as error:  # pragma: no cover - re-raised as one
        raise _unavailable("generate_presigned_url", key, error) from error
