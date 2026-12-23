"""What the database wrote down under the data folder's old name follows it to the new one.

The installed app's data folder was ``%LOCALAPPDATA%\\TG Sell Automations`` and is
``%LOCALAPPDATA%\\Saba Center`` (the owner, 2026-11-29; ``desktop/datafolder.cjs`` moves the
folder, whole, the first time a copy that knows the new name starts). The files move; the
absolute paths the database holds do not, and each would name a folder that is no longer there:
a file held aside could not be found when its other half arrived, an accepted delivery still
waiting its turn would have nothing to read, and a backup folder chosen inside the old one
would make the old folder again.

Held here:

* each such path is rewritten at the start, under the new folder, with the rest of it as it was;
* a path that is not under the old data folder is left alone, however alike it reads;
* asked twice, the second time changes nothing;
* a copy whose data folder is not the renamed one — start.bat's, a server's, the old name still
  in use because its move was refused — is left entirely alone.

And since the review of the move before 0.2.4 went out (**D253**):

* a folder the operator chose beside ``data``, in the old-named folder, is followed too;
* an import that failed or was given up on is followed, since it can be asked for again, and
  still says when it gave up;
* only the installed app's server follows anything: a copy of the code in a folder that
  happens to be named ``Saba Center`` is left alone;
* a follow that raises does not stop the app starting, and leaves nothing half-changed;
* a Backup folder read before the follow is read again after it;
* a folder named in a record that is never rewritten is read where it is now.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.server import worker
from app.server.config import get_settings
from app.server.domain.states import QuarantineReason, TaskState
from app.server.infra.db import reset_engine, session_scope, utcnow
from app.server.infra.models import (
    Account,
    HubLease,
    ImportRun,
    QuarantineItem,
    SellerAccount,
    SettingRow,
    Task,
)
from app.server.schema import ensure_schema
from app.server.services import app_settings, data_folder

PHONE = "15550001111"


@pytest.fixture
def folders(tmp_path) -> tuple[Path, Path]:
    """``(before, now)``: the data folder under its old name and under its new one."""
    ensure_schema()
    return (
        tmp_path / "Local" / "TG Sell Automations" / "data",
        tmp_path / "Local" / "Saba Center" / "data",
    )


@pytest.fixture
def installed(tmp_path, monkeypatch) -> tuple[Path, Path]:
    """The installed app's server as its window starts it (``desktop/main.cjs``,
    ``startBackend``): handed the renamed folder's ``data`` as its data folder, and told that it
    is the installed app. ``(before, now)``, as ``folders`` gives them."""
    before = tmp_path / "Local" / "TG Sell Automations" / "data"
    now = tmp_path / "Local" / "Saba Center" / "data"
    monkeypatch.setenv("TGSELL_DATA_DIR", str(now))
    monkeypatch.setenv("TGSELL_WINDOW_SHELL", "electron")
    get_settings.cache_clear()
    reset_engine()
    ensure_schema()
    return before, now


def _written_under(before: Path) -> dict[str, int]:
    """Rows as a copy that ran under the old name left them, and one of each that is not its."""
    elsewhere = Path("E:/deliveries/batch-07")
    with session_scope() as session:
        run = ImportRun(source_path=str(before / "inbox" / "delivery-9"), source_kind="folder")
        other_run = ImportRun(source_path=str(elsewhere), source_kind="folder")
        session.add_all([run, other_run])
        session.flush()
        held = QuarantineItem(
            import_id=run.id,
            reason=QuarantineReason.BAD_SESSION,
            phone=PHONE,
            filename=f"{PHONE}.session",
            stored_path=str(before / "quarantine" / "bad_session" / f"{PHONE}.session"),
            source_path=str(elsewhere / f"{PHONE}.session"),
        )
        account = Account(
            phone=PHONE,
            vault_path=str(before / "vault" / PHONE),
            import_id=run.id,
        )
        seller = SellerAccount(
            phone="8801711000007",
            label="the operator's own",
            authorized=True,
            session_path=str(before / "sellers" / "8801711000007.session"),
        )
        lease = HubLease(
            lease_id="lease-1",
            account_id="hub-account-1",
            fencing=1,
            folder=str(before / "inbox" / "hub" / "lease-1"),
        )
        session.add_all([held, account, seller, lease])
        session.add(
            SettingRow(key="config.backups_dir", value=str(before / "backups"), updated_by="owner")
        )
        waiting = worker.enqueue(
            session, "import_path", {"source_path": str(before / "inbox" / "delivery-9")}
        )
        typed = worker.enqueue(session, "import_path", {"source_path": str(elsewhere)})
        session.flush()
        return {
            "run": run.id,
            "other_run": other_run.id,
            "held": held.id,
            "account": account.id,
            "seller": seller.id,
            "waiting": waiting.id,
            "typed": typed.id,
        }


def _now(ids: dict[str, int]) -> dict[str, str]:
    with session_scope() as session:
        return {
            "run": session.get(ImportRun, ids["run"]).source_path,
            "other_run": session.get(ImportRun, ids["other_run"]).source_path,
            "held": session.get(QuarantineItem, ids["held"]).stored_path,
            "held_from": session.get(QuarantineItem, ids["held"]).source_path,
            "account": session.get(Account, ids["account"]).vault_path,
            "seller": session.get(SellerAccount, ids["seller"]).session_path,
            "lease": session.get(HubLease, "lease-1").folder,
            "backups": session.get(SettingRow, "config.backups_dir").value,
            "waiting": session.get(Task, ids["waiting"]).payload["source_path"],
            "typed": session.get(Task, ids["typed"]).payload["source_path"],
        }


def test_each_path_under_the_old_folder_is_rewritten_under_the_new_one(folders) -> None:
    before, now = folders
    ids = _written_under(before)

    with session_scope() as session:
        followed = data_folder.follow(session, data_dir=now, installed=True)

    assert _now(ids) == {
        "run": str(now / "inbox" / "delivery-9"),
        "other_run": str(Path("E:/deliveries/batch-07")),
        "held": str(now / "quarantine" / "bad_session" / f"{PHONE}.session"),
        # Where the file came from is the operator's own folder, and is not the app's to move.
        "held_from": str(Path("E:/deliveries/batch-07") / f"{PHONE}.session"),
        "account": str(now / "vault" / PHONE),
        "seller": str(now / "sellers" / "8801711000007.session"),
        "lease": str(now / "inbox" / "hub" / "lease-1"),
        "backups": str(now / "backups"),
        "waiting": str(now / "inbox" / "delivery-9"),
        "typed": str(Path("E:/deliveries/batch-07")),
    }
    assert followed == {
        "imports": 1,
        "quarantine_items": 1,
        "accounts": 1,
        "seller_accounts": 1,
        "hub_leases": 1,
        "settings": 1,
        "tasks": 1,
    }


def test_asked_again_nothing_changes(folders) -> None:
    before, now = folders
    ids = _written_under(before)
    with session_scope() as session:
        data_folder.follow(session, data_dir=now, installed=True)
    first = _now(ids)

    with session_scope() as session:
        assert data_folder.follow(session, data_dir=now, installed=True) == {}

    assert _now(ids) == first


def test_a_task_that_has_ended_keeps_the_path_it_ran_with(folders) -> None:
    """What ran is history: the path a finished import read is the one it read."""
    before, now = folders
    ids = _written_under(before)
    with session_scope() as session:
        session.get(Task, ids["waiting"]).state = TaskState.DONE

    with session_scope() as session:
        followed = data_folder.follow(session, data_dir=now, installed=True)

    assert "tasks" not in followed
    assert _now(ids)["waiting"] == str(before / "inbox" / "delivery-9")


@pytest.mark.parametrize(
    "beside",
    [
        # Beside the old folder, under a name that only begins as its name does.
        lambda local: local / "TG Sell Automations-old" / "data" / "quarantine",
        lambda local: local / "TG Sell Automations (copy)" / "backups",
        # The old name, in another place altogether: somebody's own folder.
        lambda local: local.parent / "Elsewhere" / "TG Sell Automations" / "data" / "inbox",
    ],
    ids=["a longer name", "a copy of it", "the same name elsewhere"],
)
def test_a_path_that_only_reads_alike_is_left_alone(folders, beside) -> None:
    """Only what is under this PC's own old-named folder moved. (Until D253 this was
    ``data-old`` beside ``data``, *inside* the old folder: that one moved with the rest and is
    followed now, as the tests further down hold.)"""
    before, now = folders
    another = beside(before.parent.parent)
    with session_scope() as session:
        run = ImportRun(source_path=str(another), source_kind="folder")
        session.add(run)
        session.add(SettingRow(key="config.backups_dir", value=str(another), updated_by="owner"))
        waiting = worker.enqueue(session, "import_path", {"source_path": str(another)})
        session.flush()
        run_id, task_id = run.id, waiting.id

    with session_scope() as session:
        assert data_folder.follow(session, data_dir=now, installed=True) == {}

    with session_scope() as session:
        assert session.get(ImportRun, run_id).source_path == str(another)
        assert session.get(SettingRow, "config.backups_dir").value == str(another)
        assert session.get(Task, task_id).payload == {"source_path": str(another)}


@pytest.mark.parametrize(
    "where",
    [
        Path("data"),  # start.bat's copy: the repository's own folder
        Path("/var/lib/saba-center/data"),  # the copy on a server
    ],
    ids=["start.bat", "a server"],
)
def test_a_copy_whose_folder_is_not_the_renamed_one_is_left_alone(folders, where) -> None:
    before, _now_folder = folders
    ids = _written_under(before)
    untouched = _now(ids)

    with session_scope() as session:
        assert data_folder.follow(session, data_dir=where, installed=True) == {}

    assert _now(ids) == untouched


def test_a_copy_still_on_the_old_name_is_left_alone(folders) -> None:
    """Its move was refused at this start (``desktop/datafolder.cjs``): the paths are right as
    they are, and are followed at the start that moves the folder."""
    before, _now_folder = folders
    ids = _written_under(before)
    untouched = _now(ids)

    with session_scope() as session:
        assert data_folder.follow(session, data_dir=before, installed=True) == {}

    assert _now(ids) == untouched


# ------------------------------------------------------- beside the data, in the same folder


def test_a_folder_chosen_beside_the_data_is_followed_too(folders) -> None:
    """The whole folder moved, not only ``data`` in it. A Backup folder chosen at
    ``...\\TG Sell Automations\\backups`` is at ``...\\Saba Center\\backups`` now; left as
    it was written, the next backup made the old-named folder again."""
    before, now = folders
    with session_scope() as session:
        session.add(
            SettingRow(
                key="config.backups_dir",
                value=str(before.parent / "backups"),
                updated_by="owner",
            )
        )
        run = ImportRun(source_path=str(before.parent / "deliveries" / "one"), source_kind="folder")
        session.add(run)
        session.flush()
        run_id = run.id

    with session_scope() as session:
        followed = data_folder.follow(session, data_dir=now, installed=True)

    assert followed == {"imports": 1, "settings": 1}
    with session_scope() as session:
        assert session.get(SettingRow, "config.backups_dir").value == str(now.parent / "backups")
        assert session.get(ImportRun, run_id).source_path == str(now.parent / "deliveries" / "one")


def test_the_old_folder_itself_is_the_new_folder_itself(folders) -> None:
    before, now = folders
    with session_scope() as session:
        session.add(
            SettingRow(key="config.backups_dir", value=str(before.parent), updated_by="owner")
        )

    with session_scope() as session:
        assert data_folder.follow(session, data_dir=now, installed=True) == {"settings": 1}

    with session_scope() as session:
        assert session.get(SettingRow, "config.backups_dir").value == str(now.parent)


def test_the_old_folder_is_matched_as_windows_matches_it(folders) -> None:
    """Without regard to case, and with either separator after it."""
    _before, now = folders
    local = now.parent.parent
    written = f"{str(local).upper()}/tg sell automations/Data/inbox/delivery-9"
    with session_scope() as session:
        run = ImportRun(source_path=written, source_kind="folder")
        session.add(run)
        session.flush()
        run_id = run.id

    with session_scope() as session:
        data_folder.follow(session, data_dir=now, installed=True)

    with session_scope() as session:
        assert session.get(ImportRun, run_id).source_path == (f"{now.parent}/Data/inbox/delivery-9")


OLD = r"C:\Users\U\AppData\Local\TG Sell Automations"
NEW = r"C:\Users\U\AppData\Local\Saba Center"


@pytest.mark.parametrize(
    ("written", "followed"),
    [
        ("C:/Users/U/AppData/Local/TG Sell Automations/backups", NEW + "/backups"),
        (r"C:\Users\U\AppData\Local/TG Sell Automations\data", NEW + r"\data"),
        ("c:/users/u/appdata/local/tg sell automations", NEW),
        (OLD + "/data/inbox", NEW + "/data/inbox"),
        (OLD.upper() + r"\DATA", NEW + r"\DATA"),
    ],
    ids=["all forward", "one forward", "forward and lower case", "after the name", "upper case"],
)
def test_windows_spells_one_folder_with_either_separator(written, followed) -> None:
    """``C:/Users`` and ``C:\\Users`` are one folder to Windows, before the name as after it.

    Windows' own spellings, given as text, so that a Linux run asks this too: there both of
    ``folders``' paths are written with ``/``, and the difference never came up.
    """
    assert data_folder._moved(written, OLD, NEW) == followed


@pytest.mark.parametrize(
    "written",
    [
        "C:/Users/U/AppData/Local/TG Sell Automations-old/backups",
        "C:/Users/U/AppData/Local/TG Sell Automations2",
        "D:/Users/U/AppData/Local/TG Sell Automations/backups",
        "C:/Users/U/AppData/Local/Saba Center/backups",
        "C:/Users/U",
        "",
        None,
    ],
)
def test_another_folder_is_left_alone_with_either_separator(written) -> None:
    assert data_folder._moved(written, OLD, NEW) is None


def test_a_backup_folder_written_with_forward_slashes_is_followed(folders) -> None:
    """Left behind, the app would make the old-named folder again to write its backups into.

    The settings page writes the folder with Windows' own separator (``_coerce_path``), so this
    is a row something else wrote. The follow reads the row, and not who wrote it.
    """
    before, now = folders
    written = (before.parent / "backups").as_posix()
    with session_scope() as session:
        session.add(SettingRow(key="config.backups_dir", value=written, updated_by="owner"))

    with session_scope() as session:
        assert data_folder.follow(session, data_dir=now, installed=True) == {"settings": 1}
        assert data_folder.follow(session, data_dir=now, installed=True) == {}, "asked twice"

    with session_scope() as session:
        moved = session.get(SettingRow, "config.backups_dir").value
    assert Path(moved) == now.parent / "backups"


# ------------------------------------------------------------ an import that can be asked again


@pytest.mark.parametrize("state", [TaskState.FAILED, TaskState.DEAD], ids=["failed", "dead"])
def test_an_import_that_did_not_finish_is_followed_since_it_can_be_asked_again(
    folders, state
) -> None:
    """*Retry* on a failed or dead import runs it with the payload it has
    (``routes/imports.retry_task``): under the old name it would read a folder that is no longer
    there. Its path is all that changes: it is as failed as it was, and gave up when it did,
    which the bell and the Lanes tab say from ``updated_at``."""
    before, now = folders
    ids = _written_under(before)
    with session_scope() as session:
        session.execute(
            update(Task)
            .where(Task.id == ids["waiting"])
            .values(state=state, updated_at=utcnow() - timedelta(days=3))
        )
    with session_scope() as session:
        gave_up = session.get(Task, ids["waiting"]).updated_at

    with session_scope() as session:
        followed = data_folder.follow(session, data_dir=now, installed=True)

    assert followed["tasks"] == 1
    assert _now(ids)["waiting"] == str(now / "inbox" / "delivery-9")
    assert _now(ids)["typed"] == str(Path("E:/deliveries/batch-07")), "the operator's own folder"
    with session_scope() as session:
        task = session.get(Task, ids["waiting"])
        assert task.state is state, "only its path changes"
        assert task.updated_at == gave_up, "and not when it gave up"


def test_a_task_of_another_kind_keeps_what_it_was_given(folders) -> None:
    before, now = folders
    with session_scope() as session:
        other = worker.enqueue(session, "verify_account", {"source_path": str(before / "x")})
        session.flush()
        other_id = other.id

    with session_scope() as session:
        assert "tasks" not in data_folder.follow(session, data_dir=now, installed=True)

    with session_scope() as session:
        assert session.get(Task, other_id).payload == {"source_path": str(before / "x")}


# ------------------------------------------------------------------ only the installed app


def test_a_copy_of_the_code_in_a_folder_named_saba_center_is_left_alone(folders) -> None:
    """The owner's own checkout is ``F:\\Saba\\Saba Center``, and start.bat keeps its data in
    ``data`` inside it: the folder's name says nothing. Nothing moved that copy's folder."""
    before, now = folders
    ids = _written_under(before)
    untouched = _now(ids)

    assert data_folder.roots(now, installed=False) is None
    with session_scope() as session:
        assert data_folder.follow(session, data_dir=now, installed=False) == {}

    assert _now(ids) == untouched


def test_only_a_server_its_window_started_follows_the_folder(installed, monkeypatch) -> None:
    """``desktop/main.cjs`` starts the installed app's server with
    ``TGSELL_WINDOW_SHELL=electron`` (D237), and is what moves the folder. Without that word --
    start.bat, ``serve``, a copy of the code -- the very same data folder is left alone."""
    before, now = installed
    ids = _written_under(before)
    untouched = _now(ids)

    monkeypatch.delenv("TGSELL_WINDOW_SHELL")
    get_settings.cache_clear()
    assert get_settings().installed_app is False
    with session_scope() as session:
        assert data_folder.follow(session) == {}
    assert _now(ids) == untouched

    monkeypatch.setenv("TGSELL_WINDOW_SHELL", "electron")
    get_settings.cache_clear()
    with session_scope() as session:
        assert data_folder.follow(session)["imports"] == 1
    assert _now(ids)["held"] == str(now / "quarantine" / "bad_session" / f"{PHONE}.session")

    main_cjs = (Path(__file__).resolve().parents[1] / "desktop" / "main.cjs").read_text("utf-8")
    assert 'TGSELL_WINDOW_SHELL: "electron"' in main_cjs, "the window still says so"


def test_the_installed_app_on_the_old_name_or_elsewhere_is_left_alone(folders) -> None:
    before, now = folders

    assert data_folder.roots(before, installed=True) is None
    assert data_folder.roots(Path("/var/lib/saba-center/data"), installed=True) is None
    assert data_folder.roots(now, installed=True) == (str(before.parent), str(now.parent))


# ------------------------------------------------- a record that is read and never rewritten


def test_a_folder_in_a_record_that_is_not_rewritten_is_read_where_it_is_now(
    installed, monkeypatch
) -> None:
    """The audit of the folders chosen is history, and stays as it was written. What reads a
    folder out of it (``backup._folders_chosen_before``) asks where that folder is now."""
    before, now = installed

    assert data_folder.now_at(str(before / "backups")) == str(now / "backups")
    assert data_folder.now_at(str(before.parent / "backups")) == str(now.parent / "backups")
    assert data_folder.now_at(str(now / "backups")) == str(now / "backups")
    assert data_folder.now_at("E:\\Backups") == "E:\\Backups", "somebody's own folder"
    beside = str(before.parent.with_name("TG Sell Automations-old") / "backups")
    assert data_folder.now_at(beside) == beside

    # A copy that is not the installed app's has moved nothing, whatever its folder is called.
    monkeypatch.delenv("TGSELL_WINDOW_SHELL")
    get_settings.cache_clear()
    assert data_folder.now_at(str(before / "backups")) == str(before / "backups")


# ------------------------------------------------------------------------------ at the start


@pytest.fixture
def start(monkeypatch):
    """The app's own start-up, for real, without the worker it would start."""
    monkeypatch.setenv("TGSELL_WORKER_ENABLED", "false")
    get_settings.cache_clear()

    def run() -> int:
        from app.server.main import create_app

        with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
            return client.get("/api/v1/health").status_code

    yield run
    get_settings.cache_clear()


