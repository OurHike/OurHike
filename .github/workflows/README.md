# The workflows

38 files, 53 jobs (counted 2026-09-17, `python3 -c "import yaml, glob; print(sum(len(yaml.safe_load(open(f)).get('jobs', {})) for f in glob.glob('.github/workflows/*.yml')))"` against the number of files `ls` reports). Each file's header comment is the design record for that
workflow and is the place to find out *why* it is the way it is — this file is
the level above: what exists, what makes each one run, and the three or four
facts that are dangerous to learn by discovering them.

`pipeline/`, `backend/` and `client/` each have a README for the same reason.
This directory went without one until [#680](https://github.com/OurHike/OurHike/issues/680).

## Three things to know before editing anything here

**There are no folders.** GitHub ignores anything nested under
`.github/workflows/` — a workflow in a subdirectory does not fail, it simply
never runs. The directory is flat by platform rule, not by preference, which is
why the only organising lever is naming, and why the families below are a
description rather than a directory layout.

**Renaming a job can hang the merge queue.** Branch protection requires a
*check*, and a check's name is a job's `name:` where it has one and its job id
otherwise — never the workflow's `name:` or its filename. So renaming a job, or
adding a `name:` to one that had none, silently stops the required check
reporting. That does not fail a queue entry; it **hangs** it until the queue
times out and ejects the pull request. The five names in the table below are
load-bearing strings. `.github/expected-protections.yml` is where they are
declared and `.github/tests/test_repository_protections.py` is what checks the
declaration still matches the files — but nothing can catch a rename that
updates both and leaves the GitHub ruleset behind, because no API this
repository reaches can read that ruleset without an optional PAT.

Renaming a *file* is safe by comparison: `expected-protections.yml` names
workflows by filename and the test fails on a stale one. It is still not cheap —
37 references from outside this directory, and 99 places where one workflow
header names another. So files keep the names they have, and the families below are told apart by a
word in front of each workflow's `name:` instead ([#681 — The workflow list
sorts into no families, because two naming conventions disagree about which end
the word goes](https://github.com/OurHike/OurHike/issues/681)).

**A `paths:` filter on a trigger is a trap.** A workflow skipped by a path
filter reports no status at all, and a required check that reports no status
leaves a pull request pending for ever rather than passing it. The three test
workflows scope themselves *inside* the job instead, through
`.github/actions/changed-paths`, so they always run and always finish green.
[TESTING.md](../../TESTING.md) has the full argument.

## The five required checks

These gate `main`. Every one of them triggers on `merge_group:`, which is what
lets it report against a merge queue entry; a required check without that
trigger is the hang described above.

| Check name | Workflow | What it is |
|---|---|---|
| `test` | `client-tests.yml` | the client suite, plus typecheck, lint, format and the build |
| `pytest` | `pipeline-tests.yml` | the pipeline suite — where the trail is drawn and how far along it a hiker is |
| `pytest-postgres` | `backend-tests.yml` | the backend suite against a real Postgres service container |
| `PR has a linked issue` | `pr-issue-link.yml` | CONTRIBUTING.md's tracker rule; the only one about process rather than correctness |
| `Manifest agrees with the workflows` | `settings-manifest.yml` | that `expected-settings.yml` still agrees with this directory |

`Settings are configured` (`settings-configured.yml`) looks like a sixth and
must stay out: it reads the live `secrets` context, which a fork's pull request
never receives, so requiring it would block every outside contributor's pull
request for a reason none of them could fix.
[BRANCHING.md](../../BRANCHING.md) holds the menu and the mechanism;
`.github/expected-protections.yml` holds the declaration and the reasons.

## The seven families

Grouped by what makes a workflow run, which also predicts its permissions,
whether it holds credentials, and whether a failure reaches anyone.

Each heading ends with the family's word, and every workflow in it starts its
`name:` with that word: `name: "Watch: Check deployment"`. GitHub's Actions
sidebar sorts by `name:`, so a family sits together there. A new workflow needs
a row in one table below and the matching word;
`.github/tests/test_workflow_families.py` fails without both.

### Runs because a pull request exists — `PR:`

| | |
|---|---|
| `client-tests.yml` | required check `test` |
| `pipeline-tests.yml` | required check `pytest` |
| `backend-tests.yml` | required check `pytest-postgres` |
| `pr-issue-link.yml` | required check `PR has a linked issue`; reports green on a queue entry without checking, deliberately |
| `settings-manifest.yml` | required check `Manifest agrees with the workflows` |
| `pr-preview.yml` | builds the pull request and deploys it to `pr-<n>.ourhike-preview.pages.dev` |
| `build-shells.yml` | jobs `android` and `ios` — compiles the two native shells, which nothing did before #1193. Not a required check |
| `club-tools-tests.yml` | job `screener` — the Stealth Site Screener's unit tests and lint (`club-tools/atc/streamlit`, #2092 — Add the Stealth Site Screener, ATC's tool for finding FarOut comments that point to stealth campsites, under club-tools/atc/streamlit). Scoped like the three test workflows. Not a required check |

