"""The registrator console's per-account buttons, over the numbers an operator ticked.

Three of the four already existed here for **one** account — *Change proxy* and *Clear all
data* through their own routes, *Sign out other devices* through the hand-sale service — and
each was a menu opened once per number when a batch of twelve had already been selected. They
now answer over a selection through the same `/accounts/bulk` door the fates and the holds go
through.

What these tests hold:

* **the same service, not a second implementation** — a bulk clear queues the pass
  `scrubbing.queue` queues, a bulk exit writes the row `proxies.assign_to_account` writes and
  queues the verification that proves it, a bulk device sign-out queues the task the drawer's
  own button queues;
* **one refusal is one refusal** — a sold or in-flight account comes back named under
  ``skipped`` and every other number in the batch still goes;
* **a malformed line is a bad request, not a row of identical skips** — nothing is written for
  anybody, and a `set_exit` with no line at all is refused at the door rather than read as
  *clear every selected account's exit*;
* **the batch is not the cheap way in** — signing other devices out is gated on *Sell* one
  account at a time, so it is gated on *Sell* twelve at a time;
* **there is no bulk sign-out**. Here a sign-out **is** the sale: settlement is the one door,
  for an account a confirmation token names, after the sale row is written (**B7**, **I3**).
  The action does not exist and this says so, so that adding it has to be deliberate.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Proxy, Task
from app.server.services import inventory
from app.server.services.importing import Importer
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
BASE = "http://127.0.0.1:8765"
PHONES = ["5356672616", "34643850914", "963992400915"]

TEST_OWNER_PASSWORD = "Keeper-Pass-2026-x1"
TEST_STOCK_PASSWORD = "Keeper-Warehouse-2026-x9"


@pytest.fixture()
def ticked(client: TestClient, tmp_path: Path) -> TestClient:
    """Three imported, sellable accounts and an unlocked client — a selection to act on."""
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    source = tmp_path / "delivery"
    for phone in PHONES:
        make_pair(source, phone)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        for phone in PHONES:
            account = session.scalar(select(Account).where(Account.phone == phone))
            assert account is not None
            account.availability = Availability.SELLABLE
            account.liveness = Liveness.ALIVE
    return client


def _bulk(client: TestClient, **body) -> object:
    return client.post("/api/v1/accounts/bulk", json=body, headers=CSRF)


def _tasks(kind: str) -> list[str]:
    """Which numbers have a task of this kind waiting for the worker."""
    with session_scope() as session:
        rows = session.scalars(select(Task).where(Task.kind == kind)).all()
        return sorted(row.payload["phone"] for row in rows)


def _set_availability(phone: str, availability: Availability) -> None:
    with session_scope() as session:
        inventory.get_account(session, phone).availability = availability


def _exits() -> dict[str, int | None]:
    """What each account dials through now. An import already gives them one — from the
    sidecar beside the session pair — so *unchanged* is the assertion, not *empty*."""
    with session_scope() as session:
        return {phone: inventory.get_account(session, phone).proxy_id for phone in PHONES}


# --------------------------------------------------------------------- change proxy


def test_one_typed_line_points_every_ticked_account_at_it_and_proves_it(ticked) -> None:
    """The row each account dials through, and the verification that says it works.

    They share one exit row rather than getting three copies of it: `get_or_create` matches
    on the configuration, so the same line typed for twelve numbers is one `Proxy`.
    """
    response = _bulk(
        ticked,
        action="set_exit",
        phones=PHONES,
        line="gate.example.net:1080:user:pass",
        kind="socks5",
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"action": "set_exit", "changed": 3, "skipped": []}

    with session_scope() as session:
        proxy_ids = set()
        for phone in PHONES:
            account = inventory.get_account(session, phone)
            assert account.proxy_id is not None
            proxy_ids.add(account.proxy_id)
        assert len(proxy_ids) == 1, "one line is one exit row, not one per account"
        row = session.get(Proxy, proxy_ids.pop())
        assert row is not None
        assert (row.kind, row.host, row.port) == ("socks5", "gate.example.net", 1080)
        # The password is stored the way every other exit's is: encrypted, never in the clear.
        assert row.password_enc is not None and b"pass" not in row.password_enc

    # A proved sign-in is the only thing that says an exit works for *this* account (B3), so
    # every one of them is queued for one.
    assert _tasks("verify_account") == sorted(PHONES)


def test_a_line_that_is_not_an_exit_changes_nothing_for_anybody(ticked) -> None:
    """Parsed once, before a single account is touched — one 422, not three skips."""
    before, tasks_before = _exits(), _tasks("verify_account")
    response = _bulk(ticked, action="set_exit", phones=PHONES, line="gate.example.net:notaport")
    assert response.status_code == 422, response.text
    assert _exits() == before
    assert _tasks("verify_account") == tasks_before


def test_an_empty_box_is_not_an_instruction_to_clear_every_exit(ticked) -> None:
    """The other console reads a blank line as *remove the proxy*. Over a selection that is
    twelve accounts dialled from this machine's own address, one keystroke from *save*."""
    before = _exits()
    assert _bulk(ticked, action="set_exit", phones=PHONES).status_code == 422
    assert _bulk(ticked, action="set_exit", phones=PHONES, line="   ").status_code == 422
    assert _exits() == before


def test_a_line_is_only_read_by_the_action_that_asks_for_one(ticked) -> None:
    """A `line` sent with `hold` is a request that means two things; it is refused rather than
    quietly ignored."""
    assert (
        _bulk(ticked, action="hold", phones=PHONES, line="gate.example.net:1080").status_code == 422
    )


