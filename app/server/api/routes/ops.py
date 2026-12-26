"""Operations: proxies, jobs, reports, audit, backup.

Everything here answers a question the operator asks between runs — is anything degraded,
is the money real, when did that account change, and is there a backup.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ...config import MAX_PAGE_SIZE
from ...domain.errors import ValidationError
from ...infra.models import AuditEvent
from ...services import (
    device_permissions,
    notifications,
    onboarding,
    provider_accounts,
    proxies,
    proxy_provider,
    reporting,
)
from ...worker import enqueue
from ..deps import db_session, require_operator, require_permission, still_signed_in
from ..schemas import (
    AuditOut,
    NodeMavenIn,
    NoticeOut,
    OnboardingOut,
    Page,
    ProviderIn,
    ProviderOut,
    ProviderReverifyOut,
    ProxyCheckQueuedOut,
    ProxyCountsOut,
    ProxyHealthOut,
    ProxyIn,
    ProxyTestOut,
    TaskOut,
)

router = APIRouter(tags=["ops"])


def _moment(value: str) -> datetime:
    """A query-string date as a datetime, or a 422 that says what shape was wanted.

    ``datetime.fromisoformat`` straight off the URL was a 500 on ``?from_=yesterday``.
    """
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValidationError("Give the date as ISO-8601, like 2026-09-05T00:00:00Z.") from None


@router.get("/onboarding", response_model=OnboardingOut)
def onboarding_status(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> OnboardingOut:
    """Which of the six steps from an empty app to a live sale are done.

    The first read that finds both connections in also writes down that the setup is finished
    (`setup_done_at`), once. Nothing else is changed by it."""
    return OnboardingOut(**onboarding.status(session))


def _exits_asked_for(
    health: Literal["ok", "failing", "untested"] | None = None,
    saved: bool | None = None,
    kind: Literal["socks5", "http"] | None = None,
    provider: Literal["kookeey", "nodemaven"] | None = None,
    usage: Literal["in_use", "idle"] | None = None,
    q: str | None = Query(None, max_length=200),
) -> dict:
    """The filters of *Connects → Proxy*, asked of the database (D264): ``health`` (answering
    · failing, which is dead or degraded · untested), ``saved``, the protocol, the provider
    whose gateway the exit is, whether an account dials through it, and the search box."""
    return {
        "health": health,
        "saved": saved,
        "kind": kind,
        "provider": provider,
        "usage": usage,
        "q": q,
    }


@router.get("/proxies", response_model=list[ProxyHealthOut])
def list_proxies(
    asked: dict = Depends(_exits_asked_for),
    limit: int | None = Query(None, ge=1, le=proxies.EXITS_LISTED_MOST),
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[ProxyHealthOut]:
    """Host and port only. The credentials exist; they are never displayed.

    At most ``limit`` rows (500 when none is given, D264) of the exits the filters match: by
    host when they all fit, the failing first when they do not. ``GET /proxies/counts`` says
    how many there are.
    """
    return [ProxyHealthOut(**row) for row in proxies.summary(session, limit=limit, **asked)]


@router.get("/proxies/counts", response_model=ProxyCountsOut)
def count_proxies(
    asked: dict = Depends(_exits_asked_for),
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ProxyCountsOut:
    """How many exits are in service, by health, and how many the filters match (D264).
    Counted by the database: no exit is read to answer this."""
    return ProxyCountsOut(**proxies.counts(session, **asked))


@router.post(
    "/proxies/check",
    response_model=list[ProxyHealthOut],
    responses={202: {"model": ProxyCheckQueuedOut}},
    dependencies=[Depends(require_permission("settings.manage"))],
)
def check_proxies(session: Session = Depends(db_session), _: str = Depends(require_operator)):
    """Dial every exit in service now, and answer with the list — or, past what one request
    can dial (D264), queue the check in parts and answer 202 with how many were queued."""
    device_permissions.require_capability("Network Access")
    exits = proxies.counts(session)["total"]
    if exits > proxies.EXITS_CHECKED_NOW:
        queued, already = proxies.queue_check(session)
        return JSONResponse(
            status_code=202,
            content=ProxyCheckQueuedOut(
                queued=queued, exits=exits, already_queued=already
            ).model_dump(),
        )
    proxies.check_all(session)
    session.flush()
    return [ProxyHealthOut(**row) for row in proxies.summary(session)]


@router.post(
    "/proxies/test",
    response_model=ProxyTestOut,
    dependencies=[Depends(require_permission("settings.manage"))],
)
def test_proxy(payload: ProxyIn, _: str = Depends(require_operator)) -> ProxyTestOut:
    """Dial Telegram through an exit the operator typed, before it is saved. Writes nothing.

    A failed dial is still an answer — 200 with `ok: false` and the reason — because the
    operator asked a question and this is what the exit said.
    """
    device_permissions.require_capability("Network Access")
    result = proxies.try_exit(proxies.typed_exit(**payload.model_dump()))
    return ProxyTestOut(ok=result.ok, code=result.code, detail=result.detail, ms=result.ms)


@router.post(
    "/proxies",
    response_model=ProxyHealthOut,
    dependencies=[Depends(require_permission("settings.manage"))],
)
def save_proxy(
    payload: ProxyIn,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> ProxyHealthOut:
    """Test an exit and keep it for imported accounts (*Connects → Proxy*). One Telegram can
    not be reached through is refused with what the exit answered, and nothing is kept."""
    row = proxies.save(session, proxies.typed_exit(**payload.model_dump()), actor=actor)
    session.flush()
    return ProxyHealthOut(**proxies.describe(session, row))


@router.delete(
    "/proxies/{proxy_id}",
    response_model=ProxyHealthOut,
    dependencies=[Depends(require_permission("settings.manage"))],
)
def remove_proxy(
    proxy_id: int,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> ProxyHealthOut:
    """Take an exit off the list: retired, not deleted. 409 while an account still dials
    through it — removing it would hide those dials, not stop them."""
    row = proxies.remove(session, proxy_id, actor=actor)
    session.flush()
    return ProxyHealthOut(**proxies.describe(session, row))


@router.get("/proxy-provider", response_model=ProviderOut)
def proxy_provider_state(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> ProviderOut:
    """The proxy account card. A masked hint of the security name; neither half, ever."""
    return ProviderOut(**proxy_provider.state(session))


@router.post(
    "/proxy-provider/test",
    response_model=ProxyTestOut,
    dependencies=[Depends(require_permission("settings.manage"))],
)
def test_proxy_provider(
    payload: ProviderIn,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ProxyTestOut:
    """Dial Telegram through the gateway with an identity nobody has connected yet. Writes
    nothing; a failed dial is 200 with what the exit answered."""
    result = proxy_provider.try_identity(session, **payload.model_dump())
    return ProxyTestOut(ok=result.ok, code=result.code, detail=result.detail, ms=result.ms)


@router.post(
    "/proxy-provider",
    response_model=ProviderOut,
    dependencies=[Depends(require_permission("settings.manage"))],
)
def connect_proxy_provider(
    payload: ProviderIn,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> ProviderOut:
    """Test the identity and keep it, sealed: the very next kookeey dial uses it, ahead of
    the environment's. Refused, with the exit's own reason, when the gateway turns it away."""
    result = proxy_provider.connect(session, **payload.model_dump(), actor=actor)
    provider_accounts.reset()
    return ProviderOut(**result)


@router.delete(
    "/proxy-provider",
    response_model=ProviderOut,
    dependencies=[Depends(require_permission("settings.manage"))],
)
def disconnect_proxy_provider(
    session: Session = Depends(db_session), actor: str = Depends(require_operator)
) -> ProviderOut:
    """Forget the identity connected here; the environment's, if any, is what dials use next."""
    result = proxy_provider.disconnect(session, actor=actor)
    provider_accounts.reset()
    return ProviderOut(**result)


