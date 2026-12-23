"""SQLAlchemy models for P0: provenance, inventory, quarantine, tasks, audit.

Only what P0 needs exists here. Buyers, prices, offers and sales arrive in P2/P3 with
their own migrations — nothing is built before the phase that needs it.

Every enum column is a ``CHECK`` constraint, because a constraint in the database is the
only thing that would have prevented the predecessor's ``Free``-inside-``2fa`` drift.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    and_,
    event,
)
from sqlalchemy import text as sql_text  # `text` is also a column's name in this file
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from ..domain.states import (
    AccountDisposition,
    AccountEventKind,
    Availability,
    ConversationScanStatus,
    ConversationType,
    CountrySource,
    ImportItemOutcome,
    Liveness,
    LoginStatus,
    OfferStage,
    OfferState,
    QuarantineReason,
    RunState,
    SellerRole,
    SyncRunStatus,
    TaskState,
    Transport,
    UserRole,
    Verdict,
)
from .db import UtcDateTime, utcnow


class Base(DeclarativeBase):
    pass


def _enum(python_enum: type, name: str) -> Enum:
    """VARCHAR + CHECK, not a native enum: portable, and visible in a DB browser."""
    return Enum(
        python_enum,
        name=name,
        native_enum=False,
        validate_strings=True,
        values_callable=lambda e: [m.value for m in e],
        length=32,
    )


class SettingRow(Base):
    """Operator-tunable preferences and app state.

    Four kinds of row share this table: the wrapped vault key, the 2FA enrolment, every
    scheduled job's clock, and — under the ``config.`` prefix — the settings an operator has
    changed from Site Settings, which override the code's defaults (``services/app_settings``).

    Still no secrets in the plain: the vault key here is *wrapped*, and the ``config.`` rows
    are an allow-list that no credential appears in.
    """

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str | None] = mapped_column(String(80))


class AuditEvent(Base):
    """Append-only. Written in the same transaction as the change it describes."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(80), default="operator", index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    run_id: Mapped[int | None] = mapped_column(Integer)
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict | None] = mapped_column(JSON)
    note: Mapped[str | None] = mapped_column(Text)


class Task(Base):
    """The durable queue. Leases, not locks: a crashed process's work is reclaimed."""

    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    state: Mapped[TaskState] = mapped_column(
        _enum(TaskState, "task_state"), default=TaskState.PENDING, index=True
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    next_run_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True)
    account_id: Mapped[int | None] = mapped_column(Integer)
    """Per-account exclusivity: the worker refuses two tasks for one account (B23)."""
    last_error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When the try in hand — or the last one — was claimed (review **W6**). ``created_at``
    is when it was queued and ``updated_at`` moves with every heartbeat, so until this column
    *how long did it wait* and *how long did it take* had no answer. Written by
    ``worker.claim_one``."""
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When that try ended: done, failed, deferred, cancelled — whenever the row stops being
    ``leased`` (the listener below). ``NULL`` while it runs, and ``NULL`` for a try that was
    lost with the app: nobody knows when that one stopped."""
    acknowledged_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When a person accepted that this task is not going to run.

    ``dead`` is where a task lands after its last attempt, and it stays there for ever: the
    notice *"background work gave up"* counts dead rows, and nothing could ever make one stop
    counting. Retrying is the only exit the app offered, which is no exit at all for work that
    will fail again — a conversation scan against an account Telegram will not finish signing
    in is dead on every attempt. That is exactly the shape `services/notifications` says must
    not exist: *a notification you cannot act on is a worry with no exit, and the operator
    learns to ignore the bell.*

    Two things set it, and neither is the worker giving up: *Dismiss* on a task that did give
    up, and :meth:`withdraw` — a task taken out of the queue on purpose, whose withdrawal *is*
    the decision. It changes nothing about the task: the row, its error and its attempts stay
    readable. It says only that a person has seen it, or made it so.
    """

    def withdraw(self, reason: str) -> None:
        """Take this task out of the queue on purpose. The worker never starts a dead task.

        Six places did this by hand — *Cancel*, *Stop importing*, a cancelled chat scan, a
        deleted account, a closed hand-sale, the health checks switched off — and each wrote
        ``dead`` and a sentence and nothing else. So the bell's *"background work gave up"*
        counted the operator's own Cancel as a failure, until somebody dismissed it through an
        API no screen called. A withdrawal is not work that gave up: it is ``dead`` because
        nothing should run it, and it is seen, because withdrawing it was the decision.

        A task already in a worker's hands still finishes — the thread cannot be stopped —
        and the worker leaves this state as it finds it (``worker._execute``).
        """
        for column, value in self.withdrawn(reason).items():
            setattr(self, column, value)

    @staticmethod
    def withdrawn(reason: str) -> dict[str, Any]:
        """What :meth:`withdraw` writes, for a statement that withdraws many at once (D264).

        Forty thousand waiting proofs of sign-in are not built one by one to be stopped; the
        one statement that stops them writes exactly this. Only for tasks that are *waiting*:
        a leased task is in a worker's hands and is left as it is.
        """
        # Written as assignments, so the check that counts every place a task is made dead
        # still finds this one (`tests/test_the_bell_sends_you_where_it_can_be_fixed.py`).
        return dict(  # noqa: C408 — assignments on purpose, see above
            state=TaskState.DEAD,
            lease_owner=None,
            lease_until=None,
            last_error=reason,
            acknowledged_at=utcnow(),
        )

    __table_args__ = (
        Index("ix_tasks_state_next_run", "state", "next_run_at"),
        # What the sweeps ask, one account at a time: "is there open work for this number?"
        Index("ix_tasks_account_state", "account_id", "state"),
        # What the Lanes panel asks every 2.5 s: "how many finished in the last hour?" — which
        # walked every DONE row ever written before this existed.
        Index("ix_tasks_state_updated", "state", "updated_at"),
        # What a claim asks, for each kind of work a lane takes: "your first twenty that are
        # due, oldest first" (`worker._candidates`, D264). Without it the claim read every
        # waiting task and sorted them, and an import of 40,000 numbers leaves 40,000 waiting.
        Index("ix_tasks_kind_state_next_run", "kind", "state", "next_run_at"),
        # What the health scan asks of each account of an import on every poll: "your newest
        # proof of sign-in". With no index that begins with the account, the database walked
        # every proof there is, newest first, until one of the account's turned up — once for
        # each account: 68 s a poll with 40,000 proofs waiting, 17 ms with this (D264).
        Index("ix_tasks_account_kind", "account_id", "kind"),
    )


@event.listens_for(Task.state, "set", active_history=True)
def _a_try_that_stops_running_has_ended(task: Task, value, oldvalue, _initiator) -> None:
    """Stamp ``finished_at`` whenever a task stops being ``leased`` (review **W6**).

    Here rather than at each place the worker moves a task on: there are a dozen of them —
    done, failed, deferred for a locked vault, deferred for a busy account, declined, cancelled
    by hand, given up — and a time that one of them forgot would be a task that never ends on
    the one screen meant to say how long things take. The claim itself is a plain ``UPDATE``
    and writes ``started_at`` (and clears this) beside the lease.
    """
    if oldvalue == TaskState.LEASED and value != TaskState.LEASED:
        task.finished_at = utcnow()


class TwofaRecoveryBatch(Base):
    """A short-lived operator preview and its durable per-account task outcomes.

    The record carries account IDs, masked phones, reasons and task IDs only. Account passwords,
    session files and authentication material never enter this table.
    """

    __tablename__ = "twofa_recovery_batches"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_by: Mapped[str] = mapped_column(String(80), index=True)
    state: Mapped[str] = mapped_column(String(16), default="preview", index=True)
    account_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    items: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    confirmed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    __table_args__ = (Index("ix_twofa_batches_state_created", "state", "created_at"),)


class ImportRun(Base):
    """Provenance for every account: where it came from and what arrived with it."""

    __tablename__ = "imports"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_path: Mapped[str] = mapped_column(Text)
    source_kind: Mapped[str] = mapped_column(String(20), default="folder")
    started_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    found_pairs: Mapped[int] = mapped_column(Integer, default=0)
    imported: Mapped[int] = mapped_column(Integer, default=0)
    duplicates_skipped: Mapped[int] = mapped_column(Integer, default=0)
    quarantined: Mapped[int] = mapped_column(Integer, default=0)
    orphans_resolved: Mapped[int] = mapped_column(Integer, default=0)
    operator_note: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    verify_after: Mapped[bool] = mapped_column(Boolean, default=True)
    """What the operator asked for: queue a proof-of-sign-in for each new account."""
    check_proxies: Mapped[bool] = mapped_column(Boolean, default=True)
    """What the operator asked for: dial the exits the new accounts use."""

    items: Mapped[list[ImportItem]] = relationship(
        back_populates="import_run", cascade="all, delete-orphan"
    )

    @property
    def reconciles(self) -> bool:
        """found = imported + duplicates + quarantined. The report must always add up."""
        return self.found_pairs == self.imported + self.duplicates_skipped + self.quarantined

    @property
    def status(self) -> str:
        """The import's own lifecycle, independent of any post-import scan.

        ``error`` is written by :func:`app.server.services.importing.Importer.run` on a
        fatal failure; ``finished_at`` only on success or on that same failure path, so a
        row with neither is still running (or was abandoned by a crashed process — the
        worker lease recovery turns that into a retry or a failed task).
        """
        if self.error:
            return "failed"
        if self.finished_at:
            return "completed"
        return "running"


class ImportItem(Base):
    """One line of the import report — every artefact, and what happened to it."""

    __tablename__ = "import_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("imports.id", ondelete="CASCADE"), index=True)
    phone: Mapped[str] = mapped_column(String(20), index=True)
    outcome: Mapped[ImportItemOutcome] = mapped_column(_enum(ImportItemOutcome, "import_outcome"))
    detail: Mapped[str | None] = mapped_column(Text)
    country_iso: Mapped[str | None] = mapped_column(String(2))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    import_run: Mapped[ImportRun] = relationship(back_populates="items")


class QuarantineItem(Base):
    """Broken artefacts are visible, not silently skipped (F1, F2).

    An orphan is resolved — not deleted — when a later import supplies its missing half.
    """

    __tablename__ = "quarantine_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int | None] = mapped_column(ForeignKey("imports.id", ondelete="SET NULL"))
    reason: Mapped[QuarantineReason] = mapped_column(
        _enum(QuarantineReason, "quarantine_reason"), index=True
    )
    phone: Mapped[str | None] = mapped_column(String(20), index=True)
    filename: Mapped[str] = mapped_column(Text)
    stored_path: Mapped[str] = mapped_column(Text)
    source_path: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    resolved_by_import_id: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (Index("ix_quarantine_open", "reason", "resolved_at"),)


class Proxy(Base):
    """Extracted from sidecars and deduplicated. One provider for the whole stock is a
    concentration risk worth being able to see (R5)."""

    __tablename__ = "proxies"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer)
    username: Mapped[str | None] = mapped_column(String(255))
    password_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    credential_fingerprint: Mapped[str] = mapped_column(String(64), default="")
    """SHA-256 of ``username\\0password``, hex. In the identity so that two accounts that
    share an endpoint and a username but carry different credentials are two different
    configurations — never collapsed, never silently swapped. The password itself is not
    stored here and never appears in an index or a log."""
    rdns: Mapped[bool] = mapped_column(Boolean, default=True)
    health: Mapped[str] = mapped_column(String(16), default="unknown", index=True)
    last_code: Mapped[str | None] = mapped_column(String(24))
    """The probe's verdict: reachable · no_telegram · auth_failed · refused · unreachable ·
    dns_failed.
    ``health`` says whether to trust the exit; this says *why*, and they need different fixes."""
    last_detail: Mapped[str | None] = mapped_column(String(300))
    last_check_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    fail_count: Mapped[int] = mapped_column(Integer, default=0)
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    retired_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    """When this exit left service — meaning no account we still hold dials through it.

    Custody and admission are separate (**D41**): every readable pair is copied in and given
    its exit, and only then does Telegram decide. A number it refuses leaves inventory and
    leaves its exit row behind. Nothing collected them, so 97 accounts came to sit beside 254
    exit rows, and the hourly sweep dialled all 254 — six minutes and eighteen seconds, two
    thirds of it spent on exits carrying nothing, with the app sluggish throughout.

    Retired is not deleted, and that distinction is the whole point: the row holds a sealed
    credential and is named by offers and by history, so it stays, dated and readable. It is
    simply out of service — not swept, not counted, not a reason to cry outage. Attaching an
    account to it puts it straight back in (:func:`services.proxies.get_or_create`), which is
    what an import onto an old exit does.
    """
    saved_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When the operator saved this exit on *Connects → Proxy*, to give to imported accounts.

    A saved exit is kept ready rather than kept busy: it may carry no account at all, and
    waiting for one is the point of saving it. So :func:`services.proxies.retire_unused` never
    retires it, the hourly sweep still checks it, and *Change proxy* offers it by name. While it
    carries nothing it is a spare, and a spare neither raises an outage nor hides one
    (:data:`services.proxies.IN_USE`). Removing it — refused while an account still dials
    through it — clears this and retires it the usual way.
    """

    __table_args__ = (
        UniqueConstraint(
            "kind",
            "host",
            "port",
            "username",
            "credential_fingerprint",
            name="uq_proxy_identity_v2",
        ),
    )


