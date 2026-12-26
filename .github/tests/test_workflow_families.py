"""Every workflow sits in one family table of .github/workflows/README.md, and its `name:` starts with that family's word.

GitHub's Actions sidebar sorts by `name:`, so the word in front is what puts a family together there (#681 - The
workflow list sorts into no families, because two naming conventions disagree about which end the word goes). Seven of
the 50 workflows were in no table when the words went in (2026-12-26), so a new one arriving unsorted is the ordinary
case rather than a rare one.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"

#: `### Watches a live system — `Watch:``: a family's heading, ending in its word.
HEADING_RE = re.compile(r"^### .+ — `(\w+):`$")
#: The first cell of a table row that names a workflow file.
ROW_RE = re.compile(r"^\| `([\w.-]+\.yml)` \|")


def _families() -> dict[str, list[str]]:
    """Each family's word -> the workflow files its tables name, a file twice if two rows name it."""
    readme = (WORKFLOWS / "README.md").read_text(encoding="utf-8")
    section = readme.split("\n## The seven families\n", 1)[1].split("\n## ", 1)[0]
    families: dict[str, list[str]] = {}
    word = None
    for line in section.splitlines():
        if line.startswith("### "):
            heading = HEADING_RE.match(line)
            assert heading, f"{line!r} names no family word"
            word = heading.group(1)
            families[word] = []
        elif row := ROW_RE.match(line):
            assert word, f"{line!r} comes before any family's heading"
            families[word].append(row.group(1))
    return families


def test_every_workflow_is_in_exactly_one_family_table():
    rows = Counter(name for names in _families().values() for name in names)
    files = {path.name for path in WORKFLOWS.iterdir() if path.suffix in (".yml", ".yaml")}

    assert not files - set(rows), f"in no family table of .github/workflows/README.md: {sorted(files - set(rows))}"
    assert not set(rows) - files, f"the README's tables name a workflow that is gone: {sorted(set(rows) - files)}"
    assert not [name for name, count in rows.items() if count > 1], "a workflow is in two family rows"


def test_every_workflows_name_starts_with_its_familys_word():
    for word, names in _families().items():
        for name in names:
            title = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8")).get("name") or ""
            assert title.startswith(f"{word}: "), f"{name} is in the {word} family, and its `name:` is {title!r}"


def test_there_are_seven_families_and_none_is_empty():
    families = _families()
    assert len(families) == 7 and all(families.values()), {word: len(names) for word, names in families.items()}
