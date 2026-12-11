"""Shared setup for the trail-magic tools' tests: tools/ on the import path, and the invented fixtures' folder.

Every test here runs on invented data and makes no network request; the tools take their fetch function as an
argument, and the tests pass fakes that fail loudly if asked for a URL they were not given.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

TRAIL_MAGIC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TRAIL_MAGIC / "tools"))

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES


@pytest.fixture
def trail_magic() -> Path:
    return TRAIL_MAGIC
