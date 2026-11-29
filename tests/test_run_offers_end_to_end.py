"""The run loop itself, from *start selling* to a signed-out account.

Everything else in this suite tests the pieces: `classify` on a reply, `preflight` on a row,
`settle` on an offer built by hand. Nothing drove `run_offers`, and that is where the sale
actually happens — so a line in the loop could name a field no outcome has ever carried and
no test would notice:

    has_sale_reqs = (result.price_cents is not None and result.price_cents > 0) and (
        (result.verification_seconds is not None and result.verification_seconds > 0)
        or (buyer.verification_seconds is not None and buyer.verification_seconds > 0)
    )

`result` there is an `OfferOutcome`, which had no `verification_seconds`. `and` short-circuits,
so the expression only reached that attribute when `price_cents` was positive — which is
exactly and only a `sold` verdict, the one case the check exists for. TG-LioN pays instantly
on most countries (*Congrats +… Add 0.45$*), so the common happy path raised `AttributeError`
between the buyer's word and `settle()`: no sign-out, the run marked **failed**, and every
number left in the batch unoffered.

Everything here runs against the in-memory Telegram and a scratch data directory. No live
account, no live chat, no live sign-out.

The file is in two halves. The first proves the **sale**: both buyers' real receipts, the
instant credit, the rest of the batch, and the credit that lands hours later. The second
proves the **door stays shut** on everything that is not a sale — a duplicate, a refusal, a
reply nobody can read, a receipt missing its price or its window, and a write that fails
half-way through settlement.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.server.config import Settings
from app.server.domain.states import (
    Availability,
    Liveness,
    OfferState,
    RunState,
    SellerRole,
    Transport,
    Verdict,
)
from app.server.infra.db import utcnow
from app.server.infra.models import (
    Account,
    AuditEvent,
    Base,
    Buyer,
    Offer,
    Proxy,
    Sale,
    SaleAdjustment,
    SellerAccount,
    SellRun,
    Task,
)
from app.server.infra.secrets import secret_box
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeAccount, FakeGateway
from app.server.infra.vault import Vault
from app.server.services.selling import run_offers, seed_markers
from app.server.services.settlement import issue_confirm_token

SELLER = "8801600000000"

#: Two buyers, two wordings, two windows. Each `peer_id` is only an id to the fake transport.
BUYERS = {
    "tg_get2": {
        "display_name": "TG GET",
        "bot_handle": "@tg_get2_bot",
        "peer_id": 7727979280,
        #: Deliberately *not* 7200: the receipt's own window has to win over the standing one.
        "verification_seconds": 3600,
    },
    "tglion": {
        "display_name": "TG-LioN | API",
        "bot_handle": "@TGLionAPI_bot",
        "peer_id": 7407502440,
        "verification_seconds": 64800,
    },
}


#: The operator's own receipts, verbatim, 2026-10-12.
def tg_get_receipt(phone: str, price: str = "0.40", window: int = 7200) -> str:
    return (
        "- Account received \n"
        f"- Number • +{phone} [ \U0001f1e8\U0001f1fa ] \n"
        f"- Price ( {price} )\n"
        f"! Account will be automatically verified after {window} seconds •"
    )


def tglion_receipt(phone: str, price: str = "0.45", hours: int = 18) -> str:
    return (
        "Account Received completed-[ \U0001f1f2\U0001f1fd ]\n"
        "⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n"
        f"• Number: +{phone}\n"
        f"• Sell price: {price} USD ✓\n"
        f"• Country wait time: {hours} hrs ✓"
    )


def tglion_credit(phone: str, price: str = "0.45") -> str:
    return f"\U0001f389 Congrats +{phone} Add {price}$"


# --------------------------------------------------------------------- the rig


@pytest.fixture
def env(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_run_e2e_")
    db_path = Path(temp_dir) / "test.db"
    vault_dir = Path(temp_dir) / "vault"
    (vault_dir / "accounts").mkdir(parents=True, exist_ok=True)
    (vault_dir / "sellers").mkdir(parents=True, exist_ok=True)

    db_url = f"sqlite:///{db_path.as_posix()}"
    settings = Settings(
        data_dir=Path(temp_dir),
        vault_dir=vault_dir,
        database_url=db_url,
        # The post-run listening window is its own behaviour with its own coverage, and it
        # sleeps in real seconds. Closed here so the late credit arrives the way it does in
        # production when a run has already finished: through reconciliation.
        run_listen_seconds=0,
    )
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    for module in (
        "app.server.config",
        "app.server.services.selling",
        "app.server.services.settlement",
        "app.server.services.verification",
        "app.server.infra.vault",
    ):
        monkeypatch.setattr(f"{module}.get_settings", lambda: settings)
    # Safe mode stays **on**, as it is in production. A live run opens its own
    # account-scoped defuse window per number (D48), and that is what has to carry the
    # sign-out — not an .env edit. Pinned here rather than assumed: the baseline is read
    # through `app_settings.safe_mode`, which would otherwise fall through to this machine's
    # own settings and make the whole file depend on them (bugs.md §17).
    monkeypatch.setattr("app.server.services.app_settings.safe_mode", lambda: True)

    gateway = FakeGateway()
    set_gateway(gateway)
    secret_box.unlock(b"12345678901234567890123456789012")

    yield {"settings": settings, "vault": Vault(settings), "sf": session_factory, "gw": gateway}

    set_gateway(None)
    secret_box.lock()
    shutil.rmtree(temp_dir, ignore_errors=True)


def _seed(
    env,
    *,
    buyer_key: str = "tglion",
    scripts: dict[str, list[str]],
    verification_seconds: int | None = -1,
) -> str:
    """One sellable account per phone, one connected seller, one buyer with its real markers.

    ``scripts`` maps a phone to the replies that buyer sends when the number goes over.
    """
    vault, sf, gw = env["vault"], env["sf"], env["gw"]
    spec = BUYERS[buyer_key]
    (env["settings"].vault_dir / "sellers" / f"{SELLER}.session").write_bytes(b"seller")

    with sf() as session:
        # Pre-flight refuses a number with no working exit and one that has never proved it
        # can sign in; both are facts about the stock, not about this test.
        exit_ = Proxy(kind="socks5", host="127.0.0.1", port=1080, health="ok")
        session.add(exit_)
        session.flush()
        for phone in scripts:
            folder = vault.account_dir(phone)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "account.session").write_bytes(b"the-auth-key-that-is-the-account")
            (folder / "sidecar.json").write_text(json.dumps({"phone": phone}), encoding="utf-8")
            session.add(
                Account(
                    phone=phone,
                    country_iso="MX",
                    availability=Availability.SELLABLE,
                    liveness=Liveness.ALIVE,
                    proxy_id=exit_.id,
                    last_verified_at=utcnow(),
                    vault_path=str(folder),
                    api_id=12345,
                    api_hash_enc=secret_box.encrypt(
                        "test_api_hash_abc", table="accounts", column="api_hash", row=phone
                    ),
                )
            )
        session.add(
            SellerAccount(
                phone=SELLER,
                label="the operator's own account",
                authorized=True,
                active=True,
                is_default=True,
                role=SellerRole.BOTH,
            )
        )
        buyer = Buyer(
            key=buyer_key,
            display_name=spec["display_name"],
            bot_handle=spec["bot_handle"],
            peer_id=spec["peer_id"],
            active=True,
            live_runs_enabled=True,
            requires_sign_out=True,
            supports_automated_settlement=True,
            transport=Transport.BOT_CHAT,
            verification_seconds=(
                spec["verification_seconds"] if verification_seconds == -1 else verification_seconds
            ),
            # The operator's own script, minus the login-code round trip the in-memory
            # Telegram has nothing to answer with.
            dialogue=[
                {"step": "submit_account"},
                {"step": "await", "kind": "received", "timeout_s": 5},
                {"step": "capture", "field": "quoted_price"},
                {"step": "capture", "field": "verification_deadline"},
                {"step": "sign_out_required"},
                {"step": "await_final", "timeout_s": 2},
                {"step": "classify"},
            ],
        )
        session.add(buyer)
        session.flush()
        # The markers the app actually ships for this buyer, not a hand-rolled pair.
        assert seed_markers(session, buyer) > 0
        token, _ = issue_confirm_token(session, buyer_key=buyer_key, phones=list(scripts))
        session.commit()

    chat = gw.add_chat(spec["peer_id"], handle=spec["bot_handle"])
    chat.replies = dict(scripts)
    for phone in scripts:
        gw.accounts[phone] = FakeAccount()
    gw.set_seller(SELLER, authorized=True)
    return token


async def _run(env, token: str, phones: list[str], buyer_key: str = "tglion"):
    return await run_offers(
        buyer_key=buyer_key,
        phones=phones,
        dry_run=False,
        seller_phone=SELLER,
        actor="test",
        confirm_token=token,
    )


def _why(outcome) -> str:
    """The run's own reason, for a failure message — a crash in the loop leaves no offers,
    and `offers[0]` would then raise over the top of the thing being reported."""
    return outcome.offers[0].detail if outcome.offers else f"no offers; {outcome.stop_reason}"


def _offer(session, phone: str) -> Offer | None:
    return session.scalar(select(Offer).where(Offer.account_phone == phone))


# ------------------------------------------------------------------- the sale


@pytest.mark.parametrize(
    "buyer_key,phone,receipt,cents,window",
    [
        ("tg_get2", "5354852174", tg_get_receipt("5354852174"), 40, 7200),
        ("tglion", "526862462272", tglion_receipt("526862462272"), 45, 64800),
    ],
    ids=["tg_get", "tglion"],
)
@pytest.mark.asyncio
async def test_a_receipt_settles_on_its_own_price_and_its_own_window(
    env, buyer_key, phone, receipt, cents, window
):
    """The whole hand-over, for each buyer's real wording.

    The receipt is an acknowledgement, not a credit — so the account goes (neither buyer pays
    while our session is live) and the sale is written **pending**, on the receipt's own
    figures. TG GET's standing window is 3600 s here and its receipt says 7200; the receipt
    wins, because that is the clock the buyer is actually counting down.
    """
    before = utcnow()
    token = _seed(env, buyer_key=buyer_key, scripts={phone: [receipt]})

    outcome = await _run(env, token, [phone], buyer_key)

    assert outcome.stop_reason == "completed", _why(outcome)
    result = outcome.offers[0]
    # A receipt carries no credit, so the verdict is `unknown` and the acknowledgement — the
    # fact, not the verdict — is what opens the door.
    assert result.verdict is Verdict.UNKNOWN
    assert result.handover_ack is True
    assert result.price_cents is None
    assert result.quoted_price_cents == cents
    assert result.verification_seconds == window
    assert phone in env["gw"].logged_out

    with env["sf"]() as session:
        offer = _offer(session, phone)
        assert offer.signed_out is True
        assert offer.state is OfferState.SETTLED
        assert offer.handover_ack_at is not None
        assert offer.price_cents is None, "a receipt is not a credit"
        assert offer.quoted_price_cents == cents
        deadline = offer.verification_deadline_at
        assert deadline is not None
        assert (
            timedelta(seconds=window - 60) <= deadline - before <= timedelta(seconds=window + 60)
        ), f"the deadline must be the buyer's own {window}s, not its standing window"

        sale = session.scalar(select(Sale).where(Sale.offer_id == offer.id))
        assert sale is not None
        assert sale.price_cents == cents
        assert sale.quoted_price_cents == cents
        assert sale.verified_at is None, "nothing is verified until the buyer credits it"
        assert sale.rejected_at is None
        # The sale carries the same window, anchored to the sale rather than to the moment
        # the read-back re-read the receipt — which is why these two are close rather than
        # identical, and is `reconciliation`'s own documented rule.
        assert (
            timedelta(seconds=window - 60)
            <= sale.verification_deadline_at - before
            <= timedelta(seconds=window + 60)
        )

        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account.availability is Availability.SOLD
        assert account.liveness is Liveness.DEAD
        assert account.held_reason is None
        # The one-way door, and the two things that stand either side of it: the archive is
        # taken and hash-verified *before* the sign-out, and the session files are queued for
        # purging after it. (The in-memory Telegram ends the authorisation without touching
        # the vault, and the purge is a worker task, so the file itself is still on disk here
        # — what is proved is that both halves were recorded.)
        assert offer.archive_manifest, "nothing was signed out without an archive behind it"
        purges = session.scalars(select(Task).where(Task.kind == "purge_sessions")).all()
        assert [t.payload.get("phone") for t in purges] == [phone]

        run = session.scalar(select(SellRun))
        assert run.state is RunState.COMPLETED
        assert run.offered == 1
        actions = set(
            session.scalars(select(AuditEvent.action).where(AuditEvent.entity_id == str(offer.id)))
        )
        assert {"settlement.intent_sign_out", "settlement.signed_out"} <= actions


@pytest.mark.asyncio
async def test_an_instant_credit_runs_to_a_signed_out_account(env):
    """TG-LioN's `Congrats … Add 0.45$` — the reply that used to kill the run (bugs.md §19).

    The credit names no window; the receipt before it does, and that is the one the offer is
    judged on.
    """
    phone = "526862462272"
    token = _seed(env, scripts={phone: [tglion_receipt(phone), tglion_credit(phone)]})

    outcome = await _run(env, token, [phone])

    assert outcome.stop_reason == "completed", _why(outcome)
    result = outcome.offers[0]
    assert result.verdict is Verdict.SOLD
    assert result.price_cents == 45
    assert result.verification_seconds == 64800, "the credit's window comes off the receipt"
    assert phone in env["gw"].logged_out

    with env["sf"]() as session:
        offer = _offer(session, phone)
        assert offer.signed_out is True
        assert offer.verification_deadline_at is not None
        sale = session.scalar(select(Sale).where(Sale.offer_id == offer.id))
        assert sale is not None and sale.price_cents == 45
        assert session.scalar(select(func.count(Sale.id))) == 1
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account.availability is Availability.SOLD
        run = session.scalar(select(SellRun))
        assert run.state is RunState.COMPLETED
        assert run.sold == 1
        assert run.earned_cents == 45


@pytest.mark.asyncio
async def test_the_rest_of_the_batch_is_offered_after_a_sale(env):
    """One account through the door, then the next — which is the whole point of a batch.

    §19's crash took the loop down on the *first* sale, so everything behind it went
    unoffered. Two numbers, two shapes of answer: the first sells outright, the second is
    acknowledged and waits for its credit.
    """
    first, second = "526862462272", "5215512345678"
    token = _seed(
        env,
        scripts={
            first: [tglion_receipt(first), tglion_credit(first)],
            second: [tglion_receipt(second, price="0.50")],
        },
    )

    outcome = await _run(env, token, [first, second])

    assert outcome.stop_reason == "completed", _why(outcome)
    assert [o.phone for o in outcome.offers] == [first, second]
    assert [o.verdict for o in outcome.offers] == [Verdict.SOLD, Verdict.UNKNOWN]
    assert set(env["gw"].logged_out) == {first, second}

    with env["sf"]() as session:
        assert session.scalar(select(func.count(Sale.id))) == 2
        assert _offer(session, second).quoted_price_cents == 50
        run = session.scalar(select(SellRun))
        assert run.state is RunState.COMPLETED
        assert run.offered == 2
        assert run.sold == 1
        assert run.unknown == 1


@pytest.mark.asyncio
async def test_the_later_credit_verifies_the_sale_and_books_no_second_one(env):
    """Eighteen hours later, the money lands. It must find the sale the run already wrote.

    The credit is also *more* than the receipt promised here — 0.50 against 0.45 — so the
    difference is a `SaleAdjustment`, which is how **B19** keeps history truthful: a
    correction is a new row, never an edit of the old one.
    """
    from app.server.services.reconciliation import ingest

    phone = "526862462272"
    token = _seed(env, scripts={phone: [tglion_receipt(phone)]})
    await _run(env, token, [phone])

    with env["sf"]() as session:
        sale_before = session.scalar(select(Sale))
        assert sale_before.price_cents == 45 and sale_before.verified_at is None

        buyer = session.scalar(select(Buyer))
        report = ingest(session, buyer, [tglion_credit(phone, price="0.50")], actor="test")
        session.commit()
        assert report.events_parsed == 1

    with env["sf"]() as session:
        assert session.scalar(select(func.count(Sale.id))) == 1, "no second sale"
        sale = session.scalar(select(Sale))
        assert sale.verified_at is not None
        assert sale.blocked_at is None
        # The figure booked stays, and the difference from it is its own row — **B19**: a
        # correction is a new row, never an edit. The sale is worth what was credited: its
        # *net*, which is what every money screen reads (`ledger.net_sql`). This used to pin
        # `price_cents == 50` as well, and the screens that add the rows then read 0.55.
        assert sale.price_cents == 45
        adjustments = session.scalars(
            select(SaleAdjustment).where(SaleAdjustment.sale_id == sale.id)
        ).all()
        assert len(adjustments) == 1
        assert adjustments[0].delta_cents == 5
        from app.server.services.ledger import net_cents

        assert net_cents(session, sale) == 50
        offer = _offer(session, phone)
        assert offer.verdict is Verdict.SOLD
        assert offer.price_cents == 50, "the offer and the sale must not show two numbers"


# ------------------------------------- the last line is about another number (D29, D31)


@pytest.mark.asyncio
async def test_a_credit_for_another_number_after_this_ones_receipt_still_settles(env):
    """B's receipt, then A's credit: one line each, as both bots post them, unprompted.

    The receipt names this number, so the sign-out is owed on it (**D29**). The last line
    names another number, so it says nothing about this one (**D31**) — and that is all it
    may do: it is not a reason to refuse the door this number's own receipt opened. The run
    used to refuse it (`settlement.reply_is_about_another_account`) and leave the account
    with us, live, which is the one state the buyer will not pay under.
    """
    phone, other = "526862462272", "5215512345678"
    token = _seed(env, scripts={phone: [tglion_receipt(phone), tglion_credit(other)]})

    outcome = await _run(env, token, [phone])

    result = outcome.offers[0]
    assert result.settlement_refused is None, result.detail
    assert env["gw"].logged_out == [phone], "this number's own receipt opens its own door"
    with env["sf"]() as session:
        offer = _offer(session, phone)
        assert offer.signed_out is True
        sale = session.scalar(select(Sale).where(Sale.offer_id == offer.id))
        assert sale is not None and sale.price_cents == 45
        # What the buyer said about *this* number is its receipt, not another number's credit.
        assert other not in (sale.raw_price_line or "")
        assert phone in (sale.raw_price_line or "")


async def _settle_by_hand_after_the_run(env, monkeypatch, phone: str, token: str, *, edit=None):
    """Run once with the run's own door refusing for an unrelated reason — the account busy
    elsewhere — so the offer waits for a person, acknowledged and unsettled. Then do what the
    task behind *Settle* (`POST /offers/{id}/settle`) does: open the window the way a hand
    sign-out does and call the door again. ``edit`` may change the transcript in between.

    Returns the task's answer, or the door's refusal code in its place.
    """
    from app.server import worker
    from app.server.infra.models import Transcript
    from app.server.services import safety, settlement

    real_settle = settlement.settle

    async def _busy(*_args, **_kwargs):
        raise settlement.SettlementRefused(
            "in use by something else", code="settlement.account_in_use"
        )

    monkeypatch.setattr(settlement, "settle", _busy)
    outcome = await _run(env, token, [phone])
    assert outcome.offers[0].settlement_refused == "settlement.account_in_use"
    monkeypatch.setattr(settlement, "settle", real_settle)
    offer_id = outcome.offers[0].offer_id

    if edit is not None:
        with env["sf"]() as session:
            row = session.scalar(select(Transcript).where(Transcript.offer_id == offer_id))
            row.messages = edit(list(row.messages))
            session.commit()

    safety.defuse(phone)
    try:
        return await worker._settle_offer({"offer_id": offer_id})
    except settlement.SettlementRefused as exc:
        return {"signed_out": False, "refused": exc.code}


@pytest.mark.asyncio
async def test_settle_again_is_not_refused_on_a_line_about_another_number(env, monkeypatch):
    """The same evidence at the other door: *Settle* on the offer, which reads the same
    transcript the run's door read."""
    phone, other = "526862462272", "5215512345678"
    token = _seed(env, scripts={phone: [tglion_receipt(phone), tglion_credit(other)]})

    done = await _settle_by_hand_after_the_run(env, monkeypatch, phone, token)

    assert done["signed_out"] is True, done
    assert env["gw"].logged_out == [phone]