class Account(Base):
    """Inventory. Identity is the phone; state lives here, never in a folder name (B20)."""

    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    telegram_user_id: Mapped[int | None] = mapped_column(BigInteger)
    first_name: Mapped[str] = mapped_column(String(255), default="")
    last_name: Mapped[str] = mapped_column(String(255), default="")
    username: Mapped[str] = mapped_column(String(255), default="")

    liveness: Mapped[Liveness] = mapped_column(
        _enum(Liveness, "liveness"), default=Liveness.UNKNOWN, index=True
    )
    availability: Mapped[Availability] = mapped_column(
        _enum(Availability, "availability"), default=Availability.UNVERIFIED, index=True
    )

    country_iso: Mapped[str | None] = mapped_column(String(2), index=True)
    country_source: Mapped[CountrySource] = mapped_column(
        _enum(CountrySource, "country_source"), default=CountrySource.AMBIGUOUS
    )
    dial_code: Mapped[str | None] = mapped_column(String(8))
    sidecar_country: Mapped[str | None] = mapped_column(String(16))
    """Verbatim provenance, including the numeric junk (107, 117, 70) — never used to route."""

    import_id: Mapped[int | None] = mapped_column(
        ForeignKey("imports.id", ondelete="SET NULL"), index=True
    )
    proxy_id: Mapped[int | None] = mapped_column(
        ForeignKey("proxies.id", ondelete="SET NULL"), index=True
    )
    vault_path: Mapped[str] = mapped_column(Text)

    api_id: Mapped[int | None] = mapped_column(Integer)
    api_hash_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    device_fingerprint: Mapped[dict] = mapped_column(JSON, default=dict)

    photo_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When the profile photo was last fetched. The file itself lives in the vault beside
    the session, never in the database — it is an image, and the row is read constantly."""
    has_photo: Mapped[bool] = mapped_column(Boolean, default=False)
    """Whether that fetch found one. ``False`` with a ``photo_at`` means we looked and the
    account has no photo, which is a different fact from never having looked."""

    dialogs: Mapped[dict | None] = mapped_column(JSON, default=dict)
    """How many chats the account holds, by kind — ``private``, ``bots``, ``groups``,
    ``channels``, ``archived``, ``unread``, ``total``. An account that looks lived-in sells
    differently from a blank one, and the count is free while we are already connected."""
    dialogs_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    twofa_present: Mapped[bool] = mapped_column(Boolean, default=False)
    twofa_password_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    """``twofa_present AND twofa_password_enc IS NULL`` is the recurring failure (R2)."""

    twofa_wall: Mapped[bool] = mapped_column(Boolean, default=False)
    """Was this session **saved at the cloud-password wall** — never signed in (§240)?

    Its own column because it is its own fact, and §240 filed it under `twofa_present`
    instead: a password does stand on such a number, so the flag read true, and every
    consumer of `cloud_password_gap` then offered the one way out that this number can
    never take. A reset is a request made *by a signed-in session*, and the registrator
    never had one. So the drawer's button, the hourly sweep and `queue_reset` must all be
    able to tell *we do not hold the password* from *nobody can ask for it to go*.

    Written at import from the registrator's own `twofa_state`, and never by Telegram:
    Telegram's answer about a cloud password lands in `twofa_present` (**D41**), and this
    says where the *file* came from.
    """

    @property
    def cloud_password_gap(self) -> bool:
        """**R2** as one question: does a cloud password stand that nobody here holds —
        **and can it be removed**?

        A password we *hold* signs the account in for a buyer — the hand-sale reveals it and
        a run sends it when asked — so it is not this problem. One we do **not** hold is what
        a buyer refuses the number over, mid-sale, at one spent offer per number. Verification
        parks such a number (**D84**), the run's pre-flight refuses it for free, the hourly
        sweep starts its reset and the import's Health scan files it under *cloud password*;
        until §236 each of those spelled the test out on its own, and one of them did not
        act on it at all.

        **A wall session is not this.** Every one of those responses ends in the seven-day
        reset, and a session saved at the wall cannot ask for one — it was never signed in.
        §240 put the wall into `twofa_present` and so into this property, which is how one
        click came to enqueue a `reset_cloud_password` against an unauthorised session:
        `AuthKeyUnregistered`, a dead task, 23 of them per import. It is
        :attr:`cloud_password_unreachable` instead, which has its own sentence and no button.
        """
        return bool(self.twofa_present) and self.twofa_password_enc is None and not self.twofa_wall

    @property
    def cloud_password_unreachable(self) -> bool:
        """A password stands, we do not hold it, and **nothing here can ask for it to go**.

        The wall's own answer, kept apart from :attr:`cloud_password_gap` because the two
        want opposite things on screen: the gap wants a reset button, and this wants the
        sentence saying why there is not one.
        """
        return bool(self.twofa_wall) and self.twofa_password_enc is None

    @hybrid_property
    def dialable(self) -> bool:
        """Can a Telegram client be built for this account at all?

        Not without an ``api_id`` and an ``api_hash``: ``verification.build_credential`` refuses,
        and every dial — a verify, a clear, a reset, a sign-out, a login-code read — goes through
        it. The importer has refused such a pair since 2026-08-25, so the rows that fail this are
        the refused numbers **D69** gave back (2,054 on the operator's laptop, all set aside as
        dead). Read off the columns rather than by decrypting the hash, so a list of fifty rows
        costs nothing; readiness's *credentials* check asks the same two columns.

        One question for every door that would otherwise queue a task bound to fail three times
        (§258): *Scan again*, *Verify now*, *Fresh exit*, the retry ladder, and the menus that
        offer them.
        """
        return bool(self.api_id) and self.api_hash_enc is not None

    @dialable.inplace.expression
    @classmethod
    def _dialable_in_a_question(cls):
        """The same two columns, for a question that asks it of many accounts at once."""
        return and_(cls.api_id.is_not(None), cls.api_id != 0, cls.api_hash_enc.is_not(None))

    cost_cents: Mapped[int | None] = mapped_column(Integer)
    """[Q1] — null until the production cost is known. The column exists from day one."""

    reg_outcome: Mapped[str | None] = mapped_column(String(32))
    reg_provider: Mapped[str | None] = mapped_column(String(80))
    register_time: Mapped[datetime | None] = mapped_column(UtcDateTime)
    imported_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    last_verified_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    verify_result: Mapped[str | None] = mapped_column(String(24))
    unreachable_since: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """The first dial of the current streak that never reached Telegram's answer (§260).

    Set by the first ``unreachable`` verification and kept by the ones after it; **any** answer
    from Telegram — alive, dead, banned, a password — ends the streak and clears all three of
    these. A streak is a fact with several writers (verification, the re-proxy, the ladder), so
    it has columns of its own rather than being re-derived from ``verify_result`` (**D86**)."""
    unreachable_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    """Dials in the streak that went through an exit and did not get an answer. A fresh exit
    that finds no working exit at all is the network's miss and does not count — this is the
    evidence the proposal to mark an account dead rests on."""
    unreachable_last_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """The last try in the streak — a dial, a fresh exit that found none, or the ladder queueing
    one. What the ladder's back-off counts from."""
    flood_until: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """Telegram's own wait on this account: *do not dial it before this* (review **T3**).

    The operator's own accounts have had ``cooldown_until`` since 2026-09-08; a stock account
    had nothing, so a wait Telegram named was known for the length of one call. A verify filed
    it *unreachable* — the word for an exit that did not answer — a run wrote *"could not
    connect through its exit"* and put the number back to sellable, and the next dial walked
    into the same wall.

    Written by ``verification.note_flood_wait``, which the one opener of a stock account's
    connection calls (``verification.open_account``), and never shortened. **Kept after it
    has passed**, until Telegram answers the account again: non-``NULL`` says *the last miss
    was Telegram's wait, not the exit's*, which is what stops a fresh exit being written over
    a session that is working (``inventory.exit_in_doubt``). Any dialled answer — alive, dead,
    or a miss that was not a wait — clears it."""

    def flood_wait_left(self, now: datetime | None = None) -> int:
        """Whole seconds of Telegram's wait still to run — ``0`` when there is none."""
        if self.flood_until is None:
            return 0
        left = (self.flood_until - (now or utcnow())).total_seconds()
        return max(0, math.ceil(left))

    other_sessions: Mapped[int | None] = mapped_column(Integer)
    """How many authorizations besides ours were live at the last verification.

    **This is what a buyer refuses to pay for.** TG GET's *"you have an active session you
    haven't logged out from. Please wait 24 hours"* is not about our session — settlement
    revokes that, provably, seconds after the sale — it is about every *other* session the
    account still carries, typically the registrator's. `authorizations()` has existed since P1
    with that exact docstring (**B7b**) and was called by nothing, so the number that decides
    whether a sale can complete was never once read (**M11**).

    Acted on since **D57**, and only *before* a hand-over: ``services/possession`` ends the
    other devices' sessions from the account's own connection right before the number goes to
    a buyer, re-reads the list, and hands over only an account that is ours alone. Never after
    the receipt — by then the buyer's own login is one of the "others". Telegram refuses the
    reset from a session under a day old, and that account is parked as *Waiting* until the
    day is up (``waiting_until``).

    ``None`` means nobody has looked — an account verified before this existed — which is a
    different fact from ``0`` and is drawn differently."""
    other_sessions_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When that count was taken. It ages: a number clean an hour ago can have been signed
    into since, so the drawer shows the age rather than implying it is live."""
    other_sessions_detail: Mapped[list | None] = mapped_column(JSON)
    """The other devices themselves — ``device``, ``app``, ``ip``, ``country``, ``created_at``,
    ``active_at`` per entry, as Telegram's own Devices screen lists them. What turns "1 other
    session" into "a Xiaomi in Vietnam signed in the day this was registered", which is the
    difference between a registrator's leftover and a rival buyer. No secret in it."""
    session_created_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When *our* session on this account was created, as Telegram lists it. Telegram lets a
    session end the others only once it is a day old, so ``session_created_at + 24h`` is the
    moment a shared account can be made ours alone."""
    waiting_until: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    """When a *Waiting* fate ends. Set with the fate — a sessions reset that Telegram will
    allow from this date, a cloud-password reset that completes then — and read by the hourly
    sweep, which puts the account back and re-checks it. ``NULL`` on every other row."""
    scrubbed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When this account was last cleared back to what a fresh signup looks like.

    A *clear all data* pass (``services/scrubbing``) deletes the photos, the last name, the
    bio, the username, the contacts, the chat history and the block list **at Telegram**, and
    keeps the account signed in. The date is here because the profile columns beside it are
    emptied by that pass, and a blank username is a different fact from a number that never
    had one — the operator asked for one of them."""
    waiting_kind: Mapped[str | None] = mapped_column(String(24))
    """*What* a Waiting account waits for, so the sweep knows what to do on the day:
    ``sessions`` (Telegram's day-old rule, **D57**) · ``twofa_reset`` (a cloud-password reset
    that completes on the date, **D59**) · ``NULL`` (a date the operator typed; released and
    re-verified)."""

    held_reason: Mapped[str | None] = mapped_column(Text)
    disposition: Mapped[AccountDisposition | None] = mapped_column(
        _enum(AccountDisposition, "account_disposition"), index=True
    )
    """Why an account is set aside — ``frozen`` · ``banned`` · ``dead`` · ``deleted`` — or
    ``NULL`` for the generic hand-withdrawal the *Set aside* tab shows. Only ever non-NULL
    while ``availability = quarantined``; released back to sellable, it clears. The
    operator's own verdict on stock that did not sell, distinct from Telegram's refusal at
    verification (which removes the row — **D41**). See :class:`AccountDisposition`."""
    notes: Mapped[str | None] = mapped_column(Text)

    sold_offer_id: Mapped[int | None] = mapped_column(Integer)
    """Which offer sold this account.

    Settlement and reconciliation have both been assigning this since P3. It was never a
    column, and SQLAlchemy's ``DeclarativeBase`` accepts an unknown attribute without
    complaint — so it was set on the instance and dropped at every flush, and "which
    offer sold this?" was silently unanswerable from the account row. No foreign key: a
    legacy ledger row can name an offer that predates this database."""

    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    """Indexed: `worker.claim_one` reads every live account lease on every claim, up to six
    times a second, and without this that was a full scan of the table each time."""

    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    events: Mapped[list[AccountEvent]] = relationship(
        back_populates="account", cascade="all, delete-orphan", order_by="AccountEvent.at.desc()"
    )

    __table_args__ = (
        Index("ix_accounts_availability_country", "availability", "country_iso"),
        Index("ix_accounts_availability_verified", "availability", "last_verified_at"),
        # *Which accounts changed since my last look?* — asked by every open tab's live
        # stream, every two seconds, and answered by reading the whole table (review W5).
        Index("ix_accounts_updated_at", "updated_at"),
        # The Inventory list is shown newest first, all of it or one availability of it. With
        # neither of these the page read every account and sorted them to show fifty (D264).
        Index("ix_accounts_imported_at", "imported_at"),
        Index("ix_accounts_availability_imported", "availability", "imported_at"),
    )


