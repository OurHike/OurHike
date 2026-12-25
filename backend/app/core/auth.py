"""The auth seam: verifying a Supabase-issued JWT and resolving/provisioning
the local Profile row it maps to.

Supabase Auth (../../../features/AUTHENTICATION.md) issues and verifies its
own JWTs on sign-in (Google/Apple/email, MFA, email verification all happen
there) - this backend never issues a token itself, only verifies the one
Supabase's client SDK hands back on each request.

`verify_supabase_jwt` was kept as one small, isolated function on purpose,
because *how* to verify was not knowable without a real project to look at.
It is now, and the answer turned out to be both.

**A hosted Supabase project signs with ES256 and publishes the public half
as a JWKS.** Confirmed against a token this project really issued: the
header reads `{"alg": "ES256", "kid": "..."}`. There is no shared secret in
that arrangement, so `SUPABASE_JWT_SECRET` is not merely unused, it does not
exist to be set.

**A self-hosted Supabase signs with HS256 against `JWT_SECRET`.** That path
is not legacy cruft to be tidied away: OurHikeValues.md leans on
self-hosting as the escape hatch that keeps this project inheritable
(values #6 and #7), and dropping HS256 would quietly close it.

So the algorithm named in the token's own header selects the key, and each
branch pins exactly one algorithm and one source of key material. That
dispatch is the part worth reviewing carefully, because reading `alg` off an
unverified header is how algorithm-confusion attacks start. The attack is
substituting a key the verifier will accept for one it should not - classically,
handing an RS256 *public* key back as the HMAC secret. It cannot happen here:
the HS256 branch only ever uses `settings.supabase_jwt_secret`, a value that
never appears in the JWKS and is never derived from the token, and the
asymmetric branch only ever uses a key fetched from the project's own JWKS
endpoint. Neither branch can be steered to the other's key material, and an
`alg` naming anything else is refused outright rather than defaulted.
"""

import re
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.core.orm import commit_and_refresh
from app.core.role_invites import apply_pending_invites
from app.db.session import get_db
from app.models.profile import Profile, Role

# The asymmetric algorithms a Supabase project can sign with. ES256 is what
# hosted projects issue today; RS256 is accepted because Supabase's own key
# settings offer it and a project switched to it should not need a code change
# to keep working.
ASYMMETRIC_ALGORITHMS = ("ES256", "RS256")

# The public-key type each asymmetric algorithm can verify with. PyJWT does not
# check this pairing before it uses the key: handed an EC key under RS256 (or an
# RSA key under ES256) it raises a bare `TypeError` from inside its own key
# preparation, which is not a `PyJWTError`, so it escaped `get_current_user`'s
# 401 branch as a 500 - on public reads too, through
# `get_current_user_optional` (#1918 item 3, measured 2026-10-27 and again by
# `test_core_auth.py`'s mismatched-key tests). The header's `alg` and the JWKS
# key's `kid` are both the caller's to choose, so this pairing is checked here.
_KEY_TYPE_FOR_ALGORITHM = {
    "ES256": ec.EllipticCurvePublicKey,
    "RS256": rsa.RSAPublicKey,
}

# auto_error=False so a missing/malformed Authorization header doesn't short
# -circuit into FastAPI's own default response - `HTTPBearer`'s built-in
# auto_error path returns 403, not 401, on a missing header, which would be
# the wrong status for "not authenticated". get_current_user below raises
# 401 itself instead, in every no-credentials case.
bearer_scheme = HTTPBearer(auto_error=False)


# How long a forced JWKS refresh is refused after the previous one.
#
# **@unvalidated: 60 seconds.** Picked, not measured. The argument for the
# direction is that Supabase rotates signing keys rarely, so a hiker whose token
# names a freshly rotated `kid` waits at most this long for the next refresh; the
# argument against going lower is that every forced refresh is an outbound
# request an unauthenticated caller can trigger (#1754). What would settle the
# number: how Supabase's JWKS endpoint rate-limits (nobody here has looked), and
# how long after a real rotation the old `kid` still signs tokens.
JWKS_FORCED_REFRESH_MIN_SECONDS = 60.0

