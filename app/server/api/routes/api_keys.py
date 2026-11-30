"""API keys: the door another program on this machine comes in through (**D75**).

Three routes, and the shape of them is the whole security argument.

**Minting is a person's action.** ``require_claimed`` refuses a key here, so a key can never
mint another key — the one escalation that would turn a leaked read-only credential into a
permanent foothold. It also refuses the passphrase-only session, for the same reason the
people routes do: a credential handed to a program should have an owner's name against it.

**The secret is returned exactly once.** ``POST`` is the only response in this application
that carries one, and it is not stored — losing it means minting another. That is deliberate:
a key you can read back out of a screen is a key that leaks through a screenshot, and "can
this be recovered?" and "has this leaked?" are the same question asked twice.

**Revoking, not deleting.** The audit log names the key that acted, so the row stays and gets
a date. A revoked key is refused at the door and the attempt is logged, which is the only way
"something is still calling with the old key" is ever visible.

**Whose accounts a delivery key sends** (**D254**; the owner, 30 Nov 2026). Where deliveries go
on to the hub, a key that delivers says whose its files are: **the team's own** stock (the
hub's house, D235) or **one client's** (D234). A client is found by name or email on
sabamobela.com, asked as the person making the key, and an id typed instead is confirmed there
before anything is tied to it: only a client of the website's -- not staff, not unknown, not
closed or blocked -- is ever made known to the hub. The owner could make no key at all on
30 Nov: the hub had met no client, so the dialog offered only a box for an id no page showed.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from sqlalchemy.orm import Session

from ...config import get_settings
from ...domain.errors import AppError, ValidationError
from ...infra import center as gateway
from ...infra import hub_staff
from ...infra.db import session_scope
from ...infra.logging import get_logger
from ...infra.models import ApiKey, User
from ...services import api_keys, center_keepalive, permissions
from ...services.ai import tools as assistant_tools
from ...services.auth import Principal
from ..deps import (
    ForbiddenError,
    db_session,
    is_remote_template_route,
    require_claimed,
    require_permission,
    what_a_route_asks,
)
from ..openapi import api_routes
from ..schemas import (
    ApiKeyCreate,
    ApiKeyMintedOut,
    ApiKeyOut,
    ApiKeyRotate,
    ApiKeyUpdate,
    KeyClientOut,
    KeyClientsOut,
    ScopeOut,
)

router = APIRouter(prefix="/api-keys", tags=["api-keys"])
log = get_logger("api_keys")


def _out(row, *, hub_connected: bool | None = None) -> ApiKeyOut:
    connected = hub_staff.connected() if hub_connected is None else hub_connected
    problem = api_keys.delivery_problem(row, hub_connected=connected)
    team = api_keys.for_team(row.hub_tenant_id)
    return ApiKeyOut(
        id=row.id,
        name=row.name,
        prefix=row.prefix,
        scopes=list(row.scopes or []),
        state=api_keys.state_of(row),
        created_at=row.created_at,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
        last_used_at=row.last_used_at,
        last_used_ip=row.last_used_ip or "",
        calls=int(row.calls or 0),
        # The team's own key (D254) names no client: the word it is tied to is the hub's.
        client=None if team else row.hub_tenant_id,
        client_label="" if team else (row.hub_tenant_label or ""),
        delivers_for="team" if team else ("client" if row.hub_tenant_id else None),
        needs_client=problem is not None and problem[0] == "key.no_client",
    )


# ------------------------------------------------------------------ the website, as the person


@dataclass(frozen=True, slots=True)
class _Website:
    """An access token to ask the website with, as the person asking -- or why there is none:
    ``signed_out`` (no website session here: a key, a vault-key session, or signed out) or
    ``unreachable``."""

    token: str | None
    state: str


def _website_for(principal: Principal) -> _Website:
    """The person's own website session, to ask it about clients (**D254**).

    In a transaction of its own, committed whatever the request goes on to do: getting a token
    may spend the person's refresh token at the website for a new pair, and the new one must be
    kept even when this request is then refused -- rolled back with it, the person's website
    session would end at the next check, for nothing they did."""
    if principal.kind == "key" or principal.user_id is None:
        return _Website(None, "signed_out")
    try:
        with session_scope() as session:
            user = session.get(User, principal.user_id)
            token = center_keepalive.token_for(user) if user is not None else None
    except gateway.CenterUnreachable:
        return _Website(None, "unreachable")
    except gateway.CenterRefusal:
        return _Website(None, "signed_out")
    return _Website(token, "ok") if token else _Website(None, "signed_out")


def _hubs_clients(principal: Principal) -> dict[str, dict[str, Any]]:
    """The clients the hub knows, by id (``kind`` ``client`` only -- never the house)."""
    body: dict[str, Any] = hub_staff.read(
        "tenants", person=_person(principal), params={"limit": 200, "offset": 0}
    )
    known: dict[str, dict[str, Any]] = {}
    for tenant in body.get("items") or []:
        if not isinstance(tenant, dict) or tenant.get("kind", "client") != "client":
            continue
        tenant_id = str(tenant.get("tenant_id") or "").lower()
        if tenant_id:
            known[tenant_id] = tenant
    return known


def _client_out(
    client: gateway.WebsiteClient | None,
    tenant_id: str,
    *,
    hub: dict[str, Any] | None,
    known: api_keys.ClientInUse | None,
    source: str,
) -> KeyClientOut:
    return KeyClientOut(
        tenant_id=tenant_id,
        label=known.label if known else "",
        status=str((hub or {}).get("status") or ("unknown" if hub is None else "active")),
        accounts=int((hub or {}).get("accounts") or 0),
        batches_30d=int((hub or {}).get("batches_30d") or 0),
        last_batch_at=(hub or {}).get("last_batch_at"),
        live_keys=known.live_keys if known else 0,
        email=client.email if client else "",
        name=(client.display_name or "") if client else "",
        website_status=client.status if client else "",
        source=source,
    )


#: What a person is told when the website cannot be asked, by why (**D254**).
_WEBSITE_WORDS = {
    "unreachable": "sabamobela.com did not answer just now, so clients cannot be looked up.",
    "signed_out": (
        "Your Saba MoBeLa sign-in on this site has ended, so clients cannot be looked up. "
        "Sign out and in again."
    ),
    "forbidden": (
        "Your Saba MoBeLa account cannot look up clients: it needs Clients: View on the "
        "website. Ask an owner."
    ),
}


def _refusal_state(refusal: gateway.CenterRefusal) -> str:
    """What a refusal from the website's client lookups means for the person (**D254**): a 401
    is their website session ended, a 403 is no *Clients: View*; anything else -- its rate
    limit, a request it would not take -- is the website not answering the question now, to
    try again, never "sign in again"."""
    if refusal.status == 401:
        return "signed_out"
    if refusal.status == 403:
        return "forbidden"
    return "unreachable"


@dataclass(frozen=True, slots=True)
class _Confirmed:
    tenant_id: str
    label: str


def _confirm_client(principal: Principal, client: str | None) -> _Confirmed | None:
    """The client a key is about to be tied to, confirmed (**D254**), or None for no client.

    Asked of the website, as the person: an id that is no client of the website's -- unknown,
    a member of staff, the first System Admin, which the website answers alike -- is refused,
    as is a closed or blocked client, so the hub is never told of a client that does not exist.
    The website out of reach is not a reason to tie a key to an id nobody checked: a client the
    hub already knows is taken as before (D252); any other is refused, to try again."""
    tenant = api_keys.clean_client(client)
    if tenant is None:
        return None
    website = _website_for(principal)
    found: gateway.WebsiteClient | None = None
    reason = website.state
    if website.token is not None:
        try:
            found = gateway.get_client(website.token, tenant)
            if found is None:
                raise ValidationError(
                    "That Account ID is not a client on sabamobela.com. Find the client by "
                    "name or email, or copy the Account ID from their page in the Admin Portal.",
                    code="key.client_unknown",
                )
            reason = "ok"
        except gateway.CenterUnreachable:
            reason = "unreachable"
        except gateway.CenterRefusal as refusal:
            reason = _refusal_state(refusal)
    if found is not None:
        if found.status == "closed":
            raise ValidationError(
                "That client's account on sabamobela.com is closed. A closed account takes no "
                "deliveries.",
                code="key.client_closed",
            )
        if found.status == "suspended":
            raise ValidationError(
                "That client is blocked on sabamobela.com. Unblock them in the Admin Portal "
                "first, or make the key later.",
                code="key.client_suspended",
            )
        return _Confirmed(tenant, found.display_name or found.email)
    # Not confirmed by the website: a client the hub already holds is the one D252 allowed.
    try:
        known = _hubs_clients(principal).get(tenant)
    except AppError:
        known = None
    if known is not None and str(known.get("status") or "active") == "active":
        log.info("apikey.client_taken_from_the_hub", reason=reason)
        return _Confirmed(tenant, "")
    log.info("apikey.client_unconfirmed", reason=reason)
    raise AppError(
        f"{_WEBSITE_WORDS.get(reason, _WEBSITE_WORDS['unreachable'])} The client could not be "
        "confirmed, so no key was made. Try again in a minute.",
        code="key.client_unconfirmed",
        http_status=503,
        retryable=True,
    )


# ------------------------------------------------------------------ what a key may carry here


@lru_cache(maxsize=4)
def _remote_permissions_of(app: FastAPI) -> frozenset[str]:
    """Every permission that lets a key do anything from another machine (**D254**): what the
    routes another device may reach ask for (`deps.REMOTE_ROUTES`: delivery, live prices, the
    MCP), and what the MCP's read-only tools ask beyond that (`services/ai/tools.py`). Read off
    the routes and tools themselves, so it cannot drift from the doors it describes."""
    wanted: set[str] = set()
    for path, route in api_routes(app):
        for method in route.methods or ():
            if is_remote_template_route(method, path):
                asks = what_a_route_asks(route)
                wanted.update(asks.permissions)
                wanted.update(asks.any_of)
    wanted.update(tool.permission for tool in assistant_tools.TOOLS if tool.permission)
    return frozenset(wanted)


def _remote_permissions(request: Request) -> frozenset[str]:
    return _remote_permissions_of(request.app)


def _only_what_works_here(request: Request, scopes: list[str] | None) -> None:
    """On a server every caller is another machine (D211): a permission no remote door asks
    for does nothing for a key here. Refused rather than kept, so no key is made believing it
    can do what it cannot (**D254**)."""
    if not get_settings().server_mode:
        return
    remote = _remote_permissions(request)
    idle = [key for key in dict.fromkeys(scopes or []) if key not in remote]
    if idle:
        raise ValidationError(
            "A key reaches only account delivery, live prices and the assistant's read-only "
            f"tools on this site. Untick: {', '.join(idle)}.",
            code="key.scope_not_remote",
        )


def _whose(payload: ApiKeyCreate | ApiKeyUpdate) -> tuple[bool, str | None]:
    """``(team, client)`` from a request: the team's own stock or one client, never both."""
    team = payload.delivers_for == "team"
    client = payload.client if payload.client is not None and str(payload.client).strip() else None
    if team and client is not None:
        raise ValidationError(
            "A key delivers the team's own accounts or one client's, not both. Make two keys.",
            code="key.whose_both",
        )
    return team, client


