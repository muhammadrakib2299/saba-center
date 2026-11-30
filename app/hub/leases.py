"""Assignments and leases (H-30, D190; the spec's 6.4).

Staff **assign** an account to one of the team's installations. That installation asks for a
**lease** and works the account under it: one holder -- the installation, its member and the
session that asked -- an expiry its heartbeat renews, and a **fencing number** that grows with
every lease. While a lease is live nobody else can hold the account: the database refuses a
second live lease (`ix_leases_one_live_per_account`), whatever the code asks.

A lease ends in one of four ways:

* **released** -- the work stopped and the account is free again (still assigned);
* **completed** -- the work was done: the account is `done`, or `gone` (dead, banned);
* **expired** -- the holder went silent past the expiry: the account goes to **review**, not
  back to the pool, since its session may have been used (D190);
* **revoked** -- the website revoked the holder's installation or session: review too.

A result that carries an ended lease, or the wrong fencing number, is never applied: the account
goes to review with the reason, and the holder is told (`LEASE_ENDED`).

The team has no tenant, and the accounts it works are its clients'; so these functions ask as
staff and name the installation in every statement -- the team reaches what is assigned to the
calling installation and nothing else. A client's own program never holds a lease.
"""

from __future__ import annotations

import contextlib
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.hub.auth.tokens import ProgramClaims
from app.hub.db import as_staff
from app.hub.models import Account, Installation, Lease

#: How long a lease lives unless renewed; the heartbeat renews it every 30 seconds.
LEASE_SECONDS = 600
#: The most accounts one assignment, and leases one renewal, name.
MOST_AT_ONCE = 500
OUTCOMES = ("done", "gone")

REVIEW_SILENT = "Its lease ran out while the computer was silent: the session may have been used."
REVIEW_REVOKED = "Its holder was signed out for good while it held it."
REVIEW_LATE = "A result came from a lease that had already ended: it was not applied."


