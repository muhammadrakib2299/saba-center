"""The hub's tables (H-10), on a metadata of their own: nothing here is the desktop app's.

Only what the hub's foundations need so far. `tenants` is the first table that holds a client's
row, so the row-level security every later one inherits is proven on it (`db.py`, migration
h001); `proof_ids` is the DPoP replay store that every hub process shares (H-11). Installations
(H-12) and the event log (H-13) come next.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Index, MetaData, String, text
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