def _may_tie(principal: Principal) -> None:
    """Whose accounts a key delivers is said where deliveries go on to a hub, by a person who
    may change the hub (D234): a PC's own deliveries wait on its Imports page and name nobody."""
    if not hub_staff.connected():
        raise ValidationError(
            "This site hands no deliveries to a hub: what a key delivers here waits on Imports, "
            "and the key names no client and not the team.",
            code="key.no_hub",
        )
    if not principal.allows("hub.manage"):
        raise ForbiddenError(
            "Saying whose accounts a key delivers needs the permission to manage the hub. "
            "Ask an owner."
        )


def _person(principal: Principal) -> str:
    """Who the hub records as asking: this copy's own id for the person, never their address."""
    return f"user:{principal.user_id}" if principal.user_id is not None else "user:session"


def _make_known(principal: Principal, client: str | None) -> None:
    """Before a key is tied to a client (**D234**): the person may change the hub, and the hub
    knows the client -- one who never ran the program has no row there until now. Refused
    here, nothing is made: no key for a client the hub would not take files for."""
    tenant = api_keys.clean_client(client)
    if tenant is None:
        return
    if not principal.allows("hub.manage"):
        raise ForbiddenError(
            "Tying a key to a client needs the permission to manage the hub. Ask an owner."
        )
    hub_staff.change(
        "PUT",
        f"tenants/{tenant}",
        person=_person(principal),
        may=("hub.manage",),
    )


