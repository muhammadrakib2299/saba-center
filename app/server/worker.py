"""The durable worker: a leased task table and one asyncio consumer.

Leases rather than locks — a crashed process's work expires and is reclaimed, which is
how a run survives a restart (I9). P0 has one task kind (``import_path``); verification,
price sync and selling plug into the same loop in later phases.

Nothing that talks to Telegram or a buyer ever runs inside an HTTP request.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import inspect
import os
import socket
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .domain.errors import LockedError
from .domain.states import TaskState
from .infra.db import session_scope, utcnow
from .infra.logging import get_logger
from .infra.models import Account, Task
from .services.importing import Importer, validate_source

log = get_logger("worker")

LEASE_SECONDS = 300
POLL_SECONDS = 0.5
#: How many idle poll cycles between scheduler ticks. At POLL_SECONDS this is ~20s, tight enough
#: that the 60-second near-real-time channel job fires on time; when the worker is busy, ticks
#: accrue faster and the scheduler runs more often still. schedule_due is cheap and idempotent.
SCHEDULER_EVERY_TICKS = 40

#: How long to wait before re-trying work that needs an unlocked vault. Long enough that a
#: person has a chance to type a passphrase — the old exponential backoff gave them seven
#: seconds and then gave up permanently.
LOCKED_RETRY_AFTER = timedelta(seconds=60)

#: When to stop waiting. A vault locked for a day means nobody is coming.
LOCKED_GIVE_UP_AFTER = timedelta(days=1)

#: Kinds that may run **beside each other**. Every one is a single account's own network
#: round trip — minutes of waiting on Telegram or on a SOCKS5 exit, and no shared state
#: beyond its own row. `claim_one` already refuses to hand out two tasks for one account
#: (**B23**), so account-level serialisation is unchanged; this parallelises *different*
#: accounts.
#:
#: Everything not listed here still runs strictly alone: a sell run talks to a buyer in a
#: conversation that cannot interleave, `backup` and `purge_sessions` touch the whole data
#: directory, and the reconcilers rewrite the ledger. Opting in by name rather than opting
#: out is the difference between "imports got faster" and "two runs offered the same account".
PARALLEL_KINDS = frozenset(
    {
        "verify_account",
        "reproxy_and_verify",
        "conversation_scan",
        # One open sale's buyer chat. Read-only, network-bound, and independent of every other
        # sale — and it must not queue behind a two-minute verification, because a live
        # workflow that lags by one slow neighbour is the thing it exists to stop being.
        "watch_hand_sale",
        # A selling run. Safe **because of the guard, not despite it**: `run_offers` refuses a
        # second live run on a connected account that already has one, so two runs here are
        # always two accounts holding two chats. Without that guard this line would interleave
        # two scripts in one conversation.
        "sell_run",
    }
)

Handler = Callable[[dict[str, Any]], Any]
_handlers: dict[str, Handler] = {}

#: The task ``run_once`` is executing, for handlers that write live progress back to the
#: task row without changing every handler's signature.
_current_task_id: contextvars.ContextVar[int | None] = contextvars.ContextVar(
    "worker_current_task_id", default=None
)


def _call(func: Handler, payload: dict[str, Any]) -> dict[str, Any]:
    """Handlers may be sync or async.

    An async handler runs in its own event loop inside the worker thread, so Telegram work
    never blocks the API's loop and never needs one to already exist.
    """
    if inspect.iscoroutinefunction(func):
        return asyncio.run(func(payload)) or {}
    return func(payload) or {}


def handler(kind: str) -> Callable[[Handler], Handler]:
    def register(func: Handler) -> Handler:
        _handlers[kind] = func
        return func

    return register


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


# --- enqueue ---------------------------------------------------------------
def enqueue(
    session: Session,
    kind: str,
    payload: dict[str, Any],
    *,
    idempotency_key: str | None = None,
    account_id: int | None = None,
) -> Task:
    if idempotency_key:
        existing = session.scalar(select(Task).where(Task.idempotency_key == idempotency_key))
        if existing is not None:
            return existing
    task = Task(kind=kind, payload=payload, idempotency_key=idempotency_key, account_id=account_id)
    session.add(task)
    session.flush()
    return task


# --- handlers --------------------------------------------------------------
def progress_payload(report: Any) -> dict[str, Any]:
    """The live-progress contract stored under ``Task.result["progress"]``.

    ``report`` is the importer's :class:`~app.server.services.importing.ImportReport`,
    which the worker's progress callback receives after the scan and after every pair.
    """
    from .domain.phones import mask

    total = int(report.total or 0)
    # The pair the importer has just finished with. The callback fires once per pair, so this
    # is the newest item there is — "last done" rather than "in progress", and worth saying
    # plainly: a bar that only moves tells the operator a folder is being read, and a number
    # tells them *which* one, which is what they need when a big delivery slows down.
    #
    # It is deliberately not called "health checking". The import loop copies files; proving
    # a sign-in happens afterwards, in its own tasks, and the report's Health scan is where
    # that progress lives. Saying otherwise here would describe work that is not running yet.
    items = getattr(report, "items", None) or []
    last = items[-1] if items else None
    return {
        "status": "running",
        "total": total,
        "processed": int(report.found),
        "imported": int(report.imported),
        "duplicate": int(report.duplicates_skipped),
        "quarantined": int(report.quarantined),
        "failed": int(report.failed),
        "percentage": round((report.found * 100) / total) if total else 100,
        "current": mask(last.phone) if last and last.phone else "",
        "current_outcome": last.outcome.value if last else "",
    }


#: How often live progress may touch the task row. The importer calls the callback once
#: per pair; a thousand-pair folder should not mean a thousand small UPDATEs.
PROGRESS_WRITE_INTERVAL_S = 0.8


def _write_progress(task_id: int, report: Any) -> None:
    """Best-effort live progress. A failure here must never fail the import itself."""
    with contextlib.suppress(Exception), session_scope() as session:
        task = session.get(Task, task_id)
        if task is not None:
            task.result = {"progress": progress_payload(report)}


@handler("import_path")
def _import_path(payload: dict[str, Any]) -> dict[str, Any]:
    source = validate_source(str(payload["source_path"]))
    verify = bool(payload.get("verify_after", True))
    proxies = bool(payload.get("check_proxies", True))
    scan_conversations = bool(payload.get("scan_conversations", False))
    task_id = _current_task_id.get()
    last_write = 0.0

    def progress(report: Any) -> None:
        nonlocal last_write
        if task_id is None:
            return
        now = time.monotonic()
        final = int(report.found) >= int(report.total or 0) and int(report.total or 0) > 0
        if not final and now - last_write < PROGRESS_WRITE_INTERVAL_S:
            return
        last_write = now
        _write_progress(task_id, report)

    report = Importer().run(
        Path(source),
        note=payload.get("note"),
        verify_after=verify,
        check_proxies=proxies,
        progress=progress,
    )

    # Workflow A, step 8: copying the files is not the end of an import. Every new
    # account is asked whether it still signs in, and the exits are dialled once.
    scan = {"verify_queued": 0, "proxy_check": 0}
    if (verify or proxies or scan_conversations) and report.imported:
        from .services.importing import schedule_scan

        with session_scope() as session:
            scan = schedule_scan(
                session,
                report.import_id,
                verify=verify,
                proxies=proxies,
                scan_conversations=scan_conversations,
            )

    return {
        "import_id": report.import_id,
        "found": report.found,
        "imported": report.imported,
        "duplicates_skipped": report.duplicates_skipped,
        "quarantined": report.quarantined,
        "orphans_resolved": report.orphans_resolved,
        "duration_ms": report.duration_ms,
        **scan,
    }


@handler("read_login_code")
async def _read_login_code(payload: dict[str, Any]) -> dict[str, Any]:
    """The manual-sale handover: read the code Telegram sent to the account being sold.

    **The code is not in what this returns.** A handler's return value becomes ``tasks.result`` —
    a JSON column, on disk, served by ``GET /tasks/{id}``, and never purged — so putting the code
    there kept every login code this app ever read, for ever. It is held in memory instead
    (`services/login_codes`) and revealed once, through an audited endpoint. What is written down
    is that a code arrived, never what it was.
    """
    from .services import login_codes
    from .services.verification import read_login_code

    report = await read_login_code(
        str(payload["phone"]),
        timeout_s=int(payload["timeout_s"]) if payload.get("timeout_s") else None,
        owner=worker_id(),
    )
    if report.code:
        login_codes.stash(report.phone, report.code)
    return {
        "phone": report.phone,
        "code_available": bool(report.code),
        "source": report.source,
        "waited_s": report.waited_s,
        "detail": report.detail,
    }


@handler("verify_account")
async def _verify_account(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.verification import verify_account

    report = await verify_account(str(payload["phone"]), owner=worker_id())

    # Phase 9: an import can ask that every account which *proves it signs in* also get a
    # conversation-classification scan. The scan is a separate task — its failure is a scan
    # failure, never a verification failure.
    if payload.get("scan_conversations") and report.availability == "sellable":
        from .domain.errors import ConflictError
        from .services.conversations import create_scan

        with contextlib.suppress(ConflictError), session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == report.phone))
            if account is not None:
                scan = create_scan(session, account.id)
                enqueue(
                    session,
                    "conversation_scan",
                    {"scan_id": scan.id, "store_details": False},
                    account_id=account.id,
                )

    # `unreachable` is a fact about the network, not about the account (**D41**), so the first
    # thing to try is a *different exit* rather than a verdict. The import asks for that here;
    # a manual verify does not, because the operator has the Fresh exit button and turning a
    # nightly sweep into a re-proxy storm is the failure this guard exists to avoid.
    #
    # Exactly one retry per import-queued proof, two ways over: the idempotency key, and the
    # fact that `reproxy_and_verify` calls `verification.verify_account` **directly** — its own
    # result never comes back through this handler, so it cannot start another.
    if payload.get("retry_unreachable") and report.outcome == "unreachable":
        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == report.phone))
            if account is not None:
                enqueue(
                    session,
                    "reproxy_and_verify",
                    {"phone": report.phone},
                    account_id=account.id,
                    idempotency_key=f"reproxy:{payload.get('import_id')}:{report.phone}",
                )
                log.info("verify.unreachable_requeued", phone=report.phone)

    return {
        "phone": report.phone,
        "outcome": report.outcome,
        "liveness": report.liveness,
        "availability": report.availability,
        "detail": report.detail,
    }


@handler("watch_hand_sale")
async def _watch_hand_sale(payload: dict[str, Any]) -> dict[str, Any]:
    """Look once at the buyer's chat for an open hand sale, then decide whether to look again.

    Self-requeueing rather than a long-running loop: the worker owns one task at a time and a
    thirty-minute handler would hold a slot for the whole sale. Each pass is a few seconds of
    network and then the queue again, so a busy worker interleaves other work between passes
    and a restart simply picks up from the next one.

    **No `account_id` on the requeue, deliberately.** `claim_one` refuses to hand out two tasks
    for one account (**B23**), so tagging this with the account would block the very thing the
    operator needs next — `read_login_code` for that same number — behind a watcher polling
    every eight seconds.
    """
    from .services import hand_sale_watch

    phone = str(payload["phone"])
    result = await hand_sale_watch.watch_once(phone)

    if not result.stop:
        with session_scope() as session:
            follow = enqueue(session, "watch_hand_sale", {"phone": phone})
            follow.next_run_at = utcnow() + timedelta(seconds=hand_sale_watch.WATCH_EVERY_SECONDS)

    return {
        "phone": result.phone,
        "stage": result.stage,
        "detected": result.detected,
        "buyer_message_id": result.message_id,
        "detail": result.detail,
    }


@handler("reproxy_and_verify")
async def _reproxy_and_verify(payload: dict[str, Any]) -> dict[str, Any]:
    """Give an unreachable account a fresh kookeey exit, then verify it. A proved sign-in
    promotes it to `sellable` on its own, so no extra step is needed to "move it to sellable"."""
    from .services.reproxy import reproxy_and_verify

    report = await reproxy_and_verify(str(payload["phone"]), owner=worker_id())
    return {
        "phone": report.phone,
        "outcome": report.outcome,
        "liveness": report.liveness,
        "availability": report.availability,
        "detail": report.detail,
    }


@handler("conversation_scan")
async def _conversation_scan(payload: dict[str, Any]) -> dict[str, Any]:
    """Classify one account's conversations. One account per task, so one failure is one
    scan — never another account's problem."""
    from .services.conversations import run_scan

    report = await run_scan(
        int(payload["scan_id"]),
        store_details=bool(payload.get("store_details", False)),
        owner=worker_id(),
    )
    return {
        "scan_id": report["scan_id"],
        "total": report["total"],
        "counts": report["counts"],
    }


