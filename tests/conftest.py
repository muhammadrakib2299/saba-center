"""What every test gets without asking: a data folder of its own.

Without this, a test that reached ``get_settings()`` with no fixture of its own opened the
repository's real ``data/app.db``. The network tests did exactly that — every run left three
live API keys, a pending import task and an extracted delivery in the operator's data, and
one of them unlocked the vault with a dummy key while it was there.

Two costs every test used to pay, paid once (2026-11-25; the suite took 16 minutes in CI):

- **The migrations.** A test's database starts empty, and bringing it to head ran all of them
  — about 1.3 s, in many tests. They run once per run now (``_database_at_head``); an empty
  database brought to head is copied from that one, which is what they would have made of it.
  Any other upgrade (to a revision, from one, with other migrations) still runs them.
  ``@pytest.mark.every_migration`` runs them all for a test that is about them.
- **Argon2.** The vault's key and the passwords are derived at 64 MiB — about 0.18 s each, and
  a sign-in test made eight. The tests derive them at one pass over 1 MiB. The app's own
  cost is held by ``test_hashing_keeps_its_cost.py``; ``@pytest.mark.production_argon2``
  gives a test that cost.

**On every CPU** (``pytest -n logical --dist loadfile``, as CI runs it): a test file goes whole
to one worker, its tests in their own order, as without ``-n``; and every file that rebuilds the
hub's test database goes to the same worker, one after another (``pytest_xdist_make_scheduler``).
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import socket
import sqlite3
from pathlib import Path

import httpx
import pytest

from app.server.config import get_settings
from app.server.infra.db import reset_engine

# The copy on a server as a partner reaches it, for the delivery tests (D219, `the_site.py`).
from tests.the_site import site  # noqa: F401 -- a fixture, offered to every test

#: Held here, not looked up at teardown: tests monkeypatch ``config.get_settings`` with a plain
#: function, and this fixture's teardown runs before monkeypatch puts the real one back.
_cached_settings = get_settings


@pytest.hookimpl(optionalhook=True, tryfirst=True)
def pytest_xdist_make_scheduler(config, log):
    """How ``pytest -n`` hands the tests out: a test file whole, to one worker, its tests in their
    own order as without ``-n`` -- and every file that rebuilds the hub's test database
    (``fresh_database``) to the same worker, one after another. That database is one PostgreSQL,
    taken down to nothing and up again, with one role whose password each process makes anew:
    two workers at it at once would take it from under each other.

    A scheduler, not xdist's ``--dist loadgroup``: that one names a group by rewriting
    ``item._nodeid``, and pytest 9.2 no longer reads a node's id from there, so its groups came
    apart without a word (2026-11-25). ``--dist each`` (every test on every worker) is left be.
    """
    if config.getoption("dist") == "each":
        return None
    from xdist.scheduler import LoadFileScheduling

    rebuilds: dict[str, bool] = {}

    def rebuilds_the_hubs_database(file: str) -> bool:
        if file not in rebuilds:
            try:
                source = (config.rootpath / file).read_text(encoding="utf-8")
            except OSError:
                source = ""
            rebuilds[file] = "from tests.hub_database import" in source and (
                "fresh_database" in source
            )
        return rebuilds[file]

    class FilesAndTheHubsDatabase(LoadFileScheduling):
        def _split_scope(self, nodeid: str) -> str:
            file = nodeid.split("::", 1)[0]
            return "the hub's database" if rebuilds_the_hubs_database(file) else file

    return FilesAndTheHubsDatabase(config, log)


class _NoNetwork(httpx.BaseTransport):
    """Saba Center, as every test sees it unless it asks for the fake: unreachable, at once.
    No test may send anything to the real gateway."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("tests do not reach Saba Center", request=request)


