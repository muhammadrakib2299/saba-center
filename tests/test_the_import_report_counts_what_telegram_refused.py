"""The import report counts a refusal where a refusal is kept.

Left open by the §239–§243 session: the report modal read *"All 43 admitted · Refused 0"*
beside a Health scan saying *36 dead*. Both halves were computed faithfully from the wrong place.

``scan_status`` counted **refused** from the quarantine table — ``QuarantineItem`` rows with a
``dead_session`` or ``banned_account`` reason — which is where a refusal went while a refusal
deleted the account (**D41**). **D69** stopped deleting it: a number Telegram refuses keeps its
row, set aside under its fate, and nothing is copied into quarantine any more. So from D69 on the
count was always **0**, and the refused rows were still accounts, so they were counted as
**admitted**. The History table had been moved to the new place in §237 and said *7 admitted ·
36 refused* for the same delivery; the modal one click away said *all 43*.

One rule now, the History's own: a row set aside as ``dead`` or ``banned`` is refused, every
other row is admitted, and the two add up to what the delivery brought in. And the sentences
under the count stop saying the refused numbers are *in quarantine* — they are on Inventory,
under *Dead*, with Telegram's words on each row.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import inventory
from app.server.services.importing import Importer, scan_status
from app.server.services.verification import verify_account
from tests.conftest import TEST_PASSPHRASE, make_pair

HEADERS = {"X-Requested-With": "tg-sell"}

ALIVE = "34600333214"
DEAD_ONE = "34600333215"
DEAD_TWO = "34600333216"


@pytest.fixture()
def delivery(data_dir: Path, tmp_path: Path):
    """Three pairs; Telegram accepts one and refuses two — the report modal's own case."""
    fake = FakeGateway()
    set_gateway(fake)
    for phone in (ALIVE, DEAD_ONE, DEAD_TWO):
        make_pair(tmp_path / "delivery", phone)
    report = Importer().run(tmp_path / "delivery", verify_after=False, check_proxies=False)
    fake.set_account(ALIVE, outcome=VerifyOutcome.ALIVE)
    for phone in (DEAD_ONE, DEAD_TWO):
        fake.set_account(phone, outcome=VerifyOutcome.DEAD, detail="auth key is not registered")
    yield report.import_id
    set_gateway(None)


async def _verify_all() -> None:
    for phone in (ALIVE, DEAD_ONE, DEAD_TWO):
        await verify_account(phone)


@pytest.mark.asyncio
async def test_a_refusal_is_counted_as_one(delivery: int) -> None:
    await _verify_all()

    with session_scope() as session:
        status = scan_status(session, delivery)

    assert status["rejected"] == 2
    assert status["admitted"] == 1
    assert status["total"] == 3, "custody: every pair the delivery brought in"
    assert status["admitted"] + status["rejected"] == status["total"]


@pytest.mark.asyncio
async def test_the_refused_rows_are_still_rows(delivery: int) -> None:
    """The premise, checked rather than assumed: D69 keeps them, set aside under their fate."""
    await _verify_all()

    with session_scope() as session:
        dead = session.scalars(select(Account).where(Account.phone.in_([DEAD_ONE, DEAD_TWO]))).all()
        assert {account.availability for account in dead} == {Availability.QUARANTINED}
        assert {account.disposition for account in dead} == {AccountDisposition.DEAD}


@pytest.mark.asyncio
async def test_the_report_and_the_history_row_say_the_same_thing(delivery: int, client) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS)
    await _verify_all()

    scan = client.get(f"/api/v1/imports/{delivery}/scan", headers=HEADERS).json()
    [row] = [
        row
        for row in client.get("/api/v1/imports", headers=HEADERS).json()
        if row["id"] == delivery
    ]

    assert (scan["admitted"], scan["rejected"]) == (row["admitted"], row["refused"]) == (1, 2)


@pytest.mark.asyncio
async def test_a_number_set_aside_as_dead_by_hand_counts_where_the_history_counts_it(
    delivery: int,
) -> None:
    """The History's rule, not a new one: the fate is what is counted, whoever filed it."""
    with session_scope() as session:
        account = inventory.get_account(session, DEAD_ONE)
        inventory.set_availability(
            session,
            account,
            Availability.QUARANTINED,
            reason="marked dead by hand",
            disposition=AccountDisposition.DEAD,
            actor="operator",
        )

    with session_scope() as session:
        status = scan_status(session, delivery)

    assert status["rejected"] == 1
    assert status["admitted"] == 2


def test_the_verdict_no_longer_says_quarantine() -> None:
    """Since D69 a refused number is on Inventory under *Dead*; the words follow the rows."""
    source = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "web"
        / "src"
        / "features"
        / "imports"
        / "vocabulary.tsx"
    ).read_text(encoding="utf-8")
    verdict = source[source.index("export function verdictOf") :]
    verdict = verdict[: verdict.index("/* ====")]
    assert "in quarantine" not in verdict
    assert "Dead" in verdict
