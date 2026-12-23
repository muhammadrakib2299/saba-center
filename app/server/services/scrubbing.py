"""Clearing an account back to what a fresh signup looks like — *Clear all data*.

The registrator's own console has had this button for months and this app did not, so the one
thing an operator could not do from here was the thing they did before every hand sale: strip a
number of the profile, the chats and the contacts a buyer can see, and hand over something that
looks new. It was done in the other tool, on the same files, behind this app's back — which is
the worst version of it: the vault's own record then describes a profile that no longer exists.

Three things separate this from everything else in the module list:

* **It is destructive on Telegram and not here.** Photos, the last name, the bio, the username,
  contacts, drafts, chat history and the block list are gone *at Telegram*, irreversibly, for
  the account's own real owner as much as for us. The credential is untouched: nothing in the
  path may call ``log_out``, and the report's last line is Telegram's own answer to *are you
  still authorised*.
* **It keeps two things on purpose.** The first name, because Telegram refuses an empty one and
  renaming the operator's stock is not what the button says. The cloud password, because
  removing one needs the password (**R2**) — the account drawer's *Reset the cloud password* is
  the way out of that, on Telegram's seven-day clock (**D59**).
* **It is not a step in a sale.** No sale, no offer, no verdict, no money. It is inventory
  maintenance the operator asks for, before a hand-over or after a rejection, and the account
  comes back exactly as sellable as it was.

The row follows the account, which is the part the other tool could never do: the profile
columns the drawer reads are cleared in the same transaction that records the pass, so the
screen stops describing a profile Telegram no longer has.
"""

from __future__ import annotations

from sqlalchemy import select

from ..domain.errors import ConflictError
from ..domain.states import AccountEventKind, Availability, TaskState
from ..infra.db import in_parts, session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Task
from ..infra.telegram import ScrubReport, account_frozen
from ..infra.telegram.gateway import iso_utc
from ..infra.vault import Vault
from . import audit, inventory, outcomes, possession

log = get_logger("scrubbing")

#: What a scrub is refused for. A sold account is not ours to touch, and an `offered` one is
#: mid-conversation with a buyer — clearing its chats while a run is reading its login code
#: would be a second client on one session at best and a lost sale at worst (**B23**).
REFUSED = {
    Availability.SOLD: "That account is sold — it is not ours to clear.",
    Availability.OFFERED: (
        "That account is being offered to a buyer right now. Finish or cancel the sale first."
    ),
}


def open_clears_for(session, accounts) -> dict[str, str]:
    """``{phone: "queued" | "running"}`` for every clear still open across these accounts.

    One query for the page, the shape of `manual_sales.open_reservations_for`. The row needs
    it because a clear is minutes of work per number, two at a time, and until §237 the only
    sign that fifty ticked accounts were being cleared was a toast that had already gone: the
    table showed nothing, the username is not a column, and *did it actually clear?* had to
    be answered by opening fifty drawers. ``queued`` is a task the worker has not reached;
    ``running`` is one it is on.
    """
    phones = {account.phone: account.id for account in accounts}
    if not phones:
        return {}
    by_id = {account_id: phone for phone, account_id in phones.items()}
    # In parts: every account of a large inventory is more names than the database takes in
    # one statement (`db.IN_LIST`, D264).
    rows = [
        row
        for part in in_parts(by_id)
        for row in session.execute(
            select(Task.account_id, Task.state).where(
                Task.kind == "scrub_account",
                Task.account_id.in_(part),
                Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
            )
        )
    ]
    return {
        by_id[account_id]: ("running" if state is TaskState.LEASED else "queued")
        for account_id, state in rows
        if account_id in by_id
    }


#: How many clears one pass of ``clear_sweep`` queues. A clear is minutes of Telegram work per
#: number, two at a time in the interactive lane; a backlog — the switch turned on over a full
#: inventory — drains over hours rather than filling the lane in one tick.
SWEEP_LIMIT = 20


def automatic() -> bool:
    """Site Settings → Selling → *Clear an account as it joins Active Stock* (§261). Off."""
    from . import app_settings

    return bool(app_settings.value("clear_new_stock_automatically"))


def clear_blocker(account: Account, state: str | None) -> str | None:
    """Why this account may not go out yet while clearing is a requirement — or ``None``.

    ``state`` is the account's open clear, as :func:`open_clears_for` reports it. One set of
    words for the run's pre-flight and the *Ready* column, so the two cannot disagree about why
    a number is waiting. Only asked while the switch is on: off, nothing waits for a clear.
    """
    if state == "running":
        return "being cleared now — it goes out once the clear has run"
    if state == "queued":
        return "a clear is queued — it goes out once that has run"
    if account.scrubbed_at is None:
        return "not cleared yet — automatic clearing is on, and it is on its way"
    return None