@pytest.mark.asyncio
async def test_without_this_numbers_receipt_a_line_about_another_number_still_refuses(
    env, monkeypatch
):
    """The guard **D31** put on the door stands where it was written for.

    The same row with this number's receipt taken off its transcript: what is left on file
    is a line about another number, and nothing about this one. The door refuses, as it did.
    """
    phone, other = "526862462272", "5215512345678"
    token = _seed(env, scripts={phone: [tglion_receipt(phone), tglion_credit(other)]})

    def _without_the_receipt(messages: list[dict]) -> list[dict]:
        return [m for m in messages if "Account Received" not in str(m.get("text"))]

    done = await _settle_by_hand_after_the_run(
        env, monkeypatch, phone, token, edit=_without_the_receipt
    )

    assert done == {"signed_out": False, "refused": "settlement.reply_is_about_another_account"}
    assert env["gw"].logged_out == []


# ---------------------------------------------------------- a dry run files nothing


@pytest.mark.asyncio
async def test_a_dry_run_told_the_country_is_full_does_not_close_it(env):
    """A rehearsal hears *This country is full* in answer to the opener.

    A dry run files nothing (WORKFLOWS §5b): no outcome, no refusal — and no buyer capacity
    either. The capacity row it wrote shut the country for this buyer for twenty-four hours,
    and every live run obeys that row at its pre-flight.
    """
    from app.server.infra.models import CountryCapacity

    phone = "526862462272"
    _seed(env, scripts={phone: []})
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        buyer.dialogue = [
            {"step": "send", "text": "/sell"},
            {"step": "await", "kind": "prompt", "timeout_s": 5},
            *buyer.dialogue,
        ]
        session.commit()
    env["gw"].chat(BUYERS["tglion"]["peer_id"]).replies = {"/sell": ["This country is full"]}

    outcome = await run_offers(
        buyer_key="tglion", phones=[phone], dry_run=True, seller_phone=SELLER, actor="test"
    )

    assert outcome.offers[0].verdict is Verdict.COUNTRY_FULL, outcome.offers[0].detail
    assert [text for _peer, text in env["gw"].sent] == ["/sell"], "a rehearsal sends no number"
    with env["sf"]() as session:
        assert session.scalars(select(CountryCapacity)).all() == []


