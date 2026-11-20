"""H-15 (D199, D203): the hub's database brought to head, and its role to exactly its rights, by
the deployment's own code (`app/hub/provision.py`) -- every deploy, so nothing drifts.

The tests that need a database run against `SABA_HUB_TEST_DATABASE_URL` (skipped without it),
as its own role, which may read the catalogue; the role they provision is the one every other hub
test runs as (`tests/hub_database.py`).
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text

from app.hub import provision as provisioning
from app.hub.grants import HUB_GRANTS
from app.hub.models import HubBase
from app.hub.provision import MIN_PASSWORD, main, provision
from tests.hub_database import APP_ROLE, TEST_APP_PASSWORD, URL, fresh_database, needs_database

_RIGHTS = {"select": "SELECT", "insert": "INSERT", "update": "UPDATE", "delete": "DELETE"}


def expected_grants() -> set[tuple[str, str]]:
    return {
        (table, _RIGHTS[right.strip()])
        for table, rights in HUB_GRANTS.items()
        for right in rights.split(",")
    }


def granted(engine: Engine) -> set[tuple[str, str]]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "select table_name, privilege_type from information_schema.role_table_grants "
                "where grantee = :role"
            ),
            {"role": APP_ROLE},
        )
        return {(row.table_name, row.privilege_type) for row in rows}


def role_attributes(engine: Engine) -> dict[str, bool]:
    with engine.connect() as connection:
        row = connection.execute(
            text(
                "select rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication, "
                "rolinherit, rolcanlogin from pg_roles where rolname = :role"
            ),
            {"role": APP_ROLE},
        ).one()
        return dict(row._mapping)


def password_hash(engine: Engine) -> str:
    with engine.connect() as connection:
        return str(
            connection.execute(
                text("select rolpassword from pg_authid where rolname = :role"), {"role": APP_ROLE}
            ).scalar_one()
        )


def provision_again(engine: Engine, password: str = TEST_APP_PASSWORD) -> None:
    with engine.begin() as connection:
        provision(connection, role=APP_ROLE, password=password)


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    made = fresh_database()
    yield made
    made.dispose()


# ------------------------------------------------------------------ no database needed


def test_every_table_of_the_hub_has_its_rights_written_down() -> None:
    """A table the migrations add and the grants forget would be one the hub cannot use."""
    assert set(HUB_GRANTS) == set(HubBase.metadata.tables)
    assert expected_grants()  # and every right is one of the four the hub uses


@pytest.mark.parametrize(
    ("role", "password"),
    [
        ("saba_hub_app", "short"),
        ("Saba_Hub", "x" * MIN_PASSWORD),
        ('saba"; drop table events; --', "x" * MIN_PASSWORD),
        ("", "x" * MIN_PASSWORD),
    ],
)
def test_a_weak_password_or_an_odd_role_is_refused_before_anything_is_done(
    role: str, password: str
) -> None:
    with pytest.raises(ValueError):
        provision(None, role=role, password=password)  # type: ignore[arg-type]


def test_without_its_settings_it_refuses_and_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SABA_HUB_OWNER_DATABASE_URL", raising=False)
    monkeypatch.delenv("SABA_HUB_APP_PASSWORD", raising=False)

    assert main() == 2
    assert "refused" in capsys.readouterr().err


def test_a_short_password_from_the_deployment_is_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SABA_HUB_OWNER_DATABASE_URL", "postgresql+pg8000://owner@127.0.0.1:9/x")
    monkeypatch.setenv("SABA_HUB_APP_PASSWORD", "short")
    monkeypatch.setattr(provisioning, "create_engine", lambda *a, **k: _NoEngine())

    assert main() == 2
    err = capsys.readouterr().err
    assert "refused" in err
    assert "short" not in err  # the password itself is never printed


class _NoEngine:
    """An engine that is never connected: the refusal comes first."""

    def begin(self) -> _NoEngine:
        return self

    def __enter__(self) -> None:
        return None

    def __exit__(self, *exc: object) -> None:
        return None

    def dispose(self) -> None:
        return None


# ------------------------------------------------------------------ against a database


@needs_database
def test_the_role_holds_exactly_its_rights(engine: Engine) -> None:
    assert granted(engine) == expected_grants()


@needs_database
def test_the_role_is_no_superuser_and_bypasses_nothing(engine: Engine) -> None:
    assert role_attributes(engine) == {
        "rolsuper": False,
        "rolbypassrls": False,
        "rolcreatedb": False,
        "rolcreaterole": False,
        "rolreplication": False,
        "rolinherit": False,
        "rolcanlogin": True,
    }


@needs_database
def test_provisioning_again_takes_back_whatever_was_added(engine: Engine) -> None:
    """Every deploy provisions: a right or an attribute added by hand does not survive it."""
    with engine.begin() as connection:
        connection.execute(text(f"grant update, delete, truncate on events to {APP_ROLE}"))
        connection.execute(text(f"grant select on alembic_version to {APP_ROLE}"))
        connection.execute(text(f"alter role {APP_ROLE} createdb bypassrls"))

    provision_again(engine)

    assert granted(engine) == expected_grants()
    assert role_attributes(engine)["rolbypassrls"] is False
    assert role_attributes(engine)["rolcreatedb"] is False


@needs_database
def test_the_password_is_set_every_time(engine: Engine) -> None:
    """Rotating it is changing it in the deployment's settings and deploying."""
    before = password_hash(engine)

    provision_again(engine, secrets.token_hex(16))
    changed = password_hash(engine)
    provision_again(engine)

    assert changed != before
    assert password_hash(engine) != changed


@needs_database
def test_the_deployment_runs_it_from_its_settings(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert URL is not None
    monkeypatch.setenv("SABA_HUB_OWNER_DATABASE_URL", URL)
    monkeypatch.setenv("SABA_HUB_APP_PASSWORD", TEST_APP_PASSWORD)
    monkeypatch.setenv("SABA_HUB_APP_ROLE", APP_ROLE)

    assert main() == 0

    out, err = capsys.readouterr()
    assert APP_ROLE in out
    assert TEST_APP_PASSWORD not in out + err
    assert granted(engine) == expected_grants()