@handler("verify_sweep")
def _verify_sweep(payload: dict[str, Any]) -> dict[str, Any]:
    """Queue a verification per stale account. One task each, so one failure is one loss."""
    from .services.verification import stale_candidates

    limit = int(payload.get("limit", 500))
    with session_scope() as session:
        phones = stale_candidates(session, limit=limit)
        # Name the account. `claim_one` enforces per-account exclusivity (**B23**, **I6**)
        # by looking at `Task.account_id`, so a sweep that leaves it null is invisible to
        # the guard and can be claimed alongside a UI-queued verification for the same
        # account. The account lease catches it, but as an error rather than as an ordering.
        rows = {
            row.phone: row.id
            for row in session.scalars(select(Account).where(Account.phone.in_(phones)))
        }
        for phone in phones:
            enqueue(session, "verify_account", {"phone": phone}, account_id=rows.get(phone))
    return {"queued": len(phones)}


@handler("sell_run")
async def _sell_run(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.selling import run_offers

    outcome = await run_offers(
        buyer_key=str(payload["buyer"]),
        phones=[str(p) for p in payload.get("phones", [])],
        dry_run=bool(payload.get("dry_run", True)),
        limit=payload.get("limit"),
        confirm_token=payload.get("confirm_token"),
        seller_phone=payload.get("seller_phone") or None,
        retry_tried=bool(payload.get("retry_tried", False)),
    )
    return {
        "run_id": outcome.run_id,
        "buyer": outcome.buyer_key,
        "dry_run": outcome.dry_run,
        "counts": outcome.counts(),
        "earned_cents": outcome.earned_cents,
        "stop_reason": outcome.stop_reason,
    }


@handler("check_proxies")
def _check_proxies(payload: dict[str, Any]) -> dict[str, Any]:
    from .services import proxies

    retired = revived = 0
    if "proxy_ids" not in payload:
        # Take leftovers out of service before the sweep, and in a transaction of their own.
        #
        # Both halves matter. An exit no account dials through is not carrying anything, and
        # dialling it is what made the hourly job take 6 min 18 s over 254 rows for 97
        # accounts. And this *writes*: done inside the sweep's session it would hold SQLite's
        # write lock from here until the last dial finished, which is precisely §96 — every
        # write the operator made meanwhile failing with *database is locked*. So: one short
        # transaction that commits, and only then the dialling.
        with session_scope() as session:
            retired, revived = proxies.retire_unused(session)

    with session_scope() as session:
        # Presence of the key decides the scope, not its truthiness. An explicit list means
        # "exactly these" — including an explicit *empty* list, which means none. Testing
        # `payload.get("proxy_ids")` treated `[]` as "unspecified" and fell through to every
        # exit in the system, which is the opposite of what a scoped caller asked for.
        if "proxy_ids" in payload:
            results = proxies.check_ids(session, [int(i) for i in payload["proxy_ids"]])
        else:
            # The scheduled hourly job, and any other "check every exit" caller.
            results = proxies.check_all(session)
        return {
            "checked": len(results),
            "retired": retired,
            "revived": revived,
            "failing": [f"{r.host}:{r.port}" for r in results if not r.ok],
        }


@handler("end_other_sessions")
async def _end_other_sessions(payload: dict[str, Any]) -> dict[str, Any]:
    """Sign the other devices out of one account, from its own connection (**D57**)."""
    from .services.possession import end_other_sessions_task

    return await end_other_sessions_task(
        str(payload["phone"]),
        owner=worker_id(),
        reason=str(payload.get("reason") or "requested"),
    )


@handler("scrub_account")
async def _scrub_account(payload: dict[str, Any]) -> dict[str, Any]:
    """Clear one account back to what a fresh signup looks like, and keep it signed in.

    Destructive at Telegram and never here: the credential is untouched and the account stays
    exactly as sellable as it was (``services/scrubbing``).
    """
    from .services.scrubbing import scrub_account

    return await scrub_account(
        str(payload["phone"]),
        owner=worker_id(),
        actor=str(payload.get("actor") or "operator"),
    )


@handler("reset_cloud_password")
async def _reset_cloud_password(payload: dict[str, Any]) -> dict[str, Any]:
    """Ask Telegram to remove an account's cloud password, once (**D59**)."""
    from .services.cloud_password import reset_task

    return await reset_task(
        str(payload["phone"]), owner=worker_id(), reason=str(payload.get("reason") or "requested")
    )


@handler("cancel_cloud_password_reset")
async def _cancel_cloud_password_reset(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.cloud_password import cancel_task

    return await cancel_task(str(payload["phone"]), owner=worker_id())


@handler("possession_sweep")
def _possession_sweep(_payload: dict[str, Any]) -> dict[str, Any]:
    """Hourly: release the Waiting accounts whose day is up, and queue the reset for every
    shared account Telegram will now allow it on. Nothing dials here."""
    from .services.possession import sweep

    with session_scope() as session:
        return sweep(session)


@handler("settle_offer")
async def _settle_offer(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.settlement import settle

    result = await settle(int(payload["offer_id"]))
    return {
        "phone": result.phone,
        "signed_out": result.signed_out,
        "sale_id": result.sale_id,
        "price_cents": result.price_cents,
        "step": result.step_reached,
    }


@handler("seller_health")
async def _seller_health(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every 15 minutes: a cheap whoami per connected account, so a sign-out elsewhere shows
    up as a fact rather than as an hourly price pull failing against the wrong culprit."""
    from .services.seller_health import sweep

    return await sweep()


@handler("seller_sync")
async def _seller_sync(payload: dict[str, Any]) -> dict[str, Any]:
    """ "Sync now" for one connected account: a health check recorded as its own sync run."""
    from .services.seller_health import sync_one_seller

    return await sync_one_seller(str(payload["phone"]))


@handler("seller_conversation_scan")
async def _seller_conversation_scan(payload: dict[str, Any]) -> dict[str, Any]:
    """Classify one connected account's conversations — the same pipeline inventory uses,
    metadata only, never message content — and record it as a ``sync_runs`` row so the
    account's Sync history shows it."""
    from .domain.states import SyncRunStatus
    from .infra.models import ConversationScan, SellerAccount
    from .services import sync_runs
    from .services.conversations import run_seller_scan

    scan_id = int(payload["scan_id"])
    with session_scope() as session:
        scan = session.get(ConversationScan, scan_id)
        seller = session.get(SellerAccount, scan.seller_account_id) if scan else None
        phone = seller.phone if seller is not None else None
        run_id = sync_runs.start(
            session, kind="seller_conversations", target_type="seller", target_id=phone
        ).id

    try:
        report = await run_seller_scan(
            scan_id, store_details=bool(payload.get("store_details", False)), owner=worker_id()
        )
    except Exception as exc:
        with session_scope() as session:
            sync_runs.finish(session, run_id, status=SyncRunStatus.FAILED, failed=1, error=str(exc))
        raise

    with session_scope() as session:
        total = int(report["counts"]["total"])
        sync_runs.finish(
            session,
            run_id,
            status=SyncRunStatus.COMPLETED,
            discovered=total,
            processed=total,
            updated=total,
        )
        # The chat counts on the profile card — Chats · Bots · Groups · Channels · Unread —
        # came from the snapshot taken on connect and never moved; a scan holds the same
        # facts, fresher (D63).
        from .services.conversations import refresh_seller_dialogs

        refresh_seller_dialogs(session, scan_id)
    return {
        "scan_id": report["scan_id"],
        "total": report["total"],
        "counts": report["counts"],
        "linked": report.get("linked", {}),
    }


@handler("seller_conversation_rescan")
def _seller_conversation_rescan(_payload: dict[str, Any]) -> dict[str, Any]:
    """Hourly: queue a conversation scan for every connected, active account that is not
    already being scanned. Nothing dials here — each scan is its own task (D63)."""
    from sqlalchemy import or_ as _or

    from .domain.errors import ConflictError
    from .infra.models import SellerAccount
    from .services.conversations import create_seller_scan

    queued: list[str] = []
    with session_scope() as session:
        rows = session.scalars(
            select(SellerAccount).where(
                SellerAccount.authorized.is_(True),
                SellerAccount.active.is_(True),
                _or(
                    SellerAccount.cooldown_until.is_(None),
                    SellerAccount.cooldown_until <= utcnow(),
                ),
            )
        ).all()
        for row in rows:
            try:
                scan = create_seller_scan(session, row.id)
            except ConflictError:
                continue
            # `store_details` — the hourly pass is the *only* thing that refreshes the
            # Conversations tab, the export and the picker, and asked not to keep its rows
            # it refreshed none of them: it spent a dialog read an hour and left the table
            # showing whatever the last hand-pressed *Rescan* had found. Worse, the counts
            # it wrote afterwards were counted off rows it had not stored, so every hour it
            # reset an account's Chats · Bots · Groups · Channels to zero.
            enqueue(
                session,
                "seller_conversation_scan",
                {"scan_id": scan.id, "store_details": True},
            )
            queued.append(row.phone)
    return {"queued": queued}


@handler("sync_price_channels")
async def _sync_price_channels(_payload: dict[str, Any]) -> dict[str, Any]:
    """Near-realtime: re-read every buyer's price channels, without asking the bots. Cheap, so
    it runs every couple of minutes; the hourly ``sync_prices_all`` still asks the bots."""
    from .services.price_sync import sync_all

    report = await sync_all(channels_only=True)
    return report.as_dict()


@handler("sync_prices_all")
async def _sync_prices_all(_payload: dict[str, Any]) -> dict[str, Any]:
    """Hourly: ask every buyer for its price list and read its channels."""
    from .services.price_sync import sync_all

    report = await sync_all()
    return report.as_dict()


@handler("sync_buyer_books")
async def _sync_buyer_books(_payload: dict[str, Any]) -> dict[str, Any]:
    """Hourly, and once on connect: mirror each connected account's own books with every buyer
    it can reach (balance, account id, counts, rank). Per account, because a buyer keeps a
    separate id and balance for each."""
    from .services.price_sync import sync_buyer_books

    report = await sync_buyer_books()
    return report.as_dict()


@handler("seller_history_sync")
async def _seller_history_sync(payload: dict[str, Any]) -> dict[str, Any]:
    """On connect, and on demand: put one connected account's buyer conversations and
    price-channel posts on record — ninety days the first time, what is new after (D39)."""
    from .services.buyer_history import sync_seller_history

    days = payload.get("days")
    report = await sync_seller_history(str(payload["phone"]), days=int(days) if days else None)
    if report.messages_stored:
        _reconcile_after_history()
    return report.as_dict()


@handler("sync_buyer_history")
async def _sync_buyer_history(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every six hours: top up the buyer record of every connected account."""
    from .services.buyer_history import sync_all_history

    result = await sync_all_history()
    if result.get("messages_stored"):
        _reconcile_after_history()
    return result


@handler("sync_prices")
def _sync_prices(payload: dict[str, Any]) -> dict[str, Any]:
    """Prices arrive as text the operator or the seller client supplies.

    Reads nothing on its own until the seller client can pull `/list` itself — and says so
    rather than pretending it refreshed.
    """
    from .services import buyers as buyers_service
    from .services import pricing

    text = str(payload.get("text", ""))
    if not text:
        return {"note": "no price text supplied; nothing to parse"}
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, str(payload["buyer"]))
        report = pricing.ingest_price_list(
            session, buyer, text, source=str(payload.get("source", "command"))
        )
        return {
            "buyer": report.buyer_key,
            "parsed": report.parsed,
            "updated": report.updated,
            "unparsed": len(report.unparsed),
        }


@handler("reconcile_buyer")
def _reconcile_buyer(payload: dict[str, Any]) -> dict[str, Any]:
    from .services import buyers as buyers_service
    from .services import reconciliation

    messages = [str(m) for m in payload.get("messages", [])]
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, str(payload["buyer"]))
        report = reconciliation.ingest(
            session, buyer, messages, source=str(payload.get("source", "buyer_history"))
        )
        return {
            "buyer": report.buyer_key,
            "events": report.events_parsed,
            "new_sales": report.sales_recorded,
            "revenue_cents": report.revenue_cents,
            "marked_sold": report.accounts_marked_sold,
            "unknown_to_us": report.unknown_to_us,
        }


@handler("reconcile_all")
def _reconcile_all(_payload: dict[str, Any]) -> dict[str, Any]:
    """Make the books agree with what every buyer has said since we last looked.

    Reads the buyer record the history sync keeps (**D39**) — every credit, receipt and
    refusal, with the time it was sent — and applies what is new. This is what turns a sale
    from *pending* into *verified* without a person clicking ✓, books the money on the day
    the buyer paid, and flags a number the buyer paid for that we never recorded (**D24**).
    """
    from .services import buyers as buyers_service
    from .services.reconciliation import reconcile_from_record

    out: dict[str, Any] = {
        "buyers": [],
        "messages": 0,
        "events": 0,
        "verified": [],
        "new_sales": 0,
        "blocked": [],
        "rejected": [],
        "unknown_to_us": [],
    }
    with session_scope() as session:
        for buyer in buyers_service.list_buyers(session, active_only=True):
            report = reconcile_from_record(session, buyer)
            if report is None:
                continue
            out["buyers"].append(buyer.key)
            out["messages"] += report.messages_read
            out["events"] += report.events_parsed
            out["verified"] += report.sales_verified
            out["new_sales"] += report.sales_recorded
            out["blocked"] += report.accounts_blocked
            out["rejected"] += report.accounts_rejected
            out["unknown_to_us"] += report.unknown_to_us
    if not out["buyers"]:
        out["note"] = "nothing new on record since the last pass"
    return out


def _reconcile_after_history() -> None:
    """A history sync just brought new buyer messages in; read them now rather than in six
    hours. One task per minute at most, whichever sync asks."""
    with session_scope() as session:
        enqueue(
            session,
            "reconcile_all",
            {},
            idempotency_key=f"reconcile:after-history:{utcnow().strftime('%Y%m%d%H%M')}",
        )


@handler("release_abandoned_sales")
def _release_abandoned_sales(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.manual_sales import release_abandoned

    minutes = int(payload.get("older_than_minutes") or 60)
    with session_scope() as session:
        return {"released": release_abandoned(session, older_than_minutes=minutes)}


@handler("purge_sessions")
def _purge_sessions(_payload: dict[str, Any]) -> dict[str, Any]:
    from .services.retention import purge_due

    return purge_due()


@handler("prune_login_history")
def _prune_login_history(_payload: dict[str, Any]) -> dict[str, Any]:
    from .infra.db import session_scope
    from .services import login_history
    from .services.app_settings import value

    with session_scope() as session:
        removed = login_history.prune(session, days=int(value("login_history_days")))
    return {"removed": removed}


@handler("backup")
def _backup(_payload: dict[str, Any]) -> dict[str, Any]:
    from .services.app_settings import value
    from .services.backup import run_backup

    return run_backup(keep=int(value("backup_keep")))


# --- the loop --------------------------------------------------------------
#: Tasks a person is watching a spinner for. They are claimed before scheduled work, so a
#: login-code read never queues behind an hourly proxy sweep.
#:
#: ``sell_run`` was missing, which is the one an operator watches hardest. Starting a run
#: enqueues a task and the modal closes saying it began; the run row itself is not created
#: until a worker picks the task up. On a machine that had just imported a folder, that was
#: behind 15 ``verify_account`` and 17 ``reproxy_and_verify`` tasks, each dialling a SOCKS5
#: exit with a 45-second timeout — so four dry runs sat ``pending`` with ``attempts = 0``, the
#: console never opened (it waits for the run to exist), and the screen said nothing at all
#: for a quarter of an hour. The queue was working exactly as designed; the design had the
#: wrong idea about which work a person is standing over.
INTERACTIVE_KINDS = (
    "read_login_code",
    "settle_offer",
    "sell_run",
    "end_other_sessions",
    # A clear is asked for from an open drawer, with the operator watching the row: the same
    # standing-over-it work as the four above, and just as wrong to queue behind an import.
    "scrub_account",
)


def claim_one(session: Session, owner: str, *, kinds: frozenset[str] | None = None) -> Task | None:
    """Claim the oldest due task whose account is not already leased (B23).

    Interactive kinds go first; among equals, the oldest wins. ``kinds`` narrows the claim
    to those task kinds — what the loop passes when it is filling a batch, so that only work
    which may share a worker is ever put beside work that already does.
    """
    from sqlalchemy import case

    now = utcnow()
    priority = case((Task.kind.in_(INTERACTIVE_KINDS), 0), else_=1)
    stmt = select(Task).where(
        Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        Task.next_run_at <= now,
    )
    if kinds is not None:
        stmt = stmt.where(Task.kind.in_(sorted(kinds)))
    candidates = session.scalars(stmt.order_by(priority, Task.next_run_at, Task.id).limit(20)).all()

    # Every account another worker is holding right now — read from all live leases, not from
    # the twenty candidates above. Read off the candidates, a leased task twenty-first in the
    # queue (or outside ``kinds``) was invisible, and the account it holds could be handed
    # out a second time. Two clients on one session file corrupt it (**I6**).
    busy_accounts = set(
        session.scalars(
            select(Task.account_id).where(
                Task.state == TaskState.LEASED,
                Task.lease_until > now,
                Task.account_id.is_not(None),
            )
        )
    )

    for task in candidates:
        if task.state is TaskState.LEASED and task.lease_until and task.lease_until > now:
            continue  # still held by a live worker
        if task.account_id and task.account_id in busy_accounts:
            continue
        task.state = TaskState.LEASED
        task.lease_owner = owner
        task.lease_until = now + timedelta(seconds=LEASE_SECONDS)
        task.attempts += 1
        session.flush()
        return task
    return None


def _claim(
    owner: str, kinds: frozenset[str] | None = None
) -> tuple[int, str, dict[str, Any], int, int] | None:
    """Take one task off the queue. The whole critical section, and nothing else.

    Kept separate from running it so several tasks can be *executed* at once while claiming
    stays strictly serial — the claim is a short database write and the run is a minute of
    network, so it is the second that needs parallelising and the first that must not be.
    """
    with session_scope() as session:
        task = claim_one(session, owner, kinds=kinds)
        if task is None:
            return None
        return (
            task.id,
            task.kind,
            dict(task.payload or {}),
            task.attempts,
            task.max_attempts,
        )


def _execute(
    task_id: int, kind: str, payload: dict[str, Any], attempts: int, max_attempts: int
) -> bool:
    """Run one already-claimed task and record what happened to it."""
    func = _handlers.get(kind)
    if func is None:
        with session_scope() as session:
            failed = session.get(Task, task_id)
            assert failed is not None
            failed.state = TaskState.DEAD
            failed.last_error = f"no handler registered for {kind!r}"
        log.error("task.no_handler", task_id=task_id, kind=kind)
        return True

    token = _current_task_id.set(task_id)
    try:
        result = _call(func, payload)
    except LockedError:
        # A locked vault is a fact about the operator, not about the task.
        #
        # This cost thirty-one accounts once already: a fresh import queued 31 verifications,
        # the scheduler fired them against a locked vault, and the ordinary backoff
        # (2s, 4s, 8s) burned all three attempts in seven seconds — ninety seconds before
        # the operator typed the passphrase. Every one was marked DEAD and the inventory read
        # "unverified" for three sessions afterwards.
        #
        # So it is a *deferral*: the attempt is given back, the retry is pushed out past
        # human reaction time, and only a vault that stays locked for a whole day gives up.
        with session_scope() as session:
            deferred = session.get(Task, task_id)
            assert deferred is not None
            waited = utcnow() - deferred.created_at
            deferred.lease_owner = None
            deferred.lease_until = None
            if waited > LOCKED_GIVE_UP_AFTER:
                deferred.state = TaskState.DEAD
                deferred.last_error = (
                    f"the vault stayed locked for {waited.days}d; giving up on this task"
                )
                log.error("task.locked_gave_up", task_id=task_id, kind=kind)
            else:
                deferred.state = TaskState.PENDING
                deferred.attempts = max(0, deferred.attempts - 1)  # a wait is not an attempt
                deferred.last_error = "waiting for the vault to be unlocked"
                deferred.next_run_at = utcnow() + LOCKED_RETRY_AFTER
                log.info("task.deferred_locked", task_id=task_id, kind=kind)
        _current_task_id.reset(token)
        return True
    except Exception as exc:
        with session_scope() as session:
            failed = session.get(Task, task_id)
            assert failed is not None
            failed.last_error = str(exc)
            failed.lease_owner = None
            failed.lease_until = None
            if attempts >= max_attempts:
                failed.state = TaskState.DEAD
            else:
                failed.state = TaskState.PENDING
                failed.next_run_at = utcnow() + timedelta(seconds=min(60, 2**attempts))
        log.error("task.failed", task_id=task_id, kind=kind, attempt=attempts, error=str(exc))
        _current_task_id.reset(token)
        return True

    with session_scope() as session:
        done = session.get(Task, task_id)
        assert done is not None
        done.state = TaskState.DONE
        done.result = result
        done.lease_owner = None
        done.lease_until = None
        done.last_error = None
    # A handler that declined the work finished cleanly, but it did not do the thing. Logging
    # both as `task.done` is how an empty `data/backups/` sat behind a green log for days.
    if isinstance(result, dict) and result.get("skipped"):
        log.warning(
            "task.skipped", task_id=task_id, kind=kind, reason=str(result.get("reason", ""))[:200]
        )
    else:
        log.info("task.done", task_id=task_id, kind=kind)
    _current_task_id.reset(token)
    return True


def run_once(owner: str | None = None) -> bool:
    """Claim and run at most one task. Returns True when something ran.

    The single-task door, unchanged: tests drive the queue through this, and so does every
    caller that wants one thing to happen and then to look at the result.
    """
    owner = owner or worker_id()
    claimed = _claim(owner)
    if claimed is None:
        return False
    return _execute(*claimed)


def _batch_size() -> int:
    """How many parallel-safe tasks to run at once. One disables the whole thing."""
    from .config import get_settings

    return max(1, min(int(get_settings().verify_concurrency or 1), 16))


async def loop(stop: asyncio.Event) -> None:
    """Claim serially, run in parallel.

    An import of a thousand accounts queues a thousand proofs of sign-in, and each one dials
    Telegram through a SOCKS5 exit. Run one at a time — which is what this loop did — that is
    the whole of the operator's four-to-five hours: the files themselves are **43 seconds**
    for a thousand accounts, measured. The work is network latency, so it parallelises almost
    perfectly and costs nothing but sockets.

    `verify_concurrency` has been in `config.py` since the beginning, defaulting to 4, and was
    read by nothing at all. It is the knob now.

    Claiming stays serial and stays exactly as it was, so `claim_one`'s account guard (**B23**)
    and its lease semantics are untouched. Only kinds in `PARALLEL_KINDS` are batched, and a
    batch is filled from those kinds alone; anything else is claimed on its own, executed on
    its own, and only claimed once the batch before it has finished — which keeps backups, the
    price passes and the reconcilers strictly one-at-a-time. (A sell run *is* parallel, on the
    strength of `run_offers` refusing a second live run per account — see `PARALLEL_KINDS`.)
    """
    owner = worker_id()
    log.info("worker.started", owner=owner, concurrency=_batch_size())
    ticks = 0
    while not stop.is_set():
        ticks += 1
        if ticks % SCHEDULER_EVERY_TICKS == 1:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(tick_scheduler)

        batch: list[tuple[int, str, dict[str, Any], int, int]] = []
        try:
            first = await asyncio.to_thread(_claim, owner)
            if first is not None:
                batch.append(first)
                # Only fill the batch when the first one is safe to share the worker. A
                # serial kind claimed first runs alone, which is the old behaviour exactly.
                #
                # And only with kinds that may share it. The fill used to claim *whatever was
                # next* and stop after appending it — so a serial task that happened to follow
                # a parallel one was gathered right beside it. With `sell_run` parallel, that
                # was a one-minute price pass opening the operator's own session file while a
                # live run held it: two Telethon clients on one SQLite session, the exact
                # corruption the docstring above says never happens. Claiming by kind means a
                # serial task waits its turn, which is what "runs alone" was always meant to
                # mean.
                if first[1] in PARALLEL_KINDS:
                    for _ in range(_batch_size() - 1):
                        nxt = await asyncio.to_thread(_claim, owner, PARALLEL_KINDS)
                        if nxt is None:
                            break
                        batch.append(nxt)
        except Exception as exc:  # pragma: no cover - the loop must never die
            log.error("worker.crash", error=str(exc), stage="claim")
            batch = []

        if not batch:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
            continue

        try:
            # `return_exceptions` because one account's failure is its own row's business —
            # `_execute` already records it — and must never take the other three down.
            await asyncio.gather(
                *(asyncio.to_thread(_execute, *claimed) for claimed in batch),
                return_exceptions=True,
            )
        except Exception as exc:  # pragma: no cover - the loop must never die
            log.error("worker.crash", error=str(exc), stage="execute")
    log.info("worker.stopped", owner=owner)


def tick_scheduler() -> list[str]:
    """Enqueue whatever periodic work is due. Cheap; runs every few seconds."""
    from .jobs import schedule_due

    with session_scope() as session:
        return schedule_due(session)


def recover_stale_leases() -> int:
    """Startup recovery: expire leases a dead process left behind."""
    now = utcnow()
    with session_scope() as session:
        stale = session.scalars(
            select(Task).where(Task.state == TaskState.LEASED, Task.lease_until < now)
        ).all()
        for task in stale:
            task.state = TaskState.PENDING
            task.lease_owner = None
            task.lease_until = None
        return len(stale)


async def run_task_now(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Run a handler inline. Used by the CLI, never by the API.

    Goes through :func:`_call` so an async handler is actually awaited. Handing the raw
    coroutine to ``to_thread`` returned it un-awaited, so every async task this ran did
    nothing at all and reported success.
    """
    return await asyncio.to_thread(_call, _handlers[kind], payload)
