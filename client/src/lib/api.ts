// The one place this app talks to OurHike's own backend.
//
// Until this existed there was no such place at all: no base URL among the
// build-time variables, no `Authorization` header anywhere in the client, and
// `flushOutbox` (lib/outbox.ts) referenced only by its own tests. A report
// reached IndexedDB and stayed there for the life of the install (#231).
//
// Distinct from lib/config.ts, which stays about the R2 bucket of published
// pipeline artifacts. Two different services with two different failure
// modes: the bucket is static files a hiker downloads once and reads offline
// forever, this is a live API reachable only with signal. Folding them into
// one module would put a "configured?" flag over both that is true for
// neither.
//
// Also distinct from lib/supabase.ts. Supabase is where a hiker AUTHENTICATES;
// this backend only ever verifies the JWT that comes back
// (backend/app/core/auth.py). The token is borrowed from there and sent here.

import { getAuthClient } from './supabase'
import type { OutboxItem, PhotoAction } from './outbox'
import type { BackendReportStatus } from './reportStatus'
import type { ClosureReason, ClosureStatus } from './closureBanner'
import type { DisputeSummary } from './disputes'
import type { NoteSummary } from './fieldNotes'
import type { VolunteerHoursSummary } from './volunteerHours'
import { PHOTO_CONTENT_TYPE } from './reportPhoto'
import { PREFERENCE_KEYS, type UserPreferences } from './userPreferences'

const RAW_BASE: string = import.meta.env.VITE_API_BASE_URL ?? ''

export const API_BASE_URL = RAW_BASE.replace(/\/+$/, '')

/**
 * False when no backend was configured at build time.
 *
 * The same guard `DATA_CONFIGURED` provides for the data bucket, and for the
 * same reason: without it a blank base makes every path relative, so requests
 * resolve against the app's own origin and a report POST reaches the static
 * host that serves the PWA. That returns a cheerful 200 with an HTML body,
 * which is indistinguishable from success to anything checking `response.ok`
 * - and the outbox would then drop a report nobody received.
 */
export const API_CONFIGURED = API_BASE_URL !== ''

export function apiUrl(path: string): string {
  return `${API_BASE_URL}${path.startsWith('/') ? path : `/${path}`}`
}

/** A request that reached the server and came back refused.
 *
 * `detail` is the parsed response body, when there was one and it was JSON.
 * Carried because the status alone is not enough to say what happened: the
 * backend produces 422 for two unrelated reasons, and telling them apart
 * decides whether a hiker's report is worth retrying (#412). Left `undefined`
 * rather than defaulted, so "no body" and "a body saying nothing" stay
 * distinguishable.
 */
export class ApiError extends Error {
  readonly status: number
  readonly detail: unknown
  /** The response's `Retry-After` header as sent, or null - how long the
   *  server asked to be left alone (lib/usageQueue.ts reads it). */
  readonly retryAfter: string | null

  constructor(
    status: number,
    message: string,
    detail?: unknown,
    retryAfter?: string | null,
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.retryAfter = retryAfter ?? null
  }
}

/** No backend to talk to, established before any request is attempted. */
export class ApiNotConfiguredError extends Error {
  constructor() {
    super('This build has no OurHike backend configured.')
    this.name = 'ApiNotConfiguredError'
  }
}

/** Signed out, or signed in with a session that has since expired. */
export class NotSignedInError extends Error {
  constructor() {
    super('Sending needs an account, and this device is not signed in.')
    this.name = 'NotSignedInError'
  }
}

/**
 * The current Supabase access token, or null when there is no session.
 *
 * Read per request rather than held, because Supabase refreshes it in the
 * background (`autoRefreshToken`, lib/supabase.ts) and a cached copy would go
 * stale exactly during the long offline stretch this app is built around.
 */
export async function accessToken(): Promise<string | null> {
  const client = await getAuthClient()
  if (client === null) return null

  const { data } = await client.auth.getSession()
  return data.session?.access_token ?? null
}

/**
 * A request to the backend, with the bearer token attached.
 *
 * **Throws on any non-2xx, and that is load-bearing rather than stylistic.**
 * `flushOutbox` tells sent from failed purely by whether `send` rejects, so a
 * `fetch` that resolves with a 500 would be counted as delivered and the
 * report removed from the queue. `fetch` only rejects on network failure, so
 * without this every server error silently destroys someone's report.
 */
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  if (!API_CONFIGURED) throw new ApiNotConfiguredError()

  const response = await fetch(apiUrl(path), init)

  if (!response.ok) {
    throw new ApiError(
      response.status,
      `${init.method ?? 'GET'} ${path} failed: ${response.status}`,
      await errorBody(response),
      retryAfterOf(response),
    )
  }
  return response
}

/**
 * The refusal's `Retry-After`, or null. Read inside a `try` for the same
 * reason as `errorBody`: this runs while building the error for a request
 * that has already failed, and a response with no readable headers - a test
 * double, a proxy's oddity - must not replace the `ApiError` with another.
 */
function retryAfterOf(response: Response): string | null {
  try {
    return response.headers.get('Retry-After')
  } catch {
    return null
  }
}

/**
 * The parsed body of a refused response, or undefined.
 *
 * Every failure here is swallowed on purpose. This runs while building the
 * error for a request that has ALREADY failed, and a body that is empty,
 * truncated, HTML from a proxy, or unreadable because the connection died
 * mid-read must not replace a useful `ApiError` with a parse exception. The
 * caller loses the extra detail and keeps the status, which is what it had
 * before this existed.
 */
async function errorBody(response: Response): Promise<unknown> {
  try {
    return await response.json()
  } catch {
    return undefined
  }
}

/** Like `apiFetch`, but refuses before spending a request when signed out. */
export async function authedFetch(
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  const token = await accessToken()
  // Checked here rather than left to the server's 401, because the round trip
  // is the expensive part on a metered connection with one bar - and the
  // answer is knowable without it.
  if (token === null) throw new NotSignedInError()

  return apiFetch(path, {
    ...init,
    headers: {
      ...init.headers,
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
  })
}

/**
 * Like `apiFetch`, but attaches the token only if there happens to be one.
 *
 * A third stance, and the reason reads could not just borrow `authedFetch`
 * (#286). That one refuses without a token, which is right for a write the
 * server would refuse anyway. A read must not: browsing has never needed an
 * account in this app, and every read here answers an anonymous caller.
 *
 * The token still goes when it exists, and two of its three callers need it:
 * `list_field_notes` (`fetchFieldNotes`) and the report photo links
 * (`fetchReportPhotoLink`) answer a signed-in caller with more of their own.
 * The third, `fetchPoiPhotos`, reads `list_photos`
 * (backend/app/routers/poi_photos.py), which takes no caller, so the token
 * changes nothing there. The three conditions reads do not use this any more,
 * and THE SHARED READS below says why.
 */
async function readFetch(path: string, signal?: AbortSignal): Promise<Response> {
  const token = await accessToken()

  return apiFetch(path, {
    signal,
    headers: token === null ? {} : { Authorization: `Bearer ${token}` },
  })
}

/*
 * THE SHARED READS. `fetchClosures`, `fetchReports` and `fetchDisputes` call
 * `apiFetch` with no headers, so they never carry a token, even when there is
 * one (#1916 - A signed-in hiker's app sends its token on the three
 * edge-cached reads, so they either skip the cache or hide the hiker's own
 * queued report). A fifth stance, kept as a convention rather than a wrapper
 * because the launch budget counts every eager byte
 * (features/LAUNCH_BUDGET.md §3).
 *
 * These are the reads a cache in front of the API keeps one copy of for
 * everybody (#1907 - Let Cloudflare cache GET /closures, /reports and
 * /disputes in front of the API, and write the click-path that stands it
 * up). A token makes a request the cache cannot simply answer from that copy:
 * it either goes past it to the API, or is answered from it, and Cloudflare's
 * docs do not say which. The first spends the API's free tier on every
 * signed-in hiker. The second hides a reporter's own waiting report. The
 * server never reads the caller on `/closures` or `/disputes`. On `/reports`
 * a token adds the caller's own reports at any status, and unmasks fields
 * this app never reads (`ReportOut.for_viewer` in
 * backend/app/schemas/report.py); the own reports come from `/reports/mine`
 * instead (`fetchMyReports`).
 */

/**
 * A write the server accepts with or without an account, carrying the token
 * when there is one.
 *
 * A fourth stance, and the only endpoint that wants it is `/app-failures`
 * (#848). `authedFetch` refuses without a token, which is right for a write
 * the server would refuse anyway - and this is a write the server would NOT
 * refuse, deliberately: a hiker reporting that the app nearly got them lost
 * may never have signed in, and browsing the map has never asked them to.
 * `readFetch` has the right token handling and is GET-shaped.
 *
 * The token still goes when it exists, because knowing which account filed a
 * report is the second way to reach somebody when the contact detail they
 * left turns out to be wrong.
 */
async function openFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const token = await accessToken()

  return apiFetch(path, {
    ...init,
    headers: {
      ...init.headers,
      'Content-Type': 'application/json',
      ...(token === null ? {} : { Authorization: `Bearer ${token}` }),
    },
  })
}

