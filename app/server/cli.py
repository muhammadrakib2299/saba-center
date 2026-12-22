"""Command line: the operations that are too important to only exist behind a browser.

Migration, import and integrity checks are the highest-risk things this app does, so
they are runnable and reviewable without a UI.

    python -m app.server.cli doctor
    python -m app.server.cli import "D:\\SB Pro\\TG AC - Session & Json"
    python -m app.server.cli accounts --availability unverified
    python -m app.server.cli serve
"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from sqlalchemy import func, select

from .config import get_settings
from .domain.errors import AppError
from .domain.states import Availability
from .infra.db import session_scope
from .infra.logging import configure_logging
from .infra.models import Account, ImportRun, QuarantineItem
from .infra.secrets import secret_box
from .infra.vault import Vault
from .schema import current_revision, ensure_schema, head_revision
from .services import app_settings, auth, inventory
from .services.importing import Importer, validate_source
from .services.inventory import AccountFilter


def _unlock_or_exit() -> None:
    """Secrets are encrypted at rest, so the CLI needs the vault opened too: by the recovery
    key, or by the password of anyone who signs in here (D112)."""
    with session_scope() as session:
        if auth.autounlock_from_settings(session):
            return
        if not auth.is_initialised(session):
            # D115: the first sign-in through Saba Center makes the vault, and shows its
            # recovery key once. There is nothing to choose here any more.
            print(
                "This PC has no vault yet. Start the app and sign in once with your Saba "
                "MoBeLa account: the first sign-in makes it.",
                file=sys.stderr,
            )
            raise SystemExit(2)
    if secret_box.unlocked:
        return
    import getpass

    secret = getpass.getpass("Recovery key, or your password: ")
    with session_scope() as session:
        auth.unlock_with_any(session, secret)


#: Libraries a *feature* needs, as opposed to the ones the tests need. The suite runs
#: against an in-memory Telegram, so a missing client here passes every test and then
#: fails on the operator's first real command. Checking it is the point of `doctor`.
RUNTIME_IMPORTS = (
    ("telethon", "dialling Telegram at all — verification and selling"),
    ("python_socks", "Telethon's proxy support — without it Telethon silently dials DIRECT"),
    ("socks", "SOCKS5 proxies, which every account in this stock uses"),
    ("phonenumbers", "resolving a country from a number"),
    ("cryptography", "decrypting stored secrets"),
    ("argon2", "unlocking the vault"),
)


def check_runtime_imports() -> list[str]:
    """What a *feature* needs and cannot find. Empty is the healthy answer."""
    import importlib

    problems: list[str] = []
    for module, why in RUNTIME_IMPORTS:
        try:
            importlib.import_module(module)
        except ImportError:
            problems.append(f"{module} is not installed — needed for {why}")

    return problems


def check_degraded() -> list[str]:
    """Things that import fine and then run badly.

    Telethon does not raise when it cannot find a crypto library — it prints to stderr and
    carries on in pure Python. Capturing that message is not reliable (it fires at first
    import, which has already happened by the time this runs), so the *conditions* are
    checked directly.
    """
    import importlib

    out: list[str] = []
    try:
        importlib.import_module("cryptg")
    except ImportError:
        out.append(
            "cryptg is not installed — Telethon is doing AES in pure Python for every "
            "account. It works; it is slow, and slower still through a SOCKS5 exit. "
            "Fix: pip install cryptg"
        )
    try:
        importlib.import_module("ssl")
    except ImportError:
        out.append(
            "Python has no ssl module — Telethon logs 'Failed to load SSL library' and "
            "falls back. Usually a broken or partial Python install."
        )
    return out


def cmd_doctor(_: argparse.Namespace) -> int:
    settings = get_settings()
    print(f"data dir        : {settings.data_dir}")
    print(f"database        : {settings.db_path}")
    print(f"schema revision : {current_revision()} (head: {head_revision()})")
    print(f"safe mode       : {app_settings.safe_mode()}")

    vault = Vault(settings)
    # Missing *and* degraded. `doctor` used to print Telethon's own "falling back to
    # (slower) Python encryption" warning and then report "no problems found" directly
    # underneath it — the exact blind spot §11 built this command to close.
    problems: list[str] = check_runtime_imports() + check_degraded()

    with session_scope() as session:
        accounts = session.scalars(select(Account).where(Account.deleted_at.is_(None))).all()
        open_quarantine = (
            session.scalar(
                select(func.count(QuarantineItem.id)).where(QuarantineItem.resolved_at.is_(None))
            )
            or 0
        )
        imports = session.scalar(select(func.count(ImportRun.id))) or 0

        for account in accounts:
            # A sold account has no session file *by design*: `log_out()` deletes it, and the
            # auth key inside it is the account — that deletion is the sale. Reporting it as a
            # problem told the operator their first completed sale had broken something, and
            # would go on saying so once per sold account forever.
            if account.availability is Availability.SOLD:
                continue
            if not vault.session_path(account.phone).is_file():
                problems.append(f"{account.phone}: session file missing from the vault")
            if not vault.sidecar_path(account.phone).is_file():
                problems.append(f"{account.phone}: sidecar missing from the vault")
            if not vault.credential_path(account.phone).is_file():
                problems.append(f"{account.phone}: canonical credential missing")
            if account.twofa_present and account.twofa_password_enc is None:
                problems.append(f"{account.phone}: 2FA is set but no password is stored (R2)")

        stray = (
            [
                d.name
                for d in settings.accounts_dir.iterdir()
                if d.is_dir() and not session.scalar(select(Account).where(Account.phone == d.name))
            ]
            if settings.accounts_dir.exists()
            else []
        )

    print(f"accounts        : {len(accounts)}")
    print(f"imports         : {imports}")
    print(f"open quarantine : {open_quarantine}")
    if stray:
        problems.extend(f"vault directory with no account row: {name}" for name in stray)

    if problems:
        print(f"\n{len(problems)} problem(s):")
        for line in problems:
            print(f"  - {line}")
        return 1
    print("\nno problems found")
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    _unlock_or_exit()
    source = validate_source(args.path)
    print(f"importing from {source} …")

    report = Importer().run(Path(source), note=args.note, verify_after=False, check_proxies=False)

    print(f"\n{report.found} item(s) found in {report.duration_ms} ms")
    print(f"  imported            {report.imported}")
    print(f"  duplicates skipped  {report.duplicates_skipped}")
    print(f"  quarantined         {report.quarantined}")
    if report.orphans_resolved:
        print(f"  orphans resolved    {report.orphans_resolved}")
    if report.by_country:
        spread = " · ".join(f"{iso.upper()} {n}" for iso, n in report.by_country.items())
        print(f"  by country          {spread}")
    for warning in report.warnings:
        print(f"  ! {warning}")
    if not report.reconciles:
        print("  ! counts do not reconcile — please report this")
        return 1
    return 0


def cmd_accounts(args: argparse.Namespace) -> int:
    flt = AccountFilter(
        availability=tuple(args.availability or ()),
        country=tuple(args.country or ()),
        q=args.q,
    )
    with session_scope() as session:
        rows, total = inventory.list_accounts(session, flt, page=1, page_size=args.limit)
        print(f"{total} account(s)\n")
        for account in rows:
            country = (account.country_iso or "??").upper()
            print(
                f"  {account.phone:<16} {country:<3} {account.availability!s:<12}"
                f" {account.liveness!s:<8} imported {account.imported_at:%Y-%m-%d}"
            )
    return 0


def cmd_stats(_: argparse.Namespace) -> int:
    with session_scope() as session:
        data = inventory.stats(session)
    print(f"total accounts   : {data['total']}")
    for state, count in sorted(data["by_availability"].items()):
        print(f"  {state:<14} {count}")
    print(f"2FA gap          : {data['twofa_gap']}")
    print(f"stale            : {data['stale']}")
    print(f"country ambiguous: {data['country_ambiguous']}")
    print(f"open quarantine  : {data['open_quarantine']}")
    top = " · ".join(f"{(k or '??').upper()} {v}" for k, v in list(data["by_country"].items())[:12])
    print(f"countries        : {top}")
    return 0


def cmd_proxy_refresh(args: argparse.Namespace) -> int:
    """Compare stored proxy associations with the source sidecars and repair them."""
    from .services import proxy_provider, proxy_refresh

    source = Path(args.source).resolve()
    if not source.is_dir():
        print(f"not a directory: {source}")
        return 2

    # A proxy account connected in the app is sealed, so the plan can only resolve with it
    # once the vault is open — and a plan resolved one way and applied another is no plan.
    with session_scope() as session:
        if proxy_provider.load(session):
            _unlock_or_exit()

    with session_scope() as session:
        items = proxy_refresh.plan(session, source)

    if args.phones:
        wanted = set(args.phones.split(","))
        items = [item for item in items if item.phone in wanted]
        if not items:
            print("none of those phones are in the source folder")
            return 2

    print(f"{len(items)} account(s) compared with {source}")
    print("")
    print(f"{'account':<16} {'action':<14} {'current':<12} {'source':<12} detail")
    for item in items:
        print(
            f"{item.phone_masked:<16} {item.action:<14} "
            f"{(item.current_fingerprint or '—')[:10]:<12} "
            f"{(item.source_fingerprint or '—')[:10]:<12} {item.detail}"
        )

    changing = [item for item in items if item.changes_something]
    print("")
    print(f"{len(changing)} account(s) would change · {len(items) - len(changing)} unchanged")
    if not args.apply:
        print("dry run — nothing was written. Pass --apply to execute.")
        return 0

    if not changing:
        print("nothing to do")
        return 0

    _unlock_or_exit()
    with session_scope() as session:
        changed = proxy_refresh.apply(session, source, items)
    print(f"done — {changed} account(s) re-associated to the proxy their sidecar names")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Prove accounts sign in. The first command that dials Telegram."""
    import asyncio

    from .services.verification import stale_candidates, verify_account

    _unlock_or_exit()
    if args.phone:
        phones = [args.phone]
    else:
        with session_scope() as session:
            phones = stale_candidates(session, limit=args.limit)

    if not phones:
        print("nothing is due for verification")
        return 0

    print(f"verifying {len(phones)} account(s) …")
    print("")
    counts: dict[str, int] = {}
    for phone in phones:
        try:
            report = asyncio.run(verify_account(phone, owner="cli"))
        except AppError as exc:
            print(f"  {phone:<16} error        {exc.message}")
            counts["error"] = counts.get("error", 0) + 1
            continue
        counts[report.outcome] = counts.get(report.outcome, 0) + 1
        detail = f"  {report.detail}" if report.detail else ""
        print(f"  {phone:<16} {report.outcome:<12} → {report.availability}{detail}")

    print("")
    print(" · ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return 0


def cmd_buyers(args: argparse.Namespace) -> int:
    from .services import buyers as buyers_service

    with session_scope() as session:
        if args.seed:
            created = buyers_service.seed_buyers(session)
            print(f"seeded: {', '.join(created) if created else 'nothing new'}")
            print("")
        for buyer in buyers_service.list_buyers(session):
            flags = " ".join(
                flag
                for flag in (
                    "active" if buyer.active else "inactive",
                    "live-runs" if buyer.live_runs_enabled else "",
                    "needs-signout" if buyer.requires_sign_out else "",
                    "manual-settlement" if not buyer.supports_automated_settlement else "",
                )
                if flag
            )
            print(f"  {buyer.key:<10} {buyer.bot_handle:<24} peer {buyer.peer_id}  {flags}")
    return 0


def cmd_reconcile(args: argparse.Namespace) -> int:
    """Ingest a buyer's own messages and make our books agree with them.

    The file is whatever the operator pasted out of the chat, one message per block,
    separated by blank lines. Nothing is sent to Telegram.
    """
    from .services import buyers as buyers_service
    from .services import reconciliation

    _unlock_or_exit()
    text = Path(args.file).read_text(encoding="utf-8")
    messages = [block.strip() for block in text.split("\n\n") if block.strip()]

    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, args.buyer)
        report = reconciliation.ingest(session, buyer, messages, actor="cli")

    print(f"{report.messages_read} message(s) read · {report.events_parsed} understood")
    print("")
    print(f"  new sales recorded    {report.sales_recorded}  (${report.revenue_cents / 100:.2f})")
    print(f"  already known         {report.sales_already_known}")
    if report.sales_verified:
        print(f"  confirmed (credited)  {len(report.sales_verified)}")
        for phone in report.sales_verified:
            print(f"      +{phone}")
    print(f"  accounts marked sold  {len(report.accounts_marked_sold)}")
    for phone in report.accounts_marked_sold:
        print(f"      +{phone}")
    if report.accounts_rejected:
        print(f"  rejected by the buyer {len(report.accounts_rejected)}")
        for phone in report.accounts_rejected:
            print(f"      +{phone}")
    if report.accounts_blocked:
        print(f"  blocked, session not signed out: {len(report.accounts_blocked)}")
    if report.unknown_to_us:
        print(f"  ! paid for numbers we never held: {', '.join(report.unknown_to_us)}")
    if report.balance:
        amount = (report.balance["balance_cents"] or 0) / 100
        print(f"  their books: ${amount:.2f} across {report.balance['sold_count']} account(s)")
    return 0


