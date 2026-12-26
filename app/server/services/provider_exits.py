"""An exit from a connected proxy account — composed for each account, in its own country.

Asked on 2026-10-20: *"in Inventory, select the rows and change the proxy; if two proxy accounts
are connected, choose which one … Active Stock has lots of accounts on kookeey proxies — change
them to NodeMaven, dynamically."* *Change proxy* could already point a selection at **one** exit,
a typed line or a saved proxy. That is the manual case, and for residential stock the wrong one:
every account in the selection then dials through one address, which is what a per-account exit
exists to avoid.

A provider account is not an exit. It is the right to **compose** one per account: the exit
country and the sticky IP are in the credential, not allocated by a call
(docs/nodemaven/DYNAMIC_PROXY.md, docs/kookeey/DYNAMIC_PROXY.md). So moving an
account onto a provider is ``reproxy``'s recipe with a different source:

1. compose a handful of fresh sticky sessions **in the account's own country**;
2. probe each one through to Telegram, and keep the first that answers;
3. point the account at it, and verify through it — a proved sign-in is the only thing that
   says an exit works for *this* account (**B3**).

An account is never moved onto an exit that did not answer, and a verify is never spent through
one: when nothing answers, the account keeps the exit it had and the row says why.

The credential is stored the way registrators write it — the provider's **template**
(``NODEMAVEN_PROXYPWD``; ``KOOKEEY_AUTHPWD-<ISO>-<session>``, under ``<developer id>-<security
name>``) — and resolved at every dial (``proxies.resolve_password`` / ``resolve_username``). So a
rotated provider password is one re-connect on *Connects → Proxy*, not an inventory-wide repair.
"""

from __future__ import annotations

import asyncio
import re
import secrets
from dataclasses import asdict, dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError, ValidationError
from ..domain.proxy_kind import kind_for
from ..domain.sidecar import Proxy as ProxyValue
from ..domain.states import TaskState
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Proxy, Task
from ..infra.secrets import secret_box
from ..infra.vault import Vault
from . import audit, inventory, proxy_provider
from . import proxies as proxy_service
from .verification import VerificationReport, verify_account

log = get_logger("provider_exits")

NODEMAVEN = proxy_provider.PROVIDER_NODEMAVEN
KOOKEEY = proxy_provider.PROVIDER
PROVIDERS = (NODEMAVEN, KOOKEEY)
NAMES = {NODEMAVEN: "NodeMaven", KOOKEEY: "Kookeey"}

#: The worker task that moves one account. Registered in the *verify* lane beside
#: ``reproxy_and_verify``: the same minutes of network through one account's own exit.
TASK = "provider_exit_and_verify"

#: Fresh sessions probed per account before giving up — one exit IP each, as in ``reproxy``.
DEFAULT_TRIES = 4

#: NodeMaven's filter values; anything else reads as a wrong password (DYNAMIC_PROXY.md, *TTL,
#: type, filter and speed must be well-formed*), so a stored value outside these is dropped.
_NODEMAVEN_FILTERS = frozenset({"low", "medium", "high"})

#: The targeting segments a NodeMaven username can carry after its base. A username connected
#: with its tail already on (``<user>-country-us-sid-…``) is cut back to the base here, so a
#: composed exit never carries two countries.
_NODEMAVEN_SEGMENT = re.compile(
    r"-(?:country|region|city|isp|type|ipv4|sid|ttl|filter|speed|norotate)-", re.IGNORECASE
)

#: The token length kookeey sessions carry in this stock (``…-CV-40343079``).
_KOOKEEY_SESSION_DIGITS = 8


@dataclass(frozen=True, slots=True)
class ProviderChoice:
    """One connected proxy account, as *Change proxy* offers it."""

    key: str
    name: str
    connected: bool
    usable: bool
    reason: str | None
    """Why it cannot be used right now, in words — ``None`` when it can."""
    gateway: str
    accounts: int
    """Accounts dialling through this provider now."""
    is_default: bool = False
    """The operator's default proxy account (Connects → Proxy) — offered first, never forced."""


