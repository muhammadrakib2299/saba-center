"""H-32: a team member's desktop works from the hub (D219, D227, D228).

Against a stand-in for the hub that answers as the real one does: assignments, leases, renewal,
the file sealed to this desktop's delivery key with the hub's own `sealing` code, completion and
the event log. What the desktop must do with it: register its key once, lease what is assigned
and free, open the file with its own key only, hand it to the importer in `deliveries/hub/`,
remove the readable copy once imported, hold an account whose lease was lost, complete the
leases of accounts sold or gone with the fencing number, and send its outbox in order.
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.hub.sealing import MasterKey, b64, bundle, encrypt_file, seal, x25519_public_raw
from app.server.config import get_settings
from app.server.domain.states import AccountDisposition, Availability, OfferState, TaskState
from app.server.infra import delivery_key, hub_client
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Buyer, HubLease, HubOutboxEvent, Offer, Task
from app.server.schema import ensure_schema
from app.server.services import app_settings, hub_mode

PHONE = "905370000445"
FILES = [(f"{PHONE}.session", b"SQLite format 3\x00" + os.urandom(500)), (f"{PHONE}.json", b"{}")]
MASTER = MasterKey("m1", os.urandom(32))


class FakeHub:
    """The hub, as the desktop calls it: it checks the token and the proof's shape, and keeps
    what it was told."""

    def __init__(self) -> None:
        self.account = str(uuid.uuid4())
        self.stored, data_key = encrypt_file(bundle(FILES), account=self.account)
        self.wrapped = MASTER.wrap(data_key, account=self.account)
        self.delivery_key: str | None = None
        #: A key the hub still seals to after the PC changed its own (a stale wrap).
        self.seal_to: str | None = None
        self.assigned = [self.account]
        self.leases: dict[str, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []
        self.completed: list[tuple[str, int, str]] = []
        self.lost: set[str] = set()
        self.calls: list[str] = []
        self.fencing = 0
        #: What was given back: (lease, fencing, the reason for review or None).
        self.released: list[tuple[str, int, str | None]] = []
        #: Renewals answered with this status, as the hub refuses a body it cannot take.
        self.refuse_renewal: int | None = None

    def _lease(self, account: str) -> dict[str, Any]:
        self.fencing += 1
        made = {
            "lease_id": str(uuid.uuid4()),
            "account_id": account,
            "fencing": self.fencing,
            "state": "active",
            "expires_at": (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
        }
        self.leases[made["lease_id"]] = made
        return made

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "DPoP token-1"
        assert request.headers["dpop"].count(".") == 2
        assert request.headers["saba-client-version"]
        path = request.url.path.removeprefix("/hub/v1")
        self.calls.append(f"{request.method} {path}")
        body = json.loads(request.content) if request.content else {}
        if path == "/installations/me/delivery-key":
            self.delivery_key = body["public_key"]
            return httpx.Response(200, json={"key_id": "k", "since": None})
        if path == "/assignments":
            items = []
            for account in self.assigned:
                live = next(
                    (
                        x
                        for x in self.leases.values()
                        if x["account_id"] == account and x["state"] == "active"
                    ),
                    None,
                )
                items.append(
                    {
                        "account_id": account,
                        "state": "leased" if live else "available",
                        "lease": live,
                    }
                )
            return httpx.Response(200, json={"items": items})
        if path == "/leases":
            return httpx.Response(201, json=self._lease(body["account_id"]))
        if path == "/leases/renew":
            if self.refuse_renewal is not None or len(body["lease_ids"]) > 500:
                # The hub's own limit (`MOST_AT_ONCE`): a longer list is refused whole.
                return httpx.Response(
                    self.refuse_renewal or 422,
                    json={"error": {"code": "VALIDATION_FAILED", "message": "too many"}},
                )
            renewed = [
                {
                    "lease_id": x,
                    "expires_at": self.leases[x]["expires_at"],
                    "fencing": self.leases[x]["fencing"],
                }
                for x in body["lease_ids"]
                if x in self.leases and x not in self.lost
            ]
            lost = [x for x in body["lease_ids"] if x not in {r["lease_id"] for r in renewed}]
            return httpx.Response(200, json={"renewed": renewed, "lost": lost})
        if path.endswith("/file"):
            lease = self.leases[path.split("/")[2]]
            if self.delivery_key is None:
                return httpx.Response(409, json={"error": {"code": "PREPARING", "message": "wait"}})
            recipient = base64.urlsafe_b64decode((self.seal_to or self.delivery_key) + "=")
            from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey

            data_key = MASTER.unwrap(self.wrapped, account=self.account)
            sealed = seal(
                data_key, X25519PublicKey.from_public_bytes(recipient), delivery_key.key_id()
            )
            return httpx.Response(
                200,
                json={
                    "lease_id": lease["lease_id"],
                    "account_id": self.account,
                    "fencing": lease["fencing"],
                    "format": "saba-file/1",
                    "file": b64(self.stored),
                    "key_format": "saba-seal/1",
                    "key": b64(sealed),
                },
            )
        if path.endswith("/release"):
            lease_id = path.split("/")[2]
            self.released.append((lease_id, body["fencing"], body.get("review")))
            self.leases[lease_id]["state"] = "released"
            return httpx.Response(200, json={"applied": True, "lease": self.leases[lease_id]})
        if path.endswith("/complete"):
            lease_id = path.split("/")[2]
            self.completed.append((lease_id, body["fencing"], body["outcome"]))
            return httpx.Response(200, json={**self.leases[lease_id], "state": "completed"})
        if path == "/events":
            self.events.extend(body["events"])
            return httpx.Response(200, json={"acked": max(e["seq"] for e in self.events)})
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": "no"}})


@pytest.fixture
def hub(monkeypatch) -> FakeHub:
    ensure_schema()
    fake = FakeHub()
    hub_client.use_transport_for_tests(httpx.MockTransport(fake.handle))
    monkeypatch.setenv("TGSELL_HUB_URL", "https://hub.test")
    get_settings.cache_clear()
    monkeypatch.setattr(hub_mode, "_token", lambda session: "token-1")
    with session_scope() as session:
        app_settings.set_value(session, hub_mode.SETTING, True, actor="test")
    app_settings.reset_cache()
    delivery_key.reset_for_tests()
    yield fake
    hub_client.use_transport_for_tests(None)


def turn() -> dict[str, Any]:
    with session_scope() as session:
        return hub_mode.sync_once(session)


def leases() -> list[HubLease]:
    with session_scope() as session:
        rows = list(session.scalars(select(HubLease)))
        for row in rows:
            session.expunge(row)
        return rows


def in_stock(availability: Availability = Availability.SELLABLE) -> Account:
    """The account as the importer leaves it in stock."""
    return Account(phone=PHONE, country_iso="TR", vault_path="unused", availability=availability)


def finished(state: TaskState, *, ago: timedelta = timedelta(minutes=5)) -> None:
    """The import of the one live lease's files ended in ``state``, ``ago``."""
    (lease,) = [each for each in leases() if each.state == "live"]
    with session_scope() as session:
        task = session.get(Task, lease.task_id)
        task.state = state
        task.finished_at = datetime.now(UTC) - ago


