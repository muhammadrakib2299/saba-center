"""Inventory opens on what can be sold, and says what cannot, and why.

Four things the operator asked for on `/inventory?availability=sellable`, each of which had
the same shape: the app already knew the answer and the screen made the operator work it out.

* **Every row says whether it can be sold right now.** `readiness.evaluate` has answered that
  per row since P7 and the operator was working it out by hand. (The page also *ticked* the
  ready rows on arrival until 2026-09-07, when the operator asked for that to stop: a
  selection is their statement about what they are about to act on, and a page that makes it
  for them means every visit begins by undoing it. Nothing here ever tested the ticking — the
  server-side answer it was drawn from is what these tests hold.)
* **A blocker has the same name everywhere.** Two screens translated the same seven check keys
  and each kept its own map, so `other_sessions` — added to the Imports one in §119 after a
  report read *"3 other_sessions"* — never reached Inventory, where it renders in a table
  column. The words live in `components/readiness.ts` now, and the guard here is what makes
  that stay true: the keys `readiness.py` can emit are checked against the file the browser
  reads, and no second copy is allowed to exist.
* **A count and its button describe one set.** *Fresh exit · N* counted the unreachable rows
  **in view** and acted on those, so a delivery spread over three pages needed a click a page.
* **B6's re-offer is reachable.** `retry_tried` has existed end to end on the server since the
  beginning and nothing in the browser ever sent it — and it could not have worked if it had,
  because the preview never applied it, so the token would have been minted over a different
  set than the run takes.

The last one is the one with money behind it: offer 814 (`settled`/`unknown`, nothing
acknowledged, nothing handed over) permanently closed TG GET — **$1.10**, the best price — to
one number, with no way back from inside the app.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.phones import mask
from app.server.domain.states import Availability, Liveness, OfferState, TaskState, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Offer, Proxy, SellerAccount, Task
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import buyers as buyers_service
from app.server.services import inventory
from tests.conftest import TGGET_PEER, make_pair

HEADERS = {"X-Requested-With": "tg-sell"}
CAP = "🇸🇾SY +963 → $0.55"

#: Six Syrian numbers. Two of them will have an exit that never reached Telegram.
PHONES = [f"96397000000{n}" for n in range(1, 7)]
UNREACHABLE = PHONES[4:]

WEB = Path(__file__).resolve().parents[1] / "app" / "web" / "src"


@pytest.fixture()
def world(client, data_dir: Path, tmp_path: Path):
    """Six imported Syrian accounts, a priced buyer, and one connected account to sell with."""
    fake = FakeGateway()
    set_gateway(fake)
    fake.add_chat(TGGET_PEER, handle="@tg_get2_bot")
    for phone in PHONES:
        fake.set_account(phone, outcome=VerifyOutcome.ALIVE, login_code="55555")

    client.post("/api/v1/auth/unlock", json={"passphrase": "test-passphrase-123"}, headers=HEADERS)

    delivery = tmp_path / "delivery"
    for phone in PHONES:
        make_pair(delivery, phone, reg_country="sy")
    client.post(
        "/api/v1/imports",
        json={"source_path": str(delivery), "verify_after": False, "check_proxies": False},
        headers=HEADERS,
    )
    from app.server import worker

    for _ in range(60):
        if not worker.run_once(owner="inventory-test"):
            break

    client.post(
        "/api/v1/buyers/tg_get2/prices", json={"text": CAP, "source": "command"}, headers=HEADERS
    )
    with session_scope() as session:
        buyers_service.set_live_runs(session, "tg_get2", True)
        # Every exit dialled and answered: readiness ranks a dead or untested exit *above*
        # liveness, so leaving them `unknown` would block all six on the wrong thing.
        for proxy in session.scalars(select(Proxy)):
            proxy.health = "ok"
        for phone in PHONES:
            inventory.record_verification(
                session,
                inventory.get_account(session, phone),
                liveness=Liveness.ALIVE,
                availability=Availability.SELLABLE,
                result=VerifyOutcome.ALIVE.value,
            )
        # Two whose last dial never reached Telegram. `record_verification` keeps the verdict
        # (R5 — a proxy outage must not turn the stock dead), so this is the honest shape.
        for phone in UNREACHABLE:
            inventory.get_account(session, phone).verify_result = VerifyOutcome.UNREACHABLE.value
    yield fake
    set_gateway(None)


def _connect(label: str = "seller") -> None:
    """The operator's own account — the one that talks to the buyer."""
    with session_scope() as session:
        session.add(SellerAccount(phone="10000000000", authorized=True, active=True, label=label))