def awaiting_clear(session, account: Account) -> str | None:
    """The run's question: with the switch on, is this account still waiting for its clear?"""
    if not automatic():
        return None
    return clear_blocker(account, open_clears_for(session, [account]).get(account.phone))


def sweep(session, *, limit: int = SWEEP_LIMIT) -> dict:
    """The ten-minute ``clear_sweep``: clear new stock, when the operator has said so once (§261).

    Every account in Active Stock — sellable, alive, dialable, no fate — that this app has never
    cleared (``scrubbed_at IS NULL``) gets one pass through :func:`queue`, the button's own door:
    it dedupes against an unfinished clear and refuses what a clear must never touch. A number
    that comes back from *2FA Waiting* was cleared on Telegram's *ok* already (§229), and one
    cleared by hand has its date, so neither is cleared twice.

    Off by default and never a default: a clear deletes photos, contacts and chats at Telegram
    (the header of this module), and that is a decision a person makes once, not a side effect.
    """
    from ..domain.states import Liveness

    if not automatic():
        return {"queued": [], "skipped": "switched off"}
    candidates = list(
        session.scalars(
            select(Account)
            .where(
                Account.deleted_at.is_(None),
                Account.availability == Availability.SELLABLE,
                Account.liveness == Liveness.ALIVE,
                Account.scrubbed_at.is_(None),
                Account.api_id.is_not(None),
                Account.api_id != 0,
                Account.api_hash_enc.is_not(None),
                # Active Stock carries no fate; a set-aside row is not new stock.
                Account.disposition.is_(None),
            )
            .order_by(Account.id)
        )
    )
    busy = open_clears_for(session, candidates)
    queued: list[str] = []
    for account in candidates:
        if len(queued) >= limit:
            break
        if account.phone in busy:
            continue
        try:
            queue(session, account.phone, actor="system")
        except ConflictError as exc:
            log.info("scrub.sweep_refused", phone=account.phone, reason=exc.message)
            continue
        queued.append(account.phone)
    if queued:
        log.info("scrub.sweep", queued=len(queued))
    return {"queued": queued, "skipped": ""}


def guard(session, account: Account) -> None:
    """Refuse the accounts a clear must never touch. Raises :class:`ConflictError`.

    Two more since §258, both said before anything is queued: an account filed **frozen**,
    whose every writing step Telegram refuses (five clears on the operator's laptop met exactly
    that, three of them after §224 had taught the reset and the sign-out to file it), and a row
    with no credentials, which nothing can dial.

    And one since 2026-11-11 (review **S3**): a number **a buyer has**. A clear empties the
    account and then ends its other devices, and after a hand-over the buyer's own sign-in is
    one of them. *Held* used to pass, and it is where a handed-over number waits.
    """
    refusal = REFUSED.get(account.availability)
    if refusal is not None:
        raise ConflictError(refusal, code="account.not_scrubbable")
    who = possession.with_a_buyer(session, account)
    if who is not None:
        raise ConflictError(
            f"{who}. It is not cleared while the buyer may be signed in — close the sale or "
            "release the number first.",
            code="account.not_scrubbable",
        )
    inventory.refuse_frozen(account, "clearing its data")
    inventory.refuse_undialable(account)