# Seconds PyJWKClient waits on the JWKS fetch. Its default is 30, and a fetch
# holds one of anyio's 40 default worker threads (#1754). **@unvalidated:** 5 is
# picked; what would settle it is Supabase's observed JWKS response time, which
# nobody has recorded here.
JWKS_FETCH_TIMEOUT_SECONDS = 5.0


class _ThrottledJWKClient(jwt.PyJWKClient):
    """A PyJWKClient that will not let a token's `kid` force a fetch every time.

    `PyJWKClient.get_signing_key` answers an unknown `kid` by calling
    `get_signing_keys(refresh=True)`, a fresh HTTPS fetch, before it raises. The
    `kid` comes from the token's unverified header, so anyone can send one: N
    tokens carrying random `kid`s were N outbound fetches, each holding a worker
    thread (#1754). This lets one forced refresh through per
    `JWKS_FORCED_REFRESH_MIN_SECONDS`, process-wide, and answers the rest from the
    cached set - an unknown `kid` then fails with `PyJWKClientError`, which
    `get_current_user` already turns into a 401.

    The attempt is stamped before the fetch, not after, so a fetch that times out
    counts too: otherwise an unreachable endpoint would be retried by every
    request. The ordinary five-minute cache expiry is untouched and is not
    throttled here.
    """

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self._refresh_lock = threading.Lock()
        self._last_forced_refresh: float | None = None

    def get_signing_keys(self, refresh: bool = False) -> list:
        if refresh:
            with self._refresh_lock:
                now = time.monotonic()
                last = self._last_forced_refresh
                if last is not None and now - last < JWKS_FORCED_REFRESH_MIN_SECONDS:
                    refresh = False
                else:
                    self._last_forced_refresh = now
        return super().get_signing_keys(refresh=refresh)


@lru_cache(maxsize=1)
def _jwk_client() -> jwt.PyJWKClient:
    """The project's published signing keys.

    Built once and cached, because PyJWKClient does its own key caching and a
    fresh client per request would fetch the key set on every single API call.
    """
    return _ThrottledJWKClient(
        f"{settings.supabase_url}/auth/v1/.well-known/jwks.json",
        timeout=JWKS_FETCH_TIMEOUT_SECONDS,
    )


def signing_key_for(token: str) -> object:
    """The public key this token says it was signed with.

    A seam of its own so tests can supply a key without reaching the network -
    verifying a real signature against a real key is the point of those tests,
    and fetching someone's JWKS to do it is not.
    """
    return _jwk_client().get_signing_key_from_jwt(token).key


def verify_supabase_jwt(token: str) -> dict:
    """Decode and verify a Supabase-issued JWT, returning its claims.

    Raises `jwt.PyJWTError` (or a subclass, e.g. `InvalidSignatureError` /
    `ExpiredSignatureError`) on a bad signature or an expired token -
    callers are expected to translate that into an HTTP 401, not to treat a
    verification failure as a 500. `InvalidAlgorithmError` for an `alg` this
    does not accept is deliberately in that same family, so an unexpected
    signing algorithm reaches a hiker as "not signed in" rather than as a 500.

    One subclass is not a verdict on the token: `PyJWKClientConnectionError`
    means the JWKS could not be fetched, and `get_current_user` answers it
    with a 503 rather than a 401 - see the branch there.

    The `audience` argument is load-bearing and not optional politeness.
    PyJWT refuses a token that carries an `aud` claim when the caller named
    no audience - `_validate_aud` raises `InvalidAudienceError` on exactly
    that combination - and every Supabase user access token carries
    `aud: "authenticated"`. Without this, verification succeeded only for
    tokens Supabase does not issue: the first real signed-in request would
    have come back 401, with the token, the secret and the signature all
    perfectly correct.
    """
    algorithm = jwt.get_unverified_header(token).get("alg")

    if algorithm in ASYMMETRIC_ALGORITHMS:
        key: object = signing_key_for(token)
        if not isinstance(key, _KEY_TYPE_FOR_ALGORITHM[algorithm]):
            # A refusal, in the PyJWTError family, so it reads as "not signed
            # in" (401) rather than as a crash. Nothing is learned by the
            # caller that the JWKS does not already publish.
            raise jwt.InvalidKeyError(f"The key this token names cannot verify {algorithm}.")
    elif algorithm == "HS256":
        if not settings.supabase_jwt_secret:
            # A hosted project has no shared secret to configure, so this is
            # not a misconfiguration to shout about on every request - it is
            # an HS256 token arriving at a deployment that verifies asymmetric
            # ones. Refusing it is the correct answer, and saying which of the
            # two is missing is what makes the 401 diagnosable.
            raise jwt.InvalidKeyError("Token is signed with HS256 but SUPABASE_JWT_SECRET is not set.")
        key = settings.supabase_jwt_secret
    else:
        raise jwt.InvalidAlgorithmError(f"Unsupported signing algorithm: {algorithm!r}")

    audience = settings.supabase_jwt_audience
    return jwt.decode(
        token,
        key,
        # The single algorithm the header named, not the whole allowed set.
        # It has already been checked against that set above, and narrowing to
        # one leaves no room for a token to be verified under an algorithm
        # other than the one it claims.
        algorithms=[algorithm],
        # `exp` is REQUIRED, not merely checked when present (#1545). PyJWT
        # verifies an expiry it finds and says nothing about one it does not,
        # so a token minted without the claim never expired here. Only
        # forgeable with the signing key - defence in depth, not a hole - but
        # every token Supabase issues carries one, so a token without it is
        # not Supabase's. An empty audience setting means "this project's
        # tokens are shaped some other way": skip that check rather than
        # demand a claim that is not there.
        options={"require": ["exp"], **({} if audience else {"verify_aud": False})},
        **({"audience": audience} if audience else {}),
    )