# -------------------------------------------------------------- the door shuts


@pytest.mark.parametrize(
    "reply,verdict",
    [
        ("\U0001f44e Number already exists", Verdict.DUPLICATE),
        ("❄️ Freeze +526862462272 No Add", Verdict.REJECTED),
        ("something no marker in this app has ever been taught to read", Verdict.UNKNOWN),
        ("[⚠️]-Send Password [two-step]", Verdict.NEEDS_2FA),
        # A receipt whose price never arrived: nothing is owed, so nothing was handed over.
        ("Account Received completed-[ \U0001f1f2\U0001f1fd ]\n• Number: +526862462272", None),
        # The buyer said nothing at all — a wait that ran out, which is not an acceptance.
        ("", Verdict.UNKNOWN),
    ],
    ids=[
        "duplicate",
        "refusal",
        "unreadable",
        "needs_2fa",
        "receipt_without_a_price",
        "silence",
    ],
)
@pytest.mark.asyncio
async def test_an_answer_that_is_not_a_sale_signs_nothing_out(env, reply, verdict):
    """The six ways an offer ends without a hand-over. Each one keeps the credential.

    A duplicate is the sharpest of them (**§14**, **§17**): the buyer is saying the number is
    spent *for this buyer*, not that it is holding the account, and a sign-out on that word
    destroys an account nobody bought. Silence is the quietest — an `await` that ran out
    says nothing about where the account is, and nothing is what it must change.
    """
    phone = "526862462272"
    token = _seed(env, scripts={phone: [reply] if reply else []})

    outcome = await _run(env, token, [phone])

    assert outcome.offers[0].handover_ack is False
    if verdict is not None:
        assert outcome.offers[0].verdict is verdict
    assert env["gw"].logged_out == [], "nothing may be signed out on this answer"

    with env["sf"]() as session:
        offer = _offer(session, phone)
        assert offer.signed_out is False
        assert offer.handover_ack_at is None
        assert session.scalar(select(func.count(Sale.id))) == 0
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account.availability is not Availability.SOLD
        assert (
            env["vault"].account_dir(phone) / "account.session"
        ).read_bytes() == b"the-auth-key-that-is-the-account"


