"""SQLAlchemy models for P0: provenance, inventory, quarantine, tasks, audit.

Only what P0 needs exists here. Buyers, prices, offers and sales arrive in P2/P3 with
their own migrations — nothing is built before the phase that needs it.

Every enum column is a ``CHECK`` constraint, because a constraint in the database is the
only thing that would have prevented the predecessor's ``Free``-inside-``2fa`` drift.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from ..domain.states import (
    AccountEventKind,
    Availability,
    CountrySource,
    ImportItemOutcome,
    Liveness,
    QuarantineReason,
    TaskState,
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
    """Operator-tunable preferences and app state. No secrets, no safety-critical defaults."""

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
    actor: Mapped[str] = mapped_column(String(80), default="operator")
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


class ImportRun(Base):
    """Provenance for every account: where it came from and what arrived with it."""

    __tablename__ = "imports"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_path: Mapped[str] = mapped_column(Text)
    source_kind: Mapped[str] = mapped_column(String(20), default="folder")
    started_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    found_pairs: Mapped[int] = mapped_column(Integer, default=0)
    imported: Mapped[int] = mapped_column(Integer, default=0)
    duplicates_skipped: Mapped[int] = mapped_column(Integer, default=0)
    quarantined: Mapped[int] = mapped_column(Integer, default=0)
    orphans_resolved: Mapped[int] = mapped_column(Integer, default=0)
    operator_note: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)

    items: Mapped[list[ImportItem]] = relationship(
        back_populates="import_run", cascade="all, delete-orphan"
    )

    @property
    def reconciles(self) -> bool:
        """found = imported + duplicates + quarantined. The report must always add up."""
        return self.found_pairs == self.imported + self.duplicates_skipped + self.quarantined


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
    rdns: Mapped[bool] = mapped_column(Boolean, default=True)
    health: Mapped[str] = mapped_column(String(16), default="unknown")
    last_check_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    fail_count: Mapped[int] = mapped_column(Integer, default=0)
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    __table_args__ = (
        UniqueConstraint("kind", "host", "port", "username", name="uq_proxy_identity"),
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

    import_id: Mapped[int | None] = mapped_column(ForeignKey("imports.id", ondelete="SET NULL"))
    proxy_id: Mapped[int | None] = mapped_column(ForeignKey("proxies.id", ondelete="SET NULL"))
    vault_path: Mapped[str] = mapped_column(Text)

    api_id: Mapped[int | None] = mapped_column(Integer)
    api_hash_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    device_fingerprint: Mapped[dict] = mapped_column(JSON, default=dict)

    twofa_present: Mapped[bool] = mapped_column(Boolean, default=False)
    twofa_password_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    """``twofa_present AND twofa_password_enc IS NULL`` is the recurring failure (R2)."""

    cost_cents: Mapped[int | None] = mapped_column(Integer)
    """[Q1] — null until the production cost is known. The column exists from day one."""

    reg_outcome: Mapped[str | None] = mapped_column(String(32))
    reg_provider: Mapped[str | None] = mapped_column(String(80))
    register_time: Mapped[datetime | None] = mapped_column(UtcDateTime)
    imported_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    last_verified_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    verify_result: Mapped[str | None] = mapped_column(String(24))

    held_reason: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)

    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[datetime | None] = mapped_column(UtcDateTime)

    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    events: Mapped[list[AccountEvent]] = relationship(
        back_populates="account", cascade="all, delete-orphan", order_by="AccountEvent.at.desc()"
    )

    __table_args__ = (
        Index("ix_accounts_availability_country", "availability", "country_iso"),
        Index("ix_accounts_availability_verified", "availability", "last_verified_at"),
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
