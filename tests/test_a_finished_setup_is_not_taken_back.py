# ruff: noqa: F811 — see the import of `client` below
"""Once the guided setup has been finished on this installation, a lost connection does not
bring it back (D243).

Found by the review of the installed app's first run (2026-11-25, S8). The journey is drawn in
place of the shell until a Telegram account and a proxy account are both connected (D114,
D118), and the shell asked again every thirty seconds. So when the only Telegram account was
disconnected on Connects, or the health sweep found it signed out at Telegram's end, or the
proxy account was disconnected, the whole app — Inventory, a live run's console, an import's
progress — was replaced within half a minute by *Connect Telegram* or *Connect proxy*, with no
word on why. The owner met the same on the hosted copy (D197).

The setup is a first run. ``GET /onboarding`` now records the first moment it sees both
connections in (``setup_done_at``), and the screens keep the app open from then on
(``setupGate.ts``). A connection lost later is still each step's own fact, so the checklist and
the bell report it; it no longer takes the app away.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_an_import_keeps_each_files_own_proxy_account import _connect
from test_the_registrator_reset_timer_is_read_at_import import client  # noqa: F401

from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, SellerAccount, SettingRow
from app.server.services import onboarding, provider_accounts, proxy_provider

LOCAL = {"x-requested-with": "tg-sell"}
SELLER = "8801700000001"


@pytest.fixture(autouse=True)
def _forget():
    proxy_provider.reset()
    provider_accounts.reset()
    yield
    proxy_provider.reset()
    provider_accounts.reset()


@pytest.fixture
def ask(client: TestClient):
    """``GET /onboarding`` as a program with a read-only key: the body, and each step's ``done``."""
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=[]).token

    def get() -> tuple[dict, dict[str, bool]]:
        answer = client.get("/api/v1/onboarding", headers={**LOCAL, "x-api-key": token})
        assert answer.status_code == 200, answer.text
        body = answer.json()
        return body, {step["key"]: step["done"] for step in body["steps"]}

    return get


def _seller(*, authorized: bool) -> None:
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == SELLER))
        if row is None:
            session.add(
                SellerAccount(phone=SELLER, label="the operator's own", authorized=authorized)
            )
        else:
            row.authorized = authorized


def test_nothing_is_recorded_until_both_connections_are_in(ask):
    body, done = ask()
    assert body["setup_done_at"] is None

    _seller(authorized=True)
    body, done = ask()
    assert (done["seller"], done["proxy"]) == (True, False)
    assert body["setup_done_at"] is None, "half a setup is not a finished one"

    with session_scope() as session:
        assert session.get(SettingRow, onboarding.SETUP_DONE_KEY) is None


def test_the_moment_both_are_in_is_kept_whatever_is_lost_later(ask):
    _seller(authorized=True)
    _connect(kookeey=False, nodemaven=True)

    body, done = ask()
    finished = body["setup_done_at"]
    assert (done["seller"], done["proxy"]) == (True, True)
    assert finished, "the first answer with both in records the end of the setup"

    # The only Telegram account signed out — at Telegram's end, or disconnected on Connects.
    _seller(authorized=False)
    body, done = ask()
    assert done["seller"] is False, "the step still says what is true now, for the checklist"
    assert body["setup_done_at"] == finished, "and the setup stays finished"

    # The proxy account gone as well.
    proxy_provider.reset()
    body, done = ask()
    assert (done["seller"], done["proxy"]) == (False, False)
    assert body["setup_done_at"] == finished

    # Both back: the first record stands; it is not moved to now.
    _seller(authorized=True)
    _connect(kookeey=True, nodemaven=False)
    body, _done = ask()
    assert body["setup_done_at"] == finished


def test_a_record_another_request_made_first_stands(ask, monkeypatch):
    """Two answers at the same moment both see no record and both write one: the second write
    meets the first and keeps it, rather than failing the request."""
    _seller(authorized=True)
    _connect(kookeey=False, nodemaven=True)
    with session_scope() as session:
        session.add(
            SettingRow(
                key=onboarding.SETUP_DONE_KEY,
                value={"at": "2026-11-25T08:00:00.000Z"},
                updated_by="onboarding",
            )
        )

    # As if this request read before the other one wrote.
    real_get = onboarding.Session.get
    misses = {"left": 1}

    def get(self, entity, ident, *args, **kwargs):
        if entity is SettingRow and ident == onboarding.SETUP_DONE_KEY and misses["left"]:
            misses["left"] -= 1
            return None
        return real_get(self, entity, ident, *args, **kwargs)

    monkeypatch.setattr(onboarding.Session, "get", get)

    body, _done = ask()

    assert misses["left"] == 0, "the record was looked for, and missed once"
    assert body["setup_done_at"] == "2026-11-25T08:00:00.000Z"


@pytest.mark.parametrize("value", ["2026-11-25", {}, {"at": None}, []])
def test_a_record_that_lost_its_moment_still_counts(ask, value):
    """The screens wait on this answer on a PC (S11), so a record edited by hand must not turn it
    into an error. The row is the record: it counts, at the row's own time."""
    with session_scope() as session:
        session.add(SettingRow(key=onboarding.SETUP_DONE_KEY, value=value, updated_by="hand"))

    body, done = ask()

    assert (done["seller"], done["proxy"]) == (False, False)
    assert body["setup_done_at"], "finished, though nothing is connected now"


def _was_connected(action: str, when: str) -> None:
    with session_scope() as session:
        session.add(AuditEvent(action=action, actor="operator", at=datetime.fromisoformat(when)))


def test_a_setup_finished_before_there_was_a_record_is_found_in_the_audit_trail(ask):
    """An installation from before D243 whose Telegram account is signed out on the day it
    updates: nothing was on record, so the journey took its Inventory away."""
    _was_connected("proxy_provider.connected", "2026-10-08T10:00:00+00:00")
    _was_connected("seller.connected", "2026-09-01T10:00:00+00:00")
    _was_connected("proxy_provider.connected", "2026-11-02T10:00:00+00:00")
    _seller(authorized=False)

    body, done = ask()

    assert (done["seller"], done["proxy"]) == (False, False)
    assert body["setup_done_at"].startswith("2026-10-08T10:00"), "the day the second one came in"


def test_half_a_setup_in_the_audit_trail_is_not_a_finished_one(ask):
    _was_connected("seller.connected", "2026-09-01T10:00:00+00:00")
    assert ask()[0]["setup_done_at"] is None
