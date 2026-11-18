"""Selling one account through a mini-app buyer's own HTTP backend.

This is the writing half of the mini-app transport (**D20**). The reading half — auth,
membership, the order book, the books — has lived in `infra/miniapp/` since 2026-09-09
(`docs/capture/newone-miniapp.md`); this module is the sale, driven the way the buyer's own
bundle drives it:

    membership → permissions → send-code (login) → the buyer asks Telegram for a code
    → read it from the account's own Telegram → sign-in → the buyer answers
    *"Your account has been added"* (empty ``awaiting``) or an ``error_code``.

Only NewOne Receiver uses this today. The rules it keeps are the ones every transport keeps:

- **Nothing here signs an account out.** The exchange reports *the buyer has the account*;
  settlement stays outside, behind the confirmation token, exactly as it does for the chat
  buyers.
- **A credential is never returned in a value that gets logged** — ``init_data``, the code,
  and the tokens are arguments and fields, never part of a log line (**T10**).
- **A refusal that destroys the account is not improvised past.** `product_rejected` means
  the buyer deleted it; the account is filed accordingly and never quietly returned to the
  pool.
"""

from __future__ import annotations

import asyncio
import math
import time
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass, field

from ..config import get_settings
from ..domain.buyer_messages import BuyerEvent, EventKind
from ..domain.classifier import Classification
from ..domain.states import OfferStage, Verdict
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.miniapp import (
    SUBMIT_TYPE_LOGIN,
    MiniAppAuthError,
    MiniAppError,
    get_miniapp,
)

log = get_logger("miniapp_selling")

#: The buyer's own `error_code` → our verdict. Read out of the buyer's bundle, where every
#: refusal already has a stable name; this is the mini-app counterpart of the chat buyers'
#: markers. The prose beside the code is kept as the row's detail.
_VERDICTS: dict[str, Verdict] = {
    "product_rejected": Verdict.REJECTED,
    "phone_number_unoccupied": Verdict.FAILED,
    "phone_number_occupied": Verdict.FAILED,
    "phone_number_invalid": Verdict.FAILED,
    "phone_number_banned": Verdict.REJECTED,
    "phone_number_flood": Verdict.FAILED,
    "session_password_needed": Verdict.NEEDS_2FA,
    "password_hash_invalid": Verdict.NEEDS_2FA,
    "password_incorrect": Verdict.NEEDS_2FA,
    "idempotency_key_reused": Verdict.DUPLICATE,
    "idempotency_in_progress": Verdict.UNKNOWN,
    "code_payment_required": Verdict.FAILED,
    "send_code_unavailable": Verdict.FAILED,
    "submit_throttled": Verdict.FAILED,
    "account_action_not_allowed": Verdict.FAILED,
    "email_invalid": Verdict.FAILED,
    "email_domain_not_acceptable": Verdict.FAILED,
    "email_flood": Verdict.FAILED,
    "email_hash_expired": Verdict.FAILED,
    "email_verify_expired": Verdict.FAILED,
    "auto_email_failed": Verdict.FAILED,
    "auto_email_not_available": Verdict.FAILED,
    "session_expired": Verdict.UNKNOWN,
    "session_not_found": Verdict.UNKNOWN,
}

#: Answers the seller (not the account) cannot act on — the run stops, as **D70** does for a
#: chat buyer under maintenance.
_SELLER_STOPS = frozenset({"submit_throttled", "account_action_not_allowed"})

#: Answers that mean *the code we sent was not the one they wanted* — a fresh one may work.
_CODE_RETRIES = frozenset({"phone_code_invalid", "phone_code_expired", "code_invalid"})

#: Their words for *authenticate again* on a call made under a kept token (the HTTP gateway's
#: own list, minus `invalid_init_data`, which only an `open` can answer with).
_AUTH_CODES = frozenset({"invalid_access_token", "expired_access_token"})

#: Their words for *the account is in* — the toast the app shows, verbatim from its bundle.
_ACCOUNT_ADDED = "Your account has been added"


def _e164(phone: str) -> str:
    """The number as the buyer must be given it: ``+`` and the digits."""
    return f"+{phone.lstrip('+')}"