@router.get("", response_model=list[ApiKeyOut])
def list_keys(
    include_revoked: bool = False,
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("settings.manage")),
) -> list[ApiKeyOut]:
    """Every key, newest first. No secret is here because none is stored."""
    connected = hub_staff.connected()
    return [
        _out(row, hub_connected=connected)
        for row in api_keys.listing(session, include_revoked=include_revoked)
    ]


@router.get("/clients", response_model=KeyClientsOut)
def list_clients(
    q: str | None = Query(None, min_length=2, max_length=120),
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("settings.manage")),
) -> KeyClientsOut:
    """The clients a key that delivers may be tied to (**D252**, **D254**), for the key dialog.

    Without ``q``: the clients the hub has met, and those keys here name, as before. With
    ``q`` -- a part of a name or an email address -- every client of sabamobela.com that holds
    it, asked of the website as the person (**D254**), each with what the hub holds for them.
    On 30 Nov 2026 the hub had met no client, so the dialog's list was empty and the only way
    left was an id no page showed: nobody could make a delivery key at all.

    The house (**D235**) is never in this list: a key for the team's own accounts says so in
    its own words (``delivers_for`` ``team``), never by picking a client. Read for the person
    asking, who must be able to tie a key at all (``hub.manage``); without it the list is
    empty and says so. The hub not answering still leaves the clients keys name; the website
    not answering is said in ``website`` and ``error``, and the hub's clients still come.
    """
    connected = hub_staff.connected()
    may_tie = principal.allows("hub.manage")
    if not connected or not may_tie:
        return KeyClientsOut(connected=connected, may_tie=may_tie, items=[], website="off")

    in_use = api_keys.clients_in_use(session)
    error: str | None = None
    try:
        hub = _hubs_clients(principal)
    except AppError as problem:
        hub = {}
        error = problem.message or "The hub's list of clients could not be read."

    website_state = "off"
    items: dict[str, KeyClientOut] = {}
    query = (q or "").strip()
    if q is not None and len(query) < 2:
        raise ValidationError("Search with two characters or more.", code="key.search_short")
    if q is not None:
        website = _website_for(principal)
        website_state = website.state
        if website.token is not None:
            try:
                for client in gateway.find_clients(website.token, query, limit=20):
                    items[client.account_id] = _client_out(
                        client,
                        client.account_id,
                        hub=hub.get(client.account_id),
                        known=in_use.get(client.account_id),
                        source="website",
                    )
                website_state = "ok"
            except gateway.CenterUnreachable:
                website_state = "unreachable"
            except gateway.CenterRefusal as refusal:
                website_state = _refusal_state(refusal)
        if website_state != "ok":
            error = _WEBSITE_WORDS.get(website_state, _WEBSITE_WORDS["unreachable"])
            # The website could not be asked: what the hub and the keys know, by their labels.
            needle = query.lower()
            for tenant_id, known in in_use.items():
                if needle in known.label.lower() or needle in tenant_id:
                    items[tenant_id] = _client_out(
                        None, tenant_id, hub=hub.get(tenant_id), known=known, source="key"
                    )
    else:
        for tenant_id, tenant in hub.items():
            items[tenant_id] = _client_out(
                None, tenant_id, hub=tenant, known=in_use.get(tenant_id), source="hub"
            )
        for tenant_id, known in in_use.items():
            if tenant_id not in items:
                # Named by a key and not in the hub's list: the list could not be read, or it is
                # longer than one page. Offered either way -- the hub said yes when it was tied.
                items[tenant_id] = _client_out(None, tenant_id, hub=None, known=known, source="key")
    ordered = sorted(
        items.values(),
        key=lambda c: (
            (c.label or c.name or c.email) == "",
            (c.label or c.name or c.email).lower(),
            -(c.accounts or 0),
            c.tenant_id,
        ),
    )
    return KeyClientsOut(
        connected=True, may_tie=True, items=ordered, error=error, website=website_state
    )


