"""Request-scoped dependencies: the session, the person, the permission, and the CSRF guard.

The app listens on every interface so a device on the WiFi can deliver accounts, but only
this machine is served (:func:`request_allowed`; other devices reach the delivery routes and
nothing else). Even so, "localhost" is not a security boundary: any page the operator's
browser loads can reach ``127.0.0.1``. So mutating requests need both a session cookie
(``SameSite=Strict``) and a custom header, and the ``Host`` must be loopback — together that
defeats classic CSRF and DNS rebinding (T5).

Three dependencies, in order of how much they ask:

* :func:`require_operator` — *anyone signed in*. Returns the actor's name, which is what
  every route that existed before people took as ``actor: str``. Unchanged shape, so a
  hundred routes did not need touching to learn who was calling.
* :func:`require_principal` — the same person, as a :class:`~app.server.services.auth.Principal`
  with their role and resolved permissions.
* :func:`require_permission` — the same, refused with a 403 unless they hold the key.
  Every route that changes something consequential carries one; the browser's own idea of
  what to draw is never what decides.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import timedelta

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..domain.errors import AppError, LockedError
from ..infra.db import get_session_factory, utcnow
from ..services import api_keys, app_settings, auth, idempotency
from ..services.auth import Principal

SESSION_COOKIE = "tgsell_session"
PENDING_COOKIE = "tgsell_pending"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "tg-sell"
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}

#: Where a person whose password must be changed may still go: their own sign-in, their own
#: account page, and the health poll the shell draws its frame from. Everything else answers
#: 403 until the password is new.
_PASSWORD_CHANGE_ALLOWED = ("/api/v1/auth/", "/api/v1/me", "/api/v1/health")

#: The only three things a covered screen may do (**D80**): read the session so the browser
#: knows it is locked, give the PIN, and give up and sign out. Deliberately an exact list
#: rather than a prefix — ``/api/v1/auth/`` would have let a locked screen change its own
#: PIN's second factor, and the point of the lock is that a stranger at the desk can do
#: nothing at all.
_SCREEN_LOCK_ALLOWED = frozenset(
    {
        "/api/v1/auth/session",
        "/api/v1/auth/screen/unlock",
        "/api/v1/auth/logout",
    }
)


def request_transaction(request: Request) -> Iterator[Session]:
    """One request, one transaction — and, for a request the caller named, the word *done*.

    A request sent with an ``Idempotency-Key`` has its name reserved at the door
    (`require_operator`). *Done* is written **here, in this transaction**, so it commits with
    the change or not at all: that is what lets a repeat be refused for certain, and lets a
    name whose request never committed be used again (`services.idempotency`). A request that
    fails is rolled back and its name given back.

    **Not taken by a route directly.** A dependency with ``yield`` is finished, by default,
    after the framework has sent the response — and this one's finish is the commit.
    :func:`db_session` is what a route takes, and it asks for this to be finished first.
    """
    session = get_session_factory()()
    # So the wrapper that keeps the answer knows this request has a transaction to say
    # *done* in, and leaves that word to it (`api.idempotent`).
    request.state.in_transaction = True
    try:
        yield session
        reservation = getattr(request.state, "idempotency", None)
        if reservation is not None:
            idempotency.mark_done(session, reservation)
        session.commit()
    except Exception:
        session.rollback()
        reservation = getattr(request.state, "idempotency", None)
        if reservation is not None:
            with contextlib.suppress(Exception):  # the failure being raised is the news
                idempotency.release(reservation)
        raise
    finally:
        session.close()


async def db_session(
    session: Session = Depends(request_transaction, scope="function"),
) -> Session:
    """The request's transaction — **committed before the request's answer is sent** (D126).

    What every route takes, and the reason it is a function of its own rather than the
    generator above. The framework finishes a ``yield`` dependency *after* it has sent the
    response, unless the dependency is asked for with ``scope="function"``: then it is
    finished when the route's function has returned and its answer has been built, and the
    answer goes out afterwards (`fastapi/routing.py`: the function's stack closes before
    ``await response(...)``).

    The other order cost two things on one evening (2026-11-17, `lessons.md` §44). A sign-in
    handed out a session for a person the database did not hold yet, and the next request
    signed them out. And every import's own screen asked for the task it had just been handed
    — ``GET /api/v1/tasks/245`` — and was told there was none. Any answer may name something
    the next request will ask about; the routes queue a task in twenty-four places alone. So
    the order is not a route's to remember. It is decided here, once, for the two hundred
    places that write ``Depends(db_session)`` and for the next one.

    It also means a commit that fails is the request's answer. Before, the caller had already
    been told it worked.

    Not a generator itself, deliberately: a plain dependency may depend on a function-scoped
    one, and every route goes on spelling this the way it always has.
    ``tests/test_an_answer_leaves_after_its_transaction_is_committed.py`` walks every route
    and fails for one that holds a transaction open past its answer.
    """
    return session


def settings_dep() -> Settings:
    return get_settings()


def stale_before() -> object:
    return utcnow() - timedelta(days=int(app_settings.value("verification_stale_days")))


class CsrfError(AppError):
    code = "request.csrf"
    http_status = 403
    title = "That request was blocked"


class ForbiddenError(AppError):
    code = "auth.forbidden"
    http_status = 403
    title = "Not allowed"


class ApprovalRequired(AppError):
    """Refused because this needs a person's *yes*, and the caller is a program.

    Its own code so a program can tell it from *you lack the permission* — the key has the
    permission; what it cannot be is the person the confirmation is for (review §7 item 6).
    """

    code = "approval.required"
    http_status = 409
    title = "A person has to say yes to this"


class PasswordChangeRequired(AppError):
    code = "auth.password_change_required"
    http_status = 403
    title = "Change your password first"


class ScreenLocked(AppError):
    """Refused because the curtain is drawn on this session.

    A 403 with a code of its own, not a 401: the session is perfectly valid and the browser
    must **not** throw its cookie away and show the sign-in form. The PIN is the way back.
    """

    code = "auth.screen_locked"
    http_status = 403
    title = "The screen is locked"


class ApiKeyError(AppError):
    """The key on this request is not one that works.

    Its own class rather than ``LockedError``, which is what this reached for first: that
    one's title is *"The vault is locked"*, and telling a program whose key was revoked that
    the vault is locked sends whoever is debugging it to the wrong machine entirely.

    Deliberately one message for every cause — unknown prefix, wrong secret, revoked, expired.
    A reply that distinguished them would say whether a prefix exists, which is an oracle for
    which keys are real. The *server* log records which of the four it was, because that is
    the side that is allowed to know.
    """

    code = "auth.api_key"
    http_status = 401
    title = "That API key was not accepted"


def host_of(header: str | None) -> str:
    """The name in a ``Host`` header without its port. ``[::1]:8765`` keeps its brackets.

    ``rsplit(":", 1)`` was the old reading, and it turned a bare ``[::1]`` into ``[``: the
    IPv6 loopback in the allow-list could never match itself.
    """
    value = (header or "").strip()
    if not value:
        return ""
    if value.startswith("["):
        end = value.find("]")
        return value[: end + 1] if end != -1 else value
    return value.split(":", 1)[0]


#: Everything a caller that is **not this machine** may ask for with a key: the upload portal,
#: the ways of delivering accounts, and the read-only prices check. On the copy on a server
#: (center.sabamobela.com) a partner reaches these through its public address and nothing else
#: -- not the sign-in form, not the unauthenticated window and permission routes, not the
#: operator's screens. The deliveries they make wait on the Imports page for a person to accept.
#:
#: **On a PC, nobody else reaches anything** (D219, 2026-11-24): the desktop app opens no door.
#: Deliveries go to center.sabamobela.com -- the owner, 2026-11-20: *"clients only send all
#: accounts files into center.sabamobela.com, they can't direct access the saba center
#: desktop"*. The WiFi and the tunnel that once reached these routes on a PC are gone.
REMOTE_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/upload"),
        ("HEAD", "/upload"),
        ("GET", "/api/v1/imports/upload"),
        ("HEAD", "/api/v1/imports/upload"),
        ("POST", "/api/v1/imports/upload"),
        ("POST", "/api/v1/imports/push"),
        # A delivery that arrives in pieces (D198): opened here, then the routes below.
        ("POST", "/api/v1/imports/uploads"),
        # Whether the key typed on the upload page can deliver, before any file is chosen
        # (D252): read-only, the key's own row.
        ("GET", "/api/v1/imports/key"),
        # Read-only real-time prices check API (D205): strictly read-only market quotes,
        # gated by the `prices.read` scope so delivery keys cannot read prices and price
        # keys cannot upload accounts or touch inventory.
        ("GET", "/api/v1/prices/realtime"),
        ("HEAD", "/api/v1/prices/realtime"),
        ("GET", "/api/v1/prices/realtime/stream"),
        # The remote MCP server (H-50, D233): the assistant's read-only lookups, each offered by
        # the key's own permissions, on center.sabamobela.com alone.
        ("POST", "/api/v1/mcp"),
        ("GET", "/api/v1/mcp"),
    }
)

#: The routes of one open delivery (D198), by what follows its id: each a delivery route like the
#: ones above, and nothing else under that id.
_UPLOAD_PIECE = re.compile(
    r"/api/v1/imports/uploads/upl_[0-9a-f]{32}(?P<tail>/zip|/files|/finish)?"
)
_UPLOAD_PIECE_ROUTES = frozenset(
    {("GET", None), ("DELETE", None), ("PUT", "/zip"), ("POST", "/files"), ("POST", "/finish")}
)
#: The delivery page of one key (D255): ``/upload/<key>``, which draws only for a key that opens
#: it. One segment, of the characters a key is written in.
_UPLOAD_PAGE = re.compile(r"/upload/[A-Za-z0-9_\-]{1,200}")
#: Single-country real-time price lookup (D205): exact two-letter ISO country code.
_REALTIME_COUNTRY = re.compile(r"/api/v1/prices/realtime/[A-Za-z]{2}")


def is_remote_route(method: str, path: str) -> bool:
    """Is this one of the routes another device may reach with an API key (:data:`REMOTE_ROUTES`,
    the piece-by-piece delivery routes, or the read-only real-time prices check routes)?"""
    method = method.upper()
    if (method, path) in REMOTE_ROUTES:
        return True
    if method in ("GET", "HEAD") and _REALTIME_COUNTRY.fullmatch(path) is not None:
        return True
    if method in ("GET", "HEAD") and _UPLOAD_PAGE.fullmatch(path) is not None:
        return True
    match = _UPLOAD_PIECE.fullmatch(path)
    return match is not None and (method, match.group("tail")) in _UPLOAD_PIECE_ROUTES


#: OpenAPI path templates corresponding to dynamic remote routes, so the API document
#: and `/api/docs` truthfully mark every endpoint reachable remotely with an API key.
_REMOTE_TEMPLATE_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/imports/uploads/{upload_id}"),
        ("DELETE", "/api/v1/imports/uploads/{upload_id}"),
        ("PUT", "/api/v1/imports/uploads/{upload_id}/zip"),
        ("POST", "/api/v1/imports/uploads/{upload_id}/files"),
        ("POST", "/api/v1/imports/uploads/{upload_id}/finish"),
        ("GET", "/api/v1/prices/realtime/{country}"),
    }
)


def is_remote_template_route(method: str, path_template: str) -> bool:
    """Whether an OpenAPI path template is reachable remotely with an API key."""
    method = method.upper()
    return (method, path_template) in REMOTE_ROUTES or (
        method,
        path_template,
    ) in _REMOTE_TEMPLATE_ROUTES


def _ip(value: str | None):
    import ipaddress

    try:
        ip = ipaddress.ip_address((value or "").strip("[]"))
    except ValueError:
        return None
    mapped = getattr(ip, "ipv4_mapped", None)
    return mapped or ip


#: Where ``main.TrustedProxy`` writes that a request came through the server's own proxy
#: (**D125**). A key in the ASGI scope, which only this process writes: no header sets it.
VIA_PROXY = "tgsell.via_proxy"


def is_public_request(host_header: str | None, *, via_proxy: bool) -> bool:
    """Server mode (**D125**): was this sent to the app's public address, through its proxy?

    Both halves, as with :func:`is_local_request`. The name alone is anybody's to write; the
    proxy alone would let it forward a request for any name at all. On a PC there is no public
    address and this is never true.
    """
    settings = get_settings()
    if not (via_proxy and settings.server_mode):
        return False
    return host_of(host_header) == settings.public_host


def is_local_request(
    client_host: str | None, host_header: str | None, *, via_proxy: bool = False
) -> bool:
    """Did this request come from this machine, addressed to this machine?

    Both halves, because each alone can be forged by someone the other one catches. A device on
    the WiFi can send ``Host: 127.0.0.1`` — its address is what gives it away. A request through
    a Cloudflare or ngrok tunnel arrives *from* 127.0.0.1, because the tunnel's own process is
    local — its ``Host`` (``…trycloudflare.com``) is what gives it away.

    A client that is not an address at all is an in-process caller (the test client); the
    ``Host`` alone decides for it.

    **Nothing that came through the server's proxy is this machine** (**D125**), whatever name
    it asks for and whatever address it was forwarded for. That is the one mistake server mode
    must not be able to make: the routes that need no sign-in — stopping the server among them
    — are safe only because being local cannot be claimed.
    """
    if via_proxy:
        return False
    if host_of(host_header) not in ALLOWED_HOSTS:
        return False
    ip = _ip(client_host)
    return ip is None or ip.is_loopback


def host_allowed(header: str | None) -> bool:
    """Is this request addressed to a name this machine answers on?

    Loopback (127.0.0.1, localhost, [::1]) and a private address. Any other name, including
    every DNS rebinding name, is refused. Answering to the name is not the same as answering to
    the request: :data:`REMOTE_ROUTES` is all a name other than loopback reaches, and only on a
    server (:func:`request_allowed`). The tunnel host that was also answered here is gone with
    the tunnel (D219).
    """
    host = host_of(header)
    if not host:
        return False
    if host in ALLOWED_HOSTS:
        return True
    ip = _ip(host)
    return ip is not None and (ip.is_private or ip.is_loopback)


def request_allowed(
    method: str,
    path: str,
    client_host: str | None,
    host_header: str | None,
    *,
    via_proxy: bool = False,
) -> bool:
    """The one rule, shared by the middleware and :func:`require_operator`.

    On a server (**D125**) the public address is let in as well — to the door, not past it:
    every route that asks who is calling still asks, and the routes that never asked
    (:func:`require_local`) still answer this machine alone.

    **On a PC, this machine and nothing else** (D219): no device on its WiFi and no tunnel to it
    reaches any route, the delivery routes included. Deliveries go to center.sabamobela.com.
    """
    if is_local_request(client_host, host_header, via_proxy=via_proxy):
        return True
    if is_public_request(host_header, via_proxy=via_proxy):
        return True
    if not get_settings().server_mode:
        return False
    return is_remote_route(method, path) and host_allowed(host_header)


def via_proxy(request: Request) -> bool:
    return bool(request.scope.get(VIA_PROXY))


def is_local(request: Request) -> bool:
    return is_local_request(
        client_ip(request), request.headers.get("host"), via_proxy=via_proxy(request)
    )


def is_public(request: Request) -> bool:
    return is_public_request(request.headers.get("host"), via_proxy=via_proxy(request))


def _check_host(request: Request) -> None:
    if not request_allowed(
        request.method,
        request.url.path,
        client_ip(request),
        request.headers.get("host"),
        via_proxy=via_proxy(request),
    ):
        raise CsrfError(
            "This app only answers on 127.0.0.1. Other devices may only deliver accounts, "
            "through the upload portal or the import API."
        )


class PcOnlyError(AppError):
    """A part of the app that needs the Windows PC it is installed on, asked of the copy on a
    server (`todo.md`, V2b)."""

    code = "server.pc_only"
    http_status = 409
    title = "Not on the server"


def pc_only(what: str) -> Callable[[], None]:
    """A dependency for a part of the app that needs a Windows PC — Account Lab, device
    access, the app's window, showing a folder (`todo.md`, V2b).

    On the copy on a server (**D125**) there is no desktop, no Windows and no window: these
    failed there by themselves, untidily, each in its own way. There they are refused first,
    in one sentence that says why. On a PC it does nothing at all.
    """

    def refused_on_a_server() -> None:
        if get_settings().server_mode:
            raise PcOnlyError(
                f"{what} works on the Windows PC Saba Center is installed on, not on the server."
            )

    return refused_on_a_server


class SiteOnlyError(AppError):
    """A change that is made at center.sabamobela.com, asked of the desktop app (2026-11-25)."""

    code = "pc.site_only"
    http_status = 409
    title = "Changed at center.sabamobela.com"


def site_only(what: str) -> Callable[[], None]:
    """The mirror of :func:`pc_only`: a dependency for a change that is the site's to make.

    The owner, 2026-11-25: on the desktop app the person's own details are read-only -- "keep
    edit, update, all those actions in center.sabamobela.com". The screens of a PC do not offer
    these changes (`onAServer.ts`, SITE_ONLY); here they are refused too, in one sentence that
    says where they are made. On the copy on a server it does nothing at all.
    """

    def refused_on_a_pc() -> None:
        settings = get_settings()
        if not settings.server_mode:
            from urllib.parse import urlsplit

            site = urlsplit((settings.center_url or "").strip()).netloc or "center.sabamobela.com"
            raise SiteOnlyError(
                f"{what} cannot be changed in the desktop app. Change that at {site}."
            )

    return refused_on_a_pc


class LauncherOnlyError(AppError):
    """A part of the app that is ``start.bat``'s, asked of the installed app (**D237**)."""

    code = "installed_app.launcher_only"
    http_status = 409
    title = "Not in the installed app"


def launcher_only(what: str, instead: str) -> Callable[[], None]:
    """A dependency for a part of the app that is ``start.bat``'s: driving the window it opens,
    and restarting the app through it as Administrator (**D237**).

    The installed app is started by its own shell (``desktop/main.cjs``), whose window keeps
    Windows' frame and closes with the app's own *Exit*, and there is no ``start.bat`` beside it.
    The screens there do not offer these parts (`onAServer.ts`, LAUNCHER_ONLY); asked anyway,
    they are refused first, in one sentence that says what the installed app has instead.
    Started by ``start.bat``, and on the copy on a server, it does nothing at all.
    """

    def refused_in_the_installed_app() -> None:
        if get_settings().installed_app:
            raise LauncherOnlyError(f"{what} is start.bat's; {instead}.")

    return refused_in_the_installed_app


def require_local(request: Request) -> None:
    """For the routes that work **before anyone signs in** — the window buttons, and the
    device-access routes the first-run wizard called until it was removed (D111) — and so
    cannot ask who is calling.

    They can still ask where from. Only this machine, and for anything that changes something,
    not a page from another site: a browser always sends ``Origin`` on a cross-site POST, and a
    simple POST needs no preflight, so without this any page the operator visits could stop
    the server. The app's own requests carry the CSRF header; ``curl`` from ``start.bat stop``
    sends no ``Origin`` at all.
    """
    if not is_local(request):
        raise CsrfError("This is only available on this machine.")
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    if request.headers.get(CSRF_HEADER, "").lower() == CSRF_VALUE:
        return
    origin = request.headers.get("origin")
    if origin is not None:
        from urllib.parse import urlparse

        if host_of(urlparse(origin).netloc) not in ALLOWED_HOSTS:
            raise CsrfError("This request came from another site.")


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def user_agent(request: Request) -> str:
    return request.headers.get("user-agent", "")


API_KEY_HEADER = "x-api-key"


def _presented_key(request: Request) -> str:
    """The key on this request: ``Authorization: Bearer …`` or ``X-API-Key``.

    Headers only. ``?key=`` / ``?api_key=`` were accepted too, and a key in a URL ends up in
    browser history, chat link previews, ngrok's inspector, Cloudflare's edge logs and the
    access log — none of which the scrubber sees. The upload page's address carries its key
    (``/upload/<key>``, D255) for the page alone: its script sends it to the API as a header,
    and the access log never writes it (``infra.logging``).
    """
    header = request.headers.get("authorization", "")
    if header[:7].lower() == "bearer ":
        return header[7:].strip()
    return request.headers.get(API_KEY_HEADER, "").strip()


#: How many requests one API key may make per minute, and the burst it may spend at once.
#:
#: Not a defence against the browser — a person cannot type fast enough to matter, and the
#: loopback guard means there is no remote caller. It is a guard on the one credential that
#: belongs to a **program**: a buggy or hostile script holding a read key can run Inventory's
#: `LIKE '%…%'` scan in a loop against a single-writer SQLite file and starve the worker that
#: is mid-sale. 120/min is roughly twice what the UI's own polling would produce if a key were
#: driving every panel, so an honest integration never meets it.
KEY_RATE_PER_MINUTE = 120
KEY_BURST = 40

#: prefix → (tokens, last refill). Process-local on purpose: there is one process (**D74**),
#: and a network round trip to share a counter with nobody would be the wrong trade.
_key_buckets: dict[str, tuple[float, float]] = {}


class RateLimited(AppError):
    """A program asked too often. Never reachable from the browser — only keys are counted."""

    code = "request.rate_limited"
    http_status = 429
    title = "Too many requests"


def _spend_token(prefix: str, *, now: float | None = None) -> bool:
    """One token from this key's bucket. False when it is empty.

    A token bucket rather than a fixed window: a fixed window lets a client spend its whole
    minute in the first second and then sit refused for fifty-nine, which is the shape that
    makes an integration look broken rather than throttled.
    """
    import time

    now = time.monotonic() if now is None else now
    tokens, last = _key_buckets.get(prefix, (float(KEY_BURST), now))
    tokens = min(float(KEY_BURST), tokens + (now - last) * (KEY_RATE_PER_MINUTE / 60.0))
    if tokens < 1.0:
        _key_buckets[prefix] = (tokens, now)
        return False
    _key_buckets[prefix] = (tokens - 1.0, now)
    return True


def reset_rate_limits() -> None:
    """Between tests, and after a key is revoked."""
    _key_buckets.clear()


def _principal_for_key(request: Request, token: str) -> Principal | None:
    """A :class:`Principal` for a program (**D75**), or None when the token is not ours.

    The same object every route already takes, so a hundred routes did not need touching to
    learn that a caller can be a program: ``require_permission`` reads ``.permissions``,
    ``require_operator`` returns ``.username``, and the audit log writes ``key:<name>`` as the
    actor — which is what makes a keyed action distinguishable from a person's in history.

    ``kind="key"`` rather than ``"user"``, so a route that must be a person can say so;
    ``require_claimed`` already refuses anything that is not a real user.
    """
    from ..infra.db import session_scope

    with session_scope() as session:
        row = api_keys.resolve(session, token, ip=client_ip(request))
        if row is None:
            return None
        if not _spend_token(row.prefix):
            raise RateLimited(
                f"This key is limited to {KEY_RATE_PER_MINUTE} requests a minute. "
                "Slow down and try again."
            )
        return Principal(
            kind="key",
            user_id=None,
            username=f"key:{row.name}",
            role="api_key",
            # Less what no key may carry, whatever its row says: a key minted before that
            # rule keeps the scope on record and loses the use of it (`api_keys.NEVER_A_KEYS`).
            permissions=frozenset(row.scopes or []) - api_keys.NEVER_A_KEYS,
            session_id=f"key-{row.prefix}",
            token="",
        )


def asks_only() -> None:
    """Marks a route that uses ``POST`` to **ask** — a question with a body, changing nothing.

    Named on the route (``dependencies=[Depends(asks_only)]``) so that the rule below, and the
    API document, can tell a question from a change without a list kept somewhere else. It
    does nothing when it runs. Putting it on a route that changes something is a lie a key
    with no scopes could then act on, so it goes only where the handler has been read.
    """


@dataclass(frozen=True, slots=True)
class RouteAsks:
    """What a route's own dependencies demand of whoever calls it."""

    permissions: tuple[str, ...]
    """Every one of these (``require_permission``)."""
    any_of: tuple[str, ...]
    """At least one of these (``require_any_permission``); the handler decides which."""
    asks_only: bool
    claimed: bool
    """A person, never a key (``require_claimed``, ``require_a_person``,
    ``require_a_persons_word``)."""
    local: bool
    signs_in: bool
    """Whether it authenticates at all. Signing in, and the launcher's own routes, do not."""

    @property
    def names_a_permission(self) -> bool:
        return bool(self.permissions or self.any_of)

    def refuses_a_key(self, method: str) -> bool:
        """Whether a program's key is turned away here, whatever scopes it holds."""
        if self.claimed:
            return True
        changes = method.upper() not in ("GET", "HEAD", "OPTIONS")
        return self.signs_in and changes and not self.names_a_permission and not self.asks_only


def _calls(dependant) -> Iterator[Callable]:
    """Every dependency a route runs, the nested ones included."""
    for inner in getattr(dependant, "dependencies", ()):
        yield inner.call
        yield from _calls(inner)


def what_a_route_asks(route) -> RouteAsks:
    """Read a route's demands off the dependencies that enforce them.

    One reading, used twice: by the rule that turns a key away, and by the API document
    (`api/openapi.py`). So what the document says a route needs is what the door does —
    there is no second list to keep in step.

    Kept on the route once read (a route's dependencies do not change after it is made), so
    asking it on every keyed request costs a lookup. On the route rather than in a table of
    our own: a route is not hashable, and a table would keep every app the tests ever built.
    """
    known = getattr(route, "_what_it_asks", None)
    if isinstance(known, RouteAsks):
        return known
    calls = list(_calls(getattr(route, "dependant", None)))
    asks = RouteAsks(
        permissions=tuple(
            sorted({key for call in calls for key in getattr(call, "permission_keys", ())})
        ),
        any_of=tuple(
            sorted({key for call in calls for key in getattr(call, "permission_keys_any", ())})
        ),
        asks_only=any(call is asks_only for call in calls),
        claimed=any(
            call is require_claimed or call is require_a_person or call is require_a_persons_word
            for call in calls
        ),
        local=any(call is require_local for call in calls),
        signs_in=any(call is require_operator for call in calls),
    )
    with contextlib.suppress(AttributeError, TypeError):  # a route that cannot carry it
        route._what_it_asks = asks
    return asks


def _a_key_changes_only_what_a_permission_names(request: Request) -> None:
    """Turn a key away from a route that changes something and asks for no permission.

    **D75** promised that a key with no scopes is read-only *"because every route that
    changes something names a permission and this key holds none"*. The premise was false:
    thirty-six such routes name none (found 2026-11-12, by writing each route's needs into
    the API document). Most of TG Lab is among them — so a key minted to read prices could
    type into the phone plugged into this machine, point its ADB somewhere else, launch a
    Telegram client for a stock account and open folders on the desktop.

    So the sentence is made true here, where a key becomes a caller, rather than route by
    route: a key's scopes are answers to the questions routes ask, and a route that asks
    nothing was never a key's to open — whatever scopes it holds. A new route is covered the
    day it is written. A route that cannot be found is refused too: not knowing what it asks
    is not a reason to let a program through.

    A person is not asked this. Their session is theirs, a cookie, and the roles decide.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    route = request.scope.get("route")
    if route is not None:
        asks = what_a_route_asks(route)
        if asks.names_a_permission or asks.asks_only:
            return
    raise ForbiddenError(
        "An API key can change something only through a route that asks for a permission, "
        "and this one asks for none. It is a person's action: do it signed in."
    )


def _a_named_request_is_done_once(request: Request, scope: str) -> None:
    """Honour ``Idempotency-Key``: reserve the name, or answer with what was done before.

    Here — at the end of ``require_operator`` — because the name is the *caller's*: one
    caller's names are never matched against another's, and nobody's stored answer is handed
    to a request that has not yet proved who it is. So it applies to every route that
    changes something and needs a sign-in, without a line on any of them.

    *The same request* is the method, the path, the query and the body. The body's hash is
    taken as the body is read (`api.idempotent`), which FastAPI does before this runs for a
    route that declares one; a route that reads its own stream is compared on the rest.
    """
    name = request.headers.get("idempotency-key")
    if name is None or request.method in ("GET", "HEAD", "OPTIONS"):
        return
    name = idempotency.check(name)
    fingerprint = hashlib.sha256(
        "\n".join(
            (
                request.method,
                request.url.path,
                request.url.query,
                str(getattr(request.state, "body_sha256", "")),
            )
        ).encode()
    ).hexdigest()
    outcome = idempotency.begin(
        scope=scope,
        key=name,
        method=request.method,
        path=request.url.path,
        fingerprint=fingerprint,
    )
    if isinstance(outcome, idempotency.Replay):
        raise idempotency.Repeat(outcome)
    request.state.idempotency = outcome.id


def require_operator(request: Request) -> str:
    """Any authenticated call. Returns the actor's name — the username, ``operator`` for the
    passphrase-only session of an installation nobody has claimed, or ``key:<name>`` for a
    program calling with an API key (**D75**).

    **A keyed request is exempt from the CSRF header and from nothing else.** That is not a
    relaxation, it is the same reasoning that put the header there. The header exists because
    a cookie is *ambient*: the browser attaches it to any request to this origin, including
    one made by a page the operator merely visited, so a second factor is needed to prove the
    request came from our own code. A key is never ambient — the only way it is on a request
    is that the caller put it there — so demanding a header alongside it would prove nothing
    that the key does not already prove.

    Everything else still applies, and the order below is the point: the host check runs
    first, for keys as much as for cookies, so from anywhere but this machine a key reaches
    the delivery routes (:data:`REMOTE_ROUTES`) and nothing else — and a cookie reaches nothing.
    """
    _check_host(request)

    # A token *shaped like ours* is a claim to be judged; anything else is not a key at all
    # and the cookie still decides. The distinction is worth the extra call to `parse`: some
    # tool or proxy putting a stray `Authorization` header on a browser request must not lock
    # the operator out of their own screen, while a real key that has been revoked or mistyped
    # has to say so rather than silently falling back to whoever is signed in — an integration
    # that "works" because a cookie was lying around is one that breaks the day it is deployed.
    presented = _presented_key(request)
    if presented and api_keys.parse(presented) is not None:
        # A key belongs to a program, and a program is on this machine — or it is another
        # device delivering accounts. On a PC the host check above already said so. On a
        # server (**D125**) that check lets the public address in so that people can sign in,
        # and a key must not walk through behind them: it asks for no password and no
        # authenticator code, so a key that reached the whole API from the internet would be
        # a second door beside the sign-in. Judged before the key itself, so the answer says
        # nothing about whether the key is a real one.
        if not is_local(request) and not is_remote_route(request.method, request.url.path):
            raise ApiKeyError(
                "From another device a key reaches account delivery and read-only real-time "
                "prices only."
            )
        principal = _principal_for_key(request, presented)
        if principal is None:
            raise ApiKeyError(
                "That API key is not valid, or has been revoked. Mint another on the API keys page."
            )
        _a_key_changes_only_what_a_permission_names(request)
        request.state.principal = principal
        _a_named_request_is_done_once(request, principal.session_id)
        return principal.username

    # A cookie is a person's, and a person is at this machine — or, on a server, at its public
    # address (**D125**). From anywhere else there is only the key.
    if not (is_local(request) or is_public(request)):
        raise ApiKeyError("A delivery from another device needs the API key the operator gave you.")
    token = request.cookies.get(SESSION_COOKIE)
    principal = auth.principal_for(token)
    if principal is None:
        raise LockedError("You are not signed in. Sign in to continue.")
    mutating = request.method not in ("GET", "HEAD", "OPTIONS")
    if mutating and request.headers.get(CSRF_HEADER, "").lower() != CSRF_VALUE:
        raise CsrfError("This request is missing its origin header.")
    if principal.must_change_password and not request.url.path.startswith(_PASSWORD_CHANGE_ALLOWED):
        raise PasswordChangeRequired(
            "You are signed in with a temporary password. Choose a new one on your account "
            "page before doing anything else."
        )
    # One check, and the whole API is behind the curtain. Anything narrower — trusting the
    # browser to draw an overlay — is defeated by devtools, and a lock that a curious visitor
    # can step round is not a lock (**D80**).
    if principal.screen_locked and request.url.path not in _SCREEN_LOCK_ALLOWED:
        raise ScreenLocked("This screen is locked. Enter your PIN to carry on.")
    request.state.principal = principal
    _a_named_request_is_done_once(request, f"user:{principal.username}")
    return principal.username


def still_signed_in(request: Request) -> Callable[[], bool]:
    """For a response that outlives its request: may the caller who opened it still have it?

    :func:`require_operator` decides once, when a request arrives — all an ordinary request
    needs. ``GET /events`` stays open for as long as the tab does, so a stream authorised at
    connect ran on through a sign-out elsewhere, an idle expiry, a deactivation, a revoked key
    or a locked screen (bugs.md §6). This asks the same question again, by the same rules, as
    often as the stream wants it answered.

    **It only reads.** It never slides the session's idle expiry — an open tab is not activity,
    the rule ``touch(slide=False)`` was written for — and never counts as a use of a key, which
    is what ``api_keys.actor_for`` exists for. The host was checked at connect and cannot change.
    """
    presented = _presented_key(request)
    if presented and api_keys.parse(presented) is not None:
        return lambda: api_keys.actor_for(presented) is not None
    token = request.cookies.get(SESSION_COOKIE)

    def allowed() -> bool:
        principal = auth.principal_for(token, slide=False)
        return principal is not None and not principal.screen_locked

    return allowed


def require_principal(request: Request, _: str = Depends(require_operator)) -> Principal:
    return request.state.principal


def require_claimed(principal: Principal = Depends(require_principal)) -> Principal:
    """A person, not the passphrase alone.

    A passphrase-only session holds every key (**D55** keeps the unclaimed installation
    usable), which let it create people. A member created that way made ``users_exist()``
    true with no owner behind it: the legacy sessions stayed open, the installation-wide
    second factor never moved, and ``/auth/claim`` then refused — an installation nobody
    owns and nobody can claim. The people routes are the owner's; the banner says how to
    become one.
    """
    if principal.kind == "key":
        raise ForbiddenError(
            "This is a person's action, not a program's. It cannot be done with an API key."
        )
    if principal.kind == "legacy":
        raise ForbiddenError(
            "Create the owner account first — the banner at the top of the page — and manage "
            "people as that owner."
        )
    return principal


def require_a_person(principal: Principal = Depends(require_principal)) -> Principal:
    """Whoever is signed in — and not a program's key.

    For what hands a secret back: a stored password, a login code. Unlike
    :func:`require_claimed` it lets the passphrase-only session of an unclaimed installation
    through (**D55**): that is still a person at this machine. A key is a string in somebody
    else's configuration file, and what it is handed is in that file's hands afterwards.
    """
    if principal.kind == "key":
        raise ForbiddenError(
            "This hands back a secret, and that is a person's to ask for. It cannot be done "
            "with an API key."
        )
    return principal


def require_a_persons_word(principal: Principal = Depends(require_principal)) -> Principal:
    """Whoever is signed in — and not a program's key — for something only a person can say
    about somebody else: that a buyer refused a sale, or did not (**D142**).

    A key that may correct sales holds ``sales.manage`` and could verify one; what it cannot do
    is stand behind *the buyer will not pay*. Like :func:`require_a_person` it lets the
    passphrase-only session of an unclaimed installation through (**D55**): that is still a
    person at this machine. Counted with the other two by :func:`what_a_route_asks`, so the
    API document says ``x-person-only`` for every route that asks for it.
    """
    if principal.kind == "key":
        raise ForbiddenError(
            "This is a person's word about a buyer, and it cannot be given with an API key."
        )
    return principal


def require_permission(*keys: str):
    """Refuse the call unless the person holds every key named. The message says which."""

    def dependency(principal: Principal = Depends(require_principal)) -> Principal:
        missing = [key for key in keys if not principal.allows(key)]
        if missing:
            from ..services import permissions

            labels = ", ".join(
                permissions.BY_KEY[key].label if key in permissions.BY_KEY else key
                for key in missing
            )
            raise ForbiddenError(
                f"Your role cannot do this. It needs: {labels}. Ask an owner for the permission."
            )
        return principal

    # The keys this door asks for, where the API document can read them (`api/openapi.py`):
    # what a route needs is written from the dependency that enforces it, not from a list
    # kept beside it.
    dependency.permission_keys = keys  # type: ignore[attr-defined]
    return dependency


def require_any_permission(*keys: str):
    """Refuse the call unless the caller holds **at least one** of the keys named.

    For a route whose permission depends on what it is pointed at — *Cancel* on a task asks
    for one permission when the task is an import and another when it is not. The handler
    still makes that choice; this names the choices at the door, where the API document and
    the rule about keys (:func:`_a_key_changes_only_what_a_permission_names`) can read them.
    """

    def dependency(principal: Principal = Depends(require_principal)) -> Principal:
        if not any(principal.allows(key) for key in keys):
            from ..services import permissions

            labels = " or ".join(
                permissions.BY_KEY[key].label if key in permissions.BY_KEY else key for key in keys
            )
            raise ForbiddenError(
                f"Your role cannot do this. It needs: {labels}. Ask an owner for the permission."
            )
        return principal

    dependency.permission_keys_any = keys  # type: ignore[attr-defined]
    return dependency


def require_role(*roles: str):
    """Role seam, kept for callers that ask by role rather than by permission."""

    def dependency(principal: Principal = Depends(require_principal)) -> str:
        if roles and principal.role not in roles and principal.kind != "legacy":
            raise ForbiddenError("Your role cannot perform this action.")
        return principal.role

    return dependency