@pytest.mark.asyncio
async def test_a_receipt_with_no_window_anywhere_signs_nothing_out(env):
    """Acceptance alone is not enough: a price **and** a clock, or the door stays shut.

    TG-LioN's receipt for an instant country names no wait time, and the fallback is the
    buyer's standing window — so this is the case where neither exists.
    """
    phone = "526862462272"
    receipt = (
        "Account Received completed-[ \U0001f1f2\U0001f1fd ]\n"
        f"• Number: +{phone}\n"
        "• Sell price: 0.45 USD ✓"
    )
    token = _seed(env, scripts={phone: [receipt]}, verification_seconds=None)

    outcome = await _run(env, token, [phone])

    assert outcome.offers[0].handover_ack is False
    assert env["gw"].logged_out == []
    with env["sf"]() as session:
        offer = _offer(session, phone)
        assert offer.signed_out is False
        assert "timeframe" in (offer.error_detail or "")
        assert session.scalar(select(func.count(Sale.id))) == 0


@pytest.mark.asyncio
async def test_a_write_that_fails_never_falls_through_to_a_sign_out(env, monkeypatch):
    """Settlement writes the sale *before* it touches the credential, and for this reason.

    If the books cannot be written there is no record for the account to have gone against,
    so the one-way door must not open. The failure is injected at the sale write — the first
    persistence step, which the door makes through `ledger.book` — and the credential has to
    survive it intact.
    """

    def _explode(*_args, **_kwargs):
        raise RuntimeError("the sale could not be written")

    phone = "526862462272"
    token = _seed(env, scripts={phone: [tglion_receipt(phone)]})
    monkeypatch.setattr("app.server.services.ledger.book", _explode)

    outcome = await _run(env, token, [phone])

    assert env["gw"].logged_out == [], "a failed write must never reach `log_out`"
    assert outcome.stop_reason == "error", "and the run stops rather than carrying on blind"
    with env["sf"]() as session:
        offer = _offer(session, phone)
        assert offer.signed_out is False
        assert session.scalar(select(func.count(Sale.id))) == 0
        # Acknowledged but not settled: held for a person, never back into the sellable pool.
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account.availability is Availability.HELD
        assert (
            env["vault"].account_dir(phone) / "account.session"
        ).read_bytes() == b"the-auth-key-that-is-the-account"


