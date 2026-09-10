"""The four per-account actions the registrator's own console has had all along.

The operator's other tool — the registrator this app takes delivery from — opens one account in
a modal with three tabs and four buttons: *Change proxy*, *Sign out other devices*, *Clear all
data*, *Sign out*. Two of the four existed here (the devices, and the sale's sign-out through
settlement) and two did not, so before every hand sale the operator left this app, cleared the
number in the other console, and came back to a drawer describing a profile Telegram no longer
had.

These tests hold the two that were missing, and the line between them and a sale:

* an exit typed by hand is parsed, stored and *proved* — a malformed line is refused with the
  shape it should have had, and nothing is written;
* clearing an account strips the profile at Telegram and **keeps the credential**: the account
  is still signed in, still sellable, and the row stops describing what Telegram deleted;
* a step Telegram refuses is reported rather than abandoning the pass;
* a sold or in-flight account is refused outright — a clear is inventory maintenance, never a
  step in a sale (**B7**, **I3**).
"""

from __future__ import annotations

import pytest

from app.server.domain.errors import ValidationError
from app.server.domain.states import AccountEventKind, Availability
from app.server.infra.db import session_scope
from app.server.infra.models import AccountEvent, Proxy
from app.server.services import inventory, proxies, scrubbing
from tests.conftest import SELL_PHONE

HEADERS = {"X-Requested-With": "tg-sell"}


def _unlock(client) -> None:
    from tests.conftest import TEST_PASSPHRASE

    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text


# --------------------------------------------------------------------- the exit line


@pytest.mark.parametrize(
    "line,expected",
    [
        ("gate.example.net:1080", ("gate.example.net", 1080, None, None)),
        (" gate.example.net : 1080 ", ("gate.example.net", 1080, None, None)),
        ("gate.example.net:1080:user:pass", ("gate.example.net", 1080, "user", "pass")),
    ],
)
def test_a_provider_line_is_read_the_way_it_is_published(line, expected):
    value = proxies.parse_line(line, kind="socks5")
    assert (value.host, value.port, value.username, value.password) == expected
    assert value.kind == "socks5"


@pytest.mark.parametrize(
    "line",
    [
        "",
        "gate.example.net",
        "gate.example.net:notaport",
        "gate.example.net:0",
        "gate.example.net:1080:user",
        "gate.example.net:1080:user:pass:extra",
    ],
)
def test_a_line_that_is_not_an_exit_is_refused_rather_than_stored(line):
    """An exit assembled out of a typo is an account that stops signing in for no visible
    reason. The refusal names the shape it should have had."""
    with pytest.raises(ValidationError):
        proxies.parse_line(line, kind="socks5")


def test_a_transport_this_app_cannot_dial_is_refused():
    with pytest.raises(ValidationError):
        proxies.parse_line("gate.example.net:1080", kind="wireguard")


