"""A NodeMaven probe that could not run is a failed probe.

It answered ``ok=True, code="saved"`` for any exception once the key was sixteen characters
long — DNS down, machine offline, a non-JSON answer — and the modal read "NodeMaven gateway
verified" over a key nothing had verified. And ``connect`` sealed a key the API had refused
outright, so every dial after it failed as ``auth_failed`` under a card reading "connected".
"""

from __future__ import annotations

import urllib.error
import urllib.request

import pytest

from app.server.services import proxy_provider


def test_an_unreachable_api_is_not_a_pass(monkeypatch) -> None:
    def refuse(*_args, **_kwargs):
        raise OSError("name resolution failed")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    probe = proxy_provider.try_nodemaven(None, api_key="k" * 24)
    assert probe.ok is False
    assert probe.code == "connection_failed"
    assert "name resolution failed" in probe.detail


def test_a_rejected_key_is_not_sealed(monkeypatch) -> None:
    def reject(*_args, **_kwargs):
        raise urllib.error.HTTPError("https://api.nodemaven.com", 401, "Unauthorized", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", reject)
    proxy_provider.secret_box.unlock(b"12345678901234567890123456789012")
    try:
        with pytest.raises(proxy_provider.ProviderKeyRejected):
            proxy_provider.connect_nodemaven(None, api_key="k" * 24, actor="operator")
    finally:
        proxy_provider.secret_box.lock()
