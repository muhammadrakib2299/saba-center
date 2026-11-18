"""Proving an account signs in.

**B3**: an account becomes `sellable` only after a proved sign-in. Assumption is not proof —
the predecessor's inventory carried `Alive` on accounts nobody had checked in weeks.

Three rules live here and each one is a mistake somebody has already made:

* **An unreachable account is never demoted.** A proxy outage would otherwise turn the whole
  stock dead in one sweep (**R5**).
* **A flood wait reschedules; it does not retry.** Every account shares the same official
  `api_id` (**V5**), so flood behaviour is a shared resource, not a per-account signal.
* **One client per account, ever.** Session files are SQLite; two clients corrupt them
  (**B23**, **I6**).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.errors import ConflictError, NoExitError, NotFoundError, ProxyAccountMissing
from ..domain.phones import normalise_phone, same_number
from ..domain.sidecar import parse_sidecar
from ..domain.states import Availability, Liveness, QuarantineReason
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account
from ..infra.secrets import secret_box
from ..infra.telegram import (
    AccountCredential,
    AccountSnapshot,
    ProxySpec,
    VerifyOutcome,
    VerifyResult,
    get_gateway,
)
from ..infra.telegram.gateway import FloodWait, SessionEnded
from ..infra.vault import Vault, atomic_write_bytes
from . import app_settings, audit, inventory, possession

log = get_logger("verify")

LEASE_SECONDS = 120

#: Extra attempts for an UNREACHABLE dial, and only for that outcome. One, deliberately:
#: the transient hang clears on the next try, and a genuinely unreachable account should not
#: cost the worker two full timeouts every sweep.
UNREACHABLE_RETRIES = 1

#: Bounded network steps inside one attempt: connect, whoami, snapshot.
_STEPS_PER_ATTEMPT = 3


def verify_lease_seconds() -> int:
    """A lease that outlives the work it protects.

    The flat 120s was already close with one attempt (connect + whoami + snapshot, each
    bounded by ``verify_timeout_s``), and a retry can double it. A lease that expires mid-dial
    lets a second worker claim the same account, and two Telethon clients on one ``.session``
    corrupt it (**B23**, **I6**) — an account destroyed to save a few seconds of lock.

    So it is derived rather than guessed, and it moves with the timeout instead of silently
    falling behind it.
    """
    budget = get_settings().verify_timeout_s * _STEPS_PER_ATTEMPT * (1 + UNREACHABLE_RETRIES)
    return max(LEASE_SECONDS, budget + 30)


#: Outcome → (liveness, availability). ``UNREACHABLE`` is absent on purpose: it changes
#: nothing but the timestamp and the recorded reason.
#:
#: ``NEEDS_2FA`` is the *sign-in* shape of a cloud password — Telethon's
#: ``SessionPasswordNeededError`` — and an imported session, already signed in, never
#: produces it. The shape that actually happens is ``ALIVE`` with ``has_cloud_password``
#: answering *yes*, and ``verify_account`` routes that to the same ``locked_2fa`` (**D84**).
OUTCOME_MAP: dict[VerifyOutcome, tuple[Liveness, Availability]] = {
    VerifyOutcome.ALIVE: (Liveness.ALIVE, Availability.SELLABLE),
    VerifyOutcome.DEAD: (Liveness.DEAD, Availability.QUARANTINED),
    VerifyOutcome.BANNED: (Liveness.BANNED, Availability.QUARANTINED),
    VerifyOutcome.NEEDS_2FA: (Liveness.ALIVE, Availability.LOCKED_2FA),
}


#: Outcome → the refusal it is filed under (**D41**, amended by **D69**). Only Telegram's own
#: refusals appear here: ``UNREACHABLE`` is the network's answer and never refuses anything, and
#: ``NEEDS_2FA`` is an account that *is* alive behind a password we may yet hold.
#:
#: Since **D69** a refusal *sets the account aside* rather than deleting its row — `quarantined`
#: with `disposition = dead` / `banned` and Telegram's own sentence on it — so the reason names a
#: fate rather than a folder. The pair stays in the vault.
REJECTION_REASON: dict[VerifyOutcome, QuarantineReason] = {
    VerifyOutcome.DEAD: QuarantineReason.DEAD_SESSION,
    VerifyOutcome.BANNED: QuarantineReason.BANNED_ACCOUNT,
}


@dataclass(frozen=True, slots=True)
class VerificationReport:
    phone: str
    outcome: str
    liveness: str
    availability: str
    detail: str = ""
    retry_after_s: int | None = None
    rejected: bool = False
    """Telegram refused the account: it is set aside under its fate, with Telegram's own
    sentence on the row (**D69**). The row stays and the pair stays in the vault — what changed
    is that the number can no longer be sold and no longer counts as stock."""
    disposition: str = ""
    """Which fate it was filed under — ``dead`` or ``banned``. Empty when nothing was refused."""


def build_credential(session: Session, account: Account) -> AccountCredential:
    """Assemble everything needed to dial as this account.

    Secrets are decrypted here, in the service layer, so the adapter never touches the
    database or the secret box.

    **No exit, no credential** (review **T2**). An empty proxy used to be assembled and dialled:
    a direct connection from this machine's own IP, which every exit in the stock exists to
    prevent (**R5**). Every dial of a stock account comes through here — a verify, a run, the
    login-code reader, a sign-out, a clear, a reset, a scan — so this one refusal covers them
    all, and :class:`NoExitError` says how to give the account an exit.

    **No placeholder, no credential either** (``bugs.md``, 2026-11-18). An exit whose password is
    a provider's placeholder, with no account for that provider connected here, raises
    :class:`ProxyAccountMissing` (a ``NoExitError``) from ``proxies.current_exit`` — so the same
    doors refuse it in its own words, and the provider is never sent the placeholder.
    """
    vault = Vault()
    api_hash = secret_box.decrypt(
        account.api_hash_enc, table="accounts", column="api_hash", row=account.phone
    )
    if not api_hash or not account.api_id:
        raise ConflictError(
            f"{account.phone} has no API credentials in its sidecar; it cannot be dialled."
        )

    # Both credential halves are resolved at *dial* time, not only at import. The username
    # carries the account's security name, an account-wide setting the sidecar cannot know has
    # changed; the stored password is the sidecar's, and for kookeey exits it is a template that
    # needs the operator's master password. Resolving them here is what lets a re-verify recover
    # an account imported before either changed, with no re-import — and TG Lab's GUI bridge
    # asks the same function, so the two cannot leave through different exits (T1).
    from .proxies import current_exit

    exit_value = current_exit(session, account)
    if exit_value is None:
        raise NoExitError.for_phone(account.phone)
    proxy_spec = ProxySpec(
        kind=exit_value.kind,
        host=exit_value.host,
        port=exit_value.port,
        username=exit_value.username,
        password=exit_value.password,
        rdns=exit_value.rdns,
    )

    fingerprint = dict(account.device_fingerprint or {})
    if not fingerprint:
        # Fall back to the untouched sidecar; the database copy is derived, that file is source.
        try:
            import json

            fingerprint = parse_sidecar(
                json.loads(vault.sidecar_path(account.phone).read_text(encoding="utf-8-sig"))
            ).device_fingerprint
        except Exception:  # pragma: no cover - the importer already validated this
            fingerprint = {}

    return AccountCredential(
        phone=account.phone,
        session_path=vault.session_path(account.phone),
        api_id=int(account.api_id),
        api_hash=api_hash.decode(),
        device_fingerprint=fingerprint,
        proxy=proxy_spec,
    )


def _store_snapshot(account: Account, snapshot: AccountSnapshot) -> None:
    """Keep what the account looks like from the inside. Never raises.

    A snapshot is a courtesy, not a verdict: it is taken *after* the outcome is decided, and
    a disk error writing a JPEG must not be able to change whether an account is sellable.
    """
    now = utcnow()
    if snapshot.scanned:
        account.dialogs = dict(snapshot.dialogs)
        account.dialogs_at = now

    photo_path = Vault().photo_path(account.phone)
    try:
        if snapshot.photo:
            photo_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(photo_path, snapshot.photo)
            account.has_photo = True
        else:
            photo_path.unlink(missing_ok=True)
            account.has_photo = False
        account.photo_at = now
    except OSError as exc:
        log.info("verify.photo_not_stored", phone=account.phone, detail=str(exc)[:120])


def _acquire_lease(
    session: Session, account: Account, owner: str, *, seconds: int = LEASE_SECONDS
) -> bool:
    now = utcnow()
    if account.lease_until and account.lease_until > now and account.lease_owner != owner:
        return False
    account.lease_owner = owner
    account.lease_until = now + timedelta(seconds=seconds)
    return True


def _release_lease(account: Account) -> None:
    account.lease_owner = None
    account.lease_until = None


def release_lease_held_by(phone: str, owner: str) -> None:
    """Give an account back — in a session of its own, and only if ``owner`` still holds it.

    For the ``finally`` of a caller that took the lease several transactions ago and has no
    open session left to give it back with: a run's offer, a settlement's sign-out.

    It checks the owner rather than clearing the row, because a blind :func:`_release_lease`
    hands somebody else's account away. A lease that lapsed mid-work can already have been
    claimed by another task, and clearing it then is precisely how two Telethon clients end
    up on one ``.session`` file (**B23**, **I6**). Missing, sold or already free is a no-op.
    """
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        if account is not None and account.lease_owner == owner:
            _release_lease(account)


#: What a row with no credentials is told, here and at every door that would dial it.
UNDIALABLE = "has no API credentials in its sidecar; it cannot be dialled"


def _undialable(session: Session, account: Account, owner: str) -> VerificationReport:
    """The verdict on a row nothing can dial: out of the pool, with the sentence on it.

    A row that cannot be dialled cannot be sold either — a run builds the same credential, and a
    hand sale reads its login code through it — so one still in the pool (unverified or
    sellable) is set aside, with no fate: it is not dead, nobody asked Telegram. A row already
    held, parked or set aside keeps where it is; the answer is the whole of it.
    """
    sentence = f"{account.phone} {UNDIALABLE}"
    if account.availability in (Availability.UNVERIFIED, Availability.SELLABLE):
        line = f"{utcnow():%Y-%m-%d %H:%M}Z — {UNDIALABLE[0].upper()}{UNDIALABLE[1:]}"
        existing = (account.notes or "").rstrip()
        if UNDIALABLE not in existing:
            account.notes = f"{existing}\n{line}" if existing else line
        inventory.set_availability(
            session,
            account,
            Availability.QUARANTINED,
            reason="no API credentials in its sidecar; it cannot be dialled",
            actor=owner,
        )
    log.info("verify.undialable", phone=account.phone)
    return VerificationReport(
        account.phone,
        "undialable",
        account.liveness.value,
        account.availability.value,
        sentence,
    )


#: What a verify writes when it would have dialled from this machine's own IP (review T2).
NO_EXIT = "no_exit"

#: What a verify writes when the session signs in as a different number (review I7).
WRONG_NUMBER = "wrong_number"


def wrong_number_fact(phone: str, said: str) -> str:
    """The one line both the row's note and the report open with — and what a second
    verification looks for, so the same finding is written once."""
    return f"Telegram says this session signs in as +{said}, not +{phone}."


def _wrong_number_sentence(phone: str, said: str, *, set_aside: bool) -> str:
    where = (
        "It is set aside."
        if set_aside
        else "It is left where it is, because of the offer or the hold on it."
    )
    return (
        f"{wrong_number_fact(phone, said)} Offered as +{phone}, the buyer's login code goes "
        f"to that number's own devices and this session never sees it. {where} If the pair "
        "was saved under the wrong name, save it under the number above and import it again."
    )


def _no_exit(session: Session, account: Account) -> VerificationReport:
    """The answer for an account with no exit: not dialled, and nothing Telegram says changed.

    ``verify_result`` is written so the import's health scan can count the account and finish,
    and so the row says why it is not being proved. Its liveness, availability and unreachable
    streak are left as they were: nobody asked Telegram anything. Giving it an exit — *Fresh
    exit*, *Change proxy*, a proxy account — is the way out, and each of those verifies after.
    """
    account.verify_result = NO_EXIT
    account.updated_at = utcnow()
    log.info("verify.no_exit", phone=account.phone)
    return VerificationReport(
        account.phone,
        NO_EXIT,
        account.liveness.value,
        account.availability.value,
        NoExitError.for_phone(account.phone).message,
    )


def _waits_for_proxy_account(
    session: Session, account: Account, refusal: ProxyAccountMissing, owner: str
) -> VerificationReport:
    """The answer for an account whose exit needs a proxy account nobody connected: not dialled.

    Its password is a provider's placeholder — ``NODEMAVEN_PROXYPWD``, ``KOOKEEY_AUTHPWD-…`` — and
    nothing here can fill it in (``bugs.md``, 2026-11-18). It used to be dialled as it stood: the
    provider answered ``407`` to every one, and the account was filed with that raw text.

    Filed **unreachable**, the word the import's scan, the run's pre-flight and readiness already
    read — and **never dead**: nobody asked Telegram anything, so liveness and availability stay
    as they were. The words say what is missing, on the row's history.

    **No attempt is spent on it.** It is a fact about the setup, not a miss: it is not retried
    (this answers before the dial and its retry), and it is not part of the unreachable streak,
    which is what the ladder backs off by and what a proposal to mark an account dead rests on
    (§260). A streak already running is ended — misses that were the provider turning a
    placeholder away are not evidence about the account. So the ladder does not ask again on its
    own clock: connecting the account is what asks (``proxy_provider.reverify``).
    """
    account.verify_result = VerifyOutcome.UNREACHABLE.value
    account.updated_at = utcnow()
    account.unreachable_since = None
    account.unreachable_attempts = 0
    account.unreachable_last_at = None
    audit.record(
        session,
        action="account.proxy_account_missing",
        actor=owner,
        entity_type="account",
        entity_id=account.phone,
        after={"provider": refusal.provider, "detail": refusal.message},
    )
    log.info("verify.proxy_account_missing", phone=account.phone, provider=refusal.provider)
    return VerificationReport(
        account.phone,
        VerifyOutcome.UNREACHABLE.value,
        account.liveness.value,
        account.availability.value,
        refusal.message,
    )


#: What a verify answers while Telegram's own wait on the account is still running (T3).
FLOOD_WAIT = "flood_wait"


def flood_wait_sentence(account: Account) -> str:
    """Telegram's wait on this account in words, for every place that stops at it.

    One sentence, because the run's pre-flight, the Sell dialog, the row and the doors all say
    the same thing about the same date — and what each of them said before was about the exit.
    """
    return (
        f"Telegram asked this number to wait until {account.flood_until:%d %b %H:%M} UTC — "
        "nothing is wrong with it; it is tried again after that"
    )


def note_flood_wait(phone: str, seconds: int, *, actor: str = "worker", detail: str = "") -> None:
    """Write Telegram's wait onto a stock account, so the next dial does not meet it again.

    `sellers._note_flood_wait` for the stock (review **T3**), and for the same reason: the
    wait was known for the length of one call. A verify filed it as *unreachable*, a run as
    *"could not connect through its exit"* with the number back in Sellable, and the next
    dial — the next run's, the next sweep's, the ladder's an hour later — walked into the
    same wall, which is how a wait grows.

    A transaction of its own, because every caller has long since closed the one it built
    the credential in. Never shortens a wait already on the row: two dials can meet one wall
    a second apart, and the second one's remaining seconds are the smaller number.
    """
    if seconds <= 0:
        return
    until = utcnow() + timedelta(seconds=int(seconds))
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        if account is None:
            return
        if account.flood_until is None or account.flood_until < until:
            account.flood_until = until
        audit.record(
            session,
            action="account.flood_wait",
            actor=actor,
            entity_type="account",
            entity_id=phone,
            after={
                "seconds": int(seconds),
                "until": account.flood_until.isoformat(),
                **({"detail": detail[:200]} if detail else {}),
            },
        )
    log.warning("account.flood_wait", phone=phone, seconds=int(seconds))


def _ask_again_when_the_wait_is_over(phone: str, carry: dict | None = None) -> None:
    """Queue the whole question for an account whose verify met a wait Telegram named.

    A wait proves at most that the session is signed in: not which number it answers as (review
    I7), not who else is signed in (**D57**), not whether a cloud password stands (**D84**), not
    the flags that make a number unsellable. Those are read on a full verify, so one is queued
    here — and the queue does not hand it out while the wait is running
    (``worker.WAITS_OUT_A_FLOOD_WAIT``), so it is asked the moment Telegram allows and not
    before. Keyed by the wait's own end, so the same wait noted twice queues one ask.

    ``carry`` is what the dial that met the wait was asked to do afterwards — an import's
    chat scan, its one fresh-exit retry — so the wait postpones those steps and does not
    drop them (``worker._verify_account`` says which).
    """
    from ..worker import enqueue

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        if account is None:
            return
        until = int(account.flood_until.timestamp()) if account.flood_until else 0
        enqueue(
            session,
            "verify_account",
            {**(carry or {}), "phone": phone, "reason": "asked again after Telegram's wait"},
            account_id=account.id,
            idempotency_key=f"verify:after-wait:{phone}:{until}",
        )


async def open_account(
    credential: AccountCredential, *, actor: str = "worker", redial: bool = True
):
    """Open a stock account's own connection. **The one place that asks the gateway for it.**

    `sellers.open_seller` is why the operator's own accounts never lose a wait: every opener
    goes through it, so one place writes it down. A stock account's connection was opened in
    eight — a verify, a run, the login-code reader, the sign-out a sale is owed, the sign-out
    of other devices, a clear, the cloud-password reset, a chat scan — and none of them wrote
    anything (review **T3**). Here the wait is written before the error travels on, and each
    caller goes on treating it as it always has: the worker defers the task past it, a run
    walks on to its next number.

    Nothing is *refused* here. What should not dial inside a wait is stopped earlier and by
    name — the queue's claim, a verify's own answer, the run's pre-flight, the ladder — while
    a sale's sign-out and a login-code read are still let through: a buyer is waiting on
    both, and a date on the row is not a reason to make them wait longer.
    ``tests/test_a_flood_wait_is_written_on_the_account.py`` holds the services to this door.

    ``redial`` is passed on as it came (`TelegramGateway.account_session`). Every caller
    leaves it alone but one: a verification asks for a connection that is not dialled again
    by itself (review **T5**), and
    ``tests/test_a_verification_does_not_redial_by_itself.py`` holds it to being the only one.
    """
    try:
        return await get_gateway().account_session(credential, redial=redial)
    except FloodWait as exc:
        note_flood_wait(credential.phone, exc.retry_after_s, actor=actor, detail=exc.message)
        raise


def _in_a_flood_wait(account: Account) -> VerificationReport:
    """The answer for an account Telegram has asked to wait: not dialled, nothing changed.

    A dial inside the wait can only be answered with the wait again — or with a longer one.
    The queue does not hand a verify out for such an account (`worker.claim_one`), so this is
    for whoever calls directly: the re-proxy, the CLI, a task claimed a moment before the
    wait was written. Its liveness, availability, last result and streak are left as they
    were, because nobody asked Telegram anything.
    """
    left = account.flood_wait_left()
    log.info("verify.flood_wait", phone=account.phone, seconds=left)
    return VerificationReport(
        account.phone,
        FLOOD_WAIT,
        account.liveness.value,
        account.availability.value,
        flood_wait_sentence(account),
        left,
    )


async def verify_account(
    phone: str, *, owner: str = "worker", afterwards: dict | None = None
) -> VerificationReport:
    """Verify one account. Safe to call concurrently for different accounts.

    ``afterwards`` is what the caller will do once the account has answered — an import's chat
    scan, its one fresh-exit retry. It is used in one case only: the dial meets a wait Telegram
    named, and the question is queued again for when the wait is over, carrying those steps.
    """
    with session_scope() as session:
        account = session.scalar(
            select(Account).where(Account.phone == phone, Account.deleted_at.is_(None))
        )
        if account is None:
            raise NotFoundError(f"No account with the number {phone}.")
        if account.availability is Availability.SOLD:
            # An answer too, since §260: raising here was retried twice more into a dead task —
            # eleven of them on the operator's laptop at 07:31 on 2026-09-18, a *Verify* over a
            # selection that held sold rows. The door refuses that now (§258); this is for work
            # queued before it, or before the account sold.
            log.info("verify.sold", phone=phone)
            return VerificationReport(
                phone,
                "sold",
                account.liveness.value,
                account.availability.value,
                "A sold account is terminal and is never re-verified.",
            )
        if not account.dialable:
            # An answer, not a failure (§258). `build_credential` below raised this sentence,
            # and the worker retried it twice more into a dead task — 81 failed attempts for 27
            # rows on the operator's other machine, and nothing filed. No attempt can find
            # credentials the sidecar never carried.
            return _undialable(session, account, owner)
        from .proxies import current_exit, stored_exit

        if stored_exit(session, account) is None:
            # The same, for the exit (review T2): asked before the lease, so the answer holds
            # nothing. `build_credential` refuses it too, for every other dial.
            return _no_exit(session, account)
        try:
            current_exit(session, account)
        except ProxyAccountMissing as refusal:
            # And for an exit whose password is a placeholder no account here can fill in
            # (bugs.md, 2026-11-18): before the lease, and before the dial and its retry.
            return _waits_for_proxy_account(session, account, refusal, owner)
        if account.flood_wait_left() > 0:
            # And the same for Telegram's own wait (review T3): asked before the lease, and
            # answered without a dial that could only meet the wait again.
            return _in_a_flood_wait(account)
        if not _acquire_lease(session, account, owner, seconds=verify_lease_seconds()):
            raise ConflictError(f"{phone} is already leased by {account.lease_owner}.")
        credential = build_credential(session, account)
        #: The registrator's own word that this session was never signed in (§240). A wait is
        #: not strong enough to overrule it, so a wall row is not promoted on one (below).
        walled = bool(account.twofa_wall)
        #: A wait was already on the row when this dial began. It has run out — a dial inside
        #: one is answered above without dialling — so a wait met now is the second in a row.
        waited_before = account.flood_until is not None

    result: VerifyResult
    snapshot: AccountSnapshot | None = None
    # Every network step is bounded by `verify_timeout_s`. A hung exit becomes UNREACHABLE
    # (which never demotes and retries later) instead of blocking the worker on this one
    # account — the failure that stalled a whole import until the queue never moved.
    timeout = get_settings().verify_timeout_s

    # A hang is not a verdict, and on this stock it is often not even repeatable: Telegram
    # sometimes accepts the connection and never finishes the handshake, while the exit
    # answers in under half a second. Measured on the operator's own accounts — one pass over
    # 31 left six "unreachable"; three of those verified `dead` on the next pass, and a good
    # account marked unreachable in one run came back `alive` on both retries.
    #
    # So one pass under-reports the sellable inventory, and the operator has no way to tell a
    # transient hang from a real one by looking. Retry once, and only for UNREACHABLE — every
    # other outcome is Telegram's answer and re-asking would just cost a dial.
    other_sessions: int | None = None
    sessions_seen: list | None = None
    cloud_password: bool | None = None
    wait_written = False
    for attempt in range(1 + UNREACHABLE_RETRIES):
        client = None
        try:
            # Bounded connect, above — and **not redialled by the library** (review T5,
            # measured 2026-11-17). Left to itself Telethon redials a dropped connection, and
            # a redial that connects is neither counted nor paused for: an exit that accepted
            # the connection and closed it again was dialled about three times a second for
            # all forty-five seconds, on both attempts — 1,169 dials in the first real import
            # on the operator's PC, nearly all of them for four accounts. This loop is the
            # retry, and it is one. A drop comes back at once as *unreachable*, in words.
            client = await open_account(credential, actor=owner, redial=False)
            result = await asyncio.wait_for(client.whoami(), timeout=timeout)
            # Only for an account that actually answered — signed in. A session stopped at the
            # password step answers `NEEDS_2FA` and can be asked nothing else, so it is not.
            # Taking the picture is the cheap part of a connection that has already been paid
            # for, and it is the only moment the account is open: an operator otherwise has to
            # sign in by hand to see whose face is on the number they are about to sell.
            if result.outcome is VerifyOutcome.ALIVE:
                # A picture, never a verdict (todo.md §2c). A slow one used to throw away the
                # *alive* this dial had just proved, and the session was dialled a second time
                # to prove it again — one more connection on a key Telegram is watching.
                try:
                    snapshot = await asyncio.wait_for(client.snapshot(), timeout=timeout)
                except Exception as exc:
                    log.info("verify.snapshot_unreadable", phone=phone, detail=str(exc)[:120])
                # And the number that decides whether the sale can complete at all.
                #
                # A buyer refuses to credit an account it cannot take sole possession of —
                # TG GET says it outright, *"you have an active session you haven't logged
                # out from"* (**B7b**) — and that is not about our session: settlement
                # revokes ours seconds after the sale. It is about the registrator's login,
                # or an earlier buyer's attempt, still authorized on the number.
                #
                # `authorizations()` was written for exactly this and had no callers, so the
                # fact was unobtainable anywhere in the product. Read here because this is
                # the one moment the account is open and the connection is already paid for
                # — the same argument the snapshot above makes. It must never change the
                # verdict, so it gets its own guard: an account is not unreachable because
                # Telegram would not list its sessions.
                try:
                    entries = await asyncio.wait_for(client.sessions(), timeout=timeout)
                except Exception as exc:  # never a verdict, only a fact
                    log.info("verify.authorizations_unreadable", phone=phone, detail=str(exc)[:120])
                else:
                    sessions_seen = list(entries)
                    other_sessions = len([entry for entry in entries if not entry.current])
                # And whether a cloud password stands on it — Telegram's own answer, which
                # outranks the sidecar: four Waiting rows on the operator's machine said
                # *none* and had been refused by a buyer for the password they carried (D59).
                try:
                    cloud_password = await asyncio.wait_for(
                        client.has_cloud_password(), timeout=timeout
                    )
                except Exception as exc:  # a fact, never a verdict
                    log.info("verify.password_unreadable", phone=phone, detail=str(exc)[:120])
        except FloodWait as exc:
            # Telegram's own wait, met while connecting. Not the exit's fault, and not worth a
            # second dial now — that would only spend another connection inside the wait.
            # The figure goes on the report; the retry below is skipped for it. The door has
            # already written it on the account (`open_account`, review T3).
            wait_written = True
            result = VerifyResult(
                VerifyOutcome.UNREACHABLE, detail=exc.message, retry_after_s=exc.retry_after_s
            )
        except SessionEnded as exc:
            # Telegram revoked the key while we connected (AUTH_KEY_DUPLICATED). Its answer,
            # final: dialling again cannot change it.
            result = VerifyResult(VerifyOutcome.DEAD, detail=exc.message)
        except TimeoutError:
            # Same correction as the connect path: this timeout covers `whoami`, which happens
            # *after* the exit has already carried a connection. Blaming the exit here was
            # never justified by anything.
            result = VerifyResult(
                VerifyOutcome.UNREACHABLE,
                detail=f"Telegram did not answer within {timeout}s after the exit connected",
            )
        except Exception as exc:
            result = VerifyResult(VerifyOutcome.UNREACHABLE, detail=str(exc))
        finally:
            if client is not None:
                await client.close()

        # A hang is retried once; a wait Telegram named is not (todo.md §2b).
        if result.outcome is not VerifyOutcome.UNREACHABLE or result.retry_after_s:
            break
        if attempt < UNREACHABLE_RETRIES:
            log.info("verify.retrying", phone=phone, after=result.detail[:120])

    if result.retry_after_s and not wait_written:
        # The other road a wait arrives by: the connect went through and *who am I?* was
        # answered with it. The same date on the same row (review T3).
        note_flood_wait(phone, result.retry_after_s, actor=owner, detail=result.detail)

    # **A wait on *who am I?* is proof the session is signed in** (operator, 2026-11-18: *"flood
    # issued session but accessed that type accounts also accessible"*). The question is
    # ``users.getUsers(self)``, which only an authorised session may ask: a revoked or unknown
    # key is answered AUTH_KEY_UNREGISTERED / SESSION_REVOKED — a verdict, filed dead above —
    # and a session stopped at the password step SESSION_PASSWORD_NEEDED. Telegram's wait is
    # what it tells a signed-in account that asked too often. So the account is **alive**, and
    # the row says so below; it used to stay at *unknown*, was charged a miss toward the
    # ladder's proposal to mark it dead, and with the ladder off was never asked again.
    #
    # Alive, and not yet stock: a wait proves the sign-in and nothing else — not which number
    # the session answers as, who else is signed in, or whether a cloud password stands — so
    # where the number *is* does not move until the full question is answered. Only this road:
    # a wait met **at the connect** came on Telegram's ``help.getConfig``, which an unsigned
    # key may ask too, and proves nothing about sign-in. Nor a wall row (§240): the
    # registrator's word that it never signed in is not overruled by a wait.
    signed_in_behind_a_wait = bool(result.retry_after_s) and not wait_written and not walled
    if result.retry_after_s and not waited_before:
        # Asked again the moment Telegram allows, rather than at the ladder's next hour. Once:
        # a second wait in a row is left to the ladder's own, slower clock (§260).
        _ask_again_when_the_wait_is_over(phone, afterwards)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account is not None
        _release_lease(account)
        if not result.retry_after_s:
            # A wait is the last thing Telegram said only until it says something else. An
            # answer ends it, and so does a miss that was not a wait: the cause is no longer
            # Telegram's, and the exit doors read this column to know that (review T3).
            account.flood_until = None

        if result.outcome is VerifyOutcome.UNREACHABLE:
            # Never demote. A network failure is not a fact about the account.
            account.verify_result = VerifyOutcome.UNREACHABLE.value
            account.updated_at = utcnow()
            # …but it is a fact about the *streak*, which the ladder retries by and the
            # proposal to mark the account dead rests on (§260). The first miss starts it.
            #
            # A wait Telegram named is in the streak — that is what has the ladder ask again
            # once it is over — but it is **not an attempt**: the attempts are the evidence the
            # proposal to mark an account dead rests on, and a wait is Telegram's own clock, not
            # a dial that went unanswered (2026-11-18, the same reading as a provider's miss).
            account.unreachable_since = account.unreachable_since or account.updated_at
            if not result.retry_after_s:
                account.unreachable_attempts = (account.unreachable_attempts or 0) + 1
            account.unreachable_last_at = account.updated_at
            detail = result.detail
            if signed_in_behind_a_wait:
                # Unknown becomes alive; a fate somebody or Telegram already wrote is not
                # undone on a wait — the full verify queued above is what answers that (D69).
                if account.liveness is Liveness.UNKNOWN:
                    account.liveness = Liveness.ALIVE
                detail = (
                    f"Telegram asked this number to wait {result.retry_after_s}s — only a "
                    "signed-in session is answered that way, so it is alive; it is verified in "
                    "full when the wait is over"
                )
                log.info("verify.alive_behind_a_wait", phone=phone, seconds=result.retry_after_s)
            audit.record(
                session,
                action="account.verify_unreachable",
                actor=owner,
                entity_type="account",
                entity_id=phone,
                after={
                    "detail": detail,
                    **({"signed_in": True} if signed_in_behind_a_wait else {}),
                },
            )
            log.warning("verify.unreachable", phone=phone, detail=result.detail)
            return VerificationReport(
                phone,
                result.outcome.value,
                account.liveness.value,
                account.availability.value,
                detail,
                result.retry_after_s,
            )

        # Anything but UNREACHABLE means the exit carried MTProto to Telegram and back —
        # `dead` is Telegram's answer, which it could only give if the dial arrived. That is
        # better evidence than a probe, and it used to be thrown away.
        from .proxies import record_dial_success

        record_dial_success(session, account.proxy_id)
        # Telegram answered, whatever it said: the streak is over (§260).
        account.unreachable_since = None
        account.unreachable_attempts = 0
        account.unreachable_last_at = None

        liveness, availability = OUTCOME_MAP[result.outcome]
        previous = account.availability

        # Telegram said a cloud password stands on this account, whatever the sidecar said.
        # Until this line the flag was only ever written by the importer, so the R2 readiness
        # check stayed green on every account a buyer had already refused for its password.
        if result.outcome is VerifyOutcome.NEEDS_2FA and not account.twofa_present:
            account.twofa_present = True
        # And Telegram's answer to the direct question, read on the dial above, outranks the
        # sidecar's word in both directions. Only when it was actually read: `None` is "would
        # not say", and the sidecar's word then stands (§233 believes `twofa_protected`).
        if cloud_password is not None and cloud_password != bool(account.twofa_present):
            account.twofa_present = cloud_password
            log.info("verify.cloud_password", phone=phone, present=cloud_password)

        # Telegram has just proved this session is authorised — and a wall session is not one.
        # The file's word that it was "saved at the cloud-password wall, never signed in" (§240)
        # is disproven by a live `whoami`/`get_me`, so the flag is cleared here and the ordinary
        # cloud-password-gap routing below applies. Without this, a number the registrator
        # mislabelled `session_dead`/`wall_only` that in fact signs in with a password nobody
        # here holds would land `sellable` — never `locked_2fa` — because `cloud_password_gap`
        # excludes `twofa_wall`: it would never reach 2FA Waiting, never start a reset, and a
        # buyer would refuse it mid-sale for the password. Telegram is the authority here,
        # exactly as it is for `twofa_present` immediately above.
        if account.twofa_wall and result.outcome is VerifyOutcome.ALIVE:
            account.twofa_wall = False
            log.info("verify.wall_cleared_alive", phone=phone)

        # …and a session Telegram says stopped **at** the password step is the wall itself,
        # unless the password is here (todo.md §2a). It used to verify `dead` — Telethon's 401
        # collapse — so it never reached this point. Now it reaches 2FA Waiting (`NEEDS_2FA` maps
        # to `locked_2fa`), and with nobody holding the password it is marked a wall: Telegram's
        # seven-day reset needs a signed-in session, so `queue_reset` must not ask for one it
        # cannot grant. With the password held it is no wall, and no reset is owed either.
        if (
            result.outcome is VerifyOutcome.NEEDS_2FA
            and account.twofa_password_enc is None
            and not account.twofa_wall
        ):
            account.twofa_wall = True
            log.info("verify.stopped_at_password_step", phone=phone)

        # A held account that proves alive stays held: holding is a decision, not a state
        # the network gets to overrule.
        if availability is Availability.SELLABLE and account.availability is Availability.HELD:
            availability = Availability.HELD

        # And a reserved one stays reserved. *Verify now* on a row a hand sale had taken
        # (`offered`, with the reservation still open) wrote `sellable` over it, so the run
        # pre-flight could pick a number that was in a buyer's hands.
        if (
            availability in (Availability.SELLABLE, Availability.LOCKED_2FA)
            and account.availability is Availability.OFFERED
        ):
            availability = Availability.OFFERED

        # …whatever Telegram said (review **I2**). The two lines above keep a reserved number
        # from being written *sellable*; nothing kept it from being written *quarantined*. A
        # refusal is skipped for an account with an offer on it (`NEVER_REJECT`, below) — the
        # note, the fate, the trail — but the verdict's own availability was still written by
        # the line after that. In a hand sale it is the ordinary case: the buyer signs in with
        # the code, which ends our session, and *Verify now* on the row hears *dead*. The
        # number was set aside mid-sale, and recording the sale the buyer had paid for was
        # refused. The liveness and the result are still written: they are what Telegram
        # said. Where the number *is* belongs to the offer until the offer ends.
        if account.availability in inventory.NEVER_REJECT:
            availability = account.availability

        # A password nobody here holds parks the number instead of admitting it (**D84**).
        #
        # `SessionPasswordNeeded` — the `NEEDS_2FA` row of `OUTCOME_MAP` — is a *sign-in*
        # error, and a `.session` that arrives already signed in cannot raise it from
        # `get_me()`: across 2,789 verifications on the operator's laptop it happened **0**
        # times, while `has_cloud_password` above answered *yes* for 29 accounts. Until §236
        # that answer only set the flag, and every one of the 29 went to `sellable` — where
        # the hourly reset sweep (which selects `locked_2fa`) never saw them, the 2FA Waiting
        # tab never showed them, and five of them were discovered the expensive way: a buyer
        # refusing the offer for the password, then a reset clicked by hand. The row now goes
        # where the flag says it belongs, and `found_at_verification` below starts the reset.
        if availability is Availability.SELLABLE and account.cloud_password_gap:
            availability = Availability.LOCKED_2FA

        # A set-aside account that proves it signs in (**D69**). Which way it goes depends on
        # *why* it was set aside, and the difference is not cosmetic: since a refusal keeps the
        # row, an account could otherwise read `sellable` while still carrying the `dead` fate
        # that put it in the Dead tab — sellable and dead at once, in two places, both true.
        #
        #   dead · banned    Telegram's own verdict, answered by Telegram's own acceptance.
        #                    The fate goes and the number comes back.
        #   anything else    the fate stands and the account stays set aside. A *frozen* number
        #                    is one a buyer refused (**D62**); a live session is not the buyer
        #                    changing its mind.
        if account.availability is Availability.QUARANTINED and availability in (
            Availability.SELLABLE,
            Availability.LOCKED_2FA,
        ):
            if account.disposition in inventory.SESSION_FATES:
                account.disposition = None
            else:
                availability = Availability.QUARANTINED

        # The number Telegram says this session signs in as (review **I7**).
        #
        # An account's number is the name of its file (**B1**) and nothing had ever asked
        # Telegram whether that is the number the session belongs to — while *who am I?*
        # says it on every dial, and the answer was dropped. A pair saved under the wrong
        # name is a live session: it verified *alive*, went *sellable*, and would be offered
        # as the number in its name. The buyer then asks Telegram for that number's login
        # code, which goes to that number's own devices; the session here never sees it.
        #
        # Telegram's word settles it, compared leniently (`same_number`): calling one number
        # two is what costs stock. Only a row on its way into the pool is moved — a hold is a
        # decision and an offer is the ledger's (review I2) — and with no fate: the session
        # signs in, it is only not this number's. What Telegram said is written either way.
        wrong_number = ""
        if result.outcome is VerifyOutcome.ALIVE and result.identity is not None:
            said = normalise_phone(result.identity.phone)
            if said and not same_number(said, account.phone):
                wrong_number = said
        if wrong_number and availability in (Availability.SELLABLE, Availability.LOCKED_2FA):
            availability = Availability.QUARANTINED

        if result.identity is not None:
            account.telegram_user_id = result.identity.user_id or account.telegram_user_id
            if result.identity.username:
                account.username = result.identity.username
            if result.identity.first_name:
                account.first_name = result.identity.first_name
            if result.identity.last_name:
                account.last_name = result.identity.last_name

        if snapshot is not None:
            _store_snapshot(account, snapshot)

        # Only when it was actually read. A failed read leaves the previous count and its
        # timestamp alone, so an unreadable answer never masquerades as "clean now".
        if other_sessions is not None:
            # The devices themselves and our own session's start date go with the count, so
            # the drawer can say who is there and from when they can be signed out (D57).
            possession.record_sessions(session, account, sessions_seen or [])
            if other_sessions:
                log.info("verify.other_sessions", phone=phone, count=other_sessions)
        # News, as opposed to a number already parked and merely asked again: a re-verify
        # of a `locked_2fa` row must not write a second note or queue a second reset (the
        # queue is one-open-task-per-account anyway), and a *Waiting* row keeps its date —
        # the fate rule above already put it back to `quarantined`.
        parked = availability is Availability.LOCKED_2FA and previous is not Availability.LOCKED_2FA

        # D41 — an account Telegram refuses is not inventory. The verdict is recorded first,
        # so the account's own history says why it went, and then the row goes and the pair
        # is kept in quarantine with Telegram's answer on it. Never reached for UNREACHABLE
        # (that returned above), and refused for an account with an offer or a sale on it,
        # which stays exactly where the books expect to find it.
        rejection = REJECTION_REASON.get(result.outcome)
        if rejection is not None and account.availability not in inventory.NEVER_REJECT:
            inventory.record_verification(
                session,
                account,
                liveness=liveness,
                availability=availability,
                result=result.outcome.value,
                actor=owner,
            )
            # The verdict and its *reason* are recorded under the same action as any other
            # verification: an operator reading the trail for this number needs "dead — auth key
            # is not registered" whether or not the account can still be sold. The refusal below
            # adds a second row saying which fate it was filed under.
            _record_verdict(session, phone, result, liveness, availability, owner)
            refused = inventory.refuse_account(
                session,
                account,
                reason=rejection,
                result=result.outcome.value,
                detail=result.detail,
                actor=owner,
            )
            log.info(
                "verify.refused",
                phone=phone,
                outcome=result.outcome.value,
                reason=rejection.value,
                disposition=str(refused.get("disposition") or ""),
                detail=result.detail,
            )
            return VerificationReport(
                phone,
                result.outcome.value,
                liveness.value,
                availability.value,
                result.detail,
                rejected=True,
                disposition=str(refused.get("disposition") or ""),
            )

        inventory.record_verification(
            session,
            account,
            liveness=liveness,
            availability=availability,
            result=WRONG_NUMBER if wrong_number else result.outcome.value,
            actor=owner,
        )
        _record_verdict(session, phone, result, liveness, availability, owner)
        if wrong_number:
            return _answers_as_another_number(session, account, wrong_number, owner)
        if parked:
            from . import cloud_password as cloud_password_service

            if result.outcome is VerifyOutcome.NEEDS_2FA:
                # Stopped at the step itself: no reset to start (above), so a note of its own.
                cloud_password_service.stopped_at_password_step(session, account, actor=owner)
            else:
                cloud_password_service.found_at_verification(session, account, actor=owner)
        log.info("verify.done", phone=phone, outcome=result.outcome.value, detail=result.detail)
        return VerificationReport(
            phone, result.outcome.value, liveness.value, availability.value, result.detail
        )


def _answers_as_another_number(
    session: Session, account: Account, said: str, owner: str
) -> VerificationReport:
    """The answer for a session that signs in as ``said``, not as the account's own number.

    The state is already written (`record_verification`); this is the sentence on the row and
    the line in the trail — once. Asked again, Telegram says the same and nothing is added.
    """
    phone = account.phone
    fact = wrong_number_fact(phone, said)
    sentence = _wrong_number_sentence(
        phone, said, set_aside=account.availability is Availability.QUARANTINED
    )
    existing = (account.notes or "").rstrip()
    if fact not in existing:
        line = f"{utcnow():%Y-%m-%d %H:%M}Z — {sentence}"
        account.notes = f"{existing}\n{line}" if existing else line
        audit.record(
            session,
            action="account.wrong_number",
            actor=owner,
            entity_type="account",
            entity_id=phone,
            after={"telegram_says": said, "availability": account.availability.value},
            note="the session signs in as another number; it is not sold under this one",
        )
    log.warning("verify.wrong_number", phone=phone, telegram_says=said)
    return VerificationReport(
        phone, WRONG_NUMBER, account.liveness.value, account.availability.value, sentence
    )


def _record_verdict(
    session: Session,
    phone: str,
    result: VerifyResult,
    liveness: Liveness,
    availability: Availability,
    owner: str,
) -> None:
    """One audit row per verdict, whatever happens to the account afterwards."""
    audit.record(
        session,
        action=f"account.verified.{result.outcome.value}",
        actor=owner,
        entity_type="account",
        entity_id=phone,
        after={
            "liveness": liveness.value,
            "availability": availability.value,
            # The *reason*, not just the verdict: "auth key is not registered", "account is
            # banned", "no identity returned". Without it the trail says `dead` and leaves the
            # operator to guess whether the number is gone or only its session.
            "detail": result.detail,
        },
    )


@dataclass(frozen=True, slots=True)
class LoginCodeReport:
    phone: str
    code: str | None
    source: str
    """``recent`` — already in the service chat · ``waited`` — arrived while listening ·
    ``none`` — nothing came."""
    waited_s: int
    detail: str = ""


def _human_age(seconds: int) -> str:
    if seconds < 90:
        return f"{seconds}s"
    if seconds < 5400:
        return f"{round(seconds / 60)} minutes"
    return f"{round(seconds / 3600)} hours"


def _explain_missing_code(state) -> str:
    """Why no code came, in the operator's terms, from what the service chat actually held.

    The three answers are genuinely different problems:

    * **A code is there but older than the window.** It was delivered. Only the operator knows
      when the buyer pressed *Send Code*, so the age is reported rather than the code silently
      handed over or silently dropped.
    * **Recent traffic, no code.** Telegram is reaching this account and is not putting login
      codes in it — which is what SMS delivery looks like from in here. Nothing we wait for will
      change that; the buyer has to be told to use the app code, or the number cannot be sold
      this way.
    * **Nothing at all.** Telegram has never written to this account's service chat.
    * **The read failed.** Nothing is known, and saying *nothing was delivered* would be
      inventing an answer out of a dropped exit (§241).
    """
    window = get_settings().login_code_recent_seconds
    if getattr(state, "unreadable", False):
        detail = f" ({state.error})" if getattr(state, "error", "") else ""
        return (
            "Telegram's service chat for this account could not be read" + detail + ", so "
            "nothing is known about what arrived. Check the account's exit and try again."
        )
    if state.code_age_s is not None:
        return (
            f"A login code did arrive — {_human_age(state.code_age_s)} ago, older than the "
            f"{_human_age(window)} this reader treats as fresh. If the buyer asked recently, it "
            "is probably still the right one; ask it to request another if not."
        )
    if state.newest_age_s is None:
        return (
            "Telegram's service chat for this account is empty — no login code has ever been "
            "delivered here."
        )
    return (
        f"Telegram is talking to this account (last message {_human_age(state.newest_age_s)} "
        "ago) but is not sending login codes to it. That is what SMS delivery looks like from "
        "here, and no amount of waiting will change it."
    )


async def read_login_code(
    phone: str,
    *,
    timeout_s: int | None = None,
    owner: str = "worker",
    since: float | None = None,
) -> LoginCodeReport:
    """Read the login code Telegram sends *to this account* when a buyer signs in.

    This is the manual-sale counterpart of the dialogue's ``read_otp`` step: the operator
    has pasted the number into a buyer bot by hand, the buyer is signing in, and the code
    lands in the account's own service chat. It is read once, shown once, and never
    written to the audit trail — the trail records that a code was read, not what it was.

    ``since`` (a ``time.time()``) narrows it to codes that arrived after it — TG Lab's *Open*
    starts listening before the number is typed, so anything older is another sign-in's. The
    hand sale leaves it unset: there the buyer may well have asked before the operator did.

    Read-only. Nothing here can sign anything out.
    """
    import time

    wait = timeout_s or get_settings().login_code_wait_seconds
    recent_s = get_settings().login_code_recent_seconds

    with session_scope() as session:
        account = session.scalar(
            select(Account).where(Account.phone == phone, Account.deleted_at.is_(None))
        )
        if account is None:
            raise NotFoundError(f"No account with the number {phone}.")
        if account.availability is Availability.SOLD:
            raise ConflictError("That account is sold; its session is gone.")
        if not _acquire_lease(session, account, owner, seconds=wait + 90):
            raise ConflictError(f"{phone} is already in use by {account.lease_owner}.")
        credential = build_credential(session, account)

    started = time.monotonic()
    code: str | None = None
    source = "none"
    detail = ""
    client = None
    try:
        client = await open_account(credential, actor=owner)
        if since is not None:
            # Codes that landed while the reader was queued or connecting are this sign-in's;
            # anything older is not. A second of slack for the message date's resolution.
            recent_s = max(1, int(time.time() - since) + 1)
        code = await client.recent_login_code(recent_s)
        if code:
            source = "recent"
        else:
            code = await client.wait_for_login_code(wait)
            source = "waited" if code else "none"
        if not code:
            # A miss used to be silent, and silence is the wrong answer to "why did no code
            # come?". The operator cannot tell *Telegram sent it somewhere we cannot read*
            # from *it is sitting right there and we called it stale* — and those need
            # opposite responses. So say what the account's own Telegram actually holds.
            detail = _explain_missing_code(await client.service_chat_state())
    except Exception as exc:
        detail = str(exc)[:300]
    finally:
        if client is not None:
            await client.close()
    waited = int(time.monotonic() - started)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account is not None
        _release_lease(account)
        audit.record(
            session,
            action="account.login_code_read" if code else "account.login_code_missing",
            actor=owner,
            entity_type="account",
            entity_id=phone,
            after={"source": source, "waited_s": waited, "detail": detail},
        )
    log.info("login_code.read", phone=phone, source=source, waited_s=waited)
    return LoginCodeReport(phone, code, source, waited, detail)


def stale_candidates(session: Session, *, limit: int = 500) -> list[str]:
    """Accounts due a re-check: never verified, or verified longer ago than the window.

    Not an account with no exit (review T2): its verify answers *no exit* without dialling and
    leaves ``last_verified_at`` as it was, so it would be due again at every sweep, for ever.
    """
    cutoff = utcnow() - timedelta(days=int(app_settings.value("verification_stale_days")))
    rows = session.scalars(
        select(Account.phone)
        .where(
            Account.deleted_at.is_(None),
            Account.proxy_id.is_not(None),
            Account.availability.in_(
                [Availability.UNVERIFIED, Availability.SELLABLE, Availability.HELD]
            ),
            or_(Account.last_verified_at.is_(None), Account.last_verified_at < cutoff),
        )
        .order_by(Account.last_verified_at.is_(None).desc(), Account.last_verified_at)
        .limit(limit)
    ).all()
    return list(rows)