@dataclass
class MiniAppExchange:
    """What one mini-app sale produced, shaped for `selling._offer_one_miniapp`.

    ``result`` is a :class:`Classification` built directly from the buyer's `error_code`,
    because a mini-app buyer has no chat text for a marker to match. ``handover_event`` is
    the synthetic :class:`BuyerEvent` that lets the shared offer machinery record the
    hand-over and the settlement exactly as it does for the chat buyers.
    """

    result: Classification = field(
        default_factory=lambda: Classification(Verdict.UNKNOWN, reason="nothing happened")
    )
    transcript: list[dict] = field(default_factory=list)
    raw_reply: str = ""
    buyer_unavailable: bool = False
    stopped_before_submit: bool = False
    """The run was stopped, and the stop was seen just before this number would have gone to
    the buyer's app (review **S4**). Nothing was submitted; the caller files it as stopped."""
    """The buyer's app refused the **seller**, not this number: a sign-in blob it would not
    take, a channel not joined, no permission to add accounts, or one of `_SELLER_STOPS`. The
    next number would be answered the same way, so the caller carries this to the run, which
    stops (**D70**) — whether or not the exchange also failed."""
    code_never_came: bool = False
    sign_out_required: bool = False
    handover_event: BuyerEvent | None = None
    otp_attempts: int = 0
    otp_received: bool = False
    submitted: bool = False
    """Did the number reach the buyer's backend? Decides whether a failed offer is aborted
    or held for a person — the same question `_was_submitted` answers for a chat dialogue."""
    code_sent: bool = False
    """Did the **login code** go to the buyer? Only then can the buyer hold the account — and
    only then is a refusal the buyer *deleting* it (2026-11-09). A number refused at
    `send-code` was never handed over: it stays ours, whatever the error code says."""
    error_code: str = ""
    """The buyer's own ``error_code`` behind the verdict, verbatim, for the filing to read."""
    error: str = ""
    """Why the exchange could not be carried out — initData refused, the app did not answer,
    or the buyer's app refusing the *seller* before any number went (not a member of its
    channel, no permission to add accounts). The offer is recorded as a failure, never as a
    verdict."""
    publish: Callable[[list[dict]], None] | None = None
    """Called with the transcript so far on every line — so the console reads the exchange as
    it happens, not only at each stage change. Until 2026-11-09 the lines between two stages
    reached the row only when the offer closed, and *Sending number* read *Nothing said yet*."""

    def log_line(self, direction: str, text: str) -> None:
        self.transcript.append({"direction": direction, "text": text, "at": utcnow().isoformat()})
        if self.publish is not None:
            try:
                self.publish(list(self.transcript))
            except Exception:  # pragma: no cover - watching must never break a sale
                log.warning("miniapp.line_not_published")


class MiniAppSessionCache:
    """One sign-in to the buyer's app per run, not one per account (2026-11-09).

    Every offer used to mint a fresh ``initData`` blob through Telegram (``requestWebView``),
    authenticate, read the membership and the permissions — four round trips before the number
    went over, repeated for each of fifty accounts, all of them answering the same thing. The
    token the buyer hands back is good for ``expires_in`` seconds (300 observed), so one session
    is kept for the run and opened again only when it is about to expire or the buyer refuses it
    (``invalid_access_token``). The membership and the permission to add accounts are facts
    about the *seller*, read once per session.

    The run owns the cache and closes it at the end; an exchange never closes a cached session.
    ``now`` is injectable so a test can age the token without sleeping.
    """

    #: Reopen this many seconds before the token's own expiry, so a sale never starts on a
    #: token that dies half way through it.
    MARGIN_S = 45

    def __init__(self, now: Callable[[], float] | None = None) -> None:
        self._now = now or time.monotonic
        self._app = None
        self._opened_at = 0.0
        self._expires_in: int | None = None
        self.checked = False
        """Membership and permissions read on the current session."""
        self.opens = 0

    @property
    def stale(self) -> bool:
        if self._app is None:
            return True
        if not self._expires_in:
            return False
        return self._now() - self._opened_at >= max(1, self._expires_in - self.MARGIN_S)

    async def open(self, seller_client, peer):
        """The session to use now — the kept one, or a fresh one when none is good."""
        if not self.stale:
            return self._app
        await self.close()
        init_data = await seller_client.mini_app_init_data(peer)
        self._app = await get_miniapp().open(init_data=init_data)
        self._opened_at = self._now()
        self._expires_in = getattr(self._app, "expires_in", None)
        self.checked = False
        self.opens += 1
        return self._app

    async def invalidate(self) -> None:
        """The buyer refused the token: forget it, so the next ``open`` mints a fresh one."""
        await self.close()

    async def close(self) -> None:
        app, self._app = self._app, None
        self.checked = False
        if app is not None:
            try:
                await app.close()
            except Exception:  # pragma: no cover - closing must never mask a verdict
                log.warning("miniapp.close_failed")