def cmd_sales(args: argparse.Namespace) -> int:
    from sqlalchemy import func

    from .domain.money import format_cents
    from .infra.models import Buyer, Sale
    from .services.ledger import net_sql

    with session_scope() as session:
        rows = session.execute(
            select(Buyer.key, func.count(Sale.id), func.coalesce(func.sum(net_sql()), 0))
            .join(Sale, Sale.buyer_id == Buyer.id)
            .group_by(Buyer.key)
            .order_by(func.sum(net_sql()).desc())
        ).all()
        total = session.scalar(select(func.coalesce(func.sum(net_sql()), 0))) or 0
        count = session.scalar(select(func.count(Sale.id))) or 0

    if not rows:
        print("no sales recorded yet")
        return 0

    for key, sales, amount in rows:
        print(f"  {key:<10} {sales:>4} sale(s)  {format_cents(int(amount))}")
    print("")
    print(f"  {'total':<10} {count:>4} sale(s)  {format_cents(int(total))}")

    if args.detail:
        print("")
        with session_scope() as session:
            recent = session.scalars(select(Sale).order_by(Sale.sold_at.desc()).limit(args.detail))
            for sale in recent:
                stamp = f"{sale.sold_at:%Y-%m-%d %H:%M}"
                price = format_cents(sale.price_cents)
                print(f"    {stamp}  +{sale.account_phone:<15} {price:>8}  {sale.source}")
    return 0