/**
 * What `GET /reports` returns, limited to the fields this app reads.
 *
 * The backend sends more (`received_at`, `follow_up`, `club_id` and the rest
 * of `ReportOut`); declaring only what is consumed keeps this honest about
 * what the client actually depends on rather than mirroring a schema it does
 * not use.
 */
export interface ReportSummary {
  id: string
  type: string
  reporter_type: string
  status: BackendReportStatus
  severity: 'normal' | 'serious'
  lat: number | null
  lon: number | null
  /**
   * Miles from the southern terminus, as the reporting phone measured it
   * (#244) - or null.
   *
   * **Null is the common case and will stay common**, so nothing may treat
   * this as the only source of a mile. It is null for every report filed
   * before the field existed, for a fix that did not land on the trail, and
   * for a phone that had not downloaded the trail index yet. Where this app
   * holds the centerline it should prefer its own snap of `lat`/`lon`, which
   * is derived from the same index it measures the hiker against; this is
   * what answers the cases that snap cannot, chiefly a report with a
   * `poi_id` and no coordinates at all.
   */
  mile: number | null
  poi_id: string | null
  note: string | null
  /** ISO 8601, UTC-designated - the server stamps the `Z` on the way out. */
  timestamp: string
  /**
   * When a moderator confirmed it, or null (#1373, F12). The live wire has
   * sent it since PR #647, and the published baseline carries it too:
   * pipeline/export_conditions.py's PUBLIC_REPORTS_SQL selects `verified_at`
   * and REPORT_TIMESTAMP_FIELDS normalises it (read 2026-09-14).
   *
   * THIS COMMENT SAID THE OPPOSITE UNTIL THE v1.3.0 RELEASE REVIEW, and the
   * way it went wrong is worth keeping rather than quietly correcting. It was
   * written against a tree where the field really was absent, and the branch
   * that baked it in landed nineteen minutes later the same afternoon; both
   * merged into 0fa5a68a, where the sentence was false and dated and looked
   * checked. That is the combination defect RELEASING.md §9 says a release
   * review exists to catch, on a hazard-freshness surface RELEASING.md §8b
   * makes load-bearing.
   *
   * So a null here now means the report genuinely has no confirmation, not
   * that the download could not carry one - EXCEPT on a release published
   * before #1377, whose baseline predates the column. Optional as well as
   * nullable for the reason `ClosureSummary`'s geometry gives: a document
   * without the key.
   */
  verified_at?: string | null
}

/**
 * The public, moderated reports everybody gets, from `GET /reports`, sent
 * with no token even when the hiker is signed in (THE SHARED READS above,
 * #1916).
 *
 * The hiker's own reports at any status are `fetchMyReports`, a read of its
 * own that lib/useConditions.ts merges in. Kept apart so this list never
 * waits on that one: a fresh warning is drawn the moment it arrives, and a
 * slow or failed private read cannot hold it back.
 *
 * **Throws rather than returning `[]` on failure, and that is the point.** An
 * empty list and a failed fetch draw the same map and mean opposite things on
 * the ground - the wrong one of those tells a hiker a closed stretch of trail
 * is open. The caller has to be able to say it does not know.
 */
export async function fetchReports(signal?: AbortSignal): Promise<ReportSummary[]> {
  const response = await apiFetch('/reports', { signal })
  return (await response.json()) as ReportSummary[]
}

/**
 * The signed-in hiker's own reports at any status, from `GET /reports/mine`.
 * Without them, someone's own report would vanish from the app between
 * submitting it and a moderator reaching it, which is what "Waiting" on the
 * More screen describes.
 *
 * Through `authedFetch`, so it throws `NotSignedInError` before any request
 * when nobody is signed in. Also throws on a 2xx body that is not a list, so
 * a malformed answer fails this read alone instead of reaching the merge in
 * lib/useConditions.ts, where spreading it would throw.
 */
export async function fetchMyReports(): Promise<ReportSummary[]> {
  const mine: unknown = await (await authedFetch('/reports/mine')).json()
  if (!Array.isArray(mine)) throw new TypeError('GET /reports/mine sent no list')
  return mine as ReportSummary[]
}

/**
 * One community photo of a waypoint, as `GET /waypoints/{id}/photos` serves
 * it (backend app/schemas/poi_photo.py) - rung 2 of the card's ladder.
 *
 * `url` is a short-lived signed URL, so an entry is rendered soon or fetched
 * again, never cached for later. `attribution` is null while the
 * photographer's anonymity window holds - withheld by their request, which
 * is different from unknown, and the credit line renders the licence and
 * month without a name rather than inventing one.
 */
export interface PoiPhotoSummary {
  id: string
  poi_id: string
  url: string
  /** "YYYY-MM" - capture month where the original carried a date, else the
   *  month it was shared. Month precision is all this surface ever gets. */
  taken_month: string
  attribution: string | null
  license: string
  pinned: boolean
}

export async function fetchPoiPhotos(
  poiId: string,
  signal?: AbortSignal,
): Promise<PoiPhotoSummary[]> {
  const response = await readFetch(
    `/waypoints/${encodeURIComponent(poiId)}/photos`,
    signal,
  )
  return (await response.json()) as PoiPhotoSummary[]
}

/** What `GET /closures` returns, limited to the fields this app reads. */
export interface ClosureSummary {
  id: string
  reason_type: ClosureReason
  note: string | null
  status: ClosureStatus
  start_mile_marker: number
  end_mile_marker: number
  /**
   * Where the two ends physically are (#674).
   *
   * The miles above are a reading against one measurement of the centerline,
   * and the ATC re-measures — so a closure authored against last year's
   * measurement names a slightly different stretch under this year's. These
   * do not move, and `lib/closureProjection.ts` re-reads the miles from them
   * against whichever release this phone is holding.
   *
   * Null on every closure filed before the columns existed, and on every one
   * filed by something other than this app's own form (#832) — a maintainer
   * with curl, a client older than it. A null pair means "show the mile as
   * stored", which is what every closure authored before that form does.
   *
   * **Optional as well as nullable, and the two mean different things.** The
   * live `GET /closures` always sends all four keys, null or not. The
   * published baseline this same type describes (`lib/publishedConditions.ts`)
   * is a file in a bucket, and one baked before these columns existed omits
   * the keys entirely — a phone holding last month's release reads
   * `undefined`, not `null`. Both must be treated as "no geometry", which is
   * why `lib/closureProjection.ts` tests for a number rather than against
   * null.
   */
  start_lat?: number | null
  start_lon?: number | null
  end_lat?: number | null
  end_lon?: number | null
  /** ISO 8601, UTC-designated. */
  reported_at: string
  verified_at: string | null
  /**
   * The three the closure sheet prints beyond the shared shape (#245,
   * chrome/ClosureSheet.tsx): when it shut, when it is expected back, and
   * the club's reroute page. Each null where nobody said, and each optional
   * for the baseline's reason above - a file baked before #245 omits the
   * keys, and undefined and null both mean "not said" (D13: omitted, never
   * "unknown").
   */
  closed_since?: string | null
  expected_reopen?: string | null
  reroute_url?: string | null
}

/**
 * Verified closures. Same throw-on-failure rule as `fetchReports`, and it
 * matters more here: a closure is the one thing on this map whose absence a
 * hiker would act on by walking into it.
 */