def test_an_exit_typed_by_hand_is_stored_and_proved(client, selling_world):
    """The account points at the operator's line, and a verification is queued to prove it."""
    _unlock(client)
    response = client.post(
        f"/api/v1/accounts/{SELL_PHONE}/exit",
        json={"line": "gate.example.net:1080:user:pass", "kind": "socks5"},
        headers=HEADERS,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["proxy"]["host"] == "gate.example.net"
    assert body["proxy"]["port"] == 1080
    assert body["proxy"]["has_credentials"] is True
    assert body["verify_task_id"] is not None

    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        row = session.get(Proxy, account.proxy_id)
        assert row is not None
        assert (row.kind, row.host, row.port) == ("socks5", "gate.example.net", 1080)
        # The password is stored the way every other exit's is: encrypted, never in the clear.
        assert row.password_enc is not None
        assert b"pass" not in row.password_enc


def test_clearing_the_exit_says_what_it_costs(client, selling_world):
    _unlock(client)
    client.post(
        f"/api/v1/accounts/{SELL_PHONE}/exit",
        json={"line": "gate.example.net:1080"},
        headers=HEADERS,
    )
    response = client.delete(f"/api/v1/accounts/{SELL_PHONE}/exit", headers=HEADERS)
    assert response.status_code == 200, response.text
    assert response.json()["proxy"] is None
    assert "own address" in response.json()["detail"]
    with session_scope() as session:
        assert inventory.get_account(session, SELL_PHONE).proxy_id is None


def test_a_bad_line_changes_nothing(client, selling_world):
    _unlock(client)
    with session_scope() as session:
        before = inventory.get_account(session, SELL_PHONE).proxy_id
    response = client.post(
        f"/api/v1/accounts/{SELL_PHONE}/exit",
        json={"line": "gate.example.net:notaport"},
        headers=HEADERS,
    )
    assert response.status_code == 422, response.text
    with session_scope() as session:
        assert inventory.get_account(session, SELL_PHONE).proxy_id == before


# --------------------------------------------------------------------- clear all data


@pytest.mark.asyncio
async def test_clearing_an_account_keeps_the_credential(selling_world):
    """The whole promise: the profile is gone at Telegram and the account is still ours."""
    fake = selling_world
    state = fake.set_account(
        SELL_PHONE,
        first_name="Rakib",
        last_name="Islam",
        username="rakib_1990",
        photo=b"jpeg",
        dialogs={"private": 4, "groups": 2, "channels": 1},
        other_authorizations=["Xiaomi Pad 5 / Telegram Android / 1.2.3.4"],
    )

    # What a verification would have left on the row: the counts the drawer draws.
    with session_scope() as session:
        row = inventory.get_account(session, SELL_PHONE)
        row.dialogs = {"private": 4, "groups": 2, "channels": 1}
        row.username = "rakib_1990"
        row.last_name = "Islam"
        row.has_photo = True

    result = await scrubbing.scrub_account(SELL_PHONE, actor="operator")

    assert result["ok"] is True
    assert result["still_signed_in"] is True
    # Nothing signed the account out, and nothing tried to.
    assert ("log_out", SELL_PHONE) not in fake.calls
    # The account itself looks new, and the first name survived: Telegram refuses an empty one.
    assert state.username == ""
    assert state.last_name == ""
    assert state.first_name == "Rakib"
    assert state.photo is None
    assert result["chats_cleared"] == 4
    assert result["chats_left"] == 3
    assert result["sessions_ended"] == 1

    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        # Still exactly as sellable as it was — a clear is not a sale and not a fate.
        assert account.availability is Availability.SELLABLE
        assert account.scrubbed_at is not None
        # The row stops describing a profile Telegram no longer has.
        assert account.username == ""
        assert account.last_name == ""
        assert account.has_photo is False
        assert set((account.dialogs or {}).values()) == {0}
        assert account.other_sessions == 0
        event = session.scalars(
            AccountEvent.__table__.select().where(AccountEvent.kind == AccountEventKind.SCRUBBED)
        ).first()
        assert event is not None


@pytest.mark.asyncio
async def test_a_step_telegram_refuses_does_not_abandon_the_others(selling_world):
    """Eight unrelated calls; one refusal is one refusal, named, not a lost pass."""
    fake = selling_world
    state = fake.set_account(
        SELL_PHONE,
        username="rakib_1990",
        last_name="Islam",
        photo=b"jpeg",
        scrub_fails="username",
    )
    with session_scope() as session:
        row = inventory.get_account(session, SELL_PHONE)
        row.username = "rakib_1990"
        row.last_name = "Islam"

    result = await scrubbing.scrub_account(SELL_PHONE, actor="operator")

    assert result["ok"] is False
    assert result["failed"] == ["username"]
    # The username Telegram would not release is still on the account *and* still on the row:
    # a column cleared on the strength of a step that failed is a lie about Telegram.
    assert state.username == "rakib_1990"
    assert state.last_name == ""
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        assert account.username == "rakib_1990"
        assert account.last_name == ""
        assert account.scrubbed_at is not None


@pytest.mark.asyncio
async def test_a_scrub_that_left_us_signed_out_is_reported_not_swallowed(selling_world):
    fake = selling_world
    fake.set_account(SELL_PHONE, scrub_revokes=True)
    result = await scrubbing.scrub_account(SELL_PHONE, actor="operator")
    assert result["still_signed_in"] is False
    assert result["ok"] is False


def test_a_sold_account_is_never_cleared(client, selling_world):
    _unlock(client)
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).availability = Availability.SOLD
    response = client.post(f"/api/v1/accounts/{SELL_PHONE}/scrub", headers=HEADERS)
    assert response.status_code == 409, response.text
    assert "sold" in response.json()["detail"].lower()