def test_off_takes_nothing_from_the_hub(hub: FakeHub, monkeypatch) -> None:
    with session_scope() as session:
        app_settings.set_value(session, hub_mode.SETTING, False, actor="test")
    app_settings.reset_cache()

    # Still sending its imports (D235), with none waiting: a turn with nothing to send.
    assert turn() == {"uploads": "nothing to send"}
    assert hub.calls == []

    # *Off* is both off: sending has no switch since D257, only a developer's environment.
    monkeypatch.setenv("TGSELL_SEND_IMPORTS_TO_THE_HUB", "false")
    get_settings.cache_clear()

    assert turn() == {"skipped": "off"}
    assert hub.calls == []


def test_an_assigned_account_arrives_opened_with_this_computers_key_and_goes_to_the_importer(
    hub: FakeHub,
) -> None:
    report = turn()

    assert report["taken"] == 1 and report["fetched"] == 1, report
    assert hub.delivery_key == delivery_key.public_key()
    (lease,) = leases()
    assert (lease.state, lease.fencing, lease.phone) == ("live", 1, PHONE)
    folder = get_settings().data_dir.parent / "deliveries" / "hub" / lease.lease_id
    assert lease.folder == str(folder)
    for name, data in FILES:
        assert (folder / name).read_bytes() == data
    with session_scope() as session:
        task = session.get(Task, lease.task_id)
        assert task.kind == "import_path" and task.payload["source_path"] == str(folder)

    # The import finishes, the account in stock: the readable copy goes.
    with session_scope() as session:
        session.add(in_stock())
        session.get(Task, lease.task_id).state = TaskState.DONE
    assert turn()["imported"] == 1
    assert not folder.exists()
    (lease,) = leases()
    assert lease.imported_at is not None and lease.folder is None
    # The key is registered once, not every turn.
    assert hub.calls.count("PUT /installations/me/delivery-key") == 1


