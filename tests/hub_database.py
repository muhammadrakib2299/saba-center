"""The hub's test database (H-10, H-12): brought to head from nothing, and a role like the hub's own.

`SABA_HUB_TEST_DATABASE_URL` names a disposable PostgreSQL (CI's service, or the local cluster of
`docs/env.md`); without it every test that needs one is skipped, and says so.

**The role.** The URL's own role is usually a superuser, and a superuser skips every row-level
security policy -- a test run as it would pass whatever the policies said. So the hub is run, in
the tests that matter, as `saba_hub_app_test`: a role that may log in, is neither a superuser nor
`BYPASSRLS`, owns nothing, and holds only the rights the hub's tables need. That is what the
deployment's role must be (D199) -- and it is made here by the deployment's own code
(`app/hub/provision.py`, D203), so what the tests prove is what is deployed.
"""

from __future__ import annotations

import os
import secrets

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, make_url, text

from app.hub.grants import HUB_GRANTS
from app.hub.provision import alembic_config as _alembic_config
from app.hub.provision import provision

URL = os.environ.get("SABA_HUB_TEST_DATABASE_URL")
APP_ROLE = "saba_hub_app_test"
#: The test cluster lets local roles in without a password; the role is given one all the same,
#: as the deployment gives it one -- made for this run, so none is ever written down.
TEST_APP_PASSWORD = secrets.token_hex(16)

__all__ = [
    "APP_ROLE",
    "HUB_GRANTS",
    "URL",
    "alembic_config",
    "as_the_hubs_role",
    "fresh_database",
    "needs_database",
]

needs_database = pytest.mark.skipif(URL is None, reason="SABA_HUB_TEST_DATABASE_URL is not set")


def alembic_config(connection: Connection) -> Config:
    return _alembic_config(connection)


def fresh_database() -> Engine:
    """The test database taken down to nothing and up to head, with the hub's role ready -- by
    the deployment's own provisioning. The engine connects as the URL's own role -- for setting
    rows up, never for proving a policy."""
    assert URL is not None
    engine = create_engine(URL)
    with engine.begin() as connection:
        # Emptied first. A migration's way down refuses to drop what rows still need (h012 and
        # h013 will not strand a batch that has no computer), and a test that failed before
        # its own tidying leaves such rows: every module after it then failed here, at its
        # setup, for a reason that was not its own.
        connection.execute(text("set local session_replication_role = replica"))
        connection.execute(
            text(
                "do $$ declare found record; begin "
                "for found in select tablename from pg_tables where schemaname = 'public' "
                "and tablename <> 'alembic_version' loop "
                "execute format('truncate table %I cascade', found.tablename); "
                "end loop; end $$"
            )
        )
        command.downgrade(alembic_config(connection), "base")
        provision(connection, role=APP_ROLE, password=TEST_APP_PASSWORD)
    return engine


def as_the_hubs_role() -> str:
    """The test database's address, as the hub's own role."""
    assert URL is not None
    return make_url(URL).set(username=APP_ROLE, password=None).render_as_string(hide_password=False)