def _restore_target(args: argparse.Namespace) -> Path:
    return Path(args.to) if args.to else Path(args.restore).with_suffix("")


def _restore_key_file(args: argparse.Namespace) -> Path | None:
    """The key file a restore opens the backup with: the one named, or the one beside it.

    ``None`` means there is none to be had, and the open vault of this data folder is the
    only key left to try — which is how a set from before key files existed is restored on
    the machine that wrote it.
    """
    from .services.backup import key_file_beside

    if args.key_file:
        return Path(args.key_file)
    return key_file_beside(Path(args.restore))


#: Said wherever a restore has no key to open the backup with. One sentence, one flag: on the
#: day this is read, the database is gone and the person reading it has had a bad morning.
NO_KEY_TO_RESTORE_WITH = (
    "There is no key to open {name} with: this data folder has no vault key, and no key file "
    "is beside the backup. Pass --key-file with a key-YYYYMMDD-HHMMSS.json written by the "
    "installation that made it — any one of them opens any of its backups."
)


def _restore_refusal(args: argparse.Namespace) -> str | None:
    """Why this restore cannot start, decided before anything is opened or made (**W1**).

    Before ``ensure_schema``, which is the point: it creates ``app.db`` when there is none,
    and a restore that leaves a new, empty database in the folder it was asked to rebuild has
    made the morning worse. So has one that then asks for a *new* passphrase and mints a key
    that opens nothing, which is what this command did on an empty data folder.
    """
    source = Path(args.restore)
    if not source.is_file():
        return f"no such backup: {source}"
    if args.key_file and not Path(args.key_file).is_file():
        return f"no such key file: {args.key_file}"
    target = _restore_target(args)
    if target.exists() and not args.force:
        return f"{target} already exists; pass --force to overwrite"
    for leftover in ("-wal", "-shm", "-journal"):
        # What SQLite keeps beside a database that was open: `--to data\app.db` after the app
        # was started once. Laid under them, the restored file would have another database's
        # log replayed into it at the first open — which is how a restore corrupts a ledger.
        beside = target.with_name(target.name + leftover)
        if beside.exists():
            return (
                f"{beside} is beside the target. It belongs to the database that was there, "
                "and SQLite would apply it to the restored one. Stop the app, rename that "
                "data folder out of the way, and restore again."
            )
    if _restore_key_file(args) is None and not get_settings().db_path.exists():
        return NO_KEY_TO_RESTORE_WITH.format(name=source.name)
    return None