def _get_or_create_profile(db: Session, user_id: str, email: str | None = None) -> Profile:
    """The caller's local row, made on first sight.

    `email` is passed only so that an organization's pending role invites can
    be applied the moment the person it invited first signs in - #1169's
    problem 3, whose answer is invite-not-create because minting a Supabase
    Auth user needs a service-role key app/config.py does not hold. It is
    never stored: Supabase Auth owns the address, and a second copy here
    would be a second thing to keep in step and a second thing to leak.

    **@unvalidated: that an `email` claim is present on a real Supabase
    access token.** #1169 asked for this to be confirmed against a live token
    rather than assumed, and it has not been - this environment has no
    Supabase project. The code is written so that its absence is harmless
    rather than broken: no claim means no invite is applied, the person still
    gets a profile and can still be added to an org by hand. What would
    settle it: decoding one access token from the real project, which
    `check_supabase_config.py` is the natural home for.
    """
    profile = db.get(Profile, user_id)
    if profile is None:
        profile = Profile(id=user_id, role=Role.hiker)
        db.add(profile)
        try:
            commit_and_refresh(db, profile)
        except IntegrityError:
            # Check-then-insert, so a user's parallel first requests race
            # here - the seam every authenticated request crosses - and the
            # loser used to 500 (#658, the #265 shape). The other request's
            # row is exactly the row this one wanted.
            db.rollback()
            profile = db.get(Profile, user_id)
            if profile is None:
                raise
        else:
            # Only on the branch that actually created the row. A returning
            # caller must not re-run this on every request: the invites are
            # already claimed, so it would be a wasted query on the seam
            # every authenticated request crosses.
            apply_pending_invites(db, profile, email)
    return profile


# What a deleted account is told, by `get_current_user` as a request arrives
# and by `still_signed_in` for a route that checks again after a wait. One
# sentence in one place, so the two cannot drift into different wording.
ACCOUNT_DELETED_DETAIL = "This account has been deleted"


@dataclass(frozen=True)
class VerifiedToken:
    """One bearer token, verified once: its claims, or why it was refused.

    Exactly one of `claims` and `error` is set. A refusal is carried rather
    than raised so each dependency that reads the token can answer it its own
    way: `get_current_user` with a 401 or 503, `get_current_email` and
    `get_current_user_optional` by treating it as no token at all.
    """

    claims: dict | None
    error: jwt.PyJWTError | None


