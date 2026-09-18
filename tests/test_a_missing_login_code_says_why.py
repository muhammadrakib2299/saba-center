"""When no login code comes, the reader says what it found instead of going quiet.

On 2026-08-31 this laptop made 22 hand-sale code reads. Nine got a code — **every one of them
within five seconds**, because it was already in the service chat. Thirteen missed, and ten of
those listened the full two minutes and reported nothing at all: `source=none`, `detail=""`. No
code has ever arrived after the fifth second, so "wait longer" was never the answer, and the
operator was left with a blank screen and a number that would not sell.

The three reasons a code is absent are different problems with opposite responses:

* it **was** delivered and the 90-second freshness window called it stale;
* Telegram is reaching the account but is not putting codes there — SMS delivery, from in here;
* nothing has ever been written to that service chat.

So the miss now reports which. The freshness window moved to five minutes at the same time: 90
seconds is shorter than the gap between a buyer pressing *Send Code* and an operator finishing
the paste.
"""

from __future__ import annotations

import pytest

from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import ServiceChatState
from app.server.services import verification
from app.server.services.importing import Importer
from tests.conftest import make_pair

PHONE = "48793846210"


@pytest.fixture()
def account(data_dir, tmp_path):
    """One imported account, and a fake Telegram that hands back no code."""
    fake = FakeGateway()
    set_gateway(fake)
    state = fake.set_account(
        PHONE, outcome=VerifyOutcome.ALIVE, login_code=None, recent_login_code=None
    )
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    yield state
    set_gateway(None)


@pytest.mark.asyncio
async def test_a_code_that_was_delivered_but_called_stale_says_so(account) -> None:
    """The one case where the operator can still finish the sale — so never say only "nothing"."""
    account.service_chat = ServiceChatState(newest_age_s=400, code_age_s=400, messages_seen=3)

    report = await verification.read_login_code(PHONE, timeout_s=0)

    assert report.code is None
    assert "did arrive" in report.detail
    assert "7 minutes ago" in report.detail, "with its age, so the operator can judge it"


@pytest.mark.asyncio
async def test_traffic_without_codes_points_at_sms_delivery(account) -> None:
    """Telegram is reaching the account and putting no codes in it. Waiting cannot fix that."""
    account.service_chat = ServiceChatState(newest_age_s=120, code_age_s=None, messages_seen=4)

    report = await verification.read_login_code(PHONE, timeout_s=0)

    assert "not sending login codes" in report.detail
    assert "no amount of waiting will change it" in report.detail


@pytest.mark.asyncio
async def test_an_empty_service_chat_says_nothing_was_ever_delivered(account) -> None:
    account.service_chat = ServiceChatState()

    report = await verification.read_login_code(PHONE, timeout_s=0)

    assert "is empty" in report.detail
    assert "has ever been delivered" in report.detail


@pytest.mark.asyncio
async def test_a_chat_that_could_not_be_read_says_so_instead(account) -> None:
    """*Empty or unreadable* was one sentence for two opposite facts (§239–§243 review,
    finding 1). An empty chat is evidence — Telegram has never written here — and a failed
    read is the absence of evidence, which is a different thing to tell the operator and a
    different thing to do about it.
    """
    account.service_chat = ServiceChatState(
        unreadable=True, error="0 bytes read on a total of 8 expected bytes"
    )

    report = await verification.read_login_code(PHONE, timeout_s=0)

    assert "could not be read" in report.detail
    assert "0 bytes read" in report.detail
    assert "has ever been delivered" not in report.detail


@pytest.mark.asyncio
async def test_a_code_that_does_arrive_carries_no_explanation(account) -> None:
    """The evidence is for a miss. A hit needs no defence."""
    account.recent_login_code = "24680"

    report = await verification.read_login_code(PHONE, timeout_s=0)

    assert report.code == "24680"
    assert report.source == "recent"
    assert report.detail == ""


def test_the_freshness_window_outlives_a_paste() -> None:
    """90 seconds was shorter than the gap between *Send Code* and a finished paste, so a good
    code was discarded and the reader then listened two minutes for one Telegram had already
    sent."""
    from app.server.config import get_settings

    assert get_settings().login_code_recent_seconds >= 300