def _stats(client) -> dict:
    return client.get("/api/v1/accounts/stats", headers=HEADERS).json()


# ------------------------------------------------ one vocabulary, one home


def test_every_readiness_check_has_a_word_the_browser_can_show(world, client) -> None:
    """The guard that would have caught `other_sessions`.

    A check key with no translation does not fail, break or warn — it falls through to the raw
    column name, and the operator reads `other_sessions` in a table cell. So the keys the
    service can emit are asserted against the file the browser reads, which is the only way
    the two can be kept honest without a person remembering to.
    """
    from app.server.services import app_settings, readiness

    with session_scope() as session:
        # Every key the service *can* emit, so the conditional ones too: `cleared` exists only
        # while new stock is cleared automatically (§261).
        app_settings.set_value(session, "clear_new_stock_automatically", True, actor="test")
    with session_scope() as session:
        account = inventory.get_account(session, PHONES[0])
        keys = {check.key for check in readiness.for_account(session, account).checks}

    source = (WEB / "components" / "readiness.ts").read_text(encoding="utf-8")
    union = re.search(r"export type BlockerKey =(.+?);", source, re.S)
    assert union, "BlockerKey is what makes the two maps exhaustive; it has to exist"
    translated = set(re.findall(r'"([a-z_]+)"', union.group(1)))
    assert keys == translated, (
        f"readiness.py emits {sorted(keys - translated)} with no word in the browser, "
        f"and the browser translates {sorted(translated - keys)} that nothing emits"
    )


def test_the_blocker_words_have_exactly_one_home(world) -> None:
    """Two screens show the same check. Two maps is how they came to disagree."""
    defining = [
        path.relative_to(WEB).as_posix()
        for path in WEB.rglob("*.ts*")
        if re.search(r"const BLOCKER_(LABEL|SENTENCE)\b", path.read_text(encoding="utf-8"))
    ]
    assert defining == ["components/readiness.ts"], defining


# ------------------------------------------------ the count and the button


def test_unreachable_is_counted_over_the_inventory_not_the_page(world, client) -> None:
    """*Fresh exit · N* names every unreachable account, whatever page it is on."""
    assert _stats(client)["unreachable"] == len(UNREACHABLE)
    # One row per page: the count must not follow the paging.
    page = client.get("/api/v1/accounts?page_size=1", headers=HEADERS).json()
    assert len(page["items"]) == 1
    assert _stats(client)["unreachable"] == len(UNREACHABLE)


def test_a_fresh_exit_for_every_unreachable_account_takes_no_phone_list(world, client) -> None:
    """The query is the set, so the button and the action cannot describe different accounts."""
    reply = client.post("/api/v1/accounts/reproxy:unreachable", headers=HEADERS)
    assert reply.status_code == 200, reply.text
    assert reply.json() == {
        "action": "refresh_exit",
        "unreachable": len(UNREACHABLE),
        "queued": len(UNREACHABLE),
    }
    with session_scope() as session:
        queued = {
            str((task.payload or {}).get("phone"))
            for task in session.scalars(select(Task).where(Task.kind == "reproxy_and_verify"))
        }
    assert queued == set(UNREACHABLE), "an account Telegram answered must not be re-proxied"


def test_a_second_click_does_not_queue_the_same_number_twice(world, client) -> None:
    """`enqueue` de-duplicates only on an idempotency key, and a key that lasts for ever would
    refuse the *next* honest attempt. The pending queue is the guard instead."""
    client.post("/api/v1/accounts/reproxy:unreachable", headers=HEADERS)
    again = client.post("/api/v1/accounts/reproxy:unreachable", headers=HEADERS).json()
    assert again == {
        "action": "refresh_exit",
        "unreachable": len(UNREACHABLE),
        "queued": 0,
    }
    with session_scope() as session:
        rows = list(session.scalars(select(Task).where(Task.kind == "reproxy_and_verify")))
    assert len(rows) == len(UNREACHABLE), "the second click queued a second round"


# ------------------------------------------ ready for nobody, and the ticks


def test_stats_say_whether_anything_could_carry_an_offer(world, client) -> None:
    """Readiness asks six questions about the account and none about the app.

    With nothing connected every sellable account still reads *ready*, the rail badges the
    count, and the run refuses at the confirmation modal. The page needs the fact before it
    ticks anything, and it comes from `seller_choices` — the rule the run itself uses.
    """
    stats = _stats(client)
    assert stats["ready"] > 0, "the stock is sellable"
    assert stats["sellers_ready"] == 0, "and there is nobody to sell it"

    _connect()
    assert _stats(client)["sellers_ready"] == 1

    # Paused is not deleted, and the rule is `seller_choices`, not a second copy of it here.
    with session_scope() as session:
        session.scalars(select(SellerAccount)).one().active = False
    assert _stats(client)["sellers_ready"] == 0