`shard-seam-spike.yml` also triggers on `pull_request`, filtered to its own
paths — it is a spike, and lives in the last family.

### Runs because something landed — `Landed:`

| | |
|---|---|
| `ua.yml` | push to `main` → UA, the environment testers see |
| `pages.yml` | a `v*` tag → production, what hikers install. **Not** a push to `main` — [RELEASING.md](../../RELEASING.md) §2 |
| `migrate.yml` | push to `main` → applies the migration chain to UA, then production `needs: ua` |

The three test workflows also run on a push to `main`, unscoped, as post-merge
validation against the real merge commit. That is what caught the flaky
staleness boundary test in #32, green on the pull request and red on the merge.

### Builds or publishes data — `Data:`

Every job that runs `publish.py` to write a version in the nine publishing
paths shares `concurrency: publish-data`, so two of them can never
interleave; `refresh-reference.yml` publishes through the `build-reference.yml`
run it dispatches, whose `publish` job holds the group. The one exception is
`check-conditions.yml`, whose `publish.py --sidecar` puts one object,
`conditions/data_quality.json`, in place and touches no `latest.json`: each
of its legs holds `conditions-checks-<leg>` instead, a group no publisher
holds, so it never cancels a publisher queued anywhere (#1513 — A queued
publish is silently cancelled when another one joins publish-data, and it
looks like a green build). All
are dispatch-only except `publish-conditions.yml`, `publish-weather.yml` and
`refresh-reference.yml`, and of those only `publish-conditions.yml` writes
production on its schedule.