@router.get("/proxy-provider/accounts")
def proxy_provider_accounts(
    refresh: bool = False,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """What each connected proxy account has left — traffic, funds, plan — read from the
    provider's own API with the sealed credentials, kept two minutes; ``refresh`` asks again.
    Plus the last gateway check, if one was run. Nothing here is stored."""
    return provider_accounts.status(session, refresh=refresh)


@router.post(
    "/proxy-provider/{provider}/check",
    dependencies=[Depends(require_permission("settings.manage"))],
)
def proxy_provider_gateway_check(
    provider: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Dial Telegram once through the provider's gateway with the connected credentials — the
    connect dialog's *Test connection*, for an account already connected. Spends a little of
    the account's traffic, so it runs only when asked."""
    if provider not in ("kookeey", "nodemaven"):
        raise ValidationError(f"There is no proxy provider called {provider!r}.")
    return provider_accounts.check_gateway(session, provider)


@router.post(
    "/proxy-provider/nodemaven/test",
    response_model=ProxyTestOut,
    dependencies=[Depends(require_permission("settings.manage"))],
)
def test_nodemaven_provider(
    payload: NodeMavenIn,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ProxyTestOut:
    """Verify NodeMaven token and credentials against API."""
    device_permissions.require_capability("API Access")
    result = proxy_provider.try_nodemaven(session, **payload.model_dump())
    return ProxyTestOut(ok=result.ok, code=result.code, detail=result.detail, ms=result.ms)


@router.post(
    "/proxy-provider/nodemaven",
    response_model=ProviderOut,
    dependencies=[Depends(require_permission("settings.manage"))],
)
def connect_nodemaven_provider(
    payload: NodeMavenIn,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> ProviderOut:
    """Connect and seal NodeMaven credentials in vault."""
    result = proxy_provider.connect_nodemaven(session, **payload.model_dump(), actor=actor)
    provider_accounts.reset()
    return ProviderOut(**result)


@router.post(
    "/proxy-provider/{provider}/default",
    response_model=ProviderOut,
    dependencies=[Depends(require_permission("settings.manage"))],
)
def set_default_proxy_provider(
    provider: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> ProviderOut:
    """Make a connected proxy account the default — the one offered first where a proxy account
    is picked. An ordering: it moves no account and composes no exit by itself."""
    return ProviderOut(**proxy_provider.set_default(session, provider, actor=actor))


@router.delete(
    "/proxy-provider/nodemaven",
    response_model=ProviderOut,
    dependencies=[Depends(require_permission("settings.manage"))],
)
def disconnect_nodemaven_provider(
    session: Session = Depends(db_session), actor: str = Depends(require_operator)
) -> ProviderOut:
    """Disconnect NodeMaven provider."""
    result = proxy_provider.disconnect_nodemaven(session, actor=actor)
    provider_accounts.reset()
    return ProviderOut(**result)


@router.post(
    "/proxy-provider/reverify",
    response_model=ProviderReverifyOut,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def reverify_proxy_provider(
    provider: str = "kookeey",
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> ProviderReverifyOut:
    """Queue a verification for every account an exit of ``provider`` left unreachable — the same
    door as *Verify* on Inventory, so a row that cannot be dialled is skipped with its reason.
    ``?provider=nodemaven`` for NodeMaven's; Kookeey's when none is named, as an older page asks.
    409 ``proxy_provider.not_connected`` while that provider cannot fill an exit in here."""
    return ProviderReverifyOut(**proxy_provider.reverify(session, actor=actor, provider=provider))


@router.get("/reports/dashboard", response_model=dict)
def dashboard(
    tz_offset: int = 0,
    seller: str = "",
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """`tz_offset` is minutes to add to UTC to reach the operator's wall clock (Dhaka: 360).

    Without it the server can only measure a rolling window, and a tile that says *today* has
    to mean a calendar day or stop saying it (§199).

    `seller` scopes the money the way `/sales` does: a phone, `here` for every account the app
    still holds, or empty for every sale on the books. The screen sends the account it is
    following, so its tiles and the Sales page they link to count the same population."""
    return reporting.dashboard(
        session, tz_offset_minutes=max(-840, min(840, tz_offset)), seller=seller.strip()
    )


@router.get("/reports/decay", response_model=dict)
def decay(
    days: int = 30,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """How fast stock rots. The one metric that changes what is worth buying."""
    return reporting.decay(session, days=days)


@router.get("/reports/otp", response_model=list[dict])
def otp(session: Session = Depends(db_session), _: str = Depends(require_operator)) -> list[dict]:
    return reporting.otp_success(session)


@router.get(
    "/audit",
    response_model=Page[AuditOut],
    dependencies=[Depends(require_permission("audit.read"))],
)
def audit_log(
    entity: str | None = None,
    action: str | None = None,
    actor: str | None = None,
    q: str | None = None,
    from_: str | None = None,
    to: str | None = None,
    page: int = 1,
    page_size: int = 50,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Page[AuditOut]:
    """Why was this account signed out, which reply caused it, and who launched the run.

    Append-only and written in the same transaction as the change it describes, so this is
    the record that settles an argument about what happened. Paged and searchable, because
    the interesting entry is never on the first screen.
    """
    stmt = select(AuditEvent)
    if entity:
        stmt = stmt.where(AuditEvent.entity_type == entity)
    if action:
        stmt = stmt.where(AuditEvent.action.like(f"{action}%"))
    if actor:
        stmt = stmt.where(AuditEvent.actor == actor)
    if from_:
        stmt = stmt.where(AuditEvent.at >= _moment(from_))
    if to:
        stmt = stmt.where(AuditEvent.at <= _moment(to))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                AuditEvent.action.like(like),
                AuditEvent.entity_id.like(like),
                AuditEvent.entity_type.like(like),
                AuditEvent.actor.like(like),
                AuditEvent.note.like(like),
            )
        )

    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    page = max(1, page)
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))
    rows = session.scalars(
        stmt.order_by(AuditEvent.at.desc(), AuditEvent.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )

    return Page[AuditOut](
        items=[
            AuditOut(
                id=event.id,
                at=event.at,
                actor=event.actor,
                action=event.action,
                entity_type=event.entity_type,
                entity_id=event.entity_id,
                run_id=event.run_id,
                before=event.before,
                after=event.after,
                note=event.note,
            )
            for event in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get(
    "/audit/actions",
    response_model=list[str],
    dependencies=[Depends(require_permission("audit.read"))],
)
def audit_actions(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> list[str]:
    """The action names actually present, so the filter offers real choices."""
    return sorted(row for row in session.scalars(select(AuditEvent.action).distinct()) if row)


@router.get("/notifications", response_model=list[NoticeOut])
def list_notifications(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> list[NoticeOut]:
    """Everything currently asking for a person, worst first."""
    return [NoticeOut(**row) for row in notifications.collect(session)]


@router.post(
    "/backup",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("settings.manage"))],
)
def run_backup(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> TaskOut:
    """Encrypt or move the result off this machine — it is a full credential copy."""
    return TaskOut.model_validate(enqueue(session, "backup", {}))


@router.get("/events")
async def events(
    request: Request,
    last_event_id_header: str | None = Header(
        default=None,
        alias="Last-Event-ID",
        description=(
            "The `id:` of the last frame received on an earlier stream. The stream carries "
            "on from there instead of from now. A browser's EventSource sends it by itself."
        ),
    ),
    last_event_id: str | None = Query(
        default=None,
        description="The same position, for a client that cannot set the header.",
    ),
    _: str = Depends(require_operator),
):
    """Live events, server-sent (**D58**). One direction, cookie-authenticated, same origin.

    ``hello`` first, then ``price.updated`` · ``price.alert`` · ``sale.recorded`` ·
    ``run.finished`` as the tables change, and a comment line every fifteen quiet seconds.
    The browser treats each as *refetch this*, never as the fact itself; if the stream drops
    the timers are still there and every screen stays correct. No command travels this way.

    **It can be picked up where it left off** (review §7 item 4). Every frame carries an
    ``id:``; open a stream with the last one received and what happened in between arrives
    first. At least once: a look cut short is sent again whole. ``hello.resumed`` says whether
    the position could be used, and ``hello.not_replayed`` names the two kinds of event that
    are found by comparing and so are not replayed.
    """
    from fastapi.responses import StreamingResponse

    from ...services import live

    return StreamingResponse(
        # Asked again on every poll, so the stream ends with the session that opened it.
        live.stream(
            request.is_disconnected,
            still_allowed=still_signed_in(request),
            last_event_id=last_event_id_header or last_event_id,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