@dataclass(frozen=True, slots=True)
class Candidate:
    stored: ProxyValue
    """What the row keeps: the provider's template, resolved at every dial."""
    dialled: ProxyValue
    """What the probe dials: both credential halves resolved, as a real dial resolves them."""


# --------------------------------------------------------------------------- which providers


def _nodemaven_settings() -> dict:
    with proxy_provider._lock:
        return dict(proxy_provider._sealed_nodemaven or {})


def _nodemaven_reason() -> str | None:
    if not _nodemaven_settings():
        return "not connected — connect it on Connects → Proxy"
    if not secret_box.unlocked:
        return "the vault is locked — unlock the app to use its credentials"
    if (
        not proxy_provider.connected_nodemaven_user()
        or not proxy_provider.connected_nodemaven_pass()
    ):
        return (
            "its proxy username and password are not stored — reconnect it on Connects → Proxy "
            "and let it read them from the account"
        )
    return None


def _kookeey_reason(session: Session) -> str | None:
    if proxy_provider.source() is None:
        return "not connected — connect it on Connects → Proxy"
    if proxy_provider.connected_here() and not secret_box.unlocked:
        return "the vault is locked — unlock the app to use its credentials"
    if not (proxy_provider.security_name() and proxy_provider.security_pass()):
        return "its security name and pass are not both available"
    if not proxy_provider._developer_id(session):
        return "its developer id is unknown — connect it with the developer id on Connects → Proxy"
    return None


def _gateway(provider: str) -> tuple[str, int, str]:
    """Host, port and transport a composed exit dials."""
    if provider == NODEMAVEN:
        stored = _nodemaven_settings()
        host = str(stored.get("gateway_host") or proxy_provider.DEFAULT_NODEMAVEN_GATEWAY[0])
        port = int(stored.get("gateway_port") or proxy_provider.DEFAULT_NODEMAVEN_GATEWAY[1])
        # NodeMaven decides the transport by port (HTTP 8080–9080, SOCKS5 1080–2080), so the
        # one rule every other dial obeys decides it here too (`domain/proxy_kind.py`).
        return host, port, kind_for(stored.get("gateway_scheme") or "socks5", host, port)
    host, port = proxy_provider.DEFAULT_GATEWAY
    return host, port, "socks5"


def _accounts_on(session: Session, provider: str) -> int:
    marker = "nodemaven" if provider == NODEMAVEN else "kookeey"
    return (
        session.scalar(
            select(func.count(Account.id))
            .join(Proxy, Account.proxy_id == Proxy.id)
            .where(Account.deleted_at.is_(None), func.lower(Proxy.host).like(f"%{marker}%"))
        )
        or 0
    )


def choices(session: Session) -> list[ProviderChoice]:
    """Every proxy account this app knows how to compose an exit from, connected or not."""
    out = []
    default = proxy_provider.default_provider(session)
    for key in PROVIDERS:
        reason = _nodemaven_reason() if key == NODEMAVEN else _kookeey_reason(session)
        connected = proxy_provider.is_connected(key)
        host, port, kind = _gateway(key)
        out.append(
            ProviderChoice(
                key=key,
                name=NAMES[key],
                connected=connected,
                usable=reason is None,
                reason=reason,
                gateway=f"{kind}://{host}:{port}",
                accounts=_accounts_on(session, key),
                is_default=key == default,
            )
        )
    return out


def refuse_unusable(session: Session, provider: str) -> None:
    """Asked once per batch, before a single account is touched."""
    if provider not in PROVIDERS:
        raise ValidationError(
            f"{provider!r} is not a proxy account this app can compose exits from "
            f"({', '.join(PROVIDERS)})."
        )
    reason = _nodemaven_reason() if provider == NODEMAVEN else _kookeey_reason(session)
    if reason is not None:
        raise ConflictError(f"{NAMES[provider]} cannot be used: {reason}.", code="proxy.provider")