def _classify_error(code: str, message: str) -> tuple[Verdict, str]:
    """One `error_code` into one verdict, with the buyer's prose as the row's detail."""
    key = (code or "").lower()
    verdict = _VERDICTS.get(key, Verdict.UNKNOWN)
    detail = message or code
    if verdict is Verdict.NEEDS_2FA:
        detail = f"the buyer wants the cloud password for this account ({detail})"
    elif verdict is Verdict.DUPLICATE:
        detail = f"the buyer has already seen this number ({detail})"
    return verdict, detail


async def _telegram_wrote_since(account_client, seconds: int) -> bool:
    """Has Telegram written anything to the account's service chat in ``seconds``?

    The mini-app mirror of the dialogue's §241 question: when the chat's newest message
    predates the buyer's code request, the code went somewhere else, and more listens
    change nothing. A read that fails answers *yes* — a failed read is not silence.
    """
    try:
        state = await account_client.service_chat_state()
    except Exception:  # pragma: no cover - a gateway that raises rather than reports
        return True
    if getattr(state, "unreadable", False):
        return True
    if getattr(state, "code_age_s", None) is not None:
        return True
    if getattr(state, "newest_age_s", None) is None:
        return False
    return state.newest_age_s <= seconds + 15


async def _read_login_code(
    account_client,
    ex: MiniAppExchange,
    attempts: int,
    wait_s: int,
    acknowledged_at: float,
    *,
    refused: Collection[str] = (),
    asked_at: float | None = None,
) -> str | None:
    """The code from the account's own Telegram: chat first, then a listen, then the chat again.

    The same order the chat dialogue and the hand-sale use — a push that lands while the exit
    is resetting is never delivered, but the code is still in the chat.

    **After the buyer has refused a code** (2026-11-18): ``refused`` is every code it turned
    down as invalid or expired, and ``asked_at`` the moment a fresh one was asked for. The
    newest code in the chat is the refused one until the fresh one lands, and the chat was read
    five minutes back (`login_code_recent_seconds`) — so the refused code was read again, sent
    again, and refused again, up to ``code_attempts`` times, while the fresh one went unread.
    A refused code is never taken now, and after the ask the chat is read only as far back as
    the ask, give or take the allowance a run already makes for Telegram's clock and ours
    (`selling.SERVICE_CHAT_CLOCK_SLACK_S`).
    """
    from .selling import SERVICE_CHAT_CLOCK_SLACK_S

    loop = asyncio.get_running_loop()
    recent_s = get_settings().login_code_recent_seconds
    said_refused = False

    def window() -> int:
        if asked_at is None:
            return recent_s
        since = max(1, math.ceil(loop.time() - asked_at))
        return min(recent_s, since + SERVICE_CHAT_CLOCK_SLACK_S)

    def fresh(code: str | None) -> str | None:
        nonlocal said_refused
        if not code or code not in refused:
            return code
        if not said_refused:
            said_refused = True
            ex.log_line(
                "system",
                "the code in the account's chat is the one the buyer refused — not sent "
                "again; waiting for the fresh one",
            )
        return None

    code = fresh(await account_client.recent_login_code(window()))
    if code:
        ex.log_line("system", "the login code was already in the account's chat")
        return code
    for _ in range(1, max(1, attempts) + 1):
        ex.otp_attempts += 1
        code = fresh(await account_client.wait_for_login_code(wait_s))
        if code:
            break
        code = fresh(await account_client.recent_login_code(window()))
        if code:
            ex.log_line("system", "no update arrived, but the code was in the account's chat")
            break
        listened = ex.otp_attempts * wait_s
        since = int(asyncio.get_running_loop().time() - acknowledged_at)
        listened = max(listened, since)
        if not await _telegram_wrote_since(account_client, listened):
            ex.code_never_came = True
            ex.log_line(
                "system",
                f"nothing reached this account's Telegram in the {listened}s listened — "
                "not waiting for the other attempts",
            )
            break
    ex.otp_received = bool(code)
    return code


