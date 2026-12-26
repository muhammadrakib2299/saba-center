"""Scheduled work, without a scheduler dependency.

Each job records when it last ran in the ``settings`` table, and a tick enqueues whatever
is due. That is enough for a handful of periodic jobs, it survives a restart (the timestamp
is in the database, not in memory), and it means a silently dead job shows up as an ageing
timestamp on the health panel rather than as an absence.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .domain.states import TaskState
from .infra.db import utcnow
from .infra.logging import get_logger
from .infra.models import SettingRow, Task

log = get_logger("jobs")

LAST_RUN_PREFIX = "job.last_run."


@dataclass(frozen=True, slots=True)
class Job:
    kind: str
    every: timedelta
    payload: dict
    description: str
    needs_vault: bool = False
    """This job can do nothing at all while the vault is locked.

    The tick that schedules jobs fires at **startup**, which is the one moment the vault is
    guaranteed locked — the operator has not typed the passphrase yet. Such a job then runs,
    correctly declines to do anything, and ``mark_ran`` moves its clock on regardless; a daily
    job is then not due again for a day. That is why ``data/backups/`` sat empty while the
    backup task reported ``task.done``, and why proxy health was never authenticated.

    :func:`rearm_vault_jobs` clears these clocks the moment the vault opens, so the next tick
    schedules them for real. See ``services/auth.unlock``.
    """
    interval_setting: str | None = None
    """A Site Settings key whose value, in seconds, replaces ``every`` at runtime (**D61**).
    The declared ``every`` is then only the shape of the job; the operator sets the pace."""


JOBS: tuple[Job, ...] = (
    Job(
        kind="seller_health",
        every=timedelta(minutes=5),
        payload={},
        description="Near-real-time account status: a cheap whoami per connected account, so a "
        "sign-out shows within minutes. Only the operator's own (durable) accounts, never stock.",
    ),
    Job(
        kind="verify_sweep",
        every=timedelta(hours=12),
        payload={},
        description="Re-prove stale accounts and measure how fast stock rots (M9).",
    ),
    Job(
        kind="reconcile_all",
        every=timedelta(hours=6),
        payload={},
        description="Compare our books with each buyer's own figures, both directions (D24).",
    ),
    Job(
        kind="sync_prices_all",
        every=timedelta(hours=1),
        payload={},
        interval_setting="price_refresh_seconds",
        description="Ask each buyer for its prices and read its channels. They move within a day (N17).",
    ),
    Job(
        kind="sync_price_channels",
        every=timedelta(seconds=60),
        payload={},
        interval_setting="price_channel_seconds",
        description="Near-real-time prices: read only what is new in the buyers' price channels "
        "every minute (incremental). Bots stay hourly — a channel post is live, a bot ask is not.",
    ),
    Job(
        kind="buyer_stats",
        every=timedelta(hours=1),
        payload={},
        description="Recompute each buyer's sold-rate — what share of the numbers it was sent it "
        "kept — from the offers on record. Routing breaks a price tie with it; nothing dials.",
    ),
    Job(
        kind="sync_buyer_books",
        every=timedelta(hours=1),
        payload={},
        description="Mirror each connected account's own books with every buyer it can reach — "
        "balance, account id, counts, rank. Per account: a buyer keeps separate books for each.",
    ),
    Job(
        kind="sync_buyer_history",
        every=timedelta(minutes=5),
        payload={},
        interval_setting="buyer_history_seconds",
        description="Keep each connected account's buyer conversations and price-channel posts "
        "on record: ninety days on connect, then only what is new (D39) — every five minutes, "
        "so a credit or a refusal reaches the books and the screens within minutes (D63).",
    ),
    Job(
        kind="seller_conversation_rescan",
        every=timedelta(hours=1),
        payload={},
        description="Re-read each connected account's chat list — one dialogs call per "
        "account — so the Conversations tab, the chat counts and the unread figures on the "
        "profile follow the account rather than the day it was connected (D63).",
    ),
    Job(
        kind="check_proxies",
        every=timedelta(hours=1),
        payload={},
        needs_vault=True,
        description="Dial each exit. One provider for the whole stock is a total outage (R5).",
    ),
    Job(
        kind="release_abandoned_sales",
        every=timedelta(minutes=15),
        payload={},
        description="Give back accounts reserved by a hand-sale the operator never finished. "
        "Closing the tab reserves an account by accident; without this it never returns to stock.",
    ),
    Job(
        kind="purge_sessions",
        every=timedelta(days=1),
        payload={},
        description="Shred revoked session copies past the retention window (B22).",
    ),
    Job(
        kind="tidy_unpacked",
        every=timedelta(minutes=15),
        payload={},
        description="Remove what a pre-scan unpacked from a .zip that nobody imported: its "
        "sessions are plain files while it is there. The .zip itself is never touched.",
    ),
    Job(
        kind="cleanup_sold_accounts",
        every=timedelta(days=7),
        payload={},
        needs_vault=True,
        description="Permanently archive and delete accounts whose sale and payment were confirmed at least 7 days ago.",
    ),
    Job(
        kind="backup",
        every=timedelta(hours=1),
        payload={},
        needs_vault=True,
        interval_setting="backup_interval_seconds",
        description="Encrypted database and vault snapshot. Hourly since §226: this is a money "
        "ledger, and a daily backup means a disk failure can cost a day of sales. The WAL is "
        "no help — it is on the same disk.",
    ),
    Job(
        kind="prune_login_history",
        every=timedelta(days=1),
        payload={},
        description="Drop sign-in attempts older than the retention window. The totals on "
        "each person's account are kept; only the per-attempt rows go.",
    ),
    Job(
        kind="consistency_sweep",
        every=timedelta(hours=24),
        payload={},
        needs_vault=False,
        description="Ask whether the database still agrees with itself: sales without their "
        "offer, stock set aside as dead that still signs in, Waiting rows with no date. "
        "Reports; the one thing it acts on is re-verifying, which asks Telegram rather than "
        "deciding here (D41, D69).",
    ),
    Job(
        kind="read_proxy_balances",
        every=timedelta(minutes=30),
        payload={},
        needs_vault=True,
        description="Ask each connected proxy account what it has left — traffic, whether it may "
        "carry traffic — so the bell can say when one runs dry without Connects → Proxy being "
        "open (2026-11-09). Reads the providers' own APIs with the sealed keys; dials nothing.",
    ),
    Job(
        kind="triage_dead_tasks",
        every=timedelta(hours=1),
        payload={},
        needs_vault=False,
        description="Give work that died the answer its error deserves: a Telegram verdict is "
        "filed as a fate, a transient failure is tried once more, and anything else is left "
        "for a person. Reads only; each account moves through the same service the rest of the "
        "app uses.",
    ),
    Job(
        kind="twofa_sweep",
        every=timedelta(hours=1),
        payload={},
        needs_vault=True,
        description="Start Telegram's seven-day cloud-password removal for stock stuck behind "
        "a password nobody here holds (D59). The step that was missing: everything after it "
        "already ran itself. One task per account; nothing dials here.",
    ),
    Job(
        kind="unreachable_sweep",
        every=timedelta(hours=1),
        payload={},
        needs_vault=True,
        description="Retry the accounts Telegram could not be reached for (§260): a fresh exit "
        "and a re-verify for each whose wait is up — 1h after a miss, then 3h, 6h, 12h, daily — "
        "for fourteen days. After a week the ones still in the pool are proposed to a person "
        "once, as one decision; nothing is marked dead here. One task per account.",
    ),
    Job(
        kind="clear_sweep",
        every=timedelta(minutes=10),
        payload={},
        needs_vault=True,
        description="Clear new stock when Site Settings say so (§261): a Clear all data for each "
        "account in Active that this app has never cleared, through the button's own door. Off "
        "by default — a clear deletes chats at Telegram. One task per account.",
    ),
    Job(
        kind="delivery_sweep",
        every=timedelta(minutes=5),
        payload={},
        needs_vault=True,
        description="Import the deliveries a partner's program sent with an import key, when "
        "Site Settings say so (D216): each accepted as Accept & Import does and imported in the "
        "import lane. Off by default. Nothing dials here.",
    ),
    Job(
        kind="ai_brief",
        every=timedelta(minutes=10),
        payload={},
        description="On center.sabamobela.com, once a day at the hour the owner set in App "
        "settings -> AI: write the day's brief with the default provider and put it in the bell "
        "(D221). Nothing on a PC, without an hour, or without a key. Never dials Telegram.",
    ),
    Job(
        kind="hub_handoff",
        every=timedelta(minutes=1),
        payload={},
        description="On center.sabamobela.com with the hub connected (H-28, D234): hand the "
        "deliveries clients sent to /upload on to the hub -- sealed here, sent in parts, tried "
        "again when the hub is out of reach -- and ask how the ones already sent came out. "
        "Nothing on a PC. Nothing dials.",
    ),
    Job(
        kind="hub_alerts_check",
        every=timedelta(minutes=5),
        payload={},
        description="On center.sabamobela.com with the hub connected (H-40): how many of the hub's "
        "alerts are unseen, and the newest, kept for the bell. Nothing on a PC.",
    ),
    Job(
        kind="hub_anchor_copy",
        every=timedelta(hours=1),
        payload={},
        description="On center.sabamobela.com with the hub connected (H-41): copy the hub's daily "
        "anchors of its event log into this copy's own database, once each; note any the hub has "
        "since changed (the bell says so), and send new ones to the owner's webhook if one is set.",
    ),
    Job(
        kind="hub_sync",
        every=timedelta(minutes=1),
        payload={},
        needs_vault=True,
        description="When Site Settings say Work from the hub (H-32): renew the leases this "
        "computer holds, take the accounts the hub assigned it, receive and import their files, "
        "report the ones sold or gone, and send the log. When they say Send imports to the hub "
        "(H-36): send up what this computer imported, sealed, and say which of it was sold or "
        "is gone. Nothing on the server copy, nothing while both are off. Never dials Telegram "
        "itself; the imports it starts verify as any does.",
    ),
    Job(
        kind="hub_lease_renew",
        every=timedelta(minutes=2),
        payload={},
        needs_vault=True,
        description="When Site Settings say Work from the hub (H-32): renew the leases this "
        "computer holds, in a lane of its own that no sweep or backup holds up, so that none "
        "runs out behind them (H-INTAKE-10). One call to the hub; no files.",
    ),
    Job(
        kind="center_keep_alive",
        every=timedelta(minutes=5),
        payload={},
        needs_vault=True,
        description="Ask the sign-in server again, for everybody signed in here, whether they may still "
        "use this app (D115): a switch turned off or an account suspended on the website signs "
        "them out within minutes; seven days without an answer does too. Never dials Telegram.",
    ),
    Job(
        kind="check_for_update",
        every=timedelta(hours=6),
        payload={},
        needs_vault=True,
        description="Ask the website whether a newer Saba Center is offered, and fetch its installer "
        "once it has been out an hour, checked against its SHA-256 (the owner, 2026-11-29). The "
        "installed app only; the window installs it. Never dials Telegram.",
    ),
    Job(
        kind="bring_connections",
        every=timedelta(minutes=10),
        payload={},
        needs_vault=True,
        description="Ask center.sabamobela.com, for the member signed in here, which Telegram "
        "accounts and proxy accounts they connected there, and connect the missing ones on this "
        "PC (D259): a proxy account with its own credentials, sealed to this PC; a Telegram "
        "account through center's approval of a sign-in of this PC's own, no code. At the first "
        "sign-in, then every ten minutes. The installed app only.",
    ),
    Job(
        kind="possession_sweep",
        every=timedelta(hours=1),
        payload={},
        needs_vault=True,
        description="Make shared stock ours alone (D57): release the Waiting accounts whose "
        "day is up, and sign the other devices out of every sellable account Telegram will "
        "now allow it on — one task per account, through its own connection.",
    ),
)


def last_run_key(kind: str) -> str:
    return f"{LAST_RUN_PREFIX}{kind}"


def get_last_run(session: Session, kind: str):
    row = session.get(SettingRow, last_run_key(kind))
    if row is None or not row.value:
        return None
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(row.value).replace("Z", "+00:00"))
    except ValueError:  # pragma: no cover - a corrupt timestamp must not stop the app
        return None


def mark_ran(session: Session, kind: str) -> None:
    key = last_run_key(kind)
    stamp = utcnow().isoformat().replace("+00:00", "Z")
    row = session.get(SettingRow, key)
    if row is None:
        session.add(SettingRow(key=key, value=stamp, updated_by="scheduler"))
    else:
        row.value = stamp


#: The jobs that check accounts and proxies by themselves — the four the owner switched off on
#: 2026-10-18 (``c50751c``). A start takes whichever of them is off at that moment out of the
#: queue (:func:`checks_off_now`, ``main.lifespan``).
AUTOMATIC_CHECKS: frozenset[str] = frozenset(
    {"verify_sweep", "check_proxies", "seller_health", "unreachable_sweep"}
)

#: Of those, the ones that are off whatever the settings say: re-checking working stock every
#: twelve hours, the hourly exit probe and the connected accounts' whoami. The operator runs
#: them from the UI. The owner's choice of 2026-10-18, kept on 2026-11-18 (**D175**).
#:
#: ``unreachable_sweep`` left this set that day. It is the last step of fixing an account that
#: does not work yet — the ladder of §260 — and it follows its own switch in :data:`SWITCHES`.
#: While it sat here, App settings → Workers offered a switch for it that did nothing either
#: way (``bugs.md``, 2026-11-18).
AUTO_DISABLED_JOBS: frozenset[str] = AUTOMATIC_CHECKS - {"unreachable_sweep"}


def rearm_vault_jobs(session: Session) -> list[str]:
    """Make every vault-dependent job due again, because the vault just opened.

    Called from ``services/auth.unlock``. Clearing the clock is the whole mechanism: the next
    scheduler tick sees no ``last_run``, treats the job as due, and enqueues it — this time
    into a process that can actually decrypt something.

    Without this, the startup tick is the only one these jobs ever get, and it is the one tick
    guaranteed to find the vault locked. Idempotent, and safe to call on every unlock.
    """
    cleared: list[str] = []
    for job in JOBS:
        if not job.needs_vault or not enabled(job.kind):
            continue
        row = session.get(SettingRow, last_run_key(job.kind))
        if row is not None:
            session.delete(row)
            cleared.append(job.kind)
    if cleared:
        log.info("jobs.rearmed_after_unlock", kinds=",".join(cleared))
    return cleared


#: Jobs an operator can switch off from Site Settings, and the setting that does it. A job
#: with no entry here is not optional — nothing in the UI can stop a price sync or a
#: reconciliation, because a stopped one is indistinguishable from a broken one.
SWITCHES: dict[str, str] = {
    "backup": "backup_daily_enabled",
    "twofa_sweep": "clear_cloud_passwords_automatically",
    # The ladder (§260, **D175**). `unreachable.sweep` asks the same switch again when it runs,
    # so a pass queued before the switch went off queues nothing.
    "unreachable_sweep": "retry_unreachable_accounts",
    # D216. `delivery_sweep.sweep` asks the same switch again when it runs.
    "delivery_sweep": "import_deliveries_automatically",
}


def _the_hub_is_connected() -> bool:
    """Center's own half of the hub: on a server, with the hub's address and key (D220)."""
    from .infra import hub_staff

    return hub_staff.connected()


def _the_server_is_closed() -> bool:
    """Local mode (**D261**): the sign-ins are checked on this PC, so nobody holds a sign-in the
    server gave, and the hub is on that server. A job that needs either only answers *nobody here
    is signed in with this computer's key*: a task row and a warning a minute (``bugs.md``,
    2026-12-23). It is due again as soon as the server checks the sign-ins."""
    from .services import local_mode

    return local_mode.active()


def _this_desk_uses_the_hub() -> bool:
    """A desk's half: it works from the hub (H-32) or sends what it imports there (H-36)."""
    from .services import hub_mode, hub_upload

    return not _the_server_is_closed() and (hub_mode.enabled() or hub_upload.enabled())