def usable(session: Session) -> list[str]:
    """The proxy accounts an exit can be composed from right now, the default one first."""
    default = proxy_provider.default_provider(session)
    ready = [
        key
        for key in PROVIDERS
        if (_nodemaven_reason() if key == NODEMAVEN else _kookeey_reason(session)) is None
    ]
    return sorted(ready, key=lambda key: key != default)


def give_one(
    session: Session, account: Account, *, asked_by: str, scan_conversations: bool = False
) -> str | None:
    """Queue an exit for an account that arrived with none → the provider, or ``None``.

    An account with no exit is never dialled (**D99**), and a pair whose file names no proxy, or
    whose file was built here, has none: it was taken in and stayed *no exit* until a person
    gave it one (``todo.md`` §52, 3). The import asks here once its check has answered so.

    Nothing is raised and nothing is said for an account that may not be given one: with no
    proxy account connected, or no country to look in, *no exit* is already its answer.
    ``asked_by`` is part of the task's key, so one import asks once. ``scan_conversations``
    goes with it: the import wants the chats of what signs in read, and this account signs in
    for the first time through that task.
    """
    from ..worker import enqueue

    for provider in usable(session):
        try:
            refuse_move(session, account, provider)
        except (ConflictError, ValidationError):
            continue
        if _moving_already(session, account):
            return provider
        enqueue(
            session,
            TASK,
            {
                "phone": account.phone,
                "provider": provider,
                "scan_conversations": scan_conversations,
            },
            idempotency_key=f"exit:{asked_by}:{account.phone}",
            account_id=account.id,
        )
        return provider
    return None


# --------------------------------------------------------------------------- composing


def _nodemaven_base(user: str) -> str:
    return _NODEMAVEN_SEGMENT.split(user, maxsplit=1)[0]


def compose(
    session: Session, provider: str, country_iso: str, *, count: int = DEFAULT_TRIES
) -> list[Candidate]:
    """Fresh sticky sessions for one country, from one connected provider account.

    Pure composition — nothing is dialled, nothing is written. Empty when the provider cannot
    be used right now (the caller has already said why, through :func:`refuse_unusable`).
    """
    iso = (country_iso or "").strip()
    reason = _nodemaven_reason() if provider == NODEMAVEN else _kookeey_reason(session)
    if not iso or reason is not None:
        return []
    host, port, kind = _gateway(provider)
    # Read once per account, not once per candidate: the username is decrypted, and the
    # developer id is looked for across every kookeey exit in service.
    if provider == NODEMAVEN:
        stored_settings = _nodemaven_settings()
        base = _nodemaven_base(proxy_provider.connected_nodemaven_user() or "")
    else:
        kookeey_user = f"{proxy_provider._developer_id(session)}-{proxy_provider.security_name()}"
    candidates: list[Candidate] = []
    seen: set[str] = set()
    while len(candidates) < max(1, count):
        if provider == NODEMAVEN:
            # The grammar NodeMaven documents, in its own order: country, type, sid, filter.
            # One sid per account, minted here and kept on the row — the account's identity,
            # which moves it to another IP only when a new one is minted (DYNAMIC_PROXY.md).
            sid = secrets.token_hex(7)[:13]
            if sid in seen:
                continue
            seen.add(sid)
            username = f"{base}-country-{iso.lower()}"
            if str(stored_settings.get("ip_type") or "").lower() == "mobile":
                username += "-type-mobile"
            username += f"-sid-{sid}"
            mode = str(stored_settings.get("filter") or "").lower()
            if mode in _NODEMAVEN_FILTERS:
                username += f"-filter-{mode}"
            stored = ProxyValue(
                kind=kind,
                host=host,
                port=port,
                rdns=True,
                username=username,
                password=proxy_service._NODEMAVEN_PASSWORD_TEMPLATE,
            )
        else:
            token = "".join(secrets.choice("0123456789") for _ in range(_KOOKEEY_SESSION_DIGITS))
            if token in seen:
                continue
            seen.add(token)
            stored = ProxyValue(
                kind=kind,
                host=host,
                port=port,
                rdns=True,
                # Both halves are resolved at every dial; the security name is substituted
                # whatever is written here, and the pass replaces the template's head.
                username=kookeey_user,
                password=f"{proxy_service._KOOKEEY_PASSWORD_TEMPLATE}-{iso.upper()}-{token}",
            )
        dialled = proxy_service.resolved_value(stored)
        if dialled is not None:
            candidates.append(Candidate(stored=stored, dialled=dialled))
    return candidates


