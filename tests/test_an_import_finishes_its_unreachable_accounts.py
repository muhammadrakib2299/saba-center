"""An import finishes the job: an unreachable account gets a fresh exit and is asked again.

``unreachable`` is a fact about the *network*, not the account (**D41**) — the exit did not carry
a sign-in to Telegram. Left at that, the account sat for ever as an unexplained "awaiting proof",
and it took an operator noticing and clicking to resolve it. The import now gives it a new exit IP
in its own country and re-dials it (**D43**), and whatever Telegram answers *that* time becomes
its status.

The cases below are the ones that actually happen — including the three that must never happen:
an unreachable account recorded as **dead**, an account left unresolved with no second attempt,
and a retry that creates a **second row**.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import proxies as proxy_service
from app.server.services.importing import Importer, scan_status, schedule_scan
from app.server.worker import run_once
from tests.conftest import make_pair

PHONE = "34600333214"
#: A kookeey sidecar, so a fresh session applies — Spain, session 40343079.
KOOKEEY = [2, "gate.kookeey.info", 1000, True, "8851089-testname", "KOOKEEY_AUTHPWD-ES-40343079"]


@pytest.fixture()
def imported(data_dir: Path, tmp_path: Path, monkeypatch):
    """One kookeey account, imported, with the import's own health scan queued."""
    fake = FakeGateway()
    set_gateway(fake)
    # Every fresh exit probes reachable, so the retry's outcome is Telegram's answer and not
    # the provider's — which is what these cases are about.
    monkeypatch.setattr(
        proxy_service,
        "probe_many",
        lambda candidates, **kw: {
            c.identity: proxy_service.ProxyProbe(True, "reachable", "ok", 300) for c in candidates
        },
    )
    source = tmp_path / "delivery"
    make_pair(source, PHONE, proxy=KOOKEEY)
    import_id = Importer().run(source, verify_after=False, check_proxies=False).import_id
    with session_scope() as session:
        schedule_scan(session, import_id, verify=True, proxies=False)
    yield fake, import_id
    set_gateway(None)


def _drain(limit: int = 12) -> int:
    """Run the worker until the queue is empty. Returns how many tasks ran."""
    ran = 0
    for _ in range(limit):
        if not run_once():
            break
        ran += 1
    return ran


def _account() -> Account | None:
    with session_scope() as session:
        return session.scalar(select(Account).where(Account.phone == PHONE))


def _rows() -> int:
    with session_scope() as session:
        return session.scalar(select(func.count(Account.id))) or 0


# --------------------------------------------------------- A · straight through


def test_alive_on_the_first_pass_is_sellable(imported) -> None:
    fake, _ = imported
    fake.set_account(PHONE, outcome=VerifyOutcome.ALIVE)

    _drain()

    account = _account()
    assert account.availability is Availability.SELLABLE
    assert account.liveness is Liveness.ALIVE


# ------------------------------------------------------------------- B · dead


def test_dead_on_the_first_pass_is_set_aside_not_deleted(imported) -> None:
    """**D69**, which reverses half of **D41**.

    D41 deleted the row, and the counting problem it fixed was real — 31 of 50 accounts on the
    operator's laptop were revoked sessions every screen counted as stock. It went one step too
    far: a deleted row left the number visible only as a *filename*, so the app grew a second
    screen answering the same question as the Dead tab beside it.

    The row stays now, `quarantined` with `disposition = dead`, which is outside every sellable
    count and every run's pre-flight — so nothing D41 fixed comes back. This test asserted the
    deletion until 2026-09-10 and went red at the commit that changed it (`47c9471`), two
    commits before anyone read it.
    """
    fake, _ = imported
    fake.set_account(PHONE, outcome=VerifyOutcome.DEAD)

    _drain()

    account = _account()
    assert account is not None, "a refused number is a number, not two filenames"
    assert account.availability is Availability.QUARANTINED, "and it is out of the sellable pool"
    assert account.liveness is Liveness.DEAD
    assert account.disposition is not None and account.disposition.value == "dead"
    assert _rows() == 1