| | |
|---|---|
| `build-basemap.yml` | vector basemap → `build`, `publish` |
| `build-dem.yml` | DEM archive → `build`, `publish` |
| `build-raster.yml` | raster background → `disabled`, `compute-cells`, `render`, `assemble`, `publish` — **switched off for v2** (#855): the `disabled` job refuses every dispatch in seconds unless `run_despite_withdrawal` is ticked |
| `publish-vector-data.yml` | trails, POIs and the manifest hikers download → `build`, `publish` |
| `publish-conditions.yml` | closures and warnings, on an hourly schedule as well as dispatch → `publish`, one leg per data environment, then `checks`, which starts `check-conditions.yml` once both legs have published and alone holds `actions: write`. The legs hold no group beside the workflow's `publish-data` |
| `check-conditions.yml` | every Elementary check of the hourly lane, over the warehouse each leg's build handed off through its history store, then that leg's `conditions/data_quality.json` → `check`, one leg per data environment; and beside it `parity`, which compares the leg's six `conditions/*` files with today's exporters on the answers that hour's extract received (`pipeline/hourly_parity.py`), red only for a difference, and uploads the result, keys and changed fields only, as `hourly-parity-<leg>`. Dispatch-only, by `publish-conditions.yml`'s `checks` job, with `data_environment` and a required `build_run`; production only from `main` and only while production's hourly leg is on the dbt path. Never a phone file or `latest.json`; each leg holds `conditions-checks-<leg>`, which no publisher holds, so the next build never waits for its checks, and `pipeline/row_history.py`'s "TWO WRITERS, ONE POINTER" keeps their two saves of the leg's history apart |
| `publish-weather.yml` | the NBM forecast for every trail square, one file per cell, and the active NWS alerts over trail squares, to UA only → `build`, `publish` — hourly as well as dispatch, only `publish` holds the group, and either half publishes without the other (#1056) |
| `refresh-reference.yml` | the monthly lane of `pipeline/ELT.md`, its scheduled half: every monthly dlt resource into the private raw store, the raw inputs pinned under `steps/raw_inputs/<raw_run>/`, then a dispatch of `build-reference.yml` with that `raw_run` → `extract`, `pin`, `dispatch`, `refused`. No input; monthly as well as dispatch. Only `dispatch` holds a permission beyond reading, `actions: write`. Shares `raw-lake-monthly` with `build-reference.yml`, so the build it starts waits for it to end |
| `build-reference.yml` | the monthly lane's build from a pin: every mart through `build_marts.py --lane monthly` from a pinned `raw_run`, a release staged on UA from the dbt writers' files, and parity against today's exporters on the same pin, then the retention step over the raw store (`pipeline/prune_raw_store.py`) → `build`, `publish`, `confirm`, `parity`, `parity-report`, `maintain`. Dispatch-only, with one required input, `raw_run`, held to an extract run id's shape, and two with defaults: `retention`, `delete` (the default, so every run deletes what the raw store no longer needs once `confirm` has passed) or `list` (the list alone), and `retention_only`, which skips the build and runs `maintain` alone, keeping `raw_run` as the one UA serves; `refresh-reference.yml` starts it after each pin, and a person can start it on any pinned `raw_run` to try a fix without a new extract. UA only, by a literal. Only `publish` holds `publish-data` |

Three more write or recover one thing on a person's dispatch, and none runs
`publish.py`:

| | |
|---|---|
| `publish-podcasts.yml` | the podcast list → `podcasts/episodes.json` at the bucket root, which no release folder carries (#1683 — Offer podcast episodes picked for the hike, with a one-tap Spotify save and an in-app player). Production needs its own dispatch and the reviewer |
| `archive-nynjtc-sheets.yml` | the footprint of every NYNJTC paper map sheet → one object under `archive/`, a one-off (#1574 — A hiker on NYNJTC ground has nowhere to buy the paper map for where they are) |
| `nynjtc-archive-recovery.yml` | NYNJTC's lost hike photographs and write-ups, read back from the Internet Archive, a one-off that publishes nothing (#1450) |

One more workflow feeds a publish without being one, so it holds its own
group, `extract-notices`, and never `publish-data`:

| | |
|---|---|
| `extract-notices.yml` | every club's and agency's closures and warnings notices into the private raw store, every 4 hours with up to an hour to read, then a write-once copy of what a build reads, which `publish-conditions.yml`'s hourly dbt path adds to its warehouse → `extract`, one leg per environment, production from `main` only and only while `publish-conditions.yml`'s `PRODUCTION_PHONE_FILES` is `dbt`; a `production` dispatch runs that leg alone. Writes no phone file |

And one only ever removes from the raw store, holding the monthly lane's
group, `raw-lake-monthly`, so it never runs beside `refresh-reference.yml` or
`build-reference.yml` (whose `maintain` job, the retention step,
is the raw store's other remover, inside the same group):

| | |
|---|---|
| `purge-person-fields.yml` | the purge of person fields that should never have loaded (`pipeline/purge_person_fields.py`): proves the raw store's current tables hold no person field, lists every other stored object that still holds one, by key with each field's name and counts and never a value, and with `delete=true` deletes exactly those → `purge`. Dispatch-only, its one input the boolean `delete`, default `false`, which `main`'s placeholder carries too (**PR #1827 — Add dispatch-only build-reference.yml and purge-person-fields.yml placeholders to main**). Holds the raw store's key and nothing else. A delete it refuses deletes nothing; one it makes can take the pin UA serves, after which the next promotion needs a fresh UA build |

`publish-vector-data.yml`'s `publish` job and `migrate.yml`'s production job
both run under the `production` environment whenever they will actually
write, which is what makes RELEASING.md §12 — only the maintainer ships — a
GitHub setting rather than a habit. `publish-vector-data.yml`'s `publish`
job does not run at all when nothing could be written — a dry run, or a
ledger-regeneration run that never publishes (#1262) — since gating a run
that structurally cannot ship anything is friction rather than safety.
`build`/`publish` is its own split for the same reason `build-basemap.yml`
and `build-dem.yml` already have one: publish.py no longer needs to be the
runner that built its inputs (#1265), so only the (much shorter) `publish`
job needs to hold `concurrency: publish-data` or wait on the reviewer.

### Watches a live system — `Watch:`

Scheduled. Most of them report by opening, updating and closing a **tracking
issue** rather than by failing the run, because GitHub emails on every failure
of a scheduled workflow and a week-long outage would send seven identical
emails before the eighth was filtered. Alert on transitions, not on runs.

| | reports by | |
|---|---|---|
| `check-deployment.yml` | tracking issue | sends a real `Origin` for every declared origin — the one check that would have caught #427 — and ages the newest `conditions/*` stamp, which is what notices the hourly bake having stopped (#1129) |
| `check-deployed-app.yml` | tracking issue | whether the deployed app draws a trail at all |
| `check-upstream-freshness.yml` | tracking issue | whether ATC and the other upstreams have moved, and whether the extract behind the last `build-reference.yml` run on main that refreshed UA began more than 35 days ago |
| `build-data-release.yml` | job summary | whether the week's upstream movement is worth dispatching a build for (#1314) - `check-upstream-freshness.yml`'s sibling, weekly rather than daily, and reporting to a summary because its answer is a recommendation rather than an alarm. Its scheduled run gives way, planning nothing, once a `build-reference.yml` run on main has refreshed UA; a dispatch still plans |
| `smoke-published.yml` | tracking issue | the published artifacts, weekly |
| `check-pending-approvals.yml` | tracking issue | whether a run is sitting in `waiting` for an approval nobody was told about |
| `check-launch-speed.yml` | tracking issue | whether a launch of the deployed app still fits [features/LAUNCH_BUDGET.md](../../features/LAUNCH_BUDGET.md), timed daily on one CI runner (#1299) |
| `check-note-anchors.yml` | tracking issue | whether a published field note is anchored on a POI id the current release no longer publishes, weekly (#878) |
| `route-disputes.yml` | tracking issue, one per source | whether hikers have reported a waypoint gone often enough that the organization whose data lists it should hear, weekly (#876) |
| `check-auth-redirects.yml` | tracking issue | whether a sign-in can still come back to a declared origin (#488) |
| `schema-drift.yml` | failing the run | both databases against the models; being behind head is normal and never fails |
| `supabase-keepalive.yml` | failing the run | keeps a free-plan project from being paused; also reads all seven tables with the anon key |
| `protections-check.yml` | failing the run | branch protection, environments and labels |
| `settings-configured.yml` | failing the run | that the secrets and variables really exist |
| `analytics-rollup.yml` | tracking issue (production), failing the run | not only a watcher: the nightly usage job (#1902 — Count six usage events with a sealed account id and GPS fix, keep them six months, close each month into a table, and report them per club; [features/EVENTING.md](../../features/EVENTING.md)) moves closed months to each environment's private bucket, recomputes and closes months, deletes raw events past six months, then checks the numbers — names, slices and days in the issue, never a figure. One job per database; production from `main` only, UA from any ref |
| `backup-database.yml` | tracking issue, failing the run | not only a watcher either: production's nightly dump (#1908 — Back production's database up nightly to a private R2 bucket, because Supabase Free keeps no backups), restored into a throwaway Postgres and compared table by table before it is encrypted with `age` and uploaded to its own private bucket; from `main` only, and the log names tables and never a row count |

**Every monitor that reports by tracking issue shares one routine** —
`.github/scripts/tracking-issue.js`, required from each monitor's
`github-script` step. It owns finding the issue by label
*and* title, opening, updating in place, commenting and closing, and the
"first seen" map. What stays with each caller is the verdict — whether this run
is green — and the rendered body.

`check-pending-approvals.yml` alerts on more than the first transition, through
the module's optional `announce` (`analytics-rollup.yml` and
`route-disputes.yml` pass it too). Most of the others watch a single ongoing
condition, where a body update carrying the same outage into its second week is
genuinely not news; `check-pending-approvals.yml`'s keys are *workflow runs*,
one decision each, queued behind one another by `concurrency: publish-data`. So a
new key is itself a transition and gets a comment, and a key that was already
there still does not. #431's rule did not change — what widened is what counts
as a transition.

That line is where it is because of #651, which corrected the all-clear
condition in two of these monitors and needed a *different* correction for
each: `check-deployment.yml` must not close on a run that never checked the
artifacts, `smoke-published.yml` must not let a total outage close the alarm
its own corruption opened. A shared "is it green" would have to be wrong for
one of them, so `healthy` is an input and a test asserts the two conditions
still differ.

First-seen dates live in an HTML-comment marker the module writes and reads.
Before #678 each copy parsed them back out of the markdown table it had just
written, with a regex fitted to that file's column count — so adding a column
would have silently reset that monitor's clock to today, for ever, with the
body still saying "first seen". `.github/tests/test_tracking_issue.py` drives
the real module under `node` and asserts the round trip.

Every scheduled road into the Supabase project has to be on a named roster -
`.github/tests/test_supabase_keepalive_workflow.py`'s `SCHEDULED_ROSTER` -
each entry with its own reason. It used to enforce "exactly one" instead, but
`schema-drift.yml` and `publish-conditions.yml` already reach the project's
databases on their own schedules for reasons that have nothing to do with
keeping it awake, so #656 replaced the single-workflow census with a named
list: a new entrant fails the test until it joins by name, which is the
enforcement "exactly one" claimed and could not deliver. `check-auth-redirects.yml`
joined it the same way (#488). Separately, the test asserts the *keepalive's*
longest gap rather than the cron string it is written as, because
`50 */20 * * *` reads like "every 20 hours" and actually fires 20 hours apart
and then 4.

### Runs when someone is shipping — `Shipping:`

All dispatch-only. [RELEASING.md](../../RELEASING.md) is the process.

| | |
|---|---|
| `release-gate.yml` | asserts §8's gate table before a tag is cut, including that the labels it queries exist |
| `release-notes.yml` | drafts the notes — **never publishes**, per §12 |
| `promote-data.yml` | points an environment's phones at a release UA was tested on, by copying it into place and moving `channels.json`; also the rollback |
| `verify-release.yml` | checks a release after it is out |

### Drafts a pull request and stops — `Draft:`

Scheduled, but never publishes anything itself — the pull request it opens is
the whole deliverable, and a human merging or acting on it is what has any
effect. `release-notes.yml` is the dispatch-only sibling of this shape,
category above; this one is the daily one.

| | |
|---|---|
| `propose-atc-updates.yml` | drafts `pipeline/reference/atc_updates_proposed.json` from what ATC posted that `publish-conditions.yml`'s hourly gate (#963) could not place on its own, and opens (or refreshes) a pull request carrying it — never `reference/atc_updates.json` itself, and never anything a client reads (#463) |

### Runs when someone is debugging or measuring — `Debug:`

All dispatch-only, none of them gates anything.

| | |
|---|---|
| `r2-credentials-check.yml` | whether the R2 credentials still work |
| `supabase-config-check.yml` | the project's auth settings - providers, signing keys. The redirect-allow-list probe moved to its own scheduled file, `check-auth-redirects.yml`, in #488 |
| `package-overlap-spike.yml` | how many bytes a second overlapping package duplicates (#193) |
| `shard-seam-spike.yml` | whether a sharded continental basemap build is lossless (#194) |

## The schedule, in one place

UTC. Deliberately off the hour — GitHub queues everything submitted at `:00`
behind everyone else's — and deliberately spread, so two jobs never contend.
Each workflow's own header names its neighbours; this is that information
gathered rather than restated.

| When | | |
|---|---|---|
| `7,37 * * * *` | twice an hour | `check-pending-approvals.yml` — the tightest cadence here, because its worst case is a production publish expiring unapproved at 30 days |
| `12 5 * * *` | daily | `backup-database.yml` — production's nightly dump, in the middle of the night across the US; `:12` is a minute nothing else here uses |
| `15 5 3 * *` | the 3rd of each month | `refresh-reference.yml` — the 05:00 hour's only other daily or weekly job is `backup-database.yml` at `:12`, which shares nothing with it, `:15` misses the four hourly slots, and the 3rd is off the 1st by analogy with the `:00` rule only. The `build-reference.yml` run it dispatches has no schedule of its own |
| `25 6 * * 1` | Mondays | `build-data-release.yml` — early, because the answer is most useful before the week's work is planned; gives way once the monthly lane's build has refreshed UA |
| `20 7 * * *` | daily | `check-upstream-freshness.yml` |
| `35 7 * * 1` | Mondays | `settings-configured.yml` |
| `45 7 * * 1` | Mondays | `protections-check.yml` |
| `10 8 * * *` | daily | `schema-drift.yml` |
| `50 8 * * *` | daily | `propose-atc-updates.yml` — reads the same cache `publish-conditions.yml`'s hourly leg does, so a slot near it rather than far from it |
| `40 * * * *` | hourly | `publish-conditions.yml` — moved off daily by #720; still shown here at its :40-past-the-hour slot, which is what keeps it clear of `check-pending-approvals.yml` above |
| `55 * * * *` | hourly | `publish-weather.yml` — NBM runs a new cycle every hour and NWS alerts change by the minute; `:55` is a minute nothing else here uses, and like every cron in this table it fires about five times a day in practice (#1346) |
| `22 2-22/4 * * *` | every 4 hours | `extract-notices.yml` — every club's notices, every 4 hours with up to an hour to read; `:22` is a minute nothing else here uses, and 02:22 starts the day off midnight UTC. Its own group, so it never waits on, or holds up, the hourly publish |
| `15 9 * * *` | daily | `check-deployment.yml` — after `publish-conditions`, so a publish that breaks something is noticed the same day |
| `30 9 * * *` | daily | `check-deployed-app.yml` |
| `45 9 * * *` | daily | `check-auth-redirects.yml` — after `check-deployed-app`, so an already-broken app is not a second alarm for the same cause |
| `45 9 * * *` | daily | `check-launch-speed.yml` — the one slot shared with another job, and they do not contend: this one times a deployed page and that one reads an allow-list |
| `40 9 * * 1` | Mondays | `smoke-published.yml` |
| `40 9 * * 2` | Tuesdays | `check-note-anchors.yml` — the same minute as `smoke-published.yml`, a day later, which is what keeps them off each other |
| `50 9 * * 3` | Wednesdays | `route-disputes.yml` — behind both of the above, so a bucket that is simply down is reported by them first |
| `17 10 * * *` | daily | `analytics-rollup.yml` — the usage archive, rollup and checks (#1902 — Count six usage events with a sealed account id and GPS fix, keep them six months, close each month into a table, and report them per club), after midnight in every US time zone so the UTC date it closes is the day hikers just finished; `:17` is a minute nothing else here uses, and the 10:00 hour is clear of the 09:15–09:50 monitors above. Production from `main` only |
| `50 */20 * * *` | 00:50 and 20:50 | `supabase-keepalive.yml` |

## The shared actions

Composite actions, in `.github/actions/`, for logic that would otherwise be
copied. The bar is not "used twice" — it is that the interesting part is the
handful of ways the thing can be wrong, and those are worth fixing in one place.

| | |
|---|---|
| `changed-paths/` | does this run have anything to test? Every uncertain case answers "run" |
| `publish-to-pages/` | pushes a built directory to a path on `gh-pages` |
| `delete-pages-previews/` | tears a preview down when its pull request closes |

## What tests this directory

`.github/tests/` — run with `scripts/test.sh`, same as everything else.

- `test_repository_settings.py` — every `secrets.X`/`vars.X` a workflow reads is
  declared in `expected-settings.yml`, nothing declared has outlived its last
  reader, and nothing is read from the wrong context
- `test_repository_protections.py` — every required check exists as a job and
  can report on a queue entry
- `test_workflow_working_directory.py`, `test_pipe_to_tee_does_not_mask_failure.py` —
  two whole-directory rules, the second because a pipeline's exit status is
  `tee`'s under the default shell (#514)
- and named checks on individual workflows: `test_pages_publish.py`,
  `test_pages_preview_cleanup.py`, `test_publish_concurrency.py`,
  `test_pr_issue_link_duplicates.py`, `test_release_notes.py`,
  `test_supabase_keepalive_workflow.py`, `test_dependabot_labels.py`,
  `test_pending_approvals_workflow.py`
