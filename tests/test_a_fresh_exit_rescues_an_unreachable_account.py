"""An unreachable account gets a fresh exit, then proves itself and turns sellable.

kookeey encodes the exit in the credential, and the ``session str`` segment picks the sticky IP
(**docs/kookeey/DYNAMIC_PROXY.md**). So a dead individual exit is fixed by composing a fresh
session — a new IP in the account's **own** country — not by any provider call. This gives an
unreachable account a fresh *reachable* exit and re-verifies it; a proved sign-in makes it
``sellable`` on its own (**verification.OUTCOME_MAP**), which is the move the operator wanted
without a second step. It never spends a verify through an exit it already knows is dead.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.sidecar import Proxy
from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import proxies as proxy_service
from app.server.services.importing import Importer
from app.server.services.reproxy import reproxy_and_verify
from tests.conftest import make_pair

PHONE = "34600333214"
#: A kookeey sidecar, so a fresh session applies — Spain (`ES`), session `40343079`.
KOOKEEY = [2, "gate.kookeey.info", 1000, True, "8851089-testname", "KOOKEEY_AUTHPWD-ES-40343079"]


# ------------------------------------------------------------- composition (pure)


def test_fresh_candidates_keep_the_country_and_change_the_session() -> None:
    template = Proxy(
        kind="socks5",
        host="gate.kookeey.info",
        port=1000,
        username="8851089-n",
        password="KOOKEEY_AUTHPWD-ES-40343079",
    )
    candidates = proxy_service.fresh_exit_candidates(template, count=4)
    assert len(candidates) == 4
    assert len({c.password for c in candidates}) == 4, "each draws a different session"
    for c in candidates:
        assert "-ES-" in (c.password or ""), "the account stays in its own country"
        assert "40343079" not in (c.password or ""), "the dead session is not reused"


def test_a_non_kookeey_exit_has_no_fresh_session() -> None:
    template = Proxy(kind="socks5", host="203.0.113.10", port=1000, username="u", password="p-ES-1")
    assert proxy_service.fresh_exit_candidates(template) == []


# ----------------------------------------------------------------- orchestration


@pytest.fixture()
def unreachable(data_dir: Path, tmp_path: Path):
    fake = FakeGateway()
    set_gateway(fake)
    source = tmp_path / "delivery"
    make_pair(source, PHONE, proxy=KOOKEEY)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        account.availability = Availability.UNVERIFIED
        account.verify_result = "unreachable"
    yield fake
    set_gateway(None)


def _probes(candidates, ok: bool, code: str):
    return {
        c.identity: proxy_service.ProxyProbe(ok, code, code, 300 if ok else 0) for c in candidates
    }


@pytest.mark.asyncio
async def test_a_reachable_fresh_exit_makes_the_account_sellable(unreachable, monkeypatch) -> None:
    monkeypatch.setattr(proxy_service, "probe_many", lambda c, **k: _probes(c, True, "reachable"))
    unreachable.set_account(PHONE, outcome=VerifyOutcome.ALIVE)

    with session_scope() as session:
        before = session.scalar(select(Account.proxy_id).where(Account.phone == PHONE))

    report = await reproxy_and_verify(PHONE)

    assert report.availability == "sellable"
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.SELLABLE
        assert account.liveness is Liveness.ALIVE
        assert account.proxy_id != before, "it moved onto the fresh exit"


@pytest.mark.asyncio
async def test_no_reachable_fresh_exit_leaves_it_unverified(unreachable, monkeypatch) -> None:
    monkeypatch.setattr(
        proxy_service, "probe_many", lambda c, **k: _probes(c, False, "unreachable")
    )
    # Telegram would say ALIVE, but we never spend a verify through an exit we know is dead.
    unreachable.set_account(PHONE, outcome=VerifyOutcome.ALIVE)

    with session_scope() as session:
        before = session.scalar(select(Account.proxy_id).where(Account.phone == PHONE))

    report = await reproxy_and_verify(PHONE)

    assert report.outcome == "unreachable"
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.UNVERIFIED, "never demoted"
        assert account.proxy_id == before, "not moved onto another dead exit"


@pytest.mark.asyncio
async def test_an_auth_failure_names_the_stale_security_identity(unreachable, monkeypatch) -> None:
    monkeypatch.setattr(
        proxy_service, "probe_many", lambda c, **k: _probes(c, False, "auth_failed")
    )

    report = await reproxy_and_verify(PHONE)

    assert report.outcome == "unreachable"
    assert "auth_failed" in report.detail or "security identity" in report.detail