def verified_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> VerifiedToken | None:
    """FastAPI dependency: the request's bearer token, verified, or None if it sent none.

    **WHY THIS IS A DEPENDENCY OF ITS OWN** (#1767 item 4). `org_access`
    depends on both `get_current_user` and `get_current_email`, and
    `GET /clubs/{slug}` on `get_current_user_optional` and `get_current_email`.
    Each used to call `verify_supabase_jwt` itself, so every org route checked
    one signature twice - and on an ES256 project asked the JWKS cache twice.
    FastAPI resolves a dependency once per request and hands every dependant
    the same value (`use_cache=True`, its default), so routing all of them
    through this one makes the verification happen once.
    `test_an_org_access_route_verifies_the_token_once_not_once_per_dependency`
    holds it.

    `get_current_github_login` still verifies on its own. It also needs the
    raw token, to ask Supabase for the caller's identities (#1765), and one
    route takes it.
    """
    if credentials is None:
        return None
    try:
        return VerifiedToken(claims=verify_supabase_jwt(credentials.credentials), error=None)
    except jwt.PyJWTError as exc:
        return VerifiedToken(claims=None, error=exc)


def get_current_user(
    token: VerifiedToken | None = Depends(verified_token),
    db: Session = Depends(get_db),
) -> Profile:
    """Resolve the current Profile from a bearer JWT, provisioning one if needed.

    On first successful verification of a Supabase user id with no matching
    local `profiles` row, a new one is auto-provisioned (role defaults to
    `hiker`) - this is the "at least enough to identify a reporter and a
    moderator" local identity TECHNICAL_ARCHITECTURE.md's Backend section
    calls for, without duplicating Supabase's own user data.

    A row carrying `deleted_at` is refused rather than returned; see the
    comment at the check, which is the load-bearing half of #895.
    """
    if token is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    if isinstance(token.error, jwt.PyJWKClientConnectionError):
        # The token was never examined: this is `PyJWKClient` failing to
        # FETCH the project's JWKS - a timeout, a DNS miss, Supabase's key
        # endpoint answering 5xx - which it does synchronously on the first
        # request after its five-minute cache lapses. It subclasses
        # PyJWTError, so the 401 branch below used to catch it and answer 401
        # "Invalid or expired token" for a token that was neither, and the
        # server log said the same. 503 is what happened: this service
        # cannot verify anyone right now, and the client should keep the
        # session and try again. The outbox already retries a 503. It also
        # retries a 401 today, but for a reason that does not apply here -
        # lib/api.ts lists 401 as retryable because "Supabase refreshes in
        # the background" - so the honest status is what stops the client's
        # correct behaviour being a coincidence.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The signing keys could not be fetched, so this token could not be checked. Try again shortly.",
            headers={"Retry-After": "30"},
        ) from token.error
    if token.error is not None or token.claims is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token") from token.error

    claims = token.claims
    user_id = claims.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token missing subject claim")

    profile = _get_or_create_profile(db, user_id, claims.get("email"))

    # A deleted account cannot be signed back into (#895). This is not
    # belt-and-braces: this backend has no way to delete the Supabase Auth
    # user - that needs a service-role key app/config.py does not hold - so
    # after a deletion the hiker's Supabase session is still valid and its
    # token still verifies above. Without this line the very next request
    # would sail through `_get_or_create_profile`, find the scrubbed row, and
    # hand the account straight back, minus the trail name.
    #
    # 401 rather than 403, and the wording matters: this is "you are not
    # signed in to anything", which is true, rather than "you may not do
    # this", which would imply the account is still there. The client's
    # `NotSignedInError` path already treats 401 as sign-out (lib/api.ts).
    if profile.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ACCOUNT_DELETED_DETAIL)

    return profile


def still_signed_in(db: Session, profile_id: str) -> Profile:
    """The caller's profile as it is now, or the same 401 `get_current_user` gives a deleted account.

    `get_current_user` reads `deleted_at` once, as the request arrives. A
    route that then waits on something slow - a photo upload waits for the
    phone's bytes and then for R2 - can outlive that answer: `DELETE
    /profiles/me`, sent while the upload is in flight, keeps the hiker's
    reports, notes and shared photos (app/core/account_deletion.py), so every
    ownership check still passes afterwards. Found in review of #1925 - Hand
    the database connection back before a photo upload waits for its bytes:
    the in-flight upload landed after the deletion, and the waypoint gallery
    went on to credit that photo to the deleted account's trail name.

    Read, not locked. The photo record steps call this while holding their
    row's lock, and account deletion writes this row before the hiker's
    reports (measured 2026-10-29: its commit issues `UPDATE profiles` and then
    `UPDATE reports`), so a lock here could deadlock against it. Unlocked, a
    deletion that commits after this read is ordered after the upload, which
    is when it happened.
    """
    profile = db.get(Profile, profile_id, populate_existing=True)
    if profile is None or profile.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ACCOUNT_DELETED_DETAIL)
    return profile


