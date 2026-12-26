"""Database engine, session factory, and the SQLite pragmas that matter.

``foreign_keys`` is **off** by default in SQLite and must be set per connection — a
foreign key that is not enforced is a comment. WAL lets the UI read while the worker
writes, which is the whole concurrency story at this scale.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from sqlalchemy import Engine, TypeDecorator, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.types import String

from ..config import Settings, get_settings

_engine: Engine | None = None
_SessionFactory: sessionmaker[Session] | None = None


def iso_millis(value: datetime) -> str:
    """``2026-08-28T15:31:21.002Z`` — one width, always, for every moment this app writes out.

    The only formatter of a timestamp in this system. The database stores what it returns
    (``UtcDateTime`` below) and the API emits what it returns (``api.schemas.Utc``), so the
    string on disk and the string on the wire are the same string by construction rather than
    by two implementations agreeing.

    Three properties, and each one was learned the hard way:

    * **The fraction is never dropped.** Pydantic renders a moment landing exactly on a whole
      second as ``…T15:31:21Z`` and its neighbour as ``…T15:31:21.002000Z``. Those do not sort
      as text the way they sort in time — ``'.'`` is 0x2E and ``'Z'`` is 0x5A, so the *later*
      value comes first — and the audit log's "newest first" inverted for that pair. It cost a
      CI failure to notice, and it needs a round second, which at millisecond precision happens
      about once in a thousand rows.
    * **Milliseconds, not microseconds.** Fixed width is the point; six digits here and three
      there sorts no better than a missing fraction.
    * **``Z``, not ``+00:00``.** Two spellings of the same instant compare unequal as text.

    A naive value is read as UTC rather than as local time: this machine is UTC+6, and reading
    it as local would shift every row by six hours.
    """
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class UtcDateTime(TypeDecorator):
    """Store timezone-aware datetimes as ISO-8601 UTC text.

    SQLite has no datetime type. ISO-8601 with a ``Z`` suffix sorts correctly as text,
    reads correctly in a database browser, and round-trips through JSON unchanged.
    """

    impl = String(32)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> str | None:
        return None if value is None else iso_millis(value)

    def process_result_value(self, value: str | None, dialect) -> datetime | None:
        if value is None:
            return None
        return datetime.fromisoformat(value.replace("Z", "+00:00"))


def utcnow() -> datetime:
    return datetime.now(UTC)


def _configure_connection(dbapi_connection, _record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    # FULL, not NORMAL. Under WAL, NORMAL defers the fsync to the checkpoint, so a committed
    # sale can be rolled back by a power cut *after* settlement has already deleted the auth
    # key — the one ordering `services/settlement.py` exists to make impossible. One fsync per
    # commit is nothing at this volume, and it makes "the sale is written first" true on disk.
    cursor.execute("PRAGMA synchronous=FULL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=15000")
    cursor.execute("PRAGMA cache_size=-64000")
    cursor.execute("PRAGMA temp_store=MEMORY")
    cursor.close()


#: Connections kept open while idle. The library's default, kept on purpose: each one has its
#: own page cache (64 MB at most, above), so this is what an idle app holds in memory.
POOL_KEPT_OPEN = 5

#: Connections opened on demand above that, and closed again when they are given back.
#:
#: The library's default is ten, which made fifteen the most that could be out at once — and
#: every task in flight, its heartbeat, every request and every tab's live stream take one.
#: The lanes alone can be set to fifty-seven tasks; the worker's thread pool, which *is* sized
#: from the lanes (**D74**), goes to 128; plain routes run on forty more threads. The
#: sixteenth to ask waited thirty seconds and failed with a timeout naming none of that
#: (review **W7**). A SQLite connection costs a file handle, so the ceiling is set where the
#: threads are: everything that can hold a connection can have one.
POOL_ON_DEMAND = 195

_most_in_use = 0
_most_in_use_lock = threading.Lock()

#: How full the pool has to get before a new record is worth a line in the log. Fifteen was
#: the old ceiling, so any line at all means the old pool would have been waiting.
_LOG_FROM = 12


def _note_checkout(dbapi_connection, record, proxy) -> None:
    """Remember the most connections that have been out at once."""
    global _most_in_use
    engine = _engine
    if engine is None:
        return
    try:
        in_use = int(engine.pool.checkedout())
    except Exception:  # pragma: no cover - a pool that does not count is not a failed query
        return
    if in_use <= _most_in_use:
        return
    with _most_in_use_lock:
        if in_use <= _most_in_use:
            return
        _most_in_use = in_use
    if in_use >= _LOG_FROM:
        from .logging import get_logger

        get_logger("db").info(
            "db.pool_most_in_use", in_use=in_use, limit=POOL_KEPT_OPEN + POOL_ON_DEMAND
        )


def pool_status() -> dict[str, int]:
    """How full the connection pool is, and the fullest it has been since the app started.

    ``most_in_use`` is the review's own question — *does the work ever need more than
    fifteen?* — answered by the machine it happens on; ``GET /state`` carries it.
    """
    pool = get_engine().pool
    kept = int(getattr(pool, "size", lambda: 0)())
    on_demand = int(getattr(pool, "_max_overflow", 0) or 0)
    return {
        "kept_open": kept,
        "limit": kept + on_demand,
        "in_use": int(getattr(pool, "checkedout", lambda: 0)()),
        "most_in_use": _most_in_use,
    }


def build_engine(settings: Settings | None = None) -> Engine:
    settings = settings or get_settings()
    settings.ensure_dirs()
    engine = create_engine(
        settings.database_url,
        future=True,
        echo=False,
        connect_args={"check_same_thread": False},
        pool_size=POOL_KEPT_OPEN,
        max_overflow=POOL_ON_DEMAND,
    )
    event.listen(engine, "connect", _configure_connection)
    event.listen(engine, "checkout", _note_checkout)
    return engine


def get_engine() -> Engine:
    global _engine, _SessionFactory
    if _engine is None:
        _engine = build_engine()
        _SessionFactory = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    get_engine()
    assert _SessionFactory is not None
    return _SessionFactory


def read_one_moment(session: Session) -> None:
    """From here to the end of this session's transaction, every read is of one moment.

    SQLite's driver opens a transaction at the first write and not before, so each SELECT reads
    the database as it is at that SELECT, and two of them in one request can be of two moments.
    For an answer whose parts are held against each other, and that writes nothing.
    """
    connection = session.connection()
    if connection.dialect.name == "sqlite" and not connection.connection.in_transaction:
        connection.exec_driver_sql("BEGIN")


@contextmanager
def session_scope() -> Iterator[Session]:
    """One use case, one transaction."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


#: How many values one ``IN (…)`` list is given.
#:
#: SQLite takes 32,766 names in one statement (999 before its 3.32), and a list of every
#: account's number passed that at 32,767 accounts: ``too many SQL variables``, on the
#: Inventory's own header, for good (the owner's import of 40,000 pairs, **D264**). Under the
#: older ceiling too, so the same code holds on whatever SQLite a machine carries.
IN_LIST = 900


def in_parts(values: Iterable, size: int = IN_LIST) -> Iterator[list]:
    """``values`` as lists short enough to name in one statement, in their own order."""
    part: list = []
    for value in values:
        part.append(value)
        if len(part) >= size:
            yield part
            part = []
    if part:
        yield part


def reset_engine() -> None:
    """Tests rebuild the engine against a temporary data directory."""
    global _engine, _SessionFactory, _most_in_use
    _most_in_use = 0
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionFactory = None