def test_an_account_sold_here_completes_its_lease_with_its_fencing_number(hub: FakeHub) -> None:
    turn()
    (lease,) = leases()
    with session_scope() as session:
        session.add(
            Account(
                phone=PHONE, country_iso="TR", vault_path="unused", availability=Availability.SOLD
            )
        )

    assert turn()["completed"] == 1
    assert hub.completed == [(lease.lease_id, lease.fencing, "done")]
    (lease,) = leases()
    assert (lease.state, lease.outcome) == ("completed", "done")


def test_one_set_aside_as_banned_is_gone(hub: FakeHub) -> None:
    turn()
    with session_scope() as session:
        session.add(
            Account(
                phone=PHONE,
                country_iso="TR",
                vault_path="unused",
                availability=Availability.QUARANTINED,
                disposition=AccountDisposition.BANNED,
            )
        )

    turn()
    assert [outcome for _, _, outcome in hub.completed] == ["gone"]


def test_a_lease_the_hub_ended_is_not_worked_here_any_more(hub: FakeHub) -> None:
    turn()
    with session_scope() as session:
        session.add(
            Account(
                phone=PHONE,
                country_iso="TR",
                vault_path="unused",
                availability=Availability.SELLABLE,
            )
        )
    (lease,) = leases()
    hub.lost.add(lease.lease_id)
    hub.assigned = []

    report = turn()

    assert report["lost"] == 1
    (lease,) = leases()
    assert lease.state == "lost"
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.HELD
        assert "The hub ended" in (account.held_reason or "")
    assert not (get_settings().data_dir.parent / "deliveries" / "hub" / lease.lease_id).exists()


def test_the_outbox_goes_in_order_and_what_the_hub_keeps_is_let_go(hub: FakeHub) -> None:
    turn()

    kinds = [event["type"] for event in hub.events]
    assert kinds[0] == "hub.lease_taken"
    assert [event["seq"] for event in hub.events] == list(range(1, len(hub.events) + 1))
    assert all("token" not in json.dumps(event) for event in hub.events)
    with session_scope() as session:
        assert list(session.scalars(select(HubOutboxEvent))) == []


def test_a_server_copy_never_works_from_the_hub(hub: FakeHub, monkeypatch) -> None:
    monkeypatch.setattr(hub_mode, "get_settings", lambda: type("S", (), {"server_mode": True})())
    assert hub_mode.enabled() is False


def test_a_file_sealed_to_another_key_is_not_opened(hub: FakeHub) -> None:
    other = MasterKey("m1", os.urandom(32))
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    stranger = X25519PrivateKey.generate()
    sealed = seal(os.urandom(32), stranger.public_key(), "not-mine")
    with pytest.raises(ValueError):
        hub_mode._open({"key": b64(sealed), "file": b64(b"x"), "account_id": "a"})
    assert other.key_id == "m1"
    assert len(x25519_public_raw(stranger)) == 32


