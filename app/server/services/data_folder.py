"""The paths this copy wrote down follow its data folder to its new name (2026-11-29).

The installed app's data folder was ``%LOCALAPPDATA%\\TG Sell Automations``, the app's name until
the operator renamed it, and is ``%LOCALAPPDATA%\\Saba Center`` (the owner: *"rename this also,
make %LOCALAPPDATA%\\Saba center, keep this"*). The window moves the folder, whole, the first
time a copy that knows the new name starts (``desktop/datafolder.cjs``), and hands the server
the folder it then is.

The files move. The absolute paths the database holds do not, and each would name a folder
that is no longer there:

* a file held aside (``quarantine_items.stored_path``) is looked for there when its other half
  arrives, and would not be found;
* a delivery accepted and still waiting its turn (an ``import_path`` task, a live hub lease's
  folder) would have nothing to read;
* a backup folder the owner chose inside the data folder would be made again under the old
  name, beside the data it is meant to copy.

So at the start, once the schema is ready and before the worker takes a task, every such path
is rewritten under the folder the app now has. The two the app never reads back — an account's
``vault_path`` and a connected account's ``session_path`` are derived from the settings each
time — are followed too, so that the database does not name a folder that is not there.

Only for the installed app, and only when its data folder *is* the renamed one. start.bat's copy
keeps its data in the repository, whatever that folder is called, a server's in its volume, and
a copy whose move was refused at this start is still on the old name, where its paths are right
as they are.

Since the review of the move, before 0.2.4 went out (**D253**):

* the whole folder is followed, ``...\\Saba Center``, and not only ``data`` in it: a folder the
  operator chose beside ``data`` moved with the rest;
* an import that failed or was given up on is followed too, since it can be asked for again;
* it never stops a start (``main.lifespan``): should it raise, what it changed is rolled back,
  the failure is logged as ``data_folder.follow_failed``, and the next start follows again.

The vault's pepper is filed in the keyring under ``tg-sell-automations`` (``infra/secrets``),
which is not this folder's name and is not touched: a pepper under a new name would be a vault
nobody can open.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..config import get_settings
from ..domain.states import TaskState
from ..infra.logging import get_logger
from ..infra.models import (
    Account,
    HubLease,
    ImportRun,
    QuarantineItem,
    SellerAccount,
    SettingRow,
    Task,
)

log = get_logger("data_folder")

#: The folder's name, and the one it had (``desktop/datafolder.cjs`` holds the same two).
NAME = "Saba Center"
NAME_BEFORE = "TG Sell Automations"

#: Where a path under the data folder is written down, by table. ``imports.source_path``
#: is the operator's own folder for a typed path, and the app's inbox for an accepted delivery.
_COLUMNS = (
    ("imports", ImportRun, "source_path"),
    ("quarantine_items", QuarantineItem, "stored_path"),
    ("accounts", Account, "vault_path"),
    ("seller_accounts", SellerAccount, "session_path"),
    ("hub_leases", HubLease, "folder"),
)

#: The settings that hold a folder (``app_settings``: the *Backup folder*).
_SETTINGS = ("config.backups_dir",)


def roots(data_dir: Path, *, installed: bool) -> tuple[str, str] | None:
    """``(before, now)``: the app's folder as paths were written under its old name, and as it
    is. ``None`` when this copy's data folder is not the renamed one.

    The whole folder, ``...\\Saba Center``, and not only ``data`` inside it (**D253**): a
    Backup folder the operator chose beside ``data`` -- ``...\\TG Sell Automations\\backups``
    -- moved with the rest, and left unfollowed the app made the old-named folder again to
    write backups into. Every path under ``data`` is under the whole folder too.

    And only for the installed app (**D253**), which ``installed`` says: the server its
    window started, as the window tells it (``settings.installed_app``; ``desktop/main.cjs``
    sets ``TGSELL_WINDOW_SHELL=electron``, **D237**). The window is also what moves the folder,
    so only a server it started has a folder that was moved. The folder's name alone is not
    enough: a copy of the code that sits in a folder named ``Saba Center`` keeps its data in
    ``Saba Center\\data`` too, was never moved, and is not this module's to touch.
    """
    if not installed:
        return None
    folder = data_dir.parent
    if folder.name.casefold() != NAME.casefold():
        return None
    return str(folder.with_name(NAME_BEFORE)), str(folder)


def _as_windows_compares(path: str) -> str:
    """``path`` in one spelling, to compare and never to store. ``/`` is one character for one,
    so what was cut to the old folder's length before this is still cut in the right place."""
    return path.replace("/", "\\").casefold()


