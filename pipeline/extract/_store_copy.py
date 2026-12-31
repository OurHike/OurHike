"""One file copied out of the raw store, tried again when the connection drops.

s3fs's `get_file` retries a dropped body only for a file no larger than its
block size. A larger one goes to `_download_file_part_concurrent`, which reads
each part once: one cut-off part raises aiohttp's `ClientPayloadError` out of
the whole copy (read in s3fs 2026.9.0, 2026-12-31).

That ended the monthly refresh of 2026-12-04 (refresh-reference.yml run
47277640798): 7,012,352 of a 52,428,800-byte part arrived, two and a half hours
into the run, and with no pin written build-reference.yml never started.
"""

from __future__ import annotations

import time

from lib.http_retry import DEFAULT_BACKOFF_SECONDS

#: Answers rather than faults: asking again gets the same one. s3fs turns
#: R2's 404 and 403 into the first two.
FINAL_ANSWERS = (FileNotFoundError, PermissionError, IsADirectoryError, NotADirectoryError)


def copy_from_store(fs, source: str, target: str, *, backoff: tuple[int, ...] = DEFAULT_BACKOFF_SECONDS, sleep=None) -> None:
    """`fs.get_file(source, target)`, the whole file again after each wait in `backoff`.

    Every attempt rewrites `target` from its first byte. Out of attempts, the
    last fault is raised as an OSError, whatever library it came from:
    `ClientPayloadError` is not one, so a caller that handles an unreadable
    file with `except OSError` (extract/_geofabrik.py's pull_extracts()) would
    have let it end the run.
    """
    sleep = time.sleep if sleep is None else sleep
    attempts = len(backoff) + 1
    for attempt, delay in enumerate((*backoff, None), start=1):
        try:
            fs.get_file(source, target)
            return
        except FINAL_ANSWERS:
            raise
        except Exception as error:
            fault = f"{type(error).__name__} copying {source} from the store, attempt {attempt}/{attempts}"
            if delay is None:
                raise OSError(f"{fault}: {error}") from error
            print(f"  {fault}; trying again in {delay}s")
            sleep(delay)