@router.get("/clients/{client_id}", response_model=KeyClientOut)
def confirm_client(
    client_id: str,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("settings.manage")),
) -> KeyClientOut:
    """One Account ID, typed or pasted, confirmed before a key is tied to it (**D254**): who it
    is on sabamobela.com, or why no key can be tied to it -- the same refusals ``POST`` gives,
    asked as the person types instead of after *Create*."""
    if not hub_staff.connected():
        raise ValidationError(
            "This site hands no deliveries to a hub, so a key names no client here.",
            code="key.no_hub",
        )
    _may_tie(principal)
    confirmed = _confirm_client(principal, client_id)
    assert confirmed is not None  # clean_client refused an empty id with a 422
    try:
        hub = _hubs_clients(principal).get(confirmed.tenant_id)
    except AppError:
        hub = None
    known = api_keys.clients_in_use(session).get(confirmed.tenant_id)
    out = _client_out(None, confirmed.tenant_id, hub=hub, known=known, source="website")
    if confirmed.label:
        out.name = confirmed.label
    return out


@router.get("/scopes", response_model=list[ScopeOut])
def list_scopes(
    request: Request,
    _: Principal = Depends(require_permission("settings.manage")),
) -> list[ScopeOut]:
    """What a key may be given — the same permissions a person holds, minus the owner's own.

    Its own endpoint rather than a constant in the frontend, so a permission added to
    ``services/permissions`` appears in the key dialog without a second edit, and cannot be
    offered by a stale browser bundle after it is removed.

    ``remote`` says whether the permission lets a key do anything from another machine
    (**D254**): on a server that is every caller, so the dialog offers only those there, and
    ``POST`` refuses the others.
    """
    remote = _remote_permissions(request)
    return [
        ScopeOut(
            key=item.key,
            label=item.label,
            description=item.description,
            remote=item.key in remote,
        )
        for item in permissions.PERMISSIONS
        # …and minus what no key may carry: the dialog does not offer what minting refuses.
        if not item.owner_only and item.key not in api_keys.NEVER_A_KEYS
    ]


