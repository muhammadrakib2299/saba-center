"""`python -m app.hub.provision` -- bring the hub's database to the code's version, and its role
to exactly its rights (H-15, D199, D203).

Run by the deployment before the hub starts, every time (`deploy/docker-compose.yml`,
`hub-migrate`), as the database's **owner**: the one who may change the schema. The hub itself
never connects as the owner. In one transaction:

1. the migrations to head (`alembic -n hub`, h001 onwards);
2. the hub's role -- `saba_hub_app` unless told otherwise -- made, or set right if it exists:
   it may log in, and it is **not a superuser, not `BYPASSRLS`**, makes no databases and no
   roles, inherits nothing; its password is the one given, every time, so changing it in
   `deploy/.env` is all a rotation takes;
3. its rights taken away and given again, exactly `app/hub/grants.py`: nothing left over from
   an earlier version, nothing a table did not ask for.

Reads `SABA_HUB_OWNER_DATABASE_URL` (the owner's address) and `SABA_HUB_APP_PASSWORD`, and
optionally `SABA_HUB_APP_ROLE`. Prints neither. Exits non-zero, having changed nothing, if any
step fails.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.pool import NullPool

from app.hub.grants import HUB_GRANTS

APP_ROLE = "saba_hub_app"
#: The shortest password the role is given: the deployment makes 64 hex characters.
MIN_PASSWORD = 24
ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
_ROLE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def alembic_config(connection: Connection) -> Config:
    """The `[hub]` migrations on ``connection``. Alembic's own logging set-up is not used: it
    would replace the caller's (a test session's, say)."""
    config = Config(str(ALEMBIC_INI), ini_section="hub")
    config.attributes["connection"] = connection
    config.attributes["configure_logger"] = False
    return config


def provision(connection: Connection, *, role: str, password: str) -> None:
    """Migrations to head, the role made or set right, and exactly its rights -- in the
    caller's transaction, as the database's owner."""
    if not _ROLE.match(role):
        raise ValueError("the hub's role must be a plain lower-case name")
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"the hub's role needs a password of {MIN_PASSWORD} characters or more")
    command.upgrade(alembic_config(connection), "head")
    _set_role(connection, role=role, password=password)
    _grant(connection, role=role)


def _set_role(connection: Connection, *, role: str, password: str) -> None:
    exists = connection.execute(
        text("select 1 from pg_roles where rolname = :role"), {"role": role}
    ).first()
    verb = "alter" if exists else "create"
    # The server quotes the name and the password itself (format's %I and %L), so neither is
    # ever pasted into a statement here. The statement is then run as it is, not as a template.
    statement = connection.execute(
        text(
            f"select format('{verb} role %I with login nosuperuser nobypassrls nocreatedb "
            "nocreaterole noreplication noinherit password %L', "
            "cast(:role as text), cast(:password as text))"
        ),
        {"role": role, "password": password},
    ).scalar_one()
    connection.exec_driver_sql(statement)


def _grant(connection: Connection, *, role: str) -> None:
    quoted = connection.execute(
        text("select quote_ident(cast(:role as text))"), {"role": role}
    ).scalar_one()
    connection.exec_driver_sql(f"revoke all on all tables in schema public from {quoted}")
    connection.exec_driver_sql(f"revoke all on all sequences in schema public from {quoted}")
    connection.exec_driver_sql(f"grant usage on schema public to {quoted}")
    for table, rights in HUB_GRANTS.items():
        connection.exec_driver_sql(f"grant {rights} on table {table} to {quoted}")


def main() -> int:
    owner_url = os.environ.get("SABA_HUB_OWNER_DATABASE_URL", "")
    password = os.environ.get("SABA_HUB_APP_PASSWORD", "")
    role = os.environ.get("SABA_HUB_APP_ROLE", APP_ROLE)
    if not owner_url.startswith("postgresql+pg8000://") or not password:
        print(
            "refused: set SABA_HUB_OWNER_DATABASE_URL (postgresql+pg8000://) and "
            "SABA_HUB_APP_PASSWORD",
            file=sys.stderr,
        )
        return 2
    # The migrations' own lines ("Running upgrade h003 -> h004") in the deploy's log, and only
    # while this runs.
    migrations = logging.getLogger("alembic.runtime.migration")
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(message)s"))
    level = migrations.level
    migrations.addHandler(handler)
    migrations.setLevel(logging.INFO)
    engine = create_engine(owner_url, poolclass=NullPool)
    try:
        with engine.begin() as connection:
            provision(connection, role=role, password=password)
    except ValueError as refused:
        print(f"refused: {refused}", file=sys.stderr)
        return 2
    finally:
        engine.dispose()
        migrations.removeHandler(handler)
        migrations.setLevel(level)
    print(f"the hub's database is at head, and {role} holds its rights and no more")
    return 0


if __name__ == "__main__":
    sys.exit(main())
