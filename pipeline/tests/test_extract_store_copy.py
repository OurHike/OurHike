"""extract/_store_copy.py: a copy out of the raw store survives a dropped connection.

`ClientPayloadError` below stands in for aiohttp's, which the test environment
does not install. Like aiohttp's, it is an Exception and not an OSError.
"""

import pytest

from extract import _geofabrik, _warehouse
from extract._store_copy import copy_from_store


class ClientPayloadError(Exception):
    pass


class DroppingStore:
    """get_file() writes half the file and raises for the first `drops` calls, then writes all of it."""

    def __init__(self, drops, fault=ClientPayloadError("Not enough data to satisfy content length header")):
        self.drops, self.fault, self.calls = drops, fault, 0

    def get_file(self, source, target):
        self.calls += 1
        dropped = self.calls <= self.drops
        with open(target, "wb") as handle:
            handle.write(b"half" if dropped else b"the whole file")
        if dropped:
            raise self.fault


def test_a_copy_cut_off_part_way_is_made_again_whole(tmp_path):
    fs, waits = DroppingStore(drops=2), []

    copy_from_store(fs, "raw/centerline.geojson", str(tmp_path / "out"), backoff=(5, 30), sleep=waits.append)

    assert (tmp_path / "out").read_bytes() == b"the whole file"
    assert waits == [5, 30]


def test_a_copy_that_never_completes_raises_an_oserror_naming_the_file(tmp_path):
    fs = DroppingStore(drops=99)

    with pytest.raises(OSError, match="ClientPayloadError copying raw/centerline.geojson from the store, attempt 3/3") as refused:
        copy_from_store(fs, "raw/centerline.geojson", str(tmp_path / "out"), backoff=(5, 30), sleep=lambda _: None)

    assert fs.calls == 3
    assert isinstance(refused.value.__cause__, ClientPayloadError)


@pytest.mark.parametrize("answer", [FileNotFoundError("no such key"), PermissionError("Forbidden")])
def test_a_missing_or_forbidden_file_is_not_asked_for_again(tmp_path, answer):
    fs = DroppingStore(drops=99, fault=answer)

    with pytest.raises(type(answer)):
        copy_from_store(fs, "raw/gone", str(tmp_path / "out"), sleep=lambda _: pytest.fail("waited to ask again"))

    assert fs.calls == 1


@pytest.mark.parametrize("module", [_warehouse, _geofabrik])
def test_no_copy_out_of_the_store_skips_the_retry(module):
    with open(module.__file__, encoding="utf-8") as handle:
        assert ".get_file(" not in handle.read(), "use copy_from_store(), which tries again when the connection drops"
