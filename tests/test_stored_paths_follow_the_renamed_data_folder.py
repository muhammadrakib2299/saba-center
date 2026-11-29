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
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server import worker
from app.server.domain.states import QuarantineReason, TaskState
from app.server.infra.db import session_scope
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
from app.server.services import data_folder

PHONE = "15550001111"


@pytest.fixture
def folders(tmp_path) -> tuple[Path, Path]:
    """``(before, now)``: the data folder under its old name and under its new one."""
    ensure_schema()
    return (
        tmp_path / "Local" / "TG Sell Automations" / "data",
        tmp_path / "Local" / "Saba Center" / "data",
    )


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
        followed = data_folder.follow(session, data_dir=now)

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
        data_folder.follow(session, data_dir=now)
    first = _now(ids)

    with session_scope() as session:
        assert data_folder.follow(session, data_dir=now) == {}

    assert _now(ids) == first


def test_a_task_that_has_ended_keeps_the_path_it_ran_with(folders) -> None:
    """What ran is history: the path a finished import read is the one it read."""
    before, now = folders
    ids = _written_under(before)
    with session_scope() as session:
        session.get(Task, ids["waiting"]).state = TaskState.DONE

    with session_scope() as session:
        followed = data_folder.follow(session, data_dir=now)

    assert "tasks" not in followed
    assert _now(ids)["waiting"] == str(before / "inbox" / "delivery-9")


def test_a_path_that_only_reads_alike_is_left_alone(folders) -> None:
    before, now = folders
    beside = before.with_name("data-old") / "quarantine" / "x.session"
    with session_scope() as session:
        run = ImportRun(source_path=str(beside.parent), source_kind="folder")
        session.add(run)
        session.flush()
        run_id = run.id

    with session_scope() as session:
        assert data_folder.follow(session, data_dir=now) == {}

    with session_scope() as session:
        assert session.get(ImportRun, run_id).source_path == str(beside.parent)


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
        assert data_folder.follow(session, data_dir=where) == {}

    assert _now(ids) == untouched


def test_a_copy_still_on_the_old_name_is_left_alone(folders) -> None:
    """Its move was refused at this start (``desktop/datafolder.cjs``): the paths are right as
    they are, and are followed at the start that moves the folder."""
    before, _now_folder = folders
    ids = _written_under(before)
    untouched = _now(ids)

    with session_scope() as session:
        assert data_folder.follow(session, data_dir=before) == {}

    assert _now(ids) == untouched


def test_the_start_follows_the_folder(folders, monkeypatch) -> None:
    """Where it runs: once the schema is ready, before the worker takes a task."""
    import inspect

    from app.server import main

    source = inspect.getsource(main.lifespan)

    assert source.index("ensure_schema()") < source.index("data_folder.follow(")
    assert source.index("data_folder.follow(") < source.index("worker.recover_stale_leases()")
    assert select is not None  # the module's own import, kept for the helpers above
