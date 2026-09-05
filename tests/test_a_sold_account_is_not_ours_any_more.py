"""The session that stops a buyer paying is the one nobody was counting.

Two hand-sales on 2026-08-31 were refused by TG GET with *"Cannot verify the account with number
+…, you have an active session you haven't logged out from. Please wait 24 hours to verify the
number"* — and the forensics say our own session was not the problem:

* `offers.signed_out` is true for both, with an archive manifest and a `settlement.signed_out`
  audit line five seconds after the sale;
* the vault holds no `account.session` for either — `log_out()` deleted it;
* there is no client cache, no pool, no reconnect and no keep-alive anywhere in the process;
* every other `account_session()` caller refuses a sold account.

What nobody had ever looked at was the account's **other** authorizations — the registrator's
login, or an earlier buyer's attempt. `authorizations()` has carried the docstring *"Other live
sessions. TG GET refuses to pay while one exists (B7b)"* since P1 and had **no callers**, so the
one number that decides whether a sale can complete was never read.

It was recorded and never reset — **Q10** answered *no* — until **D57** (2026-09-05) found
the safe moment: before the hand-over, from the account's own connection. The count is still
the fact everything else is built on, and this file keeps that fact honest; what is done with
it lives in `test_the_account_is_ours_alone_before_it_is_handed_over.py`.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.domain.errors import ConflictError
from app.server.domain.states import Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ConversationScan
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import conversations, readiness, verification
from app.server.services.importing import Importer
from tests.conftest import TEST_PASSPHRASE, make_pair

#: The two numbers the buyer refused, kept verbatim so this file names the incident it is for.
SPAIN = "34691448320"
SURINAME = "5977438119"
CSRF = {"X-Requested-With": "tg-sell"}


@pytest.fixture()
def fake(data_dir):
    gateway = FakeGateway()
    set_gateway(gateway)
    yield gateway
    set_gateway(None)


def _import(tmp_path: Path, phone: str, *, others: list[str], fake: FakeGateway) -> None:
    fake.set_account(phone, outcome=VerifyOutcome.ALIVE, other_authorizations=others)
    source = tmp_path / f"delivery-{phone}"
    make_pair(source, phone)
    Importer().run(source, verify_after=False, check_proxies=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("phone", [SPAIN, SURINAME])
async def test_verification_counts_the_sessions_that_are_not_ours(phone, fake, tmp_path) -> None:
    """Both affected numbers, and the fact that was unobtainable when they were sold."""
    _import(tmp_path, phone, others=["Xiaomi Pad 5 / Telegram Android / 1.2.3.4"], fake=fake)

    await verification.verify_account(phone)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account.other_sessions == 1
        assert account.other_sessions_at is not None


@pytest.mark.asyncio
async def test_a_clean_account_records_zero_not_silence(fake, tmp_path) -> None:
    """``0`` and "nobody looked" are different facts and must not be stored the same way."""
    _import(tmp_path, SPAIN, others=[], fake=fake)

    await verification.verify_account(SPAIN)

    with session_scope() as session:
        assert session.scalar(select(Account).where(Account.phone == SPAIN)).other_sessions == 0


@pytest.mark.asyncio
async def test_an_unreadable_session_list_never_changes_the_verdict(fake, tmp_path) -> None:
    """A fact is not a verdict. Telegram refusing to list sessions must not cost an account its
    `alive`, and must not overwrite a count with a guess."""
    _import(tmp_path, SPAIN, others=[], fake=fake)
    fake.accounts[SPAIN].authorizations_raise = "not allowed"

    report = await verification.verify_account(SPAIN)

    assert report.outcome == VerifyOutcome.ALIVE.value
    with session_scope() as session:
        assert session.scalar(select(Account).where(Account.phone == SPAIN)).other_sessions is None


@pytest.mark.asyncio
async def test_readiness_says_a_number_will_be_refused_before_it_is_handed_over(
    fake, tmp_path, monkeypatch
) -> None:
    """The whole point of finding out at verification time: the drawer hands the number to the
    buyer at step 1 and only reaches Telegram at step 2.

    With the D57 policy *off* — the pre-2026-09-05 world, where the count was advice and
    nothing could act on it. The policy's own wording is tested beside the policy."""
    from app.server import config
    from app.server.services import app_settings

    monkeypatch.setenv("TGSELL_SOLE_POSSESSION_BEFORE_HANDOVER", "false")
    config.reset_settings_cache()
    app_settings.reset_cache()
    _import(tmp_path, SPAIN, others=["Desktop / Telegram / 5.6.7.8"], fake=fake)
    await verification.verify_account(SPAIN)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == SPAIN))
        report = readiness.for_account(session, account)

    check = next(c for c in report.checks if c.key == "other_sessions")
    assert check.ok is False
    assert "refuse to verify" in check.detail
    assert report.ready is False


@pytest.mark.asyncio
async def test_never_checked_is_not_reported_as_a_failure(fake, tmp_path) -> None:
    """An account verified before this existed knows nothing about its sessions. That is an
    absence of evidence, not evidence of a problem."""
    _import(tmp_path, SPAIN, others=[], fake=fake)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == SPAIN))
        account.other_sessions = None
        check = next(
            c for c in readiness.for_account(session, account).checks if c.key == "other_sessions"
        )

    assert check.ok is True
    assert "not checked" in check.detail


@pytest.mark.asyncio
async def test_a_conversation_scan_cannot_sign_us_back_into_a_sold_account(fake, tmp_path) -> None:
    """The one `account_session()` caller that had no sold guard.

    A scan queued before a sale and leased after it would connect as an account the buyer is
    trying to take sole possession of — putting back exactly the session that makes them refuse.
    """
    _import(tmp_path, SPAIN, others=[], fake=fake)
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == SPAIN))
        account.availability = Availability.SOLD
        scan = ConversationScan(account_id=account.id)
        session.add(scan)
        session.flush()
        scan_id = scan.id

    with pytest.raises(ConflictError, match="sold"):
        await conversations.run_scan(scan_id)

    assert ("dialogs", SPAIN) not in fake.calls, "and it never opened a client to find out"


@pytest.mark.asyncio
async def test_the_count_reaches_the_screen(fake, tmp_path, client: TestClient) -> None:
    """Backend and frontend read the same fact — the row carries it, so Inventory and the
    hand-sale drawer cannot disagree about whether a number will be refused."""
    _import(tmp_path, SURINAME, others=["Desktop / Telegram / 9.9.9.9"], fake=fake)
    await verification.verify_account(SURINAME)
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)

    row = client.get("/api/v1/accounts", params={"q": SURINAME}).json()["items"][0]

    assert row["other_sessions"] == 1
