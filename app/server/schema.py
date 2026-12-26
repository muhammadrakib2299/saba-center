"""Bringing the database up to date, programmatically.

The app runs its own migrations at startup because it is a desktop tool: there is no
deploy step to hang them off, and an operator should never be asked to run a command
before the app will open.

Two things it will not do, and says so in words a person can act on, changing nothing
(**D241**; install review, installer A11). It will not open data a newer build has written:
the installer puts in whatever version it carries, and an older one over newer data met a
revision its migrations do not have, and stopped with alembic's traceback. And on a PC it will
not migrate the only copy there is: it keeps one first.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import time
import traceback
from datetime import timedelta
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import DateTime
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from .config import Settings, get_settings
from .domain.errors import SchemaError
from .infra.db import UtcDateTime, get_engine
from .infra.logging import get_logger

log = get_logger("schema")

REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = REPO_ROOT / "alembic.ini"


def alembic_config(settings: Settings | None = None) -> Config:
    settings = settings or get_settings()
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(REPO_ROOT / "app" / "server" / "migrations"))
    config.set_main_option("sqlalchemy.url", settings.database_url)
    config.attributes["configure_logger"] = False
    return config


def current_revision() -> str | None:
    with get_engine().connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def foreign_keys_off_for_migrations(connection: Connection) -> None:
    """Switch SQLite's foreign-key enforcement off on this connection, for a migration.

    Called by ``migrations/env.py`` before anything else runs on the connection. Alembic's
    batch mode rebuilds a table by copying it and dropping the original, and with
    ``PRAGMA foreign_keys=ON`` SQLite performs an implicit ``DELETE FROM`` before the drop
    — which fires every ``ON DELETE CASCADE`` pointing at the table. Rebuilding ``accounts``
    on a live database would silently empty its offers, tasks, scans and conversations.
    The app's engine turns enforcement on for every connection (``infra/db.py``), so it has
    to be turned off here, before a transaction is open: a PRAGMA inside one is ignored.
    """
    if connection.dialect.name != "sqlite":
        return
    begun = connection.in_transaction()
    connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
    if not begun:
        # The statement autobegan a SQLAlchemy transaction on a bare connection (the
        # ``alembic`` command's path). Alembic sees an open transaction and joins it instead
        # of opening its own — and then nobody commits, so every migration rolls back on
        # close. End it here; the PRAGMA itself was issued outside any SQLite transaction
        # and stays in force. Inside ``run_upgrade``'s own transaction there is nothing to do.
        connection.commit()


def compare_column_type(context, inspected_column, metadata_column, inspected_type, metadata_type):
    """Alembic's ``compare_type`` hook: a ``DATETIME`` column holding ``UtcDateTime`` text is
    not drift.

    Five columns were created by their migrations as ``sa.DateTime`` while the models declare
    ``UtcDateTime`` (``String(32)`` underneath). SQLite stores the same ISO-8601 text in either
    — the only difference is the column's declared affinity, which an ISO string never
    satisfies — so autogenerate would propose rebuilding ``accounts`` and ``users`` to change
    nothing. Everything else is compared the default way (``None`` means "you decide").
    """
    if isinstance(inspected_type, DateTime) and isinstance(metadata_type, UtcDateTime):
        return False
    return None


def run_upgrade(config: Config, target: str = "head") -> None:
    """Run the migrations on the app's own engine, all of them in one transaction.

    One connection for the whole run, so foreign-key enforcement can be switched off for it
    (see :func:`foreign_keys_off_for_migrations`) — and switched back **on** here, outside the
    transaction, before the connection goes back to the pool. A pooled connection left with
    enforcement off would serve the app's own requests without it.

    On SQLite the transaction is begun here, by name. The standard library's driver begins one
    only at the first INSERT, UPDATE or DELETE, so a table made, a column added or a batch
    rebuild's new table before it was kept on its own when a later migration failed (install
    review, second round): the data was left half-migrated, and the copy an update makes again
    (:func:`keep_a_copy`) would hold it. With the driver's own handling off for the run, every
    migration and the revision they stamp are kept together or taken back together.
    """
    with get_engine().connect() as connection:
        config.attributes["connection"] = connection
        if connection.dialect.name != "sqlite":
            with connection.begin():
                command.upgrade(config, target)
            return
        # Before the transaction: a PRAGMA inside one is ignored.
        foreign_keys_off_for_migrations(connection)
        driver = connection.connection.driver_connection
        begins = driver.isolation_level
        driver.isolation_level = None
        try:
            with connection.begin():
                # IMMEDIATE: the write lock before alembic reads the revision, so the revision
                # it reads is the one it writes over, and another writer is waited for.
                connection.exec_driver_sql("BEGIN IMMEDIATE")
                command.upgrade(config, target)
        finally:
            driver.isolation_level = begins
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()


def is_known(revision: str) -> bool:
    """Is ``revision`` one of this build's migrations? A database stamped with one that is not
    was written by a newer build. It reads every migration file again, so it is asked only
    when the revision is not the head."""
    script = ScriptDirectory.from_config(alembic_config())
    return any(migration.revision == revision for migration in script.walk_revisions())


#: The copy a PC keeps before an update changes the database: beside it, named for the
#: revision it was taken at, ``app.pre-<revision>.db``.
COPY_BEFORE_UPGRADE = "app.pre-{revision}.db"

#: How long that copy is kept, from when it was taken: long enough for what an update did wrong
#: to come to light in use, and no longer, as going back to it then would lose the work since.
#: It is the database as plain as ``app.db``, and it keeps what was deleted after it was taken:
#: rows a migration scrubbed on purpose, a person's copy of the vault's key removed since (D241).
COPY_KEPT_FOR = timedelta(days=14)

#: How much of the system's own reason a refusal carries. The window shows a console line of up
#: to 240 characters (`desktop/startup.cjs`), and the refusal is one, after its code.
REASON_LENGTH = 50


def _vacuum_into(target: Path) -> None:
    """The database as SQLite writes a whole copy of it, consistent while it is open
    (``services/backup.py`` takes its own the same way)."""
    with get_engine().connect() as connection:
        quoted = target.as_posix().replace("'", "''")
        connection.exec_driver_sql(f"VACUUM INTO '{quoted}'")


def _remove_a_copy(path: Path) -> None:
    """Remove a copy as ``services/backup.py`` removes its own plaintext copies of the database:
    overwritten, all of it, then deleted. One that cannot be removed is left: it harms nothing
    more than it did."""
    # Late: alembic's env.py imports this module, and needs none of the services.
    from .services.backup import _shred

    with contextlib.suppress(OSError):
        _shred(path)


def _let_an_old_copy_go() -> None:
    """Remove the copy an update kept once it is older than :data:`COPY_KEPT_FOR`, at a start
    that has nothing to migrate: the update it was taken for has started."""
    kept_until = time.time() - COPY_KEPT_FOR.total_seconds()
    for copy in get_settings().data_dir.glob(COPY_BEFORE_UPGRADE.format(revision="*")):
        try:
            taken = copy.stat().st_mtime
        except OSError:
            continue
        if taken < kept_until:
            _remove_a_copy(copy)
            log.info("schema.copy_removed", copy=copy.name, kept_days=COPY_KEPT_FOR.days)
    # And what a start stopped while copying left, as plain as a whole one. Not a new one:
    # another start may be writing it now.
    a_day_ago = time.time() - 86400
    for half in get_settings().data_dir.glob(f"{COPY_BEFORE_UPGRADE.format(revision='*')}.part"):
        with contextlib.suppress(OSError):
            if half.stat().st_mtime < a_day_ago:
                _remove_a_copy(half)


def keep_a_copy(revision: str) -> Path | None:
    """Keep a copy of the database before an update migrates it, on a PC; the copy, or None.

    One at a time: an earlier update's is removed first, as its data is older than what is
    there now and the disk may need the room. A copy already made at this same revision is
    made again: the revision is met again when an update whose migrations failed is tried
    again, at once or after the older build was put back and used for days, or a backup was
    restored at it, and the copy from before must not stand for the data as it is now. The
    migrations run in one transaction that :func:`run_upgrade` begins itself, the tables and
    columns they make among what it holds, so a try that failed left the data as it found it,
    and what is copied again is never half-migrated. Written under a ``.part``
    name and put in the copy's place once whole, so a half-written copy never has the name, and
    a copy that cannot be made leaves the one before where it was. A copy that goes, and a
    ``.part`` a stopped start left, is overwritten first (:func:`_remove_a_copy`); one that is
    kept goes :data:`COPY_KEPT_FOR` after it was taken.

    A copy that cannot be made stops the update, which then changes nothing: an update is
    when the data is most at risk. Not on a server, whose release keeps a copy of its own
    before it changes anything (``deploy/release.sh``).
    """
    settings = get_settings()
    if settings.server_mode:
        return None
    target = settings.data_dir / COPY_BEFORE_UPGRADE.format(revision=revision)
    # An earlier update's copy, and any half-written one a stopped start left.
    for named in (COPY_BEFORE_UPGRADE, f"{COPY_BEFORE_UPGRADE}.part"):
        for older in settings.data_dir.glob(named.format(revision="*")):
            if older != target:
                _remove_a_copy(older)
    part = target.with_name(f"{target.name}.part")
    # The copy from an earlier try at this revision is moved aside whole, and overwritten only
    # once the new one has its place. Overwritten first, one that another program held open was
    # destroyed and then not deleted, and nothing took its place (``todo.md`` §27). Under a
    # ``.part`` name, so a start stopped in between leaves nothing that is not swept.
    aside = target.with_name(f"{COPY_BEFORE_UPGRADE.format(revision=f'{revision}.before')}.part")
    try:
        if part.exists():
            _remove_a_copy(part)
        _vacuum_into(part)
        if target.exists():
            try:
                os.replace(target, aside)
            except PermissionError as exc:
                _remove_a_copy(part)
                log.error("schema.copy_in_use", revision=revision, copy=str(target))
                raise SchemaError(
                    "Saba Center keeps a copy of this PC's data before updating it, and the one "
                    f"from an earlier try, {target.name}, is open in another program. Nothing "
                    "was changed. Close that program and open Saba Center again.",
                    code="schema.copy_in_use",
                ) from exc
        try:
            os.replace(part, target)
        except OSError:
            if aside.exists():
                os.replace(aside, target)
            raise
        if aside.exists():
            _remove_a_copy(aside)
    except (OSError, sqlite3.Error, DBAPIError) as exc:
        if part.exists():
            _remove_a_copy(part)
        reason = str(getattr(exc, "orig", None) or getattr(exc, "strerror", None) or exc)
        log.error("schema.copy_failed", revision=revision, copy=str(target), detail=reason)
        raise SchemaError(
            "Saba Center could not keep a copy of this PC's data before updating it, so "
            f"nothing was changed: {reason[:REASON_LENGTH]}. If the disk is full, free some "
            "space and open Saba Center again.",
            code="schema.no_copy",
        ) from exc
    return target


def _wraps_of(people: object) -> set[str]:
    """Every person's wraps of the data key in a stored key (``people``), each as one string. Each
    has a random salt of its own and a new recovery key leaves them as they were, so one wrap that
    two stored keys share shows they are copies of one vault, whatever key they were under."""
    found: set[str] = set()
    for copy in people.values() if isinstance(people, dict) else ():
        for wrap in copy.values() if isinstance(copy, dict) else ():
            if isinstance(wrap, dict) and wrap.get("salt"):
                found.add(json.dumps(wrap, sort_keys=True))
    return found


def rewrap_the_copies(
    key: str,
    halves: dict,
    before: dict,
    *,
    people: object = None,
    carried: tuple[str, ...] = (),
) -> tuple[int, tuple[str, ...]]:
    """The vault's row in every copy an update kept, brought under a recovery key just made (D241,
    D245); how many, and the copies that could not be.

    A copy is the whole database as it was, the vault's row among them: its key wrapped under the
    recovery key of that day. The data key inside never changes, so without this a new recovery
    key left the copy opening with the old one, and what it gave opened today's data too.

    A copy is written only when it is proved this vault's: its row holds ``before``, the halves the
    retired key opens (those of them it has), or one of the wraps in ``people`` that this vault's
    owners hold, which no new recovery key changes. The second proof keeps a copy that missed an
    earlier new key (unreadable that day, and named then) from being passed over at the next. A
    copy nothing proves this vault's is never written over, as another installation's copy (a
    data folder whose database was restored from elsewhere) must not be: it is named with what is
    left, as the backups name a key file nothing proves either way. The recovery key's halves are put
    in place of the old ones, each person's copy is left as it was (``backup.rewrap_key_files``
    does the same to the backups' key files), and the rows named in ``carried`` are made what the
    live database holds now (whether the new key has been said saved), so a copy put back asks
    about the key that opens it. Then the file is rebuilt so the row as it stood is not in its free
    pages. A copy that cannot be read or written is left as it was and named, never raised: the
    new key has been made and saved.
    Rebuilt, it keeps the time it was taken at, which is when it goes (:data:`COPY_KEPT_FOR`): a
    new key must not keep it longer.

    A ``.part`` that a stopped start left (:func:`keep_a_copy`) is a copy too: the one moved
    aside is a whole database, and stands for a day. It was passed over in silence, still
    opening with the old key (the security audit of 2026-12-26). A half-written one cannot be
    read, and is named.
    """
    settings = get_settings()
    copies = sorted(
        copy
        for named in (COPY_BEFORE_UPGRADE, f"{COPY_BEFORE_UPGRADE}.part")
        for copy in settings.data_dir.glob(named.format(revision="*"))
    )
    if not copies:
        return 0, ()
    live: dict[str, tuple] = {}
    with contextlib.closing(sqlite3.connect(settings.db_path)) as database:
        for name in carried:
            found = database.execute(
                "SELECT key, value, updated_at, updated_by FROM settings WHERE key = ?", (name,)
            ).fetchone()
            if found is not None:
                live[name] = tuple(found)
    done = 0
    left: list[str] = []
    for copy in copies:
        taken = None
        try:
            taken = copy.stat()
            with contextlib.closing(sqlite3.connect(copy)) as database:
                found = database.execute(
                    "SELECT value FROM settings WHERE key = ?", (key,)
                ).fetchone()
                if found is None:
                    continue  # taken before this PC had a vault: it holds no key
                kept = json.loads(found[0])
                # The halves both hold must be the same: a copy from before its row had a recovery
                # half (todo.md §186) holds the machine's half alone, and is this vault's all the same.
                shared = [name for name in before if name in kept]
                same_halves = bool(shared) and all(kept[name] == before[name] for name in shared)
                if not same_halves and not (_wraps_of(kept.get("people")) & _wraps_of(people)):
                    log.warning("schema.copy_not_proved_this_vaults", copy=copy.name)
                    left.append(str(copy))
                    continue
                brought = {**kept, **halves}
                database.execute(
                    "UPDATE settings SET value = ? WHERE key = ?", (json.dumps(brought), key)
                )
                for name in carried:
                    if name in live:
                        database.execute(
                            "INSERT OR REPLACE INTO settings (key, value, updated_at, updated_by) "
                            "VALUES (?, ?, ?, ?)",
                            live[name],
                        )
                    else:
                        database.execute("DELETE FROM settings WHERE key = ?", (name,))
                database.commit()
                database.execute("VACUUM")
        except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
            log.warning("schema.copy_not_rewrapped", copy=copy.name, reason=type(exc).__name__)
            left.append(str(copy))
            continue
        finally:
            # Rebuilt, or changed and then not rebuilt: either way it is as old as it was.
            if taken is not None:
                with contextlib.suppress(OSError):  # at worst it stays a little longer
                    os.utime(copy, ns=(taken.st_atime_ns, taken.st_mtime_ns))
        done += 1
    return done, tuple(left)


def _newer_data(revision: str) -> SchemaError:
    """The refusal of data a newer build wrote: on a PC, where to get the newest Saba Center;
    on a server, which build to deploy. The revision is a server operator's to look up."""
    if get_settings().server_mode:
        said = (
            f"This server's data was written by a newer build of Saba Center (revision "
            f"{revision}). Deploy that build or a newer one; nothing was changed."
        )
    else:
        said = (
            "This PC's data was written by a newer Saba Center. Install the newest Saba Center "
            "from the App Store at sabamobela.com; nothing was changed."
        )
    return SchemaError(said, code="schema.newer")