def _this_desk_works_from_the_hub() -> bool:
    """Only a desk that holds leases has any to renew (H-32)."""
    from .services import hub_mode

    return not _the_server_is_closed() and hub_mode.enabled()


def _on_a_pc_that_center_knows() -> bool:
    from .config import get_settings

    return not get_settings().server_mode and not _the_server_is_closed()


#: Jobs that are one kind of copy's alone, and what says this copy is that kind. Each of
#: their descriptions ends *Nothing on a PC* (or *Never on the server copy*), and each was
#: queued everywhere all the same: on the owner's PC `hub_handoff` ran once a minute to answer
#: *no hub connected*, a task row and a warning in the log every minute of every day
#: (2026-11-29). A job that has nothing to do here is not queued here.
ONLY_WHERE: dict[str, Callable[[], bool]] = {
    "hub_handoff": _the_hub_is_connected,
    "hub_alerts_check": _the_hub_is_connected,
    "hub_anchor_copy": _the_hub_is_connected,
    "hub_sync": _this_desk_uses_the_hub,
    "hub_lease_renew": _this_desk_works_from_the_hub,
    # D259: a PC asks center for its member's connections; center has them already.
    "bring_connections": _on_a_pc_that_center_knows,
}


def enabled(kind: str) -> bool:
    """Is this job switched on? Never for the three in :data:`AUTO_DISABLED_JOBS`; never where
    it has nothing to do (:data:`ONLY_WHERE`); by its Site Settings switch for a job in
    :data:`SWITCHES`; always for everything else."""
    if kind in AUTO_DISABLED_JOBS:
        return False
    here = ONLY_WHERE.get(kind)
    if here is not None and not here():
        return False
    from .services import app_settings

    key = SWITCHES.get(kind)
    return True if key is None else bool(app_settings.value(key))