def test_a_file_this_pc_cannot_open_is_left_and_the_key_sent_again(hub: FakeHub) -> None:
    from app.server.infra.models import SettingRow

    hub.seal_to = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")  # not this PC's

    report = turn()

    assert report["fetched"] == 0, report
    (lease,) = leases()
    assert lease.folder is None and lease.task_id is None, "nothing readable was written"
    with session_scope() as session:
        assert session.get(SettingRow, hub_mode.KEY_SENT) is None, "the key goes again next turn"
    hub.seal_to = None
    assert turn()["fetched"] == 1
    assert hub.calls.count("PUT /installations/me/delivery-key") == 2


# ------------------------------------------------------- the audit of 2026-11-30 (H-INTAKE)


def test_more_leases_than_the_hub_renews_at_once_are_all_renewed(hub: FakeHub) -> None:
    """One request carried every live lease, and the hub refuses more than 500 whole: a desk
    holding 501 had every renewal refused until all of them ran out (H-INTAKE-2)."""
    hub.assigned = []
    with session_scope() as session:
        for _ in range(501):
            made = hub._lease(str(uuid.uuid4()))
            session.add(
                HubLease(
                    lease_id=made["lease_id"],
                    account_id=made["account_id"],
                    fencing=made["fencing"],
                    state="live",
                )
            )

    report = turn()

    assert (report["renewed"], report["lost"]) == (501, 0), report
    assert hub.calls.count("POST /leases/renew") == 2
    assert {lease.state for lease in leases()} == {"live"}


def test_a_refused_renewal_stops_the_leases_not_the_outbox(hub: FakeHub) -> None:
    turn()  # a lease taken, and its event written
    hub.refuse_renewal = 422
    with session_scope() as session:
        hub_mode.emit(session, "hub.test_event", subject=None)

    report = turn()

    assert report["refused"] == "422 VALIDATION_FAILED", report
    assert hub.events[-1]["type"] == "hub.test_event"
    with session_scope() as session:
        assert list(session.scalars(select(HubOutboxEvent))) == []


def test_a_delivery_the_importer_set_aside_goes_back_to_the_hubs_review(hub: FakeHub) -> None:
    """A session with no sidecar is shelved by the importer, the task still DONE: the lease was
    renewed for ever and the account never sold, with nobody told (H-INTAKE-3)."""
    turn()
    (lease,) = leases()
    finished(TaskState.DONE)

    report = turn()

    assert report["imported"] == 1, report
    assert hub.released == [(lease.lease_id, lease.fencing, hub_mode.SET_ASIDE)]
    (lease,) = leases()
    assert (lease.state, lease.imported_at) == ("released", None)
    assert "hub.account_received" not in [event["type"] for event in hub.events]
    assert "hub.lease_released" in [event["type"] for event in hub.events]
    # Given back, it is renewed no more.
    hub.assigned = []
    renewals = hub.calls.count("POST /leases/renew")
    turn()
    assert hub.calls.count("POST /leases/renew") == renewals


def test_an_import_that_died_goes_back_to_the_hubs_review_after_a_grace(hub: FakeHub) -> None:
    """A cancelled import is DEAD at once and still finishes the pair it is on: its account may
    arrive in the minute after. It is looked at again before the lease is given back."""
    turn()
    finished(TaskState.DEAD, ago=timedelta(seconds=10))

    turn()
    assert hub.released == []
    (lease,) = leases()
    assert lease.state == "live"

    finished(TaskState.DEAD, ago=timedelta(minutes=3))
    turn()
    assert [why for _, _, why in hub.released] == [hub_mode.NOT_IMPORTED]


