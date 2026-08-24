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
import sys
from pathlib import Path

from sqlalchemy import func, select

from .config import get_settings
from .domain.errors import AppError
from .infra.db import session_scope
from .infra.logging import configure_logging
from .infra.models import Account, ImportRun, QuarantineItem
from .infra.secrets import secret_box
from .infra.vault import Vault
from .schema import current_revision, ensure_schema, head_revision
from .services import auth, inventory
from .services.importing import Importer, validate_source
from .services.inventory import AccountFilter


def _unlock_or_exit() -> None:
    """Secrets are encrypted at rest, so the CLI needs the passphrase too."""
    with session_scope() as session:
        if auth.autounlock_from_settings(session):
            return
        if not auth.is_initialised(session):
            print("This vault has no passphrase yet.")
            passphrase = input("Choose one (min 8 chars): ").strip()
            auth.setup(session, passphrase)
            print("Vault initialised.")
            return
    if secret_box.unlocked:
        return
    import getpass

    passphrase = getpass.getpass("Vault passphrase: ")
    with session_scope() as session:
        auth.unlock(session, passphrase)


def cmd_doctor(_: argparse.Namespace) -> int:
    settings = get_settings()
    print(f"data dir        : {settings.data_dir}")
    print(f"database        : {settings.db_path}")
    print(f"schema revision : {current_revision()} (head: {head_revision()})")
    print(f"safe mode       : {settings.safe_mode}")

    vault = Vault(settings)
    problems: list[str] = []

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

    report = Importer().run(Path(source), note=args.note)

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


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    settings = get_settings()
    host = settings.host if not settings.allow_remote else args.host
    print(f"http://{host}:{settings.port}")
    uvicorn.run("app.server.main:app", host=host, port=settings.port, reload=args.reload)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tgsell", description="TG Sell Automations")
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

    p_serve = sub.add_parser("serve", help="run the app")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--reload", action="store_true")
    p_serve.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)

    configure_logging()
    get_settings().ensure_dirs()
    ensure_schema()

    try:
        return int(args.func(args))
    except AppError as exc:
        print(f"error [{exc.code}]: {exc.message}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # pragma: no cover
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