class AccountEvent(Base):
    """The account's own history. Append-only, and what makes decay measurable (M9)."""

    __tablename__ = "account_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    kind: Mapped[AccountEventKind] = mapped_column(_enum(AccountEventKind, "account_event_kind"))
    from_state: Mapped[str | None] = mapped_column(String(40))
    to_state: Mapped[str | None] = mapped_column(String(40))
    actor: Mapped[str] = mapped_column(String(80), default="system")
    detail: Mapped[dict | None] = mapped_column(JSON)

    account: Mapped[Account] = relationship(back_populates="events")


# --------------------------------------------------------------------------
# P1: buyers, sellers, offers and money.
#
# `offers` is the unit of work *and* the unit of accounting. `sales` is append-only
# and denormalises the phone and country, so the money record survives an account
# being purged (**B12**, **B17**, **B19**).
# --------------------------------------------------------------------------


class Buyer(Base):
    """A buying platform. Configuration, not code (**D17**)."""

    __tablename__ = "buyers"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(40), unique=True)
    display_name: Mapped[str] = mapped_column(String(120))
    short_name: Mapped[str | None] = mapped_column(String(40))
    """The buyer's name where there is no room for `display_name`.

    Inventory's *Best buyer* sits under a price in a hundred-pixel column, on every row, and
    `TG-LioN | API` truncates there. ``NULL`` means *use the display name*, so a buyer added
    later reads correctly without anyone remembering this exists."""
    bot_handle: Mapped[str] = mapped_column(String(80))
    peer_id: Mapped[int | None] = mapped_column(BigInteger)
    """The pinned identity. A handle is not one (**B13**, **N1**)."""
    peer_pinned_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    transport: Mapped[Transport] = mapped_column(
        _enum(Transport, "transport"), default=Transport.BOT_CHAT
    )
    commands: Mapped[dict] = mapped_column(JSON, default=dict)
    dialogue: Mapped[list | None] = mapped_column(JSON)
    rules_version: Mapped[str | None] = mapped_column(String(64))

    expects_otp: Mapped[bool] = mapped_column(Boolean, default=False)
    """**Descriptive only — the dialogue decides.** Whether a login code is read and handed
    over is `{"step": "read_otp"}` in :attr:`dialogue`, and nothing in the application reads
    this column. It is kept because it says, in one field, something an operator reading the
    buyers table wants to know; :func:`app.server.services.buyers.seed_buyers` derives it
    from the dialogue so the two cannot disagree. Setting it by hand changes no behaviour.

    It disagreed for months: TG-Lion carried ``expects_otp = False`` beside a dialogue whose
    fourth step reads an OTP (**§76**)."""
    requires_2fa_password: Mapped[bool] = mapped_column(Boolean, default=False)
    requires_sign_out: Mapped[bool] = mapped_column(Boolean, default=False)
    """TG GET will not credit while our own session is live (**B7b**, **N16**)."""
    signout_on_duplicate: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_automated_settlement: Mapped[bool] = mapped_column(Boolean, default=True)
    """0 for the mini-app buyer until its API is observed rather than guessed (**D20**)."""

    verification_seconds: Mapped[int | None] = mapped_column(Integer)
    code_attempts: Mapped[int] = mapped_column(Integer, default=3)
    code_wait_seconds: Mapped[int] = mapped_column(Integer, default=40)

    active: Mapped[bool] = mapped_column(Boolean, default=False)
    live_runs_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    """Earned by a reviewed dry run, never defaulted (**C1**)."""

    # ``Float`` by name: ``f53706c77f04`` created the column as FLOAT, and SQLAlchemy 2.1 maps a
    # bare ``float`` annotation to ``Double`` (2.0 mapped it to ``Float``), which read as drift the
    # moment the pins moved. The type the migration wrote is the type the model declares.
    sold_rate: Mapped[float | None] = mapped_column(Float)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)


class SellerAccount(Base):
    """One of the operator\'s own accounts. Never inventory, never sold (**B28**, **D19**).

    The columns mirror what ``accounts`` already carries (photo, chat counts, last error,
    cooldown) so the two are read the same way. State stays *derived* from
    ``authorized × active × last_error × cooldown_until`` rather than duplicated into a status
    column — two sources of truth for one fact is how the *3 connected / 2 connected* split
    happened in the first place.
    """

    __tablename__ = "seller_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), unique=True)
    telegram_user_id: Mapped[int | None] = mapped_column(BigInteger)
    username: Mapped[str] = mapped_column(String(255), default="")
    label: Mapped[str] = mapped_column(String(80), default="")
    authorized: Mapped[bool] = mapped_column(Boolean, default=False)
    session_path: Mapped[str | None] = mapped_column(Text)
    last_check_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    role: Mapped[SellerRole] = mapped_column(
        _enum(SellerRole, "seller_role"), default=SellerRole.BOTH
    )
    """Prices · offers · both. Lets a second connected account be failover or load-spreading
    rather than decoration — nothing read it back before this."""

    has_photo: Mapped[bool] = mapped_column(Boolean, default=False)
    photo_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When the profile photo was last fetched. ``has_photo=0`` with a ``photo_at`` set means
    we looked and there is none; both null means nobody has looked — same as ``accounts``."""

    dialogs: Mapped[dict | None] = mapped_column(JSON, default=dict)
    """Chat counts by kind, from the last health snapshot — the account's face and shape
    without signing in by hand. Nullable, as ``e8b41c9d3a72`` and ``5f1a2c9d6e40`` made both
    columns: a row from before them holds NULL, and every reader says ``or {}``."""
    dialogs_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    last_error: Mapped[str | None] = mapped_column(Text)
    """The most recent health-check failure, sanitised. Cleared when it next answers."""
    cooldown_until: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """A flood wait defers the next check to here rather than hammering (**V5** — every
    account shares one api_id, so flood behaviour is a shared resource)."""

    history_synced_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When this account's buyer conversations and price-channel posts were last put on
    record (``buyer_messages`` / ``buyer_channel_posts``). Null means never — the first sync
    does it, then the six-hourly top-up."""

    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    """The account the app speaks through when nothing else is named.

    There has always been a default; it was just never a choice. ``sellers_for`` ordered by
    ``created_at`` and every caller took the first row, so the *oldest* connected account won
    — silently, on the screen that stands between the operator and an irreversible action.
    §127 made the sell dialog *say* which one it had picked; this makes it something the
    operator picks.

    **Ordering, not filtering.** The default sorts first and nothing else changes: an account
    that is paused, unauthorised or in a flood-wait is still excluded by the same rules, and
    the others still follow it as failover. A default that cannot answer must not stop the
    app working — it only decides who is asked first.

    At most one row is true, enforced by :func:`services.sellers.set_default` in one
    transaction. It is a column rather than a settings row so that deleting the account takes
    its default with it; a stored phone number would outlive the account it names.
    """

    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class SellRun(Base):
    __tablename__ = "sell_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("buyers.id", ondelete="RESTRICT"), index=True)
    seller_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("seller_accounts.id", ondelete="SET NULL")
    )
    state: Mapped[RunState] = mapped_column(
        _enum(RunState, "run_state"), default=RunState.QUEUED, index=True
    )
    dry_run: Mapped[bool] = mapped_column(Boolean)
    """No default: a run\'s dry/live nature is always explicit (**C1**)."""
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    confirm_token_hash: Mapped[str | None] = mapped_column(String(64))
    routing_reason: Mapped[dict | None] = mapped_column(JSON)
    expected_revenue_cents: Mapped[int | None] = mapped_column(Integer)
    candidate_count: Mapped[int] = mapped_column(Integer, default=0)
    offered: Mapped[int] = mapped_column(Integer, default=0)
    sold: Mapped[int] = mapped_column(Integer, default=0)
    duplicate: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    unknown: Mapped[int] = mapped_column(Integer, default=0)
    earned_cents: Mapped[int] = mapped_column(Integer, default=0)
    stop_reason: Mapped[str | None] = mapped_column(String(40))
    rules_version: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    parent_run_id: Mapped[int | None] = mapped_column(Integer)