def test_a_sold_account_is_named_and_the_rest_are_still_pointed(ticked) -> None:
    was = _exits()[PHONES[0]]
    _set_availability(PHONES[0], Availability.SOLD)
    response = _bulk(ticked, action="set_exit", phones=PHONES, line="gate.example.net:1080")
    body = response.json()
    assert body["changed"] == 2
    assert [skip["phone"] for skip in body["skipped"]] == [PHONES[0]]
    assert "sold" in body["skipped"][0]["reason"].lower()
    # The refused one still dials what it dialled before; the other two moved.
    after = _exits()
    assert after[PHONES[0]] == was
    assert after[PHONES[1]] == after[PHONES[2]] != was


# ------------------------------------------------------------------- clear all data


def test_clearing_a_selection_queues_one_pass_for_each_account(ticked) -> None:
    response = _bulk(ticked, action="scrub", phones=PHONES)
    assert response.status_code == 200, response.text
    assert response.json() == {"action": "scrub", "changed": 3, "skipped": []}
    assert _tasks("scrub_account") == sorted(PHONES)


def test_a_clear_refuses_the_accounts_a_clear_must_never_touch_and_keeps_going(ticked) -> None:
    """A sold account is not ours to clear; an `offered` one is mid-conversation with a buyer.
    Neither is a reason to abandon the third number (**B23**)."""
    _set_availability(PHONES[0], Availability.SOLD)
    _set_availability(PHONES[1], Availability.OFFERED)
    body = _bulk(ticked, action="scrub", phones=PHONES).json()
    assert body["changed"] == 1
    assert sorted(skip["phone"] for skip in body["skipped"]) == sorted(PHONES[:2])
    reasons = " ".join(skip["reason"].lower() for skip in body["skipped"])
    assert "sold" in reasons and "offered" in reasons
    assert _tasks("scrub_account") == [PHONES[2]]


def test_a_number_that_is_not_here_is_a_skip_not_a_dead_batch(ticked) -> None:
    body = _bulk(ticked, action="scrub", phones=[*PHONES, "10000000009"]).json()
    assert body["changed"] == 3
    assert [skip["phone"] for skip in body["skipped"]] == ["10000000009"]


# ------------------------------------------------------------ sign out other devices


def test_signing_the_other_devices_out_queues_the_drawers_own_task_for_each(ticked) -> None:
    response = _bulk(ticked, action="end_sessions", phones=PHONES)
    assert response.status_code == 200, response.text
    assert response.json() == {"action": "end_sessions", "changed": 3, "skipped": []}
    assert _tasks("end_other_sessions") == sorted(PHONES)


def test_a_sold_account_has_no_other_devices_to_sign_out(ticked) -> None:
    _set_availability(PHONES[0], Availability.SOLD)
    body = _bulk(ticked, action="end_sessions", phones=PHONES).json()
    assert body["changed"] == 2
    assert [skip["phone"] for skip in body["skipped"]] == [PHONES[0]]
    assert _tasks("end_other_sessions") == sorted(PHONES[1:])


def test_the_batch_is_not_the_cheap_way_past_the_selling_key(client: TestClient) -> None:
    """One account at a time this needs *Sell*. Twelve at a time it needs *Sell*.

    `/accounts/bulk` is gated on *Change stock*, and stock is exactly what a person with that
    key and not the other is trusted with: holding, releasing, re-proxying, setting a fate.
    Reaching into an account's Telegram sessions is the selling key's, and doing it to a
    selection must not be the way round that.
    """
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    claimed = client.post(
        "/api/v1/auth/claim",
        json={
            "username": "owner",
            "email": "owner@example.com",
            "phone": "+44 7911 123456",
            "password": TEST_OWNER_PASSWORD,
        },
        headers=CSRF,
    )
    assert claimed.status_code == 200, claimed.text
    created = client.post(
        "/api/v1/users",
        json={
            "username": "stock",
            "email": "stock@example.com",
            "password": TEST_STOCK_PASSWORD,
            "role": "member",
            "must_change_password": False,
            "extra_permissions": ["inventory.write"],
        },
        headers=CSRF,
    )
    assert created.status_code == 201, created.text

    stock = TestClient(client.app, base_url=BASE)
    signed_in = stock.post(
        "/api/v1/auth/login",
        json={"identifier": "stock", "password": TEST_STOCK_PASSWORD},
        headers=CSRF,
    )
    assert signed_in.status_code == 200, signed_in.text

    # The key they hold reaches the actions it names…
    assert _bulk(stock, action="hold", phones=["10000000009"]).status_code == 200
    # …and stops at the one it does not.
    refused = _bulk(stock, action="end_sessions", phones=["10000000009"])
    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "auth.forbidden"
    assert "Sell" in refused.json()["detail"]


# ------------------------------------------------------------------ the fourth button


@pytest.mark.parametrize("action", ["sign_out", "log_out", "settle", "sell"])
def test_there_is_no_bulk_sign_out(ticked, action: str) -> None:
    """The console's fourth button has no batch form, and this is the test that keeps it that
    way. A credential is destroyed by exactly one thing — settlement, for an account named in
    a confirmation token, after the sale row is written (**B7**, **I3**) — so a bulk verb that
    revoked twelve of them would be a second door to the only one-way door in the app."""
    assert _bulk(ticked, action=action, phones=PHONES).status_code == 422
