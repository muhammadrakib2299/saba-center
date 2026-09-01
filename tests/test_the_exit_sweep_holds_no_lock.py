"""The exit sweep dials first and writes last.

Found on 2026-09-01 while driving the selling modal on a throwaway instance (SESSION §96):
*Dry run* answered **500 — database is locked**. The hourly ``check_proxies`` job was dialling
four unreachable exits at eight seconds each, and it wrote each verdict as it went on one
session — so from the first write to the last dial SQLite's single write lock was held for
the whole sweep, and every write the operator made meanwhile waited out the busy timeout and
failed. Starting a run is such a write. So is holding an account, or recording a sale.

The fix is an ordering, and this pins it: every dial happens before any verdict is written.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app.server.infra.db import session_scope
from app.server.infra.models import Proxy
from app.server.services import proxies as proxy_service


def test_every_exit_is_dialled_before_any_verdict_is_written(data_dir: Path, monkeypatch) -> None:
    with session_scope() as session:
        for port in (1001, 1002, 1003):
            session.add(
                Proxy(kind="socks5", host="203.0.113.9", port=port, username=f"u{port}", rdns=True)
            )

    order: list[str] = []

    def fake_probe(value, *, timeout_s=0.0):
        order.append("dial")
        return proxy_service.ProxyProbe(False, "unreachable", "scripted")

    real_apply = proxy_service._apply

    def spy_apply(session, proxy, result):
        order.append("write")
        return real_apply(session, proxy, result)

    monkeypatch.setattr(proxy_service, "probe", fake_probe)
    monkeypatch.setattr(proxy_service, "_apply", spy_apply)

    with session_scope() as session:
        results = proxy_service.check_all(session)

    assert len(results) == 3
    assert order == ["dial", "dial", "dial", "write", "write", "write"], order
    with session_scope() as session:
        rows = session.scalars(select(Proxy)).all()
        assert all(row.last_code == "unreachable" for row in rows), "the verdicts still land"
        assert all(row.health == "degraded" for row in rows), "one miss is degraded, not dead"


def test_a_locked_vault_still_dials_every_exit_first(data_dir: Path, monkeypatch) -> None:
    """Sealed credentials fall back to the bare TCP probe — in the same order."""
    from app.server.infra.secrets import secret_box

    with session_scope() as session:
        session.add(
            Proxy(kind="socks5", host="203.0.113.9", port=1004, username="u", password_enc=b"x")
        )
    secret_box.lock()

    order: list[str] = []

    def fake_tcp(proxy):
        order.append("dial")
        return proxy_service.ProxyProbe(False, "tcp_only", "scripted")

    real_apply = proxy_service._apply

    def spy_apply(session, proxy, result):
        order.append("write")
        return real_apply(session, proxy, result)

    monkeypatch.setattr(proxy_service, "_tcp_only", fake_tcp)
    monkeypatch.setattr(proxy_service, "_apply", spy_apply)

    with session_scope() as session:
        proxy_service.check_all(session)

    assert order == ["dial", "write"]
    with session_scope() as session:
        assert session.scalar(select(Proxy)).health == "unknown", "nothing was proved either way"