def _has_a_turn(session: Session, kind: str) -> bool:
    """Whether a job that is on would do anything this minute.

    One job has minutes with nothing in them: a desk that sends its imports to the hub and does
    not work from it (the default, **D235**) has a hub turn only while an upload waits or a
    result is to be reported. Queued every minute regardless, the turn answered *off* — a task
    row and a warning a minute for a desk doing exactly what it was asked.
    """
    if kind != "hub_sync":
        return True
    from .services import hub_mode, hub_offers, hub_upload

    # D257: an import from before sending was always on is written down to go, every few
    # minutes at most. Its own savepoint: it is never the reason this minute's tick fails.
    try:
        with session.begin_nested():
            hub_upload.catch_up(session)
    except Exception:
        log.exception("hub_upload.catch_up_failed")
    return (
        hub_mode.enabled()
        or hub_upload.has_work(session)
        or hub_offers.has_pending_reports(session)
    )


def checks_off_now() -> list[str]:
    """The automatic checks that are off at this moment, by kind — what a start takes out of
    the queue. The three that are always off, and the ladder while its switch is off; while it
    is on, a pass queued before a restart runs after it (**D175**).

    A switch that cannot be read counts as off, as it does in :func:`due`: a start must not
    stop on one bad row, and an automatic check nobody can say is on does not dial.
    """
    off: list[str] = []
    for kind in sorted(AUTOMATIC_CHECKS):
        try:
            on = enabled(kind)
        except Exception as exc:
            log.error("jobs.switch_unreadable", kind=kind, error=str(exc)[:200])
            on = False
        if not on:
            off.append(kind)
    return off