@pytest.fixture(scope="session")
def _database_at_head(tmp_path_factory) -> tuple[Path, str]:
    """Every migration, run once per run: the database file they make, and the head.

    Made the way the app makes its own (``schema.run_upgrade``) in a data folder of its own,
    set the way a test's is: the migrations' ``env.py`` reads the settings and makes their
    folders, and with nothing set that is the repository's own ``data``.
    """
    from app.server import schema

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("TGSELL_DATA_DIR", str(tmp_path_factory.mktemp("database-at-head") / "data"))
        _cached_settings.cache_clear()
        reset_engine()
        try:
            schema.run_upgrade(schema.alembic_config())
            made = (_cached_settings().db_path, schema.head_revision())
        finally:
            reset_engine()
            _cached_settings.cache_clear()
    return made


def _upgrade_copying(template: Path):
    """``schema.run_upgrade``, except that an empty database brought to head by the app's own
    migrations is copied from ``template`` (SQLite's backup, onto the engine's own connection)."""
    from sqlalchemy import inspect

    from app.server import schema

    run_every_migration = schema.run_upgrade
    migrations = str(schema.REPO_ROOT / "app" / "server" / "migrations")

    def run_upgrade(config, target: str = "head") -> None:
        if target == "head" and config.get_main_option("script_location") == migrations:
            with schema.get_engine().connect() as connection:
                empty = not inspect(connection).get_table_names()
            if empty:
                source = sqlite3.connect(template)
                try:
                    with schema.get_engine().connect() as connection:
                        source.backup(connection.connection.driver_connection)
                finally:
                    source.close()
                return
        run_every_migration(config, target)

    return run_upgrade


def _hashing_cheaply(monkeypatch) -> None:
    """Argon2 at a test's cost (one pass, 1 MiB, one lane), for the vault and passwords."""
    from argon2 import PasswordHasher

    from app.server.infra import secrets as vault_keys
    from app.server.services import passwords

    monkeypatch.setattr(vault_keys, "ARGON_TIME_COST", 1)
    monkeypatch.setattr(vault_keys, "ARGON_MEMORY_KIB", 1024)
    monkeypatch.setattr(vault_keys, "ARGON_PARALLELISM", 1)
    cheap = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1)
    monkeypatch.setattr(passwords, "_hasher", cheap)
    # Minted on first use by whichever hasher is in place: not one left from another test.
    monkeypatch.setattr(passwords, "_decoy_hash", None)


@pytest.fixture(autouse=True)
def _throwaway_data_dir(tmp_path, monkeypatch, request, _database_at_head):
    from app.server import schema
    from app.server.infra import center as gateway
    from app.server.infra import installation_key
    from app.server.services import app_settings, auth, installation_vault
    from app.server.services import center as center_service

    template, head = _database_at_head
    # Read from the 87 migration files on every call (a quarter of a second), and one run of
    # the tests never changes them.
    monkeypatch.setattr(schema, "head_revision", lambda: head)
    if request.node.get_closest_marker("every_migration") is None:
        monkeypatch.setattr(schema, "run_upgrade", _upgrade_copying(template))
    if request.node.get_closest_marker("production_argon2") is None:
        _hashing_cheaply(monkeypatch)

    monkeypatch.setenv("TGSELL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TGSELL_CENTER_URL", "https://center.test")
    gateway.use_transport_for_tests(_NoNetwork())
    center_service.reset_for_tests()
    installation_key.reset_for_tests()
    installation_vault.reset_for_tests()
    auth.reset_device_sign_ins_for_tests()
    _cached_settings.cache_clear()
    reset_engine()
    # What Site Settings holds is read from the database and kept for two seconds. A test's
    # database is gone when the test is; what it chose there must not be the next test's
    # setting — a backup folder chosen in one test was where the next one backed up to.
    app_settings.reset_cache()
    yield
    gateway.use_transport_for_tests(None)
    reset_engine()
    _cached_settings.cache_clear()
    app_settings.reset_cache()


