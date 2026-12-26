"""An update keeps a copy of the data before it changes it, and an older build says why it
cannot open newer data (**D241**; install review, installer A11).

**The copy.** An update's first start brings the database up to the new build's migrations, on
the only copy there was. Nothing kept one first: a migration that failed half-way, or did the
wrong thing, had nothing to go back to, and a scheduled backup needs the vault unlocked and may
be days old. On a PC the start now keeps one, beside the database, as SQLite's ``VACUUM INTO``
writes it: ``app.pre-<revision>.db``, named for the revision it was taken at. One at a time:
the next update's replaces it, and it goes two weeks after it was taken, overwritten first, as
it is the database in the plain. A server's release keeps its own (``deploy/release.sh``).

**An older build.** The installer puts in whatever version it carries, over whatever is there.
Installed over data a newer build had migrated, the app met a revision its migrations do not
have: alembic raised, and the window said only *exited unexpectedly (code 3)*. It refuses now,
changing nothing, in words a person can act on, and the command line says them as it says any
refusal (``error [code]: message``), which is what the window shows (``desktop/startup.cjs``).
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest

from app.server import cli, schema
from app.server.config import get_settings
from app.server.domain.errors import SchemaError
from app.server.infra.db import reset_engine
from app.server.services import backup

#: A revision no build has: what a newer build's database looks like to this one.
NEWER = "ffffffffffff"
ROOT = Path(__file__).resolve().parents[1]


def _db() -> Path:
    return get_settings().db_path


def _stamped(revision: str) -> None:
    """The database, said to be at ``revision``: as a build that has it would have left it."""
    reset_engine()
    with closing(sqlite3.connect(_db())) as connection, connection:
        connection.execute("UPDATE alembic_version SET version_num = ?", (revision,))
    reset_engine()


def _revision_of(file: Path) -> str:
    with closing(sqlite3.connect(file)) as connection:
        return connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]


def _before_head() -> str:
    """The revision the newest migration upgrades from."""
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(schema.alembic_config())
    down = script.get_revision(script.get_current_head()).down_revision
    assert isinstance(down, str), "one revision before the head"
    return down


@pytest.fixture
def an_update(monkeypatch) -> list[Path]:
    """A database one migration behind this build, and the upgrade standing in for the
    migrations: it says which copies were there when it ran, and stamps the head."""
    schema.ensure_schema()
    _stamped(_before_head())
    seen: list[Path] = []

    def run_upgrade(config, target: str = "head") -> None:
        seen.extend(sorted(_db().parent.glob("app.pre-*")))
        _stamped(schema.head_revision())

    monkeypatch.setattr(schema, "run_upgrade", run_upgrade)
    return seen


@pytest.fixture
def shredded(monkeypatch) -> list[str]:
    """The files removed as ``services/backup.py`` removes its own plaintext copies of the
    database: overwritten, all of each, then deleted. By name, in the order they went."""
    gone: list[str] = []
    shred = backup._shred

    def recorded(path: Path) -> None:
        gone.append(path.name)
        shred(path)

    monkeypatch.setattr(backup, "_shred", recorded)
    return gone


# ------------------------------------------------------------------------------- the copy


def test_an_update_keeps_a_copy_of_the_data_before_it_changes_it(an_update) -> None:
    before = _before_head()

    assert schema.ensure_schema() == schema.head_revision()

    copy = _db().parent / f"app.pre-{before}.db"
    assert an_update == [copy], "made before the migrations ran, and nothing half-written"
    assert _revision_of(copy) == before
    assert _revision_of(_db()) == schema.head_revision()


def test_one_copy_is_kept_the_newest(an_update, shredded) -> None:
    older = _db().parent / "app.pre-0123456789ab.db"
    older.write_bytes(b"the copy an earlier update kept")
    half = _db().parent / "app.pre-0123456789ab.db.part"
    half.write_bytes(b"what a start stopped while copying left")

    schema.ensure_schema()

    assert not older.exists()
    assert not half.exists()
    assert sorted(p.name for p in _db().parent.glob("app.pre-*")) == [
        f"app.pre-{_before_head()}.db"
    ]
    # Each a whole database in the plain, or part of one: overwritten before it goes.
    assert sorted(shredded) == [older.name, half.name]


def _work_done(note: str) -> None:
    """A row written to the database, as a day's work in the app would write one."""
    reset_engine()
    with closing(sqlite3.connect(_db())) as connection, connection:
        connection.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
            (f"test.{note}", f'"{note}"', "2026-11-25T00:00:00+00:00"),
        )
    reset_engine()