# --------------------------------------------------------------------------- one account


def _provider_now(session: Session, account: Account) -> str:
    row = session.get(Proxy, account.proxy_id) if account.proxy_id else None
    return proxy_service.provider_of(row.host if row is not None else None)


def _same_provider_account(session: Session, account: Account, provider: str) -> bool:
    """Is ``account`` already on ``provider`` — and for Kookeey, the same developer id?"""
    if _provider_now(session, account) != provider:
        return False
    if provider == KOOKEEY:
        row = session.get(Proxy, account.proxy_id) if account.proxy_id else None
        row_dev, sep, _ = (row.username or "").partition("-") if row is not None else ("", "", "")
        connected_dev = proxy_provider.connected_developer_id()
        if (
            sep
            and row_dev.isdigit()
            and connected_dev
            and connected_dev.isdigit()
            and row_dev != connected_dev
        ):
            return False
    return True


def refuse_move(session: Session, account: Account, provider: str) -> None:
    """Why this one account cannot be moved onto ``provider`` — raised before anything changes."""
    # Sold / offered / undialable, and — for a new exit — a working account is left alone
    # (``refuse_dial``; the alive block is the 2026-10-21 safeguard).
    inventory.refuse_dial(account, new_exit=True)
    if not (account.country_iso or "").strip():
        raise ConflictError(
            "This account's country is unknown, so an exit cannot be targeted to it — and an exit "
            "in another country is not the one Telegram registered it from.",
            code="account.no_country",
        )
    if _same_provider_account(session, account, provider):
        raise ConflictError(
            f"It already dials through {NAMES[provider]}.", code="account.exit_already_there"
        )


#: How the preview counts a refusal: the short words the dialog prints beside a provider.
_SKIP_WORDS = {
    "account.sold": "sold",
    "account.sold_before": "with a buyer",
    "account.offered": "being offered",
    "account.undialable": "cannot be dialled",
    "account.no_country": "no country",
    "account.exit_already_there": "already on it",
    "account.alive": "working — not moved",
    "account.flood_wait": "Telegram asked it to wait — not moved",
}


def preview(session: Session, phones: list[str]) -> dict:
    """What *Change proxy → From a proxy account* would do to a selection, per provider.

    Read before the operator chooses, so the choice is made against what it will do — *"30 of 37
    move; 5 are already on it, 2 are sold"* — rather than learned from the skip list after. The
    same refusals :func:`queue` raises, counted instead of raised; nothing is written.
    """
    accounts = {
        account.phone: account
        for account in session.scalars(
            select(Account).where(Account.phone.in_(phones), Account.deleted_at.is_(None))
        )
    }
    on: dict[str, int] = {}
    for account in accounts.values():
        now = _provider_now(session, account)
        on[now] = on.get(now, 0) + 1

    providers = []
    for choice in choices(session):
        movable, skipped = 0, {}
        for phone in dict.fromkeys(phones):
            account = accounts.get(phone)
            if account is None:
                word = "not in inventory"
            else:
                try:
                    refuse_move(session, account, choice.key)
                    movable += 1
                    continue
                except ConflictError as exc:
                    word = _SKIP_WORDS.get(exc.code, "cannot be moved")
            skipped[word] = skipped.get(word, 0) + 1
        providers.append({**asdict(choice), "movable": movable, "skipped": skipped})
    return {"providers": providers, "on": on}