def queue(session, phone: str, *, actor: str):
    """Queue one clearing pass for one account.

    A task, not a request: it dials Telegram, and nothing that dials Telegram runs inside an
    HTTP request (**WORKFLOWS §2**).

    **A double click is one pass; a deliberate second pass is a second one.** Only work that has
    not run yet blocks new work — an unfinished `scrub_account` for this number is handed back
    rather than queued twice, and a finished one is no longer in the way. An idempotency key
    would have been the shorter spelling and the wrong behaviour: `enqueue` matches a key for
    ever, so a clear that got through six of its eight steps could not be retried until the key
    changed, and the screen would have reported the old task as though something were happening
    (the same trap `start_run` documents for runs).
    """
    from ..worker import enqueue

    account = inventory.get_account(session, phone)
    guard(session, account)
    waiting = session.scalar(
        select(Task).where(
            Task.kind == "scrub_account",
            Task.account_id == account.id,
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    )
    if waiting is not None:
        return waiting
    audit.record(
        session,
        action="account.scrub_requested",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        before={
            "username": account.username,
            "last_name": account.last_name,
            "has_photo": account.has_photo,
            "dialogs": dict(account.dialogs or {}),
            "other_sessions": account.other_sessions,
        },
    )
    return enqueue(
        session,
        "scrub_account",
        {"phone": account.phone, "actor": actor},
        account_id=account.id,
    )


async def scrub_account(phone: str, *, owner: str = "worker", actor: str = "operator") -> dict:
    """Dial the account through its own exit and clear it. The worker's ``scrub_account``.

    The same shape as every other account-scoped Telegram task in this application: take the
    lease (**B23**), build the credential, do the one job, write what happened, release. The
    report is stored on the row and in the audit trail whether or not every step ran — a clear
    that got through six of eight steps is a fact worth keeping, not a failure to hide.
    """
    from . import verification

    with session_scope() as session:
        account = inventory.get_account(session, phone)
        try:
            guard(session, account)
        except ConflictError as exc:
            # Queued while the account could be cleared, reached after it could not: a run took
            # the number, it sold, a buyer has it, or it was filed frozen. The guard is right,
            # and it is an answer rather than a failure — raising made the worker try twice
            # more and file a dead task for a clear nobody is owed any more (§258).
            log.info("scrub.not_owed", phone=phone, reason=exc.message)
            return {"phone": phone, "ok": False, "skipped": True, "reason": exc.message}
        if not verification._acquire_lease(session, account, owner):
            raise ConflictError(f"{phone} is already in use by {account.lease_owner}.")
        credential = verification.build_credential(session, account)

    client = None
    try:
        client = await verification.open_account(credential, actor=owner)
        report = await client.scrub()
    except Exception as exc:
        if not possession.session_revoked(exc):
            raise
        return _revoked(phone, str(exc))
    finally:
        if client is not None:
            await client.close()
        # **Always**, and not on each path separately. An unexpected exception re-raised above
        # used to leave the lease standing until it expired, and the worker's own retry would
        # then meet *"already in use by worker-1"* — a failure wearing the mask of a collision
        # (**B23** is a guard, not a trap). `possession` and the login-code reader both release
        # in a `finally` for the same reason.
        with session_scope() as session:
            held = session.scalar(select(Account).where(Account.phone == phone))
            if held is not None:
                verification._release_lease(held)

    # Telegram's own verdicts, read off the steps it refused (§258). The adapter reports each
    # step for itself — one refused call must not abandon the other eleven — which is right for
    # a step this Telethon build cannot make, and wrong for an answer about the *account*:
    #
    #   * *the key is not registered* on every step is a session somebody else already ended.
    #     Nothing was cleared and nothing here signed it out; the pass used to end on its own
    #     last check and write THE ACCOUNT IS NO LONGER SIGNED IN on the row, the alarm for a
    #     clear that had. Verification's verdict, as it is for the whole call (**D41**).
    #   * *a method that is not available for frozen accounts* is Telegram's freeze. The reset
    #     and the sign-out have filed it since §224; the clear recorded *incomplete* and left
    #     the row in Active Stock to be cleared again.
    revoked = next(
        (s.detail for s in report.steps if not s.ok and possession.session_revoked(s.detail)),
        None,
    )
    if revoked is not None and not report.still_signed_in:
        return _revoked(phone, revoked)
    frozen = next((s.detail for s in report.steps if not s.ok and account_frozen(s.detail)), None)

    with session_scope() as session:
        account = inventory.get_account(session, phone)
        _record(session, account, report, actor=actor)
        if frozen is not None:
            outcomes.file_telegram_freeze(session, account, frozen, actor=actor)
        else:
            # Not after a freeze: the re-read is a verify and a chat scan through the same
            # account, and Telegram has just said what it will and will not do for this one.
            _reread(session, account)
        result = {"phone": phone, "ok": report.ok, **report.as_dict()}
        if frozen is not None:
            result["filed"] = "frozen"

    log.info(
        "scrub.done",
        phone=phone,
        ok=report.ok,
        failed=",".join(report.failed),
        chats_cleared=report.chats_cleared,
        chats_left=report.chats_left,
        sessions_ended=report.sessions_ended,
    )
    return result


def _revoked(phone: str, said: str) -> dict:
    """The session is gone — somebody else ended it, or it was never registered.

    Not this module's verdict to record: verification is what files a dead session (**D41**),
    so it is queued, once an hour at most, and the pass says so. Nothing is written on the row
    as a clear, because nothing was cleared.
    """
    from ..worker import enqueue

    with session_scope() as session:
        account = inventory.get_account(session, phone)
        enqueue(
            session,
            "verify_account",
            {"phone": phone},
            idempotency_key=f"verify:{phone}:{utcnow():%Y%m%d%H}",
            account_id=account.id,
        )
    log.warning("scrub.session_revoked", phone=phone, error=said[:160])
    return {
        "phone": phone,
        "ok": False,
        "detail": f"the session is revoked ({said[:120]}); verification queued",
    }


def _record(session, account: Account, report: ScrubReport, *, actor: str) -> None:
    """Write the pass onto the account, so no screen describes a profile Telegram lost."""
    now = utcnow()
    before = {
        "username": account.username,
        "last_name": account.last_name,
        "has_photo": account.has_photo,
        "dialogs": dict(account.dialogs or {}),
        "other_sessions": account.other_sessions,
    }

    if _ran(report, "username"):
        account.username = ""
    if _ran(report, "bio and last name"):
        account.last_name = ""
    if _ran(report, "photos"):
        account.has_photo = False
        account.photo_at = now
        try:
            Vault().photo_path(account.phone).unlink(missing_ok=True)
        except OSError as exc:  # a cached JPEG is a courtesy, never a verdict
            log.info("scrub.photo_kept", phone=account.phone, detail=str(exc)[:120])
    if _ran(report, "conversations") and (account.dialogs or {}):
        # Every count is zero *and* the reading is fresh. Only when there were counts to zero:
        # `{}` with no timestamp means *nobody has ever looked*, and a scrub does not look —
        # it clears. Stamping a date on an empty mapping would turn "unknown" into "none"
        # without anybody having counted (**B32**).
        account.dialogs = dict.fromkeys(account.dialogs, 0)
        account.dialogs_at = now
    if report.sessions_ended:
        account.other_sessions = 0
        account.other_sessions_at = now
        account.other_sessions_detail = []

    account.scrubbed_at = now
    account.updated_at = now
    # The row says it, where the operator reads rows. The pass was written to the audit trail
    # and the account's history since it existed and to the Note column never — so a cleared
    # number looked exactly like an uncleared one on the list, and the operator asked whether
    # the button had done anything. Appended, never assigned (§198), in the shape every other
    # note line on the row uses.
    line = f"{now:%Y-%m-%d %H:%M}Z — Cleared: {_sentence(report)}; re-reading the chats"
    account.notes = f"{account.notes.rstrip()}\n{line}" if account.notes else line

    detail = {
        "steps": [step.as_dict() for step in report.steps],
        "failed": report.failed,
        "photos_deleted": report.photos_deleted,
        "contacts_removed": report.contacts_removed,
        "chats_cleared": report.chats_cleared,
        "chats_left": report.chats_left,
        "unblocked": report.unblocked,
        "sessions_ended": report.sessions_ended,
        "sessions_too_young_until": iso_utc(report.sessions_too_young_until),
        "still_signed_in": report.still_signed_in,
    }
    audit.account_event(
        session,
        account_id=account.id,
        kind=AccountEventKind.SCRUBBED,
        from_state=account.availability.value,
        to_state=account.availability.value,
        actor=actor,
        detail={**detail, "reason": _sentence(report)},
    )
    audit.record(
        session,
        action="account.scrubbed" if report.ok else "account.scrub_incomplete",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        before=before,
        after={"username": "", "last_name": "", **detail},
        note=_sentence(report),
    )
    if not report.still_signed_in:
        # Nothing in the scrub calls `log_out`, so this cannot happen by design — which is
        # exactly why it is checked and shouted about rather than assumed.
        log.error("scrub.left_unauthorised", phone=account.phone)


def _reread(session, account: Account) -> None:
    """Ask Telegram what the account looks like now, chats included.

    A clear empties the chats *at Telegram*; the counts on the row are zeroed by `_record`, but
    the conversation rows the import's scan wrote — the drawer's Chats tab, the export, the
    classification — go on describing chats that no longer exist. The proof the operator asked
    for after clearing fifty accounts is the account read back: a fresh snapshot (photo, chat
    counts) and the classification scan run again over what is left. Both ride on one
    `verify_account`, the way an import's do. Idempotent to the minute, so a clear retried by
    the worker asks once.
    """
    from ..worker import enqueue

    enqueue(
        session,
        "verify_account",
        {"phone": account.phone, "scan_conversations": True},
        idempotency_key=f"verify:cleared:{account.phone}:{utcnow():%Y%m%d%H%M}",
        account_id=account.id,
    )


def _ran(report: ScrubReport, name: str) -> bool:
    return any(step.name == name and step.ok for step in report.steps)


def _sentence(report: ScrubReport) -> str:
    """One line an operator can read on the row, in the drawer, and in the activity log."""
    parts: list[str] = []
    if report.photos_deleted:
        parts.append(f"{report.photos_deleted} photo(s) deleted")
    if report.contacts_removed:
        parts.append(f"{report.contacts_removed} contact(s) removed")
    if report.chats_cleared or report.chats_left:
        parts.append(f"{report.chats_cleared} chat(s) cleared, {report.chats_left} left")
    if report.unblocked:
        parts.append(f"{report.unblocked} unblocked")
    if report.sessions_ended:
        parts.append(f"{report.sessions_ended} other device(s) signed out")
    elif report.sessions_too_young_until is not None:
        parts.append("other devices not signed out — Telegram's one-day rule")
    if report.failed:
        parts.append(f"could not do: {', '.join(report.failed)}")
    if not report.still_signed_in:
        parts.append("THE ACCOUNT IS NO LONGER SIGNED IN — this should not happen")
    return "; ".join(parts) or "nothing was left to clear"