@router.post("", response_model=ApiKeyMintedOut, status_code=201)
def create_key(
    payload: ApiKeyCreate,
    request: Request,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_claimed),
    _: Principal = Depends(require_permission("settings.manage")),
) -> ApiKeyMintedOut:
    """Mint a key and return it **once**.

    ``require_claimed`` before the permission check is not an ordering accident: a key
    carrying ``settings.manage`` would otherwise be able to mint a key carrying anything, and
    a read-only credential that can promote itself is not a read-only credential.

    Where deliveries go on to the hub, a key that delivers says whose its files are or is not
    made (**D252**, **D254**): the team's own stock (``delivers_for`` ``team``) or one client,
    confirmed with sabamobela.com first. One made without was a key every upload refused,
    found out by whoever it was handed to, after they had chosen their files. On a server, a
    permission no remote door asks for is refused too: it would do nothing here.
    """
    _only_what_works_here(request, payload.scopes)
    team, client = _whose(payload)
    delivers = api_keys.DELIVERS in (payload.scopes or [])
    if hub_staff.connected() and delivers and not team and api_keys.clean_client(client) is None:
        raise ValidationError(
            "A key that delivers accounts says whose they are: choose Our team, or find the "
            "client. Untick account delivery for a key that only reads.",
            code="key.no_client",
        )
    label = payload.client_label
    if team or client is not None:
        _may_tie(principal)
    if client is not None and hub_staff.connected():
        # Asked before anything is written (D254): the website, then the hub, then the key.
        confirmed = _confirm_client(principal, client)
        if confirmed is not None and not (label or "").strip():
            label = confirmed.label or None
        _make_known(principal, client)
    minted = api_keys.mint(
        session,
        name=payload.name,
        scopes=payload.scopes,
        expires_in_days=payload.expires_in_days,
        created_by=principal.user_id,
        actor=principal.username,
        client=client,
        client_label=label,
        team=team,
    )
    return ApiKeyMintedOut(
        key=_out(minted.row),
        token=minted.token,
        note=(
            "This is the only time the key is shown. Store it where the other program reads "
            "its configuration from; if it is lost, revoke this one and mint another."
        ),
    )