def every(job: Job) -> timedelta:
    """The job's pace right now: the operator's setting when it has one, else as declared."""
    if job.interval_setting is None:
        return job.every
    from .services import app_settings

    try:
        return timedelta(seconds=max(1.0, float(app_settings.value(job.interval_setting))))
    except Exception:  # pragma: no cover - a bad setting must not stop the scheduler
        return job.every


def due(session: Session) -> list[Job]:
    now = utcnow()
    out: list[Job] = []
    for job in JOBS:
        try:
            if not enabled(job.kind):
                continue
            last = get_last_run(session, job.kind)
            if (last is None or now - last >= every(job)) and _has_a_turn(session, job.kind):
                out.append(job)
        except SQLAlchemyError:
            # The database's fault and not this job's: the session is broken for every job
            # after it, and each said so on a line of its own, 22 in one second (``todo.md``
            # §52, 10). The pass ends here, the worker's loop says it once, and the next tick
            # has a session of its own.
            raise
        except Exception as exc:
            # One job's bad switch — `app_settings._coerce` raises on an override that is not
            # true/false — used to take every other job's turn with it, every tick, for ever.
            log.error("jobs.due_failed", kind=job.kind, error=str(exc)[:200])
    return out


HEARTBEAT_KEY = "worker.heartbeat"


