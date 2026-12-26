"""*Live runs* is one switch: on, a run may sell to the buyer and settle the sale.

There were two, side by side on every buyer's card: *Live runs*, and *Auto-settle* (**D53**). A run
needs both, so the second could only ever be a reason why the first did nothing, and the sell dialog
listed the two as two things to go and turn on. The owner, 2026-12-26: *"make one, combine and keep
one toggle button"*.

Turning it off stops new runs and nothing else. A number a run has already handed over is paid only
once it is signed out, so what lets a run do that stays as it was.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.api.routes.buyers import patch_buyer
from app.server.api.schemas import BuyerPatch
from app.server.domain.errors import ConflictError
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent
from app.server.schema import ensure_schema
from app.server.services import buyers
from app.server.services.run_queue import live_runs_must_be_on


@pytest.fixture
def session():
    ensure_schema()
    with session_scope() as opened:
        buyers.seed_buyers(opened)
        yield opened


def _press(session, key: str, on: bool):
    return patch_buyer(key, BuyerPatch(live_runs_enabled=on), session, "operator")


def test_turning_it_on_lets_a_run_sell_and_settle(session):
    buyer = buyers.get_buyer(session, "super_receiver")
    assert not buyers.sells_live(buyer)
    answer = _press(session, "super_receiver", True)
    assert answer.live_runs_enabled and answer.supports_automated_settlement
    assert buyers.sells_live(buyer)
    live_runs_must_be_on(buyer, dry_run=False)
    said = set(session.scalars(select(AuditEvent.action).where(AuditEvent.entity_id == buyer.key)))
    assert {"buyer.live_runs", "buyer.automated_settlement"} <= said, "both are in the history"


def test_turning_it_off_does_not_strand_a_number_already_handed_over(session):
    _press(session, "tglion", True)
    answer = _press(session, "tglion", False)
    assert answer.live_runs_enabled is False
    assert answer.supports_automated_settlement is True, "it is still signed out, and paid for"


@pytest.mark.parametrize(("live", "settles"), [(False, False), (True, False), (False, True)])
def test_anything_less_than_both_is_off_and_said_as_one_thing(session, live, settles):
    """A buyer left half on by the two old switches is off until somebody presses the one."""
    buyer = buyers.get_buyer(session, "tglion")
    buyer.live_runs_enabled, buyer.supports_automated_settlement = live, settles
    assert not buyers.sells_live(buyer)
    live_runs_must_be_on(buyer, dry_run=True)
    with pytest.raises(ConflictError, match="Live runs are off for TG-LioN"):
        live_runs_must_be_on(buyer, dry_run=False)


def test_a_buyer_with_nothing_to_send_is_not_half_turned_on(session):
    buyer = buyers.create_buyer(session, {"key": "plain", "bot_handle": "@a_plain_bot"})
    with pytest.raises(ConflictError, match="no selling script"):
        _press(session, "plain", True)
    assert not buyer.live_runs_enabled and not buyer.supports_automated_settlement


def test_no_sentence_sends_anybody_to_a_second_switch():
    import inspect

    from app.server.api.routes import selling as route
    from app.server.services import selling, settlement

    for module in (route, selling, settlement):
        source = inspect.getsource(module)
        assert "settle by hand" not in source, module.__name__
        assert "let runs settle it" not in source.lower(), module.__name__


def test_a_request_that_says_both_yes_and_no_is_refused(session):
    """Settling is the leave to sign accounts out: a *no* to it is never turned into a *yes*."""
    both = BuyerPatch(live_runs_enabled=True, supports_automated_settlement=False)
    with pytest.raises(ConflictError, match="settle"):
        patch_buyer("super_receiver", both, session, "operator")
    buyer = buyers.get_buyer(session, "super_receiver")
    assert not buyer.live_runs_enabled and not buyer.supports_automated_settlement