class Offer(Base):
    """One attempt to sell one account to one buyer."""

    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("sell_runs.id", ondelete="SET NULL"), index=True
    )
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL"), index=True
    )
    account_phone: Mapped[str] = mapped_column(String(20), index=True)
    """Kept even when the account row is gone — a legacy ledger row may have no account."""
    buyer_id: Mapped[int] = mapped_column(ForeignKey("buyers.id", ondelete="RESTRICT"), index=True)
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)

    state: Mapped[OfferState] = mapped_column(
        _enum(OfferState, "offer_state"), default=OfferState.QUEUED
    )
    verdict: Mapped[Verdict | None] = mapped_column(_enum(Verdict, "verdict"), index=True)
    stage: Mapped[OfferStage | None] = mapped_column(_enum(OfferStage, "offer_stage"))
    """Where this offer is **right now**, inside the buyer's own sequence — written as the
    dialogue walks the script, so a run can be watched rather than guessed at.

    ``state`` is the coarse lifecycle the ledger keeps; this is the live position within it, and
    it is what distinguishes *submitted the number* from *the buyer asked for the code* from
    *the buyer is holding it*. Those are different facts and one column cannot carry them, which
    is why they are separate: ``stage`` (live position) · ``state`` (lifecycle) · ``verdict``
    (the buyer's answer) · ``handover_ack_at``/``signed_out`` (what happened to the credential),
    with the sale's own ``verified_at``/``blocked_at`` carrying the money.
    See :class:`~...domain.states.OfferStage`."""
    stage_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When the stage last moved — what the live console counts *elapsed* from."""
    rules_version: Mapped[str | None] = mapped_column(String(64))
    matched_marker_id: Mapped[int | None] = mapped_column(Integer)

    quoted_price_cents: Mapped[int | None] = mapped_column(Integer)
    """What the buyer promised at receipt. TG GET quotes here and credits later (**B12b**)."""
    price_cents: Mapped[int | None] = mapped_column(Integer)
    price_source: Mapped[str | None] = mapped_column(String(16))
    listed_price_cents: Mapped[int | None] = mapped_column(Integer)
    """What this buyer listed for the number's country when the offer began — the price the
    operator was shown — written at pre-flight (**D141**). TG GET and TG-LioN ask for the login
    code before they quote anything, and any positive receipt is accepted, so this is the one
    figure a low receipt can be measured against. ``NULL``: the buyer listed none then, or the
    offer predates the column. Never a sale's price (**B26**)."""

    dry_run: Mapped[bool] = mapped_column(Boolean, default=True)
    proxy_id: Mapped[int | None] = mapped_column(Integer)
    seller_account_id: Mapped[int | None] = mapped_column(Integer)
    otp_attempts: Mapped[int] = mapped_column(Integer, default=0)
    otp_received: Mapped[bool] = mapped_column(Boolean, default=False)
    sign_out_required: Mapped[bool] = mapped_column(Boolean, default=False)
    handover_ack_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When the buyer acknowledged **this** number back to us — its own
    ``Account received … Price ( … )`` message, naming the phone.

    This is the fact that lets a sign-out happen before the money is confirmed, and it is
    deliberately a fact rather than a verdict: no marker sets it, and no classification can.
    A buyer that will not credit while our session is live is owed the sign-out from this
    moment, and the receipt is the only proof we have that it is holding the account."""
    signed_out: Mapped[bool] = mapped_column(Boolean, default=False)
    sessions_ended: Mapped[int | None] = mapped_column(Integer)
    """How many other devices were signed out of the account right before this hand-over
    (**D57**). ``0`` is an account that was already ours alone; ``NULL`` is an offer made
    before the step existed, or one the policy skipped it for."""
    archive_manifest: Mapped[dict | None] = mapped_column(JSON)

    error_code: Mapped[str | None] = mapped_column(String(60))
    error_detail: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="app")
    reviewed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    queued_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    replied_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    settled_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    verification_deadline_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    hub_reported_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When this spent offer was reported to the hub so other team computers avoid duplicates."""

    __table_args__ = (
        Index("ix_offers_account_buyer", "account_phone", "buyer_id"),
        Index("ix_offers_review", "verdict", "reviewed_at"),
    )


class Transcript(Base):
    """The evidence behind a verdict and a price."""

    __tablename__ = "transcripts"

    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey("offers.id", ondelete="CASCADE"), unique=True)
    messages: Mapped[list] = mapped_column(JSON, default=list)
    raw_reply: Mapped[str | None] = mapped_column(Text)
    captured_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Sale(Base):
    """Append-only money. The repository exposes no update but verification."""

    __tablename__ = "sales"

    __table_args__ = (
        Index("uq_sales_buyer_account_phone", "buyer_id", "account_phone", unique=True),
    )
    """One number, one sale, per buyer. ``_find_sale`` always assumed this and nothing
    enforced it; two rows for one pair left a credit finalising the older and the newer
    pending for ever (migration ``b8d4f6a20c37``)."""

    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int | None] = mapped_column(
        ForeignKey("offers.id", ondelete="SET NULL"), unique=True
    )
    buyer_id: Mapped[int] = mapped_column(ForeignKey("buyers.id", ondelete="RESTRICT"), index=True)
    account_phone: Mapped[str] = mapped_column(String(20), index=True)
    account_country_iso: Mapped[str | None] = mapped_column(String(2))
    price_cents: Mapped[int] = mapped_column(Integer)
    quoted_price_cents: Mapped[int | None] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    price_source: Mapped[str] = mapped_column(String(16), default="bot_field")
    raw_price_line: Mapped[str | None] = mapped_column(Text)
    sold_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    verification_deadline_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    verified_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    rejected_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    blocked_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """The buyer would not verify while our session was still live — TG GET's "you have an
    active session you haven't logged out from. Please wait 24 hours". Set from
    reconciliation, cleared when the sale verifies. A blocked sale is pending on *our*
    sign-out, not on the buyer's clock, so the Sales page names it rather than counting down
    to a deadline that cannot arrive until the account is signed out."""
    source: Mapped[str] = mapped_column(String(20), default="app")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class SaleAdjustment(Base):
    """Corrections are new rows. History stays truthful (**B19**)."""

    __tablename__ = "sale_adjustments"

    id: Mapped[int] = mapped_column(primary_key=True)
    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id", ondelete="CASCADE"), index=True)
    delta_cents: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(80), default="operator")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class BuyerBalanceRow(Base):
    """The buyer\'s own books, mirrored. Never authoritative for ours (**D24**)."""

    __tablename__ = "buyer_balances"

    id: Mapped[int] = mapped_column(primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("buyers.id", ondelete="CASCADE"), index=True)
    seller_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("seller_accounts.id", ondelete="SET NULL"), index=True
    )
    """Which connected account these books were read through. A buyer keeps a separate account
    per operator Telegram, so the Buyers card shows the one the operator selected. Null means the
    row predates per-account tracking."""
    account_id: Mapped[int | None] = mapped_column(Integer)
    """The buyer's own account number for us — TG GET's ``ID``, TG-Lion's ``Account ID``. It is
    the buyer's identifier, never ours, and it is what the operator quotes in a support chat."""
    balance_cents: Mapped[int | None] = mapped_column(Integer)
    pending_cents: Mapped[int | None] = mapped_column(Integer)
    income_cents: Mapped[int | None] = mapped_column(Integer)
    sold_count: Mapped[int | None] = mapped_column(Integer)
    unverified_count: Mapped[int | None] = mapped_column(Integer)
    rank: Mapped[str | None] = mapped_column(String(24))
    source: Mapped[str] = mapped_column(String(20), default="chat")
    raw: Mapped[str | None] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)


# --------------------------------------------------------------------------
# P2: markers, prices and capacity.
#
# Markers are retired, never edited, so `rules_version` is stable and every offer can
# be traced to the rules that judged it (**N4**). Prices rank buyers and never set a
# recorded sale price (**B26**).
# --------------------------------------------------------------------------