def _notes_in(file: Path) -> set[str]:
    with closing(sqlite3.connect(file)) as connection:
        found = connection.execute("SELECT key FROM settings WHERE key LIKE 'test.%'").fetchall()
    return {key.removeprefix("test.") for (key,) in found}


def test_the_same_revision_met_again_is_copied_as_it_is_then(
    an_update, shredded, monkeypatch
) -> None:
    """An update whose migrations failed, met again at the same revision: tried again at once, or
    after the older Saba Center was put back and used for days, or a backup restored at that
    revision. The copy from the first try was kept as it was, so the second named a copy without
    the work done in between (install review, second round). The migrations run in one
    transaction (``run_upgrade``), so a try that failed left the data as it found it: copied
    again, it is the data from before the first try, and the work since with it."""
    copy = _db().parent / f"app.pre-{_before_head()}.db"
    upgrade = schema.run_upgrade

    def fails(config, target: str = "head") -> None:
        raise RuntimeError("a migration failed")

    _work_done("before the first try")
    monkeypatch.setattr(schema, "run_upgrade", fails)
    with pytest.raises(RuntimeError):
        schema.ensure_schema()
    assert _notes_in(copy) == {"before the first try"}

    _work_done("in the older build put back")
    monkeypatch.setattr(schema, "run_upgrade", upgrade)
    schema.ensure_schema()

    assert _notes_in(copy) == {"before the first try", "in the older build put back"}
    assert an_update == [copy], "one copy, and nothing half-written beside it"
    aside = f"app.pre-{_before_head()}.before.db.part"
    assert shredded == [aside], "the copy it took the place of, overwritten before it goes"


def test_a_migration_that_fails_leaves_the_data_as_it_found_it(monkeypatch) -> None:
    """Why a copy made again is never half-migrated: an update's migrations run in one
    transaction, so neither what the one before the failure did nor what the failed one wrote
    is kept, and the revision is the one the update started from."""
    from alembic import op
    from alembic.script import ScriptDirectory

    schema.ensure_schema()
    script = ScriptDirectory.from_config(schema.alembic_config())
    newest = script.get_revision(script.get_current_head())
    second = script.get_revision(newest.down_revision)
    assert isinstance(second.down_revision, str), "two revisions before the head"
    _stamped(second.down_revision)

    def note(name: str) -> None:
        op.execute(
            "INSERT INTO settings (key, value, updated_at) "
            f"VALUES ('test.{name}', '\"{name}\"', '2026-11-25T00:00:00+00:00')"
        )

    def fails() -> None:
        note("half-way")
        raise RuntimeError("a migration failed half-way")

    # The two migrations an update one release behind would run, standing in for their own.
    monkeypatch.setattr(second.module, "upgrade", lambda: note("done"))
    monkeypatch.setattr(newest.module, "upgrade", fails)
    monkeypatch.setattr(ScriptDirectory, "from_config", lambda _config: script)

    with pytest.raises(RuntimeError, match="half-way"):
        schema.run_upgrade(schema.alembic_config())

    reset_engine()
    assert _revision_of(_db()) == second.down_revision
    assert _notes_in(_db()) == set()


def test_a_migration_that_fails_takes_back_the_tables_and_columns_made_before_it(
    monkeypatch,
) -> None:
    """The same, when what ran before the failure changed the schema, as an update's migrations
    most often begin. SQLite through the standard library begins a transaction only at the first
    INSERT, UPDATE or DELETE, and a table made, a column added or a batch rebuild's new table
    before it was kept, each on its own (install review, second round). The next start's copy,
    made again, held them at the old revision in place of the clean one, and that start stopped
    on *table already exists*. ``run_upgrade`` begins the transaction itself now, so they are
    taken back with the rest: each start fails for the update's own reason, and the copy it
    names is the data as it was."""
    import sqlalchemy as sa
    from alembic import op
    from alembic.script import ScriptDirectory

    schema.ensure_schema()
    script = ScriptDirectory.from_config(schema.alembic_config())
    newest = script.get_revision(script.get_current_head())
    second = script.get_revision(newest.down_revision)
    assert isinstance(second.down_revision, str), "two revisions before the head"
    _stamped(second.down_revision)

    def makes() -> None:
        op.create_table("probe_made", sa.Column("id", sa.Integer, primary_key=True))
        op.add_column("settings", sa.Column("probe_added", sa.Text, nullable=True))
        with op.batch_alter_table("settings", recreate="always") as batch:
            batch.alter_column("probe_added", existing_type=sa.Text, type_=sa.String(32))

    def fails() -> None:
        op.create_table("probe_half_way", sa.Column("id", sa.Integer, primary_key=True))
        raise RuntimeError("a migration failed half-way")

    monkeypatch.setattr(second.module, "upgrade", makes)
    monkeypatch.setattr(newest.module, "upgrade", fails)
    monkeypatch.setattr(ScriptDirectory, "from_config", lambda _config: script)
    _work_done("before the update")
    tables = _tables_in(_db())

    for _start in ("the update's first", "the next"):
        with pytest.raises(RuntimeError, match="half-way"):
            schema.ensure_schema()

    reset_engine()
    copy = _db().parent / f"app.pre-{second.down_revision}.db"
    for file in (_db(), copy):
        assert _revision_of(file) == second.down_revision, file.name
        assert _tables_in(file) == tables, file.name
        assert "probe_added" not in _columns_of(file, "settings"), file.name
        assert _notes_in(file) == {"before the update"}, f"{file.name}: a rebuilt table's rows"


