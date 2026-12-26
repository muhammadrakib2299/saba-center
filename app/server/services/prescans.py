"""Pre-scans that are asked for, and then asked about (**D264**).

A pre-scan was one request, answered when the whole folder had been read. For the owner's
delivery of 40,000 pairs that is twenty minutes of a page showing a spinner, with nothing to
say how far it is and nothing to do but wait or close it — and closing it did not stop the
reading. A pre-scan is now started, followed and collected:

* :func:`start` begins reading on a thread of its own and answers at once;
* :func:`get` says how far it is, and hands over the answer when there is one;
* :func:`give_up` stops it at the next pair.

**Kept in memory, on purpose.** A pre-scan writes nothing and decides nothing: it is a
question about a folder, and the page that asked is the only reader of the answer. After a
restart the page is told the pre-scan is not known and asks again. That is also why this is
not a task in the worker's queue: a lane's slot, a row and a retry are for work that must
not be lost.

**One folder is read at a time.** The readers inside one pre-scan are the parallelism
(``importing.PREVIEW_READERS``); a dozen folders asked for together wait their turn instead
of a hundred threads opening files at once.
"""

from __future__ import annotations

import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from ..infra.db import utcnow
from ..infra.logging import get_logger
from . import importing

log = get_logger("prescans")

#: Stages a pre-scan is in, in order. ``failed`` is also where one that was given up ends.
WAITING, READING, EXITS, DONE, FAILED = "waiting", "reading", "exits", "done", "failed"

#: What a pre-scan that was given up says of itself.
GIVEN_UP = "given up before it finished"

#: The most pre-scans that may be unfinished at once: as many folders as one request queues
#: (``ImportBatchRequest.source_paths``). Each waits its turn on a thread of its own, and
#: nothing counted them, so a list of five thousand lines was five thousand threads.
AT_MOST = 50

#: Finished pre-scans kept for the page that asked to collect, and for how long. As many as
#: may be asked for at once: a table of fifty folders is still there when the page is opened
#: again.
KEPT = AT_MOST
KEPT_FOR = timedelta(minutes=30)


class TooMany(Exception):
    """As many pre-scans are unfinished as may be. One more is refused, not left to wait."""


class _GivenUp(Exception):
    """Raised inside the reading to stop it: nobody is waiting for the answer."""


@dataclass
class Prescan:
    id: str
    source_path: str
    check_proxies: bool
    stage: str = WAITING
    done: int = 0
    total: int = 0
    report: importing.ImportPreview | None = None
    error: str | None = None
    started_at: datetime = field(default_factory=utcnow)
    finished_at: datetime | None = None
    given_up: threading.Event = field(default_factory=threading.Event, repr=False)

    @property
    def finished(self) -> bool:
        return self.stage in (DONE, FAILED)


_known: dict[str, Prescan] = {}
_threads: list[threading.Thread] = []
_guard = threading.Lock()
_one_folder_at_a_time = threading.Lock()


def start(source: Path, *, check_proxies: bool = True) -> Prescan:
    """Begin reading ``source``, or name the pre-scan of it that is already being read.

    The folder has been checked by the caller (``importing.validate_source``): a path that
    cannot be read is refused there, before anything starts. :class:`TooMany` when
    :data:`AT_MOST` are unfinished already.
    """
    with _guard:
        _forget_the_old()
        unfinished = 0
        for known in _known.values():
            same = known.source_path == str(source) and known.check_proxies == check_proxies
            if same and not known.finished:
                return known
            unfinished += 0 if known.finished else 1
        if unfinished >= AT_MOST:
            raise TooMany
        prescan = Prescan(
            id=secrets.token_urlsafe(12), source_path=str(source), check_proxies=check_proxies
        )
        _known[prescan.id] = prescan
        thread = threading.Thread(
            target=_read, args=(prescan,), name=f"prescan-{prescan.id[:6]}", daemon=True
        )
        _threads.append(thread)
    thread.start()
    return prescan


def get(prescan_id: str) -> Prescan | None:
    with _guard:
        return _known.get(prescan_id)


def being_read() -> set[str]:
    """The folders a pre-scan has still to finish: nothing may be cleared from under it."""
    with _guard:
        return {prescan.source_path for prescan in _known.values() if not prescan.finished}


def give_up(prescan_id: str) -> Prescan | None:
    """Stop reading: said at once, and acted on before the next pair is counted."""
    with _guard:
        prescan = _known.get(prescan_id)
        if prescan is None:
            return None
        prescan.given_up.set()
        _finish(prescan, FAILED, error=GIVEN_UP)
        return prescan


def _finish(prescan: Prescan, stage: str, *, report=None, error: str | None = None) -> None:
    """The one place a pre-scan ends, and it ends once. Called with :data:`_guard` held."""
    if prescan.finished:
        return
    # The stage is put down last. The page stops asking the moment it reads *done*, and it is
    # read without the guard: said before the answer was there, *done* could be read with no
    # answer beside it, and that page then waited for ever.
    prescan.report, prescan.error, prescan.finished_at = report, error, utcnow()
    prescan.stage = stage


def _read(prescan: Prescan) -> None:
    def progress(done: int, total: int, stage: str) -> None:
        if prescan.given_up.is_set():
            raise _GivenUp
        with _guard:
            if not prescan.finished:
                prescan.done, prescan.total, prescan.stage = done, total, stage

    try:
        with _one_folder_at_a_time:
            progress(0, 0, READING)
            # Kept as it will be answered: the rows the answer carries, and no more.
            report = importing.bounded(
                importing.preview(
                    Path(prescan.source_path),
                    check_proxies=prescan.check_proxies,
                    progress=progress,
                )
            )
        with _guard:
            _finish(prescan, DONE, report=report)
    except _GivenUp:
        with _guard:
            _finish(prescan, FAILED, error=GIVEN_UP)
    except Exception as exc:
        # Said in one line: the page shows it where the answer would have been.
        log.warning("prescan.failed", source_path=prescan.source_path, error=str(exc))
        with _guard:
            _finish(prescan, FAILED, error=str(exc).splitlines()[0][:300] if str(exc) else "failed")


def _forget_the_old() -> None:
    """Called with :data:`_guard` held: finished pre-scans nobody will collect are let go."""
    now = utcnow()
    finished = sorted(
        (p for p in _known.values() if p.finished), key=lambda p: p.finished_at or now
    )
    for index, prescan in enumerate(finished):
        too_many = len(finished) - index > KEPT
        too_old = prescan.finished_at is not None and now - prescan.finished_at > KEPT_FOR
        if too_many or too_old:
            del _known[prescan.id]
    _threads[:] = [thread for thread in _threads if thread.is_alive()]


def wait_until_idle(timeout: float) -> bool:
    """Whether every pre-scan's thread has ended within ``timeout`` seconds. For tests."""
    with _guard:
        threads = list(_threads)
    for thread in threads:
        if thread.ident is not None:
            thread.join(timeout)
    return not any(thread.is_alive() for thread in threads)


def forget_all() -> None:
    """Give every pre-scan up and forget it. For tests, which share one process."""
    with _guard:
        for prescan in _known.values():
            prescan.given_up.set()
            _finish(prescan, FAILED, error=GIVEN_UP)
    wait_until_idle(10)
    with _guard:
        _known.clear()
        _threads.clear()
