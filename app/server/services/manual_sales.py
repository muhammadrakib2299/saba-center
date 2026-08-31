"""Selling one account by hand.

Sometimes the operator sells outside the run: a buyer's mini app, a bot whose dialogue has
not been captured yet, a single number that deserves a look. The app still has three jobs
on that path:

1. **Hand over what the buyer needs** — the number, and the login code Telegram sends to
   the account while the buyer signs in (``verification.read_login_code``).
2. **Keep the books** — the sale is a row in integer cents with the buyer named, exactly
   like an automated one (**B12**, **B17**). An account sold by hand and not recorded is
   spent stock that looks sellable.
3. **Walk through the same door** — if the buyer needs the account signed out to pay
   (**B7b**), the sign-out runs through settlement with a confirmation token, an archive
   and the single ``log_out`` call site. There is no second, quieter way to destroy a
   credential just because a human is at the keyboard.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError
from ..domain.phones import country_name, mask
from ..domain.states import Availability, OfferState, RunState, Verdict
from ..infra.db import utcnow
from ..infra.models import BuyerCountryPrice, Offer, Sale, SellRun, Transcript
from . import audit, inventory, safety, settlement
from .buyers import get_buyer

#: What to tell the operator to do, per buyer, in the buyer's own words.
ENTRY_HINTS: dict[str, str] = {
    "tglion": "Open @TGLionAPI_bot, press “Sell Account”, then send the number.",
    "tg_get2": "Open @tg_get2_bot and simply send the number — there is no command.",
    "newone": "Open @Virtual_Nuumberr_bot → Open App → “＋ Sell account”, then enter the number.",
}

SELLABLE_BY_HAND = frozenset(
    {
        Availability.SELLABLE,
        Availability.UNVERIFIED,
        Availability.HELD,
        Availability.LOCKED_2FA,
        Availability.OFFERED,
    }
)


def preview(session: Session, phone: str, buyer_key: str, *, sign_out: bool) -> dict:
    """Everything the manual-sale panel shows before the operator records anything."""
    account = inventory.get_account(session, phone)
    buyer = get_buyer(session, buyer_key)

    warnings: list[str] = []
    blockers: list[str] = []
    if account.availability is Availability.SOLD:
        blockers.append("This account is already sold.")
    elif account.availability not in SELLABLE_BY_HAND:
        blockers.append(f"An account that is {account.availability} cannot be sold.")
    if account.last_verified_at is None:
        warnings.append("Never verified — the buyer may find it dead. Verify first if you can.")
    if account.twofa_present and not account.twofa_password_enc:
        warnings.append(
            "Two-step verification is set and no password is stored. A buyer that asks for it "
            "will refuse."
        )
    if not buyer.active:
        warnings.append(
            f"{buyer.display_name} is marked inactive here; the sale is still recorded."
        )

    price_row = (
        session.get(BuyerCountryPrice, (buyer.id, account.country_iso))
        if account.country_iso
        else None
    )
    age = int((utcnow() - price_row.observed_at).total_seconds()) if price_row is not None else None

    # Safe mode stays ON globally; the sign-out itself opens a short, account-scoped
    # release window when it is queued (safety.defuse), so the preview can always offer it.
    sign_out_blockers: list[str] = []
    token = phrase = expires = None
    if sign_out and not blockers and not sign_out_blockers:
        token, _ = settlement.issue_confirm_token(session, buyer_key=buyer.key, phones=[phone])
        phrase = buyer.display_name
        expires = utcnow() + settlement.CONFIRM_TTL

    # What the row on Inventory already knew and this panel did not ask.
    #
    # The ritual below opens with "copy the number and paste it to the buyer" and only
    # reaches Telegram at step 2. So an account whose exit is down let the operator hand a
    # number to a buyer and *then* discover it: on 2026-08-31 step 2 answered "Could not
    # connect as …: Connection to Telegram failed 5 time(s)" after the number was already
    # sent. The verdict is not a blocker — a sale agreed out of band is still a sale worth
    # recording, and `record()` never dials — but it must be on screen before step 1.
    from . import readiness as readiness_service

    health = readiness_service.for_account(session, account)

    return {
        "buyer": buyer.key,
        "display_name": buyer.display_name,
        "buyer_handle": buyer.bot_handle,
        "ready": health.ready,
        "readiness_blocker": health.blocker.key if health.blocker else None,
        "readiness_checks": [
            {"key": check.key, "label": check.label, "ok": check.ok, "detail": check.detail}
            for check in health.checks
        ],
        "entry_hint": ENTRY_HINTS.get(buyer.key, f"Open {buyer.bot_handle} and submit the number."),
        "phone": account.phone,
        "phone_masked": mask(account.phone),
        "country_iso": account.country_iso,
        "country_name": country_name(account.country_iso),
        "suggested_price_cents": price_row.price_cents if price_row is not None else None,
        "price_age_seconds": age,
        "requires_sign_out": bool(buyer.requires_sign_out),
        "verification_seconds": buyer.verification_seconds,
        "can_sign_out_now": not sign_out_blockers and not blockers,
        "sign_out_blockers": sign_out_blockers,
        "twofa_present": bool(account.twofa_present),
        "twofa_password_stored": account.twofa_password_enc is not None,
        "warnings": warnings,
        "blockers": blockers,
        "confirm_token": token,
        "confirmation_phrase": phrase,
        "confirm_expires_at": expires,
    }


def verification_window(buyer, note: str | None) -> int | None:
    """How long this sale actually has, in seconds.

    ``buyers.verification_seconds`` is one number for the whole buyer, and for TG-Lion that
    is wrong: its receipt quotes a **per-country** wait — *"Country wait time: 6 hrs"* for
    Suriname against the buyer-wide 18. A sale recorded by hand therefore counted down to a
    deadline twelve hours later than the one the buyer had just stated, which is the
    difference between "chase this now" and "it is fine".

    The buyer's own receipt settles it, and the panel already asks for it: the note field's
    placeholder is *"paste the buyer's confirmation line"*. When that line parses as a
    receipt carrying a window, it wins — it is evidence, not a default. Anything else falls
    back to the buyer's figure, which is all we had before.

    The automated path has always done this (``selling.py`` uses the parsed reply's
    ``verification_seconds``); only the manual path was guessing.
    """
    from ..domain.buyer_messages import parse_event

    if note and note.strip():
        event = parse_event(note)
        if event is not None and event.verification_seconds:
            return event.verification_seconds
    return buyer.verification_seconds or None


def record(
    session: Session,
    phone: str,
    *,
    buyer_key: str,
    price_cents: int,
    quoted_price_cents: int | None = None,
    note: str | None = None,
    sign_out: bool = False,
    confirm_token: str | None = None,
    actor: str = "operator",
) -> dict:
    """Write the sale, mark the account sold, and — only if asked and only with a token —
    queue the sign-out through settlement.

    Returns ``{"offer_id", "sale_id", "availability", "sign_out_task_id"}``.
    """
    account = inventory.get_account(session, phone)
    buyer = get_buyer(session, buyer_key)

    if account.availability not in SELLABLE_BY_HAND:
        raise ConflictError(
            f"An account that is {account.availability} cannot be recorded as sold."
        )
    if sign_out:
        if not confirm_token:
            raise ConflictError(
                "Signing out needs the confirmation from the preview.",
                code="run.confirm_token_invalid",
            )
        settlement.verify_confirm_token(session, confirm_token, buyer_key=buyer.key, phones=[phone])
        # Safe mode stays on globally; the sign-out runs inside a short, account-scoped
        # release window that settlement re-locks the instant it finishes. Open it here so
        # the queued settle_offer task can pass the guard when the worker picks it up.
        safety.defuse(phone)

    now = utcnow()
    window_seconds = verification_window(buyer, note)
    run = SellRun(
        buyer_id=buyer.id,
        state=RunState.COMPLETED,
        dry_run=False,
        params={"phones": [phone], "manual": True},
        confirm_token_hash=settlement.account_set_hash([phone]) if sign_out else None,
        candidate_count=1,
        offered=1,
        sold=1,
        earned_cents=price_cents,
        stop_reason="manual",
        started_at=now,
        ended_at=now,
    )
    session.add(run)
    session.flush()

    offer = Offer(
        run_id=run.id,
        account_id=account.id,
        account_phone=account.phone,
        buyer_id=buyer.id,
        state=OfferState.CLASSIFIED if sign_out else OfferState.SETTLED,
        verdict=Verdict.SOLD,
        quoted_price_cents=quoted_price_cents,
        price_cents=price_cents,
        price_source="manual",
        dry_run=False,
        sign_out_required=bool(buyer.requires_sign_out),
        source="manual",
        sent_at=now,
        replied_at=now,
        settled_at=None if sign_out else now,
        reviewed_at=now,
        verification_deadline_at=(
            now + timedelta(seconds=window_seconds) if window_seconds else None
        ),
    )
    session.add(offer)
    session.flush()

    session.add(
        Transcript(
            offer_id=offer.id,
            messages=[
                {
                    "direction": "system",
                    "text": f"Sold by hand to {buyer.display_name} by {actor}.",
                    "at": now.isoformat(),
                },
                *(
                    [{"direction": "system", "text": f"Note: {note}", "at": now.isoformat()}]
                    if note
                    else []
                ),
            ],
            raw_reply=note or "",
        )
    )

    # What the buyer was advertising for this country at the moment of sale. The preview
    # already reads exactly this row and shows it as the suggested price, so the operator
    # sold against a number the app was displaying — and then the sale recorded no quote at
    # all, because the screen never sent one back.
    #
    # An empty `quoted_price_cents` is not neutral: the Sales page reads it as "nothing was
    # underpaid" and reports *every sale paid what was quoted*, having compared nothing. A
    # buyer paying under its own advertised rate would be invisible, and noticing that is
    # most of why prices are collected. Recorded here so the comparison is real.
    if quoted_price_cents is None and account.country_iso:
        listed = session.get(BuyerCountryPrice, (buyer.id, account.country_iso))
        # A delisted country is not on offer at any price, so it is not a quote either.
        if listed is not None and listed.delisted_at is None:
            quoted_price_cents = listed.price_cents

    sale = Sale(
        offer_id=offer.id,
        buyer_id=buyer.id,
        account_phone=account.phone,
        account_country_iso=account.country_iso,
        price_cents=price_cents,
        quoted_price_cents=quoted_price_cents,
        price_source="manual",
        raw_price_line=note,
        sold_at=now,
        verification_deadline_at=offer.verification_deadline_at,
        source="manual",
    )
    session.add(sale)
    session.flush()

    inventory.record_manual_sale_state(session, account, offer_id=offer.id, actor=actor)
    audit.record(
        session,
        action="sale.recorded_manually",
        actor=actor,
        entity_type="sale",
        entity_id=sale.id,
        run_id=run.id,
        after={
            "phone": account.phone,
            "buyer": buyer.key,
            "price_cents": price_cents,
            "quoted_price_cents": quoted_price_cents,
            "sign_out_requested": sign_out,
        },
        note=note,
    )

    task_id = None
    if sign_out:
        from ..worker import enqueue

        task = enqueue(
            session,
            "settle_offer",
            {"offer_id": offer.id},
            idempotency_key=f"settle:{offer.id}",
            account_id=account.id,
        )
        task_id = task.id

    return {
        "offer_id": offer.id,
        "sale_id": sale.id,
        "availability": account.availability.value,
        "sign_out_task_id": task_id,
    }


def recent(session: Session, limit: int = 20) -> list[Offer]:
    return list(
        session.scalars(
            select(Offer).where(Offer.source == "manual").order_by(Offer.id.desc()).limit(limit)
        )
    )