def _tables_in(file: Path) -> set[str]:
    with closing(sqlite3.connect(file)) as connection:
        found = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        return {name for (name,) in found}


def _columns_of(file: Path, table: str) -> set[str]:
    with closing(sqlite3.connect(file)) as connection:
        return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def test_a_copy_that_cannot_be_made_stops_the_update_and_says_why(an_update, monkeypatch) -> None:
    def full(_target: Path) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(schema, "_vacuum_into", full)

    with pytest.raises(SchemaError) as refused:
        schema.ensure_schema()

    assert refused.value.code == "schema.no_copy"
    assert "could not keep a copy" in refused.value.message
    assert "database or disk is full" in refused.value.message
    assert "nothing was changed" in refused.value.message
    assert an_update == [], "no migration ran"
    assert _revision_of(_db()) == _before_head()
    assert not list(_db().parent.glob("app.pre-*")), "no half-written copy is left"


def test_a_copy_that_cannot_be_made_again_leaves_the_one_before(an_update, monkeypatch) -> None:
    first = _db().parent / f"app.pre-{_before_head()}.db"
    first.write_bytes(b"the copy from the first try")

    def full(_target: Path) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(schema, "_vacuum_into", full)
    with pytest.raises(SchemaError):
        schema.ensure_schema()

    assert first.read_bytes() == b"the copy from the first try"
    assert an_update == [], "no migration ran"


def test_a_copy_another_program_holds_open_is_named_and_left_whole(an_update, monkeypatch) -> None:
    """It was overwritten first and deleted after, and Windows refuses the delete while a
    database browser has it open: the one copy was gone, and the message blamed a full disk."""
    first = _db().parent / f"app.pre-{_before_head()}.db"
    first.write_bytes(b"the copy from the first try")
    replace = os.replace

    def held(source, target) -> None:
        if Path(source) == first:
            raise PermissionError(13, "The process cannot access the file")
        replace(source, target)

    monkeypatch.setattr(schema.os, "replace", held)
    with pytest.raises(SchemaError) as refused:
        schema.ensure_schema()

    assert first.read_bytes() == b"the copy from the first try"
    assert refused.value.code == "schema.copy_in_use"
    assert first.name in refused.value.message
    assert "open in another program" in refused.value.message
    assert "disk" not in refused.value.message
    assert an_update == [], "no migration ran"
    assert [p.name for p in _db().parent.glob("app.pre-*")] == [first.name]


def test_a_half_written_copy_goes_with_the_old_one(shredded) -> None:
    """A start stopped while copying left it, plain as the database, until the next update."""
    schema.ensure_schema()
    half = _db().parent / "app.pre-0123456789ab.db.part"
    half.write_bytes(b"what a start stopped while copying left")
    schema.ensure_schema()
    assert half.exists(), "it may be a copy another start is making now"
    _taken(half, days_ago=1.1)

    schema.ensure_schema()

    assert not half.exists()
    assert shredded == [half.name]


def _taken(copy: Path, days_ago: float) -> None:
    """The copy, as old as a copy taken ``days_ago`` days ago."""
    then = time.time() - days_ago * 86400
    os.utime(copy, (then, then))


def test_the_copy_is_kept_two_weeks_from_the_update_and_no_longer(an_update, shredded) -> None:
    """It is the database as plain as ``app.db``, and it keeps what was deleted after it was
    taken: rows a migration scrubbed on purpose, a person's copy of the vault's key removed since.
    It was kept until the next update that migrates, which may be months (install review, second
    round). A start at the head lets it go once it is older than ``COPY_KEPT_FOR``: by then what
    an update did wrong has come to light in use, and going back to it would lose the work since.
    """
    schema.ensure_schema()
    copy = _db().parent / f"app.pre-{_before_head()}.db"
    assert schema.COPY_KEPT_FOR.days == 14

    _taken(copy, days_ago=13.9)
    schema.ensure_schema()
    assert copy.exists() and shredded == []

    _taken(copy, days_ago=14.1)
    schema.ensure_schema()
    assert not copy.exists()
    assert shredded == [copy.name]