@router.patch("/{key_id}", response_model=ApiKeyOut)
def update_key(
    key_id: int,
    payload: ApiKeyUpdate,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_claimed),
    _: Principal = Depends(require_permission("settings.manage")),
) -> ApiKeyOut:
    """Rename a live key, take permissions off it, or bring its end closer (**D213**).

    Never more permissions and never more time: a key's secret is in somebody else's file, so
    that is a new key, handed over on purpose (``/rotate``, or ``POST``). A key that says
    nobody's accounts may be told whose, once (**D234**): the team's own or a client confirmed
    with sabamobela.com (**D254**)."""
    team, client = _whose(payload)
    label = payload.client_label
    if team or client is not None:
        _may_tie(principal)
    if client is not None and hub_staff.connected():
        current = session.get(ApiKey, key_id)
        if current is None or current.hub_tenant_id != api_keys.clean_client(client):
            confirmed = _confirm_client(principal, client)
            if confirmed is not None and not (label or "").strip():
                label = confirmed.label or None
            _make_known(principal, client)
    return _out(
        api_keys.update(
            session,
            key_id,
            name=payload.name,
            scopes=payload.scopes,
            expires_in_days=payload.expires_in_days,
            actor=principal.username,
            client=client,
            client_label=label,
            team=team,
        )
    )


@router.post("/{key_id}/rotate", response_model=ApiKeyMintedOut, status_code=201)
def rotate_key(
    key_id: int,
    payload: ApiKeyRotate,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_claimed),
    _: Principal = Depends(require_permission("settings.manage")),
) -> ApiKeyMintedOut:
    """A new secret with the same name and permissions, returned **once**; the old key stops
    now or after ``grace_minutes`` (**D213**). ``require_claimed`` for the reason minting has
    it: a key must not be able to give itself a fresh secret."""
    minted = api_keys.rotate(
        session,
        key_id,
        grace_minutes=payload.grace_minutes,
        created_by=principal.user_id,
        actor=principal.username,
    )
    return ApiKeyMintedOut(
        key=_out(minted.row),
        token=minted.token,
        note=(
            "This is the only time the new key is shown. Put it where the program reads its "
            "configuration from"
            + (
                " before the old one stops."
                if payload.grace_minutes
                else "; the old key no longer works."
            )
        ),
    )


@router.post("/{key_id}/revoke", response_model=ApiKeyOut)
def revoke_key_explicit(
    key_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_claimed),
    _: Principal = Depends(require_permission("settings.manage")),
) -> ApiKeyOut:
    """Turn a key off. Immediate — the next request it makes is refused and written down."""
    return _out(api_keys.revoke(session, key_id, actor=principal.username))


@router.delete("/{key_id}")
def delete_or_revoke_key(
    key_id: int,
    purge: bool = False,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_claimed),
    _: Principal = Depends(require_permission("settings.manage")),
):
    """Turn a key off or permanently delete it.

    If purge=True, the key is permanently removed from the database — only once it is revoked
    or expired; a live key answers 409 (revoke it first).
    If purge=False, the key is revoked (marked revoked_at) so its history remains.
    """
    if purge:
        api_keys.delete_key(session, key_id, actor=principal.username)
        return {"ok": True, "id": key_id, "deleted": True}
    return _out(api_keys.revoke(session, key_id, actor=principal.username))