async def run_exchange(
    *,
    seller_client,
    account_client,
    peer,
    buyer,
    phone: str,
    dry_run: bool,
    on_stage=None,
    should_cancel=None,
    cancels_inside=None,
    notes: list[dict] | None = None,
    cache: MiniAppSessionCache | None = None,
    exchange: MiniAppExchange | None = None,
) -> MiniAppExchange:
    """Drive one mini-app sale end to end and come back with a verdict-shaped result.

    The caller has already opened the account's own client and signed the other devices out
    (or observed them) — the same pre-hand-over work a chat offer does. Everything here is
    the buyer's own sequence, over its own HTTP backend.

    ``notes`` are the lines the hand-over preparation already wrote (other devices signed out,
    or left alone); they open the transcript so every publication carries them. ``cache`` is the
    run's one session to the buyer's app; without one, a session is opened and closed here.

    ``exchange`` is the record to fill, when the caller made one. Every answer the buyer's app
    can give comes back as a verdict, but a call that dies under this function leaves it as an
    exception — and then the only record of *the number was submitted* and *the code was sent*
    is the object being filled. A caller that has to file the offer whatever happens hands its
    own in, so those facts and the conversation so far are still in its hands (2026-11-11).

    ``should_cancel`` is asked before the number goes to the buyer's app, where any stop keeps
    it back; ``cancels_inside`` while the login code is read and held, where only a stop that
    reaches inside an offer — the emergency stop — keeps the code back (**D130**).
    """
    ex = exchange if exchange is not None else MiniAppExchange()
    ex.transcript.extend(notes or [])
    current: list[OfferStage | None] = [None]

    def publish(transcript: list[dict]) -> None:
        if on_stage is not None and current[0] is not None:
            on_stage(current[0], transcript)

    def stage(s: OfferStage) -> None:
        current[0] = s
        if on_stage is not None:
            try:
                on_stage(s, list(ex.transcript))
            except Exception:  # pragma: no cover - watching must never break a run
                log.warning("miniapp.stage_not_published", stage=str(s))

    ex.publish = publish

    def idem() -> str:
        return str(uuid.uuid4())

    stage(OfferStage.OPENING)
    app = None
    owned = cache is None
    try:
        if cache is not None:
            app = await cache.open(seller_client, peer)
        else:
            init_data = await seller_client.mini_app_init_data(peer)
            app = await get_miniapp().open(init_data=init_data)
    except MiniAppAuthError as exc:
        # A fresh blob was refused. The whole run cannot sell right now.
        ex.buyer_unavailable = True
        ex.error = f"{buyer.display_name} refused the fresh sign-in blob ({exc.message})"
        return ex
    except MiniAppError as exc:
        ex.error = exc.message
        return ex
    except Exception as exc:  # pragma: no cover - depends on Telethon's mood
        ex.error = f"could not open the buyer's app: {str(exc)[:300]}"
        return ex

    try:
        # Facts about the seller, not the number: read once per session when the run keeps
        # one, as they were read once per account before.
        if cache is None or not cache.checked:
            membership = await app.membership()
            # Two answers about the **seller**, read before any number goes. They are an
            # `error` beside the flag, the way a refused sign-in blob is above: the caller
            # files that pair as *nothing was sent* — aborted, out of **B6**'s count — and
            # stops the run. As a line in the transcript alone, each number in the selection
            # was filed `settled / unknown` and the run walked on (review **S6**, 2026-11-11).
            if not membership.is_member:
                missing = (
                    ", ".join(c.url or str(c.channel_id) for c in membership.missing) or "a channel"
                )
                ex.buyer_unavailable = True
                ex.error = (
                    f"{buyer.display_name} wants you to join {missing} before it will sell — "
                    "the number was not sent"
                )
                return ex
            me = await app.account()
            if not me.permissions.add_account:
                ex.buyer_unavailable = True
                ex.error = (
                    f"{buyer.display_name} has not granted this account permission to add "
                    "accounts — the number was not sent"
                )
                return ex
            if cache is not None:
                cache.checked = True

        # A dry run stops before the number goes over — the same rule the chat dialogue
        # keeps, where `/sell` goes out but the number does not. The free half of a
        # rehearsal is the membership and permission check above; sending the number is
        # the hand-over itself and never happens in a rehearsal.
        if dry_run:
            ex.log_line(
                "system", f"dry run — the buyer's door is open; would submit +{phone} and did not"
            )
            ex.result = Classification(
                Verdict.REHEARSED,
                reason="dry run — the number was never submitted to the buyer's app",
            )
            return ex

        # The last moment at which stopping is free (review **S4**): asked here, as the chat
        # dialogue asks it before `submit_account`. It was asked only before the login code
        # was read, by which time the buyer's app has the number.
        if should_cancel is not None and should_cancel():
            ex.stopped_before_submit = True
            ex.log_line("system", "the run was stopped before this number was sent; not sent")
            return ex

        stage(OfferStage.SUBMITTING_NUMBER)
        ex.submitted = True
        ex.log_line("out", f"submit +{phone} to the buyer's app (login)")
        try:
            try:
                session = await app.send_code(
                    phone_number=_e164(phone),
                    submit_type=SUBMIT_TYPE_LOGIN,
                    idempotency_key=idem(),
                )
            except MiniAppError as exc:
                # The kept token died between two accounts: sign in once more and ask again.
                # Nothing reached the buyer under the old one — it refused the call outright.
                stale_token = isinstance(exc, MiniAppAuthError) or (
                    (exc.error_code or "").lower() in _AUTH_CODES
                )
                if cache is None or not stale_token:
                    raise
                ex.log_line("system", "the buyer's app wants a fresh sign-in; signing in again")
                await cache.invalidate()
                app = await cache.open(seller_client, peer)
                cache.checked = True
                session = await app.send_code(
                    phone_number=_e164(phone),
                    submit_type=SUBMIT_TYPE_LOGIN,
                    idempotency_key=idem(),
                )
        except MiniAppError as exc:
            verdict, detail = _classify_error(exc.error_code, exc.message)
            if exc.error_code.lower() in _SELLER_STOPS:
                ex.buyer_unavailable = True
            ex.result = Classification(verdict, reason=detail)
            ex.raw_reply = detail
            ex.error_code = (exc.error_code or "").lower()
            ex.log_line("in", detail)
            return ex

        # The buyer's backend has accepted the number and is asking Telegram for a code.
        # Everything from here is timed from this moment, exactly as the chat dialogue
        # times it from the buyer's acknowledgement.
        acknowledged_at = asyncio.get_running_loop().time()
        ex.log_line(
            "system",
            f"the buyer accepted the number; it wants {session.awaiting or 'nothing more'} "
            f"(price ${(session.price_cents or 0) / 100:.2f}, "
            f"verifies in {session.verification_seconds or 0}s)",
        )

        if session.done:
            # send-code itself completed. Unusual, and no code ever left us — record it
            # honestly rather than guessing a hand-over.
            ex.result = Classification(
                Verdict.UNKNOWN, reason="the buyer answered send-code with no further step"
            )
            ex.raw_reply = _ACCOUNT_ADDED
            ex.log_line("in", ex.raw_reply)
            return ex

        if session.wants_email:
            ex.result = Classification(
                Verdict.FAILED,
                reason="the buyer wants an email login for this number — not supported yet; "
                "the account stays ours",
            )
            ex.raw_reply = "the buyer wants an email login"
            ex.log_line("in", ex.raw_reply)
            return ex

        if not session.wants_code and not session.wants_password:
            ex.result = Classification(
                Verdict.UNKNOWN, reason=f"the buyer answered awaiting={session.awaiting!r}"
            )
            ex.raw_reply = f"awaiting={session.awaiting!r}"
            ex.log_line("in", ex.raw_reply)
            return ex

        if session.wants_password:
            # A cloud password asked for before any code. We never improvise one (**R2**).
            verdict, detail = _classify_error("session_password_needed", session.awaiting)
            ex.result = Classification(verdict, reason=detail)
            ex.raw_reply = detail
            ex.error_code = "session_password_needed"
            ex.log_line("in", detail)
            return ex

        # The normal path: the buyer asked Telegram for a login code.
        stage(OfferStage.OTP_REQUESTED)
        stage(OfferStage.READING_CODE)
        attempts = int(buyer.code_attempts or 3)
        wait_s = int(buyer.code_wait_seconds or 40)
        #: Every code the buyer turned down, and when a fresh one was asked for: a code it
        #: refused is not sent again, and after the ask only a code newer than it is taken
        #: (`_read_login_code`, 2026-11-18).
        refused: set[str] = set()
        asked_at: float | None = None
        # Once the number is with the buyer's app, only a stop that reaches inside an offer —
        # the emergency stop — keeps the code back; an ordinary stop lets the account finish
        # (**D130**). ``cancels_inside`` is the run's word for that; without one, any stop.
        reaches_in = cancels_inside if cancels_inside is not None else should_cancel
        for _attempt in range(1, max(1, attempts) + 1):
            if reaches_in is not None and reaches_in():
                ex.log_line("system", "cancelled while holding the login code; not sent")
                ex.result = Classification(
                    Verdict.FAILED, reason="the run was stopped while the code was being read"
                )
                return ex

            code = await _read_login_code(
                account_client,
                ex,
                attempts,
                wait_s,
                acknowledged_at,
                refused=refused,
                asked_at=asked_at,
            )
            if not code:
                ex.log_line("system", "no login code arrived")
                ex.result = Classification(
                    Verdict.UNKNOWN,
                    reason=(
                        "the login code never reached this account's Telegram"
                        if ex.code_never_came
                        else "no login code could be read"
                    ),
                )
                return ex

            # Asked again with the code in hand (review **S4**). The check at the top of
            # this loop is before a read that can take forty seconds a try; a stop pressed
            # during it was not seen, and the code went to the buyer's app. A code that has
            # not been sent is an account that has not been handed over (**D44**).
            if reaches_in is not None and reaches_in():
                ex.log_line("system", "cancelled while holding the login code; not sent")
                ex.result = Classification(
                    Verdict.FAILED, reason="the run was stopped while the code was held"
                )
                return ex

            ex.log_line("system", "login code received; sending it to the buyer's app")
            # From here the buyer has what it needs to sign in as the account: a refusal
            # after this point is the buyer *holding and deleting* it, not declining it.
            ex.code_sent = True
            try:
                after = await app.sign_in(
                    session_uuid=session.session_uuid,
                    phone_code=code,
                    password=None,
                    idempotency_key=idem(),
                )
            except MiniAppError as exc:
                code_error = (exc.error_code or "").lower()
                if code_error in _CODE_RETRIES:
                    refused.add(code)
                    ex.log_line(
                        "system",
                        f"the buyer refused the code ({exc.error_code}); asking for a fresh one",
                    )
                    if _attempt < max(1, attempts):
                        # Marked before the call: a code that lands while it is in flight is
                        # already the fresh one.
                        asked_at = asyncio.get_running_loop().time()
                        await app.resend_code(
                            session_uuid=session.session_uuid, idempotency_key=idem()
                        )
                    continue
                verdict, detail = _classify_error(exc.error_code, exc.message)
                if code_error == "product_rejected":
                    ex.handover_event = BuyerEvent(
                        kind=EventKind.REJECTED,
                        phone=phone,
                        detail=detail,
                        raw=detail,
                    )
                if code_error in _SELLER_STOPS:
                    ex.buyer_unavailable = True
                ex.result = Classification(verdict, reason=detail)
                ex.raw_reply = detail
                ex.error_code = code_error
                ex.log_line("in", detail)
                return ex

            # The code itself is never written down; the transcript records only the fact.
            ex.log_line("out", "«login code»")
            stage(OfferStage.CODE_SENT)
            ex.raw_reply = _ACCOUNT_ADDED if after.done else f"awaiting={after.awaiting!r}"
            ex.log_line("in", ex.raw_reply)

            if after.done:
                ex.sign_out_required = True
                ex.handover_event = BuyerEvent(
                    kind=EventKind.RECEIVED,
                    phone=phone,
                    price_cents=session.price_cents,
                    verification_seconds=session.verification_seconds,
                    raw=ex.raw_reply,
                )
                ex.result = Classification(
                    Verdict.SOLD,
                    price_cents=after.price_cents or session.price_cents,
                    quoted_price_cents=session.price_cents,
                    verification_seconds=after.verification_seconds or session.verification_seconds,
                    phone=phone,
                    reason=f"the buyer's app answered: {_ACCOUNT_ADDED}",
                )
                return ex

            if after.wants_password:
                verdict, detail = _classify_error("session_password_needed", after.awaiting)
                ex.result = Classification(verdict, reason=detail)
                ex.raw_reply = detail
                ex.error_code = "session_password_needed"
                ex.log_line("in", detail)
                return ex

            if after.wants_email:
                ex.result = Classification(
                    Verdict.FAILED,
                    reason="the buyer wants an email login for this number — not supported yet; "
                    "the account stays ours",
                )
                return ex

            ex.result = Classification(
                Verdict.UNKNOWN, reason=f"the buyer answered awaiting={after.awaiting!r}"
            )
            return ex

        # Every code attempt was refused as invalid/expired.
        ex.result = Classification(
            Verdict.FAILED,
            reason=f"the buyer refused {attempts} login code(s); the account stays ours",
        )
        return ex
    finally:
        # A session this exchange opened is closed here; the run's kept one is the run's.
        if owned and app is not None:
            try:
                await app.close()
            except Exception:  # pragma: no cover - closing must never mask the verdict
                log.warning("miniapp.close_failed", phone=phone)