def test_a_give_back_the_hub_refuses_now_is_tried_again(hub: FakeHub) -> None:
    turn()
    finished(TaskState.DONE)
    real = hub.handle

    def refusing(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/release"):
            return httpx.Response(503, json={"error": {"code": "BUSY", "message": "later"}})
        return real(request)

    hub_client.use_transport_for_tests(httpx.MockTransport(refusing))
    turn()
    (lease,) = leases()
    assert lease.state == "live" and hub.released == []

    hub_client.use_transport_for_tests(httpx.MockTransport(hub.handle))
    turn()
    assert [why for _, _, why in hub.released] == [hub_mode.SET_ASIDE]


def test_an_account_held_when_its_lease_ended_is_sold_here_again_when_the_hub_grants_it(
    hub: FakeHub,
) -> None:
    """Expired, reviewed, *Back to free*: the hub leases it to the same computer again, the
    import is a duplicate of what is here, and the hold the lost lease put on it stayed -- the
    new lease renewed every minute and the account never sold (H-INTAKE-4)."""
    turn()
    with session_scope() as session:
        session.add(in_stock())
    (first,) = leases()
    hub.lost.add(first.lease_id)
    hub.leases[first.lease_id]["state"] = "expired"
    # Back to free at the hub: assigned here still, so the same turn leases it here again.
    report = turn()
    assert (report["lost"], report["taken"], report["fetched"]) == (1, 1, 1), report
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.HELD

    finished(TaskState.DONE)
    turn()

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.SELLABLE
        account.availability = Availability.SOLD
    second = next(lease for lease in leases() if lease.lease_id != first.lease_id)
    assert second.imported_at is not None
    assert "hub.hold_lifted" in [event["type"] for event in hub.events]
    turn()
    assert hub.completed == [(second.lease_id, second.fencing, "done")]


def test_a_number_a_buyer_may_have_does_not_go_on_sale_with_a_new_lease(hub: FakeHub) -> None:
    """The lease ended while the number was being offered, and its code had gone to that buyer.
    Granted here again it went on sale with nobody asked (``todo.md`` §53, 21; **D98**)."""
    turn()
    with session_scope() as session:
        account = in_stock(Availability.OFFERED)
        buyer = Buyer(key="first", display_name="First Buyer", bot_handle="first_bot", active=True)
        session.add_all([account, buyer])
        session.flush()
        session.add(
            Offer(
                account_id=account.id,
                account_phone=PHONE,
                buyer_id=buyer.id,
                state=OfferState.NEEDS_ATTENTION,
                dry_run=False,
            )
        )
    (first,) = leases()
    hub.lost.add(first.lease_id)
    hub.leases[first.lease_id]["state"] = "expired"
    turn()
    finished(TaskState.DONE)
    for _again in range(2):  # and the next turn does not lift it either
        turn()
        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            assert account.availability is Availability.HELD
            assert "First Buyer may have this number" in (account.held_reason or "")
            assert not (account.held_reason or "").startswith(hub_mode.HUB_HOLD)
    assert "hub.hold_lifted" not in [event["type"] for event in hub.events]


def test_a_hold_a_person_put_on_it_is_not_the_hubs_to_lift(hub: FakeHub) -> None:
    turn()
    with session_scope() as session:
        account = in_stock(Availability.HELD)
        account.held_reason = "Waiting for the buyer to answer."
        session.add(account)
    finished(TaskState.DONE)

    turn()

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert (account.availability, account.held_reason) == (
            Availability.HELD,
            "Waiting for the buyer to answer.",
        )


def test_a_number_sent_in_another_form_is_the_importers_form_here(hub: FakeHub) -> None:
    """`+905...` or `.SESSION` from another sender: the account was looked for under the name
    as sent, never found, and the lease never completed (H-INTAKE-3)."""
    hub.stored, data_key = encrypt_file(
        bundle([(f"+{PHONE}.SESSION", FILES[0][1]), (f"{PHONE}.json", b"{}")]),
        account=hub.account,
    )
    hub.wrapped = MASTER.wrap(data_key, account=hub.account)

    turn()

    (lease,) = leases()
    assert lease.phone == PHONE


def test_the_desks_renewal_size_is_the_hubs() -> None:
    from app.hub.leases import MOST_AT_ONCE

    assert hub_client.RENEW_AT_ONCE == MOST_AT_ONCE


def test_a_lost_lease_does_not_hold_what_was_not_for_sale_nor_lift_it_for_sale(
    hub: FakeHub,
) -> None:
    """The hold of a lost lease turned any account into a held one, wiping why; the lift after a
    new lease then put it up for sale (the review of H-INTAKE-4). A banned account stays banned,
    and its new lease ends as gone; one not yet verified stays as it was."""
    turn()
    with session_scope() as session:
        session.add(in_stock(Availability.UNVERIFIED))
    (first,) = leases()
    hub.lost.add(first.lease_id)
    hub.leases[first.lease_id]["state"] = "expired"

    turn()  # lost here, and leased here again in the same turn
    finished(TaskState.DONE)
    turn()

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.UNVERIFIED
        account.availability = Availability.QUARANTINED
        account.disposition = AccountDisposition.BANNED
    (second,) = [lease for lease in leases() if lease.state == "live"]
    hub.lost.add(second.lease_id)
    hub.leases[second.lease_id]["state"] = "expired"

    turn()

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert (account.availability, account.disposition) == (
            Availability.QUARANTINED,
            AccountDisposition.BANNED,
        )
    assert [outcome for _, _, outcome in hub.completed] == ["gone"]


def test_a_lease_lost_while_its_files_were_imported_holds_what_arrived(hub: FakeHub) -> None:
    turn()
    (lease,) = leases()
    hub.lost.add(lease.lease_id)
    hub.assigned = []
    turn()  # lost before its import ended: there was nothing to hold yet
    with session_scope() as session:
        session.add(in_stock())
        task = session.get(Task, lease.task_id)
        task.state, task.finished_at = TaskState.DONE, datetime.now(UTC)

    turn()

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.HELD
        assert (account.held_reason or "").startswith(hub_mode.HUB_HOLD)


def test_a_lease_taken_in_before_with_no_account_here_goes_back(hub: FakeHub) -> None:
    """Before the review, every import that ended DONE was marked taken in, account or not."""
    turn()
    (lease,) = leases()
    with session_scope() as session:
        row = session.get(HubLease, lease.lease_id)
        row.imported_at, row.folder = datetime.now(UTC), None
    hub.assigned = []

    report = turn()

    assert report["given_back"] == 1, report
    assert [why for _, _, why in hub.released] == [hub_mode.NOT_IN_STOCK]


def test_an_unreachable_hub_in_the_leases_half_does_not_stop_the_outbox(hub: FakeHub) -> None:
    turn()
    real = hub.handle

    def cut(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/leases/renew"):
            raise httpx.ConnectError("the line dropped", request=request)
        return real(request)

    hub_client.use_transport_for_tests(httpx.MockTransport(cut))
    with session_scope() as session:
        hub_mode.emit(session, "hub.test_event", subject=None)

    report = turn()

    assert "unreachable" in report, report
    assert hub.events[-1]["type"] == "hub.test_event"


def test_an_account_not_yet_verified_is_held_and_given_back_unverified(hub: FakeHub) -> None:
    """A lost lease holds an unverified account too -- else it is verified and sold here -- and
    the lift puts back what it was, not *sellable* (the review of H-INTAKE-4)."""
    turn()
    with session_scope() as session:
        session.add(in_stock(Availability.UNVERIFIED))
    (first,) = leases()
    hub.lost.add(first.lease_id)
    hub.leases[first.lease_id]["state"] = "expired"

    turn()
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.HELD
        assert account.held_reason.endswith("[was unverified]")

    finished(TaskState.DONE)
    turn()

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.UNVERIFIED


def test_a_hold_written_before_it_said_what_the_account_was_lifts_to_unverified() -> None:
    assert hub_mode._restored(f"{hub_mode.HUB_HOLD}it ran out") is Availability.UNVERIFIED
    assert hub_mode._restored(f"{hub_mode.HUB_HOLD}x [was offered]") is Availability.SELLABLE
    assert hub_mode._restored(f"{hub_mode.HUB_HOLD}x [was locked_2fa]") is Availability.LOCKED_2FA
    assert hub_mode._restored(f"{hub_mode.HUB_HOLD}x [was quarantined]") is Availability.UNVERIFIED


def test_an_old_lost_lease_does_not_hold_what_a_newer_lease_works(hub: FakeHub) -> None:
    turn()
    (first,) = leases()
    hub.lost.add(first.lease_id)
    hub.leases[first.lease_id]["state"] = "expired"
    turn()  # lost, and leased here again in the same turn
    with session_scope() as session:
        session.add(in_stock())
        old = session.get(Task, session.get(HubLease, first.lease_id).task_id)
        old.state, old.finished_at = TaskState.DEAD, datetime.now(UTC) - timedelta(minutes=5)

    turn()

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.SELLABLE


def test_an_old_lease_whose_number_was_never_read_is_left(hub: FakeHub) -> None:
    turn()
    (lease,) = leases()
    with session_scope() as session:
        row = session.get(HubLease, lease.lease_id)
        row.imported_at, row.folder, row.phone = datetime.now(UTC), None, None
    hub.assigned = []

    report = turn()

    assert report["given_back"] == 0 and hub.released == [], report


def test_an_old_imported_lease_whose_account_the_hub_still_holds_is_lifted(hub: FakeHub) -> None:
    turn()
    (lease,) = leases()
    with session_scope() as session:
        held = in_stock(Availability.HELD)
        held.held_reason = f"{hub_mode.HUB_HOLD}it ran out or was revoked"
        session.add(held)
        row = session.get(HubLease, lease.lease_id)
        row.imported_at, row.folder = datetime.now(UTC), None
    hub.assigned = []

    turn()

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.UNVERIFIED


# ------------------------------------------------- H-INTAKE-10: the leases' own renewal


def renew() -> dict[str, Any]:
    with session_scope() as session:
        return hub_mode.renew_once(session)


def _a_task_running(kind: str) -> None:
    with session_scope() as session:
        session.add(Task(kind=kind, payload={}, state=TaskState.LEASED))


def test_the_leases_are_renewed_by_a_task_of_their_own(hub: FakeHub) -> None:
    """`hub_sync` waits in the one-wide housekeeping lane, behind a sweep or a backup's drain,
    and a lease lasts ten minutes. Its own task renews them, in a lane no drain holds."""
    from app.server import lanes, worker

    turn()
    (_lease,) = leases()
    hub.calls.clear()

    report = renew()

    assert (report["renewed"], report["lost"]) == (1, 0), report
    assert hub.calls == ["POST /leases/renew"]
    assert lanes.BY_NAME["hub_leases"].kinds == {"hub_lease_renew"}
    assert "hub_lease_renew" in worker.NOT_HELD_BY_A_DRAIN


def test_the_renewal_task_marks_lost_what_the_hub_ended(hub: FakeHub) -> None:
    turn()
    (lease,) = leases()
    hub.lost.add(lease.lease_id)

    assert renew()["lost"] == 1
    (lease,) = leases()
    assert lease.state == "lost"


def test_a_lease_ended_here_meanwhile_is_not_marked_lost(hub: FakeHub, monkeypatch) -> None:
    """The hub stops renewing a lease the moment this desk completes it; a renewal that read it
    as live a moment before must not call it lost and hold the account."""
    turn()
    (lease,) = leases()
    hub.lost.add(lease.lease_id)
    real = hub_client.renew

    def completed_meanwhile(token, ids):
        answer = real(token, ids)
        with session_scope() as other:
            row = other.scalar(select(HubLease).where(HubLease.lease_id == lease.lease_id))
            row.state = "done"
        return answer

    monkeypatch.setattr(hub_client, "renew", completed_meanwhile)

    assert renew()["lost"] == 0
    (lease,) = leases()
    assert lease.state == "done"


def test_the_two_renewals_never_run_at_once(hub: FakeHub) -> None:
    turn()
    _a_task_running("hub_sync")
    hub.calls.clear()
    assert renew() == {"skipped": "the hub's turn is renewing them now"}
    assert hub.calls == []
    with session_scope() as session:
        for task in session.scalars(select(Task).where(Task.kind == "hub_sync")):
            task.state = TaskState.DONE
    _a_task_running("hub_lease_renew")

    report = turn()

    assert "renewed" not in report
    assert "POST /leases/renew" not in hub.calls


def test_nothing_to_renew_when_the_desk_does_not_work_from_the_hub(hub: FakeHub) -> None:
    with session_scope() as session:
        app_settings.set_value(session, hub_mode.SETTING, False, actor="test")
    app_settings.reset_cache()
    assert renew() == {"skipped": "off"}
