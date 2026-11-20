"""The hub's test database (H-10, H-12): brought to head from nothing, and a role like the hub's own.

`SABA_HUB_TEST_DATABASE_URL` names a disposable PostgreSQL (CI's service, or the local cluster of
`docs/env.md`); without it every test that needs one is skipped, and says so.

**The role.** The URL's own role is usually a superuser, and a superuser skips every row-level
security policy -- a test run as it would pass whatever the policies said. So the hub is run, in
the tests that matter, as `saba_hub_app_test`: a role that may log in, is neither a superuser nor
`BYPASSRLS`, owns nothing, and holds only the rights the hub's tables need. That is what the
deployment's role must be (D199).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, make_url, text

URL = os.environ.get("SABA_HUB_TEST_DATABASE_URL")
APP_ROLE = "saba_hub_app_test"
#: What the hub's role may do to each table -- the least each needs. The log is read and appended
#: to, never changed (its trigger refuses that to anyone anyway); its head is moved on, never added.
HUB_GRANTS = {
    "tenants": "select, insert, update, delete",
    "proof_ids": "select, insert, update, delete",
    "installations": "select, insert, update, delete",
    "events": "select, insert",
    "event_receipts": "select, insert",
    "device_cursors": "select, insert, update",
    "event_chain_head": "select, update",
    "revocations": "select, insert, delete",
}
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"

needs_database = pytest.mark.skipif(URL is None, reason="SABA_HUB_TEST_DATABASE_URL is not set")


def alembic_config(connection: Connection) -> Config:
    config = Config(str(ALEMBIC_INI), ini_section="hub")
    config.attributes["connection"] = connection
    config.attributes["configure_logger"] = False
    return config


def fresh_database() -> Engine:
    """The test database taken down to nothing and up to head, with the hub's role ready. The
    engine connects as the URL's own role -- for setting rows up, never for proving a policy."""
    assert URL is not None
    engine = create_engine(URL)
    with engine.begin() as connection:
        command.downgrade(alembic_config(connection), "base")
        command.upgrade(alembic_config(connection), "head")
        exists = connection.execute(
            text("select 1 from pg_roles where rolname = :name"), {"name": APP_ROLE}
        ).first()
        verb = "alter" if exists else "create"
        connection.execute(text(f"{verb} role {APP_ROLE} login nosuperuser nobypassrls"))
        connection.execute(text(f"grant usage on schema public to {APP_ROLE}"))
        for table, rights in HUB_GRANTS.items():
            connection.execute(text(f"grant {rights} on {table} to {APP_ROLE}"))
    return engine


def as_the_hubs_role() -> str:
    """The test database's address, as the hub's own role."""
    assert URL is not None
    return make_url(URL).set(username=APP_ROLE, password=None).render_as_string(hide_password=False)
