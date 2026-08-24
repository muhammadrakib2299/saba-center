"""Proxy health and the circuit breaker.

Every sidecar in this stock carries the same SOCKS5 provider on the same port, so a proxy
outage is a total outage — and its signature is silent: every offer becomes `unknown` while
accounts and OTPs are spent (**R5**).

The breaker exists to make that loud. Consecutive connection failures, or consecutive
`unknown` verdicts inside a run, pause it rather than converting stock into nothing.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Proxy
from ..infra.secrets import secret_box

log = get_logger("proxies")

BREAKER_FAILURES = 3
BREAKER_UNKNOWNS = 3
DIAL_TIMEOUT_S = 8


@dataclass
class ProxyHealth:
    proxy_id: int
    host: str
    port: int
    ok: bool
    detail: str
    accounts: int


def check_one(session: Session, proxy: Proxy) -> ProxyHealth:
    """A TCP connect, nothing more.

    It cannot prove the SOCKS credentials work — only a real dial does that — but it
    catches the failure that actually happens: the exit is gone.
    """
    ok, detail = False, ""
    try:
        with socket.create_connection((proxy.host, proxy.port), timeout=DIAL_TIMEOUT_S):
            ok, detail = True, "reachable"
    except OSError as exc:
        detail = f"{type(exc).__name__}: {exc}"

    proxy.last_check_at = utcnow()
    if ok:
        proxy.success_count += 1
        proxy.fail_count = 0
        proxy.health = "ok"
    else:
        proxy.fail_count += 1
        proxy.health = "dead" if proxy.fail_count >= BREAKER_FAILURES else "degraded"

    accounts = (
        session.scalar(select(func.count(Account.id)).where(Account.proxy_id == proxy.id)) or 0
    )
    log.info("proxy.checked", host=proxy.host, port=proxy.port, ok=ok)
    return ProxyHealth(proxy.id, proxy.host, proxy.port, ok, detail, accounts)


def check_all(session: Session) -> list[ProxyHealth]:
    return [check_one(session, proxy) for proxy in session.scalars(select(Proxy))]


def breaker_open(session: Session) -> tuple[bool, str]:
    """Should a run refuse to start?"""
    total = session.scalar(select(func.count(Proxy.id))) or 0
    if not total:
        return False, ""

    dead = session.scalar(select(func.count(Proxy.id)).where(Proxy.health == "dead")) or 0
    if dead == total:
        return True, f"every configured proxy ({total}) is failing"

    stale = (
        session.scalar(
            select(func.count(Proxy.id)).where(
                or_(
                    Proxy.last_check_at.is_(None),
                    Proxy.last_check_at < utcnow() - timedelta(days=1),
                )
            )
        )
        or 0
    )
    if stale == total:
        return False, "proxy health has not been checked in over a day"
    return False, ""


def summary(session: Session) -> list[dict]:
    """Host and port only. The credentials exist; they are never displayed (**I7**)."""
    rows = []
    for proxy in session.scalars(select(Proxy).order_by(Proxy.host)):
        accounts = (
            session.scalar(select(func.count(Account.id)).where(Account.proxy_id == proxy.id)) or 0
        )
        rows.append(
            {
                "id": proxy.id,
                "kind": proxy.kind,
                "host": proxy.host,
                "port": proxy.port,
                "has_credentials": bool(proxy.username or proxy.password_enc),
                "health": proxy.health,
                "fail_count": proxy.fail_count,
                "last_check_at": proxy.last_check_at,
                "accounts": accounts,
            }
        )
    return rows


def decrypt_password(proxy: Proxy) -> str | None:
    blob = secret_box.decrypt(
        proxy.password_enc, table="proxies", column="password", row=f"{proxy.host}:{proxy.port}"
    )
    return blob.decode() if blob else None