def _moved(path: object, before: str, now: str) -> str | None:
    """``path`` under the new folder, when it is under the old one; else ``None``.

    Compared as Windows compares them, without regard to case and with either separator,
    before the name as after it: ``C:/Users/…/TG Sell Automations`` is the same folder.
    *Under* is the folder itself or a separator after it: ``…\\TG Sell Automations-old\\x`` is
    not under ``…\\TG Sell Automations``. What comes after the folder is kept as it was written.
    """
    if not isinstance(path, str) or len(path) < len(before):
        return None
    if _as_windows_compares(path[: len(before)]) != _as_windows_compares(before):
        return None
    rest = path[len(before) :]
    if rest and rest[0] not in "\\/":
        return None
    return now + rest


def now_at(path: str) -> str:
    """Where a folder written down under the old name is now: under the new folder, when this
    copy's data folder is the renamed one and ``path`` was under the old one; else ``path`` as
    it is.

    For a record that is read and never rewritten: the audit of the folders chosen, and the
    list of folders backups were written to, which ``services/backup`` reads to find every set a
    new recovery key has to reach (**D253**). What the app goes on using is rewritten once, by
    :func:`follow`.
    """
    settings = get_settings()
    found = roots(settings.data_dir, installed=settings.installed_app)
    if found is None:
        return path
    moved = _moved(path, *found)
    return path if moved is None else moved


def follow(
    session: Session, *, data_dir: Path | None = None, installed: bool | None = None
) -> dict[str, int]:
    """Rewrite what was written down under the data folder's old name. Answers how many rows of
    each table changed; nothing, and no row read, for a copy whose folder was never renamed.

    Asked again it changes nothing: a path already under the new folder is not under the old.
    ``data_dir`` and ``installed`` are the settings' own unless a test gives them.
    """
    settings = get_settings()
    found = roots(
        data_dir if data_dir is not None else settings.data_dir,
        installed=settings.installed_app if installed is None else installed,
    )
    if found is None:
        return {}
    before, now = found
    changed: dict[str, int] = {}

    def count(table: str) -> None:
        changed[table] = changed.get(table, 0) + 1

    for table, model, column in _COLUMNS:
        field = getattr(model, column)
        for row in session.scalars(select(model).where(field.contains(NAME_BEFORE))):
            moved = _moved(getattr(row, column), before, now)
            if moved is not None:
                setattr(row, column, moved)
                count(table)

    for key in _SETTINGS:
        row = session.get(SettingRow, key)
        moved = _moved(row.value, before, now) if row is not None else None
        if moved is not None:
            row.value = moved
            count("settings")

    # An import reads the folder its task names. One that ran to its end keeps the path it ran
    # with: that is what it read. Every other one is followed (D253), the failed and the dead
    # too: the operator can ask for those again (*Retry*, ``routes/imports.retry_task``), and
    # the task would then read a folder that is no longer there.
    for task in session.scalars(
        select(Task).where(Task.kind == "import_path", Task.state != TaskState.DONE)
    ):
        payload = task.payload if isinstance(task.payload, dict) else {}
        moved = _moved(payload.get("source_path"), before, now)
        if moved is not None:
            task.payload = {**payload, "source_path": moved}
            # Its path is all that changes. ``updated_at`` is when a task that gave up did so,
            # which the bell and the Lanes tab say (``routes/imports.list_dead_tasks``), and
            # written again as it stands it is not moved to now.
            flag_modified(task, "updated_at")
            count("tasks")

    if changed:
        log.info("data_folder.followed", **changed)
    return changed