def ensure_schema() -> str | None:
    """Upgrade to head if needed. Idempotent, and safe to call on every start.

    Data a newer build wrote is refused, and on a PC a copy is kept before anything is
    migrated (:func:`keep_a_copy`); either refusal is a :class:`SchemaError` that changed
    nothing. A database with no revision yet is new, and has nothing to copy. A start with
    nothing to migrate lets that copy go once it is :data:`COPY_KEPT_FOR` old."""
    current, head = current_revision(), head_revision()
    if current == head:
        _let_an_old_copy_go()
        return current
    if current is not None and not is_known(current):
        log.error("schema.newer_than_this_build", revision=current, head=head)
        raise _newer_data(current)
    copy = None if current is None else keep_a_copy(current)

    log.info(
        "schema.upgrading",
        from_revision=current,
        to_revision=head,
        copy=None if copy is None else str(copy),
    )
    try:
        run_upgrade(alembic_config())
    except Exception as exc:
        # The app does not start without its migrations, and the reason was said only on the
        # console, which the installed app's was nobody's (install review, startup A3). As a
        # string, as `api.unhandled` writes one, so the scrubber reads the trace too. With the
        # copy from before, which is what to go back to.
        log.error(
            "schema.upgrade_failed",
            from_revision=current,
            to_revision=head,
            copy=None if copy is None else str(copy),
            error=type(exc).__name__,
            detail=str(exc),
            traceback="".join(traceback.format_exception(exc)).strip(),
        )
        raise
    log.info("schema.upgraded", revision=head)
    return head