# ------------------------------------ C · unreachable, then alive on a new exit


def test_unreachable_then_alive_becomes_sellable(imported) -> None:
    fake, _ = imported
    fake.set_account(PHONE, outcome=VerifyOutcome.UNREACHABLE)

    run_once()  # the import's proof: unreachable, and it queues the re-proxy itself

    waiting = _account()
    assert waiting.availability is Availability.UNVERIFIED, "never demoted on a network answer"
    assert waiting.verify_result == "unreachable"
    before = waiting.proxy_id

    # The second pass, through a working exit.
    fake.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    assert _drain() >= 1, "the import queued the retry without being asked"

    account = _account()
    assert account.availability is Availability.SELLABLE
    assert account.liveness is Liveness.ALIVE
    assert account.proxy_id != before, "it was actually moved onto a different exit"


# ------------------------------------- D · unreachable, then dead on a new exit


def test_unreachable_then_dead_is_recorded_as_dead(imported) -> None:
    """The retry's answer is the account's answer — including when it is a refusal."""
    fake, _ = imported
    fake.set_account(PHONE, outcome=VerifyOutcome.UNREACHABLE)
    run_once()

    assert _account().availability is Availability.UNVERIFIED, "not dead yet — nothing proved it"

    fake.set_account(PHONE, outcome=VerifyOutcome.DEAD)
    _drain()

    account = _account()
    assert account is not None, "the row is kept and set aside (**D69**), not deleted"
    assert account.availability is Availability.QUARANTINED
    assert account.liveness is Liveness.DEAD, "now Telegram has answered, and it is a verdict"


# ------------------------------------------------------- E · unreachable twice


def test_unreachable_twice_stays_unresolved_and_is_never_dead(imported) -> None:
    """The one that matters most: two network failures are still not a verdict."""
    fake, _ = imported
    fake.set_account(PHONE, outcome=VerifyOutcome.UNREACHABLE)

    _drain()  # the proof, then the re-proxy — both come back unreachable

    account = _account()
    assert account is not None, "still in inventory; nothing was removed"
    assert account.availability is Availability.UNVERIFIED
    assert account.liveness is not Liveness.DEAD, "unreachable is not dead"
    assert account.verify_result == "unreachable", "and it stays retryable"


# --------------------------------------------------------------- F · no dupes


def test_the_retry_never_creates_a_second_row(imported) -> None:
    fake, _ = imported
    fake.set_account(PHONE, outcome=VerifyOutcome.UNREACHABLE)
    run_once()
    fake.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    _drain()

    assert _rows() == 1, "the same account was updated, never duplicated"


def test_the_retry_is_bounded_to_one_attempt(imported) -> None:
    """A re-proxy calls verification directly, so its own result cannot queue another —
    otherwise a dead country pool would become a retry storm."""
    fake, _ = imported
    fake.set_account(PHONE, outcome=VerifyOutcome.UNREACHABLE)

    _drain()
    settled = _drain()

    assert settled == 0, "the queue is empty; nothing re-queued itself"


# ------------------------------------------------- the report says what is happening


def test_the_report_calls_a_retry_a_retry_not_a_result(imported) -> None:
    """While the second pass is queued the account is neither 'checked' nor 'waiting' — it is
    being re-dialled, and the scan is not finished."""
    fake, import_id = imported
    fake.set_account(PHONE, outcome=VerifyOutcome.UNREACHABLE)

    run_once()  # leaves the re-proxy queued

    with session_scope() as session:
        status = scan_status(session, import_id)

    assert status["retrying"] == 1
    assert status["outcomes"].get("retrying") == 1
    assert status["outcomes"].get("unreachable") is None, "the verdict is being superseded"
    assert status["done"] is False, "a scan with a retry in flight is not finished"