export async function fetchClosures(signal?: AbortSignal): Promise<ClosureSummary[]> {
  const response = await apiFetch('/closures', { signal })
  return (await response.json()) as ClosureSummary[]
}

/**
 * Places the field says are not there (#876, FIELD_NOTES.md §4).
 *
 * Only corroborated disputes come back - one person's "it is gone" is
 * already public as a note, in their own words, and the pin's stronger claim
 * needs the threshold `backend/app/core/disputes.py` holds. The verdict
 * carries a count and a date and no identities: corroboration is exactly the
 * computation that needs `reporter_id`, which is exactly what the note
 * serialisation withholds.
 *
 * Throws rather than answering an empty list, like every other conditions
 * read: "nobody disputes this" and "we could not ask" are opposite claims
 * about a spring.
 */
export async function fetchDisputes(signal?: AbortSignal): Promise<DisputeSummary[]> {
  const response = await apiFetch('/disputes', { signal })
  return (await response.json()) as DisputeSummary[]
}

/**
 * Visible field notes (features/FIELD_NOTES.md): the map's working set when
 * `poiId` is absent - each place's most recent few inside the server's
 * window - or one place's recent story for its card.
 *
 * Same throw-on-failure rule as the two above: an empty list and a failed
 * fetch draw the same map, and "no one has said anything" and "we could not
 * ask" are opposite claims about a spring.
 */
export async function fetchFieldNotes(
  poiId?: string,
  signal?: AbortSignal,
): Promise<NoteSummary[]> {
  const path =
    poiId === undefined
      ? '/field-notes'
      : `/field-notes?poi_id=${encodeURIComponent(poiId)}`
  const response = await readFetch(path, signal)
  return (await response.json()) as NoteSummary[]
}

/**
 * Ask for a moderator's eyes on a note. Fire-and-forget from the card - a
 * flag needs signal (there is nothing to queue offline that would still
 * matter days later; the note itself may be gone), so a failure surfaces as
 * the button staying pressable rather than as outbox cargo.
 */
export async function flagFieldNote(noteId: string, reason?: string): Promise<void> {
  await authedFetch(`/field-notes/${encodeURIComponent(noteId)}/flag`, {
    method: 'POST',
    body: JSON.stringify(reason === undefined ? {} : { reason }),
  })
}

/**
 * Sends one queued report.
 *
 * `authored_at` travels with it, and that is the reason this function exists
 * rather than the caller inlining a `fetch`. The outbox stores when a report
 * was WRITTEN and the backend accepts that as `authored_at`, specifically so a
 * blowdown written Monday and flushed Thursday still reads as Monday
 * (lib/outbox.ts, and backend `create_report`). Omitting the field is not a
 * visible failure: the server falls back to its own clock, so every offline
 * report would quietly become a fresh one and the bug would look like correct
 * data.
 */
export async function sendReport(item: OutboxItem): Promise<void> {
  await authedFetch('/reports', {
    method: 'POST',
    // `id` is an idempotency key, not decoration (#243). The server returns
    // the stored report instead of filing a second one, which is what makes
    // the outbox's "a resend is recognisably the same report" true rather
    // than aspirational - the classic trail failure is a request that
    // commits and whose response never arrives.
    body: JSON.stringify({ ...item.payload, id: item.id, authored_at: item.authoredAt }),
  })

  // ONE REQUEST EACH, NUMBERED BY POSITION (#1439), and strictly in order.
  //
  // Sequential rather than `Promise.all`, and the reason is the endpoint's
  // own contract: it refuses an index past the end of the set, so that a
  // report can never claim photos the bucket does not hold. Three parallel
  // PUTs would arrive in whatever order the connection gave them and two of
  // the three would be refused - on a trail where the connection is the
  // unreliable part.
  //
  // THE COUNTER ADVANCES ON WHAT LANDED, NOT ON WHAT WAS TRIED, and that is
  // the subtle half. A photo the server will never accept is skipped rather
  // than retried forever (see `sendReportPhoto`), and if the counter had
  // advanced past it anyway the NEXT photo would ask for an index one beyond
  // the end - refused as out of sequence, on every flush, leaving the item
  // queued for good. So a skip closes the gap, and the set the server ends
  // up holding is the photos that could be stored, densely numbered.
  //
  // A throw stops the loop and keeps the whole item queued, exactly as the
  // single photo did: the next flush re-POSTs the report (idempotent since
  // #243) and re-PUTs the photos, each landing on the object it landed on
  // last time because the key is derived from its index.
  let index = 1
  for (const photo of reportPhotos(item)) {
    if (await sendReportPhoto(item.id, photo, index)) index += 1
  }
}

/**
 * A report's photos, whichever field this item keeps them in.
 *
 * **`photo` is still read, and this is the whole reason the reading is a
 * function.** #1439 moved a report's photos to `photos`, and the moment it
 * shipped there were reports already queued in somebody's IndexedDB with the
 * old single field - written offline, days from signal, and the only copy of
 * what they photographed. An upgrade that silently stopped sending those
 * would lose exactly the pictures this outbox exists to protect.
 *
 * Both, not either: an item cannot hold both fields (nothing writes `photo`
 * for a report any more), and if one somehow did, sending both is the
 * outcome that loses nothing.
 */
function reportPhotos(item: OutboxItem): Blob[] {
  return [...(item.photo === undefined ? [] : [item.photo]), ...(item.photos ?? [])]
}

/**
 * The photo, sent second, because the endpoint needs the row to exist (#234).
 *
 * **A throw from here keeps the whole item queued**, and that is correct
 * rather than wasteful: the next flush re-POSTs the report, which #243 made
 * idempotent, so a retry costs one duplicate request instead of a duplicate
 * report - and the alternative, dropping the item once the report lands,
 * would lose the photo on every hiker whose signal died between the two
 * requests, which out here is most of them.
 *
 * The exception is a refusal retrying cannot fix. The report is already
 * filed by then, so continuing to fail the item would tell a hiker their
 * report is "waiting to send" about one a moderator can already see - a
 * durable lie in exchange for bytes the server will never accept. So the
 * photo is dropped and the item completes.
 *
 * **One of those refusals is ordinary: a 409 because a moderator has already
 * decided on the report** (#1918 item 1). It happens when the report was
 * filed, its photo was still queued here, and the decision came first. The
 * photo is dropped, the item completes, and nothing tells the hiker.
 *
 * The other codes should be unreachable, and it is worth being exact about
 * why, because a swallowed failure is worth suspecting. lib/reportPhoto.ts
 * has already made each impossible: 415 needs a content type other than JPEG,
 * which is what the canvas encodes; 413 needs more than 2 MB, which is the
 * ladder's exit condition; 400 needs an empty body, which an encoded canvas
 * is not. For those three this is a valve for a bug in this app's own
 * preparation step, not a path a working client takes.
 */
async function sendReportPhoto(
  reportId: string,
  photo: Blob,
  index: number,
): Promise<boolean> {
  try {
    await authedFetchBytes(`/reports/${reportId}/photos/${index}`, photo)
    return true
  } catch (error) {
    // False rather than a throw: the caller uses it to keep the numbering
    // dense over a photo that will never be stored - see the loop above.
    if (error instanceof ApiError && PERMANENTLY_UNACCEPTABLE_PHOTO.has(error.status))
      return false
    throw error
  }
}

/** The statuses that mean this photo will never be accepted, however often it
 *  is offered. NOT 503 - that is "no bucket on this deployment yet", which is
 *  precisely the case worth waiting out.
 *
 *  409 joined them with the photo set (#1439): it is the server saying the
 *  index is out of sequence or past `MAX_REPORT_PHOTOS`, or that a moderator
 *  has decided on the report (#1918 item 1), and none of those becomes
 *  acceptable by asking again. It is also the one that must not block the photos
 *  behind it - a client capped higher than the server would otherwise queue a
 *  report forever over its seventh picture. */
const PERMANENTLY_UNACCEPTABLE_PHOTO = new Set([400, 409, 413, 415])

