"""`pr-issue-link.yml` warns when a description says it does not close an issue it will close.

GitHub reads "does not close #1767" as "close #1767". Measured 2026-12-26: such
sentences in three drafts closed #1767 and #1918 when #2125 - Weekly batch
2026-12-25: 21 finished backend, monitor and CI drafts in one merge - landed.
Item 13 of #2124 - Backend, pipeline and tool findings the 2026-12-25 batch
review filed together.

The inline github-script is run under `node` against a stubbed Octokit, as
test_backup_database.py does: the pattern is escaped once for YAML's reader and
once for JavaScript, so only running it shows what it matches.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "pr-issue-link.yml"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not on PATH; CI runners always have it")

HARNESS = """
const [body, linked] = JSON.parse(process.argv[1])
const said = {warnings: [], failures: [], summary: ''}
const issues = linked.map(number => ({number, title: `Issue ${number}`, url: `https://example.invalid/${number}`}))
const github = {graphql: async query => query.includes('closingIssuesReferences')
  ? {repository: {pullRequest: {closingIssuesReferences: {nodes: issues}}}}
  : {repository: {issue: {closedByPullRequestsReferences: {nodes: []}}}}}
const context = {
  repo: {owner: 'OurHike', repo: 'OurHike'},
  payload: {pull_request: {number: 9000, body, labels: []}},
}
const core = {
  info: () => {}, setOutput: () => {},
  warning: text => said.warnings.push(text),
  setFailed: text => said.failures.push(text),
  summary: {addRaw: text => { said.summary = text; return {write: async () => {}} }},
}
const script = require('fs').readFileSync(0, 'utf8')
new Function('github', 'context', 'core', `return (async () => {${script}})()`)(github, context, core)
  .then(() => console.log(JSON.stringify(said)))
  .catch(error => { console.error(error.stack); process.exit(1) })
"""


def _run(body: str | None, linked: list[int]) -> dict:
    script = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["linked"]["steps"][0]["with"]["script"]
    completed = subprocess.run(
        ["node", "-e", HARNESS, "--", json.dumps([body, linked])], input=script, capture_output=True, text=True
    )
    assert completed.returncode == 0, f"the script threw:\n{completed.stderr}"
    return json.loads(completed.stdout)


@pytest.mark.parametrize(
    "body",
    [
        # The shapes that closed #1767 and #1918, and the one in #2053.
        "the query half only. This PR does **not** close #42, so the check is red by design.",
        "This PR does not close #42, because the other fifteen items are still open.",
        "This does not close #42.",
        "It doesn't close #42.",
        "It doesn\u2019t fix #42.",
        "This does not yet fully resolve OurHike/OurHike#42.",
        "Does NOT close https://github.com/OurHike/OurHike/issues/42",
        "This does not\nclose #42.",
    ],
)
def test_a_description_that_denies_closing_an_issue_it_will_close_warns_and_stays_green(body):
    said = _run(body, [42])

    assert len(said["warnings"]) == 1
    assert "#42" in said["warnings"][0]
    assert "says it does not close this" in said["summary"]
    assert said["failures"] == []


@pytest.mark.parametrize(
    "body",
    [
        "Closes #42",
        "Not ready for review yet, but closes #42.",
        "This does not touch the client. Closes #42.",
        # Denied for a different issue, whose number starts with this one's.
        "Closes #42. This does not close #421.",
        "",
        None,
    ],
)
def test_a_description_that_means_to_close_the_issue_draws_no_warning(body):
    said = _run(body, [42])

    assert said["warnings"] == []
    assert "does not close" not in said["summary"]


def test_only_the_denied_issue_is_named_when_a_description_closes_another():
    said = _run("Closes #42. This does not close #7.", [42, 7])

    assert len(said["warnings"]) == 1
    assert "#7," in said["warnings"][0]


def test_a_denial_github_does_not_act_on_still_fails_for_closing_nothing():
    """`closingIssuesReferences` is empty, so the rule's own answer stands alone."""
    said = _run("This does not close that issue, #42.", [])

    assert said["warnings"] == []
    assert len(said["failures"]) == 1