class LeaseRefused(Exception):
    """A step the hub will not take, said in one sentence a person can act on."""

    def __init__(self, status: int, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _now(db: Session) -> datetime:
    """The transaction's own time: every row a step writes says the same moment."""
    moment = db.scalar(select(func.now()))
    assert moment is not None
    return moment


def lease_view(lease: Lease) -> dict[str, Any]:
    return {
        "lease_id": str(lease.lease_id),
        "account_id": str(lease.account_id),
        "fencing": int(lease.fencing),
        "state": lease.state,
        "granted_at": _iso(lease.granted_at),
        "expires_at": _iso(lease.expires_at),
        "ended_at": _iso(lease.ended_at),
        "end_reason": lease.end_reason,
        "outcome": lease.outcome,
    }


def _team(claims: ProgramClaims) -> None:
    if claims.kind != "team":
        raise LeaseRefused(403, "FORBIDDEN", "Only the team's programs hold leases.")


def _ids(values: list[Any]) -> list[uuid.UUID]:
    seen: list[uuid.UUID] = []
    for value in values:
        try:
            each = uuid.UUID(str(value))
        except ValueError:
            raise LeaseRefused(400, "BAD_ID", "An id is not an id.") from None
        if each not in seen:
            seen.append(each)
    if len(seen) > MOST_AT_ONCE:
        raise LeaseRefused(413, "TOO_MANY", f"At most {MOST_AT_ONCE} at once.")
    return seen


# ------------------------------------------------------------------ the team's program


#: The states an account is still to be worked in. One that is *done* or *gone* stays
#: assigned to the computer that finished it, as the record of who did, and is not work.
WORKABLE = ("available", "quarantined", "leased", "review")


def assignments_of(
    db: Session, claims: ProgramClaims, *, batch_id: uuid.UUID | None = None
) -> list[dict[str, Any]]:
    """What is assigned to the calling installation and still to be worked, each with its live
    lease if it has one. With ``batch_id``: every account of that batch that is this
    computer's, whatever its state -- how a desk finds its own imports (D235), a part at a
    time, however many it has sent in all.

    The list is cut at 5,000. Before D235 that was far more than staff ever assigned one
    computer; an import is assigned at birth, so a desk's finished accounts are left out of
    the list, and a desk asks by batch for what it sent."""
    _team(claims)
    as_staff(db)
    mine = [Account.assigned_installation == claims.installation_id]
    if batch_id is not None:
        mine.append(Account.batch_id == batch_id)
    else:
        mine.append(Account.state.in_(WORKABLE))
    rows = db.execute(
        select(Account, Lease)
        .outerjoin(Lease, and_(Lease.account_id == Account.account_id, Lease.state == "active"))
        .where(*mine)
        .order_by(Account.assigned_at, Account.account_id)
        .limit(5000)
    ).all()
    return [
        {
            "account_id": str(account.account_id),
            "country": account.country,
            "phone_tail": account.phone_tail,
            "state": account.state,
            "assigned_at": _iso(account.assigned_at),
            # Where it came from: a desktop knows its own imports by these (D235), and takes
            # the account it already holds as its own without fetching a second copy.
            "batch_id": str(account.batch_id),
            "position": account.position,
            "assigned_by": account.assigned_by,
            "lease": lease_view(lease)
            if lease is not None and lease.installation_id == claims.installation_id
            else None,
        }
        for account, lease in rows
    ]


def _end(lease: Lease, state: str, reason: str, now: datetime) -> None:
    """A lease ended: the holder's wrapped key goes with it (H-31; the database insists)."""
    lease.state, lease.ended_at, lease.end_reason = state, now, reason
    lease.holder_key, lease.holder_key_at = None, None


def _expire(db: Session, lease: Lease, account: Account | None, now: datetime) -> None:
    _end(lease, "expired", "silent", now)
    if account is not None and account.state == "leased":
        account.state, account.review_reason, account.state_changed_at = (
            "review",
            REVIEW_SILENT,
            now,
        )


def grant(db: Session, claims: ProgramClaims, account_id: uuid.UUID) -> tuple[dict[str, Any], bool]:
    """A lease on an account assigned to the calling installation; True when it is new. The
    installation's own live lease is answered again, unchanged."""
    _team(claims)
    as_staff(db)
    account = db.scalar(select(Account).where(Account.account_id == account_id).with_for_update())
    if account is None or account.assigned_installation != claims.installation_id:
        raise LeaseRefused(404, "NOT_FOUND", "No such account is assigned to this computer.")
    now = _now(db)
    current = db.scalar(
        select(Lease)
        .where(Lease.account_id == account_id, Lease.state == "active")
        .with_for_update()
    )
    if current is not None:
        if current.expires_at <= now:
            _expire(db, current, account, now)
            db.flush()
            raise LeaseRefused(
                409, "IN_REVIEW", "Its last lease ran out unrenewed: the account is in review."
            )
        if current.installation_id == claims.installation_id:
            return lease_view(current), False
        raise LeaseRefused(409, "HELD", "Another computer holds this account.")
    if account.state != "available":
        raise LeaseRefused(
            409, "NOT_AVAILABLE", f"This account is {account.state}: it cannot be leased now."
        )
    lease = Lease(
        lease_id=uuid.uuid4(),
        account_id=account.account_id,
        tenant_id=account.tenant_id,
        installation_id=claims.installation_id,
        member_id=claims.account_id,
        session_id=claims.session_id,
        state="active",
        granted_at=now,
        expires_at=now + timedelta(seconds=LEASE_SECONDS),
    )
    db.add(lease)
    account.state, account.review_reason, account.state_changed_at = "leased", None, now
    try:
        db.flush()
    except IntegrityError:
        # Another request took it between the two reads: the database said no.
        raise LeaseRefused(409, "HELD", "Another computer holds this account.") from None
    db.refresh(lease)
    return lease_view(lease), True


def renew(db: Session, claims: ProgramClaims, lease_ids: list[Any]) -> dict[str, Any]:
    """The calling installation's live leases among ``lease_ids``, each given a new expiry; the
    rest are *lost* -- ended, or never its own -- and must not be worked any more."""
    _team(claims)
    ids = _ids(lease_ids)
    if not ids:
        return {"renewed": [], "lost": []}
    as_staff(db)
    now = _now(db)
    rows = db.execute(
        update(Lease)
        .where(
            Lease.lease_id.in_(ids),
            Lease.installation_id == claims.installation_id,
            Lease.state == "active",
            Lease.expires_at > now,
        )
        .values(expires_at=now + timedelta(seconds=LEASE_SECONDS), renewed_at=now)
        .returning(Lease.lease_id, Lease.expires_at, Lease.fencing)
    ).all()
    kept = {row.lease_id for row in rows}
    return {
        "renewed": [
            {
                "lease_id": str(row.lease_id),
                "expires_at": _iso(row.expires_at),
                "fencing": row.fencing,
            }
            for row in rows
        ],
        "lost": [str(each) for each in ids if each not in kept],
    }


def _held(
    db: Session, claims: ProgramClaims, lease_id: uuid.UUID
) -> tuple[Lease | None, Account | None]:
    lease = db.scalar(
        select(Lease)
        .where(Lease.lease_id == lease_id, Lease.installation_id == claims.installation_id)
        .with_for_update()
    )
    if lease is None:
        return None, None
    account = db.scalar(
        select(Account).where(Account.account_id == lease.account_id).with_for_update()
    )
    return lease, account


def _live(lease: Lease | None, fencing: int, now: datetime) -> bool:
    return (
        lease is not None
        and lease.state == "active"
        and lease.expires_at > now
        and int(lease.fencing) == int(fencing)
    )


def release(
    db: Session,
    claims: ProgramClaims,
    lease_id: uuid.UUID,
    fencing: int,
    *,
    review: str | None = None,
) -> dict[str, Any]:
    """The work stopped: the lease ends and the account is free again, still assigned.

    With ``review`` it goes to review instead, with the computer's reason: a delivery it could
    not take into stock (an import that failed, a session the importer set aside). Free, it
    would only be leased to the same computer again; leased, it was renewed for ever (the audit
    of 2026-11-30, H-INTAKE-3). Staff settle it, as every account in review.
    """
    _team(claims)
    as_staff(db)
    lease, account = _held(db, claims, lease_id)
    if lease is None:
        raise LeaseRefused(404, "NOT_FOUND", "This computer holds no such lease.")
    now = _now(db)
    if not _live(lease, fencing, now):
        if lease.state == "active" and lease.expires_at <= now:
            _expire(db, lease, account, now)
        return {"applied": False, "lease": lease_view(lease)}
    _end(lease, "released", "released", now)
    if account is not None and account.state == "leased":
        if review:
            account.state, account.review_reason = "review", review[:200]
        else:
            account.state = "available"
        account.state_changed_at = now
    db.flush()
    return {"applied": True, "lease": lease_view(lease)}


def complete(
    db: Session, claims: ProgramClaims, lease_id: uuid.UUID, fencing: int, outcome: str
) -> dict[str, Any]:
    """The work was done: the account is ``done`` or ``gone``. From a lease that had ended, or
    with another fencing number, nothing is applied: the account goes to review instead."""
    _team(claims)
    if outcome not in OUTCOMES:
        raise LeaseRefused(400, "BAD_OUTCOME", "An outcome is done or gone.")
    as_staff(db)
    lease, account = _held(db, claims, lease_id)
    if lease is None:
        raise LeaseRefused(404, "NOT_FOUND", "This computer holds no such lease.")
    now = _now(db)
    if not _live(lease, fencing, now):
        if lease.state == "active" and lease.expires_at <= now:
            _expire(db, lease, account, now)
        if account is not None and account.state in ("leased", "available", "review"):
            account.state, account.review_reason, account.state_changed_at = (
                "review",
                REVIEW_LATE,
                now,
            )
        db.flush()
        return {"applied": False, "lease": lease_view(lease)}
    _end(lease, "completed", "completed", now)
    lease.outcome = outcome
    if account is not None:
        account.state, account.state_changed_at = outcome, now
    db.flush()
    return {"applied": True, "lease": lease_view(lease)}


# ------------------------------------------------------------------ the hub's own upkeep


def expire_stale(db: Session) -> int:
    """Every live lease past its expiry, ended; its account to review. How many."""
    as_staff(db)
    ended = list(
        db.execute(
            update(Lease)
            .where(Lease.state == "active", Lease.expires_at <= func.now())
            .values(
                state="expired",
                ended_at=func.now(),
                end_reason="silent",
                holder_key=None,
                holder_key_at=None,
            )
            .returning(Lease.account_id)
        ).scalars()
    )
    if ended:
        db.execute(
            update(Account)
            .where(Account.account_id.in_(ended), Account.state == "leased")
            .values(state="review", review_reason=REVIEW_SILENT, state_changed_at=func.now())
        )
    return len(ended)


def end_for_revoked(
    db: Session, *, installation_id: str | None = None, session_id: str | None = None
) -> int:
    """The live leases of a revoked installation or session, ended; their accounts to review
    (the spec's 6.7). The caller's transaction, asking as staff."""
    if installation_id is None and session_id is None:
        return 0
    as_staff(db)
    holder = []
    if installation_id is not None:
        holder.append(Lease.installation_id == installation_id)
    if session_id is not None:
        with contextlib.suppress(ValueError):  # not a session id: nothing of it to end
            holder.append(Lease.session_id == uuid.UUID(session_id))
    if not holder:
        return 0
    ended = list(
        db.execute(
            update(Lease)
            .where(Lease.state == "active", or_(*holder))
            .values(
                state="revoked",
                ended_at=func.now(),
                end_reason="holder_revoked",
                holder_key=None,
                holder_key_at=None,
            )
            .returning(Lease.account_id)
        ).scalars()
    )
    if ended:
        db.execute(
            update(Account)
            .where(Account.account_id.in_(ended), Account.state == "leased")
            .values(state="review", review_reason=REVIEW_REVOKED, state_changed_at=func.now())
        )
    return len(ended)


# ------------------------------------------------------------------ staff (through hub-staff)


def _on_the_desk_that_imported_it() -> Any:
    """An account a team computer imported and sent up, while that computer is still signed in
    (D235). Its session is on that desk and in use there: the hub does not give it to another
    computer, or take it off that one, until the desk is signed out for good. Moving one
    between desks needs the desk to give it up first, which is not built."""
    return and_(
        Account.assigned_by == "import",
        select(Installation.installation_id)
        .where(
            Installation.installation_id == Account.assigned_installation,
            Installation.state == "active",
        )
        .exists(),
    )


def assign(db: Session, account_ids: list[Any], installation_id: str, by: str) -> dict[str, int]:
    """Accounts that are free given to a team installation. One already leased, in any state
    but *available*, or still on the desk that imported it, is skipped and counted."""
    ids = _ids(account_ids)
    as_staff(db)
    installation = db.get(Installation, installation_id)
    if installation is None or installation.kind != "team":
        raise LeaseRefused(404, "NOT_FOUND", "There is no such team computer.")
    if installation.state != "active":
        raise LeaseRefused(409, "REVOKED", "That computer was signed out for good.")
    now = _now(db)
    done = db.execute(
        update(Account)
        .where(
            Account.account_id.in_(ids),
            Account.state == "available",
            ~_on_the_desk_that_imported_it(),
        )
        .values(assigned_installation=installation_id, assigned_at=now, assigned_by=by)
        .returning(Account.account_id)
    ).all()
    return {"assigned": len(done), "skipped": len(ids) - len(done)}


def unassign(db: Session, account_ids: list[Any]) -> dict[str, int]:
    """Assignments taken back, except where a lease is live (it must end first) or the account
    is still on the desk that imported it."""
    ids = _ids(account_ids)
    as_staff(db)
    done = db.execute(
        update(Account)
        .where(
            Account.account_id.in_(ids),
            Account.state != "leased",
            Account.assigned_installation.is_not(None),
            ~_on_the_desk_that_imported_it(),
        )
        .values(assigned_installation=None, assigned_at=None, assigned_by=None)
        .returning(Account.account_id)
    ).all()
    return {"unassigned": len(done), "skipped": len(ids) - len(done)}


def settle_review(db: Session, account_id: uuid.UUID, to: str) -> dict[str, Any]:
    """An account in review, settled by staff: back to *available*, or *gone*."""
    if to not in ("available", "gone"):
        raise LeaseRefused(
            400, "BAD_STATE", "An account in review goes back to available, or is gone."
        )
    as_staff(db)
    account = db.scalar(select(Account).where(Account.account_id == account_id).with_for_update())
    if account is None:
        raise LeaseRefused(404, "NOT_FOUND", "There is no such account.")
    if account.state != "review":
        raise LeaseRefused(409, "NOT_IN_REVIEW", "This account is not in review.")
    account.state, account.review_reason, account.state_changed_at = to, None, _now(db)
    db.flush()
    return {"account_id": str(account.account_id), "state": account.state}


__all__ = [
    "LEASE_SECONDS",
    "LeaseRefused",
    "assign",
    "assignments_of",
    "complete",
    "end_for_revoked",
    "expire_stale",
    "grant",
    "lease_view",
    "release",
    "renew",
    "settle_review",
    "unassign",
]