def test_a_new_database_has_nothing_to_copy() -> None:
    schema.ensure_schema()

    assert not list(_db().parent.glob("app.pre-*"))


def test_a_server_keeps_no_copy_of_its_own(an_update, monkeypatch) -> None:
    """Its release copies the database before it changes anything (``deploy/release.sh``)."""
    monkeypatch.setenv("TGSELL_PUBLIC_URL", "https://center.example")
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", "172.30.0.10")
    monkeypatch.setenv("TGSELL_PEPPER", "a-secret-made-on-the-server-and-kept-there-0123456789")
    get_settings.cache_clear()

    schema.ensure_schema()

    assert an_update == []
    assert not list(_db().parent.glob("app.pre-*"))


# ------------------------------------------------------------------------- an older build


def test_data_from_a_newer_build_is_refused_and_left_as_it_was(monkeypatch) -> None:
    schema.ensure_schema()
    _stamped(NEWER)
    monkeypatch.setattr(schema, "run_upgrade", lambda *_: pytest.fail("nothing is migrated"))
    kept = _db().read_bytes()

    with pytest.raises(SchemaError) as refused:
        schema.ensure_schema()

    assert refused.value.code == "schema.newer"
    assert refused.value.message == (
        "This PC's data was written by a newer Saba Center. Install the newest Saba Center "
        "from the App Store at sabamobela.com; nothing was changed."
    )
    assert _db().read_bytes() == kept
    assert not list(_db().parent.glob("app.pre-*"))


def test_the_guide_says_which_builds_refuse_it() -> None:
    """Only builds from this one on refuse: 0.2.1 and earlier, installed over data a later build
    migrated, still stop with alembic's traceback. The guide said an older Saba Center does not
    open such data, of every older build."""
    guide = " ".join((ROOT / "docs" / "DESKTOP_BUILD.md").read_text(encoding="utf-8").split())

    assert "from the first release after 0.2.1 on" in guide
    assert "0.2.1 and earlier have no such refusal" in guide


@pytest.fixture
def _logging_put_back():
    """`cli.main` points the root logger at this test's captured output, which pytest closes."""
    yield
    logging.basicConfig(handlers=[logging.NullHandler()], force=True)


def test_the_command_line_says_it_in_a_line_of_its_own(capsys, _logging_put_back) -> None:
    """The installed app's server is ``tgsell serve``, and the window reads its console: the
    refusal is the one line ``error [code]: message``, as every refusal of the command line is,
    not a traceback."""
    schema.ensure_schema()
    _stamped(NEWER)

    assert cli.main(["doctor"]) == 2

    said = capsys.readouterr().err.strip().splitlines()
    assert said[-1] == (
        "error [schema.newer]: This PC's data was written by a newer Saba Center. Install the "
        "newest Saba Center from the App Store at sabamobela.com; nothing was changed."
    )
    assert not any("Traceback" in line for line in said)


def test_a_server_says_it_in_a_server_s_words(monkeypatch) -> None:
    monkeypatch.setenv("TGSELL_PUBLIC_URL", "https://center.example")
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", "172.30.0.10")
    monkeypatch.setenv("TGSELL_PEPPER", "a-secret-made-on-the-server-and-kept-there-0123456789")
    get_settings.cache_clear()
    schema.ensure_schema()
    _stamped(NEWER)

    with pytest.raises(SchemaError) as refused:
        schema.ensure_schema()

    assert refused.value.message == (
        f"This server's data was written by a newer build of Saba Center (revision {NEWER}). "
        "Deploy that build or a newer one; nothing was changed."
    )


def test_each_refusal_fits_the_line_the_window_shows(an_update, monkeypatch) -> None:
    """The window keeps a console line of up to ``LINE_LENGTH`` characters
    (``desktop/startup.cjs``), and the refusal is one, after its code: cut, its sentence would
    end in the middle, and the window shows it as the reason."""
    startup = (ROOT / "desktop" / "startup.cjs").read_text(encoding="utf-8")
    shown = int(re.search(r"^const LINE_LENGTH = (\d+);$", startup, re.M).group(1))

    def long(_target: Path) -> None:
        raise sqlite3.OperationalError("a reason the system gave at great length " * 10)

    monkeypatch.setattr(schema, "_vacuum_into", long)
    with pytest.raises(SchemaError) as no_copy:
        schema.ensure_schema()
    _stamped(NEWER)
    with pytest.raises(SchemaError) as newer:
        schema.ensure_schema()

    for refused in (no_copy.value, newer.value):
        assert len(f"error [{refused.code}]: {refused.message}") <= shown, refused.code
