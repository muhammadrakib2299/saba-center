"""Database engine, session factory, and the SQLite pragmas that matter.

``foreign_keys`` is **off** by default in SQLite and must be set per connection — a
foreign key that is not enforced is a comment. WAL lets the UI read while the worker
writes, which is the whole concurrency story at this scale.
"""

from __future__ import annotations

from collections.abc import Iterator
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


def build_engine(settings: Settings | None = None) -> Engine:
    settings = settings or get_settings()
    settings.ensure_dirs()
    engine = create_engine(
        settings.database_url,
        future=True,
        echo=False,
        connect_args={"check_same_thread": False},
    )
    event.listen(engine, "connect", _configure_connection)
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


def reset_engine() -> None:
    """Tests rebuild the engine against a temporary data directory."""
    global _engine, _SessionFactory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionFactory = None