class BuyerMarker(Base):
    __tablename__ = "buyer_markers"

    id: Mapped[int] = mapped_column(primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("buyers.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    """duplicate · blocked · needs_2fa · country_full · failed · rejected · sold"""
    pattern: Mapped[str] = mapped_column(Text)
    is_regex: Mapped[bool] = mapped_column(Boolean, default=False)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    """Orders patterns *within* a kind. The kind order itself is fixed in code (**B10**)."""
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(20), default="operator")
    created_by: Mapped[str] = mapped_column(String(80), default="operator")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    retired_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    __table_args__ = (Index("ix_markers_live", "buyer_id", "retired_at"),)


class BuyerCountryPrice(Base):
    __tablename__ = "buyer_country_prices"

    buyer_id: Mapped[int] = mapped_column(
        ForeignKey("buyers.id", ondelete="CASCADE"), primary_key=True
    )
    country_iso: Mapped[str] = mapped_column(String(2), primary_key=True)
    price_cents: Mapped[int] = mapped_column(Integer)
    dial_code: Mapped[str | None] = mapped_column(String(8))
    required_prefix: Mapped[str | None] = mapped_column(String(8))
    """What this buyer will actually accept for the country, when it says — and it is **not
    always the dial code**. A mini-app buyer publishes ``require_phone_prefix`` on every
    order: Kazakhstan sits under ``+7`` and takes only ``+77``. NULL means the buyer
    publishes no rule (every chat buyer, every channel post), and the pre-flight then has
    nothing to check. Migration ``d1a94e6c7b28``."""
    capacity: Mapped[str] = mapped_column(String(10), default="unknown")
    """TG-Lion publishes `→ Full` inline, so a closed country is known before an offer
    is spent (**B27**)."""
    qty_wanted: Mapped[int | None] = mapped_column(Integer)
    """How many the buyer still wants, when published. NULL means not published, which is
    a different fact from zero."""
    source: Mapped[str] = mapped_column(String(16), default="command")
    raw_line: Mapped[str | None] = mapped_column(Text)
    observed_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    delisted_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When the buyer last published a full list that no longer carried this country.

    Not buying is a different fact from paying less, and it is not the same as a stale
    price either. TG GET dropped CU, FJ and GB between SESSION.md §15 and §24 — 13 of the
    operator's accounts — and the old rows would otherwise keep routing to it at prices it
    has stopped honouring. The row is kept rather than deleted so the history stays
    truthful (**B19**); ``NULL`` means currently listed.
    """


class PriceFeedHealth(Base):
    """How a buyer's *asked* price feed is doing — the thing a quiet ``/cap`` hides (**review P2**).

    The stale-price notice reads the newest price of *any* source, and a price *channel* is
    stamped on every pass, so a dead ``/cap`` or ``/list`` behind a live channel never trips it:
    BOT - STAR's ``/cap`` returned nothing readable from 5 to 9 Nov 2026 while its channel kept
    the feed looking fresh, and nothing on the bell said so.

    One row per buyer and asked source records the pass just run — how many prices it read, and
    when it last read any — so a feed that is *being asked and has stopped answering* can be told
    from one that is simply quiet because nothing changed. ``best_count`` is the largest list ever
    read from the source: the "212" in *"0 of 212 since 05 Nov"*. Migration ``c3e7a1f45b92``.
    """

    __tablename__ = "price_feed_health"

    buyer_id: Mapped[int] = mapped_column(
        ForeignKey("buyers.id", ondelete="CASCADE"), primary_key=True
    )
    source: Mapped[str] = mapped_column(String(16), primary_key=True)
    """The feed we *ask*: ``command`` (a bot's ``/cap`` or ``/list``). A channel is passive — a
    quiet channel is *no new post*, a different fact — so it is not tracked here."""
    last_checked_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    """The last pass that asked this feed, answered or not. A feed only trips the bell while it
    is being asked — an unconfigured or removed command goes silent here and raises nothing."""
    last_ok_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """The last pass that read at least one price. NULL until the first one — the *since* date."""
    last_parsed: Mapped[int] = mapped_column(Integer, default=0)
    """Prices read on the most recent pass. Zero while ``best_count`` is not is the alarm."""
    best_count: Mapped[int] = mapped_column(Integer, default=0)
    """The largest list ever read from this feed — what a sudden zero is measured against."""


class BuyerPriceHistory(Base):
    __tablename__ = "buyer_price_history"

    __table_args__ = (Index("ix_price_history_key_time", "buyer_id", "country_iso", "seen_at"),)
    """Every query here filters a buyer, usually a country, and orders by time.
    Migration ``d2f8b6c41e93``."""

    id: Mapped[int] = mapped_column(primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("buyers.id", ondelete="CASCADE"), index=True)
    country_iso: Mapped[str] = mapped_column(String(2), index=True)
    price_cents: Mapped[int] = mapped_column(Integer)
    capacity: Mapped[str] = mapped_column(String(10), default="unknown")
    qty_wanted: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(16), default="command")
    seen_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)


class BuyerChannel(Base):
    """A price feed, pinned by channel id.

    The link supplied for one buyer turned out to be a competitor's (**C10**), so a feed is
    attached by resolved id and never by a pasted URL (**D22**).
    """

    __tablename__ = "buyer_channels"

    id: Mapped[int] = mapped_column(primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("buyers.id", ondelete="CASCADE"), index=True)
    channel_peer_id: Mapped[int | None] = mapped_column(BigInteger)
    title: Mapped[str] = mapped_column(String(160), default="")
    invite_or_handle: Mapped[str] = mapped_column(String(160), default="")
    format_key: Mapped[str] = mapped_column(String(24), default="auto")
    joined: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_post_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_parsed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_error: Mapped[str | None] = mapped_column(Text)
    """Why the last read failed, in the app's own words. Kept so a screen can say *why* a feed
    is quiet rather than merely that it is."""
    retry_after_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When this channel is worth dialling again. A channel the account has been removed from
    raised the same error every sixty seconds with nothing to back off against -- and when the
    entity is not cached that path calls ``get_dialogs(500)``, which is how flood waits are
    earned. Both columns clear on the first successful read, so a recovered channel retires its
    own notice."""


# --------------------------------------------------------------------------
# The buyer record: what a buyer's bot said to a connected account, and what its price
# channel posted — kept, post by post, with the real dates.
#
# This is the one deliberate exception to the no-stored-content rule, and it is scoped to
# the two counterparties the business runs on: a *buyer's bot* (a receipt, a verdict, a
# price list) and a buyer's *price channel* (a public feed). Never a person, never a group,
# never an inventory account's chats — those stay metadata-only in `account_conversations`.
# Asked for by the operator on 2026-08-29: "take the previous 90 days ... and store it as a
# record or history". Ninety days on connect, topped up every six hours (**D39**).
# --------------------------------------------------------------------------


class BuyerMessage(Base):
    """One message between a connected account and a buyer's bot, on record."""

    __tablename__ = "buyer_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("buyers.id", ondelete="CASCADE"), index=True)
    seller_account_id: Mapped[int] = mapped_column(
        ForeignKey("seller_accounts.id", ondelete="CASCADE"), index=True
    )
    """The connected account the conversation belongs to. A buyer keeps a separate chat with
    each of the operator's accounts, so the same receipt is never shared between two."""
    peer_id: Mapped[int] = mapped_column(BigInteger)
    message_id: Mapped[int] = mapped_column(BigInteger)
    """Telegram's own id inside that chat — with ``seller_account_id`` and ``peer_id`` it is
    the natural key, which is what makes a re-read store nothing twice."""
    sent_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    outgoing: Mapped[bool] = mapped_column(Boolean, default=False)
    text: Mapped[str] = mapped_column(Text, default="")
    buttons: Mapped[list | None] = mapped_column(JSON)
    """The inline-button labels this message carried, in the order they were drawn.

    BOT - STAR states its offer nowhere else: the receipt names the number and the *button*
    names the money (``You will get 0.32$``). ``NULL`` and ``[]`` are different facts here —
    null is *stored before this column existed, never looked at*, and empty is *looked at, and
    it carried none*. ``store_buyer_messages`` uses that difference to re-annotate only the
    rows a re-read genuinely adds something to."""
    event_kind: Mapped[str | None] = mapped_column(String(24))
    """What the message *is*, read by ``domain/buyer_messages.parse_event`` at storage time:
    ``sold`` · ``received`` · ``rejected`` · ``blocked`` · ``frozen`` · ``full`` ·
    ``duplicate`` · ``secret_required`` · ``code_requested`` · ``balance``, or null for
    anything else."""
    event_phone: Mapped[str | None] = mapped_column(String(20))
    price_cents: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    reconciled_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When reconciliation applied this message to the books. Null means never.

    This replaces a per-buyer cursor in ``settings`` holding the last ``buyer_messages.id``
    read, and the reason is what that cursor did on 2026-09-03: the previous Telegram account
    was deleted, its messages cascaded away, SQLite reused the id space, and the surviving
    cursor was left pointing **six thousand rows past the end of the table**. ``id > 9065``
    against a table whose highest id was 2,927 matched nothing, for every buyer, for ever —
    so eleven credits, three refusals and 130 unbooked sales sat on record and unread while
    the Sales page reported them pending.

    A cursor is a fact about our reading; this is a fact about the message. It cannot point
    past the end of anything, it survives a re-sync, and a message that comes back after a
    deletion is simply unapplied again — which is the behaviour that was wanted all along.
    """

    __table_args__ = (
        UniqueConstraint(
            "seller_account_id",
            "peer_id",
            "message_id",
            name="uq_buyer_messages_seller_peer_message",
        ),
        Index("ix_buyer_messages_buyer_sent", "buyer_id", "sent_at"),
        #: *Which buyer has this number?* (``ledger.sold_before``), asked before every dial.
        Index(
            "ix_buyer_messages_event_phone",
            "event_phone",
            sqlite_where=sql_text("event_phone IS NOT NULL"),
        ),
        #: The reconciler's own query: unapplied, classified, for one buyer.
        Index("ix_buyer_messages_unreconciled", "buyer_id", "reconciled_at"),
        #: …and the same question as it is really asked: *classified* and unapplied. The index
        #: above cannot answer it cheaply, because a message with nothing in it to apply is
        #: never marked applied — so "unapplied" is most of the table, for ever. This one holds
        #: only the rows that are work to do, which is a handful however long the app has run:
        #: the live stream counts them every two seconds for every open tab (review W5).
        Index(
            "ix_buyer_messages_to_apply",
            "buyer_id",
            "event_kind",
            sqlite_where=sql_text("reconciled_at IS NULL AND event_kind IS NOT NULL"),
        ),
    )


class BuyerChannelPost(Base):
    """One post in a buyer's price channel, kept as it was read."""

    __tablename__ = "buyer_channel_posts"

    id: Mapped[int] = mapped_column(primary_key=True)
    channel_id: Mapped[int] = mapped_column(
        ForeignKey("buyer_channels.id", ondelete="CASCADE"), index=True
    )
    buyer_id: Mapped[int] = mapped_column(ForeignKey("buyers.id", ondelete="CASCADE"), index=True)
    seller_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("seller_accounts.id", ondelete="SET NULL"), index=True
    )
    """Which connected account read it. A channel is one feed however many accounts follow
    it, so the post is stored once and this only says who happened to fetch it."""
    message_id: Mapped[int] = mapped_column(BigInteger)
    posted_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    text: Mapped[str] = mapped_column(Text, default="")
    quotes: Mapped[list] = mapped_column(JSON, default=list)
    """The prices the post carried, parsed once at storage time —
    ``[{country_iso, dial_code, price_cents, capacity, qty_wanted}]``. Empty for an
    announcement, a payout notice or a gift post."""
    quote_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    __table_args__ = (
        UniqueConstraint("channel_id", "message_id", name="uq_buyer_channel_posts_channel_message"),
    )


