"""The door refusing the same way twice running stops the run.

A `SettlementRefused` after the hand-over was recorded on the offer and the run went on to the
next number. One refusal is that number's story. The same refusal twice running is the vault
directory gone read-only, or the exit every sign-out leaves through having died — and every
further number is handed over, acknowledged, and left live in the buyer's hands, unpaid. A run
over 300 numbers walked all 300 into that. It now stops on the second, with the code in its
reason, beside the two-errors and twenty-faults rules.

Driven through the real `run_offers` rig, with only the door itself stubbed to refuse.
"""

from __future__ import annotations

import pytest
from test_run_offers_end_to_end import _run, _seed, tglion_receipt
from test_run_offers_end_to_end import env as _run_rig

from app.server.services import settlement

#: The end-to-end rig, registered here under the name the tests take it by: pytest collects
#: fixtures from a module's attributes, and the import alone is not an attribute named `env`.
env = _run_rig

PHONES = ["526862462271", "526862462272", "526862462273", "526862462274"]


def _refusing(code: str):
    async def settle(offer_id: int, *, actor: str = "worker", lease_owner: str | None = None):
        raise settlement.SettlementRefused(f"refused {offer_id}", code=code)

    return settle


@pytest.mark.asyncio
async def test_the_same_refusal_twice_running_stops_the_run(env, monkeypatch):
    token = _seed(env, scripts={phone: [tglion_receipt(phone)] for phone in PHONES})
    monkeypatch.setattr(settlement, "settle", _refusing("settlement.logout_failed"))

    outcome = await _run(env, token, PHONES)

    assert outcome.stop_reason == "settlement"
    assert len(outcome.offers) == 2, [offer.detail for offer in outcome.offers]
    assert all(offer.settlement_refused == "settlement.logout_failed" for offer in outcome.offers)


@pytest.mark.asyncio
async def test_two_different_refusals_are_two_numbers_stories(env, monkeypatch):
    token = _seed(env, scripts={phone: [tglion_receipt(phone)] for phone in PHONES[:3]})
    codes = iter(
        ["settlement.account_in_use", "settlement.logout_failed", "settlement.account_in_use"]
    )

    async def settle(offer_id: int, *, actor: str = "worker", lease_owner: str | None = None):
        raise settlement.SettlementRefused(f"refused {offer_id}", code=next(codes))

    monkeypatch.setattr(settlement, "settle", settle)

    outcome = await _run(env, token, PHONES[:3])

    assert outcome.stop_reason != "settlement"
    assert len(outcome.offers) == 3
