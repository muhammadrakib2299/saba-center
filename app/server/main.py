"""The application: API, worker and static frontend in one process.

One process, one port, one log. The worker runs in the same event loop as the API
because the work is I/O-bound conversation, and because a second process to protect a
few hundred dollars of stock is not a trade worth making until it is.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, worker
from .api import errors, idempotent, openapi, reference
from .api.delivery_guard import DeliveryGuard
from .api.deps import (
    SESSION_COOKIE,
    VIA_PROXY,
    is_local,
    request_allowed,
    require_operator,
)
from .api.routes import (
    accounts,
    ai,
    approvals,
    buyers,
    cleanup,
    desktop,
    device_permissions,
    health,
    hub,
    imports,
    mcp,
    me,
    network,
    ops,
    sales,
    sellers,
    selling,
    site_settings,
    tglab,
    users,
    window,
)
from .api.routes import api_keys as api_key_routes
from .api.routes import auth as auth_routes
from .config import get_settings
from .domain.errors import LockedError, NotFoundError
from .infra import center as gateway
from .infra.db import iso_millis, session_scope, utcnow
from .infra.logging import address_for_the_log, configure_logging, get_logger
from .schema import ensure_schema
from .services import app_settings, audit, live, settlement, task_triage
from .services import auth as auth_service

# Aliased: `selling` in this module is already the *router* imported above, and shadowing
# it with the service silently broke `include_router` at import time.
from .services import selling as selling_service
from .services.buyers import seed_buyers

log = get_logger("app")


#: Kept as a name because the timestamp tests and this module's own response class both read
#: it, but there is now exactly one implementation, in ``infra.db`` — the same one the
#: database is written with.
_iso_milliseconds = iso_millis


class FixedWidthJSONResponse(JSONResponse):
    """The app's default response. It is the **second** of two guards, not the only one.

    It was written to be the only one, and that was the bug. FastAPI serialises a route's
    return value *through its response model* before any response class is reached, so a
    ``response_model`` endpoint — which is nearly all of them — arrives here as a dict whose
    datetimes are already strings, and ``custom_encoder`` finds nothing left to convert. The
    rule this class exists to enforce was not being enforced anywhere: timestamps went out in
    Pydantic's spelling, including ``…T15:31:21Z`` with the zero fraction dropped, which is
    exactly the pair that sorts backwards as text in ``/audit``.

    The field type ``api.schemas.Utc`` is what actually enforces it now. This still earns its
    place for the routes that hand back a plain dict or a raw value, where nothing has been
    through a model at all.
    """

    def render(self, content: object) -> bytes:
        return json.dumps(
            jsonable_encoder(content, custom_encoder={datetime: _iso_milliseconds}),
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")


_worker_task: asyncio.Task | None = None
_stop_event: asyncio.Event | None = None


class ActorContext:
    """Names the person behind every request, before anything else runs.

    ``audit.record`` fills in ``actor`` from a context variable. It cannot be set inside a
    dependency: FastAPI runs sync dependencies and sync route handlers in worker threads,
    each with a *copy* of the request's context, so a value set in one never reaches the
    next. A pure ASGI middleware runs in the request's own context, and every copy taken
    afterwards inherits what it set. One in-memory lookup per request, no database.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        cookie_header = next(
            (value for key, value in scope.get("headers", ()) if key == b"cookie"), b""
        ).decode("latin-1")
        token = None
        for part in cookie_header.split(";"):
            name, _, value = part.strip().partition("=")
            if name == SESSION_COOKIE:
                token = value
                break
        reset = audit.current_actor.set(_actor_for(scope, token))
        try:
            await self.app(scope, receive, send)
        finally:
            audit.current_actor.reset(reset)