class CountryCapacity(Base):
    """ "That country is full" outlives the run that discovered it (**B11**).

    **Two facts share this row, and they are independent.** The buyer publishes *Full* and
    takes it back a day later; the operator shuts a country for a buyer and only the operator
    reopens it. §242 gave the second one a `closed_by` and left both writing the *same* three
    columns, so either could destroy the other: *Don't offer* on a buyer's own self-healing
    Full made it permanent, and *Offer again* deleted the buyer's Full outright while their
    list still published it — after which runs walked numbers into a full country until the
    next sync happened to re-create the row.

    So the columns are split by hand: :attr:`last_full_at` and :attr:`reopen_after_at` and
    :attr:`note` are the **buyer's** fact, written only by the price sync and by a run that
    was told the country is full; :attr:`closed_by`, :attr:`closed_at` and
    :attr:`closed_note` are the **operator's**. Either may stand alone, both may stand at
    once, and a row exists while at least one of them does.
    """

    __tablename__ = "country_capacity"

    buyer_id: Mapped[int] = mapped_column(
        ForeignKey("buyers.id", ondelete="CASCADE"), primary_key=True
    )
    country_iso: Mapped[str] = mapped_column(String(2), primary_key=True)
    last_full_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When the **buyer** last said this country is full. ``NULL`` when they never have and
    the row exists only because the operator shut the country.

    **No column default.** It had ``default=utcnow``, which SQLAlchemy applies to a value that
    is ``None`` at insert — so an operator's close, which passes ``None`` on purpose, got a
    date anyway and the row read as a Full the buyer never published. Every writer states it,
    so there is nothing for a default to do."""
    reopen_after_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When the buyer's *Full* lapses. ``NULL`` alongside a :attr:`last_full_at` means it
    stands until a list says otherwise."""
    note: Mapped[str | None] = mapped_column(Text)
    """Why the **buyer's** side of this row is here — *published as Full in the price list*,
    *buyer reported the country full during a run*. Never the operator's words."""
    closed_by: Mapped[str | None] = mapped_column(String(24))
    """Who shut it. ``None`` means nobody did and only the buyer's *Full* (if any) stands;
    :attr:`OPERATOR` is the operator's hand, which the sync leaves alone (§242)."""
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When the operator shut it. Kept apart from :attr:`last_full_at` so that closing a
    country does not overwrite the date the buyer last published it full."""
    closed_note: Mapped[str | None] = mapped_column(Text)
    """The operator's own words for the close, beside — not over — the buyer's :attr:`note`."""

    OPERATOR = "operator"
    """The one value ``closed_by`` takes today. Every reader already treats a row with no
    ``reopen_after_at`` as closed until further notice; this says *whose* further notice."""

    @property
    def operator_closed(self) -> bool:
        """Has the operator shut this country for this buyer? Only they can lift it."""
        return self.closed_by is not None

    def buyer_full(self, now: datetime) -> bool:
        """Is the **buyer's** own *Full* standing right now?

        A ``last_full_at`` with no ``reopen_after_at`` is a Full that stands until a list says
        open — the shape every row carried before the columns were split, so a legacy row
        reads exactly as it did.
        """
        if self.last_full_at is None:
            return False
        return self.reopen_after_at is None or self.reopen_after_at > now

    def shut(self, now: datetime) -> bool:
        """Will this country be offered to this buyer right now? ``True`` means no."""
        return self.operator_closed or self.buyer_full(now)


class PriceAlert(Base):
    """A payout cut, a country vanishing, or a line we could not read."""

    __tablename__ = "price_alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("buyers.id", ondelete="CASCADE"), index=True)
    country_iso: Mapped[str | None] = mapped_column(String(2))
    code: Mapped[str] = mapped_column(String(24))
    detail: Mapped[str] = mapped_column(Text)
    from_cents: Mapped[int | None] = mapped_column(Integer)
    to_cents: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


# --------------------------------------------------------------------------
# Conversation classification scan.
#
# A *separate* background workflow from import: an import must never fail because a
# conversation scan fails. No message bodies or message content are stored here — only
# counts and per-conversation metadata (type, title, username, pins/archive, activity).
# --------------------------------------------------------------------------


class ConversationScan(Base):
    """One classification pass over one account's dialogs.

    Counts are the deliverable; the per-conversation rows below are optional detail that a
    scan may or may not be asked to keep. The status enum is a CHECK constraint like every
    other enum in this database.
    """

    __tablename__ = "conversation_scans"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    seller_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("seller_accounts.id", ondelete="CASCADE"), index=True
    )
    """Exactly one of ``account_id`` / ``seller_account_id`` is set (CHECK below). The same
    classification pipeline serves an inventory account and one of the operator's own — the
    alternative, a parallel ``seller_conversations`` table, is the duplicate system the rules
    forbid, and the cost of the polymorphic owner is one CHECK constraint."""
    status: Mapped[ConversationScanStatus] = mapped_column(
        _enum(ConversationScanStatus, "conversation_scan_status"),
        default=ConversationScanStatus.PENDING,
        index=True,
    )
    total_conversations: Mapped[int] = mapped_column(Integer, default=0)
    person_count: Mapped[int] = mapped_column(Integer, default=0)
    bot_count: Mapped[int] = mapped_column(Integer, default=0)
    group_count: Mapped[int] = mapped_column(Integer, default=0)
    supergroup_count: Mapped[int] = mapped_column(Integer, default=0)
    channel_count: Mapped[int] = mapped_column(Integer, default=0)
    unknown_count: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)

    conversations: Mapped[list[AccountConversation]] = relationship(
        back_populates="scan", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_conversation_scans_account_started", "account_id", "started_at"),
        Index("ix_conversation_scans_seller_started", "seller_account_id", "started_at"),
        CheckConstraint(
            "(account_id IS NOT NULL) + (seller_account_id IS NOT NULL) = 1",
            name="ck_conversation_scans_one_owner",
        ),
    )


class AccountConversation(Base):
    """One conversation's metadata, classified.

    Deliberately *not* message content: no bodies, no transcripts, no media. The columns
    are what a classifier and an operator need to see what an account's dialogs are made
    of, nothing more.
    """

    __tablename__ = "account_conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    seller_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("seller_accounts.id", ondelete="CASCADE"), index=True
    )
    """Exactly one of ``account_id`` / ``seller_account_id`` is set (CHECK below)."""
    scan_id: Mapped[int] = mapped_column(
        ForeignKey("conversation_scans.id", ondelete="CASCADE"), index=True
    )
    external_conversation_id: Mapped[int | None] = mapped_column(BigInteger)
    conversation_type: Mapped[ConversationType] = mapped_column(
        _enum(ConversationType, "conversation_type"), index=True
    )
    title: Mapped[str] = mapped_column(String(255), default="")
    username: Mapped[str] = mapped_column(String(255), default="")
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    last_activity_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    member_count: Mapped[int | None] = mapped_column(Integer)
    """Groups and channels only. A size, never a membership list."""
    unread_count: Mapped[int | None] = mapped_column(Integer)
    """At scan time. A count of what is waiting, never what it says."""
    details: Mapped[dict | None] = mapped_column(JSON)
    """The rest of what the scan read — names, standing flags, shape, presence, the dialog's
    own state — as one record keyed like ``DialogDetails``, plus ``verified``. Null for rows
    stored before the scan kept it; a rescan fills it in. Still never message content."""
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)

    scan: Mapped[ConversationScan] = relationship(back_populates="conversations")

    __table_args__ = (
        Index("ix_account_conversations_seller_type", "seller_account_id", "conversation_type"),
        CheckConstraint(
            "(account_id IS NOT NULL) + (seller_account_id IS NOT NULL) = 1",
            name="ck_account_conversations_one_owner",
        ),
    )


# --------------------------------------------------------------------------
# Background synchronisation, made observable.
#
# Every scheduled or on-demand pass — a seller health check, an hourly price pull, a seller
# conversation scan — writes one row here: what it found, what it changed, and what failed.
# That is what makes a background pass retryable and auditable from a screen instead of from
# the log. The brief's §10/§11, verbatim.
# --------------------------------------------------------------------------


class SyncRun(Base):
    """One synchronisation pass over one target, with its counts and its outcome."""

    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    """``seller_health`` · ``price_sync`` · ``seller_conversations``. A plain string, not a
    CHECK enum: this is an observability log and its vocabulary will grow."""
    target_type: Mapped[str] = mapped_column(String(20), default="")
    """``seller`` · ``account`` · ``buyer`` · ``all`` — what ``target_id`` points at."""
    target_id: Mapped[str | None] = mapped_column(String(64))
    """The phone, id or key the pass ran over. Null for an all-targets pass."""

    status: Mapped[SyncRunStatus] = mapped_column(
        _enum(SyncRunStatus, "sync_run_status"), default=SyncRunStatus.RUNNING, index=True
    )
    started_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    duration_ms: Mapped[int | None] = mapped_column(Integer)

    discovered: Mapped[int] = mapped_column(Integer, default=0)
    processed: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)

    error: Mapped[str | None] = mapped_column(Text)
    next_run_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When the next pass of this kind is due — what the card's *next in 13 min* reads."""
    task_id: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (Index("ix_sync_runs_target", "target_type", "target_id", "started_at"),)


# --------------------------------------------------------------------------
# People: who is signed in, what they may do, and every time they tried.
#
# The vault passphrase was the whole of authentication until 2026-09-05 — one secret, one
# anonymous "operator". These four tables put a *person* behind the session. The passphrase
# keeps its one real job, unwrapping the data key, and stops being an identity (**D55**).
# --------------------------------------------------------------------------


