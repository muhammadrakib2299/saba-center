"""The proxy-support guard: Telethon 1.43 silently dials DIRECT when python-socks is missing.

Found during the real 22-account end-to-end test: verification reported 17 alive while
every exit probe said ``auth_failed``. Telethon had warned ``proxy argument will be
ignored because python-socks is not installed`` and dialed from the operator's own IP.
The guard turns that silent bypass into a hard error.
"""

from __future__ import annotations

import sys

import pytest

from app.server.infra.telegram.gateway import ProxySpec, TelegramError
from app.server.infra.telegram.telethon_gateway import _require_proxy_support


def test_no_proxy_needs_no_proxy_support() -> None:
    _require_proxy_support(None)  # must not raise


def test_a_configured_proxy_without_python_socks_is_an_error(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "python_socks", None)  # import raises ImportError
    with pytest.raises(TelegramError, match="python-socks"):
        _require_proxy_support(
            ProxySpec(
                kind="socks5",
                host="gate.kookeey.info",
                port=1000,
                username="u",
                password="p",
                rdns=True,
            )
        )


def test_a_configured_proxy_with_python_socks_is_allowed() -> None:
    import python_socks  # noqa: F401  (installed in the project environment)

    _require_proxy_support(
        ProxySpec(
            kind="socks5",
            host="gate.kookeey.info",
            port=1000,
            username="u",
            password="p",
            rdns=True,
        )
    )
