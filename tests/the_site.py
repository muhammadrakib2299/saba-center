"""center.sabamobela.com as a partner reaches it -- for the delivery tests (D219).

A PC opens no door since 2026-11-24: no device on its WiFi and no tunnel reaches it, so a
delivery from another machine arrives at the copy on a server, through its one proxy. The tests
that used to send a delivery "from the WiFi" send it here instead, the way it really comes:
from the proxy's address, for the public name, forwarded for somebody on the internet. What
the server itself asks -- *Imports*, *Accept* -- still comes from this machine.

`site` is one app with both doors: a request whose `host` is :data:`PUBLIC_HOST` goes through
the proxy, any other from the server itself.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.server.config import get_settings
from app.server.infra import secrets as secrets_mod

PUBLIC = "https://center.example"
PUBLIC_HOST = "center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"

#: A partner on the internet, as the app sees them: through the proxy, for the public name.
REMOTE = {"host": PUBLIC_HOST, "x-forwarded-for": STRANGER}
#: The server itself.
LOCAL = {"host": "127.0.0.1:8765"}


def be_the_site(monkeypatch: pytest.MonkeyPatch) -> None:
    """This process is the copy on a server, until the test ends."""
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    secrets_mod._machine_pepper.cache_clear()


class Doors:
    """One app, two ways in: through the proxy, or from the server itself."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.local = TestClient(app, base_url="http://127.0.0.1:8765")
        self.remote = TestClient(app, base_url=PUBLIC, client=(PROXY, 40000))

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        headers = dict(kwargs.pop("headers", None) or {})
        door = self.remote if headers.get("host") == PUBLIC_HOST else self.local
        return door.request(method, url, headers=headers, **kwargs)

    def get(self, url: str, **kwargs: Any) -> Any:
        return self.request("GET", url, **kwargs)

    def head(self, url: str, **kwargs: Any) -> Any:
        return self.request("HEAD", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> Any:
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs: Any) -> Any:
        return self.request("PUT", url, **kwargs)

    def patch(self, url: str, **kwargs: Any) -> Any:
        return self.request("PATCH", url, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> Any:
        return self.request("DELETE", url, **kwargs)


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Iterator[Doors]:
    """The copy on a server, its vault open, with both doors."""
    from app.server.infra.secrets import secret_box
    from app.server.main import create_app
    from app.server.schema import ensure_schema

    be_the_site(monkeypatch)
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    try:
        yield Doors(create_app())
    finally:
        secret_box.lock()
        secrets_mod._machine_pepper.cache_clear()
