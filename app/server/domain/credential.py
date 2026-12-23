"""Reading the credential out of a Telethon ``.session`` file.

A ``.session`` is a SQLite database with Telethon's schema (version 8 on this stock).
The entire credential is one row: ``dc_id``, the server address and port, and a
**256-byte auth key**. Verified against the live files — docs/ANALYSIS.md V2.

Extracting it into a library-neutral form is what makes the MTProto client replaceable:
Telethon is in maintenance mode and moved hosts once already, so the canonical
``{dc_id, auth_key, api_id, api_hash}`` is stored beside the session file, encrypted.

This module only *reads*. Nothing here can revoke or invalidate a credential.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .telegram_hello import DataCentre

EXPECTED_AUTH_KEY_BYTES = 256


class SessionError(ValueError):
    """The session file cannot be read as a Telethon session."""


@dataclass(frozen=True, slots=True)
class Credential:
    dc_id: int
    server_address: str
    port: int
    auth_key: bytes
    schema_version: int | None = None

    def to_canonical(self, *, api_id: int | None, api_hash: str | None) -> dict:
        """The portable form. Any MTProto library can be handed this."""
        return {
            "dc_id": self.dc_id,
            "server_address": self.server_address,
            "port": self.port,
            "auth_key_hex": self.auth_key.hex(),
            "api_id": api_id,
            "api_hash": api_hash,
            "source_schema_version": self.schema_version,
        }


def read_credential(session_path: Path) -> Credential:
    """Open a session file read-only and pull out the auth key.

    Uses SQLite's immutable URI mode: the file is never written, never journalled, and
    never locked — so this can run while nothing else is touching it and leaves no trace.
    """
    if not session_path.is_file():
        raise SessionError(f"no such session file: {session_path}")

    uri = f"file:{session_path.as_posix()}?mode=ro&immutable=1"
    try:
        con = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise SessionError(f"cannot open session database: {exc}") from exc

    try:
        con.row_factory = sqlite3.Row
        try:
            row = con.execute(
                "SELECT dc_id, server_address, port, auth_key FROM sessions LIMIT 1"
            ).fetchone()
        except sqlite3.Error as exc:
            raise SessionError(f"not a Telethon session database: {exc}") from exc

        if row is None:
            raise SessionError("session database holds no authorisation row")

        auth_key = row["auth_key"]
        if not auth_key:
            raise SessionError("session row has an empty auth key")
        if isinstance(auth_key, str):  # pragma: no cover - defensive
            auth_key = auth_key.encode("latin-1")
        if len(auth_key) != EXPECTED_AUTH_KEY_BYTES:
            raise SessionError(
                f"auth key is {len(auth_key)} bytes, expected {EXPECTED_AUTH_KEY_BYTES}"
            )

        try:
            version_row = con.execute("SELECT version FROM version LIMIT 1").fetchone()
            schema_version = int(version_row[0]) if version_row else None
        except sqlite3.Error:
            schema_version = None

        return Credential(
            dc_id=int(row["dc_id"]),
            server_address=str(row["server_address"]),
            port=int(row["port"]),
            auth_key=bytes(auth_key),
            schema_version=schema_version,
        )
    finally:
        con.close()


def data_centre(session_path: Path) -> DataCentre | None:
    """The data centre a session file names, or ``None`` when it cannot be read, and when it names
    no address or an IPv6 one: Telethon dials its first data centre over IPv4 for those."""
    try:
        credential = read_credential(session_path)
    except SessionError:
        return None
    if not credential.server_address or ":" in credential.server_address:
        return None
    return DataCentre(credential.dc_id, credential.server_address, credential.port)