def _restores_without_the_database(args: argparse.Namespace) -> bool:
    """A restore that has a key file reads no database, so none is opened, made or migrated."""
    return args.command == "backup" and bool(args.restore) and _restore_key_file(args) is not None


def cmd_backup(args: argparse.Namespace) -> int:
    """Write an encrypted backup, or decrypt one back out.

    A backup that has never been restored is a hypothesis (OPERATIONS §5), so the restore
    path is a command rather than a paragraph. It opens the backup with the key file written
    beside it and the vault passphrase — no database is read — so it works on the day the
    database is what was lost, and on a machine that never held it.
    """
    from .services.backup import restore_file, run_backup

    if args.restore:
        source = Path(args.restore)
        target = _restore_target(args)
        key_file = _restore_key_file(args)
        if key_file is not None:
            import getpass

            passphrase = (get_settings().passphrase or "").strip()
            if not passphrase:
                passphrase = getpass.getpass("Recovery key, or an owner's password: ")
            restore_file(source, target, key_file=key_file, passphrase=passphrase)
            print(f"opened with {key_file.name}; no database was used")
        else:
            with session_scope() as session:
                keyed = auth.is_initialised(session)
            if not keyed:
                # Never `_unlock_or_exit` here: on a vault with no key it asks for a new
                # passphrase and makes one, and a new key opens no backup ever written.
                print(NO_KEY_TO_RESTORE_WITH.format(name=source.name), file=sys.stderr)
                return 2
            _unlock_or_exit()
            restore_file(source, target)
        print(f"restored {source.name} -> {target}")
        return 0

    _unlock_or_exit()
    report = run_backup()
    if report.get("skipped"):
        print(f"skipped: {report['reason']}")
        return 1
    print(f"database : {report['database']}  ({report['database_bytes']} bytes, encrypted)")
    print(f"vault    : {report['vault_archive']}  ({report['vault_bytes']} bytes, encrypted)")
    print(
        f"key file : {report['key_file']}  (opens both, with the recovery key or an owner's password)"
    )
    if report["pruned"]:
        print(f"pruned   : {report['pruned']} old file(s)")
    print("")
    print(report["note"])
    return 0