/**
 * Sends one queued app-failure report (#848).
 *
 * `openFetch` rather than `authedFetch`, which is the whole difference: this
 * is the one write in the app that goes without an account. Signed out,
 * `authedFetch` would throw `NotSignedInError` before spending a request and
 * the report would wait in the queue for an account the hiker has no other
 * reason to make.
 *
 * `authored_at` travels for the same reason it does on a report, and it
 * matters at least as much here: this report is written where the app broke,
 * which is where there is no signal, so days between writing and sending is
 * the ordinary case rather than the edge one.
 */
export async function sendAppFailure(item: OutboxItem): Promise<void> {
  await openFetch('/app-failures', {
    method: 'POST',
    // Idempotent on `id`, exactly as `/reports` is - the request that commits
    // and whose response never arrives is the ordinary one-bar failure.
    body: JSON.stringify({
      ...item.appFailure,
      id: item.id,
      authored_at: item.authoredAt,
    }),
  })
}

/**
 * Sends one queued field note (features/FIELD_NOTES.md).
 *
 * `observed_at` is the item's authored time, and it carries the same weight
 * `authored_at` does on a report: a quick tap at a spring on Monday that
 * flushes in town on Thursday has to read as Monday, or the freshness
 * signal this whole surface produces is a lie about its own subject.
 */
export async function sendFieldNote(item: OutboxItem): Promise<void> {
  await authedFetch('/field-notes', {
    method: 'POST',
    // `id` is the idempotency key, exactly as on `/reports` - the server
    // returns the stored note instead of filing a second one.
    body: JSON.stringify({
      ...item.fieldNote,
      id: item.id,
      observed_at: item.authoredAt,
    }),
  })

  // Then the bytes, if there are any (#879) - the two-phase flush #369
  // established, and the order is the point: the note carries the
  // observation, so a photo that never uploads costs the picture and never
  // the sentence about the spring. A throw here leaves the whole item
  // queued, and the re-send is harmless: the note upserts on its id and the
  // object overwrites at a key derived from that same id.
  if (item.photo !== undefined) {
    await authedFetchBytes(
      `/field-notes/${encodeURIComponent(item.id)}/photo`,
      item.photo,
    )
  }
}

/**
 * Sends one queued day of volunteer hours (#761). The draft carries its own
 * `worked_on` date - the claim - so only the idempotency key is added here.
 */
export async function sendVolunteerHours(item: OutboxItem): Promise<void> {
  await authedFetch('/volunteer-hours', {
    method: 'POST',
    body: JSON.stringify({ ...item.volunteerHours, id: item.id }),
  })
}

/**
 * Files a closure somebody walked up to (#832).
 *
 * `reported_at` travels, and is the reason this is not a two-line inline
 * fetch: the outbox stores when the closure was WRITTEN, and the sheet ages
 * a closure by exactly that field. A closure queued at a washout on Monday
 * and flushed in town on Thursday must not arrive claiming to be three days
 * fresher than it is.
 */
export async function sendClosure(item: OutboxItem): Promise<void> {
  await authedFetch('/closures', {
    method: 'POST',
    body: JSON.stringify({
      ...item.closure,
      id: item.id,
      reported_at: item.authoredAt,
    }),
  })
}

/**
 * Sends one completed challenge item (#1780). `authored_at` travels for the
 * reason `sendClosure`'s `reported_at` does: the server stores when the tag
 * was made, not when the phone found signal, so a tag queued on the last
 * evening of the window and flushed in town a week later still reads as
 * made inside it. The server judges nothing by it - it once answered with a
 * `late` flag, which told any caller whether an id had an owner and a date,
 * and was taken out.
 */
export async function sendChallengeTag(item: OutboxItem): Promise<void> {
  await authedFetch('/challenges/tags', {
    method: 'POST',
    body: JSON.stringify({
      ...item.challengeTag,
      id: item.id,
      authored_at: item.authoredAt,
    }),
  })
}

/** Takes back a challenge tag, or every tag on a challenge (#1780). The
 *  server answers 204 whether or not there was one, so a resend after a lost
 *  response is harmless. */
export async function sendChallengeUntag(item: OutboxItem): Promise<void> {
  const untag = item.challengeUntag
  if (untag === undefined) return
  const challenge = encodeURIComponent(untag.challenge_id)
  await authedFetch(
    untag.item_id === null
      ? `/challenges/${challenge}/tags`
      : `/challenges/${challenge}/items/${encodeURIComponent(untag.item_id)}/tag`,
    { method: 'DELETE' },
  )
}

/** Sends one challenge entry (#1780) - the only thing about a hiker a club
 *  ever receives, and only because they pressed send. */
export async function sendChallengeEntry(item: OutboxItem): Promise<void> {
  const entry = item.challengeEntry
  if (entry === undefined) return
  const { challenge_id: challengeId, ...body } = entry
  await authedFetch(`/challenges/${encodeURIComponent(challengeId)}/entries`, {
    method: 'POST',
    body: JSON.stringify({ ...body, id: item.id }),
  })
}

/**
 * Sends one queued outbox item, whatever it carries.
 *
 * The outbox holds nine kinds of item now: condition reports (the original
 * cargo), photo actions (#577/#579 - share, withdraw, report), app-failure
 * reports (#848), field notes (features/FIELD_NOTES.md), volunteer hours
 * (#761), closures (#832), and challenge tags, their removals and entries
 * (features/CHALLENGES.md). One dispatcher, so `flushOutbox` keeps its single `send` seam and
 * the queue stays one queue - a hiker's unsent work is one list.
 */
export async function sendOutboxItem(item: OutboxItem): Promise<void> {
  if (item.action !== undefined) return sendPhotoAction(item.action, item.photo)
  if (item.appFailure !== undefined) return sendAppFailure(item)
  if (item.fieldNote !== undefined) return sendFieldNote(item)
  if (item.volunteerHours !== undefined) return sendVolunteerHours(item)
  if (item.closure !== undefined) return sendClosure(item)
  if (item.challengeTag !== undefined) return sendChallengeTag(item)
  if (item.challengeEntry !== undefined) return sendChallengeEntry(item)
  if (item.challengeUntag !== undefined) return sendChallengeUntag(item)
  return sendReport(item)
}

async function sendPhotoAction(
  action: PhotoAction,
  photo: Blob | undefined,
): Promise<void> {
  const base = `/waypoints/${encodeURIComponent(action.poiId)}/photos`

  switch (action.kind) {
    case 'poi_photo_share': {
      try {
        // The two-phase flush #369 established: the row first, the bytes
        // second, either half retry-safe (the row upserts on its identity,
        // the object overwrites at its derived key).
        await authedFetch(base, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ taken: action.taken, flagged: action.flagged }),
        })
      } catch (error) {
        // 409 is "no trail name on the account yet". The sheet only offers
        // a share when the device holds one, so this is a sync gap that
        // heals itself - rethrown as a PLAIN error so the generic
        // classifier's 409 entry (written for duplicate report ids) cannot
        // mark it permanently failed with the wrong sentence.
        if (error instanceof ApiError && error.status === 409) {
          throw new Error('The account has no trail name yet; retried once it does.')
        }
        throw error
      }
      if (photo !== undefined) await authedFetchBytes(`${base}/mine`, photo)
      return
    }
    case 'poi_photo_withdraw':
      try {
        await authedFetch(`${base}/mine`, { method: 'DELETE' })
      } catch (error) {
        // Already gone is a wish already granted.
        if (error instanceof ApiError && error.status === 404) return
        throw error
      }
      return
    case 'poi_photo_report':
      try {
        await authedFetch(`${base}/${encodeURIComponent(action.photoId)}/report`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ reason: action.reason }),
        })
      } catch (error) {
        // The photo rolled out, was withdrawn, or was already taken down
        // between the report being written and the flush reaching signal.
        // Whatever removed it, the report's purpose is served.
        if (error instanceof ApiError && error.status === 404) return
        throw error
      }
      return
  }
}

/** Like `authedFetch`, but sends raw bytes rather than JSON. */
async function authedFetchBytes(path: string, body: Blob): Promise<Response> {
  const token = await accessToken()
  if (token === null) throw new NotSignedInError()

  return apiFetch(path, {
    method: 'PUT',
    body,
    headers: {
      // Stated rather than left to the Blob's own type, which is whatever
      // `toBlob` happened to set. The server checks this header and refuses
      // anything else, so guessing is not an option available to us.
      'Content-Type': PHOTO_CONTENT_TYPE,
      Authorization: `Bearer ${token}`,
    },
  })
}

