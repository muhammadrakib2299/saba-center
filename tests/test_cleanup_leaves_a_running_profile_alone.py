# ruff: noqa: F811 — see the import of `test_env` below
"""The 7-day cleanup of a sold account's TG Lab profile: not while its Telegram runs, and only
what actually went is counted.

It summed the profile's bytes, then ``rmtree(ignore_errors=True)`` — which leaves whatever is
locked behind — and added the sum to what was reclaimed whether or not anything went. And it
never asked whether that profile's Telegram was running: the folder is that Telegram's live data.
Now a profile with a Telegram on it is skipped (the next sweep gets it), and the bytes counted
are the bytes that disappeared.
"""

from __future__ import annotations

import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

from test_archive_cleanup import _seed_account_folder, test_env  # noqa: F401

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import utcnow
from app.server.infra.models import Account, Buyer, Sale
from app.server.services import softwares
from app.server.services.cleanup import run_cleanup_job

PHONE = "3000000009"


def _sold_ten_days_ago(session, folder: Path) -> int:
    buyer = Buyer(key="b", display_name="B", bot_handle="b_bot")
    session.add(buyer)
    session.flush()
    then = utcnow() - timedelta(days=10)
    session.add_all(
        [
            Account(
                phone=PHONE,
                availability=Availability.SOLD,
                liveness=Liveness.DEAD,
                vault_path=str(folder),
            ),
            Sale(
                buyer_id=buyer.id,
                account_phone=PHONE,
                price_cents=1,
                sold_at=then,
                verified_at=then,
            ),
        ]
    )
    session.commit()
    return len(b"test-encrypted-credential-blob")


def _profile(monkeypatch, tmp_path) -> Path:
    """This account's Portable profile, with a few files in it, where ``softwares`` looks."""
    profile = tmp_path / "telegram_portable" / PHONE
    (profile / "tdata").mkdir(parents=True)
    (profile / "tdata" / "key_datas").write_bytes(b"k" * 100)
    (profile / "tdata" / "settingss").write_bytes(b"s" * 50)
    (profile / "log.txt").write_bytes(b"l" * 10)
    monkeypatch.setattr(softwares, "portable_profile", lambda phone: profile)
    return profile


def _run(test_env) -> tuple[int, int, int]:
    """``(accounts cleaned, bytes reclaimed, the vault folder's own removable bytes)``."""
    folder = test_env["vault"].account_dir(PHONE)
    with test_env["session_factory"]() as session:
        vault_bytes = _sold_ten_days_ago(session, folder)
        sidecar = (folder / "sidecar.json").stat().st_size
        job = run_cleanup_job(
            session,
            dry_run=False,
            cooldown_days=7,
            settings=test_env["settings"],
            target_phones=[PHONE],
        )
        session.commit()
        return job.accounts_cleaned, job.reclaimed_bytes, vault_bytes + sidecar


def test_a_profile_whose_telegram_is_running_is_left_for_the_next_sweep(
    test_env, monkeypatch, tmp_path
):
    _seed_account_folder(test_env["vault"], PHONE)
    profile = _profile(monkeypatch, tmp_path)
    command = subprocess.list2cmdline(
        [r"D:\tools\softwares\Telegram-portable\Telegram.exe", "-many", "-workdir", str(profile)]
    )
    monkeypatch.setattr(softwares, "_telegram_processes", lambda: [(4242, command)])

    cleaned, reclaimed, vault_bytes = _run(test_env)

    assert cleaned == 1, "the vault folder is cleaned as before"
    assert (profile / "tdata" / "key_datas").is_file(), "its live data is untouched"
    assert reclaimed == vault_bytes, "and nothing of it is counted"


def test_only_the_bytes_that_went_are_counted(test_env, monkeypatch, tmp_path):
    _seed_account_folder(test_env["vault"], PHONE)
    profile = _profile(monkeypatch, tmp_path)
    monkeypatch.setattr(softwares, "_telegram_processes", lambda: [])

    real_rmtree = shutil.rmtree

    def rmtree_but_one(path, *args, **kwargs):  # a locked file stays, as rmtree would leave it
        if Path(path) != profile:
            return real_rmtree(path, *args, **kwargs)
        for file in sorted(profile.rglob("*")):
            if file.is_file() and file.name != "key_datas":
                file.unlink()

    monkeypatch.setattr(shutil, "rmtree", rmtree_but_one)

    _cleaned, reclaimed, vault_bytes = _run(test_env)

    assert (profile / "tdata" / "key_datas").is_file()
    assert reclaimed == vault_bytes + 50 + 10, "the 100 bytes still there are not"


def test_a_profile_nothing_holds_goes_whole(test_env, monkeypatch, tmp_path):
    _seed_account_folder(test_env["vault"], PHONE)
    profile = _profile(monkeypatch, tmp_path)
    monkeypatch.setattr(softwares, "_telegram_processes", lambda: [])

    _cleaned, reclaimed, vault_bytes = _run(test_env)

    assert not profile.exists()
    assert reclaimed == vault_bytes + 160