def heartbeat(session: Session) -> None:
    """The scheduler's own pulse, once a tick — so a worker that stopped is a fact with a
    date rather than an absence (**D61**). Read by ``/health`` and the notices."""
    stamp = utcnow().isoformat().replace("+00:00", "Z")
    row = session.get(SettingRow, HEARTBEAT_KEY)
    if row is None:
        session.add(SettingRow(key=HEARTBEAT_KEY, value=stamp, updated_by="scheduler"))
    else:
        row.value = stamp


def last_heartbeat(session: Session):
    row = session.get(SettingRow, HEARTBEAT_KEY)
    if row is None or not row.value:
        return None
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(row.value).replace("Z", "+00:00"))
    except ValueError:  # pragma: no cover
        return None


def schedule_due(session: Session) -> list[str]:
    """Enqueue every due job, unless the last one is still sitting in the queue unclaimed.

    **Idempotent within a period** — the timestamp moves on enqueue, so a job that is *slow*
    is never queued twice. That was the whole guard, and it holds only while the worker is
    claiming: it counts periods, not copies.

    **And idempotent across an outage**, which is the part §235 adds. This tick runs on its
    own path, outside the claim — ``loop`` calls it directly — so when §231 stopped the worker
    from claiming anything for an hour and a half, this went on enqueueing one per period
    into a queue that drained none of it. The operator's installation came back with **51
    pending ``sync_price_channels``**, 12 ``sync_buyer_history``, 12 ``seller_health``: about a
    hundred tasks, of which a hundred minus fourteen were redundant. Running a sweep fifty-one
    times in a row does what running it once does, so the backlog was pure cost — and it was
    the number the import panel then quoted back as *"busy with 108 other jobs"*.

    So a due job whose previous copy has not been claimed yet is **not** enqueued again. The
    period is still marked as run: the work is queued, this period is covered, and the point
    is to have one of it, not to have none. Deliberately ``PENDING`` only — a ``LEASED`` copy
    is *running*, and the next period's run is a real second run that should be queued, which
    is the slow-job case the first paragraph already handles correctly.
    """
    from .worker import enqueue

    scheduled: list[str] = []
    heartbeat(session)
    for job in due(session):
        # Each job in a savepoint of its own: a job that cannot be queued is that job's
        # failure, logged by name, and not the end of every other job's turn — which it was
        # while the whole tick was one transaction (2026-11-01 review, §5.10).
        try:
            with session.begin_nested():
                # A first sync's step held back behind its account's scan is not this job's copy:
                # it may be put back for as long as the scan is, and the hour's own pass, for
                # every buyer and every account, was not queued meanwhile (``todo.md`` §27).
                waiting = any(
                    not (payload or {}).get("after_scan")
                    for payload in session.scalars(
                        select(Task.payload).where(
                            Task.kind == job.kind, Task.state == TaskState.PENDING
                        )
                    )
                )
                if waiting:
                    # Already queued and not yet claimed. Mark the period run so this does not
                    # ask again on every tick, and leave the queue the one copy it already has.
                    mark_ran(session, job.kind)
                    continue
                enqueue(session, job.kind, job.payload, idempotency_key=None)
                mark_ran(session, job.kind)
                scheduled.append(job.kind)
        except Exception as exc:
            log.error("jobs.schedule_failed", kind=job.kind, error=str(exc)[:200])
    if scheduled:
        log.info("jobs.scheduled", kinds=",".join(scheduled))
    return scheduled