def test_an_account_mid_sale_is_never_cleared(client, selling_world):
    """`offered` is a conversation with a buyer in progress — its chats are not ours to wipe."""
    _unlock(client)
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).availability = Availability.OFFERED
    response = client.post(f"/api/v1/accounts/{SELL_PHONE}/scrub", headers=HEADERS)
    assert response.status_code == 409, response.text


def test_a_double_click_is_one_pass_and_a_finished_one_is_not_in_the_way(client, selling_world):
    """Only work that has not run yet blocks new work.

    An idempotency key would have been shorter and wrong: `enqueue` matches one for ever, so a
    clear that got through six of its eight steps could not be retried, and the screen would have
    reported the old task as though something were happening."""
    _unlock(client)
    first = client.post(f"/api/v1/accounts/{SELL_PHONE}/scrub", headers=HEADERS)
    second = client.post(f"/api/v1/accounts/{SELL_PHONE}/scrub", headers=HEADERS)
    assert first.status_code == 202, first.text
    assert second.status_code == 202, second.text
    assert first.json()["id"] == second.json()["id"]

    # Once it is out of the queue, asking again is a second pass rather than the first one again.
    with session_scope() as session:
        from app.server.domain.states import TaskState
        from app.server.infra.models import Task

        task = session.get(Task, first.json()["id"])
        assert task is not None
        task.state = TaskState.DONE
    third = client.post(f"/api/v1/accounts/{SELL_PHONE}/scrub", headers=HEADERS)
    assert third.status_code == 202, third.text
    assert third.json()["id"] != first.json()["id"]


def test_the_detail_carries_when_it_was_last_cleared(client, selling_world):
    _unlock(client)
    with session_scope() as session:
        from app.server.infra.db import utcnow

        inventory.get_account(session, SELL_PHONE).scrubbed_at = utcnow()
    body = client.get(f"/api/v1/accounts/{SELL_PHONE}", headers=HEADERS).json()
    assert body["scrubbed_at"] is not None


def test_nothing_in_the_scrub_can_reach_the_one_way_door():
    """A guard against the trap the other tool documents: Telethon's ``log_out`` deletes the
    session file, so a stray call inside a clear would take the credential with it."""
    source = (
        pytest.importorskip("pathlib")
        .Path("app/server/services/scrubbing.py")
        .read_text(encoding="utf-8")
    )
    # The *call*, not the word: the module's docstring says out loud that it may never sign
    # an account out, and a test that cannot tell those apart would forbid saying so.
    assert "log_out()" not in source
    adapter = (
        pytest.importorskip("pathlib")
        .Path("app/server/infra/telegram/telethon_gateway.py")
        .read_text(encoding="utf-8")
    )
    # One call site in the whole adapter, and it is `log_out` itself.
    assert adapter.count("self._client.log_out()") == 1


def test_a_missing_account_is_a_404(client, data_dir):
    _unlock(client)
    assert client.post("/api/v1/accounts/999/scrub", headers=HEADERS).status_code == 404
    assert (
        client.post(
            "/api/v1/accounts/999/exit", json={"line": "a.example:1080"}, headers=HEADERS
        ).status_code
        == 404
    )


def test_the_row_is_untouched_when_the_pass_never_dialled(selling_world):
    """A refused lease is not a clear: nothing is written, and nothing is claimed."""
    from datetime import timedelta

    from app.server.domain.errors import ConflictError
    from app.server.infra.db import utcnow

    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.lease_owner = "somebody-else"
        account.lease_until = utcnow() + timedelta(minutes=5)

    with pytest.raises(ConflictError):
        import asyncio

        asyncio.run(scrubbing.scrub_account(SELL_PHONE, owner="me", actor="operator"))

    with session_scope() as session:
        assert inventory.get_account(session, SELL_PHONE).scrubbed_at is None
