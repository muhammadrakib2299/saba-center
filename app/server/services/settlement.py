"""The one-way door.

The only sequence in this system that cannot be undone. `log_out()` deletes the `.session`
file and the auth key inside it *is* the account, so there is no retry that recovers it.

**The order is the design.** The sale is written *before* the account is destroyed:

    1. assert     the account is in the run's confirmation token, the reply came from the
                  pinned peer, this is not a dry run, safe mode is off
    2. WRITE      the sale, in one transaction, with the price in integer cents
    3. ARCHIVE    copy the pair, fsync, hash, verify by re-reading
    4. LOG OUT    the single call site of AccountSession.log_out in the codebase
    5. FINALISE   mark the account sold, schedule the session purge
    6. EMIT       progress

A crash at step 2 leaves a recorded sale with a live account: detectable by reconciliation,
re-runnable, and the money is safe. The reverse ordering would leave a destroyed account
with no record of the money, which is unrecoverable. **Order the steps so a crash costs the
cheap half.**

Every step is journaled on the offer, so recovery knows exactly where it stopped.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.errors import AppError, NoExitError
from ..domain.states import (
    DESTRUCTIVE_VERDICTS,
    AccountEventKind,
    Availability,
    Liveness,
    OfferStage,
    OfferState,
    Verdict,
)
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Buyer, Offer, Sale, SellRun, SettingRow
from ..infra.vault import Vault, atomic_copy, sha256_file
from . import audit, ledger, safety, verification

log = get_logger("settlement")

CONFIRM_TOKEN_KEY = "settlement.token_secret"
CONFIRM_TTL = timedelta(minutes=5)


class SettlementRefused(AppError):
    """A precondition for destroying a credential did not hold. Nothing was touched."""

    code = "settlement.refused"
    http_status = 409
    title = "Settlement refused"


# ------------------------------------------------------------ confirm tokens


def _secret(session: Session) -> bytes:
    row = session.get(SettingRow, CONFIRM_TOKEN_KEY)
    if row is None:
        import secrets as pysecrets

        value = pysecrets.token_hex(32)
        session.add(SettingRow(key=CONFIRM_TOKEN_KEY, value=value, updated_by="system"))
        return value.encode()
    return str(row.value).encode()


def account_set_hash(phones: list[str]) -> str:
    """Order-independent fingerprint of exactly which accounts may be destroyed."""
    payload = "|".join(sorted(set(phones)))
    return hashlib.sha256(payload.encode()).hexdigest()


def issue_confirm_token(session: Session, *, buyer_key: str, phones: list[str]) -> tuple[str, str]:
    """Returns (token, set_hash).

    The token binds a run to *this* set of accounts. If the UI's list and the server's list
    ever disagree, the run is refused rather than run against the wrong stock (**B15**).
    """
    set_hash = account_set_hash(phones)
    issued = utcnow().isoformat()
    body = json.dumps(
        {
            "buyer": buyer_key,
            "set": set_hash,
            "issued": issued,
            "count": len(set(phones)),
            # What makes "single use" true rather than intended. Without it the token is an
            # HMAC over facts that do not change, so it verifies as often as it is presented.
            "nonce": secrets.token_hex(16),
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    signature = hmac.new(_secret(session), body.encode(), hashlib.sha256).hexdigest()
    return f"{signature}.{body}", set_hash


@dataclass(frozen=True, slots=True)
class TokenClaims:
    buyer_key: str
    set_hash: str
    count: int


def verify_confirm_token(
    session: Session, token: str, *, buyer_key: str, phones: list[str]
) -> TokenClaims:
    try:
        signature, body = token.split(".", 1)
        claims = json.loads(body)
    except (ValueError, json.JSONDecodeError) as exc:
        raise SettlementRefused(
            "That confirmation is not readable.", code="run.confirm_token_invalid"
        ) from exc

    expected = hmac.new(_secret(session), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise SettlementRefused(
            "That confirmation was not issued by this server.", code="run.confirm_token_invalid"
        )

    from datetime import datetime

    issued = datetime.fromisoformat(claims["issued"])
    if utcnow() - issued > CONFIRM_TTL:
        raise SettlementRefused(
            "That confirmation has expired. Preview the run again.",
            code="run.confirm_token_invalid",
        )
    if claims["buyer"] != buyer_key:
        raise SettlementRefused(
            "That confirmation was issued for a different buyer.",
            code="run.confirm_token_invalid",
        )
    if claims["set"] != account_set_hash(phones):
        raise SettlementRefused(
            "The accounts changed since you confirmed. Preview the run again.",
            code="run.confirm_token_invalid",
        )
    # Spent last, after every other refusal. A token turned away for naming the wrong buyer
    # or the wrong accounts has not been *used* -- burning it there would mean a mistyped run
    # costs the operator the confirmation they still need, and would hand anyone a way to
    # invalidate a pending run by replaying it wrongly.
    if not _spend_nonce(session, claims.get("nonce"), issued):
        raise SettlementRefused(
            "That confirmation has already been used. Preview the run again.",
            code="run.confirm_token_invalid",
        )
    return TokenClaims(claims["buyer"], claims["set"], int(claims["count"]))


#: Where spent confirmations are remembered. A settings row rather than a set in memory: the
#: window is five minutes, and a restart inside it would otherwise reopen every token issued
#: before it -- which is exactly the moment an operator is most likely to retry something.
_SPENT_NONCES_KEY = "settlement.spent_confirm_nonces"


def _spend_nonce(session: Session, nonce: str | None, issued) -> bool:
    """Record a confirmation as used. ``False`` when it had already been spent.

    Tokens older than :data:`CONFIRM_TTL` are dropped on the way past: one that can no longer
    be verified cannot be replayed either, so remembering it buys nothing and the row would
    grow without bound.
    """
    if not nonce:
        # A token minted before this existed. Older than the five-minute TTL by the time this
        # ships, so it cannot be presented -- and refusing it outright would be a worse answer
        # than letting the TTL do its job.
        return True
    now = utcnow()
    row = session.get(SettingRow, _SPENT_NONCES_KEY)
    stored = row.value if row is not None and isinstance(row.value, dict) else {}

    from datetime import datetime

    fresh: dict[str, str] = {}
    for key, when in stored.items():
        try:
            if now - datetime.fromisoformat(when) <= CONFIRM_TTL:
                fresh[key] = when
        except (TypeError, ValueError):  # pragma: no cover - a torn row is simply dropped
            continue

    if nonce in fresh:
        return False
    fresh[nonce] = issued.isoformat()
    if row is None:
        session.add(SettingRow(key=_SPENT_NONCES_KEY, value=fresh))
    else:
        row.value = fresh
    session.flush()
    return True


# ------------------------------------------------------------------ the door


@dataclass
class SettlementResult:
    phone: str
    signed_out: bool
    sale_id: int | None
    price_cents: int
    step_reached: str
    detail: str = ""


def _receipt_for_this_number(transcript, phone: str):
    """The buyer's receipt naming ``phone``, off this offer's own transcript, or ``None``.

    The same reading the run makes before it says a sign-out is owed
    (`selling._handover_acknowledged`): a receipt, parsed as a fact, whose number is this one.
    """
    from .selling import _handover_acknowledged

    if transcript is None:
        return None
    return _handover_acknowledged(list(transcript.messages or []), phone)


def _refuse_on_a_reply_about_someone_else(session: Session, offer: Offer) -> None:
    """Refuse when the stored reply is plainly about a different account.

    The classifier matches words; the phone number in those words is a separate fact. A
    buyer that confirms one account per line will sooner or later put someone else's
    ``Congrats`` in front of us while we are waiting, and a marker cannot tell the
    difference. Reading the number back off the evidence is how it can.

    **Unless this number's own receipt is on the same transcript** (2026-11-18). The stored
    reply is only the *last* line the buyer said, and the same bots that confirm other
    accounts unprompted do it after our receipt as readily as before it: TG-LioN's receipt for
    this number, then its credit for another one, and this read refused the sign-out the
    receipt had made owed (**D29**). A line about another number tells us nothing about this
    one (**D31**) — not that it was sold, and not that it was not. The door then stands on the
    receipt, which names this number, as `check_sign_out_eligibility` already requires.
    """
    from ..domain.buyer_messages import parse_event
    from ..infra.models import Transcript

    transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
    if transcript is None or not transcript.raw_reply:
        return
    event = parse_event(transcript.raw_reply)
    if event is None or not event.phone or event.phone == offer.account_phone:
        return
    if _receipt_for_this_number(transcript, offer.account_phone) is not None:
        log.info(
            "settlement.last_line_about_another_number",
            offer_id=offer.id,
            phone=offer.account_phone,
            named=event.phone,
        )
        return
    raise SettlementRefused(
        f"The reply on file names {event.phone}, not {offer.account_phone}. Refusing to "
        "sign out an account on someone else's confirmation.",
        code="settlement.reply_is_about_another_account",
    )


def _what_the_buyer_said(session: Session, offer_id: int) -> str | None:
    """The buyer's own sentence about this number, off the transcript this run already kept.

    ``Sale.raw_price_line`` is the sentence behind the figure, and it is what the *Buyer said*
    column on Sales and on Inventory's Sold view reads. Reconciliation has written it since P2
    — from the credit it reads out of a chat — and this path, the one every automated sale goes
    through, wrote ``None``. So a run sale showed **nothing recorded** with the buyer's receipt
    sitting in the transcript two tables away: three of the operator's four sold numbers said
    it on 10 September, and the fourth only spoke because it was sold by hand and the note was
    typed in.

    The reply on file is the receipt (``Account Received completed … Sell price: 0.90 USD``) or
    the refusal that came instead. Truncated to 500 like the other two call sites, and ``None``
    when there is genuinely nothing — a silence still reads as a silence.
    """
    from ..domain.buyer_messages import parse_event
    from ..infra.models import Transcript

    transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer_id))
    said = (transcript.raw_reply or "").strip() if transcript is not None else ""
    # The last line can be about another number — a credit the buyer posted for somebody
    # else after this number's receipt (2026-11-18). That is not what it said about this one,
    # and the *Buyer said* column would show it as if it were; this number's receipt is.
    offer = session.get(Offer, offer_id)
    event = parse_event(said) if said else None
    if (
        offer is not None
        and event is not None
        and event.phone
        and event.phone != offer.account_phone
    ):
        receipt = _receipt_for_this_number(transcript, offer.account_phone)
        said = (receipt.raw if receipt is not None else "").strip()
    return said[:500] or None


def _journal(offer: Offer, step: str) -> None:
    offer.error_code = None
    offer.error_detail = f"settlement:{step}"


def _step_aside(phone: str, owner: str, lease_owner: str | None) -> None:
    """Shut the window and give the hold back when the door refuses after taking them.

    A run's hold is the run's to give back (``lease_owner``), after the rest of the account's
    turn; one this call took for itself is returned here, rather than left to its expiry.
    """
    safety.relock(phone)
    if lease_owner is None:
        verification.release_lease_held_by(phone, owner)


@dataclass(frozen=True, slots=True)
class SignOutEligibility:
    eligible: bool
    reason: str
    code: str = "settlement.eligible"
    price_cents: int = 0
    verification_deadline_at: datetime | None = None


def check_sign_out_eligibility(
    session: Session,
    offer: Offer,
    buyer: Buyer | None = None,
) -> SignOutEligibility:
    """Centralized safety check: an account may ONLY be signed out after explicit buyer
    acceptance, valid payment amount, and valid payment/verification timeframe have been
    verified.

    Every other outcome keeps the Telegram account logged in.
    """
    if buyer is None:
        buyer = session.get(Buyer, offer.buyer_id)
    buyer_name = buyer.display_name if buyer else "The buyer"

    # 1. Conflicting / non-acceptance verdicts
    if offer.verdict is Verdict.DUPLICATE:
        return SignOutEligibility(
            False,
            f"{buyer_name} reported this number as duplicate. A duplicate response must never "
            "trigger an account logout or sign-out operation.",
            code="settlement.duplicate_rejection",
        )
    if offer.verdict is Verdict.REJECTED:
        return SignOutEligibility(
            False,
            "The buyer refused this number. Nothing is signed out on a refusal.",
            code="settlement.refused_by_buyer",
        )
    if offer.verdict in (Verdict.COUNTRY_FULL, Verdict.NEEDS_2FA, Verdict.FAILED):
        return SignOutEligibility(
            False,
            f"Offer ended with {offer.verdict.value}. Nothing is signed out on this outcome.",
            code="settlement.wrong_verdict",
        )
    if offer.dry_run:
        return SignOutEligibility(
            False,
            "This offer was made in a dry run. Nothing may be signed out.",
            code="settlement.dry_run",
        )

    # 2. Explicit buyer acceptance
    on_handover = offer.handover_ack_at is not None
    is_sold = offer.verdict is Verdict.SOLD
    is_manual = offer.source == "manual"
    if not is_sold and not on_handover and not is_manual:
        return SignOutEligibility(
            False,
            f"Only an explicit buyer acceptance or sold verdict may settle; "
            f"this is {offer.verdict} with no acknowledgement.",
            code="settlement.wrong_verdict",
        )

    # 3. Standing buyer requirement & automated settlement support
    if on_handover and not is_sold and not is_manual and buyer and not buyer.requires_sign_out:
        return SignOutEligibility(
            False,
            f"{buyer_name} acknowledged this number, but is not marked as requiring a sign-out. "
            "Nothing may be destroyed on a receipt alone.",
            code="settlement.sign_out_not_required",
        )
    if buyer and not buyer.supports_automated_settlement and offer.source != "manual":
        return SignOutEligibility(
            False,
            f"A run may not settle with {buyer_name}, so it does not sign this account out. "
            "Turning on Live runs on the Buyers page allows it.",
            code="buyer.settlement_not_automated",
        )

    # 4. Expected payment amount must be positive
    price_cents = (
        offer.price_cents
        if (offer.price_cents is not None and offer.price_cents > 0)
        else (
            offer.quoted_price_cents
            if (offer.quoted_price_cents is not None and offer.quoted_price_cents > 0)
            else 0
        )
    )
    if price_cents <= 0:
        return SignOutEligibility(
            False,
            f"Missing required payment amount: buyer acceptance did not provide a valid payment "
            f"amount for {offer.account_phone}.",
            code="settlement.missing_payment_amount",
        )

    # 5. Payment or verification timeframe must be present
    deadline = offer.verification_deadline_at
    if deadline is None and buyer and buyer.verification_seconds and buyer.verification_seconds > 0:
        deadline = utcnow() + timedelta(seconds=buyer.verification_seconds)
    if deadline is None:
        return SignOutEligibility(
            False,
            f"Missing required payment/verification timeframe: no timeframe or deadline provided "
            f"by buyer or record for {offer.account_phone}.",
            code="settlement.missing_timeframe",
        )

    return SignOutEligibility(
        True,
        "All acceptance and payment requirements verified",
        code="settlement.eligible",
        price_cents=price_cents,
        verification_deadline_at=deadline,
    )


async def settle(
    offer_id: int, *, actor: str = "worker", lease_owner: str | None = None
) -> SettlementResult:
    """Take one classified offer through the door.

    Idempotent by step: re-running after a crash resumes where the journal stopped and
    never double-writes a sale or double-signs-out.

    ``lease_owner`` is passed by a run settling its own offer inline, so the hold it already
    has on the account is *renewed* here rather than refused. Called on its own — the
    ``settle_offer`` task — it mints its own, named after the offer so a retry re-takes the
    same hold instead of queueing behind itself.
    """
    settings = get_settings()

    # --- 1. assert -------------------------------------------------------
    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        if offer is None:
            raise SettlementRefused(f"No offer {offer_id}.")
        if offer.signed_out:
            return SettlementResult(
                offer.account_phone, True, None, offer.price_cents or 0, "already_settled"
            )
        if safety.active(offer.account_phone):
            raise SettlementRefused(
                "Safe mode is on. A manual sign-out opens a short release window "
                "around the operation and re-locks it afterwards; one is not open "
                "for this account right now.",
                code="telegram.safe_mode",
            )

        buyer = session.get(Buyer, offer.buyer_id)
        if buyer is None:
            raise SettlementRefused(f"No buyer found for offer {offer_id}.")

        # Check centralized sign-out eligibility
        eligibility = check_sign_out_eligibility(session, offer, buyer)
        if not eligibility.eligible:
            log.warning(
                "settlement.ineligible_for_signout",
                offer_id=offer_id,
                phone=offer.account_phone,
                reason=eligibility.reason,
                code=eligibility.code,
            )
            raise SettlementRefused(eligibility.reason, code=eligibility.code)

        run = session.get(SellRun, offer.run_id) if offer.run_id else None
        if run is None or not run.confirm_token_hash:
            raise SettlementRefused(
                "This run carries no confirmation token; nothing may be destroyed.",
                code="run.confirm_token_invalid",
            )
        if offer.account_phone not in (run.params.get("phones") or []):
            raise SettlementRefused(
                "This account is not in the run's confirmed set.",
                code="run.confirm_token_invalid",
            )

        account = session.scalar(select(Account).where(Account.phone == offer.account_phone))
        if account is None:
            raise SettlementRefused("The account is no longer in inventory.")

        _refuse_on_a_reply_about_someone_else(session, offer)

        # One number, one sale, per buyer (`ledger`). A credit for this number under another
        # offer is the end of the pair's story, and this door does not sign an account out on
        # the strength of somebody else's sale. Asked before the hold is taken and the window
        # renewed, so the refusal changes nothing; pre-flight asked it before the number went
        # over, and this is the belt to that brace.
        paid = ledger.paid_sale(
            session, offer.buyer_id, offer.account_phone, besides_offer=offer.id
        )
        if paid is not None:
            raise SettlementRefused(
                ledger.already_sold_words(buyer.display_name, paid), code=ledger.ALREADY_SOLD
            )

        phone = offer.account_phone
        price_cents = eligibility.price_cents
        price_source = offer.price_source or ("manual" if offer.source == "manual" else "bot_field")
        if (
            offer.verification_deadline_at is None
            and eligibility.verification_deadline_at is not None
        ):
            offer.verification_deadline_at = eligibility.verification_deadline_at
        country = account.country_iso

        # Hold the account, the way every other dialler in the app does before it connects.
        # Step 4 below opens a client on this account's own ``.session`` file, and a second
        # client on one file is *"database is locked"* at best and a corrupt file — a lost
        # account — at worst (**B23**, **I6**). `worker.claim_one` keeps two *tasks* off one
        # account, but a live run is one task over many accounts and is invisible to it, so
        # signing out a number a run was mid-offer on was never blocked by anything.
        #
        # Taken here, before the sale is written, so a busy account is a clean refusal with
        # nothing changed rather than a sale on the books and a sign-out that did not happen.
        owner = lease_owner or f"settle {offer_id}"
        if not verification._acquire_lease(
            session, account, owner, seconds=int(safety.OPERATION_SECONDS) + 60
        ):
            raise SettlementRefused(
                f"{phone} is in use by {account.lease_owner} right now. Nothing was written "
                "and the account is untouched — settle it again once that has finished.",
                code="settlement.account_in_use",
            )

        try:
            credential = verification.build_credential(session, account, ends_the_sale=True)
        except NoExitError as exc:
            # Before anything is written, and inside this transaction, so the hold taken above
            # goes with it (review T2). A sign-out from this machine's own IP is the one call
            # here that cannot be taken back, made from the one IP every exit hides.
            raise SettlementRefused(
                f"{exc.message} Nothing was written and the account is untouched.",
                code="settlement.no_exit",
            ) from exc
        offer.state = OfferState.SETTLING
        offer.stage = OfferStage.SIGNING_OUT
        offer.stage_at = utcnow()
        _journal(offer, "asserted")
        # Every check has passed and the sign-out is now certain to be attempted. The queue
        # wait has already eaten part of the window opened when the sale was recorded, so
        # renew it for the operation itself — the archive and a proxied Telegram connect sit
        # between here and the `log_out` guard. Both exits below relock immediately.
        safety.defuse(phone, seconds=safety.OPERATION_SECONDS)

    # --- 2. write the sale first ----------------------------------------
    # Through the ledger, which knows a pair has one row: this offer's own on a resumed door,
    # written new, or — a number this buyer refused, or one whose sign-out failed, offered
    # again — the pair's row re-opened for this offer. Nothing here may escape as a constraint:
    # this is *after* the hand-over, and an `IntegrityError` here once failed the whole run and
    # stranded the account with no retry that could pass (`docs/TODO.md`, finding 1). A race for
    # the pair is asked once more, which finds the other writer's row; a paid one is a refusal.
    for attempt in (1, 2):
        try:
            with session_scope() as session:
                offer = session.get(Offer, offer_id)
                assert offer is not None
                booked = ledger.book(
                    session,
                    offer=offer,
                    price_cents=price_cents or 0,
                    price_source=price_source,
                    quoted_price_cents=offer.quoted_price_cents,
                    raw_price_line=_what_the_buyer_said(session, offer_id),
                    verification_deadline_at=offer.verification_deadline_at,
                    country_iso=country,
                    source="app",
                    sold_at=utcnow(),
                    actor=actor,
                )
                sale_id = booked.sale.id
                _journal(offer, "sale_written")
                audit.record(
                    session,
                    action="settlement.intent_sign_out",
                    actor=actor,
                    entity_type="offer",
                    entity_id=offer_id,
                    run_id=offer.run_id,
                    after={
                        "phone": phone,
                        "price_cents": price_cents,
                        "sale_id": sale_id,
                        "reopened": booked.reopened,
                    },
                )
            break
        except ledger.AlreadySold as exc:
            _step_aside(phone, owner, lease_owner)
            raise SettlementRefused(exc.message, code=exc.code) from exc
        except ledger.SaleWriteRaced as exc:
            if attempt == 2:
                _step_aside(phone, owner, lease_owner)
                raise SettlementRefused(exc.message, code=exc.code) from exc
            log.warning("settlement.sale_write_raced", offer_id=offer_id, phone=phone)
    log.info("settlement.sale_written", offer_id=offer_id, sale_id=sale_id, price_cents=price_cents)

    # --- 3. archive, hash-verified --------------------------------------
    vault = Vault(settings)
    manifest = _archive(vault, phone)
    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        assert offer is not None
        offer.archive_manifest = manifest
        _journal(offer, "archived")

    # --- 4. log out — the single call site -------------------------------
    client = None
    try:
        client = await verification.open_account(credential, actor=actor)
        await client.log_out()
    except Exception as exc:
        _rollback_archive(vault, phone)
        with session_scope() as session:
            offer = session.get(Offer, offer_id)
            assert offer is not None
            offer.state = OfferState.NEEDS_ATTENTION
            offer.error_code = "settlement.logout_failed"
            offer.error_detail = str(exc)[:500]
            audit.record(
                session,
                action="settlement.logout_failed",
                actor=actor,
                entity_type="offer",
                entity_id=offer_id,
                after={"error": str(exc)[:200]},
            )
        # Relock the account's window immediately: the sign-out did not happen, and the
        # guard should be back on so only a deliberate retry re-opens it.
        safety.relock(phone)
        log.error("settlement.logout_failed", offer_id=offer_id, error=str(exc))
        raise SettlementRefused(
            f"Sign-out failed for {phone}; the archive copy was rolled back and the account "
            "is untouched. The sale is recorded and can be settled again.",
            code="settlement.logout_failed",
        ) from exc
    finally:
        if client is not None:
            await client.close()
        if lease_owner is None:
            # Ours to give back. A run's hold is not: it covers the whole of that account's
            # turn and is released by the run itself, after the confirmation press that
            # some buyers only pay on.
            verification.release_lease_held_by(phone, owner)

    # --- 5. finalise -----------------------------------------------------
    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert offer is not None and account is not None

        previous = account.availability
        offer.signed_out = True
        offer.state = OfferState.SETTLED
        offer.stage = OfferStage.DONE
        offer.stage_at = utcnow()
        offer.settled_at = utcnow()
        offer.error_detail = None
        account.availability = Availability.SOLD
        account.liveness = Liveness.DEAD
        account.sold_offer_id = offer.id
        # The run parks an acknowledged account as *held* with "awaiting sign-out" while the
        # door is open; the sign-out just happened, and a sold row must not go on saying so.
        account.held_reason = None
        # Nor may it go on carrying a *fate*. A fate is why a number was set aside, and this
        # one sold — but the Duplicate tab (and the Status cell, and `by_disposition`) filter
        # on `disposition`, not on `availability`, so a sold row kept showing as set-aside
        # stock and offered *Put back to sellable*, which `set_availability` then refused
        # with *"A sold account is terminal…"*. Since §239 files a duplicate on **every**
        # buyer's word rather than only the last one's, every buyer that signs out on a
        # duplicate reaches this line with one on the row.
        account.disposition = None
        # …nor a *Waiting* fate's leftover dates. Settlement reaches `sold` from `offered`, which
        # is not a waiting state, so these are normally already clear — cleared here anyway so
        # the terminal row carries nothing that reads as parked stock, the same rule the
        # reconciliation door needs (a sold row with `waiting_kind` set drew a reset that died).
        account.waiting_until = None
        account.waiting_kind = None
        account.updated_at = utcnow()

        # Earlier attempts at this number with this buyer are over. A sign-out that failed
        # left its offer in *needs attention* — "can be settled again" — and when the number
        # was re-offered instead, that row outlived its meaning: a person was still being
        # asked to settle it, and the hand-over alarm counted it for ever (**D62**).
        for earlier in session.scalars(
            select(Offer).where(
                Offer.account_phone == phone,
                Offer.buyer_id == offer.buyer_id,
                Offer.id != offer.id,
                Offer.signed_out.is_(False),
                Offer.state.in_([OfferState.NEEDS_ATTENTION, OfferState.CLASSIFIED]),
            )
        ):
            earlier.state = OfferState.ABORTED
            earlier.stage = OfferStage.DONE
            earlier.stage_at = utcnow()
            earlier.settled_at = utcnow()
            earlier.error_code = "offer.superseded"
            earlier.error_detail = f"superseded by offer #{offer.id}, which signed the account out"

        audit.account_event(
            session,
            account_id=account.id,
            kind=AccountEventKind.SIGNED_OUT,
            from_state=previous.value,
            to_state=Availability.SOLD.value,
            actor=actor,
            detail={"offer_id": offer_id, "sale_id": sale_id, "manifest": manifest},
        )
        audit.record(
            session,
            action="settlement.signed_out",
            actor=actor,
            entity_type="offer",
            entity_id=offer_id,
            run_id=offer.run_id,
            after={"phone": phone, "sale_id": sale_id, "manifest": manifest},
        )

        from ..worker import enqueue

        enqueue(
            session,
            "purge_sessions",
            {"phone": phone},
            idempotency_key=f"purge:{phone}",
        )

    # The logout succeeded — relock the account's window immediately so safe mode is
    # back on the instant the sale is done.
    safety.relock(phone)
    log.info("settlement.done", offer_id=offer_id, phone=phone, price_cents=price_cents)
    return SettlementResult(phone, True, sale_id, price_cents or 0, "settled")


def _archive(vault: Vault, phone: str) -> dict:
    """Copy the pair, fsync, hash, then verify by re-reading (**B21**).

    Nothing is signed out without a proven archive, because after `log_out()` the session
    file is gone and this copy is the only artefact of the sale.
    """
    directory = vault.account_dir(phone) / "sold"
    files: dict[str, str] = {}

    for name, source in (
        ("account.session", vault.session_path(phone)),
        ("sidecar.json", vault.sidecar_path(phone)),
        ("credential.enc", vault.credential_path(phone)),
    ):
        if not source.is_file():
            continue
        target = directory / name
        atomic_copy(source, target)
        digest = sha256_file(target)
        if digest != sha256_file(source):
            raise SettlementRefused(
                f"The archive copy of {name} does not match the original. Nothing signed out.",
                code="settlement.archive_mismatch",
            )
        files[name] = digest

    if "account.session" not in files:
        raise SettlementRefused(
            f"{phone} has no session file to archive; refusing to sign out.",
            code="settlement.nothing_to_archive",
        )

    manifest = {"files": files, "taken_at": utcnow().isoformat()}
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def _rollback_archive(vault: Vault, phone: str) -> None:
    """Undo the copy so two places never claim one number (**B21**)."""
    import shutil

    shutil.rmtree(vault.account_dir(phone) / "sold", ignore_errors=True)


# ---------------------------------------------------------------- recovery


#: Where the last recovery pass left its answer. `GET /sell/recovery` reads this row; it used
#: to *run* the pass, which aborted whatever offer was in flight at the time (§5.3 of the
#: 2026-11-01 review).
LAST_RECOVERY_KEY = "recovery.last_startup"


def last_recovery() -> dict:
    """What the last recovery pass found — a read, never a pass."""
    empty = {"resumable": [], "aborted": [], "needs_attention": [], "at": None}
    with session_scope() as session:
        row = session.get(SettingRow, LAST_RECOVERY_KEY)
        if row is None or not isinstance(row.value, dict):
            return empty
        return {**empty, **row.value}


def runs_in_flight(session: Session) -> list[int]:
    """The runs a recovery pass would pause mid-offer. Nobody may run one while these exist."""
    from ..domain.states import RunState

    # An emergency-stopped run is marked ``stopped`` at once while its thread finishes the
    # account in the door; it has no ``ended_at`` until that is done, and it is in flight.
    return list(
        session.scalars(
            select(SellRun.id)
            .where(
                SellRun.ended_at.is_(None),
                SellRun.state.in_([RunState.RUNNING, RunState.STOPPING, RunState.STOPPED]),
            )
            .order_by(SellRun.id)
        )
    )


#: On an offer the process died on after its number had gone to the buyer.
INTERRUPTED_AFTER_HANDOVER = "run.interrupted_after_handover"


def _may_be_with_the_buyer(session: Session, offer: Offer) -> bool:
    """Had this offer's number gone out when the process died?

    Read from what the run wrote as it went: a stage past the login code, or the number
    itself in something we sent. Wider than *the code was sent* on purpose — a conversation
    that was cut short cannot say how far it got in the moment it died, and the login code
    only ever follows the number. A dry run submits nothing, so it is never held.
    """
    from ..domain.states import HANDED_OVER_STAGES
    from ..infra.models import Transcript
    from .selling import _was_submitted

    if offer.dry_run:
        return False
    if offer.stage in HANDED_OVER_STAGES:
        return True
    transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
    return _was_submitted(transcript.messages if transcript else [], offer.account_phone or "")


def recover() -> dict:
    """The recovery pass. Never re-sends an offer; ambiguity stops and asks (**I9**).

    An offer the process died on is aborted and its account handed back **only when the
    number had not gone out**. Once it had, the buyer may be holding the account: the offer
    waits for a person and the account is held (:func:`_may_be_with_the_buyer`).

    **An open hand-sale is not one of them.** Its reservation is an offer with no verdict
    yet, in the state a run's offer starts in, and this pass used to read it as a run's: it
    wrote ``aborted`` and set the account ``sellable`` — whatever the account had been before
    the drawer opened, and whether or not the buyer had its login code. A hand-sale is
    between the operator and the buyer, in the operator's own Telegram. This process stopping
    does not interrupt it. The drawer finds the reservation again, and one nobody comes back
    to is closed by its own job (``manual_sales.release_abandoned``), which asks how far the
    sale had got. Once it is recorded it has a verdict, and from then on it is recovered as
    any other offer is.

    Run at startup, before the worker — and, since the 2026-11-01 review, only ever on
    purpose: it rewrites the state of every offer in flight, so a *read* of what it found is
    :func:`last_recovery`, and a deliberate re-run is `POST /sell/recovery`, which refuses
    while a run is going.
    """
    resumable: list[int] = []
    aborted: list[int] = []
    attention: list[int] = []

    with session_scope() as session:
        stuck = session.scalars(
            select(Offer).where(
                Offer.state.in_(
                    [
                        OfferState.PRECHECK,
                        OfferState.DIALING,
                        OfferState.OFFERED,
                        OfferState.AWAITING_REPLY,
                        OfferState.SETTLING,
                    ]
                )
            )
        ).all()

        for offer in stuck:
            if offer.source == "manual" and offer.verdict is None:
                continue  # a hand-sale's reservation: the operator's, not this process's
            if offer.state is OfferState.SETTLING:
                sale = session.scalar(select(Sale).where(Sale.offer_id == offer.id))
                if sale is not None and not offer.signed_out:
                    resumable.append(offer.id)  # money is safe; the door can be re-entered
                    continue
                offer.state = OfferState.NEEDS_ATTENTION
                attention.append(offer.id)
            elif offer.state is OfferState.AWAITING_REPLY:
                # Do NOT resend: a duplicate command can sell an account that is already gone.
                offer.state = OfferState.NEEDS_ATTENTION
                offer.error_code = "run.interrupted_awaiting_reply"
                attention.append(offer.id)
            elif _may_be_with_the_buyer(session, offer):
                # The process died after the number went out. A run's offer is `precheck`
                # from its first message to its filing, so that state alone used to read as
                # *nothing was sent*: the offer was aborted — out of **B6**'s count — and the
                # account went back to `sellable` with the buyer possibly signed in (review
                # **S2**, 2026-11-11). The question is the one a thrown conversation is asked.
                buyer = session.get(Buyer, offer.buyer_id)
                name = buyer.display_name if buyer is not None else "the buyer"
                sentence = (
                    f"the app stopped while this number was with {name}; check the buyer's "
                    "side before offering it again"
                )
                offer.state = OfferState.NEEDS_ATTENTION
                offer.error_code = INTERRUPTED_AFTER_HANDOVER
                offer.error_detail = sentence
                account = session.scalar(
                    select(Account).where(Account.phone == offer.account_phone)
                )
                if account is not None and account.availability is Availability.OFFERED:
                    account.availability = Availability.HELD
                    account.held_reason = sentence
                attention.append(offer.id)
            else:
                offer.state = OfferState.ABORTED
                offer.error_code = "run.interrupted"
                account = session.scalar(
                    select(Account).where(Account.phone == offer.account_phone)
                )
                if account is not None and account.availability is Availability.OFFERED:
                    account.availability = Availability.SELLABLE
                aborted.append(offer.id)

        running = session.scalars(select(SellRun).where(SellRun.state == "running")).all()
        for run in running:
            run.state = "paused"
            run.stop_reason = "process_restart"

        if resumable or aborted or attention:
            audit.record(
                session,
                action="recovery.startup",
                actor="system",
                after={"resumable": resumable, "aborted": aborted, "needs_attention": attention},
            )

    if resumable or aborted or attention:
        log.warning(
            "recovery.startup",
            resumable=len(resumable),
            aborted=len(aborted),
            attention=len(attention),
        )
    found = {
        "resumable": resumable,
        "aborted": aborted,
        "needs_attention": attention,
        "at": utcnow().isoformat(),
    }
    with session_scope() as session:
        row = session.get(SettingRow, LAST_RECOVERY_KEY)
        if row is None:
            session.add(SettingRow(key=LAST_RECOVERY_KEY, value=found, updated_by="system"))
        else:
            row.value = found
    return found


def reconcile_internal(session: Session) -> dict:
    """Sales without an archive, archives without a sale, offers stuck non-terminal.

    The automated form of the audit's unresolved 72-vs-29 puzzle (**C7**, **F5**).
    """
    sold_without_signout = [
        offer.id
        for offer in session.scalars(
            select(Offer).where(
                Offer.verdict.in_(list(DESTRUCTIVE_VERDICTS)),
                Offer.dry_run.is_(False),
                Offer.signed_out.is_(False),
            )
        )
    ]
    signed_out_without_sale = [
        offer.id
        for offer in session.scalars(select(Offer).where(Offer.signed_out.is_(True)))
        if session.scalar(select(Sale).where(Sale.offer_id == offer.id)) is None
    ]
    stuck = [
        offer.id
        for offer in session.scalars(
            select(Offer).where(Offer.state.in_([OfferState.SETTLING, OfferState.NEEDS_ATTENTION]))
        )
    ]
    return {
        "sold_but_not_signed_out": sold_without_signout,
        "signed_out_without_a_sale": signed_out_without_sale,
        "needs_attention": stuck,
    }