class _Said:
    """The start's log, with what it logged as an error kept."""

    def __init__(self, log) -> None:
        self._log = log
        self.errors: list[tuple[str, dict]] = []

    def error(self, event: str, **fields) -> None:
        self.errors.append((event, fields))
        self._log.error(event, **fields)

    def __getattr__(self, name: str):
        return getattr(self._log, name)


def test_the_installed_apps_own_start_follows_its_folder(installed, start) -> None:
    """The whole of it, with nothing stood in: the settings the window gives, the start, and
    every path under the folder the app now has."""
    before, now = installed
    ids = _written_under(before)

    assert start() == 200

    after = _now(ids)
    assert after["held"] == str(now / "quarantine" / "bad_session" / f"{PHONE}.session")
    assert after["waiting"] == str(now / "inbox" / "delivery-9")
    assert after["backups"] == str(now / "backups")
    assert after["typed"] == str(Path("E:/deliveries/batch-07")), "the operator's own folder"


def test_a_follow_that_raises_does_not_stop_the_app_starting(installed, start, monkeypatch) -> None:
    """0.2.4 installs itself and a copy that moved its data cannot be taken back: a start that
    raised here would lock the PC out at every start. It is logged, what it had changed is
    rolled back, and the app starts; the next start follows again."""
    from app.server import main

    before, now = installed
    ids = _written_under(before)
    untouched = _now(ids)
    following = data_folder.follow

    def breaks_half_way(session):
        following(session)
        session.flush()
        raise RuntimeError("database is locked")

    said = _Said(main.log)
    monkeypatch.setattr(main, "log", said)
    monkeypatch.setattr(data_folder, "follow", breaks_half_way)

    assert start() == 200, "the app started, and answers"

    assert _now(ids) == untouched, "nothing is left half-changed"
    failed = [fields for event, fields in said.errors if event == "data_folder.follow_failed"]
    assert failed == [{"error_type": "RuntimeError", "error": "database is locked"}]

    # The next start, with nothing in its way, follows what this one could not.
    monkeypatch.setattr(data_folder, "follow", following)
    assert start() == 200
    assert _now(ids)["held"] == str(now / "quarantine" / "bad_session" / f"{PHONE}.session")


def test_a_backup_folder_read_before_the_follow_is_not_answered_from_memory(
    installed, start, monkeypatch
) -> None:
    """The settings are kept in memory for a while (``app_settings``). A Backup folder read
    before the follow would go on being answered under the old name, and a backup made in that
    while would make the old-named folder again."""
    before, now = installed
    _written_under(before)
    # Kept for as long as the test runs: only being told to forget reads it again.
    monkeypatch.setattr(app_settings, "CACHE_TTL", 3600.0)
    assert Path(app_settings.value("backups_dir")) == before / "backups"

    assert start() == 200

    assert Path(app_settings.value("backups_dir")) == now / "backups"


def test_the_start_follows_the_folder(folders, monkeypatch) -> None:
    """Where it runs: once the schema is ready, before the worker takes a task."""
    import inspect

    from app.server import main

    source = inspect.getsource(main.lifespan)

    assert source.index("ensure_schema()") < source.index("data_folder.follow(")
    assert source.index("data_folder.follow(") < source.index("worker.recover_stale_leases()")
    assert select is not None  # the module's own import, kept for the helpers above