def last_outcome(session: Session, kind: str) -> dict:
    """How a job's newest task stands, and when the job last finished well (review **W6**).

    ``last_run`` is the moment a job was *queued* — `mark_ran` is called by the scheduler, not
    by the work — so a job whose task gives up every period read *2 minutes ago*, in green,
    for as long as it kept failing. The tasks themselves know better, and this reads them:

    ``ok`` · ``failed`` (gave up) · ``retrying`` (a try failed, more are left) · ``running``
    · ``queued`` · ``None`` when there is no task of this kind on record.

    ``failing`` is *gave up, and nobody has looked*: a dead task somebody dismissed, or
    withdrew on purpose, has been seen and is not news (the same rule the bell keeps).
    """
    newest = session.scalar(select(Task).where(Task.kind == kind).order_by(Task.id.desc()).limit(1))
    worked = session.scalar(
        select(Task)
        .where(Task.kind == kind, Task.state == TaskState.DONE)
        .order_by(Task.id.desc())
        .limit(1)
    )
    outcome: str | None = None
    if newest is not None:
        if newest.state is TaskState.DONE:
            outcome = "ok"
        elif newest.state is TaskState.DEAD:
            outcome = "failed"
        elif newest.state is TaskState.LEASED:
            outcome = "running"
        else:
            outcome = "retrying" if newest.attempts and newest.last_error else "queued"
    last_ok = (worked.finished_at or worked.updated_at) if worked is not None else None
    return {
        "last_outcome": outcome,
        "last_ok_at": last_ok.isoformat() if last_ok is not None else None,
        "last_error": (newest.last_error or None)
        if newest is not None and outcome in ("failed", "retrying")
        else None,
        "failing": outcome == "failed" and newest.acknowledged_at is None,
    }


def failing(session: Session) -> list[str]:
    """The switched-on jobs whose last run gave up, by kind. What ``/health`` reports."""
    return [
        job.kind for job in JOBS if enabled(job.kind) and last_outcome(session, job.kind)["failing"]
    ]


def status(session: Session) -> list[dict]:
    now = utcnow()
    return [
        {
            "kind": job.kind,
            "every_seconds": int(every(job).total_seconds()),
            "description": job.description,
            "last_run": (last := get_last_run(session, job.kind)) and last.isoformat(),
            "age_seconds": int((now - last).total_seconds()) if last else None,
            "due": enabled(job.kind) and (last is None or (now - last) >= every(job)),
            "enabled": enabled(job.kind),
            **last_outcome(session, job.kind),
        }
        for job in JOBS
    ]