class User(Base):
    """One person with a sign-in. Never a Telegram account — those are `seller_accounts`."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(32))
    username_key: Mapped[str] = mapped_column(String(48), unique=True)
    """``username`` lower-cased — the column the UNIQUE constraint and every lookup use, so
    ``Rakib`` and ``rakib`` are one person. A soft-deleted row's key is suffixed with its id
    (``rakib#3``) to free the name; ``username`` itself is left as it was written."""
    email: Mapped[str] = mapped_column(String(254))
    email_key: Mapped[str] = mapped_column(String(270), unique=True)
    phone: Mapped[str] = mapped_column(String(20), default="")
    """E.164 with the ``+`` — a person's contact number, not stock. Never masked: it is
    theirs, shown to them and to whoever manages them."""
    full_name: Mapped[str] = mapped_column(String(120), default="")
    team: Mapped[str | None] = mapped_column(String(60))
    """A label — *night shift*, *Dhaka office* — and nothing more (**D60**). It carries no
    permission and scopes nothing; it says what a person is called on the Users page. The
    `teams` and `team_members` tables it replaced said the same thing with two tables, a
    page and seven routes."""
    password_hash: Mapped[str] = mapped_column(String(255))
    """argon2id, via ``services/passwords``. Never plaintext, and no response model carries
    it — ``TestRedaction`` walks the real OpenAPI document."""
    role: Mapped[UserRole] = mapped_column(
        _enum(UserRole, "user_role"), default=UserRole.MEMBER, index=True
    )
    extra_permissions: Mapped[list] = mapped_column(JSON, default=list)
    """Named grants beyond the role — ``["sell.run"]`` lets a member start runs. An allow-list
    of keys from ``services/permissions.PERMISSIONS``; unknown keys are refused at the edge."""
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    """Set by a reset or a first sign-in with a temporary password. Until it is cleared the
    person can reach nothing but their own account page."""
    screen_pin_hash: Mapped[str | None] = mapped_column(String(255))
    """argon2id over this person's screen-lock PIN, or NULL for nobody who has set one.

    It gates the *screen*, never the vault (**D80**): the process keeps the data key while a
    session is locked, exactly as a desktop lock leaves an already-decrypted disk alone. Four
    digits wrapping the key would be an offline brute force in seconds."""
    screen_pin_set_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    twofa_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    """This person's sealed TOTP secret and recovery-code hashes, or NULL. Sealed with the
    vault key under AAD ``users:twofa:<id>`` — the installation-wide ``settings.twofa`` row it
    replaces moves here when the first owner claims the installation."""
    avatar_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When a picture was last uploaded. The file lives in ``data/avatars/<id>``; NULL means
    initials are drawn instead."""
    login_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    first_login_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_login_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_login_ip: Mapped[str | None] = mapped_column(String(64))
    last_failed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    locked_until: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """A brute-force lockout that survives a restart. Attempts inside the window are refused
    without the password being checked and are written down as ``locked``."""
    password_changed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    center_linked_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When this person first signed in here through Saba Center (**D115**). NULL for an
    account from before the gateway, which no longer signs in at all."""
    center_contact_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """The last time Saba Center answered for this person: a sign-in, a refresh, a *may they
    still?* Seven days after it, a sign-in without the gateway is refused."""
    center_refresh_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    """The gateway's refresh token for this PC's session, sealed with the vault key under AAD
    ``users:center_refresh:<id>``. Spent and replaced at every refresh; NULL once signed out."""
    website_account_id: Mapped[str | None] = mapped_column(String(36))
    """This person's Saba MoBeLa account id, as the website last said it at a sign-in or a
    check (**D254**): shown on My account, where the owner asked to see it. Not a secret and
    not an authority -- nothing here is decided on it. NULL until the website sends it."""
    created_by: Mapped[int | None] = mapped_column(Integer)
    """The user who created this one; NULL for the owner who claimed the installation."""
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    """Soft deletion. The row stays because audit rows and login history name it."""


class LoginEvent(Base):
    """One sign-in attempt, whatever came of it. Append-only, like `audit_events`.

    A failed attempt against a name that matches nobody still gets a row — ``user_id`` NULL,
    ``identifier`` kept — because a run of those *is* the thing this table exists to show.
    The password itself is never here, in any form.
    """

    __tablename__ = "login_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    identifier: Mapped[str] = mapped_column(String(254), default="")
    """What was typed into the first box — a username or an email — lower-cased."""
    username: Mapped[str] = mapped_column(String(32), default="")
    email: Mapped[str] = mapped_column(String(254), default="")
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    status: Mapped[LoginStatus] = mapped_column(_enum(LoginStatus, "login_status"), index=True)
    reason: Mapped[str | None] = mapped_column(String(40))
    """Why it failed — ``bad_password`` · ``unknown_user`` · ``inactive`` · ``twofa_failed``
    · ``rate_limited`` · ``bad_passphrase`` — or NULL on success. Coarse on purpose: the
    person who typed it is told less than this.

    ``vault_locked`` appears on rows written before §216 and is never written again: a shut
    vault stopped being a failed sign-in the day the key got a screen of its own."""
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(512), default="")
    browser: Mapped[str] = mapped_column(String(40), default="")
    os: Mapped[str] = mapped_column(String(40), default="")
    device: Mapped[str] = mapped_column(String(16), default="")
    session_id: Mapped[str | None] = mapped_column(String(24), index=True)
    """The opaque id of the session this attempt opened, so the sign-out can be matched
    back to it. Never the token."""
    logout_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    logout_reason: Mapped[str | None] = mapped_column(String(24))
    """``logout`` · ``expired`` · ``revoked`` · ``vault_locked`` · ``password_changed``."""

    __table_args__ = (
        Index("ix_login_events_user_at", "user_id", "at"),
        Index("ix_login_events_status_at", "status", "at"),
    )


class KeptSignIn(Base):
    """A sign-in this PC was asked to keep (**D208**): *Keep me signed in* on the form.

    A session lives in memory and ends with the process, and the vault shuts with the last one
    — so closing the app meant the email, the password and the authenticator code again, every
    time it was opened. A row here is what lets the same person come back with their PIN
    instead, until ``expires_at``.

    **The secret is not here.** The app's window keeps a random token in a cookie of its own;
    this row holds its SHA-256, to be found by, and ``key_copy``: the vault's key wrapped under
    that token and this PC's pepper (``secrets.seal_for_a_kept_sign_in``). Neither half opens
    anything without the other, and the data folder alone opens nothing.

    A PC's only. The copy on a server keeps none (``services/kept_sign_ins``): there the website
    vouches for somebody already signed in (**D128**), and the server has a copy of the key of
    its own where it was told to (**D129**).
    """

    __tablename__ = "kept_sign_ins"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    """SHA-256 of the token, as an API key's secret is kept: 256 random bits have no dictionary
    to run, so there is nothing for a slow hash to buy."""
    key_copy: Mapped[dict] = mapped_column(JSON)
    """The vault's key under the token and this PC's pepper. Its own row and not part of
    ``settings[vault.key]``, so the key file written beside a backup does not carry it."""
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    """Counted from the sign-in that gave the password and the code, and never moved on: coming
    back with a PIN does not start the period again."""
    last_used_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    """Wrong PINs since the last right one. On the row and not in memory: a restart must not
    hand a guesser five more."""
    ip: Mapped[str] = mapped_column(String(64), default="")
    device: Mapped[str] = mapped_column(String(80), default="")
    """Where it was made — *Chrome on Windows* — for the person's own list."""


class ApiKey(Base):
    """A credential for a **program**, not a person (**D75**).

    Everything in this app authenticates with a session cookie and a custom header, which is
    exactly right for a browser on this machine and useless for anything else: a cookie is
    ambient — it is attached by the browser, to any request, whether or not the code meant to
    send it — and the CSRF header exists precisely because of that. A key is the opposite. It
    is never attached by accident, because nothing but the caller knows it.

    So a keyed request is exempt from the CSRF header and from nothing else. The loopback
    check still applies to every route (``main.LoopbackOnly``), the vault must still be
    unlocked for anything that reads a secret, and every scope on the key is a name from
    ``services/permissions`` — one matrix for people and programs, not two.

    **The secret is not here.** ``prefix`` is the half that is shown and looked up;
    ``secret_hash`` is SHA-256 of the other half. Not argon2, deliberately, and this is the
    one place in the app where that is the right call: argon2 stretches *low-entropy human
    passwords*, at 64 MiB a verify. The secret here is 32 bytes from ``secrets.token_*``, so
    there is no dictionary to run and nothing for stretching to buy — while 64 MiB on every
    request would make a polling client a memory problem.
    """

    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    """What it is for, in the operator's words — *"pricing site"*, *"ops dashboard"*. Shown
    in the audit log as the actor, so a vague name here is a vague history later."""
    prefix: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    """The public half. Identifies the row so exactly one hash is ever compared, which is
    what keeps a lookup from being a table scan of argon2 verifies."""
    secret_hash: Mapped[str] = mapped_column(String(64))
    scopes: Mapped[list] = mapped_column(JSON, default=list)
    """Permission keys from ``services/permissions.PERMISSIONS``. An empty list is a
    **read-only** key: it may call anything that only needs ``require_operator``, and nothing
    that names a permission. That is the shape a pricing feed wants, and it is the default."""
    created_by: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """NULL never expires. A key with a date stops working at it, without anyone acting."""
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    """Revoked, not deleted: the row is named by every audit entry the key ever wrote."""
    last_used_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_used_ip: Mapped[str] = mapped_column(String(64), default="")
    hub_tenant_id: Mapped[str | None] = mapped_column(String(36))
    """The client this key sends account files for (**D234**): their sabamobela.com account,
    which is the hub's tenant. Chosen by staff when the key is made and **set once** -- a key's
    secret is in somebody else's file, and whose files it carries must not change under them.
    Read from here, never from what a sender says. NULL: no client, and no upload."""
    hub_tenant_label: Mapped[str] = mapped_column(String(60), default="", server_default="")
    """What staff call that client, so the list of keys does not show a bare id. A note: it
    decides nothing."""
    calls: Mapped[int] = mapped_column(Integer, default=0)
    """How many requests this key has made. The cheap answer to *"is anything still using
    it?"* — the question that decides whether revoking one is safe."""


# --------------------------------------------------------------------------
# Permanent Account Archive & Automated 7-Day Cleanup System
#
# Preserves complete historical records of every account even after its folder
# in `data/vault/accounts/<phone>` is deleted.
# --------------------------------------------------------------------------


class AccountArchive(Base):
    """Permanent historical record of an account, preserved forever."""

    __tablename__ = "account_archives"
    # ``a8e4c1f92b70`` declared the phone unique twice — a named constraint and a unique
    # index. The model names both, so a migrated database and this metadata agree.
    __table_args__ = (UniqueConstraint("phone", name="uq_account_archives_phone"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    telegram_user_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    country_iso: Mapped[str | None] = mapped_column(String(2), index=True)
    dial_code: Mapped[str | None] = mapped_column(String(8))
    country_source: Mapped[str | None] = mapped_column(String(20))
    first_name: Mapped[str] = mapped_column(String(255), default="")
    last_name: Mapped[str] = mapped_column(String(255), default="")
    username: Mapped[str] = mapped_column(String(255), default="")

    reg_provider: Mapped[str | None] = mapped_column(String(80))
    reg_outcome: Mapped[str | None] = mapped_column(String(32))
    register_time: Mapped[datetime | None] = mapped_column(UtcDateTime)
    device_fingerprint: Mapped[dict] = mapped_column(JSON, default=dict)
    sidecar_metadata: Mapped[dict] = mapped_column(JSON, default=dict)

    cost_cents: Mapped[int | None] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="USD")

    import_id: Mapped[int | None] = mapped_column(
        ForeignKey("imports.id", ondelete="SET NULL"), index=True
    )
    import_source_path: Mapped[str | None] = mapped_column(Text)
    imported_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    import_history: Mapped[list] = mapped_column(JSON, default=list)

    lifecycle_history: Mapped[list] = mapped_column(JSON, default=list)
    diagnostics: Mapped[dict] = mapped_column(JSON, default=dict)

    sale_id: Mapped[int | None] = mapped_column(
        ForeignKey("sales.id", ondelete="SET NULL"), index=True
    )
    buyer_id: Mapped[int | None] = mapped_column(
        ForeignKey("buyers.id", ondelete="SET NULL"), index=True
    )
    buyer_name: Mapped[str | None] = mapped_column(String(120))
    price_cents: Mapped[int | None] = mapped_column(Integer)
    quoted_price_cents: Mapped[int | None] = mapped_column(Integer)
    price_source: Mapped[str | None] = mapped_column(String(20))
    raw_price_line: Mapped[str | None] = mapped_column(Text)
    sold_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    payment_verified_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    sale_adjustments_cents: Mapped[int] = mapped_column(Integer, default=0)
    net_proceeds_cents: Mapped[int | None] = mapped_column(Integer)
    offers_summary: Mapped[list] = mapped_column(JSON, default=list)

    cleanup_status: Mapped[str] = mapped_column(String(24), default="archived", index=True)
    folder_cleaned_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    cleanup_job_id: Mapped[int | None] = mapped_column(Integer)

    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)

    files: Mapped[list[ArchiveFile]] = relationship(
        back_populates="archive", cascade="all, delete-orphan"
    )