def _moving_already(session: Session, account: Account) -> bool:
    return (
        session.scalar(
            select(func.count(Task.id)).where(
                Task.kind == TASK,
                Task.account_id == account.id,
                Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
            )
        )
        or 0
    ) > 0


def queue(session: Session, phones: list[str], provider: str, *, actor: str) -> dict:
    """The bulk action: one task per account that can move, a named reason for each that cannot.

    The provider is asked about once, before anything is queued — a locked vault is a refusal of
    the request, not the same skip repeated for every row.
    """
    refuse_unusable(session, provider)
    queued, skipped = [], []
    for phone in phones:
        try:
            account = inventory.get_account(session, phone)
            refuse_move(session, account, provider)
            if _moving_already(session, account):
                raise ConflictError(f"It is already being moved to {NAMES[provider]}.")
        except Exception as exc:  # a refused number must not abort the batch
            skipped.append({"phone": phone, "reason": getattr(exc, "message", None) or str(exc)})
            continue
        from ..worker import enqueue

        enqueue(
            session, TASK, {"phone": account.phone, "provider": provider}, account_id=account.id
        )
        queued.append(phone)
    if queued:
        audit.record(
            session,
            action="account.exit_move_queued",
            actor=actor,
            entity_type="proxy",
            entity_id=provider,
            after={"provider": provider, "queued": len(queued), "skipped": len(skipped)},
        )
    return {"action": "provider_exit", "changed": len(queued), "skipped": skipped}


def _first_answered(candidates: list[Candidate], probes: dict) -> Candidate | None:
    """The first candidate, in the order composed, whose probe answered."""
    return next(
        (c for c in candidates if (p := probes.get(c.dialled.identity)) is not None and p.ok),
        None,
    )


async def _probe(phone: str, candidates: list[Candidate]) -> dict:
    """Ask the account's own data centre through each exit, as *Fresh exit* does: one that carries
    another data centre can still reset every connection to this one (``bugs.md``, 2026-11-18)."""
    home = Vault().session_path(phone)
    dialled = [candidate.dialled for candidate in candidates]
    centres = proxy_service.data_centres((value, home) for value in dialled)
    return await asyncio.to_thread(proxy_service.probe_many, dialled, centres=centres)


async def _through_the_other_door(
    phone: str, country_iso: str, tries: int
) -> tuple[list[Candidate], dict] | None:
    """Every fresh NodeMaven exit missed: ask the doors themselves, once.

    NodeMaven's two doors (SOCKS5 1080, HTTP 8080) lead to one pool. When the door in use is
    shut on this machine and the other answers, the account moves to that door — remembered,
    so the next move starts there — and the exits are composed once more through it. When the
    door in use answers, the misses were the country's: the same pool through the other door
    would miss the same way, so nothing is dialled again. ``None`` means no second round.
    """
    user = proxy_provider.connected_nodemaven_user()
    password = proxy_provider.connected_nodemaven_pass()
    if not user or not password:
        return None
    host, port, scheme = proxy_provider.nodemaven_gateway()
    dials = await asyncio.to_thread(proxy_provider.dial_nodemaven_doors, user, password, host=host)
    with session_scope() as session:
        door = proxy_provider.remember_nodemaven_doors(session, dials)
        if door is None or door == (scheme, port):
            return None
        log.info("provider_exit.other_door", country=country_iso, door=f"{door[0]}:{door[1]}")
        candidates = compose(session, NODEMAVEN, country_iso, count=tries)
    return candidates, await _probe(phone, candidates)


