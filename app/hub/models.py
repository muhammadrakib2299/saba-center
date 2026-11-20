"""The hub's tables (H-10), on a metadata of their own: nothing here is the desktop app's.

Only what the hub's foundations need so far. `tenants` is the first table that holds a client's
row, so the row-level security every later one inherits is proven on it (`db.py`, migration
h001); `proof_ids` is the DPoP replay store that every hub process shares (H-11);
`installations` (H-12, h002) each desktop program as the hub has met it. The event log (H-13)
comes next.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, MetaData, String, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    "pk": "pk_%(table_name)s",
}


class HubBase(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


class Tenant(HubBase):
    """One client (D188): the website account the client signed up with, which every token of
    theirs names in `ten`, until a client can be a company with several people."""

    __tablename__ = "tenants"

    tenant_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (CheckConstraint("status in ('active', 'suspended')", name="status_is_known"),)


class ProofId(HubBase):
    """A DPoP proof id seen lately, kept for as long as a proof bearing it could be accepted."""

    __tablename__ = "proof_ids"

    jti: Mapped[str] = mapped_column(String(128), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint("char_length(jti) between 16 and 128", name="jti_is_an_id"),
        Index(None, "expires_at"),
    )


class Installation(HubBase):
    """One desktop program on one PC, as the hub has met it (H-12): the website's installation
    (`did`, D186), first recorded the first time it calls, then kept up to date -- the version it
    says it is, when it was last heard from, and the address it called from. A client's belongs
    to the client's tenant; the team's belongs to no tenant. Revoked is for good.

    Row-level security (h002): a tenant's transaction sees its own installations, a team
    transaction the team's (no tenant), a staff transaction all of them.
    """

    __tablename__ = "installations"

    installation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tenants.tenant_id", ondelete="RESTRICT")
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    key_thumbprint: Mapped[str] = mapped_column(String(43), nullable=False)
    client_version: Mapped[str | None] = mapped_column(String(32))
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    last_address: Mapped[str | None] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_reason: Mapped[str | None] = mapped_column(String(48))

    __table_args__ = (
        CheckConstraint("kind in ('client', 'team')", name="kind_is_known"),
        CheckConstraint(
            "(kind = 'client') = (tenant_id is not null)", name="a_client_has_a_tenant"
        ),
        CheckConstraint("key_thumbprint ~ '^[A-Za-z0-9_-]{43}$'", name="key_is_a_thumbprint"),
        CheckConstraint("state in ('active', 'revoked')", name="state_is_known"),
        CheckConstraint(
            "(state = 'revoked') = (revoked_at is not null)", name="revocation_is_complete"
        ),
        CheckConstraint(
            "(revoked_at is null) = (revoke_reason is null)", name="revocation_has_a_reason"
        ),
        Index(None, "tenant_id"),
    )
