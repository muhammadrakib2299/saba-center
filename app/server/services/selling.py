"""The selling engine.

P2 builds the whole conversation and stops at the door. `settle()` — the only thing that
can sign an account out — lands in P3 and is refused here.

Shape of one offer, and every step of it is journaled:

    pre-flight (free)  →  dialogue (the buyer's own script)  →  classify  →  record
                                                                            ↓
                                                              settlement, P3 only

Rules enforced in this module:

* **B14** — pre-flight before any message. A failed pre-flight costs nothing; a failed
  offer costs an OTP and a ledger row.
* **B6** — one number, one offer, per buyer, unless the operator explicitly re-offers.
* **B9** — an unrecognised reply changes nothing and goes to the review queue.
* **B25** — the dialogue interpreter has no verb that signs an account out.
* **B13** — every message goes to the buyer's *pinned peer*, never to a handle.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.buyer_messages import BuyerEvent, EventKind, parse_event
from ..domain.classifier import Classification, Marker, classify, rules_version
from ..domain.errors import ConflictError
from ..domain.states import (
    DESTRUCTIVE_VERDICTS,
    Availability,
    OfferState,
    RunState,
    Verdict,
)
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import (
    Account,
    Buyer,
    BuyerMarker,
    CountryCapacity,
    Offer,
    SellerAccount,
    SellRun,
    Transcript,
)
from ..infra.telegram import PinnedPeer, get_gateway
from . import audit, verification
from .inventory import get_account

log = get_logger("selling")

#: Verdicts that leave the account exactly where it was.
NON_DESTRUCTIVE = frozenset(
    {Verdict.FAILED, Verdict.REJECTED, Verdict.UNKNOWN, Verdict.BLOCKED, Verdict.COUNTRY_FULL}
)


@dataclass
class OfferOutcome:
    phone: str
    verdict: Verdict
    price_cents: int | None = None
    quoted_price_cents: int | None = None
    detail: str = ""
    offer_id: int | None = None
    transcript: list[dict] = field(default_factory=list)
    sign_out_required: bool = False
    handover_ack: bool = False
    """The buyer acknowledged this number back to us, so the sign-out is owed whatever the
    verdict says. What makes a run settle without a `sold` classification."""


@dataclass
class RunOutcome:
    run_id: int
    buyer_key: str
    dry_run: bool
    offers: list[OfferOutcome] = field(default_factory=list)
    stop_reason: str = "completed"

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for offer in self.offers:
            out[offer.verdict.value] = out.get(offer.verdict.value, 0) + 1
        return out

    @property
    def earned_cents(self) -> int:
        return sum(o.price_cents or 0 for o in self.offers if o.verdict is Verdict.SOLD)


# --------------------------------------------------------------------- markers


def live_markers(session: Session, buyer: Buyer) -> list[Marker]:
    rows = session.scalars(
        select(BuyerMarker).where(
            BuyerMarker.buyer_id == buyer.id,
            BuyerMarker.retired_at.is_(None),
            BuyerMarker.enabled.is_(True),
        )
    ).all()
    return [
        Marker(id=r.id, kind=r.kind, pattern=r.pattern, is_regex=r.is_regex, enabled=r.enabled)
        for r in rows
    ]


def seed_markers(session: Session, buyer: Buyer) -> int:
    """Install the markers derived from that buyer's captured wording.

    A starting point the operator edits — never a hardcoded classifier.
    """
    from ..domain.classifier import DEFAULT_MARKERS

    if live_markers(session, buyer):
        return 0
    added = 0
    for spec in DEFAULT_MARKERS.get(buyer.key, []):
        session.add(
            BuyerMarker(
                buyer_id=buyer.id,
                kind=spec["kind"],
                pattern=spec["pattern"],
                is_regex=bool(spec.get("is_regex")),
                source="captured",
                created_by="system",
            )
        )
        added += 1
    session.flush()
    if added:
        buyer.rules_version = rules_version(live_markers(session, buyer), buyer.dialogue)
    return added


# ------------------------------------------------------------------ pre-flight


@dataclass(frozen=True, slots=True)
class PreflightResult:
    ok: bool
    verdict: Verdict | None = None
    detail: str = ""


def preflight(session: Session, account: Account, buyer: Buyer) -> PreflightResult:
    """Everything that can be checked without spending a message (**B14**)."""
    if account.availability is Availability.SOLD:
        return PreflightResult(False, Verdict.SKIPPED_ALREADY_TRIED, "already sold")
    if account.availability not in (Availability.SELLABLE, Availability.UNVERIFIED):
        return PreflightResult(False, Verdict.SKIPPED_ALREADY_TRIED, f"is {account.availability}")

    if buyer.requires_2fa_password and account.twofa_present and not account.twofa_password_enc:
        return PreflightResult(False, Verdict.NEEDS_2FA, "2FA is set and no password is stored")

    already = session.scalar(
        select(Offer).where(
            Offer.account_phone == account.phone,
            Offer.buyer_id == buyer.id,
            Offer.verdict.notin_([Verdict.COUNTRY_FULL, Verdict.STOPPED]),
        )
    )
    if already is not None:
        return PreflightResult(
            False, Verdict.SKIPPED_ALREADY_TRIED, "already offered to this buyer"
        )

    if account.country_iso:
        capacity = session.get(CountryCapacity, (buyer.id, account.country_iso))
        if capacity is not None and (
            capacity.reopen_after_at is None or capacity.reopen_after_at > utcnow()
        ):
            return PreflightResult(False, Verdict.COUNTRY_FULL, "country is full for this buyer")

    stale_days = get_settings().verification_stale_days
    if account.last_verified_at is None:
        return PreflightResult(False, Verdict.FAILED, "never verified — prove it signs in first")
    if account.last_verified_at < utcnow() - timedelta(days=stale_days):
        return PreflightResult(False, Verdict.FAILED, f"last verified over {stale_days} days ago")

    return PreflightResult(True)


# ------------------------------------------------------------ the dialogue run


class DialogueInterpreter:
    """Executes a buyer's declarative script.

    It can send, wait, read a login code and hand over a stored secret. **It has no verb
    that signs an account out** (**B25**): a malicious or mistaken dialogue cannot destroy
    anything, because settlement is not reachable from here.
    """

    VERBS = {
        "press",
        "send",
        "submit_account",
        "await",
        "await_final",
        "capture",
        "read_otp",
        "send_secret",
        "sign_out_required",
        "classify",
    }

    def __init__(self, seller, account_client, peer: PinnedPeer, buyer: Buyer) -> None:
        self.seller = seller
        self.account_client = account_client
        self.peer = peer
        self.buyer = buyer
        self.transcript: list[dict] = []
        self.sign_out_required = False
        self.last_message_id = 0

    def _log(self, direction: str, text: str) -> None:
        self.transcript.append({"direction": direction, "text": text, "at": utcnow().isoformat()})

    async def run(self, script: list[dict], phone: str) -> str:
        """Returns the final reply text, or '' when nothing came back."""
        final = ""
        for step in script or []:
            verb = str(step.get("step", ""))
            if verb not in self.VERBS:
                self._log("system", f"unknown dialogue step {verb!r}; stopping")
                break

            if verb in ("send", "submit_account"):
                text = str(step.get("text") or step.get("button") or phone).replace(
                    "{phone}", phone
                )
                message = await self.seller.send(self.peer, text)
                self.last_message_id = message.id
                self._log("out", text)

            elif verb == "press":
                # A real inline button is *pressed*, not typed: sending the label as
                # text does not fire the callback (the gap ROADMAP §"first live test",
                # item 2). Find the bot's message carrying a button with this label —
                # TG-Lion keeps a persistent *Sell Account* keyboard/menu — and click
                # it. The click returns the bot's next reply.
                label = str(step.get("button") or step.get("text") or "").replace("{phone}", phone)
                target = next(
                    (
                        m
                        for m in await self.seller.history(self.peer, limit=20)
                        if not m.outgoing and label in m.buttons
                    ),
                    None,
                )
                if target is not None:
                    pressed = await self.seller.click(self.peer, target.id, label)
                    self.last_message_id = target.id
                    self._log("system", f"pressed {label!r}")
                    if pressed is not None and (pressed.text or "").strip():
                        self._log("in", pressed.text)
                else:
                    # No inline button in recent history — either it is a reply
                    # keyboard, which is triggered by its label *as text*, or the
                    # menu never appeared. Fall back to the old behaviour.
                    sent = await self.seller.send(self.peer, label)
                    self.last_message_id = sent.id
                    self._log("out", label)

            elif verb in ("await", "await_final"):
                timeout = int(step.get("timeout_s", 60))
                replies = await self.seller.await_reply(self.peer, self.last_message_id, timeout)
                for reply in replies:
                    self._log("in", reply.text)
                    final = reply.text
                if not replies:
                    self._log("system", f"no reply within {timeout}s")

            elif verb == "read_otp":
                attempts = int(step.get("attempts", self.buyer.code_attempts))
                wait = int(step.get("wait_s", self.buyer.code_wait_seconds))
                code = None
                for _ in range(max(1, attempts)):
                    code = await self.account_client.wait_for_login_code(wait)
                    if code:
                        break
                if code:
                    self._log("system", "login code received")
                    await self.seller.send(self.peer, code)
                    self._log("out", "«login code»")
                else:
                    self._log("system", "no login code arrived")

            elif verb == "send_secret":
                # Never improvises: no stored password means the offer stops here (R2).
                self._log("system", "buyer asked for a stored secret; none is configured")
                return final

            elif verb == "sign_out_required":
                self.sign_out_required = True
                self._log("system", "this buyer will not credit until the account is signed out")

            elif verb == "capture":
                continue  # facts are read from the transcript by the classifier

            elif verb == "classify":
                break
        return final


# ------------------------------------------------------------------- the run


async def run_offers(
    *,
    buyer_key: str,
    phones: list[str],
    dry_run: bool = True,
    seller_phone: str | None = None,
    actor: str = "operator",
    limit: int | None = None,
    confirm_token: str | None = None,
) -> RunOutcome:
    """Offer a batch, one account at a time (**D15**).

    P2 never settles. A `sold` verdict is recorded, the money is noted, and the account is
    left exactly as it was — signing out is P3, behind the confirmation token.
    """
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == buyer_key))
        if buyer is None:
            raise ConflictError(f"No buyer with the key {buyer_key!r}.")
        if not buyer.active:
            raise ConflictError(f"{buyer.display_name} is not active.")
        if buyer.peer_id is None:
            raise ConflictError(f"{buyer.display_name} has no pinned peer id (B13).")
        if not dry_run and not buyer.live_runs_enabled:
            raise ConflictError(
                f"{buyer.display_name} has no reviewed dry run under the current rules. "
                "Run a dry run and read the transcripts first."
            )
        if not dry_run and not buyer.supports_automated_settlement:
            raise ConflictError(
                f"{buyer.display_name} is a mini-app buyer: settlement is manual in v1 (D20)."
            )

        # R5: refuse rather than convert stock into `unknown` during an outage.
        from .proxies import breaker_open

        tripped, why = breaker_open(session)
        if tripped:
            raise ConflictError(
                f"Proxy health check failed: {why}. Fix the exits before selling.",
                code="proxy.breaker_open",
            )

        selected = phones[:limit] if limit else phones
        token_hash = None
        if not dry_run:
            # B15: a live run may only touch the accounts the operator was shown.
            from .settlement import account_set_hash, verify_confirm_token

            if not confirm_token:
                raise ConflictError(
                    "A live run needs a confirmation token naming the exact accounts.",
                    code="run.confirm_token_invalid",
                )
            verify_confirm_token(session, confirm_token, buyer_key=buyer_key, phones=selected)
            token_hash = account_set_hash(selected)

        # The run talks to the buyer *through the operator's own connected account*. Pick
        # the one named, or the single active authorised one, and refuse cleanly if there
        # is none — otherwise the run connects as an unauthorised client and dies on the
        # first Telegram call with a cryptic "key is not registered".
        seller_query = select(SellerAccount).where(
            SellerAccount.authorized.is_(True), SellerAccount.active.is_(True)
        )
        if seller_phone:
            seller_query = seller_query.where(SellerAccount.phone == seller_phone)
        seller = session.scalar(seller_query.order_by(SellerAccount.created_at))
        if seller is None:
            raise ConflictError(
                "No connected Telegram account to sell through. Connect one in Settings first."
                if not seller_phone
                else f"{seller_phone} is not a connected, active account.",
                code="run.no_seller",
            )
        seller_phone = seller.phone

        markers = live_markers(session, buyer)
        version = rules_version(markers, buyer.dialogue)
        run = SellRun(
            buyer_id=buyer.id,
            seller_account_id=seller.id if seller else None,
            state=RunState.RUNNING,
            dry_run=dry_run,
            confirm_token_hash=token_hash,
            params={"phones": selected, "limit": limit},
            candidate_count=len(phones),
            rules_version=version,
        )
        session.add(run)
        session.flush()
        run_id, buyer_id, peer_id, handle = run.id, buyer.id, buyer.peer_id, buyer.bot_handle
        audit.record(
            session,
            action="run.started",
            actor=actor,
            entity_type="run",
            entity_id=run_id,
            after={"buyer": buyer_key, "dry_run": dry_run, "candidates": len(phones)},
        )

    outcome = RunOutcome(run_id=run_id, buyer_key=buyer_key, dry_run=dry_run)
    selected = phones[:limit] if limit else phones
    peer = PinnedPeer(peer_id=peer_id, handle=handle)
    gateway = get_gateway()
    # The connected account's session lives under vault/sellers/<phone>.session — the same
    # path sellers.py writes on connect. Opening anything else connects as nobody.
    from .sellers import seller_session_path

    seller_client = await gateway.seller_session(seller_phone, seller_session_path(seller_phone))

    try:
        for phone in selected:
            result = await _offer_one(
                gateway,
                seller_client,
                peer,
                buyer_id,
                run_id,
                phone,
                dry_run,
                markers,
                version,
                actor,
            )
            # One account through the door before the next one is offered. A batch that
            # handed over five numbers and then signed out five times would leave every one
            # of them live during the others' dialogues, which is the exact state both
            # buyers refuse to pay under.
            if (
                not dry_run
                and result.offer_id is not None
                and (result.verdict in DESTRUCTIVE_VERDICTS or result.handover_ack)
            ):
                from .settlement import SettlementRefused, settle

                try:
                    settled = await settle(result.offer_id, actor=actor)
                    result.detail = f"settled: sale #{settled.sale_id}"
                except SettlementRefused as exc:
                    # The door refused. The verdict stands and the account is untouched —
                    # but if the buyer has acknowledged it, it is *held*, not sellable, and
                    # `_offer_one` has already said so. The offer waits for a human.
                    result.detail = f"settlement refused: {exc.message}"
                    log.error("run.settlement_refused", phone=result.phone, error=exc.code)

            outcome.offers.append(result)
            if result.verdict is Verdict.COUNTRY_FULL:
                outcome.stop_reason = "country_full"
                break
    finally:
        await seller_client.close()

    with session_scope() as session:
        run = session.get(SellRun, run_id)
        assert run is not None
        counts = outcome.counts()
        run.state = RunState.COMPLETED if outcome.stop_reason == "completed" else RunState.STOPPED
        run.stop_reason = outcome.stop_reason
        run.offered = len(outcome.offers)
        run.sold = counts.get("sold", 0)
        run.duplicate = counts.get("duplicate", 0)
        run.failed = counts.get("failed", 0) + counts.get("rejected", 0)
        run.unknown = counts.get("unknown", 0)
        run.earned_cents = outcome.earned_cents
        run.ended_at = utcnow()
        audit.record(
            session,
            action="run.finished",
            actor=actor,
            entity_type="run",
            entity_id=run_id,
            after={
                "counts": counts,
                "earned_cents": outcome.earned_cents,
                "stop": outcome.stop_reason,
            },
        )

    log.info(
        "run.finished",
        run_id=run_id,
        buyer=buyer_key,
        dry_run=dry_run,
        counts=str(outcome.counts()),
        earned_cents=outcome.earned_cents,
    )
    return outcome


def _handover_acknowledged(transcript: list[dict], phone: str) -> BuyerEvent | None:
    """The buyer's own acknowledgement that it is holding **this** number.

    Searched across the whole exchange rather than the final line: TG GET acknowledges
    mid-script and whatever `await_final` picks up afterwards would otherwise hide it.

    The phone must match. An unprompted `Congrats` about a different account can land in the
    same window — both bots confirm without being asked — and reading that as a receipt for
    the account in hand would sign out the wrong credential.
    """
    for entry in transcript or []:
        if entry.get("direction") != "in":
            continue
        event = parse_event(entry.get("text") or "")
        if event is not None and event.kind is EventKind.RECEIVED and event.phone == phone:
            return event
    return None


async def _offer_one(
    gateway,
    seller_client,
    peer: PinnedPeer,
    buyer_id: int,
    run_id: int,
    phone: str,
    dry_run: bool,
    markers: list[Marker],
    version: str,
    actor: str,
) -> OfferOutcome:
    with session_scope() as session:
        buyer = session.get(Buyer, buyer_id)
        assert buyer is not None
        # Read off the row while the session is open: `buyer` is detached below, and the
        # sign-out decision must not depend on a lazy load that may or may not still work.
        buyer_key = buyer.key
        buyer_display = buyer.display_name
        requires_sign_out = bool(buyer.requires_sign_out)
        account = get_account(session, phone)
        check = preflight(session, account, buyer)

        offer = Offer(
            run_id=run_id,
            account_id=account.id,
            account_phone=account.phone,
            buyer_id=buyer_id,
            state=OfferState.PRECHECK,
            dry_run=dry_run,
            rules_version=version,
        )
        session.add(offer)
        session.flush()
        offer_id = offer.id

        if not check.ok:
            offer.verdict = check.verdict
            offer.state = OfferState.ABORTED
            offer.error_detail = check.detail
            offer.settled_at = utcnow()
            log.info("offer.preflight_stop", phone=phone, verdict=str(check.verdict))
            return OfferOutcome(
                phone=phone,
                verdict=check.verdict or Verdict.FAILED,
                detail=check.detail,
                offer_id=offer_id,
            )

        credential = verification.build_credential(session, account)
        dialogue = list(buyer.dialogue or [])
        account.availability = Availability.OFFERED

    account_client = await gateway.account_session(credential)
    interpreter = DialogueInterpreter(seller_client, account_client, peer, buyer)
    try:
        reply = await interpreter.run(dialogue, phone)
    finally:
        await account_client.close()

    result: Classification = classify(reply, markers)

    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        assert offer is not None
        account = get_account(session, phone)

        # The buyer's own receipt, found anywhere in the exchange rather than only in the
        # last line — TG GET's arrives mid-script and `await_final` may well overwrite it.
        handover = _handover_acknowledged(interpreter.transcript, phone)

        offer.state = OfferState.CLASSIFIED
        offer.verdict = result.verdict
        offer.matched_marker_id = result.matched_marker_id
        offer.price_cents = result.price_cents
        offer.quoted_price_cents = result.quoted_price_cents or (
            handover.price_cents if handover else None
        )
        offer.sign_out_required = interpreter.sign_out_required or requires_sign_out
        offer.sent_at = utcnow()
        offer.replied_at = utcnow() if reply else None
        offer.error_detail = result.reason
        window = result.verification_seconds or (
            handover.verification_seconds if handover else None
        )
        if window:
            offer.verification_deadline_at = utcnow() + timedelta(seconds=window)

        session.add(
            Transcript(offer_id=offer.id, messages=interpreter.transcript, raw_reply=reply[:4000])
        )

        # A buyer that will not credit while our session is live is owed the sign-out from
        # the moment it acknowledges the number, not from the moment it pays — for TG GET
        # those are the same event only if we sign out first, and for TG-Lion the credit is
        # eighteen hours away. Recording the acknowledgement is what lets settlement happen
        # without a `sold` verdict; it is the buyer's own message, not a marker's opinion.
        owed_sign_out = handover is not None and requires_sign_out
        if owed_sign_out:
            offer.handover_ack_at = utcnow()

        # P2 stops here. Nothing below the door.
        if result.verdict in DESTRUCTIVE_VERDICTS or owed_sign_out:
            offer.state = OfferState.NEEDS_ATTENTION
            offer.error_code = "settlement.not_implemented" if not dry_run else None
            if owed_sign_out and not dry_run:
                # The buyer is holding it. Nobody else may be offered it, and if the door
                # refuses below, it must stay that way rather than falling back to sellable.
                account.availability = Availability.HELD
                account.held_reason = (
                    f"{buyer_display} acknowledged this number and is holding it; awaiting sign-out"
                )
            else:
                account.availability = Availability.SELLABLE
        else:
            offer.state = OfferState.SETTLED
            offer.settled_at = utcnow()
            account.availability = (
                Availability.LOCKED_2FA
                if result.verdict is Verdict.NEEDS_2FA
                else Availability.SELLABLE
            )

        if result.verdict is Verdict.COUNTRY_FULL and account.country_iso:
            existing = session.get(CountryCapacity, (buyer_id, account.country_iso))
            if existing is None:
                session.add(
                    CountryCapacity(
                        buyer_id=buyer_id,
                        country_iso=account.country_iso,
                        last_full_at=utcnow(),
                        reopen_after_at=utcnow() + timedelta(hours=24),
                        note="buyer reported the country full during a run",
                    )
                )

        audit.record(
            session,
            action=f"offer.{result.verdict.value}",
            actor=actor,
            entity_type="offer",
            entity_id=offer_id,
            run_id=run_id,
            after={
                "phone": phone,
                "verdict": result.verdict.value,
                "marker": result.matched_marker_id,
                "rules_version": version,
                "price_cents": result.price_cents,
                "handover_ack": owed_sign_out,
                "dry_run": dry_run,
            },
        )

    if owed_sign_out:
        log.info(
            "offer.handover_acknowledged",
            phone=phone,
            buyer=buyer_key,
            quoted_price_cents=handover.price_cents if handover else None,
            verdict=result.verdict.value,
        )

    return OfferOutcome(
        phone=phone,
        verdict=result.verdict,
        price_cents=result.price_cents,
        quoted_price_cents=result.quoted_price_cents
        or (handover.price_cents if handover else None),
        detail=result.reason,
        offer_id=offer_id,
        transcript=interpreter.transcript,
        sign_out_required=interpreter.sign_out_required or bool(requires_sign_out),
        handover_ack=owed_sign_out and not dry_run,
    )
