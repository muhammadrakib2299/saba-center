# ruff: noqa: F811 — see the import of `env` below
"""A run shuts the safety windows it opened, and no one else's.

Found by the 2026-11-18 read of the run, server side (`bugs.md`, H). Safe mode stays on and
each sign-out goes through inside a window opened for that one number (**D48**). A run opens
one around each of its numbers and shuts it when the number's turn is over — and again, for
every number it was confirmed for, when the run ends. `safety.relock` removed the window
*whoever had opened it*. So a number sold by hand while a run was going, its sign-out recorded
and queued with a window of its own (`manual_sales.record`), had that window shut by the run at
the number's turn or at the run's end, and the queued sign-out met safe mode.
"""

from __future__ import annotations

import asyncio

from test_run_offers_end_to_end import (
    SELLER,
    _seed,
    env,  # noqa: F401
    tglion_receipt,
)

from app.server.services import manual_sales, safety, selling

P = "526862462272"


def test_a_hand_sales_window_outlives_a_run_over_the_same_number(env, monkeypatch):
    token = _seed(env, scripts={P: [tglion_receipt(P)]})
    real = selling._offer_one
    opened: list[str] = []

    async def sold_by_hand_first(*args, **kwargs):
        # While the run is on its way to P, the operator sells P by hand and records it with
        # its sign-out: the reservation, and the window `manual_sales.record` opens.
        with env["sf"]() as session:
            manual_sales.start(session, P, "tglion", actor="test")
            session.commit()
        safety.defuse(P)
        opened.append(P)
        return await real(*args, **kwargs)

    monkeypatch.setattr(selling, "_offer_one", sold_by_hand_first)
    asyncio.run(
        selling.run_offers(
            buyer_key="tglion",
            phones=[P],
            dry_run=False,
            seller_phone=SELLER,
            actor="test",
            confirm_token=token,
        )
    )

    assert opened == [P], "the run never reached the number"
    # What the hand-sale lost: its window, and with it the sign-out it had queued.
    assert not safety.active(P), "the run shut a window it had not opened"


def test_a_run_still_shuts_its_own(env):
    """The other half: every window the run opened is shut behind it."""
    token = _seed(env, scripts={P: [tglion_receipt(P)]})
    asyncio.run(
        selling.run_offers(
            buyer_key="tglion",
            phones=[P],
            dry_run=False,
            seller_phone=SELLER,
            actor="test",
            confirm_token=token,
        )
    )

    assert safety.active(P)


def test_the_door_shuts_every_window_when_it_is_done(monkeypatch):
    """A sign-out that has happened, or failed, shuts the number's windows whoever opened
    them: the door's own rule, unchanged (`settlement`)."""
    monkeypatch.setattr("app.server.services.app_settings.safe_mode", lambda: True)
    safety.defuse(P)
    safety.defuse(P, seconds=60, owner="run:7")
    try:
        safety.relock(P)
        assert safety.active(P)
    finally:
        safety.reset()


def test_a_window_closes_only_for_its_owner(monkeypatch):
    monkeypatch.setattr("app.server.services.app_settings.safe_mode", lambda: True)
    safety.defuse(P)
    safety.defuse(P, seconds=60, owner="run:7")
    try:
        safety.relock(P, owner="run:7")
        assert not safety.active(P), "the person's window went with the run's"
        safety.relock(P, owner="person")
        assert safety.active(P)
    finally:
        safety.reset()