def _why_none_answered(provider: str, codes: set[str]) -> str:
    name = NAMES[provider]
    if "auth_failed" in codes:
        return (
            f"every fresh {name} exit was refused (auth_failed) — its proxy credentials look "
            "stale; reconnect it on Connects → Proxy. The account keeps its current exit"
        )
    return (
        f"no fresh {name} exit answered in this country — its pool may be down here, or the "
        "account is out of traffic. The account keeps its current exit"
    )


async def move_and_verify(
    phone: str, provider: str, *, owner: str = "worker", tries: int = DEFAULT_TRIES
) -> VerificationReport:
    """Move one account onto ``provider``, then verify it through the new exit (the task body)."""
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        try:
            # Asked again at run time: the account may have been offered, sold or moved since
            # the batch was queued, and the vault may have been locked.
            refuse_unusable(session, provider)
            refuse_move(session, account, provider)
        except (ConflictError, ValidationError) as exc:
            audit.record(
                session,
                action="account.exit_move_skipped",
                actor=owner,
                entity_type="account",
                entity_id=phone,
                after={"provider": provider, "detail": exc.message},
            )
            return VerificationReport(
                phone,
                "skipped",
                account.liveness.value,
                account.availability.value,
                exc.message,
            )
        iso = account.country_iso or ""
        candidates = compose(session, provider, iso, count=tries)
        was = _provider_now(session, account)

    probes = await _probe(phone, candidates)
    chosen = _first_answered(candidates, probes)

    if (
        chosen is None
        and provider == NODEMAVEN
        and "auth_failed" not in {p.code for p in probes.values()}
    ):
        again = await _through_the_other_door(phone, iso, tries)
        if again is not None:
            candidates, probes = again
            chosen = _first_answered(candidates, probes)

    if chosen is None:
        detail = _why_none_answered(provider, {p.code for p in probes.values()})
        with session_scope() as session:
            account = inventory.get_account(session, phone)
            audit.record(
                session,
                action="account.exit_move_failed",
                actor=owner,
                entity_type="account",
                entity_id=phone,
                after={"provider": provider, "detail": detail, "tried": len(candidates)},
            )
            report = VerificationReport(
                phone, "unreachable", account.liveness.value, account.availability.value, detail
            )
        log.warning("provider_exit.none_answered", phone=phone, provider=provider)
        return report

    with session_scope() as session:
        account = inventory.get_account(session, phone)
        try:
            # The probes took seconds; an offer may have started in them.
            refuse_move(session, account, provider)
        except ConflictError as exc:
            return VerificationReport(
                phone, "skipped", account.liveness.value, account.availability.value, exc.message
            )
        row = proxy_service.get_or_create(session, chosen.stored)
        proxy_service.assign_to_account(session, account, row, actor=owner)
        audit.record(
            session,
            action="account.exit_moved",
            actor=owner,
            entity_type="account",
            entity_id=phone,
            after={
                "from": was,
                "to": provider,
                "proxy_id": row.id,
                "probe_ms": probes[chosen.dialled.identity].ms,
            },
        )
        account.updated_at = utcnow()
        # A session the registrator saved at the password wall has never signed in, so a dial
        # proves nothing new about it — the import does not dial these for exactly that reason
        # (todo.md §3). It keeps the new exit; the dial waits until the password is dealt with.
        wall = account.cloud_password_unreachable
        liveness, availability = account.liveness.value, account.availability.value
    log.info("provider_exit.moved", phone=phone, provider=provider, proxy_id=row.id)
    if wall:
        return VerificationReport(
            phone,
            "moved",
            liveness,
            availability,
            f"moved to {NAMES[provider]}; not dialled — a session saved at the password wall has "
            "never signed in, so there is nothing to prove through the new exit yet",
        )

    # Proved through the new exit. A live account stays (or becomes) sellable on its own; one
    # Telegram refuses is filed under its fate, as any verify files it (**D69**).
    return await verify_account(phone, owner=owner)
