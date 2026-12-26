"""Does this open the vault? Asked without going near the running app.

Since **D112** the vault opens with the *recovery key* — the app's own for a new installation,
the vault key one chose before — or with the password of anyone who holds a copy of the
vault's key. This checks either.

Why this exists. The sign-in screen allows **five** wrong keys and then a hard stop until the
process is restarted (`MAX_FAILED_UNLOCKS`), and every wrong one is written to `login_events`
against the name that typed it. Trying to *remember* a key on that screen spends a budget
meant for stopping an attacker. This reads `data/app.db` read-only in a process of its own,
tries the candidate against the stored wrapped key, and prints yes or no. It unlocks nothing,
writes nothing, and cannot lock anybody out.

    .venv/Scripts/python.exe scripts/check_vault_key.py
    .venv/Scripts/python.exe scripts/check_vault_key.py --key "the candidate"

With no ``--key`` it asks, and the typing is hidden. Safe to run while the app is running.
"""

from __future__ import annotations

import argparse
import getpass
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.server.config import get_settings
from app.server.domain.errors import LockedError
from app.server.infra.secrets import SETTINGS_KEY, WrappedKey, unwrap_with_anything


def _wrapped(db_path: Path) -> WrappedKey:
    """The stored wrapped key, read through a read-only connection.

    `mode=ro` rather than the ORM on purpose: the app may be running and holding this file,
    and nothing here should be able to write to it even by accident. With the app closed,
    `immutable` too, as `export_books.py` opens it: `mode=ro` alone makes ``app.db-shm`` and an
    empty ``app.db-wal``, and leaves both in the data folder.
    """
    if not db_path.exists():
        raise SystemExit(f"No database at {db_path}.")
    app_is_open = db_path.with_name(f"{db_path.name}-wal").exists()
    connection = sqlite3.connect(
        f"{db_path.resolve().as_uri()}?mode=ro{'' if app_is_open else '&immutable=1'}", uri=True
    )
    try:
        row = connection.execute(
            "SELECT value FROM settings WHERE key = ?", (SETTINGS_KEY,)
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise SystemExit("This installation has no vault key yet — it has never been set up.")
    import json

    value = row[0]
    return WrappedKey.from_dict(json.loads(value) if isinstance(value, str) else value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", help="the candidate. Omit it and you will be asked, hidden.")
    args = parser.parse_args()

    settings = get_settings()
    wrapped = _wrapped(Path(settings.db_path))
    candidate = args.key if args.key is not None else getpass.getpass("Recovery key or password: ")

    # The same strip the server does before the KDF, and the same reason: a key pasted from a
    # note almost always carries a trailing space. A recovery key is also tried in the form it
    # was made in, whatever its case and dashes.
    stripped = candidate.strip()
    try:
        unwrap_with_anything(wrapped, candidate)
    except LockedError:
        print(f"\n  NO - that does not open the vault.  ({len(stripped)} characters)")
        print("\n  Nothing was written down and no attempt was spent. Things worth trying:")
        print("    - the recovery key, as it was shown when the app was set up")
        print("    - the password of anyone who signs in here, exactly as they type it")
        print("    - on an installation made before 2026-11-12: the vault key chosen then")
        return 1
    print(f"\n  YES - that unlocks the vault.  ({len(stripped)} characters)")
    print("\n  Nothing was unlocked here: this process opened the key and dropped it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