// An ALLOWLIST, and that is the whole design (#266).
//
// This began as "every 4xx except 401/408/429 is permanent", which stranded a
// report on any status nothing in this stack produces - a captive portal, a
// WAF or a proxy answering 400/451/494 would mark the entire queue
// unsendable, in exactly the network conditions this app exists for. It also
// contradicted the rule written directly below it.
//
// So only the two statuses THIS backend actually returns and means are here.
// Everything else - including 4xx codes that sound final - is somebody else's
// infrastructure talking, and gets retried:
//
//   401  the token was rejected; Supabase refreshes in the background.
//   403  create_report has no role gate, so this is never ours.
//   408  a network symptom wearing a 4xx.
//   413  `POST /reports` enforces no size limit. The photo endpoint does,
//        but a photo refused for size is handled where it happens
//        (`sendReportPhoto`) rather than here, because by then the report
//        itself has already been filed and must not be marked unsendable.
//   429  explicitly "later".
//
// Written for a hiker reading a phone on a ridge, not for a log: each says
// what happened and, where there is one, what they can do about it.
const PERMANENT_REASONS: Record<number, string> = {
  // The likeliest of the two, and partly fixable from their side: the server
  // refuses an authored time more than five minutes ahead, so a phone whose
  // clock runs fast has every report refused.
  //
  // Careful about what this promises. `authored_at` is stamped once when the
  // report is written and is deliberately never re-derived - a report written
  // Monday must still read as Monday when it flushes on Thursday. So fixing
  // the clock does NOT rewrite an already-queued item: it becomes acceptable
  // when real time catches up to the timestamp it is carrying. For a phone
  // seven minutes fast that is a couple of minutes; for one set a day ahead
  // it is a day. Saying "then try again" flatly was a promise this cannot
  // keep.
  422: 'Its date is in the future, so the server would not take it. Check your phone’s clock — if it was far out, this one may not send until that time has passed.',
  409: 'The server already has a different report filed under this one’s id.',
}

/**
 * A challenge entry's or tag's refusals are sentences the server wrote for
 * the hiker (backend/app/routers/trail_challenges.py's NOT_TAKING_ENTRIES,
 * ALREADY_SENT and the per-hiker tag cap, and app/core/trail_challenge.py's
 * closed_sentence, whose docstring says the phone shows it verbatim). They
 * arrive as 409s, and PERMANENT_REASONS' 409 - "a different report filed
 * under this one's id" - would tell somebody whose club is not taking
 * entries, or whose tag hit the cap, that their report collided. Matched by
 * opening words because they are the contract the backend's tests hold
 * (test_routers_trail_challenges.py); a sentence this list does not know
 * falls through to the generic reason, never to silence.
 */