def _pid_alive(pid: int) -> bool:
    """Is a process with this pid running right now? Cross-platform, no psutil."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        # PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if handle:
            exit_code = ctypes.c_ulong()
            success = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            ctypes.windll.kernel32.CloseHandle(handle)
            # STILL_ACTIVE = 259
            return bool(success and exit_code.value == 259)
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


#: Where in ``serve.lock`` the lock is taken: past the pid written at its start. A lock on
#: Windows is mandatory, so one over the pid would keep a second start from reading whose
#: server is running. And a gigabyte in, past any read that asks for the file whole: Windows
#: checks the range a read asks for against the locks before it trims it to the file's end,
#: and a copy of the data folder, or ``Get-Content``, asks for a megabyte or more from the
#: start. At 1024 such a read could be refused while the server ran (install review, second
#: pass). SQLite keeps its own Windows lock bytes at the same offset, for the same reason.
_LOCK_BYTE = 1 << 30


def _take_the_lock(fd: int) -> bool:
    """The operating system's own lock on ``serve.lock``, unless another process holds it.

    Held while ``fd`` is open, and dropped by the system when the process ends, however it
    ends: an exit, a crash, or ``TerminateProcess``, which is how the installed app ended its
    server when it closed (**D238**).
    """
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, _LOCK_BYTE, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        # Another process holds it: `flock` answers EWOULDBLOCK, and Windows EACCES.
        return False
    return True


def _give_up_the_lock(fd: int) -> None:
    """Closing the file gives the lock up too, but Windows documents that it does so when its
    resources allow, and asks for an unlock first. So it is given up first, and a start right
    after this server stops is not refused."""
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, _LOCK_BYTE, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


def _whose(fd: int) -> int:
    """The pid the running server wrote, or 0 when there is none to read (yet)."""
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        return int(os.read(fd, 32).decode("ascii", "replace").strip() or "0")
    except (ValueError, OSError):
        return 0


@contextlib.contextmanager
def _single_instance(settings, allow_open_existing: bool = False):
    """Refuse to start a second server, opening existing instance if requested.

    Two uvicorns on one SQLite database — and, on Windows, two sockets sharing the port under
    ``SO_REUSEADDR`` — leave the app *listening but not responding*: every request hangs and
    the operator watches the unlock screen do nothing. "One process, one port, one log" is the
    design (**ARCHITECTURE §1**); this turns a baffling hang into a plain message.

    The lock is the operating system's (**D238**): ``serve.lock`` stays open under its file
    lock while this server runs, and the system drops the lock when the process ends, however
    it ends. A pid in the file decided it until then, and a pid outlives its process: the
    installed app ended its server outright, which left the file behind at every Exit, and once
    Windows had given that pid to any program at all, every start was refused. The pid is still
    written, for the message, and nothing else reads it.
    """
    settings.ensure_dirs()
    lock = settings.data_dir / "serve.lock"
    mine = os.getpid()

    # Never made exclusively and never removed: a file that is always there cannot be removed
    # between another start opening it and locking it, which would leave two starts each
    # holding the lock of a file of its own.
    fd = os.open(str(lock), os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0))
    held = False
    try:
        held = _take_the_lock(fd)
        if not held:
            other = _whose(fd)
            running = f"already running (pid {other})" if other else "already running"
            if allow_open_existing:
                target = browser_target(settings.host)
                url = f"http://{target}:{settings.port}"
                print(f"\nSaba Center is {running} at {url}.")
                print("Opening existing project window...\n")
                opened = False
                if settings.open_desktop_app:
                    opened = _open_desktop_app(url)
                if settings.open_browser or not opened:
                    import webbrowser

                    webbrowser.open(url)
                yield False
                return

            if settings.installed_app:
                # The installed window cannot be opened twice (Electron's single-instance lock,
                # `desktop/main.cjs`), and start.bat keeps its data in a folder of its own. What
                # holds this lock is the app's own server, left running without its window when
                # Saba Center was ended in Task Manager or stopped by a crash. There is no other
                # window to close, and Try again meets the same lock (install review, second
                # pass). So it is refused in the one line the window shows as the reason
                # (`desktop/startup.cjs`), saying what ends that server.
                raise AppError(
                    f"Saba Center's local service is {running} on this PC, without its window. "
                    "End tgsell-backend.exe in Task Manager, on its Details tab, or restart "
                    "Windows; then open Saba Center again.",
                    code="serve.already_running",
                )
            print(
                f"\nAnother Saba Center instance is {running}.\n"
                "Only one may run at a time — running two makes the app hang and the unlock\n"
                "screen do nothing. Close the other window (or stop that process), then start\n"
                "this one again.\n"
            )
            raise SystemExit(1)

        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, str(mine).encode())
        yield True
    finally:
        if held:
            with contextlib.suppress(OSError):
                _give_up_the_lock(fd)
        os.close(fd)


def cmd_users(args: argparse.Namespace) -> int:
    """People, from the machine itself: who is here, and what they may do on this PC.

    Since **D115** nobody is made and no password is set here: people sign in with their Saba
    MoBeLa account, and a forgotten password is reset on the website. What stays is this PC's
    own say — switching a person off or on here, and making somebody an owner when the last
    one has gone.
    """
    from .domain.states import UserRole
    from .services import auth
    from .services import users as users_service

    with session_scope() as session:
        if args.action == "list":
            rows, total = users_service.list_users(session, page=1, page_size=200)
            print(f"{total} user(s)\n")
            for user in rows:
                state = "active" if user.active else "inactive"
                last = f"{user.last_login_at:%Y-%m-%d %H:%M}" if user.last_login_at else "never"
                print(
                    f"  #{user.id:<4} {user.username:<20} {user.role!s:<7} {state:<9}"
                    f" {user.email:<32} last sign-in {last}"
                )
            return 0

        user = users_service.find_by_identifier(session, args.username)
        if user is None:
            print(f"error: no user called {args.username!r}", file=sys.stderr)
            return 2

        if args.action == "activate":
            users_service.set_active(session, user, True, actor="cli")
            user.locked_until = None
            print(f"{user.username} is active")
            return 0
        if args.action == "deactivate":
            users_service.set_active(session, user, False, actor="cli")
            auth.end_everywhere(session, user.id, reason="revoked")
            print(f"{user.username} is deactivated")
            return 0
        if args.action == "make-owner":
            users_service.set_role(session, user, UserRole.OWNER, actor="cli")
            print(f"{user.username} is an owner")
            return 0
    return 2


def browser_target(host: str) -> str:
    """The address a browser can actually visit for a server listening on ``host``.

    ``0.0.0.0`` is a bind address meaning *every interface*; it is not somewhere a browser can
    go, and Chrome resolves it to something unhelpful rather than refusing outright.
    """
    return "127.0.0.1" if host in {"", "0.0.0.0", "::"} else host


def _find_chromium_candidates() -> list[str]:
    """Find all potential Chromium-based binaries in order of preference."""
    candidates: list[str] = []

    # (0) Explicit environment override: TGSELL_CHROMIUM_PATH
    custom_path = os.environ.get("TGSELL_CHROMIUM_PATH")
    if custom_path and Path(custom_path).is_file():
        candidates.append(str(custom_path))

    # (1) Repo-local portable Chromium distributions (requires chrome.dll). `chrome.exe` is the
    # name in Google's own Chromium builds — what `tools_setup` puts in tools\browser\ on a new PC.
    repo_root = Path(__file__).resolve().parents[2]
    for rel in (
        "browser/chromium.exe",
        "browser/chrome.exe",
        "tools/browser/chromium.exe",
        "tools/browser/chrome.exe",
    ):
        local_p = repo_root / rel
        if local_p.is_file() and (local_p.parent / "chrome.dll").is_file():
            candidates.append(str(local_p))

    # (2) Common portable / disk root locations (requires complete distribution with chrome.dll)
    portable_candidates = [
        Path(r"D:\chromium.exe"),
        Path(r"D:\chromium\chrome.exe"),
        Path(r"C:\chromium.exe"),
        Path(r"C:\chromium\chrome.exe"),
    ]
    for p in portable_candidates:
        if p.is_file() and (p.parent / "chrome.dll").is_file():
            candidates.append(str(p))

    # (3) Windows registry: authoritative installed applications
    if sys.platform == "win32":
        try:
            import winreg

            subkeys = [
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe",
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\brave.exe",
            ]
            for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                for subkey in subkeys:
                    try:
                        with winreg.OpenKey(root, subkey) as key:
                            val, _ = winreg.QueryValueEx(key, "")
                            if val and Path(val).is_file():
                                candidates.append(str(val))
                    except OSError:
                        pass
        except ImportError:
            pass

        # (3) Standard Windows install locations
        win_candidates = [
            # Google Chrome
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "Google"
            / "Chrome"
            / "Application"
            / "chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
            / "Google"
            / "Chrome"
            / "Application"
            / "chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "Google"
            / "Chrome"
            / "Application"
            / "chrome.exe",
            # Microsoft Edge
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
            / "Microsoft"
            / "Edge"
            / "Application"
            / "msedge.exe",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "Microsoft"
            / "Edge"
            / "Application"
            / "msedge.exe",
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "Microsoft"
            / "Edge"
            / "Application"
            / "msedge.exe",
            # Brave
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "BraveSoftware"
            / "Brave-Browser"
            / "Application"
            / "brave.exe",
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "BraveSoftware"
            / "Brave-Browser"
            / "Application"
            / "brave.exe",
        ]
        for candidate in win_candidates:
            if candidate.is_file():
                candidates.append(str(candidate))

    elif sys.platform == "darwin":
        mac_candidates = [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"),
            Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
        ]
        for candidate in mac_candidates:
            if candidate.is_file():
                candidates.append(str(candidate))

    # (4) PATH search (Linux or custom Windows/macOS)
    for exe in (
        "chrome",
        "google-chrome",
        "google-chrome-stable",
        "msedge",
        "brave",
        "chromium",
        "chromium-browser",
    ):
        found = shutil.which(exe)
        if found:
            candidates.append(found)

    # Deduplicate while preserving priority order
    seen: set[str] = set()
    unique_candidates: list[str] = []
    for c in candidates:
        norm = os.path.normcase(os.path.abspath(c)) if os.path.isabs(c) else c
        if norm not in seen:
            seen.add(norm)
            unique_candidates.append(c)

    return unique_candidates


def chromium_env(binary: str) -> dict[str, str] | None:
    """The environment for the app window's browser.

    Google's own Chromium builds — what ``tools_setup`` puts in ``tools\\browser\\`` on a new PC —
    carry no Google API keys, and say so in a bar across the top of every window. Chromium reads
    its keys from the environment first, and a key set to ``no`` is a key it will not ask about:
    the bar goes, and nothing this app uses needs one. Only for the project's own Chromium — an
    installed Chrome or Edge keeps its own keys (``None``: the environment as it is).
    """
    repo_root = Path(__file__).resolve().parents[2]
    folder = Path(binary).resolve().parent
    own = {(repo_root / "browser").resolve(), (repo_root / "tools" / "browser").resolve()}
    if folder not in own:
        return None
    return {
        **os.environ,
        "GOOGLE_API_KEY": "no",
        "GOOGLE_DEFAULT_CLIENT_ID": "no",
        "GOOGLE_DEFAULT_CLIENT_SECRET": "no",
    }


def _find_chromium() -> str | None:
    """Find an installed Chromium-based browser to run the app in desktop application mode."""
    candidates = _find_chromium_candidates()
    return candidates[0] if candidates else None


def _open_desktop_app(url: str) -> bool:
    """Launch the app inside a dedicated Chromium desktop app window (--app=URL).

    Tries all detected candidates in order. If a candidate fails to launch (e.g. missing
    companion DLLs / WinError 14001), gracefully attempts the next available browser.
    """
    for binary in _find_chromium_candidates():
        try:
            creationflags = 0
            if sys.platform == "win32":
                creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
                    subprocess, "CREATE_NEW_PROCESS_GROUP", 0
                )
            user_data = (
                Path(os.environ["LOCALAPPDATA"]) / "tgsell_desktop_profile"
                if "LOCALAPPDATA" in os.environ
                else Path.home() / ".tgsell_desktop_profile"
            )
            subprocess.Popen(
                [
                    binary,
                    f"--app={url}",
                    f"--user-data-dir={user_data}",
                    "--log-level=3",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
                env=chromium_env(binary),
            )

            # Strip native OS title bar and browser window controls so they don't show
            def _strip_frame_bg() -> None:
                for _ in range(10):
                    time.sleep(0.5)
                    from .services import window

                    res = window.strip_window_frame()
                    if res.get("ok"):
                        break

            threading.Thread(target=_strip_frame_bg, name="tgsell-strip-frame", daemon=True).start()
            return True
        except Exception:
            continue
    return False


def _open_when_listening(
    host: str,
    port: int,
    timeout: float = 60.0,
    open_browser: bool = False,
    open_desktop_app: bool = True,
) -> None:
    """Open the UI once the port actually answers.

    The app's own window — Chromium in application mode — and, only when asked
    (``open_browser``) or when no Chromium window could open, a tab in the operator's browser.
    """
    target = browser_target(host)
    url = f"http://{target}:{port}"

    def wait_then_open() -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                # A completed TCP connect is uvicorn listening. Nothing is sent: an HTTP probe
                # would need a route to agree on, and the socket is the thing being waited for.
                with socket.create_connection((target, port), timeout=1.0):
                    pass
            except OSError:
                time.sleep(0.25)
                continue

            opened_app = False
            if open_desktop_app:
                opened_app = _open_desktop_app(url)

            if open_browser:
                webbrowser.open(url)
            elif not opened_app:
                # Fallback to standard browser if desktop app mode was desired but failed
                webbrowser.open(url)
            return
        # A start this slow has something else wrong with it, and a browser that never opened
        # is otherwise indistinguishable from one the operator closed. Say which happened.
        print(f"\nThe server has not answered in {timeout:.0f}s. Open {url} by hand.\n")

    threading.Thread(target=wait_then_open, name="tgsell-open-browser", daemon=True).start()


def cmd_serve(args: argparse.Namespace) -> int:
    # Not ``uvicorn.run``: with a browser tab open it could not be stopped, and a second Ctrl+C
    # skipped the app's own shutdown (bugs.md §1, §2). ``serving`` owns the server that fixes both.
    from . import console, serving
    from .services import local_mode

    settings = get_settings()
    host = settings.host
    if args.host is not None and args.host != host:
        print(
            f"serve --host {args.host}: the address comes from TGSELL_HOST (now {host}), "
            "not from this flag. Set TGSELL_HOST and start again.",
            file=sys.stderr,
        )
        return 2
    with _single_instance(settings, allow_open_existing=args.open) as active:
        if not active:
            return 0
        print(f"http://{host}:{settings.port}")
        # Where people sign in for this run (D261), before the app answers anybody.
        for line in local_mode.begin(args.local):
            print(line, flush=True)
        # `--open` is the launcher's wish; TGSELL_OPEN_BROWSER / TGSELL_OPEN_DESKTOP_APP is the operator's answer to it.
        if args.open and (settings.open_browser or settings.open_desktop_app):
            _open_when_listening(
                host,
                settings.port,
                open_browser=settings.open_browser,
                open_desktop_app=settings.open_desktop_app,
            )
        # start.bat's window: a click in it would hold the server at its next line of log.
        with console.clicks_ignored() if args.open else contextlib.nullcontext():
            serving.run("app.server.main:app", host=host, port=settings.port, reload=args.reload)
    return 0


def _speak_utf8() -> None:
    """Make the console able to hear what this CLI says.

    A Windows console defaults to cp1252, and this file prints em-dashes, ellipses, middots
    and an arrow across a dozen lines. cp1252 happens to carry the first three; it has no code
    point for ``→``, so printing one raises ``UnicodeEncodeError`` — not a mangled character,
    a **traceback**, mid-command. On a narrower codepage the rest go the same way.

    That is not theoretical: `verify` died exactly here on the first real run against this
    stock. It had already dialled Telegram, decided the account was dead and committed that
    to the database; then it tried to print the verdict, crashed on ``→``, and the two
    accounts behind it in the queue were never verified at all. A cosmetic character stopped
    an operation the operator had every reason to think ran.

    Reconfiguring is better than removing the typography: the output stays readable where the
    console can render it, and ``errors="replace"`` keeps a stubborn terminal to a `?` rather
    than a stack trace. Called once, at the entry point, so it also covers `serve`.
    """
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):  # a redirected or exotic stream may not support it
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tgsell", description="Saba Center")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="check the vault, the schema and the data").set_defaults(
        func=cmd_doctor
    )

    p_import = sub.add_parser("import", help="import a folder of .session + .json pairs")
    p_import.add_argument("path")
    p_import.add_argument("--note", default=None)
    p_import.set_defaults(func=cmd_import)

    p_accounts = sub.add_parser("accounts", help="list inventory")
    p_accounts.add_argument("--availability", action="append")
    p_accounts.add_argument("--country", action="append")
    p_accounts.add_argument("--q", default=None)
    p_accounts.add_argument("--limit", type=int, default=50)
    p_accounts.set_defaults(func=cmd_accounts)

    sub.add_parser("stats", help="inventory summary").set_defaults(func=cmd_stats)

    p_refresh = sub.add_parser(
        "proxy-refresh",
        help="compare stored proxy associations with the source sidecars and repair them",
    )
    p_refresh.add_argument("source", help="folder holding the current .session + .json pairs")
    p_refresh.add_argument(
        "--apply", action="store_true", help="write the repairs (default: dry run)"
    )
    p_refresh.add_argument("--phones", default=None, help="comma-separated phones to limit the run")
    p_refresh.set_defaults(func=cmd_proxy_refresh)

    p_verify = sub.add_parser("verify", help="prove accounts sign in (dials Telegram)")
    p_verify.add_argument("phone", nargs="?", default=None)
    p_verify.add_argument("--limit", type=int, default=50, help="how many stale accounts")
    p_verify.set_defaults(func=cmd_verify)

    p_buyers = sub.add_parser("buyers", help="list buyer profiles")
    p_buyers.add_argument("--seed", action="store_true", help="insert the observed buyers")
    p_buyers.set_defaults(func=cmd_buyers)

    p_reconcile = sub.add_parser("reconcile", help="ingest a buyer's own messages")
    p_reconcile.add_argument("--buyer", required=True)
    p_reconcile.add_argument("--file", required=True, help="messages, blank-line separated")
    p_reconcile.set_defaults(func=cmd_reconcile)

    p_sales = sub.add_parser("sales", help="what has been sold")
    p_sales.add_argument("--detail", type=int, default=0, help="show the last N sales")
    p_sales.set_defaults(func=cmd_sales)

    p_backup = sub.add_parser("backup", help="write an encrypted backup, or restore one")
    p_backup.add_argument("--restore", default=None, metavar="FILE", help="decrypt a backup")
    p_backup.add_argument(
        "--key-file",
        dest="key_file",
        default=None,
        metavar="KEY",
        help="the key-<stamp>.json that opens it (default: the one beside the backup)",
    )
    p_backup.add_argument("--to", default=None, help="where to write the restored file")
    p_backup.add_argument("--force", action="store_true", help="overwrite the restore target")
    p_backup.set_defaults(func=cmd_backup)

    p_users = sub.add_parser(
        "users",
        help="people: list, switch on or off here, make an owner (accounts are Saba MoBeLa's)",
    )
    p_users.add_argument("action", choices=["list", "activate", "deactivate", "make-owner"])
    p_users.add_argument("username", nargs="?", default=None, help="username or email")
    p_users.set_defaults(func=cmd_users)

    p_serve = sub.add_parser("serve", help="run the app")
    # The bind comes from TGSELL_HOST alone (bugs.md §9). The flag stays so a script that passes
    # it gets a sentence saying so, rather than a bind it did not ask for and no word about it.
    p_serve.add_argument("--host", default=None, help="not used: set TGSELL_HOST instead")
    p_serve.add_argument("--reload", action="store_true")
    # Off by default: `serve` on its own stays a server and does nothing to the desktop, which
    # is what the suite, a remote shell and `--reload` all want. The launchers pass it, because
    # wanting a browser is the launcher's intent -- only the timing had to move in here.
    p_serve.add_argument(
        "--open", action="store_true", help="open the UI in a browser once the port answers"
    )
    # Off by default too, and start.bat's to ask for (D261): signing in on this PC while the
    # sign-in server is closed.
    p_serve.add_argument(
        "--local",
        choices=["never", "when-closed", "always"],
        default="never",
        help="check sign-ins on this PC: never, when the sign-in server is closed, or always",
    )
    p_serve.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)

    _speak_utf8()
    configure_logging()
    if args.command == "backup" and args.restore:
        refusal = _restore_refusal(args)
        if refusal is not None:
            print(refusal, file=sys.stderr)
            return 2
    try:
        if not _restores_without_the_database(args):
            get_settings().ensure_dirs()
            # Its refusals are a person's to act on: newer data than this build has, a copy
            # before an update that could not be made (D241). Said in the one line every
            # refusal here is, which the installed app's window shows (`desktop/startup.cjs`).
            ensure_schema()
        return int(args.func(args))
    except AppError as exc:
        print(f"error [{exc.code}]: {exc.message}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # pragma: no cover
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
