"""A process-wide lock so only one bulk ingest (CSV import / demo seed) runs at once.

The analysis pipeline is CPU-bound and writes to a single SQLite writer; letting two
imports overlap would slow both to a crawl on a 512 MB instance. The second caller
gets a friendly "busy" error instead of a timeout.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

_lock = threading.Lock()


class IngestBusyError(Exception):
    """Raised when another import is already running."""


@contextmanager
def exclusive_ingest() -> Iterator[None]:
    """Hold the ingest lock for the duration of a bulk import."""
    if not _lock.acquire(blocking=False):
        raise IngestBusyError()
    try:
        yield
    finally:
        _lock.release()
