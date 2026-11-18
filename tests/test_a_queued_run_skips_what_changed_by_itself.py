# ruff: noqa: F811 — see the import of `env` below
"""A run that waits in the queue is not refused for what changes by itself (the review of the
merge of the sell-workflow fixes, 2026-11-18, finding 1).

**D143** made the Sell preview ask the pre-flight's own check, and `selling.eligible` is also
what the run's confirmed set is made of — so the fingerprint the click hands the run came to
depend on every pre-flight question, among them ones that change by themselves: a verification
going stale, Telegram's wait running out, a sale another buyer's chat books. A run that waits in
the queue — for a free connected account, or ninety seconds behind a price pass holding its
account — was refused whole, *"The accounts changed since you confirmed"*, with the confirmation
already spent at the click and nothing offered.

Now the check has two tiers. The **stable** tier — still in inventory, still sellable, not sold
to this buyer and paid, not already offered to it — is what the fingerprint is held against: a
number sold meanwhile still refuses the run (**B15**). The **pre-flight** tier is the turn's: a
confirmed number that went stale is skipped at its turn with its reason, as the pre-flight always
skipped one. And the run carries the numbers a person confirmed, so a number the preview left out
is never offered, whatever has changed about it since.

The in-memory Telegram, a scratch database, the routes' own functions and the worker's own door.
"""

from __future__ import annotations

from datetime import timedelta

from people import a_person
from sqlalchemy import select
from test_run_offers_end_to_end import _seed, env, tglion_receipt  # noqa: F401

from app.server import worker
from app.server.api.routes import selling as selling_routes
from app.server.api.schemas import RunPreviewRequest, RunRequest
from app.server.domain.states import Availability, OfferState, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, Offer, Sale, SellRun, Task
from app.server.services import approvals

A, B, C = "526862462272", "526862462288", "526862462299"
THREE = [A, B, C]
PEER = 7407502440  # TG-LioN's, in the rig


def _stock(env) -> None:
    _seed(env, scripts={phone: [tglion_receipt(phone)] for phone in THREE})


def _change(env, phone: str, **fields) -> None:
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        for name, value in fields.items():
            setattr(account, name, value)
        session.commit()


def _preview_and_start(env, phones: list[str]) -> tuple[int, int]:
    """The Sell dialog: the preview a person looked at, then the click that spends its token.
    Returns ``(the count the person confirmed, the task the click queued)``."""
    with env["sf"]() as session:
        preview = selling_routes.preview_run(
            RunPreviewRequest(buyer="tglion", phones=phones, dry_run=False),
            session=session,
            principal=a_person(),
        )
        session.commit()
    assert preview.confirm_token, preview.blockers
    with env["sf"]() as session:
        task = selling_routes.start_run(
            RunRequest(
                buyer="tglion", phones=phones, dry_run=False, confirm_token=preview.confirm_token
            ),
            session=session,
            principal=a_person(),
        )
        session.commit()
    return preview.count, task.id


def _the_run(env, task_id: int) -> SellRun:
    """The run the task started — or the reason it did not, as the assertion's message."""
    with env["sf"]() as session:
        run = session.scalar(select(SellRun))
        task = session.get(Task, task_id)
        assert run is not None, f"the run was refused: {task.last_error}"
        session.expunge(run)
        return run


def _sent(env) -> str:
    return "\n".join(text for peer_id, text in env["gw"].sent if peer_id == PEER)


def _offers(env) -> dict[str, Offer]:
    with env["sf"]() as session:
        rows = {offer.account_phone: offer for offer in session.scalars(select(Offer))}
        for offer in rows.values():
            session.expunge(offer)
        return rows


def test_a_number_that_went_stale_in_the_queue_is_skipped_at_its_turn(env):
    _stock(env)
    count, task_id = _preview_and_start(env, THREE)
    assert count == 3
    # Waiting in the queue, the verification of one of them went stale.
    _change(env, B, last_verified_at=utcnow() - timedelta(days=60))

    assert worker.run_once()

    run = _the_run(env, task_id)
    assert sorted(run.params["phones"]) == sorted(THREE), "the run is held to what was confirmed"
    sent = _sent(env)
    assert A in sent and C in sent, "the others were not offered"
    offers = _offers(env)
    assert offers[B].state is OfferState.ABORTED
    assert "last verified over" in (offers[B].error_detail or ""), offers[B].error_detail


def test_a_number_the_preview_left_out_is_not_offered_when_its_wait_runs_out(env):
    _stock(env)
    _change(env, B, flood_until=utcnow() + timedelta(minutes=10))
    count, task_id = _preview_and_start(env, THREE)
    assert count == 2, "the preview counted a number Telegram asked to wait"
    # Waiting in the queue, Telegram's wait on it ran out: it could be offered now — and it was
    # not among the numbers the person said yes to.
    _change(env, B, flood_until=utcnow() - timedelta(minutes=1))

    assert worker.run_once()

    run = _the_run(env, task_id)
    assert sorted(run.params["phones"]) == sorted([A, C])
    sent = _sent(env)
    assert A in sent and C in sent
    assert B not in sent, "a number nobody confirmed was offered"
    assert B not in _offers(env)
    (skip,) = [entry for entry in run.params["skipped"] if entry["phone"] == B]
    assert skip["kind"] == "not_confirmed", skip


def test_a_sale_another_buyer_booked_meanwhile_is_skipped_at_its_turn(env):
    """**D140**: the pre-flight asks again at the number's turn because a sale can be booked in
    between (the record pass, every five minutes). That is the turn's to skip, not the whole
    run's to refuse."""
    _stock(env)
    _count, task_id = _preview_and_start(env, THREE)
    with env["sf"]() as session:
        other = Buyer(key="tg_get2", display_name="TG GET", bot_handle="@tg_get2_bot")
        session.add(other)
        session.flush()
        session.add(Sale(buyer_id=other.id, account_phone=B, price_cents=40, source="app"))
        session.commit()

    assert worker.run_once()

    _the_run(env, task_id)
    offers = _offers(env)
    assert offers[B].state is OfferState.ABORTED
    assert "TG GET" in (offers[B].error_detail or "")
    sent = _sent(env)
    assert A in sent and C in sent and B not in sent


def test_a_number_sold_meanwhile_still_refuses_the_run(env):
    """**B15**, unchanged: the account itself went out of stock — the list is not the list the
    person said yes to any more, and they are asked to look again."""
    _stock(env)
    _count, task_id = _preview_and_start(env, THREE)
    _change(env, B, availability=Availability.SOLD)

    assert worker.run_once()

    with env["sf"]() as session:
        assert session.scalar(select(SellRun)) is None
        task = session.get(Task, task_id)
        assert task.state is TaskState.DEAD
        assert "changed since you confirmed" in (task.last_error or "")
    assert _sent(env) == ""


def test_a_person_approves_a_programs_ask_whose_number_went_stale_meanwhile(env):
    """The same two tiers for a run a program asked for: a number that went stale while the ask
    waited is the run's to skip, and the yes still starts it."""
    _stock(env)
    with session_scope() as session:
        asked = approvals.ask_for_live_run(
            session, requested_by="key:price-bot", buyer_key="tglion", phones=[A, B]
        ).id
    _change(env, B, last_verified_at=utcnow() - timedelta(days=60))

    with session_scope() as session:
        row = approvals.approve(session, asked, person="owner")
        assert row.state == "approved", row.note
        task = session.get(Task, row.result["task_id"])
        assert sorted(task.payload["confirmed_phones"]) == [A, B]
