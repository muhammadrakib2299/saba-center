"""What every test gets without asking: a data folder of its own.

Without this, a test that reached ``get_settings()`` with no fixture of its own opened the
repository's real ``data/app.db``. The network tests did exactly that — every run left three
live API keys, a pending import task and an extracted delivery in the operator's data, and
one of them unlocked the vault with a dummy key while it was there.
"""

from __future__ import annotations

import httpx
import pytest

from app.server.config import get_settings
from app.server.infra.db import reset_engine

# The copy on a server as a partner reaches it, for the delivery tests (D219, `the_site.py`).
from tests.the_site import site  # noqa: F401 -- a fixture, offered to every test

#: Held here, not looked up at teardown: tests monkeypatch ``config.get_settings`` with a plain
#: function, and this fixture's teardown runs before monkeypatch puts the real one back.
_cached_settings = get_settings


class _NoNetwork(httpx.BaseTransport):
    """Saba Center, as every test sees it unless it asks for the fake: unreachable, at once.
    No test may send anything to the real gateway."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("tests do not reach Saba Center", request=request)


@pytest.fixture(autouse=True)
def _throwaway_data_dir(tmp_path, monkeypatch):
    from app.server.infra import center as gateway
    from app.server.infra import installation_key
    from app.server.services import app_settings, auth, installation_vault
    from app.server.services import center as center_service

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


@pytest.fixture
def center_gateway():
    """A Saba Center that answers, for a test about signing in (``tests/fake_center.py``)."""
    from fake_center import FakeCenter

    from app.server.infra import center as gateway

    fake = FakeCenter()
    gateway.use_transport_for_tests(fake.transport())
    return fake
