"""Every sign-in attempt, on record — and the sums a person or an owner reads off it.

Append-only like `audit_events`, and written in the same transaction as the attempt it
describes. A failed attempt against a name that matches nobody still gets a row, because a
run of those is exactly what this table exists to show. What it never holds: a password, a
token, or anything a person typed into the second box.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..domain.states import LoginStatus
from ..domain.user_agents import parse_user_agent
from ..infra.db import utcnow
from ..infra.models import LoginEvent, User

#: How much of a User-Agent is kept verbatim. Enough to read; not a fingerprint store.
_UA_MAX = 512


def record(
    session: Session,
    *,
    user: User | None,
    identifier: str,
    status: LoginStatus,
    reason: str | None = None,
    ip: str = "",
    user_agent: str = "",
    session_id: str | None = None,
) -> LoginEvent:
    parsed = parse_user_agent(user_agent)
    event = LoginEvent(
        user_id=user.id if user is not None else None,
        identifier=(identifier or "").strip().lower()[:254],
        username=(user.username if user is not None else "")[:32],
        email=(user.email if user is not None else "")[:254],
        status=status,
        reason=reason,
        ip=(ip or "")[:64],
        user_agent=(user_agent or "")[:_UA_MAX],
        browser=parsed.browser[:40],
        os=parsed.os[:40],
        device=parsed.device[:16],
        session_id=session_id,
    )
    session.add(event)
    session.flush()
    return event


def close(session: Session, session_id: str, *, reason: str) -> bool:
    """Stamp the sign-out on the row that opened this session. False if there is none."""
    event = session.scalar(
        select(LoginEvent)
        .where(LoginEvent.session_id == session_id, LoginEvent.logout_at.is_(None))
        .order_by(LoginEvent.id.desc())
    )
    if event is None:
        return False
    event.logout_at = utcnow()
    event.logout_reason = reason[:24]
    return True


def summarise(event: LoginEvent) -> dict:
    return {
        "id": event.id,
        "user_id": event.user_id,
        "identifier": event.identifier,
        "username": event.username,
        "email": event.email,
        "at": event.at,
        "status": event.status.value if isinstance(event.status, LoginStatus) else event.status,
        "reason": event.reason,
        "ip": event.ip,
        "user_agent": event.user_agent,
        "browser": event.browser,
        "os": event.os,
        "device": event.device,
        "session_id": event.session_id,
        "logout_at": event.logout_at,
        "logout_reason": event.logout_reason,
    }


def list_events(
    session: Session,
    *,
    user_id: int | None = None,
    status: str | None = None,
    q: str | None = None,
    from_at: datetime | None = None,
    to_at: datetime | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[LoginEvent], int]:
    stmt = select(LoginEvent)
    if user_id is not None:
        stmt = stmt.where(LoginEvent.user_id == user_id)
    if status:
        stmt = stmt.where(LoginEvent.status == LoginStatus(status))
    if from_at is not None:
        stmt = stmt.where(LoginEvent.at >= from_at)
    if to_at is not None:
        stmt = stmt.where(LoginEvent.at <= to_at)
    if q:
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                LoginEvent.identifier.like(like),
                func.lower(LoginEvent.username).like(like),
                func.lower(LoginEvent.email).like(like),
                LoginEvent.ip.like(like),
                func.lower(LoginEvent.browser).like(like),
                func.lower(LoginEvent.os).like(like),
            )
        )
    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    rows = list(
        session.scalars(
            stmt.order_by(LoginEvent.at.desc(), LoginEvent.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return rows, total


def _count(
    session: Session, user_id: int, status: LoginStatus, since: datetime | None = None
) -> int:
    stmt = (
        select(func.count(LoginEvent.id))
        .where(LoginEvent.user_id == user_id)
        .where(LoginEvent.status == status)
    )
    if since is not None:
        stmt = stmt.where(LoginEvent.at >= since)
    return session.scalar(stmt) or 0


def _last(session: Session, user_id: int, status: LoginStatus) -> LoginEvent | None:
    return session.scalar(
        select(LoginEvent)
        .where(LoginEvent.user_id == user_id, LoginEvent.status == status)
        .order_by(LoginEvent.at.desc(), LoginEvent.id.desc())
    )


#: How many days the per-day series on a person's figures covers. A month is long enough to
#: read a rhythm off and short enough that every day still gets a bar.
DAILY_DAYS = 30


def daily_for(session: Session, user_id: int, *, days: int = DAILY_DAYS) -> list[dict]:
    """Sign-ins and failures per calendar day (UTC), oldest first, zero days included.

    A gap and a zero mean different things on a chart, and the gap is the one worth seeing —
    so every day in the window is present, and a day with nothing reads as nothing.
    """
    now = utcnow()
    start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    buckets: dict[str, dict] = {}
    for offset in range(days):
        day = (start + timedelta(days=offset)).date().isoformat()
        buckets[day] = {"day": day, "success": 0, "failed": 0, "locked": 0}
    rows = session.scalars(
        select(LoginEvent).where(LoginEvent.user_id == user_id, LoginEvent.at >= start)
    )
    for event in rows:
        bucket = buckets.get(event.at.date().isoformat())
        if bucket is None:
            continue
        status = event.status.value if isinstance(event.status, LoginStatus) else event.status
        if status in bucket:
            bucket[status] += 1
    return list(buckets.values())


def stats_for(session: Session, user: User) -> dict:
    """The account-level figures: totals, firsts, lasts, and the devices seen lately."""
    now = utcnow()
    last_ok = _last(session, user.id, LoginStatus.SUCCESS)
    last_bad = _last(session, user.id, LoginStatus.FAILED)
    first_ok = session.scalar(
        select(LoginEvent)
        .where(LoginEvent.user_id == user.id, LoginEvent.status == LoginStatus.SUCCESS)
        .order_by(LoginEvent.at.asc(), LoginEvent.id.asc())
    )
    recent = session.scalars(
        select(LoginEvent)
        .where(
            LoginEvent.user_id == user.id,
            LoginEvent.status == LoginStatus.SUCCESS,
            LoginEvent.at >= now - timedelta(days=30),
        )
        .order_by(LoginEvent.at.desc())
        .limit(200)
    )
    devices: dict[tuple[str, str, str], dict] = {}
    for event in recent:
        key = (event.browser, event.os, event.ip)
        entry = devices.setdefault(
            key,
            {
                "browser": event.browser,
                "os": event.os,
                "device": event.device,
                "ip": event.ip,
                "first_seen": event.at,
                "last_seen": event.at,
                "count": 0,
            },
        )
        entry["count"] += 1
        entry["first_seen"] = min(entry["first_seen"], event.at)
        entry["last_seen"] = max(entry["last_seen"], event.at)

    return {
        "user_id": user.id,
        "username": user.username,
        "total_success": user.login_count or _count(session, user.id, LoginStatus.SUCCESS),
        "total_failed": user.failed_login_count or _count(session, user.id, LoginStatus.FAILED),
        "total_locked": _count(session, user.id, LoginStatus.LOCKED),
        "failed_last_24h": _count(session, user.id, LoginStatus.FAILED, now - timedelta(days=1)),
        "success_last_7d": _count(session, user.id, LoginStatus.SUCCESS, now - timedelta(days=7)),
        "last_success_at": last_ok.at if last_ok else user.last_login_at,
        "last_success_ip": last_ok.ip if last_ok else user.last_login_ip,
        "last_success_device": (
            " on ".join(p for p in (last_ok.browser, last_ok.os) if p) if last_ok else ""
        ),
        "last_failed_at": last_bad.at if last_bad else user.last_failed_at,
        "last_failed_reason": last_bad.reason if last_bad else None,
        "first_login_at": first_ok.at if first_ok else user.first_login_at,
        "account_created_at": user.created_at,
        "locked_until": user.locked_until
        if (user.locked_until and user.locked_until > now)
        else None,
        "recent_devices": sorted(devices.values(), key=lambda d: d["last_seen"], reverse=True)[:10],
        "daily": daily_for(session, user.id),
    }


def overview(session: Session) -> dict:
    """Installation-wide figures for the people page: the shape of sign-ins lately."""
    now = utcnow()

    def total(status: LoginStatus, since: datetime | None = None) -> int:
        stmt = select(func.count(LoginEvent.id)).where(LoginEvent.status == status)
        if since is not None:
            stmt = stmt.where(LoginEvent.at >= since)
        return session.scalar(stmt) or 0

    day, week = now - timedelta(days=1), now - timedelta(days=7)
    distinct_week = (
        session.scalar(
            select(func.count(func.distinct(LoginEvent.user_id))).where(
                LoginEvent.status == LoginStatus.SUCCESS,
                LoginEvent.at >= week,
                LoginEvent.user_id.is_not(None),
            )
        )
        or 0
    )
    # Names that matched nobody, lately — the one figure that reads as *someone is guessing*.
    unknown_week = (
        session.scalar(
            select(func.count(LoginEvent.id)).where(
                LoginEvent.status == LoginStatus.FAILED,
                LoginEvent.reason == "unknown_user",
                LoginEvent.at >= week,
            )
        )
        or 0
    )
    return {
        "success_24h": total(LoginStatus.SUCCESS, day),
        "failed_24h": total(LoginStatus.FAILED, day),
        "locked_24h": total(LoginStatus.LOCKED, day),
        "success_7d": total(LoginStatus.SUCCESS, week),
        "failed_7d": total(LoginStatus.FAILED, week),
        "locked_7d": total(LoginStatus.LOCKED, week),
        "success_total": total(LoginStatus.SUCCESS),
        "failed_total": total(LoginStatus.FAILED),
        "locked_total": total(LoginStatus.LOCKED),
        "people_signed_in_7d": distinct_week,
        "unknown_names_7d": unknown_week,
    }


def prune(session: Session, *, days: int) -> int:
    """Drop attempt rows older than the retention window. The user counters are untouched."""
    cutoff = utcnow() - timedelta(days=max(1, int(days)))
    rows = list(session.scalars(select(LoginEvent.id).where(LoginEvent.at < cutoff)))
    if not rows:
        return 0
    for event_id in rows:
        event = session.get(LoginEvent, event_id)
        if event is not None:
            session.delete(event)
    return len(rows)