# ------------------------------------------------------ B6's deliberate re-offer


def _preview(client, phones, **extra) -> dict:
    body = {"buyer": "tg_get2", "phones": phones, "dry_run": False, "limit": len(phones)}
    return client.post("/api/v1/sell/runs/preview", json={**body, **extra}, headers=HEADERS).json()


def test_a_skip_carries_a_word_a_screen_can_branch_on(world, client) -> None:
    """The sentence names the buyer, so matching on it breaks the day a buyer is renamed."""
    _connect()
    buyers_service_key = "tg_get2"
    with session_scope() as session:
        session.add(
            Offer(
                account_phone=PHONES[0],
                buyer_id=buyers_service.get_buyer(session, buyers_service_key).id,
                state=OfferState.SETTLED,
                verdict=Verdict.UNKNOWN,
                dry_run=False,
            )
        )

    preview = _preview(client, PHONES[:2])
    skipped = {entry["phone_masked"]: entry for entry in preview["skipped"]}
    assert skipped[mask(PHONES[0])]["kind"] == "already_offered"
    assert "already offered to" in skipped[mask(PHONES[0])]["reason"]
    assert preview["count"] == 1, "the other number is untouched by B6"


def test_the_preview_applies_the_re_offer_or_its_token_names_the_wrong_set(world, client) -> None:
    """`retry_tried` on the start alone would have been worse than nothing.

    The confirm token is minted over the accounts the *preview* names and verified against the
    accounts the *run* takes (**B15**). A preview that ignored the flag would issue a token for
    the un-retried set and every re-offer would die on "the accounts changed since you
    confirmed" — which is why wiring the checkbox meant wiring the preview.
    """
    _connect()
    with session_scope() as session:
        session.add(
            Offer(
                account_phone=PHONES[0],
                buyer_id=buyers_service.get_buyer(session, "tg_get2").id,
                state=OfferState.SETTLED,
                verdict=Verdict.UNKNOWN,
                dry_run=False,
            )
        )

    without = _preview(client, [PHONES[0]])
    assert without["count"] == 0
    assert without["confirm_token"] is None, "nothing to confirm when nothing can go"

    with_retry = _preview(client, [PHONES[0]], retry_tried=True)
    assert with_retry["count"] == 1, "the operator's re-offer is what B6 reserves to them"
    assert with_retry["skipped"] == []
    assert with_retry["confirm_token"], "and it is a live run like any other"

    # The token is over the retried set, which is what the run will verify it against.
    from app.server.services.settlement import verify_confirm_token

    with session_scope() as session:
        verify_confirm_token(
            session, with_retry["confirm_token"], buyer_key="tg_get2", phones=[PHONES[0]]
        )


def test_a_re_offer_does_not_revive_a_number_that_was_never_offered(world, client) -> None:
    """It lifts **B6** and nothing else. A held account is still held; a pre-flight stop is
    still not an offer, so an aborted row was never blocking anything to begin with."""
    _connect()
    with session_scope() as session:
        inventory.get_account(session, PHONES[1]).availability = Availability.HELD
        session.add(
            Offer(
                account_phone=PHONES[2],
                buyer_id=buyers_service.get_buyer(session, "tg_get2").id,
                state=OfferState.ABORTED,
                verdict=Verdict.SKIPPED_ALREADY_TRIED,
                dry_run=False,
                error_detail="is held",
            )
        )

    preview = _preview(client, PHONES[1:3], retry_tried=True)
    kinds = {entry["phone_masked"]: entry["kind"] for entry in preview["skipped"]}
    assert kinds == {mask(PHONES[1]): "not_sellable"}
    assert preview["count"] == 1, "the aborted row never counted, retried or not"


def test_a_task_state_is_what_the_guard_reads(world, client) -> None:
    """A finished re-proxy must not block the next one — the guard is *pending*, not *ever*."""
    client.post("/api/v1/accounts/reproxy:unreachable", headers=HEADERS)
    with session_scope() as session:
        for task in session.scalars(select(Task).where(Task.kind == "reproxy_and_verify")):
            task.state = TaskState.DONE
    again = client.post("/api/v1/accounts/reproxy:unreachable", headers=HEADERS).json()
    assert again["queued"] == len(UNREACHABLE), "a done task must not refuse an honest retry"
    with session_scope() as session:
        assert len(
            list(session.scalars(select(Account).where(Account.deleted_at.is_(None))))
        ) == len(PHONES)
