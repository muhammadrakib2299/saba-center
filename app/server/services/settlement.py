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
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.errors import AppError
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
from ..infra.telegram import get_gateway
from ..infra.vault import Vault, atomic_copy, sha256_file
from . import audit, safety, verification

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


def _refuse_on_a_reply_about_someone_else(session: Session, offer: Offer) -> None:
    """Refuse when the stored reply is plainly about a different account.

    The classifier matches words; the phone number in those words is a separate fact. A
    buyer that confirms one account per line will sooner or later put someone else's
    ``Congrats`` in front of us while we are waiting, and a marker cannot tell the
    difference. Reading the number back off the evidence is how it can.
    """
    from ..domain.buyer_messages import parse_event
    from ..infra.models import Transcript

    transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
    if transcript is None or not transcript.raw_reply:
        return
    event = parse_event(transcript.raw_reply)
    if event is None or not event.phone or event.phone == offer.account_phone:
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
    from ..infra.models import Transcript

    transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer_id))
    said = (transcript.raw_reply or "").strip() if transcript is not None else ""
    return said[:500] or None


def _journal(offer: Offer, step: str) -> None:
    offer.error_code = None
    offer.error_detail = f"settlement:{step}"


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
        # Two doors, and only two.
        #
        # A **sold** or **duplicate** verdict is the money-confirmed one, unchanged.
        #
        # A **handover acknowledgement** is the other, and it exists because the first one
        # is unreachable for a buyer that will not credit while our session is live. TG GET
        # says so in as many words — "you have an active session you haven't logged out
        # from" — and TG-Lion's credit is eighteen hours out. Waiting for money that is
        # gated on the sign-out is a deadlock, so the sign-out goes first.
        #
        # What makes that safe to do without a verdict is *what sets the flag*: the buyer's
        # own message naming this number back to us, parsed as a fact, never a marker. And
        # the buyer must be one the operator has marked `requires_sign_out` — the door does
        # not open on evidence alone, it opens on evidence plus a standing instruction.
        on_handover = offer.handover_ack_at is not None
        if offer.verdict not in DESTRUCTIVE_VERDICTS and not on_handover:
            raise SettlementRefused(
                f"Only a sold or duplicate verdict, or an acknowledged handover, may "
                f"settle; this is {offer.verdict} with no acknowledgement.",
                code="settlement.wrong_verdict",
            )
        if offer.verdict is Verdict.REJECTED:
            # The buyer took the number and handed it back — "rejected due to spam!" over
            # its own receipt (**D62**). The acknowledgement is still on the row, and it must
            # not open the door: nothing is destroyed on a refusal, however it arrived.
            raise SettlementRefused(
                "The buyer refused this number. Nothing is signed out on a refusal.",
                code="settlement.refused_by_buyer",
            )
        if offer.dry_run:
            raise SettlementRefused(
                "This offer was made in a dry run. Nothing may be signed out.",
                code="settlement.dry_run",
            )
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
        assert buyer is not None
        # A manual sale *is* the D20 path: the operator completed it in the buyer's own
        # app and is now asking for the sign-out deliberately, behind the same token.
        # The automation ban protects against a script driving an unobserved API, not
        # against a person who has already been paid.
        if not buyer.supports_automated_settlement and offer.source != "manual":
            # The third reader of this flag, and the last one still naming a release. The
            # other two were rewritten in §275 when the flag became a switch the operator
            # holds (**D93**); this one is the deepest — it refuses at the one-way door — so
            # it is the one most worth being able to act on.
            raise SettlementRefused(
                f"{buyer.display_name} is set to settle by hand, so a run may not sign this "
                "account out. Let runs settle it from the Buyers page.",
                code="buyer.settlement_not_automated",
            )

        run = session.get(SellRun, offer.run_id) if offer.run_id else None
        if run is None or not run.confirm_token_hash:
            raise SettlementRefused(
                "This run carries no confirmation token; nothing may be destroyed.",
                code="run.confirm_token_invalid",
            )
        # `account_set_hash(...)` used to be the left half of this condition; it returns a
        # sha256 digest, which is always truthy, so half the guard was decoration.
        if offer.account_phone not in (run.params.get("phones") or []):
            raise SettlementRefused(
                "This account is not in the run's confirmed set.",
                code="run.confirm_token_invalid",
            )

        account = session.scalar(select(Account).where(Account.phone == offer.account_phone))
        if account is None:
            raise SettlementRefused("The account is no longer in inventory.")

        # Belt and braces on the reply itself. `classify` already refuses to judge a message
        # that names a different account, but this is the last gate before a credential is
        # destroyed and it costs one query: if the evidence on file is demonstrably about
        # someone else's number, do not open the door on the strength of it.
        _refuse_on_a_reply_about_someone_else(session, offer)

        if (
            on_handover
            and offer.verdict not in DESTRUCTIVE_VERDICTS
            and not buyer.requires_sign_out
        ):
            # The evidence is there but the standing instruction is not. Nothing is
            # destroyed on a receipt alone for a buyer that has never asked for one.
            raise SettlementRefused(
                f"{buyer.display_name} acknowledged this number, but is not marked as "
                "requiring a sign-out. Nothing may be destroyed on a receipt alone.",
                code="settlement.sign_out_not_required",
            )

        if offer.verdict is Verdict.DUPLICATE and not buyer.signout_on_duplicate:
            # **B8** is a per-buyer switch and it was stored but never read: every buyer
            # destroyed on a duplicate regardless of how it was configured.
            raise SettlementRefused(
                f"{buyer.display_name} is not set to sign out on a duplicate. The number is "
                "spent for this buyer, but the account is untouched.",
                code="settlement.duplicate_not_signed_out",
            )

        phone = offer.account_phone
        price_source = offer.price_source or "bot_field"
        if offer.verdict is Verdict.SOLD:
            price_cents = offer.price_cents
            if price_cents is None:
                # A sold verdict whose reply carried no readable amount. Booking a silent
                # zero makes it indistinguishable from a duplicate, which is the one case
                # that is *meant* to be zero (**B8**). Record it as unpriced instead, so
                # reconciliation and the Sales screen can both see there is a figure missing.
                price_cents = 0
                price_source = "none"
                log.warning("settlement.sold_without_a_price", offer_id=offer_id, phone=phone)
        elif on_handover and offer.verdict not in DESTRUCTIVE_VERDICTS:
            # The price the buyer itself quoted when it took the number. Not money yet —
            # the sale stays pending until the credit lands and reconciliation finalises it
            # — but booking zero would make every handed-over account read as given away.
            price_cents = offer.quoted_price_cents or 0
        else:
            price_cents = 0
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

        credential = verification.build_credential(session, account)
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
    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        assert offer is not None
        sale = session.scalar(select(Sale).where(Sale.offer_id == offer_id))
        if sale is None:
            sale = Sale(
                offer_id=offer_id,
                buyer_id=offer.buyer_id,
                account_phone=phone,
                account_country_iso=country,
                price_cents=price_cents or 0,
                quoted_price_cents=offer.quoted_price_cents,
                price_source=price_source,
                raw_price_line=_what_the_buyer_said(session, offer_id),
                sold_at=utcnow(),
                verification_deadline_at=offer.verification_deadline_at,
                source="app",
            )
            session.add(sale)
            session.flush()
        sale_id = sale.id
        _journal(offer, "sale_written")
        audit.record(
            session,
            action="settlement.intent_sign_out",
            actor=actor,
            entity_type="offer",
            entity_id=offer_id,
            run_id=offer.run_id,
            after={"phone": phone, "price_cents": price_cents, "sale_id": sale_id},
        )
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
    gateway = get_gateway()
    client = None
    try:
        client = await gateway.account_session(credential)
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


def recover() -> dict:
    """Startup recovery. Never re-sends an offer; ambiguity stops and asks (**I9**)."""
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
    return {"resumable": resumable, "aborted": aborted, "needs_attention": attention}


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