def get_current_email(
    token: VerifiedToken | None = Depends(verified_token),
) -> str | None:
    """The caller's verified email address, from the token, or None.

    **Verified is the whole point.** Registering an organization requires
    that at least one of its admins holds an email at the organization's own
    domain, and an address the caller typed into a form proves nothing about
    that - anybody can type `chair@ramapotrails.org`. The provider verified
    this one, which AUTHENTICATION.md already treats as "a Provider fact to
    trust", so this is the only address this backend will check a domain
    against.

    Nothing stores it. Supabase Auth owns the address, and a second copy here
    would be a second thing to keep in step and a second thing to leak.

    Returns None rather than raising when the claim is absent, because a
    token without one is a token this backend still accepts for everything
    else - see `_get_or_create_profile`'s @unvalidated note on whether a real
    Supabase access token carries it at all.
    """
    if token is None or token.claims is None:
        return None
    email = token.claims.get("email")
    return email.strip().lower() if isinstance(email, str) and email.strip() else None


# WHAT A GITHUB LOGIN LOOKS LIKE, lowercased: letters, digits and hyphens,
# not starting with a hyphen, at most 39 characters. Reasoned from GitHub's
# own sign-up rule rather than measured; slightly looser than it (a trailing
# or doubled hyphen passes here), which is harmless - the point is that
# nothing with whitespace, `@`, `/` or a newline in it ever becomes a
# CODEOWNERS line (#1635).
GITHUB_LOGIN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,38})")


def is_github_login(value: object) -> bool:
    """Whether `value` has the shape of a lowercased GitHub login, and nothing more."""
    return isinstance(value, str) and GITHUB_LOGIN.fullmatch(value) is not None


# Seconds to wait on Supabase's `GET /auth/v1/user`. A request thread waits
# here, like the JWKS fetch above. **@unvalidated:** 5 is copied from
# JWKS_FETCH_TIMEOUT_SECONDS, not measured; what would settle it is that
# endpoint's observed response time, which nobody has recorded here.
USER_FETCH_TIMEOUT_SECONDS = 5.0


def fetch_supabase_identities(token: str) -> list:
    """The `identities` Supabase Auth holds for the token's owner.

    Read from `GET {SUPABASE_URL}/auth/v1/user` with the caller's own token
    rather than from the token's claims, because `identities[].identity_data`
    is written by the provider and `user_metadata` is writable by the person
    it describes (#1765). A seam of its own so tests supply identities
    without a network.

    **Refuses rather than guesses.** If the project's anon key is unset, or
    Supabase does not answer 200 with a JSON object, this raises 503. Falling
    back to the token's `user_metadata` would reopen the squatting hole
    exactly when the check is unavailable, and a codeowner seat is the thing
    that hole hands out.

    **THE REQUEST AND RESPONSE SHAPE IS @unvalidated.** The `apikey` header
    and `identities[].identity_data.user_name` are from Supabase's documented
    shape; nobody has made this call against the live project, which has no
    GitHub provider enabled. What would settle it is one GitHub sign-in
    followed by this call with the response printed once.
    """
    unavailable = HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Could not confirm the GitHub account with the sign-in provider. Try again shortly.",
    )
    if not settings.supabase_anon_key:
        raise unavailable
    try:
        response = httpx.get(
            f"{settings.supabase_url}/auth/v1/user",
            headers={"Authorization": f"Bearer {token}", "apikey": settings.supabase_anon_key},
            timeout=USER_FETCH_TIMEOUT_SECONDS,
        )
        body = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        raise unavailable from None
    identities = body.get("identities") if isinstance(body, dict) else None
    if not isinstance(identities, list):
        raise unavailable
    return identities