def _is_a_number(host: object) -> bool:
    """An address already: looking it up asks nobody."""
    try:
        ipaddress.ip_address(str(host).split("%")[0])
    except ValueError:
        return False
    return True


def _on_this_pc(host: object) -> bool:
    name = str(host or "localhost").split("%")[0]
    if name == "localhost":
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False  # a name: even the look-up asks a server outside
    return address.is_loopback or address.is_unspecified


@contextlib.contextmanager
def no_host_outside():
    """No test reaches a host outside this PC. The attempt is refused, and it fails the test.

    Refused alone would not show: the app takes *no network* as an answer and goes on. One test
    asked ``api.telegram.org`` for months that way, and four pointed a socket at ``8.8.8.8``
    (``bugs.md``, 2026-12-23). The list is each address that was asked for; a test that means to
    be refused empties it.
    """
    asked: list[str] = []

    def refuse(host: object, port: object) -> None:
        if not _on_this_pc(host):
            asked.append(f"{host}:{port}")
            raise ConnectionRefusedError(f"a test does not reach {host}:{port}")

    connect, connect_ex, look_up = (
        socket.socket.connect,
        socket.socket.connect_ex,
        socket.getaddrinfo,
    )

    def address_of(sock: socket.socket, address) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            refuse(*address[:2])

    def guarded_connect(self, address):
        address_of(self, address)
        return connect(self, address)

    def guarded_connect_ex(self, address):
        address_of(self, address)
        return connect_ex(self, address)

    def guarded_look_up(host, port, *args, **kwargs):
        if isinstance(host, bytes):
            host = host.decode()
        if host != socket.gethostname() and not _is_a_number(host):
            refuse(host, port)
        return look_up(host, port, *args, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", guarded_connect)
        patch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
        patch.setattr(socket, "getaddrinfo", guarded_look_up)
        if hasattr(asyncio, "IocpProactor"):  # Windows: asyncio connects without `socket.connect`
            overlapped = asyncio.IocpProactor.connect

            def guarded_overlapped(self, conn, address):
                address_of(conn, address)
                return overlapped(self, conn, address)

            patch.setattr(asyncio.IocpProactor, "connect", guarded_overlapped)
        yield asked
    if asked:
        pytest.fail(f"this test asked for a real host: {', '.join(asked)}. Stand in for it.")


@pytest.fixture(autouse=True)
def outside_connections():
    """:func:`no_host_outside` around every test."""
    with no_host_outside() as asked:
        yield asked


@pytest.fixture
def a_network(monkeypatch) -> list[tuple]:
    """A network for the two screens that look whether there is one, *Device access* and *Network*:
    their own checks run, on a socket that connects to anything and reaches nothing. The list is
    every address they asked for."""
    from types import SimpleNamespace

    from app.server.api.routes import network
    from app.server.services import device_permissions

    asked: list[tuple] = []

    class _Socket:
        def __init__(self, *_args) -> None:
            pass

        def settimeout(self, _seconds) -> None:
            pass

        def connect(self, address) -> None:
            asked.append(address)

        def getsockname(self) -> tuple[str, int]:
            return ("192.168.1.20", 50000)

        def close(self) -> None:
            pass

    stand_in = SimpleNamespace(
        socket=_Socket,
        AF_INET=socket.AF_INET,
        SOCK_STREAM=socket.SOCK_STREAM,
        SOCK_DGRAM=socket.SOCK_DGRAM,
        gethostname=socket.gethostname,
    )
    monkeypatch.setattr(network, "socket", stand_in)
    monkeypatch.setattr(device_permissions, "socket", stand_in)
    return asked


@pytest.fixture
def center_gateway():
    """A Saba Center that answers, for a test about signing in (``tests/fake_center.py``)."""
    from fake_center import FakeCenter

    from app.server.infra import center as gateway

    fake = FakeCenter()
    gateway.use_transport_for_tests(fake.transport())
    return fake
