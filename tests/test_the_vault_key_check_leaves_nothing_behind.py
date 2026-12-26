"""``scripts/check_vault_key.py`` leaves the data folder as it found it, app open or closed.

Opened with ``mode=ro`` alone, SQLite makes ``app.db-shm`` and an empty ``app.db-wal`` beside a
database in WAL mode that nobody has open, and leaves both (``bugs.md``, 2026-12-25).
"""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

from app.server.infra.secrets import SETTINGS_KEY, create_wrapped_key

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_vault_key.py"


def _script():
    spec = importlib.util.spec_from_file_location("check_vault_key", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _a_database(folder: Path) -> tuple[Path, sqlite3.Connection]:
    path = folder / "app.db"
    open_ = sqlite3.connect(path)
    open_.execute("PRAGMA journal_mode=WAL")
    open_.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    wrapped, _ = create_wrapped_key("a-recovery-key")
    open_.execute(
        "INSERT INTO settings VALUES (?, ?)", (SETTINGS_KEY, json.dumps(wrapped.to_dict()))
    )
    open_.commit()
    return path, open_


def test_with_the_app_closed_no_file_is_made(tmp_path) -> None:
    path, open_ = _a_database(tmp_path)
    open_.close()
    assert [p.name for p in tmp_path.iterdir()] == ["app.db"]

    assert _script()._wrapped(path).recovery

    assert [p.name for p in tmp_path.iterdir()] == ["app.db"]


def test_with_the_app_open_its_newest_rows_are_read(tmp_path) -> None:
    path, open_ = _a_database(tmp_path)  # what it wrote is in `app.db-wal` still
    try:
        assert _script()._wrapped(path).recovery
    finally:
        open_.close()