const HIKER_SENTENCE =
  /^(This challenge['’]s club is not taking entries|You have already sent an entry|Entries for this challenge closed|This account has more challenge tags)/

/**
 * The sentence a refused request's server wrote, or `fallback`.
 *
 * For screens whose reader is an admin (the org console): FastAPI puts a
 * route's own refusal in `detail` as a string, and that sentence - "Ask
 * OurHike to remove one you no longer need before saving another", "This
 * organization's entries are held until somebody at it is confirmed
 * again" - is what the admin needs. `ApiError.message` is
 * "POST /clubs/… failed: 409", which the console showed instead (second
 * Challenges review, 2026-10-01). A validation failure's `detail` is a list,
 * not a sentence, and gets the fallback.
 */
export function refusalSentence(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    const detail = (error.detail as { detail?: unknown } | null)?.detail
    if (typeof detail === 'string' && detail.trim() !== '') return detail
  }
  return error instanceof Error ? error.message : fallback
}

function hikerSentence(error: ApiError): string | null {
  if (error.status !== 409) return null
  const detail = (error.detail as { detail?: unknown } | null)?.detail
  return typeof detail === 'string' && HIKER_SENTENCE.test(detail) ? detail : null
}

// The backend returns 422 for two unrelated reasons, and the entry above is
// written for only one of them (#412).
//
//   1. The `authored_at` refusal, which is this app's own rule and is about
//      the hiker's clock.
//   2. Request validation - a field this build does not send, a value this
//      build still sends and the server has stopped accepting. That is
//      version skew: an old client meeting a newer API, which RELEASING.md
//      §8c's support window exists to bound and cannot prevent past its edge.
//
// They want opposite handling. The clock case is about this one report and
// resolves when real time catches up. Skew is about the whole app, resolves
// when it updates, and telling somebody to check their clock sends them to
// look at a setting that is fine.
//
// Told apart by which field the server named. FastAPI reports validation
// failures as `detail: [{loc: [...], ...}]`, and the `authored_at` rule -
// being a field validator on ReportCreate - names that field in `loc`.
// backend/tests/test_report_authored_at_contract.py pins that shape from the
// other side, because this is a cross-boundary assumption and the client
// cannot notice on its own if the body ever changes.
const AUTHORED_AT_FIELD = 'authored_at'

/** The version-skew message. Exported so tests name it once. */
export const OUTDATED_CLIENT_REASON =
  'This version of the app is too old for the server to accept it. Update the app when you have signal, then try again — your report is kept until you do.'

function namesAuthoredAt(detail: unknown): boolean {
  if (typeof detail !== 'object' || detail === null) return false
  const entries = (detail as { detail?: unknown }).detail
  if (!Array.isArray(entries)) return false

  return entries.some((entry) => {
    const loc = (entry as { loc?: unknown })?.loc
    return Array.isArray(loc) && loc.includes(AUTHORED_AT_FIELD)
  })
}

/**
 * Whether a failed send is worth retrying: a sentence to show the hiker if
 * it is not, or null if it is.
 *
 * The distinction exists because `flushOutbox` treated every failure the
 * same, so a report the server would never accept sat in the queue saying
 * "waiting to send" forever, indistinguishable from one waiting for signal
 * (#243). Anything unrecognised is treated as retryable: keeping a report
 * that might yet go is cheaper than stranding one that would have.
 */
export function permanentFailureReason(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null

  const written = hikerSentence(error)
  if (written !== null) return written

  // A 422 that does not name `authored_at` is validation failing on some
  // other field, which this build cannot fix by trying again - but a newer
  // build can, so the message says so and `flushOutbox` retries it once the
  // app version changes rather than stranding it for good.
  if (error.status === 422 && !namesAuthoredAt(error.detail)) {
    return OUTDATED_CLIENT_REASON
  }

  return PERMANENT_REASONS[error.status] ?? null
}

// --- Moderation (#235) ----------------------------------------------------
//
// The queue could be acted on and read by the backend long before anything
// here could call it, so a `bad_hikers` report - one about being followed on
// trail - reached the audience `internal_only` names only if somebody ran
// curl. These are the calls the moderator screen makes.
//
// Every one of them is `authedFetch`: the backend gates all five behind
// `require_role(maintainer, club_admin)`, and this is the first place the
// client has ever cared what a role is.

/** The signed-in user's own profile. Only `role` is read today; the rest is
 *  what `GET /profiles/me` returns and is declared so it is not re-guessed. */
export interface ProfileSummary {
  id: string
  role: 'hiker' | 'maintainer' | 'club_admin'
  display_name: string | null
}

export async function fetchMyProfile(signal?: AbortSignal): Promise<ProfileSummary> {
  // Not `readFetch`: this endpoint IS the identity, so without a token there
  // is no question to ask, and a 401 is the honest answer rather than a
  // guess at an anonymous default.
  const response = await authedFetch('/profiles/me', { method: 'GET', signal })
  return (await response.json()) as ProfileSummary
}

/**
 * A report as a MODERATOR sees it - the whole record, not the public subset.
 *
 * Wider than `ReportSummary` deliberately, and the extra fields are the ones
 * the decision actually turns on: the note and the photo are the evidence,
 * `visibility` is what says this is an incident note about a person rather
 * than a blowdown, and `severity` is what a verify may change.
 */
export interface QueuedReport extends ReportSummary {
  visibility: 'public' | 'internal_only' | 'club_only'
  photo_url: string | null
  /**
   * How many photos this report holds (#1439) - the whole set, fetched one
   * index at a time through `fetchReportPhotoLink`.
   *
   * `| null` AS WELL AS OPTIONAL, and the null is what carries the meaning
   * here: a server running the previous release does not send this field at
   * all, and backend/tests/test_client_response_contract.py reads nullability
   * rather than TypeScript's `?`, on the grounds that a client type which
   * says always-present about a field that can be absent is a type that lies.
   *
   * The reader's fallback is the one inference the data supports: a row with
   * a `photo_url` has exactly one object, which is also what the migration's
   * own backfill says about the same row.
   */
  photo_count?: number | null
  /**
   * Where the hiker said this was, in their own words (#1439, D16), or null.
   *
   * Present only on a report with no coordinates and no `poi_id` - which is
   * exactly the report a moderator cannot place any other way, so the queue
   * is the one surface that must not drop it. Never geocoded: a moderator
   * reads the words and places it, and the app does not guess.
   */
  place_words?: string | null
  /**
   * How the report came by its coordinates (#1563), or null for a row an
   * older client filed: `poi` for a named waypoint, `gps` for the phone's own
   * fix, `map` for a spot marked by hand. Optional as well as nullable, for
   * `photo_count`'s reason: a server on the previous release does not send it.
   */
  location_source?: 'poi' | 'gps' | 'map' | null
  /** The platform's stated radius for a `gps` fix, metres, or null. */
  location_accuracy_m?: number | null
  /** How many seconds old a `gps` fix was when the report took it, or null. */
  location_fix_age_s?: number | null
  /**
   * The name the hiker put to the report and which of their two names it is
   * (#1563), or null: withheld from everyone but the reporter and a moderator,
   * like `reporter_id`, and absent on a report signed with nothing.
   */
  signed_name?: string | null
  signed_name_kind?: 'trail' | 'real' | null
  /** Whether the hiker said a club may contact them about it. Null on a
   *  response that withholds it; the server's own default is false. */
  contact_ok?: boolean | null
  reporter_id: string | null
}

/** A closure awaiting review. A line along the trail rather than a pin, which
 *  is why it is a different shape and not a flag on the rows above. */
export interface QueuedClosure {
  id: string
  reason_type: ClosureReason
  note: string | null
  status: ClosureStatus
  start_mile_marker: number
  end_mile_marker: number
  reported_at: string
}

export interface ModerationQueue {
  reports: QueuedReport[]
  closures: QueuedClosure[]
}

/**
 * Everything waiting on a moderator.
 *
 * **Throws rather than returning an empty queue**, for the same reason
 * `fetchReports` does: "nothing is waiting" and "I could not ask" draw the
 * same empty screen and mean opposite things. Here the wrong one of those
 * tells a moderator there are no unreviewed safety reports.
 */
export async function fetchModerationQueue(
  signal?: AbortSignal,
): Promise<ModerationQueue> {
  const response = await authedFetch('/moderation/queue', { method: 'GET', signal })
  return (await response.json()) as ModerationQueue
}

/**
 * Verify a report, optionally saying something about its severity.
 *
 * **`severity` is omitted unless the moderator chose one, and that is not a
 * formality (#251).** The backend treats an absent field as "said nothing"
 * and an explicit `normal` as a de-escalation. Sending `normal` by default
 * would silently clear a `serious` flag another moderator set - which is the
 * flag that puts a warning pin on every phone on the trail.
 */
export async function verifyReport(
  reportId: string,
  severity?: 'normal' | 'serious',
): Promise<void> {
  await authedFetch(`/reports/${reportId}/verify`, {
    method: 'POST',
    body: JSON.stringify(severity === undefined ? {} : { severity }),
  })
}

export async function dismissReport(reportId: string): Promise<void> {
  await authedFetch(`/reports/${reportId}/dismiss`, { method: 'POST', body: '{}' })
}

/**
 * A URL that fetches one report's photo, good for a few minutes (#385).
 *
 * **The reason this is not just `<img src={apiUrl('/reports/x/photo')}>`.**
 * That endpoint uses optional auth and an `<img>` cannot carry a token, so
 * the request goes out anonymous and gets the PUBLIC answer - which for an
 * `internal_only` `bad_hikers` photo is a 404 that renders as a broken image.
 * A moderator would have no way to tell "there is no evidence" from "there is
 * evidence and you are not being shown it", on the one screen built to tell
 * those apart.
 *
 * So the token travels here, on a `fetch` that can carry it, and the URL it
 * answers with goes in `src`. Images are exempt from CORS, so nothing new is
 * needed on the private photo bucket - fetching the bytes cross-origin
 * instead would have needed a CORS policy on the one bucket whose whole
 * design is that nothing reaches it without a check.
 *
 * `readFetch`, not `authedFetch`: the endpoint answers an anonymous caller
 * for a public photo, and a hiker looking at their own report is signed in
 * without being a moderator. The token goes when there is one.
 *
 * **Throws on refusal rather than returning null**, so a caller cannot draw
 * "no photo" over a photo it was refused - the whole failure this replaces.
 */
export async function fetchReportPhotoLink(
  reportId: string,
  /** Which of the report's photos (#1439). One-based, as the keys are. */
  index = 1,
  signal?: AbortSignal,
): Promise<{ url: string; expiresIn: number }> {
  const response = await readFetch(`/reports/${reportId}/photos/${index}/link`, signal)
  const body = (await response.json()) as { url: string; expires_in: number }
  return { url: body.url, expiresIn: body.expires_in }
}

export async function verifyClosure(closureId: string): Promise<void> {
  // No body. A closure is born `closed`, so verifying one says everything
  // that needs saying; the optional `status` covers confirming a reroute,
  // which is a judgment this screen does not yet offer.
  await authedFetch(`/closures/${closureId}/verify`, { method: 'POST', body: '{}' })
}

export async function dismissClosure(closureId: string): Promise<void> {
  await authedFetch(`/closures/${closureId}/dismiss`, { method: 'POST', body: '{}' })
}

/**
 * One entry in the field-note moderation queue (backend FlaggedNoteOut):
 * the note - with `reporter_id`, which the queue alone gets, because a
 * pattern of abuse is a pattern across one account's notes - how many
 * people flagged it, what they said, and whether it is currently hidden.
 */
export interface NoteQueueEntry {
  note: NoteSummary & {
    reporter_id: string | null
    /** True when a nudity flag is holding this note's photo from every
     *  public read (#879). Privileged-only, which is why it appears on the
     *  queue's shape and not on the card's. */
    photo_held?: boolean
  }
  flag_count: number
  reasons: string[]
  hidden: boolean
}

/** The one human glance a held note photo is waiting for (#879).
 *
 *  Not a takedown: a photo that should come down comes down with its note,
 *  through `hideFieldNote`, because a note whose photo was the problem is a
 *  note somebody wrote to carry that photo. */
export async function reviewNotePhoto(noteId: string): Promise<NoteQueueEntry['note']> {
  const response = await authedFetch(
    `/field-notes/${encodeURIComponent(noteId)}/photo/review`,
    { method: 'POST', body: '{}' },
  )
  return (await response.json()) as NoteQueueEntry['note']
}

/**
 * The caller's own logbook (#761), every state included - the dashboard
 * computes and labels its totals from this (lib/volunteerHours.ts owns
 * which states count, per the 2026-08-20 decision).
 */
export async function fetchMyVolunteerHours(
  signal?: AbortSignal,
): Promise<VolunteerHoursSummary[]> {
  const response = await authedFetch('/volunteer-hours/mine', { method: 'GET', signal })
  return (await response.json()) as VolunteerHoursSummary[]
}

export async function fetchNoteQueue(signal?: AbortSignal): Promise<NoteQueueEntry[]> {
  const response = await authedFetch('/moderation/field-notes', { method: 'GET', signal })
  return (await response.json()) as NoteQueueEntry[]
}

export async function hideFieldNote(noteId: string): Promise<NoteQueueEntry> {
  const response = await authedFetch(`/field-notes/${encodeURIComponent(noteId)}/hide`, {
    method: 'POST',
    body: '{}',
  })
  return (await response.json()) as NoteQueueEntry
}

export async function unhideFieldNote(noteId: string): Promise<NoteQueueEntry> {
  const response = await authedFetch(
    `/field-notes/${encodeURIComponent(noteId)}/unhide`,
    {
      method: 'POST',
      body: '{}',
    },
  )
  return (await response.json()) as NoteQueueEntry
}

/**
 * One row of the hours confirmation queue (#877): a record whole, plus the
 * `user_id` that `/volunteer-hours/mine` has no reason to carry and this
 * surface cannot work without - a club admin confirming an hour is standing
 * behind a specific person's word, and a row that will not say whose is a
 * row nobody can responsibly confirm.
 *
 * It is the only identifier here, and it is deliberately not joined to a
 * name: the backend has no such join to offer, and inventing a display name
 * client-side would put a person's identity on a screen the server never
 * agreed to publish.
 */
export interface VolunteerHoursQueueEntry extends VolunteerHoursSummary {
  user_id: string
}

/** Everything still waiting on a club's word, oldest work first - the
 *  server's order, which this must not re-sort: "oldest first" is the
 *  fairness rule (a claim filed in April is not outranked by one filed
 *  yesterday), and a client that re-ordered would quietly replace it. */
export async function fetchHoursQueue(
  signal?: AbortSignal,
): Promise<VolunteerHoursQueueEntry[]> {
  const response = await authedFetch('/volunteer-hours/queue', {
    method: 'GET',
    signal,
  })
  return (await response.json()) as VolunteerHoursQueueEntry[]
}

/** A club stands behind the number. Set once on the server - who FIRST
 *  granted it is what an audit needs - so a second confirm is harmless. */
export async function confirmVolunteerHours(
  recordId: string,
): Promise<VolunteerHoursQueueEntry> {
  const response = await authedFetch(
    `/volunteer-hours/${encodeURIComponent(recordId)}/confirm`,
    { method: 'POST', body: '{}' },
  )
  return (await response.json()) as VolunteerHoursQueueEntry
}

/** A club declines to. Under the 2026-08-20 decision (claimed counts until
 *  disputed) this is the REMOVAL action - the record drops out of every
 *  total - and the record itself stays, visible to the volunteer, because a
 *  dispute is a disagreement to take up with the club, not an erasure. */
export async function disputeVolunteerHours(
  recordId: string,
): Promise<VolunteerHoursQueueEntry> {
  const response = await authedFetch(
    `/volunteer-hours/${encodeURIComponent(recordId)}/dispute`,
    { method: 'POST', body: '{}' },
  )
  return (await response.json()) as VolunteerHoursQueueEntry
}

/**
 * One row of the photo half of the queue (#579): `PoiPhotoSummary`'s
 * fields plus what a moderator's decision needs. `held` is the one state
 * where a photo exists and no hiker can see it - a nudity flag waiting on
 * its one human glance (#837) - and it sorts first because nothing is
 * published while it waits.
 */
export interface PoiPhotoQueueEntry extends PoiPhotoSummary {
  /** ISO 8601, UTC-designated - when the share landed. */
  shared_at: string
  flagged: string | null
  held: boolean
  reported_reason: string | null
}

export async function fetchPhotoQueue(
  signal?: AbortSignal,
): Promise<PoiPhotoQueueEntry[]> {
  const response = await authedFetch('/moderation/poi-photos', { signal })
  return (await response.json()) as PoiPhotoQueueEntry[]
}

async function photoQueueAction(
  photoId: string,
  verb: string,
): Promise<PoiPhotoQueueEntry> {
  const response = await authedFetch(
    `/moderation/poi-photos/${encodeURIComponent(photoId)}/${verb}`,
    { method: 'POST', body: '{}' },
  )
  return (await response.json()) as PoiPhotoQueueEntry
}

/** Make this one of the place's pinned three. A 409 is the cap: the place
 *  already has three pins, and choosing which comes down is the person's
 *  call, not recency's. */
export async function pinPhoto(photoId: string): Promise<PoiPhotoQueueEntry> {
  return photoQueueAction(photoId, 'pin')
}

export async function unpinPhoto(photoId: string): Promise<PoiPhotoQueueEntry> {
  return photoQueueAction(photoId, 'unpin')
}

/** "Leave it in the twelve": one human looked, the photo is fine where it
 *  is. Clears a hold and answers a report without acting on it. */
export async function reviewPhoto(photoId: string): Promise<PoiPhotoQueueEntry> {
  return photoQueueAction(photoId, 'review')
}

/** The takedown - "Refuse it" on the queue. */
export async function dismissPhoto(photoId: string): Promise<PoiPhotoQueueEntry> {
  return photoQueueAction(photoId, 'dismiss')
}

// --- Preferences (#891, features/ACCOUNT_SYNC.md phase A) ------------------
//
// `GET`/`PUT /preferences/me` have been implemented, strictly validated and
// covered by two backend test files since long before anything called them.
// This is the calling half. The reconciliation - when to pull, when to push,
// what a 404 means - is lib/preferencesSync.ts; these two functions are the
// wire and nothing else.

/** The synced blob as the server returns it: every preference, plus the one
 *  field only the server can assign. */
export interface SyncedPreferences extends UserPreferences {
  updated_at: string
}

/**
 * The account's preferences, or null when the account has none yet.
 *
 * **Null is not an error, and this is the one endpoint in this file where a
 * 404 is a routine answer.** The router says so itself: *"404 until the
 * client's first PUT establishes a row - there is nothing to sync down
 * before that."* Every other read here throws on 404 because a missing
 * resource means something went wrong; here it means the hiker has simply
 * never synced.
 *
 * `authedFetch` rather than `readFetch`: these are one person's settings, so
 * there is no anonymous answer to give.
 */
export async function fetchSyncedPreferences(
  signal?: AbortSignal,
): Promise<SyncedPreferences | null> {
  try {
    const response = await authedFetch('/preferences/me', { signal })
    return (await response.json()) as SyncedPreferences
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null
    throw error
  }
}

/**
 * Replace the account's preferences with this device's.
 *
 * A full replace rather than a patch, matching the router's upsert. What is
 * sent is exactly `PREFERENCE_KEYS` and nothing else: the schema is
 * `extra="forbid"`, so one invented key is a 422 for this hiker's every
 * sync, not a dropped field (#242). `pickSyncedPreferences` is what makes
 * that true by construction rather than by remembering.
 */
export async function pushPreferences(
  preferences: UserPreferences,
): Promise<SyncedPreferences> {
  const response = await authedFetch('/preferences/me', {
    method: 'PUT',
    body: JSON.stringify(pickSyncedPreferences(preferences)),
  })
  return (await response.json()) as SyncedPreferences
}

/**
 * The blob reduced to the keys the schema knows.
 *
 * A guard against the one failure this endpoint has already had. Anything
 * that ever hands a preferences-shaped object to `pushPreferences` - a
 * spread with an extra property, a future local-only field - is stripped
 * here rather than rejected wholesale by the server. `PREFERENCE_KEYS` is
 * derived from `DEFAULT_PREFERENCES`, and the backend contract test pins
 * that list against the schema, so this cannot quietly send too little
 * either.
 */
function pickSyncedPreferences(preferences: UserPreferences): UserPreferences {
  return Object.fromEntries(
    PREFERENCE_KEYS.map((key) => [key, preferences[key]]),
  ) as unknown as UserPreferences
}

// --- Trips and the planned hike (#892, ACCOUNT_SYNC.md phase B) ------------

/** One trip as this device is offering it. `document` is null on a delete. */
export interface TripUpload {
  id: string
  document: unknown | null
  base_updated_at: string | null
  deleted: boolean
}

/** One trip as the server holds it now. A null `document` with a
 *  `deleted_at` is a tombstone, and it is a row to ACT on rather than
 *  ignore: it is how the hiker's own delete reaches this device. */
export interface SyncedTripRow {
  id: string
  document: unknown | null
  updated_at: string
  deleted_at: string | null
}

export interface SyncedHike {
  start_mile: number | null
  end_mile: number | null
  updated_at: string
}

/** One long hike as this device is offering it (#1317). `document` is null
 *  when the hiker forgot it - `removeHike`'s act, travelling. */
export interface LongHikeUpload {
  id: string
  document: unknown | null
  base_updated_at: string | null
  deleted: boolean
}

/** One long hike as the server holds it now. A null `document` with a
 *  `deleted_at` is a tombstone, and a row to ACT on. */
export interface SyncedLongHikeRow {
  id: string
  document: unknown | null
  updated_at: string
  deleted_at: string | null
}

/** Which long hike the account says the hiker is in. A null `hike_id` is a
 *  real answer - they left the long-hike state - where the whole object
 *  being null means no device has ever said. */
export interface SyncedActiveHike {
  hike_id: string | null
  updated_at: string
}

export interface TripSyncRequest {
  since: string | null
  trips: TripUpload[]
  /** The long hikes this device changed (#1317). Omitted when there are
   *  none, which every build before #1317 does implicitly. */
  hikes?: LongHikeUpload[]
  /** Omitted entirely when this device has nothing to say about which hike
   *  it is in - distinct from a null `hike_id`, which is the hiker leaving
   *  the long-hike state. */
  active_hike?: {
    hike_id: string | null
    base_updated_at: string | null
  }
  /** Omitted entirely when this device has nothing to say about the planned
   *  hike. Distinct from a hike with both miles null, which is the hiker
   *  having cleared it - the server treats the two differently on purpose. */
  hike?: {
    start_mile: number | null
    end_mile: number | null
    base_updated_at: string | null
  }
}

export interface TripSyncResponse {
  now: string
  trips: SyncedTripRow[]
  hike: SyncedHike | null
  /** Long hikes changed elsewhere since the watermark, tombstones included.
   *  Absent from a server that predates #1317, hence the optional. */
  hikes?: SyncedLongHikeRow[]
  active_hike?: SyncedActiveHike | null
  /** How many trips this exchange kept beside an existing one rather than
   *  overwriting. A conflict is a thing that HAPPENED to a hiker's planning,
   *  and #894 is the surface that will say so. */
  conflicts: number
}

/**
 * One exchange: here is what this device did, what did the others do.
 *
 * A single call rather than a read and a write, because splitting it would
 * open a window in which the answer to the second no longer matches the
 * first - see `backend/app/routers/synced_trips.py`.
 */
export async function syncTrips(payload: TripSyncRequest): Promise<TripSyncResponse> {
  const response = await authedFetch('/trips/sync', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return (await response.json()) as TripSyncResponse
}

// --- Day hikes (#976): the trips exchange, mirrored for the other store ----
//
// Same envelope, same rows, same conflict accounting as `/trips/sync`, with
// `day_hikes` as the collection field and ONE deliberate subtraction: no
// planned-hike singleton, because nothing like `ourhike:hike` rides this
// exchange. Day hikes sync from day one (the maintainer's decision,
// 2026-08-25), so this and the backend's `/day-hikes/sync` are being built
// against each other to this mirrored shape.

/** One day hike as this device is offering it. `document` is null on a
 *  delete, exactly as a TripUpload's is. */
export interface DayHikeUpload {
  id: string
  document: unknown | null
  base_updated_at: string | null
  deleted: boolean
}

/** One day hike as the server holds it now. A null `document` with a
 *  `deleted_at` is a tombstone to ACT on - the hiker's own delete arriving
 *  from their other device. */
export interface SyncedDayHikeRow {
  id: string
  document: unknown | null
  updated_at: string
  deleted_at: string | null
}

export interface DayHikeSyncRequest {
  since: string | null
  day_hikes: DayHikeUpload[]
}

export interface DayHikeSyncResponse {
  now: string
  day_hikes: SyncedDayHikeRow[]
  /** How many day hikes this exchange kept beside an existing one rather
   *  than overwriting - a conflict is a thing that HAPPENED, and the surface
   *  that says so (#894's pattern) will read this. */
  conflicts: number
}

/**
 * One exchange: here is what this device did, what did the others do.
 *
 * A single call rather than a read and a write, for `syncTrips`' reason -
 * splitting it would open a window in which the answer to the second no
 * longer matches the first.
 */
export async function syncDayHikes(
  payload: DayHikeSyncRequest,
): Promise<DayHikeSyncResponse> {
  const response = await authedFetch('/day-hikes/sync', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return (await response.json()) as DayHikeSyncResponse
}

// --- Taking it all back, or being rid of us (#895, ACCOUNT_SYNC.md phase E)

/**
 * Everything the account holds, as the backend's own archive shape.
 *
 * `unknown` rather than a typed interface on purpose, and it is the same
 * argument the endpoint makes for having no `response_model`: the archive is
 * generated from the table definitions so that a column added tomorrow
 * appears in it tomorrow. A hand-maintained interface here would be a second
 * field list to keep in step, and TypeScript would not complain when it fell
 * behind — it would just narrow what the client is willing to see. Nothing
 * in this app reads inside it; it is written to a file.
 */
export async function fetchAccountExport(signal?: AbortSignal): Promise<unknown> {
  const response = await authedFetch('/profiles/me/export', { signal })
  return await response.json()
}

/** What the deletion actually did, counted. Mirrors `DeletionReceipt`. */
export interface DeletionReceipt {
  trips_deleted: number
  planned_hikes_deleted: number
  hikes_deleted: number
  preferences_deleted: number
  assignments_released: number
  hours_deleted: number
  app_failure_reports_unlinked: number
  /** What outlived the account, keyed by the words the screen used for it.
   *  Empty when nothing of theirs stayed. */
  kept: Record<string, number>
}

/**
 * Delete the account. There is no undo, and this function has no retry.
 *
 * Every other write in this file is retried by the outbox on failure. This
 * one is not, deliberately: a retry loop against a deletion is a loop that
 * could delete an account somebody had changed their mind about, from a
 * queue they cannot see. A failure comes back to the screen and the hiker
 * presses the button again, which is the only party entitled to decide that.
 */
export async function deleteAccount(): Promise<DeletionReceipt> {
  const response = await authedFetch('/profiles/me', { method: 'DELETE' })
  return (await response.json()) as DeletionReceipt
}

// ---- Supporting OurHike (#1876) ----
//
// The shape the server answers with lives here, beside the other response
// types, so backend/tests/test_client_response_contract.py can hold it to
// `GET /support/me`. The three calls that use it live in lib/supportApi.ts,
// which only deferred screens import: this file is in the launch closure,
// and LAUNCH_BUDGET.md §3 has no room for code a launch never runs.

/**
 * `GET /support/me`'s `status` (#1876). Provider-neutral: which provider
 * holds the payment is `provider`, and nothing here depends on it.
 *
 * - `none`: no paid choice on this account.
 * - `pending`: chosen in the app; the provider has not confirmed a payment.
 * - `active`: the provider says the recurring payment started.
 * - `payment_failed`: a renewal failed and the provider is retrying the
 *   card. Still running: Stop cancels it at once, so no retry can charge.
 * - `paused`: the provider says it exists and is not charging.
 * - `cancel_scheduled`: no more charges; it ends at `period_end`.
 * - `stop_requested`: the hiker pressed Stop and the provider has not yet
 *   said it ended. The backend asks Stripe to stop renewing (or the founder,
 *   by email, if Stripe cannot be reached), and the hiker is emailed when it
 *   is done.
 * - `stopped`: ended - or a pending choice cleared, with nothing charged.
 */
export type SupportStatus =
  | 'none'
  | 'pending'
  | 'active'
  | 'payment_failed'
  | 'paused'
  | 'cancel_scheduled'
  | 'stop_requested'
  | 'stopped'

export interface SupportSummary {
  status: SupportStatus
  amount_cents: number | null
  cadence: 'year' | 'month' | null
  provider: string | null
  /** The provider's name, for the website app only: the store apps never
   *  name a payment provider. */
  provider_label: string | null
  /** The address the provider will know the supporter by. */
  email: string | null
  chosen_at: string | null
  started_at: string | null
  period_end: string | null
  stop_requested_at: string | null
  ended_at: string | null
  /** A recurring payment exists and nothing has ended it. The server's
   *  answer, so the app keeps no copy of the state machine. */
  supporting: boolean
  /** Stop does something. */
  can_stop: boolean
  /** A new choice would be accepted. */
  can_choose: boolean
  /** The "Emails about my support" switch for this support's address: false
   *  when the hiker turned it off, here or from an email's page. */
  support_emails: boolean
}