class ArchiveFile(Base):
    """One preserved file belonging to an archived account."""

    __tablename__ = "archive_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    archive_id: Mapped[int] = mapped_column(
        ForeignKey("account_archives.id", ondelete="CASCADE"), index=True
    )
    phone: Mapped[str] = mapped_column(String(20), index=True)
    filename: Mapped[str] = mapped_column(String(80))
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256_checksum: Mapped[str] = mapped_column(String(64), index=True)
    is_encrypted: Mapped[bool] = mapped_column(Boolean, default=True)
    encrypted_payload: Mapped[bytes | None] = mapped_column(LargeBinary)
    archived_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    archive: Mapped[AccountArchive] = relationship(back_populates="files")


class CleanupJob(Base):
    """One scheduled or manual cleanup run."""

    __tablename__ = "cleanup_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_type: Mapped[str] = mapped_column(String(32), default="scheduled_7day", index=True)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    accounts_scanned: Mapped[int] = mapped_column(Integer, default=0)
    accounts_eligible: Mapped[int] = mapped_column(Integer, default=0)
    accounts_cleaned: Mapped[int] = mapped_column(Integer, default=0)
    accounts_skipped: Mapped[int] = mapped_column(Integer, default=0)
    accounts_failed: Mapped[int] = mapped_column(Integer, default=0)
    reclaimed_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    error_summary: Mapped[str | None] = mapped_column(Text)

    logs: Mapped[list[CleanupLog]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )


class CleanupLog(Base):
    """Item-level decision audit for one account evaluated by a cleanup job."""

    __tablename__ = "cleanup_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("cleanup_jobs.id", ondelete="CASCADE"), index=True
    )
    phone: Mapped[str] = mapped_column(String(20), index=True)
    decision: Mapped[str] = mapped_column(String(32), index=True)
    reason: Mapped[str] = mapped_column(Text)
    sale_id: Mapped[int | None] = mapped_column(Integer)
    sold_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    payment_verified_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    archive_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    files_removed: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)

    job: Mapped[CleanupJob] = relationship(back_populates="logs")


class IdempotencyKey(Base):
    """A request a caller named, so that sending it twice does it once (review §7 item 3).

    One row per (caller, name) for a day. ``state`` is the whole point:

    * ``started`` — written, in a transaction of its own, before the route runs. It reserves
      the name: a second copy arriving meanwhile is told to wait rather than run beside it.
    * ``done`` — written **in the request's own transaction**, so it commits with the change
      or not at all (`api.deps.request_transaction`). A row still ``started`` whose process is gone
      (``boot`` is not this process's) therefore did nothing, and its name may be used again.

    The answer (``status_code``, ``content_type``, ``response``) is kept afterwards, when it
    is known — and may be missing if the app stopped in between. The change is then still
    never made twice; only its answer cannot be repeated.
    """

    __tablename__ = "idempotency_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(120))
    """Whose name this is: ``key-<prefix>`` for a program's key, ``user:<name>`` for a
    person. One caller's names are never matched against another's."""
    key: Mapped[str] = mapped_column(String(200))
    method: Mapped[str] = mapped_column(String(8))
    path: Mapped[str] = mapped_column(String(400))
    fingerprint: Mapped[str] = mapped_column(String(64))
    """Of the method, the path, the query and the body: what makes it *the same request*."""
    state: Mapped[str] = mapped_column(String(12), default="started")
    boot: Mapped[str] = mapped_column(String(40))
    """The process that began it (`services.idempotency.BOOT`)."""
    status_code: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(120))
    response: Mapped[bytes | None] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    __table_args__ = (UniqueConstraint("scope", "key", name="uq_idempotency_keys_scope_key"),)


class Approval(Base):
    """Something a program asked for that a person has to say yes to (review §7 item 6).

    A key cannot give itself the confirmation a live run needs (**D108**), so it asks, and
    the ask is this row: who asked, what for, and — in ``set_hash`` — exactly which accounts.
    A signed-in person answers it. ``approved`` means the thing was then done, and ``result``
    says what was started; ``failed`` means the person said yes and it could not be done as
    asked (the stock had changed), with the sentence in ``note``.
    """

    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(primary_key=True)
    action: Mapped[str] = mapped_column(String(40))
    """What is being asked for. ``run.live`` is the one there is."""
    requested_by: Mapped[str] = mapped_column(String(120))
    """The actor that asked, as the audit trail names it: ``key:<name>``."""
    summary: Mapped[str] = mapped_column(Text)
    """One sentence a person can decide on. What the bell and the panel show."""
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    set_hash: Mapped[str] = mapped_column(String(64))
    """Of exactly the accounts asked for (`settlement.account_set_hash`). The run an approval
    queues is bound to it, as a person's own run is bound to its confirmation (**B15**)."""
    state: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    """``pending`` · ``approved`` · ``refused`` · ``expired`` · ``failed``."""
    decided_by: Mapped[str | None] = mapped_column(String(120))
    decided_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    result: Mapped[dict | None] = mapped_column(JSON)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)


class AiMessage(Base):
    """One turn of a person's conversation with the assistant (**D221**): their question, or its
    answer and the lookups it made.

    A person's own: read back to them alone, cleared by them, and swept after 30 days
    (``services.ai.assistant.RETENTION_DAYS``). Only text is kept -- never a model's thinking --
    which is also all that goes back to the model with the next question.
    """

    __tablename__ = "ai_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    thread: Mapped[str] = mapped_column(String(32), index=True)
    """A conversation's id: the turns of one conversation share it."""
    role: Mapped[str] = mapped_column(String(16))
    """``user`` or ``assistant``."""
    text: Mapped[str] = mapped_column(Text)
    tools: Mapped[list] = mapped_column(JSON, default=list)
    """The lookups an answer made: ``[{"name", "ok", "ms"}]``. Empty on a question."""
    provider: Mapped[str | None] = mapped_column(String(16))
    model: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)


class AiUsage(Base):
    """One call to an AI provider, counted (**D221**): who asked, which provider and model, for
    what, and the tokens it cost -- never the question. The month's total per provider is read
    from here, and so is the day's count of a person's questions."""

    __tablename__ = "ai_usage"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    """``None`` for the scheduled brief, which nobody asked for at that moment."""
    provider: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(64))
    feature: Mapped[str] = mapped_column(String(16))
    """``ask``, ``brief``, ``explain`` or ``test``."""
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)


class HubLease(Base):
    """An account this desktop holds from the hub under a lease (**H-32**, D227): the hub's ids,
    the fencing number every result names, where its files were put for the importer, the
    import task, the number it turned out to be, and how the lease ended here.

    Only ever a copy of what the hub decided: the hub is the one record of who holds what."""

    __tablename__ = "hub_leases"

    lease_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(36), index=True)
    fencing: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(16), default="live", index=True)
    """``live``, ``lost`` (the hub ended it), ``released``, ``completed``."""
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    folder: Mapped[str | None] = mapped_column(String(512))
    """Where its files were put for the importer: removed once the import has read them."""
    task_id: Mapped[int | None] = mapped_column(Integer)
    phone: Mapped[str | None] = mapped_column(String(32), index=True)
    imported_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    outcome: Mapped[str | None] = mapped_column(String(16))
    note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class HubOutboxEvent(Base):
    """One event waiting to go to the hub's log (**H-32**, D191): numbered with this
    installation's next sequence, kept until the hub acknowledges it, scrubbed of secrets before
    it is written here."""

    __tablename__ = "hub_outbox"

    seq: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    type: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str | None] = mapped_column(String(128))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)


class HubUpload(Base):
    """One import's way to the hub (**H-36**, D235): the accounts it added here, written down
    when it finished, sent in parts, and how the hub's worker made of them.

    ``phones`` is fixed when the upload is written down, in the order it is sent in, so that
    the parts are the same parts every time they are tried. ``batches`` has one entry for each
    part the hub holds: the part, its batch id there, how many files, the batch's state."""

    __tablename__ = "hub_uploads"

    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    state: Mapped[str] = mapped_column(String(16), default="waiting", index=True)
    """``waiting``, ``sent`` (the hub has it and is checking), ``done``, ``parked``."""
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_try_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    error: Mapped[str | None] = mapped_column(String(300))
    phones: Mapped[list] = mapped_column(JSON, default=list)
    batches: Mapped[list] = mapped_column(JSON, default=list)
    accounts: Mapped[dict | None] = mapped_column(JSON)
    """The hub's counts once it has checked: accepted, duplicate, rejected, quarantined."""
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    done_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class HubUploadedAccount(Base):
    """An account this desktop sent to the hub (**H-36**, D235): which batch and place it went
    to -- how the hub's list of this computer's accounts is matched to the numbers here -- and
    what this desk has told the hub became of it."""

    __tablename__ = "hub_uploaded_accounts"

    phone: Mapped[str] = mapped_column(String(32), primary_key=True)
    upload_id: Mapped[int] = mapped_column(Integer, index=True)
    batch_id: Mapped[str] = mapped_column(String(36), index=True)
    position: Mapped[int] = mapped_column(Integer)
    reported: Mapped[str | None] = mapped_column(String(16))
    """``done`` (sold here), ``gone``, ``not_kept`` (the hub kept no account of it),
    ``refused``. Empty while there is nothing to say."""
    reported_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class HubAnchor(Base):
    """A copy, kept here, of one day's anchor of the hub's event log (**H-41**, D192): the last
    entry's place and hash at the day's end. Copied once and never changed: if the hub later
    says something else for the same day, that is written beside it (``changed_*``) and the bell
    says so -- the hub's log was rewritten after it was anchored."""

    __tablename__ = "hub_anchors"

    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    chain_seq: Mapped[int] = mapped_column(Integer)
    chain_hash: Mapped[str] = mapped_column(String(64))
    copied_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """When it reached the place off the server the owner set (``TGSELL_HUB_ANCHOR_WEBHOOK``)."""
    changed_hash: Mapped[str | None] = mapped_column(String(64))
    changed_seq: Mapped[int | None] = mapped_column(Integer)
    changed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class HubOfferMark(Base):
    """Cached record of a number another team computer already offered or sold to a buyer (todo §29).

    Refreshed from ``POST /hub/v1/offers/lookup`` before a selling run and during hub turns, then
    read locally by readiness, previews, and pre-flight with zero network I/O inside DB sessions.
    """

    __tablename__ = "hub_offer_marks"

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(32), index=True)
    buyer_peer: Mapped[int] = mapped_column(BigInteger)
    buyer_key: Mapped[str] = mapped_column(String(64))
    buyer_name: Mapped[str] = mapped_column(String(128))
    installation_id: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(16))
    at: Mapped[datetime] = mapped_column(UtcDateTime)
    checked_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    __table_args__ = (
        UniqueConstraint(
            "phone",
            "buyer_peer",
            "installation_id",
            name="uq_hub_offer_marks_phone_buyer_inst",
        ),
        Index("ix_hub_offer_marks_phone_buyer", "phone", "buyer_peer"),
    )