def _actor_for(scope, cookie_token: str | None) -> str | None:
    """Who is behind this request, for the audit log — a person, or a program (**D75**).

    The key is checked here rather than in the dependency for the reason the class above
    exists: this is the only place that runs in the request's own context, so it is the only
    place whose contextvar the audit write will actually see.

    Cookie first, because that is every request the browser makes and it costs no query. A
    key is looked at only when there is no session, so the ordinary path is unchanged.
    """
    from .services import api_keys

    named = auth_service.actor_for_token(cookie_token)
    if named is not None:
        return named

    headers = dict(scope.get("headers", ()))
    presented = headers.get(b"authorization", b"").decode("latin-1")
    token = (
        presented[7:].strip()
        if presented[:7].lower() == "bearer "
        else headers.get(b"x-api-key", b"").decode("latin-1").strip()
    )
    if not token:
        return None
    try:
        return api_keys.actor_for(token)
    except Exception:  # pragma: no cover - naming the actor must never fail a request
        return None


class SecurityHeaders:
    """The headers a browser needs to be told, on every response (§226).

    The loopback guard below stops another *origin* reaching this API. It cannot stop a script
    that is already running **inside** the page — a compromised npm dependency in the bundle —
    from doing whatever the page can do, and this page can see decrypted account data. A
    content-security policy is the control for that, and it was the one missing piece of the
    browser-side story.

    The policy is as tight as this app can actually be, because it has no third-party anything:

    * ``default-src 'self'`` — nothing loads from another origin, so an injected
      ``<script src="https://…">`` fails before it fetches.
    * ``connect-src 'self'`` — and nothing *sends* to another origin either, which is the half
      that matters for exfiltration.
    * ``style-src 'self' 'unsafe-inline'`` — Vite emits inline styles; scripts do not get the
      same licence.
    * ``frame-ancestors 'none'`` — the modern spelling of `X-Frame-Options: DENY`; both are
      sent because both are still read.
    * ``object-src 'none'``, ``base-uri 'self'``, ``form-action 'self'`` — the three that close
      the usual dangling-markup tricks.

    No HSTS: this app is http on loopback by design (see docs/ASSESSMENT.md §1), and an HSTS
    header on a hostname the operator also uses elsewhere would be a footgun with no upside.
    """

    #: Kept as a dict so the test can read the policy rather than a rendered string.
    HEADERS = {
        "content-security-policy": (
            "default-src 'self'; connect-src 'self'; img-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; font-src 'self' data:; script-src 'self'; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        ),
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
        "referrer-policy": "no-referrer",
        "cross-origin-opener-policy": "same-origin",
        "cross-origin-resource-policy": "same-origin",
        "permissions-policy": "geolocation=(), microphone=(), camera=(), payment=()",
    }

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                present = {key.lower() for key, _ in headers}
                for name, value in self.HEADERS.items():
                    if name.encode() not in present:
                        headers.append((name.encode(), value.encode()))
            await send(message)

        await self.app(scope, receive, with_headers)


class TrustedProxy:
    """Server mode (**D125**): take one proxy's word for who is calling, and mark what it sent.

    On a server the app is reached through a reverse proxy, so the connection always comes
    from the proxy and the caller's own address is in ``X-Forwarded-For``. Two things follow,
    and both are decided here, before anything else runs:

    * **who is calling** — the last address in that header, which is the one the proxy itself
      added; whatever a browser wrote before it is the browser's claim and is not read. With
      no usable header the proxy's own address stands, which is at least true;
    * **that it came through the proxy at all** (:data:`deps.VIA_PROXY`) — what lets the
      public address in (``deps.is_public_request``) and what stops such a request ever being
      taken for this machine (``deps.is_local_request``).

    Only the address named in ``TGSELL_TRUSTED_PROXY`` is believed. Anybody else who sends the
    header — a neighbour on the server's network, a port opened by mistake — is the address
    they connected from and nothing more. On a PC no proxy is named and this does nothing.

    uvicorn's own handling of the header stays as it is and stays on ``127.0.0.1`` alone
    (``serving.config``): that is the tunnel's, and a tunnel's requests are not the public.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] in ("http", "websocket"):
            # Written on every request, so nothing upstream of this can have set it.
            scope[VIA_PROXY] = False
            proxy = get_settings().trusted_proxy
            client = scope.get("client")
            if proxy and client and client[0] == proxy:
                scope[VIA_PROXY] = True
                caller = _forwarded_for(scope)
                if caller is not None:
                    scope["client"] = (caller, 0)
        await self.app(scope, receive, send)


def _forwarded_for(scope) -> str | None:
    """The address the proxy says it is forwarding for: the last one in ``X-Forwarded-For``."""
    import ipaddress

    values = [
        value.decode("latin-1")
        for key, value in scope.get("headers", ())
        if key == b"x-forwarded-for"
    ]
    last = ",".join(values).rsplit(",", 1)[-1].strip()
    try:
        return str(ipaddress.ip_address(last))
    except ValueError:
        return None


class LoopbackOnly:
    """Refuse a request addressed to any host but this machine — on **every** route.

    ``deps._check_host`` did this for the routes behind ``require_operator``, which left the
    sign-in and unlock routes, ``/health`` and the static shell answering to any ``Host`` at
    all. Under DNS rebinding that is the whole attack surface: a page the operator's browser
    loads points a name it controls at 127.0.0.1, and from then on it is same-origin with this
    app — free to burn the five passphrase attempts, lock every local browser out for fifteen
    minutes with wrong passwords, read ``data_dir`` off ``/health``, or ask the shell route for
    a file. One check, before routing, closes all of it; the dependency stays as belt and
    braces. Pure ASGI, like ``ActorContext``, and for the same reason: it has to run before
    anything else does.

    The one exception is the account delivery routes (``deps.REMOTE_ROUTES``), which a device
    on the WiFi or a partner through the saved tunnel may reach — with a key, which the route
    itself checks. A key alone used to open every ``/api/v1/`` path here, unvalidated, so
    ``?monkey=1`` on a rebinding host reached the sign-in routes and ``/system/window/stop``.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            host = next(
                (value for key, value in scope.get("headers", ()) if key == b"host"), b""
            ).decode("latin-1")
            path = str(scope.get("path") or "/")
            client = scope.get("client")
            if not request_allowed(
                scope.get("method", "GET"),
                path,
                client[0] if client else None,
                host,
                via_proxy=bool(scope.get(VIA_PROXY)),
            ):
                _note_refusal(host, path, client[0] if client else None)
                response = errors.problem(
                    status=403,
                    code="request.csrf",
                    title="That request was blocked",
                    detail=(
                        "This app only answers on 127.0.0.1. Other devices may only deliver "
                        "accounts, through the upload portal or the import API."
                    ),
                    instance=path,
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


#: ``host -> when it was last written down``. A refused request used to leave no trace at
#: all, so a tunnel being probed or a key being sprayed was invisible in ``app.jsonl``. One
#: line a minute per name: enough to see it, not enough for a port scan to fill the log.
_refusals_noted: dict[str, float] = {}


def _note_refusal(host: str, path: str, client: str | None) -> None:
    now = time.monotonic()
    key = host or "(no host)"
    if now - _refusals_noted.get(key, 0.0) < 60:
        return
    _refusals_noted[key] = now
    log.warning("request.refused", host=key, path=address_for_the_log(path), client=client or "")


WEB_DIST = Path(__file__).resolve().parents[1] / "web" / "dist"


def worker_is_running() -> bool:
    """Is there a worker *taking work* — not merely a worker-shaped object that exists.

    The second half is new, and it is the whole lesson of §231. ``_worker_task`` being alive
    was the entire test, and a loop whose every claim raises is alive by that measure: it
    catches, logs, sleeps half a second and tries again, for ever. For **1h29m** this function
    answered ``True`` about a worker that had not claimed a single task in that whole time, and
    every screen that asks it repeated the lie in its own words — the import panel said the
    worker was *"busy with 110 other jobs"* when it was busy with none of them.

    A claim that has failed continuously is not a slow worker, it is a stopped one, and the
    honest answer is the one the UI already knows how to draw: ``stalledNoWorker`` puts
    *"Queued, but nothing is running it"* on the import, which is both true and actionable.
    See :func:`app.server.worker.claim_stall`.
    """
    from .worker import claim_stall

    if _worker_task is None or _worker_task.done():
        return False
    return not claim_stall()


def _size_worker_threads() -> None:
    """Give this loop a thread pool wide enough for every lane at once (**D74**).

    Every in-flight task occupies one thread — ``worker.loop`` runs each through
    ``asyncio.to_thread`` — and the pool ``asyncio.to_thread`` reaches for by default holds
    ``min(32, cpu_count + 4)``. With the lanes at their default widths that is thirteen
    threads of work plus the fill and the scheduler tick, which on a four-core machine is
    already more than the eight the default would give: the lanes would be *configured* wide
    and *silently* narrow, with tasks queued inside the executor where nothing on any screen
    can see them.

    So the pool is sized from the lanes themselves, with headroom for the fill, the scheduler
    tick and the odd shutdown. Starlette's own threadpool for sync routes is anyio's, with its
    own limiter — untouched by this, which is why setting the asyncio default here is safe.
    """
    from concurrent.futures import ThreadPoolExecutor

    from .lanes import LANES, configured_width

    width = sum(configured_width(lane) for lane in LANES) + 8
    executor = ThreadPoolExecutor(
        max_workers=max(16, min(width, 128)), thread_name_prefix="tgsell-lane"
    )
    asyncio.get_running_loop().set_default_executor(executor)
    log.info("startup.worker_threads", threads=executor._max_workers)


#: How long a stop waits for the worker, a running task's grace inside it
#: (``worker.SHUTDOWN_GRACE_SECONDS``). It comes after uvicorn's wait for requests still open
#: (``serving.SHUTDOWN_TIMEOUT_SECONDS``), and the installed app's window waits for both before
#: it ends its server outright (``desktop/stop.cjs``, D238).
WORKER_STOP_SECONDS = 10


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    global _worker_task, _stop_event

    settings = get_settings()
    configure_logging(settings)
    settings.ensure_dirs()
    ensure_schema()

    from .cli import check_runtime_imports

    for problem in check_runtime_imports():
        log.error("startup.dependency_missing", detail=problem)

    # The load-bearing device capabilities (file/database/config access) must be granted, or the
    # app cannot read its own data. When first-run setup never ran, nothing is withheld and this
    # passes; when the operator explicitly turned one off, say so loudly so they can re-grant it.
    from .services import device_permissions

    missing_core = device_permissions.verify_core_capabilities()
    if missing_core:
        log.warning("startup.core_capabilities_withheld", missing=", ".join(missing_core))

    # The installed app's data folder was renamed (2026-11-29): what this copy wrote down under
    # the old name follows it, before anything reads a path. Nothing for any other copy.
    #
    # It must never be what stops the app starting (D253). 0.2.4 reaches every installed PC by
    # itself and a copy that has moved its data cannot be taken back, so a start that raised
    # here -- a database an older server still holds, a row nobody foresaw -- would lock the
    # PC out at every start. What it had changed is rolled back with its transaction
    # (`session_scope`), the failure is written down, and the app starts; the next start
    # follows again, and what is already under the new folder is left as it is.
    from .services import data_folder

    try:
        with session_scope() as session:
            followed = data_folder.follow(session)
    except Exception as error:
        followed = {}
        log.error(
            "data_folder.follow_failed",
            error_type=type(error).__name__,
            error=str(error)[:2000],
        )
    if followed:
        # A Backup folder read before this, under the old name, is not answered from memory
        # (`app_settings` keeps what it read for a moment).
        app_settings.reset_cache()

    reclaimed = worker.recover_stale_leases()
    if reclaimed:
        log.info("startup.leases_reclaimed", count=reclaimed)

    # Nothing is ever re-sent automatically: ambiguity stops and asks (I9).
    recovery = settlement.recover()
    if any(recovery.values()):
        log.warning("startup.recovery", **{k: len(v) for k, v in recovery.items()})

    # A run whose process died never wrote its own ending, so the row stayed `running` or
    # `stopping` for ever — badged as live on three screens and blocking the connected
    # account's removal, with nothing able to stop it. The third of the three recoveries this
    # block does, and the last one that had no owner.
    interrupted = selling_service.recover_abandoned_runs()
    if interrupted:
        log.warning("startup.runs_interrupted", count=len(interrupted))

    # The fourth: work that died. A dead task is evidence and stays dead, but the *account*
    # behind it should not be stranded by it — 19 dead sign-outs and 17 dead password resets
    # on this machine all carried one Telegram sentence nobody had acted on (§224). Run here
    # as well as hourly, because the hourly job needs a worker and this needs none.
    with session_scope() as session:
        triaged = task_triage.triage(session)
    if triaged["filed"] or triaged["requeued"]:
        log.warning(
            "startup.dead_tasks_triaged",
            filed=len(triaged["filed"]),
            requeued=len(triaged["requeued"]),
        )

    # The automatic checks that are off leave the queue (2026-10-18): the operator runs them
    # from the UI. Off *now*, kind by kind — the ladder is one only while its switch is off
    # (D175), so a pass queued before a restart runs after it while the switch is on.
    with session_scope() as session:
        from sqlalchemy import update

        from .domain.states import TaskState
        from .infra.models import Task
        from .jobs import checks_off_now

        cancelled = session.execute(
            update(Task)
            .where(
                Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
                Task.kind.in_(checks_off_now()),
            )
            .values(
                state=TaskState.DEAD,
                last_error="Automated background health check disabled; operator handles manually from UI.",
                acknowledged_at=utcnow(),  # withdrawn, not given up (`Task.withdraw`)
            )
        )
        if cancelled.rowcount:
            log.info("startup.auto_checks_cancelled", count=cancelled.rowcount)

    with session_scope() as session:
        if auth_service.autounlock_from_settings(session):
            log.warning("startup.autounlocked", reason="TGSELL_PASSPHRASE is set")
        # The server's own copy of the vault key exists only while TGSELL_SERVER_OPENS_VAULT
        # says so (D129). Turned off, what it gave is taken back here, at the first moment.
        from .services import server_vault

        if server_vault.forget_unless_wanted(session):
            log.warning("startup.server_copy_removed", reason="TGSELL_SERVER_OPENS_VAULT is off")
        # The proxy account connected on Connects → Proxy (todo.md §7). Every kookeey dial
        # resolves with it from memory, so it is read once here, still sealed.
        from .services import proxy_provider

        if proxy_provider.load(session):
            log.info("startup.proxy_provider_loaded", provider=proxy_provider.PROVIDER)
        seeded = seed_buyers(session)
        if seeded:
            log.info("startup.buyers_seeded", keys=",".join(seeded))
        # The first start of an update is noted, for the sign-in screen to say what it brought.
        from .services import updates

        just = updates.note_this_version(session)
        if just:
            log.info("startup.updated", version=just["version"], previous=just.get("from"))
        # A pinned channel with no public @name can only be read by an account that already
        # follows it. The seeds have always known the names; rows auto-attached from a chat
        # scan took an empty one from the dialog and kept it. Idempotent, and it only ever
        # fills a blank.
        from .services.buyers import backfill_channel_handles

        filled = backfill_channel_handles(session)
        if filled:
            log.info("startup.channel_handles_backfilled", count=filled)
        # The default is a connected account (D56). A flag left on a signed-out one is moved
        # here, once, so the pages that follow the default follow somebody who is there.
        from .services.sellers import repair_default

        moved = repair_default(session)
        if moved:
            log.info("startup.default_account_repaired", phone=moved)

    _size_worker_threads()
    # The live streams were told to end when this process last stopped serving (bugs.md §1);
    # a process that serves again — the tests do — must let them run.
    live.reopen_streams()
    _stop_event = asyncio.Event()
    _worker_task = (
        asyncio.create_task(worker.loop(_stop_event), name="tgsell-worker")
        if settings.worker_enabled
        else None
    )
    log.info(
        "startup.ready",
        version=__version__,
        data_dir=str(settings.data_dir),
        safe_mode=app_settings.safe_mode(),
    )

    try:
        yield
    finally:
        if _stop_event is not None:
            _stop_event.set()
        if _worker_task is not None:
            with contextlib.suppress(asyncio.CancelledError, TimeoutError):
                await asyncio.wait_for(_worker_task, timeout=WORKER_STOP_SECONDS)
        # Close any TG Lab exit bridges still open, so their loopback ports do not outlive the app.
        with contextlib.suppress(Exception):
            from .services.exit_bridge import stop_all

            stop_all()
        log.info("shutdown.complete")


#: Where a browser that came for the API reference with no session is sent: the front page,
#: which signs it in, with the gate told to go on to the reference after (``afterSignIn.ts``).
REFERENCE_AFTER_SIGN_IN = "/?then=api-reference"


def create_app() -> FastAPI:
    app = FastAPI(
        title="Saba Center",
        version=__version__,
        description=(
            "Inventory, prices, selling and the books for Telegram accounts — the same API "
            "every screen of the app is built on."
        ),
        lifespan=lifespan,
        # FastAPI's own pages — Swagger UI here, ReDoc at /redoc — load from a CDN and start
        # with an inline script, which `SecurityHeaders` below refuses: both were blank from
        # §226 on, and Help → API reference opened one. The reference is rendered by the app
        # instead, script-free and read-only (`api/reference.py`, todo.md §11).
        docs_url=None,
        redoc_url=None,
        # The document is served by the route below, not by FastAPI's own, so that it can ask
        # who is reading it (**D125**).
        openapi_url=None,
        default_response_class=FixedWidthJSONResponse,
        # An operation is named after its function, not after its address (`api/openapi.py`).
        generate_unique_id_function=openapi.operation_id,
    )

    def reads_the_document(request: Request) -> None:
        """The API document holds no secret, but it is a map of every door the app has. On this
        machine it is read freely, as it always was — by a person, and by a program finding
        its tools (D110). At a public address a stranger has no use for it that is ours to
        serve, so there it is read by somebody signed in (**D125**)."""
        if not is_local(request):
            require_operator(request)

    @app.get("/api/openapi.json", include_in_schema=False)
    def api_document(_: None = Depends(reads_the_document)) -> JSONResponse:
        return JSONResponse(app.openapi())

    @app.get("/api/docs", include_in_schema=False, response_model=None)
    def api_reference(request: Request) -> HTMLResponse | RedirectResponse:
        settings = get_settings()
        try:
            reads_the_document(request)
        except LockedError:
            # A browser with no session here, on a server: a PC's Help opens center's reference
            # in the person's own browser (D240), which may never have signed in to center. It
            # was answered with a bare 401 in JSON, *The vault is locked*, which nobody can act on.
            # It is sent to the front page to sign in, and the gate takes it on to the reference
            # once the person is in (`afterSignIn.ts`). A program, which asks for no page, is
            # still told in JSON.
            if "text/html" not in request.headers.get("accept", ""):
                raise
            return RedirectResponse(REFERENCE_AFTER_SIGN_IN, status_code=303)
        if not settings.server_mode:
            # SP-02, D219: the reference opens with what a partner's key reaches (D214), and keys
            # are center.sabamobela.com's. The desktop app sends whoever asks there. Its API
            # document (`/api/openapi.json`) stays: the local MCP server makes its tools from it.
            # The address is the one the session gives the screens, made in one place: an address
            # that may not be used is offered to nobody, a program included (install review,
            # second pass).
            where = gateway.api_reference_url()
            if where is None:
                raise NotFoundError(
                    "This PC's API reference is center.sabamobela.com's, and the sign-in "
                    "server's address set here may not be used (TGSELL_CENTER_URL)."
                )
            return RedirectResponse(where, status_code=307)
        # Rendered on first ask and kept: the routes do not change while the process runs.
        page = getattr(app.state, "reference_page", None)
        if page is None:
            page = app.state.reference_page = reference.render(app.openapi())
        return HTMLResponse(page)

    errors.install(app)
    # Innermost, so it wraps the routes and nothing else: it hashes a named request's body
    # on the way in and keeps its answer once the app has finished with it (review §7 item 3).
    idempotent.install(app)
    app.add_middleware(ActorContext)
    # Inside the loopback guard, so a remote delivery is asked where it is from before what it
    # carries: a key and a body it may send, judged on the headers before the body is read.
    app.add_middleware(DeliveryGuard)
    # Added before the headers, so it still runs before anyone is named: the host is checked
    # ahead of routing, as it has been since it was written.
    app.add_middleware(LoopbackOnly)
    # Outside the guard, because the guard asks what this decides: who is really calling, and
    # whether the server's own proxy sent them (**D125**). It does nothing on a PC.
    app.add_middleware(TrustedProxy)
    # Added last, so it is the **outermost** wrapper and sees every response on its way out —
    # including the 403 the guard above short-circuits with, which is still a response a
    # browser renders and still wants a policy on it.
    app.add_middleware(SecurityHeaders)

    api_prefix = "/api/v1"
    app.include_router(health.router, prefix=api_prefix)
    app.include_router(auth_routes.router, prefix=api_prefix)
    app.include_router(accounts.router, prefix=api_prefix)
    app.include_router(imports.router, prefix=api_prefix)
    app.include_router(buyers.router, prefix=api_prefix)
    app.include_router(sales.router, prefix=api_prefix)
    app.include_router(selling.router, prefix=api_prefix)
    app.include_router(ops.router, prefix=api_prefix)
    app.include_router(sellers.router, prefix=api_prefix)
    app.include_router(site_settings.router, prefix=api_prefix)
    app.include_router(cleanup.router, prefix=api_prefix)
    app.include_router(users.router, prefix=api_prefix)
    app.include_router(api_key_routes.router, prefix=api_prefix)
    app.include_router(me.router, prefix=api_prefix)
    app.include_router(tglab.router, prefix=api_prefix)
    app.include_router(window.router, prefix=api_prefix)
    app.include_router(window.controls, prefix=api_prefix)
    app.include_router(window.launcher, prefix=api_prefix)
    app.include_router(device_permissions.router, prefix=api_prefix)
    app.include_router(network.router, prefix=api_prefix)
    app.include_router(approvals.router, prefix=api_prefix)
    app.include_router(hub.router, prefix=api_prefix)
    # D259: a member's own desktop, signed in, asks for its connections (the server copy only).
    app.include_router(desktop.router, prefix=api_prefix)
    app.include_router(ai.router, prefix=api_prefix)
    # The remote MCP server (H-50, D233): center.sabamobela.com's, for an agent with a key.
    app.include_router(mcp.router, prefix=api_prefix)
    # Every route is in: the document can now say what each one needs, and what a refusal
    # really looks like (review §7 item 2).
    openapi.install(app)

    from .services import upload_portal

    # (D255) The delivery page is ``/upload/<key>``: drawn for a key that is live and may
    # deliver, and nothing -- the same bare 404 -- for ``/upload`` itself or any other key.
    @app.api_route("/upload", methods=["GET", "HEAD"], include_in_schema=False)
    async def upload_without_a_key() -> Response:
        return upload_portal.nothing_here()

    @app.api_route("/upload/{key}", methods=["GET", "HEAD"], include_in_schema=False)
    def upload_page(request: Request, key: str) -> Response:
        # Not `async`: the key is read from the database, which must not hold the event loop.
        try:
            opens = upload_portal.opens(key)
        except Exception as error:
            # A database that would not answer is a miss like any other: never the app's error
            # page, and never the key in the log (the review of D255).
            log.warning(
                "upload_page.unchecked",
                path=address_for_the_log(request.url.path),
                error=type(error).__name__,
            )
            opens = False
        if not opens:
            return upload_portal.nothing_here()
        return upload_portal.portal_response()

    @app.api_route("/upload/{rest:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def upload_anything_else(rest: str) -> Response:
        # `/upload/`, `/upload/<key>/more`: the same nothing, whatever else is served here.
        return upload_portal.nothing_here()

    if WEB_DIST.is_dir():
        # Mounted only when it is really there. `StaticFiles` raises at *construction* if the
        # directory is missing, so `create_app()` — and with it the API, the worker and the
        # tests — died on a `dist/` that had an `index.html` but no `assets/`. That is not a
        # hypothetical: `npm run build` empties the directory before rewriting it, so any
        # start during a rebuild hit it, and five tests errored that way on 2026-08-31.
        # The UI degrading is survivable; the server refusing to exist is not.
        if (WEB_DIST / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa(full_path: str):
            # This route is last, so it is what an unknown /api/ path falls through to. It
            # must answer as the API does — a bare {"detail": ...} has no `code`, and the
            # client switches on `code`, so the UI would show "undefined" and no reason.
            # (D255) Under /upload there is the page of a key that opens it, and nothing else:
            # never the app's shell, which would say what this address belongs to.
            shape = full_path.strip("/").lower()
            if shape == "upload" or shape.startswith("upload/"):
                return upload_portal.nothing_here()
            if full_path.startswith("api/"):
                return errors.problem(
                    status=404,
                    code="request.not_found",
                    title="No such endpoint",
                    detail=f"There is no endpoint at /{full_path}.",
                    instance=f"/{full_path}",
                )
            # Only a file that is actually *inside* ``dist/``. ``WEB_DIST / full_path`` was
            # the whole test, and pathlib answers a drive-absolute path by replacing the base:
            # ``dist / "C:/x/.env"`` is ``C:\x\.env``, and ``dist / "../../.env"`` is the
            # repository's own. ``is_file()`` was true for both, so this route handed out
            # ``app.db``, ``.env`` and every session file in the vault to anything that
            # could reach the port — no session, no host check. Resolve, then keep only what
            # sits under the folder; everything else is the shell, as any unknown path is.
            candidate = WEB_DIST / full_path
            try:
                resolved = candidate.resolve()
            except (OSError, RuntimeError):
                resolved = None
            if (
                full_path
                and resolved is not None
                and resolved.is_relative_to(WEB_DIST)
                and resolved.is_file()
            ):
                return FileResponse(resolved)
            # A file the app does not have is not the app's page (todo item 4, 2026-12-09):
            # `/.env`, `/.git/config` and `/sitemap.xml` answered 200 with the shell, which
            # reads to a scanner as a file found. A dot-segment, or a last segment with a dot in
            # it, is never one of the screens' routes (`App.tsx`): those are 404.
            segments = [part for part in full_path.split("/") if part]
            if any(part.startswith(".") for part in segments) or (segments and "." in segments[-1]):
                return Response(status_code=404)
            # The shell must always be revalidated.
            #
            # It names the bundle by content hash, so a *stale* shell points at an asset a
            # rebuild has replaced — and the page renders blank, with nothing in the console
            # to explain it. `FileResponse` sends `etag` and `last-modified` but no
            # `Cache-Control`, and a response with neither a directive nor an explicit expiry
            # is heuristically cached by every browser. So a UI update left an already-open
            # tab white until someone thought to hard-reload. Seen on 2026-08-31, mid-import.
            #
            # `no-cache` is "revalidate", not "do not store": the ETag above makes that a 304
            # on the ordinary path. The hashed assets under /assets keep caching normally —
            # their names change when their contents do, which is the whole point of them.
            return FileResponse(WEB_DIST / "index.html", headers={"Cache-Control": "no-cache"})
    else:

        @app.get("/", include_in_schema=False)
        async def no_frontend() -> JSONResponse:
            return JSONResponse(
                {
                    "app": "Saba Center",
                    "version": __version__,
                    "note": "The frontend is not built yet. Run: cd app/web && npm install && npm run build",
                    "api": "/api/docs",
                }
            )

    return app


app = create_app()
