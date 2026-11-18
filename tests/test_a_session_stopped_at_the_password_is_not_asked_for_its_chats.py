"""A session Telegram stopped **at** the password step is never asked to list its chats.

Import 3 on the operator's own machine (2026-11-03, `F:\\SABA MoBeLa V0.1\\sessions\\2fa`):
377 pairs, of which 310 were sessions the registrator had saved at the cloud-password wall and
never signed in (§240). Verification answered `needs_2fa` for them — the *sign-in* shape of a
cloud password, which `OUTCOME_MAP` quite correctly maps to `(ALIVE, LOCKED_2FA)` because the
number is alive, it is only the password that is missing.

The conversation scan then read that `liveness == "alive"` and queued itself for every one of
them. `GetDialogsRequest` on a session that never finished signing in cannot work, and it
did not: **292 scans queued, 164 already failed**, every one with the identical sentence —

    Two-steps verification is enabled and a password is required (caused by GetDialogsRequest)

— each with `max_attempts = 3`, and all of them in the **verify lane**, which is the same
width-4 lane every real proof of stock has to pass through. Up to 876 dials through paid exits
that cannot succeed, crowding out the dials that can.

The handler's comment argued the case for scanning a cloud-password account, and for an
ordinary one it is right: a number that is *signed in* and merely has two-step enabled lists
its chats perfectly well. That account verifies `ALIVE`. The one that cannot is the one whose
sign-in **stopped** at the password, and `NEEDS_2FA` is precisely that shape.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Task


@dataclass(frozen=True, slots=True)
class _Report:
    """The fields ``_verify_account`` reads off a verification report."""

    phone: str
    outcome: str
    liveness: str
    availability: str
    detail: str = ""
    retry_after_s: int | None = None
    rejected: bool = False
    disposition: str = ""


@pytest.fixture(autouse=True)
def _schema():
    """The throwaway data dir conftest hands out is empty; give it this app's tables."""
    from app.server.schema import ensure_schema

    ensure_schema()
    yield


def _seed(phone: str, *, wall: bool) -> int:
    with session_scope() as session:
        account = Account(
            phone=phone,
            vault_path=f"accounts/{phone}",
            availability=Availability.LOCKED_2FA if wall else Availability.SELLABLE,
            liveness=Liveness.ALIVE,
            api_id=12345,
            api_hash_enc=b"sealed",
            twofa_wall=wall,
            twofa_present=wall,
        )
        session.add(account)
        session.flush()
        return int(account.id)


def _scans_for(account_id: int) -> list[Task]:
    with session_scope() as session:
        return list(
            session.scalars(
                select(Task).where(Task.kind == "conversation_scan", Task.account_id == account_id)
            )
        )


async def _run_verify(monkeypatch, report: _Report) -> None:
    """Drive the real ``verify_account`` task handler with a stubbed dial."""
    from app.server import worker
    from app.server.services import verification

    async def _fake_verify(
        phone: str, *, owner: str | None = None, afterwards: dict | None = None
    ) -> _Report:
        # ``afterwards`` is what the handler will do once the account has answered; the dial
        # only uses it when it meets a wait Telegram named (2026-11-18), and none does here.
        return report

    monkeypatch.setattr(verification, "verify_account", _fake_verify)
    await worker._verify_account({"phone": report.phone, "scan_conversations": True})


@pytest.mark.asyncio
async def test_a_wall_session_is_not_queued_for_a_chat_scan(monkeypatch) -> None:
    """`needs_2fa` is a sign-in that stopped; its chats cannot be read, so none are asked for."""
    phone = "5215550000911"
    account_id = _seed(phone, wall=True)

    await _run_verify(
        monkeypatch,
        _Report(
            phone=phone,
            outcome="needs_2fa",
            # The honest answer, and the reason the old guard let this through: the *number*
            # is alive. Only the session is unfinished.
            liveness=Liveness.ALIVE.value,
            availability=Availability.LOCKED_2FA.value,
        ),
    )

    assert _scans_for(account_id) == [], (
        "a session stopped at the password step was queued for a chat scan it can only fail"
    )


@pytest.mark.asyncio
async def test_an_account_that_really_signed_in_is_still_scanned(monkeypatch) -> None:
    """The guard narrows one outcome and nothing else: a live sign-in is scanned as before."""
    phone = "5215550000912"
    account_id = _seed(phone, wall=False)

    await _run_verify(
        monkeypatch,
        _Report(
            phone=phone,
            outcome="alive",
            liveness=Liveness.ALIVE.value,
            availability=Availability.SELLABLE.value,
        ),
    )

    assert len(_scans_for(account_id)) == 1, "a proved sign-in must still have its chats read"


@pytest.mark.asyncio
async def test_a_dead_session_is_still_not_scanned(monkeypatch) -> None:
    """The outcome that was already excluded stays excluded."""
    phone = "5215550000913"
    account_id = _seed(phone, wall=False)

    await _run_verify(
        monkeypatch,
        _Report(
            phone=phone,
            outcome="dead",
            liveness=Liveness.DEAD.value,
            availability=Availability.QUARANTINED.value,
            rejected=True,
            disposition="dead",
        ),
    )

    assert _scans_for(account_id) == []
