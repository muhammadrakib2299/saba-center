"""The tunnel test fetches a public https name, or nothing.

It fetched whatever it was given, followed redirects and returned the exception text — a
probe of ``127.0.0.1:4040``, the router and the LAN for any caller holding a read key. And a
``custom`` tunnel could be saved as ``http://``, publishing the upload key in clear.
"""

from __future__ import annotations

from app.server.api.routes.network import _tunnel_target_allowed


def test_public_https_names_are_allowed() -> None:
    assert _tunnel_target_allowed("https://abc-def.trycloudflare.com")
    assert _tunnel_target_allowed("https://example.ngrok-free.app/")
    assert _tunnel_target_allowed("https://tunnel.example.com", saving=True)


def test_everything_else_is_refused() -> None:
    assert not _tunnel_target_allowed("http://tunnel.example.com")
    assert not _tunnel_target_allowed("http://tunnel.example.com", saving=True)
    assert not _tunnel_target_allowed("https://127.0.0.1:4040")
    assert not _tunnel_target_allowed("https://192.168.1.1")
    assert not _tunnel_target_allowed("https://10.0.0.5/admin")
    assert not _tunnel_target_allowed("https://8.8.8.8")
    assert not _tunnel_target_allowed("https://user:pass@tunnel.example.com")
    assert not _tunnel_target_allowed("not a url")


def test_loopback_may_be_saved_but_never_fetched() -> None:
    assert _tunnel_target_allowed("http://127.0.0.1:8765", saving=True)
    assert _tunnel_target_allowed("http://localhost:8765", saving=True)
    assert not _tunnel_target_allowed("http://127.0.0.1:8765")
    assert not _tunnel_target_allowed("http://localhost:4040")
