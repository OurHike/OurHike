"""Shared setup for the hike-it-forward tools' tests: tools/ on the import path, and the invented fixtures' folder.

Every test here runs on invented data and makes no network request; the tools take their fetch function as an
argument, and the tests pass fakes that fail loudly if asked for a URL they were not given.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

HIKE_IT_FORWARD = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HIKE_IT_FORWARD / "tools"))

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES


@pytest.fixture
def hike_it_forward() -> Path:
    return HIKE_IT_FORWARD