def get_current_github_login(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str | None:
    """The caller's GitHub account, from the token, or None.

    The same bargain as `get_current_email` one provider further out: the
    provider says who this is, and a username the caller typed says nothing.
    A CODEOWNERS entry naming the wrong account hands somebody else approval
    over an organization's registry, so this is the only place a login may
    come from.

    **WHERE SUPABASE PUTS IT IS @unvalidated.** `identities[].identity_data.user_name`
    is where a GitHub OAuth login is documented to land, and
    `preferred_username` is the OIDC spelling some providers use instead;
    both are read because the provider is not enabled on this project and
    nobody here has seen a real response. What would settle it is one GitHub
    sign-in against the live project, with the `/auth/v1/user` body printed
    once - at which point the losing branch should be deleted rather than
    left as a guess that looks like breadth.

    The provider is checked as well as the claim: a token from some other
    provider that happens to carry a `user_name` is not a GitHub identity,
    and reading one would link an account nobody proved they hold.

    **`user_metadata` IS WRITABLE BY THE USER IT DESCRIBES, and that is the
    gap #1635 - The organization console's new endpoints trust
    self-registered orgs with maintainer powers, seats and mail - found and
    this function only narrows.** Supabase's `updateUser({data: ...})`
    rewrites it, and the token then carries the new value signed as if the
    provider had said it. `app_metadata.provider` is not user-writable, so
    "signed in with GitHub" still holds; "as THIS GitHub account" does not.
    The login is now read server-side, from `fetch_supabase_identities`
    (`GET /auth/v1/user` with the caller's own token), whose
    `identities[].identity_data` the user cannot edit; `user_metadata` is no
    longer consulted. A value not shaped like a login - a newline and a
    second CODEOWNERS rule inside it - is still refused with a 422 rather
    than stored. GitHub counts if it is anywhere in `app_metadata.providers`,
    not only the first provider, so a hiker who signed in with Google and
    linked GitHub later is seen.
    """
    if credentials is None:
        return None
    try:
        claims = verify_supabase_jwt(credentials.credentials)
    except jwt.PyJWTError:
        return None

    app_metadata = claims.get("app_metadata")
    providers = app_metadata.get("providers") if isinstance(app_metadata, dict) else None
    if not isinstance(providers, list) and isinstance(app_metadata, dict):
        # A token that lists no `providers` still names its first one.
        providers = [app_metadata.get("provider")]
    if not isinstance(providers, list) or "github" not in providers:
        return None

    for identity in fetch_supabase_identities(credentials.credentials):
        if not isinstance(identity, dict) or identity.get("provider") != "github":
            continue
        identity_data = identity.get("identity_data")
        if not isinstance(identity_data, dict):
            continue
        for claim in ("user_name", "preferred_username"):
            value = identity_data.get(claim)
            if isinstance(value, str) and value.strip():
                login = value.strip().lower()
                if not is_github_login(login):
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="The GitHub account on this sign-in is not a valid GitHub username.",
                    )
                return login
    return None


def get_current_user_optional(
    token: VerifiedToken | None = Depends(verified_token),
    db: Session = Depends(get_db),
) -> Profile | None:
    """Like `get_current_user`, but returns None instead of raising.

    For endpoints that work with or without an account but still want to
    know who is asking, if anyone. Two kinds of caller need it, and they are
    not the same kind:

      - A READ that has never needed an account (browsing), which still
        wants the token when there is one so a reporter can see their own
        unmoderated report - app/routers/reports.py.
      - A WRITE this project decided not to gate, which is
        app/routers/app_failures.py and nothing else. Requiring an account
        before somebody can say the app nearly got them lost gets the
        priority backwards; knowing WHICH account, when there is one, is
        still worth having.

    Lived privately in routers/reports.py until the second caller arrived.
    A bad or expired token is treated as no token rather than as an error,
    which is the behaviour both callers want: the request is one that works
    anonymously, so an unusable credential should not turn it into a 401.

    The same holds for the 503 `get_current_user` answers when the JWKS
    cannot be fetched: an anonymous read or an unattributed failure report
    is the right degradation for a request that never needed the token,
    where a 503 would take the public list down with the key server.
    """
    if token is None:
        return None
    try:
        return get_current_user(token=token, db=db)
    except HTTPException:
        return None


def require_role(*roles: str):
    """Return a FastAPI dependency that only lets the given roles through.

    `roles` are plain strings (e.g. "maintainer", "club_admin") - `Role` is a
    `str` subclass, so `profile.role` compares equal to the matching string
    directly, no need to coerce either side.
    """

    def dependency(profile: Profile = Depends(get_current_user)) -> Profile:
        allowed: Iterable[str] = roles
        if profile.role not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        return profile

    return dependency