@pytest.mark.asyncio
async def test_a_stop_between_accounts_leaves_the_rest_unoffered(env, monkeypatch):
    """OPERATIONS §3: a run finishes the account it is on and halts — never mid-settlement.

    The stop is requested at the point the loop publishes its tally, which is after the first
    account has been all the way through the door and before the second is picked up.
    """
    from app.server.infra.db import session_scope
    from app.server.services import selling as selling_module

    first, second = "526862462272", "5215512345678"
    token = _seed(
        env,
        scripts={first: [tglion_receipt(first)], second: [tglion_receipt(second)]},
    )

    real_publish = selling_module._publish_progress

    def _publish_then_ask_to_stop(run_id, outcome):
        real_publish(run_id, outcome)
        if len(outcome.offers) == 1:
            with session_scope() as session:
                selling_module.request_stop(session, run_id, actor="test")

    monkeypatch.setattr(selling_module, "_publish_progress", _publish_then_ask_to_stop)

    outcome = await _run(env, token, [first, second])

    assert outcome.stop_reason != "completed"
    assert [o.phone for o in outcome.offers] == [first], "the second number was never offered"
    assert env["gw"].logged_out == [first], "and the first still finished going through"

    with env["sf"]() as session:
        assert _offer(session, second) is None
        run = session.scalar(select(SellRun))
        assert run.state is RunState.STOPPED
        assert session.scalar(select(func.count(Sale.id))) == 1
