"""The proxy provider account — kookeey's security identity, connected in the app.

kookeey composes every exit's credential from one account-wide identity: the **security name**
(the username's second segment, after the developer id) and the **security pass** (the
password's first segment). Until 2026-10-07 the only place for it was a `.env` file — read once at
startup, placed by hand on every machine, and ignored without a word when the file was saved
as `env`, which is how a dozen freshly imported accounts sat unreachable that afternoon. The
operator asked to connect it the way a Telegram account is connected: on *Connects → Proxy*,
tested, and in use at once (todo.md §7).

So it can now live in the app. Connecting tests the identity by dialling Telegram through the
gateway with it, then seals both halves under the vault key in one `settings` row
(:data:`KEY`) — the vault's AES-256-GCM, each half under its own AAD — and the very next dial
resolves with it: `proxies.resolve_password` and `resolve_username` put :func:`connected_pass`
and :func:`connected_name` ahead of the process environment's values, which they still read themselves.
Neither half is ever returned, logged or audited in the clear; the API carries a masked hint.

**Read from memory, not from the database.** The resolvers run on every dial and probe, and in
pure tests that never set up a data folder — where a lazy read would open the operator's own
`data/app.db`. So the sealed row is loaded once at startup (:func:`load`, from the lifespan and
from the CLI that resolves), and replaced in memory by :func:`connect` and :func:`disconnect`.
It is held sealed: decryption happens per use, and only while the vault is unlocked.

Dial-time resolution is what makes "at once" true for accounts imported *before* the identity
existed: their exits hold the sidecar's template and are resolved on every dial
(`verification.build_credential`). An exit stored with an *older* identity's pass is a rotation,
which still needs `proxy-refresh` (docs/kookeey/SECURITY.md).
"""

from __future__ import annotations

import base64
import re
import threading
from typing import Any

from sqlalchemy import and_, case, func, select, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from ..config import get_settings
from ..domain.errors import ConflictError
from ..infra.db import in_parts, iso_millis, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Proxy, SettingRow
from ..infra.secrets import secret_box
from .proxies import ProxyProbe

log = get_logger("proxy_provider")

#: The one row the identity lives in. Not under `config.` — that prefix is Site Settings'
#: allow-list, which no credential may ever appear in.
KEY = "proxy_provider.kookeey"
PROVIDER = "kookeey"
DEFAULT_GATEWAY = ("gate.kookeey.info", 1000)

KEY_NODEMAVEN = "proxy_provider.nodemaven"
PROVIDER_NODEMAVEN = "nodemaven"
DEFAULT_NODEMAVEN_GATEWAY = ("gate.nodemaven.com", 1080)

#: Which connected proxy account is the default — the operator's choice on Connects → Proxy
#: (2026-11-09). Not a credential, so not sealed; not under `config.` either, which is Site
#: Settings' allow-list. An *ordering*, as the default Telegram account is (**D56**): offered
#: first where a proxy account is picked (*Change proxy → From a proxy account*), never put on
#: an account by itself — an imported account dials through the provider its own file names.
KEY_DEFAULT = "proxy_provider.default"
PROVIDERS = (PROVIDER, PROVIDER_NODEMAVEN)
PROVIDER_NAMES = {PROVIDER: "Kookeey", PROVIDER_NODEMAVEN: "NodeMaven"}

#: The shapes kookeey's Security page allows (docs/kookeey/ACCOUNT_CONFIGURATION.md). Both halves
#: are joined into credentials with `-`, so a value carrying one would split wrongly at every
#: dial: alphanumeric is a correctness rule here, not tidiness.
NAME_RULE = re.compile(r"^[A-Za-z0-9]{6,16}$")
PASS_RULE = re.compile(r"^[A-Za-z0-9]{8,24}$")
DEVELOPER_ID_RULE = re.compile(r"^[0-9]{4,12}$")
TOKEN_RULE = re.compile(r"^[A-Za-z0-9+/=_\-]{16,128}$")

_HALVES = ("security_name", "security_pass", "developer_token")

_lock = threading.Lock()
_sealed: dict[str, Any] | None = None
_sealed_nodemaven: dict[str, Any] | None = None


# --------------------------------------------------------------------------- memory


def reset() -> None:
    """Forget the loaded identity. Tests rebuild the database under us; so must this."""
    global _sealed, _sealed_nodemaven
    with _lock:
        _sealed = None
        _sealed_nodemaven = None


def load(session: Session) -> bool:
    """Read the sealed row into memory. Returns whether one was connected here."""
    global _sealed, _sealed_nodemaven
    row = session.get(SettingRow, KEY)
    value = dict(row.value) if row is not None and isinstance(row.value, dict) else None

    nm_row = session.get(SettingRow, KEY_NODEMAVEN)
    nm_value = dict(nm_row.value) if nm_row is not None and isinstance(nm_row.value, dict) else None

    with _lock:
        _sealed = value
        _sealed_nodemaven = nm_value
    return value is not None or nm_value is not None


def _open(half: str) -> str | None:
    """One half of the identity connected here, in the clear — or None when nothing was
    connected, or the vault is locked, or the row cannot be opened with this vault's key."""
    with _lock:
        sealed = _sealed
    blob = (sealed or {}).get(half)
    if not blob or not secret_box.unlocked:
        return None
    try:
        raw = secret_box.decrypt(base64.b64decode(blob), table="settings", column=KEY, row=half)
    except Exception:  # a row sealed by another vault, or tampered with
        log.warning("proxy_provider.unreadable", half=half)
        return None
    return raw.decode() if raw else None


def _open_nodemaven(half: str) -> str | None:
    with _lock:
        sealed = _sealed_nodemaven
    blob = (sealed or {}).get(half)
    if not blob or not secret_box.unlocked:
        return None
    try:
        raw = secret_box.decrypt(
            base64.b64decode(blob), table="settings", column=KEY_NODEMAVEN, row=half
        )
    except Exception:
        log.warning("proxy_provider.nodemaven.unreadable", half=half)
        return None
    return raw.decode() if raw else None


def connected_pass() -> str | None:
    """The security pass connected here, if any. `proxies.resolve_password` puts it ahead of
    the process environment's, which it still reads itself."""
    return _open("security_pass")


def connected_name() -> str | None:
    """The security name connected here, if any. `proxies.resolve_username` puts it ahead of
    the process environment's."""
    return _open("security_name")


def connected_token() -> str | None:
    """The developer token connected here, if any."""
    return _open("developer_token")


def connected_developer_id() -> str | None:
    """The kookeey developer id connected here, if any — not secret, read from memory."""
    with _lock:
        stored = (_sealed or {}).get("developer_id")
    value = str(stored).strip() if stored else ""
    return value or None


def nodemaven_settings() -> dict:
    """What NodeMaven is connected with here and is no secret: its gateway, IP type and filter
    (D259: a member's PC is connected with the same)."""
    with _lock:
        kept = dict(_sealed_nodemaven or {})
    return {key: kept.get(key) for key in ("gateway_host", "ip_type", "filter")}


def connected_nodemaven_key() -> str | None:
    return _open_nodemaven("api_key")


def connected_nodemaven_user() -> str | None:
    return _open_nodemaven("proxy_username")


def connected_nodemaven_pass() -> str | None:
    return _open_nodemaven("proxy_password")


def nodemaven_gateway() -> tuple[str, int, str]:
    """``(host, port, scheme)`` the connected NodeMaven account dials through — not secret.

    The door in use: the first of :data:`NODEMAVEN_DOORS` that answered when the account was
    connected, moved by *Check gateway* or a move when it stops answering."""
    with _lock:
        sealed = dict(_sealed_nodemaven or {})
    host = str(sealed.get("gateway_host") or DEFAULT_NODEMAVEN_GATEWAY[0])
    port = int(sealed.get("gateway_port") or DEFAULT_NODEMAVEN_GATEWAY[1])
    scheme = str(sealed.get("gateway_scheme") or ("socks5" if port == 1080 else "http"))
    return host, port, scheme


#: NodeMaven's two doors into one pool, in the order they are used: SOCKS5 on 1080 and HTTP on
#: 8080 (docs/nodemaven/DYNAMIC_PROXY.md). One login opens both, and an exit's country and
#: sticky IP are in its username, so the door decides nothing but whether this machine's
#: network lets the dial through. Until 2026-11-09 the connect dialog asked the operator to
#: pick one — *"our system must be capable both ports"* — and now both are dialled, and the
#: first that answers is the one used.
NODEMAVEN_DOORS: tuple[tuple[str, int], ...] = (("socks5", 1080), ("http", 8080))


def dial_nodemaven_doors(
    username: str, password: str, *, host: str | None = None, timeout_s: float = 6.0
) -> list[dict[str, Any]]:
    """Dial Telegram once through each NodeMaven door, both at once.

    One entry per door, in :data:`NODEMAVEN_DOORS` order: ``{scheme, port, ok, code, detail,
    ms}``. Nothing secret is in it — the login is dialled, never returned. A username with no
    country of its own is asked for any country, the way the gateway check always has been.
    """
    from ..domain.sidecar import Proxy as ProxyValue
    from . import proxies as proxy_service

    gate = (host or "").strip() or DEFAULT_NODEMAVEN_GATEWAY[0]
    user = username if "-country-" in username else f"{username}-country-any"
    values = [
        ProxyValue(kind=scheme, host=gate, port=port, username=user, password=password)
        for scheme, port in NODEMAVEN_DOORS
    ]
    answers = proxy_service.probe_many(values, timeout_s=timeout_s)
    dials = []
    for (scheme, port), value in zip(NODEMAVEN_DOORS, values, strict=True):
        probe = answers.get(value.identity) or ProxyProbe(False, "unreachable", "not dialled")
        dials.append(
            {
                "scheme": scheme,
                "port": port,
                "ok": probe.ok,
                "code": probe.code,
                "detail": probe.detail,
                "ms": probe.ms,
            }
        )
    return dials


def _opened(dial: dict[str, Any]) -> bool:
    """The door took the login. That the address behind it did not carry Telegram says nothing
    against the door: both lead to one pool, and the next address may carry it."""
    from . import proxies

    return bool(dial["ok"]) or dial["code"] == proxies.NO_TELEGRAM


def door_answered(dials: list[dict[str, Any]]) -> tuple[str, int] | None:
    """``(scheme, port)`` of the first door Telegram answered through, in the order doors are used,
    or of the first that only took the login."""
    doors = [*(d for d in dials if d["ok"]), *(d for d in dials if _opened(d))]
    return next(((d["scheme"], d["port"]) for d in doors), None)


def doors_said(dials: list[dict[str, Any]]) -> str:
    """``SOCKS5 1080 answered in 382 ms · HTTP 8080: timed out`` — one phrase for each door."""
    return " · ".join(
        f"{d['scheme'].upper()} {d['port']} answered in {d['ms']} ms"
        if d["ok"]
        else f"{d['scheme'].upper()} {d['port']}: {d['detail'] or d['code']}"
        for d in dials
    )


def _doors_record(
    dials: list[dict[str, Any]], previous: dict[str, Any] | None = None
) -> dict[str, Any]:
    """What is kept of a door dial — whether it answered, what it said, how fast, and when.
    Keyed by scheme; a door not dialled this time keeps what it said before."""
    record = dict(previous or {})
    at = iso_millis(utcnow())
    for d in dials:
        record[d["scheme"]] = {
            "port": d["port"],
            "ok": d["ok"],
            "code": d["code"],
            "ms": d["ms"],
            "checked_at": at,
        }
    return record


def remember_nodemaven_doors(
    session: Session | None, dials: list[dict[str, Any]]
) -> tuple[str, int] | None:
    """Keep what each door answered, and move to one that answers when the door in use did not.

    Returns the ``(scheme, port)`` in use afterwards, or ``None`` when no NodeMaven account is
    sealed here. Both answering is no reason to move: the door in use stays, so nothing flaps.
    With no session nothing is written and nothing moves — the answer is only computed.

    The doors take up to 8 s each to answer, and a *Disconnect* can land in between (2026-11-22
    16:22 UTC: the row was deleted, the write matched nothing, the route answered 500). So the
    row is read fresh — never from what the session held before the dial — and written only
    where it still is: gone means the account is no longer here, and ``None`` is returned with
    nothing written back and nothing sealed again in memory.
    """
    global _sealed_nodemaven
    row = (
        session.execute(
            select(SettingRow)
            .where(SettingRow.key == KEY_NODEMAVEN)
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if session is not None
        else None
    )
    if row is not None and isinstance(row.value, dict):
        sealed = dict(row.value)
    else:
        with _lock:
            sealed = dict(_sealed_nodemaven or {})
    if not sealed:
        return None
    current = (
        str(sealed.get("gateway_scheme") or NODEMAVEN_DOORS[0][0]),
        int(sealed.get("gateway_port") or NODEMAVEN_DOORS[0][1]),
    )
    answered = {(d["scheme"], d["port"]) for d in dials if _opened(d)}
    door = door_answered(dials) if answered and current not in answered else current
    if row is None or door is None:
        return door
    value = {
        **sealed,
        "gateways": _doors_record(dials, sealed.get("gateways")),
        "gateway_scheme": door[0],
        "gateway_port": door[1],
    }
    written = session.execute(
        update(SettingRow)
        .where(SettingRow.key == KEY_NODEMAVEN)
        .values(value=value)
        .execution_options(synchronize_session=False)
    )
    if written.rowcount == 0:  # disconnected between the read and the write
        return None
    set_committed_value(row, "value", value)
    with _lock:
        _sealed_nodemaven = value
    if door != current:
        log.info(
            "proxy_provider.nodemaven.door_moved",
            was=f"{current[0]}:{current[1]}",
            now=f"{door[0]}:{door[1]}",
        )
    return door


def security_pass() -> str | None:
    """The security pass every kookeey dial uses: the one connected here, else the environment's."""
    return connected_pass() or get_settings().kookeey_master_password or None


def security_name() -> str | None:
    """The security name every kookeey dial uses: the one connected here, else the environment's."""
    return connected_name() or get_settings().kookeey_security_name or None


def developer_token() -> str | None:
    """The developer token connected here, else from settings if available."""
    return connected_token() or getattr(get_settings(), "kookeey_developer_token", None) or None


def connected_here() -> bool:
    with _lock:
        return _sealed is not None


def sealed_here(provider: str) -> bool:
    """Whether an account for ``provider`` is connected *in the app* — sealed here, whether or not
    it can be opened right now. What tells *nothing is connected* from *connected, and locked or
    unusable* when a placeholder cannot be filled in (``proxies.account_missing``)."""
    with _lock:
        return bool(_sealed_nodemaven) if provider == PROVIDER_NODEMAVEN else _sealed is not None


def source() -> str | None:
    """Where the identity every kookeey dial uses comes from: ``"app"`` when it is connected
    here, ``"env"`` when only the process environment carries both halves, ``None`` when nothing does.

    Kookeey's alone: its card, and the getting-started step's line, ask it. Whether *a* proxy
    account is connected at all is :func:`connected_providers`. It reads memory and settings
    only — no database, nothing decrypted — so what polls can ask it every time. Whether a
    sealed identity can be *opened* right now is the card's separate question (`locked`).
    """
    if connected_here():
        return "app"
    settings = get_settings()
    if settings.kookeey_master_password and settings.kookeey_security_name:
        return "env"
    return None


# --------------------------------------------------------------------------- what is shown


def _hint(value: str | None) -> str | None:
    """Prefix and suffix only, never the middle (docs/kookeey/SECURITY.md, rule 5)."""
    if not value:
        return None
    return f"{value[:2]}…{value[-2:]}" if len(value) > 4 else "…"


def _on_the_gateway_of(marker: str):
    """An exit in service whose host carries a provider's name: ``kookeey``, ``nodemaven``,
    ``oxylabs``. Asked of the database (**D264**) — each of these was every exit in service
    read into memory and then looked through here, and the card did that five times."""
    return and_(Proxy.retired_at.is_(None), func.lower(Proxy.host).like(f"%{marker}%"))


def _exit_counts(session: Session, marker: str) -> dict[str, int]:
    """How many exits a provider has in service, by health, counted by the database (**D264**).
    A health this card has no column for is counted with the untested, as it always was."""
    counts = {"total": 0, "ok": 0, "degraded": 0, "dead": 0, "unknown": 0}
    for health, number in session.execute(
        select(Proxy.health, func.count(Proxy.id))
        .where(_on_the_gateway_of(marker))
        .group_by(Proxy.health)
    ):
        counts[health if health in ("ok", "degraded", "dead") else "unknown"] += number
        counts["total"] += number
    return counts


def _exit_with_a_developer_id(
    session: Session, *, answering_first: bool = False
) -> tuple[int, str] | None:
    """The first Kookeey exit whose username opens with a developer id (``7714421-…``): its
    row and that id. The usernames are read as text and the reading stops at the first that
    carries one (**D264**) — no exit is built to look at its name."""
    order = (case((Proxy.health == "ok", 0), else_=1), Proxy.id) if answering_first else (Proxy.id,)
    with session.execute(
        select(Proxy.id, Proxy.username)
        .where(_on_the_gateway_of("kookeey"), Proxy.username.like("%-%"))
        .order_by(*order)
    ) as usernames:
        for proxy_id, username in usernames:
            head, sep, _tail = (username or "").partition("-")
            if sep and head.isdigit():
                return proxy_id, head
    return None


def _developer_id(session: Session) -> str | None:
    """Not a secret: the first segment of every kookeey proxy username."""
    with _lock:
        stored = (_sealed or {}).get("developer_id")
    if stored:
        return str(stored)
    found = _exit_with_a_developer_id(session)
    return found[1] if found else None


#: The mark every exit of a provider carries in its host (``proxies.provider_of`` reads the same).
_HOST_MARKER = {PROVIDER: "kookeey", PROVIDER_NODEMAVEN: "nodemaven"}


def unreachable_accounts(session: Session, provider: str = PROVIDER) -> list[Account]:
    """Accounts we hold whose last verdict was *unreachable* through an exit of ``provider`` — the
    ones a missing or wrong account for that provider strands.

    Every exit on a provider's gateway takes its credential from the account connected here: a
    Kookeey username always (``proxies.resolve_username``), a password whenever the file carries
    the provider's placeholder (``proxies.resolve_password``). So connecting that account, or
    changing it, is what can bring them back. Until 2026-11-18 this read Kookeey's exits alone,
    and connecting NodeMaven asked none of the accounts it had been missing for (``bugs.md``).
    """
    rows = session.execute(
        select(Account, Proxy)
        .join(Proxy, Account.proxy_id == Proxy.id)
        .where(
            Account.deleted_at.is_(None),
            Account.verify_result == "unreachable",
            func.lower(Proxy.host).like(f"%{_HOST_MARKER[provider]}%"),
        )
    ).all()
    return [account for account, _proxy in rows]


def unreachable_count(session: Session, provider: str = PROVIDER) -> int:
    """How many :func:`unreachable_accounts` there are, counted by the database (**D264**): the
    card shows the figure, and built every one of the accounts to take the length of the list."""
    return (
        session.scalar(
            select(func.count(Account.id))
            .join(Proxy, Account.proxy_id == Proxy.id)
            .where(
                Account.deleted_at.is_(None),
                Account.verify_result == "unreachable",
                func.lower(Proxy.host).like(f"%{_HOST_MARKER[provider]}%"),
            )
        )
        or 0
    )


def can_fill_in(provider: str) -> bool:
    """Whether an exit of ``provider`` can have its placeholder filled in here, right now — the
    account connected and openable (for Kookeey, or the environment's pass). What a re-check
    needs: without it every verification would only answer *not connected*, undialled."""
    if provider == PROVIDER_NODEMAVEN:
        return bool(connected_nodemaven_pass())
    return bool(security_pass())


def is_connected(provider: str) -> bool:
    """Whether an identity for ``provider`` is configured here — connected on Connects → Proxy,
    or (kookeey) read from the process environment. Asked of the setting, not the vault: a locked vault leaves an
    account connected, only unopened."""
    if provider == PROVIDER_NODEMAVEN:
        with _lock:
            return bool(_sealed_nodemaven)
    return provider == PROVIDER and source() is not None


def connected_providers() -> list[str]:
    """Every proxy account :func:`is_connected` says is configured here, in the card's order.

    One definition for the getting-started step and the bell (todo.md §9). Either provider is a
    proxy account an import can dial through — an account goes out through the provider its own
    file names — and the journey offers both. Until 2026-11-25 they counted kookeey's identity
    alone, and a person who connected NodeMaven at *Connect proxy* was asked for it again after
    every *Done* (the setup review's S1).
    """
    return [provider for provider in PROVIDERS if is_connected(provider)]


def default_provider(session: Session) -> str | None:
    """The proxy account the operator made the default — while it is connected. A default that
    is not connected is skipped, not refused: ordering, not permission (**D56**'s rule)."""
    row = session.get(SettingRow, KEY_DEFAULT)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    chosen = value.get("provider")
    return chosen if chosen in PROVIDERS and is_connected(chosen) else None


def set_default(session: Session, provider: str, *, actor: str) -> dict:
    """Make ``provider`` the default proxy account → the card state. Audited when it moves."""
    from ..domain.errors import ValidationError
    from . import audit

    if provider not in PROVIDERS:
        raise ValidationError(
            f"There is no proxy account called {provider!r} ({', '.join(PROVIDERS)})."
        )
    if not is_connected(provider):
        raise ConflictError(
            f"{PROVIDER_NAMES[provider]} is not connected — connect it on Connects → Proxy "
            "before making it the default.",
            code="proxy_provider.not_connected",
        )
    before = default_provider(session)
    value = {"provider": provider, "set_by": actor, "set_at": iso_millis(utcnow())}
    row = session.get(SettingRow, KEY_DEFAULT)
    if row is None:
        session.add(SettingRow(key=KEY_DEFAULT, value=value, updated_by=actor))
    else:
        row.value = value
        row.updated_by = actor
    session.flush()
    if before != provider:
        audit.record(
            session,
            action="proxy_provider.default_set",
            actor=actor,
            entity_type="proxy",
            entity_id=provider,
            before={"default": before},
            after={"default": provider},
        )
        log.info("proxy_provider.default_set", provider=provider, was=before)
    return state(session)


def _forget_default(session: Session, provider: str) -> None:
    """*Disconnect* forgets that the account was the default; connecting it again does not
    bring that back. *Edit* is a connect, and does not come through here."""
    row = session.get(SettingRow, KEY_DEFAULT)
    if row is not None and isinstance(row.value, dict) and row.value.get("provider") == provider:
        session.delete(row)
        session.flush()


def state(session: Session) -> dict:
    """The provider card: where the identity comes from, a masked hint, and how its exits are."""
    settings = get_settings()
    env_has = bool(settings.kookeey_master_password and settings.kookeey_security_name)
    here = connected_here()
    name = security_name()
    with _lock:
        sealed = dict(_sealed or {})
        sealed_nm = dict(_sealed_nodemaven or {})

    # Counted, never loaded (D264): what is shown of the exits and of the accounts they
    # strand is how many, and each figure is one question.
    counts = _exit_counts(session, "kookeey")
    dev_token = developer_token()
    default = default_provider(session)
    developer = _developer_id(session)
    stranded = unreachable_count(session, PROVIDER)

    nm_key = connected_nodemaven_key()
    nm_user = connected_nodemaven_user()
    nm_counts = _exit_counts(session, "nodemaven")
    oxy_counts = _exit_counts(session, "oxylabs")

    providers_list = [
        {
            "id": "kookeey",
            "name": "Kookeey",
            "provider": "kookeey",
            "connected": bool(security_pass() and name),
            "is_default": default == PROVIDER,
            "source": source(),
            "locked": here and not secret_box.unlocked,
            "security_name_hint": _hint(name),
            "developer_id": developer,
            "developer_token_hint": _hint(dev_token),
            "gateway": f"{DEFAULT_GATEWAY[0]}:{DEFAULT_GATEWAY[1]}",
            "connected_at": sealed.get("connected_at"),
            "connected_by": sealed.get("connected_by"),
            "exits": counts,
            "unreachable_accounts": stranded,
        },
        {
            "id": "nodemaven",
            "name": "NodeMaven",
            "provider": "nodemaven",
            "connected": bool(nm_key),
            "is_default": default == PROVIDER_NODEMAVEN,
            "source": "app" if nm_key else None,
            "locked": bool(sealed_nm) and not secret_box.unlocked,
            "api_key_hint": _hint(nm_key),
            "proxy_username_hint": _hint(nm_user),
            "gateway": f"{sealed_nm.get('gateway_host', DEFAULT_NODEMAVEN_GATEWAY[0])}:{sealed_nm.get('gateway_port', DEFAULT_NODEMAVEN_GATEWAY[1])}",
            "connected_at": sealed_nm.get("connected_at"),
            "connected_by": sealed_nm.get("connected_by"),
            "traffic_bytes": sealed_nm.get("traffic_bytes"),
            "traffic_gb": sealed_nm.get("traffic_gb"),
            "traffic_allowed": sealed_nm.get("traffic_allowed"),
            "traffic_reason": sealed_nm.get("traffic_reason"),
            "gateway_scheme": sealed_nm.get("gateway_scheme", "socks5"),
            # What each door answered when last dialled (`NODEMAVEN_DOORS`); absent on an
            # account connected before both were dialled.
            "gateways": sealed_nm.get("gateways"),
            "ip_type": sealed_nm.get("ip_type", "residential"),
            "filter": sealed_nm.get("filter", "medium"),
            "exits": nm_counts,
            # NodeMaven's own, counted as Kookeey's are: it read 0 whatever its exits had left
            # unreachable, and the connect dialog hid *Verify them now* for it (bugs.md).
            "unreachable_accounts": unreachable_count(session, PROVIDER_NODEMAVEN),
        },
        {
            "id": "oxylabs",
            "name": "Oxylabs",
            "provider": "oxylabs",
            "connected": oxy_counts["total"] > 0,
            "source": "pool" if oxy_counts["total"] > 0 else None,
            "locked": False,
            "gateway": "pr.oxylabs.io:7777",
            "exits": oxy_counts,
            "unreachable_accounts": 0,
        },
    ]

    return {
        "provider": PROVIDER,
        "source": source(),
        "connected": bool(security_pass() and name),
        "locked": here and not secret_box.unlocked,
        "security_name_hint": _hint(name),
        "developer_id": developer,
        "developer_token_hint": _hint(dev_token),
        "gateway": f"{DEFAULT_GATEWAY[0]}:{DEFAULT_GATEWAY[1]}",
        "connected_at": sealed.get("connected_at"),
        "connected_by": sealed.get("connected_by"),
        "env_too": env_has,
        "exits": counts,
        "unreachable_accounts": stranded,
        "providers": providers_list,
        # The proxy account the operator made the default, while it is connected (D56's rule).
        "default": default,
    }


def try_nodemaven(
    session: Session,
    *,
    api_key: str,
    proxy_username: str | None = None,
    proxy_password: str | None = None,
    gateway_host: str = "gate.nodemaven.com",
    ip_type: str = "residential",
    filter: str = "medium",
) -> ProxyProbe:
    """Probe NodeMaven account API with the x-api-key token, then dial both gateway doors."""
    import json
    import urllib.error
    import urllib.request

    clean_key = api_key.strip()
    if not clean_key:
        return ProxyProbe(ok=False, code="no_key", detail="NodeMaven API key is required.")

    # Base URL with /api as verified in docs
    url = "https://api.nodemaven.com/api/v2/base/account/"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"x-api-key {clean_key}",
            "User-Agent": "TG-Sell-Automation/1.0",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            traffic_allowed = bool(data.get("traffic_allowed"))
            reason = data.get("reason") or data.get("reason_code") or "Authenticated"
            balance = data.get("balance") or {}
            traffic_bytes = balance.get("traffic_remaining")

            traffic_str = ""
            if traffic_bytes is not None:
                traffic_gb = round(traffic_bytes / 1e9, 3)
                if traffic_bytes < 0:
                    traffic_mb = round(traffic_bytes / 1e6, 1)
                    traffic_str = f"{traffic_mb} MB (overdrawn)"
                else:
                    traffic_str = f"{traffic_gb} GB remaining"

            # Auto-retrieve default user & password if not passed
            user_label = proxy_username.strip() if proxy_username else None
            user_pwd = proxy_password.strip() if proxy_password else None
            if not user_label or not user_pwd:
                try:
                    me_req = urllib.request.Request(
                        "https://api.nodemaven.com/api/v2/base/users/me",
                        headers={
                            "Authorization": f"x-api-key {clean_key}",
                            "User-Agent": "TG-Sell-Automation/1.0",
                            "Accept": "application/json",
                        },
                    )
                    with urllib.request.urlopen(me_req, timeout=8) as me_resp:
                        me_data = json.loads(me_resp.read().decode())
                        user_label = user_label or me_data.get("proxy_username")
                        user_pwd = user_pwd or me_data.get("proxy_password")
                except Exception:
                    pass

            user_desc = f" (User: {user_label})" if user_label else ""
            gw_desc = ""
            gw_ms = 0  # how long the door that will be used took to answer
            # Set when the gateway was dialled and did not answer for a reason other than the
            # password. It used to fall through to "reachable", so the dialog headlined
            # "NodeMaven gateway answered" over a dial that had timed out (2026-11-09).
            gateway_missed: str | None = None

            # If traffic is allowed and the login is known, dial both doors at once. The dialog
            # asked which one until 2026-11-09; one answering is enough, and each is named.
            if traffic_allowed and user_label and user_pwd:
                try:
                    dials = dial_nodemaven_doors(
                        user_label, user_pwd, host=gateway_host, timeout_s=6.0
                    )
                    refused = next((d for d in dials if d["code"] == "auth_failed"), None)
                    if door_answered(dials) is not None:
                        gw_desc = f"; {doors_said(dials)}"
                        gw_ms = next((d["ms"] for d in dials if d["ok"]), 0)
                    elif refused is not None:
                        return ProxyProbe(
                            ok=False,
                            code="auth_failed",
                            detail=(
                                "API key valid, but the NodeMaven gateway rejected the proxy "
                                f"password: {refused['detail']}"
                            ),
                        )
                    else:
                        gateway_missed = doors_said(dials)
                except Exception as dial_exc:
                    log.warning("proxy_provider.nodemaven.probe_dial_failed", error=str(dial_exc))
                    gateway_missed = f"the dial could not run ({type(dial_exc).__name__})"

            if traffic_allowed and gateway_missed:
                detail = f"API key OK{user_desc}; the gateway did not answer: {gateway_missed}."
                if traffic_str:
                    detail += f" Allowance: {traffic_str}"
                return ProxyProbe(ok=True, code="api_only", detail=detail)

            if traffic_allowed:
                detail = f"Authenticated OK{user_desc}{gw_desc}; {reason}."
                if traffic_str:
                    detail += f" Allowance: {traffic_str}"
                return ProxyProbe(ok=True, code="reachable", detail=detail, ms=gw_ms)

            # Valid authentication, but quota reached
            detail = f"Authenticated OK{user_desc}; cannot dial: {reason}."
            if traffic_str:
                detail += f" Allowance: {traffic_str} (top-up required)"
            return ProxyProbe(
                ok=True,
                code="quota_exhausted",
                detail=detail,
            )
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return ProxyProbe(
                ok=False,
                code="auth_failed",
                detail="HTTP 401: NodeMaven API Key rejected. Check Profile → API Key in dashboard.",
            )
        if exc.code == 403:
            return ProxyProbe(
                ok=False,
                code="auth_failed",
                detail="HTTP 403: Permission denied. Ensure token has v2 API permissions.",
            )
        return ProxyProbe(ok=False, code="http_error", detail=f"HTTP {exc.code}: {exc.reason}")
    except Exception as exc:
        # It used to answer ``ok=True, code="saved"`` for any exception once the key was
        # sixteen characters long — DNS down, machine offline, a non-JSON answer — and the
        # modal read "NodeMaven gateway verified" over a key nothing had verified. A probe
        # that could not run is a failed probe; the detail says what stopped it.
        return ProxyProbe(
            ok=False,
            code="connection_failed",
            detail=f"Could not reach the NodeMaven API to verify the key: {exc}",
        )


class ProviderKeyRejected(ConflictError):
    code = "proxy_provider.key_rejected"
    title = "NodeMaven rejected that API key"


def connect_nodemaven(
    session: Session,
    *,
    api_key: str,
    proxy_username: str | None = None,
    proxy_password: str | None = None,
    gateway_host: str = "gate.nodemaven.com",
    ip_type: str = "residential",
    filter: str = "medium",
    actor: str,
) -> dict:
    global _sealed_nodemaven
    import json
    import urllib.request

    from . import audit

    if not secret_box.unlocked:
        from ..domain.errors import LockedError

        raise LockedError("Unlock the vault to seal NodeMaven credentials.")

    clean_key = api_key.strip()
    clean_user = (proxy_username or "").strip() or None
    clean_pass = (proxy_password or "").strip() or None

    traffic_bytes = None
    traffic_gb = None
    traffic_allowed = None
    traffic_reason = None

    # Step 1: Probe account and retrieve status
    try:
        req = urllib.request.Request(
            "https://api.nodemaven.com/api/v2/base/account/",
            headers={
                "Authorization": f"x-api-key {clean_key}",
                "User-Agent": "TG-Sell-Automation/1.0",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            traffic_allowed = bool(data.get("traffic_allowed"))
            traffic_reason = data.get("reason") or data.get("reason_code")
            balance = data.get("balance") or {}
            traffic_bytes = balance.get("traffic_remaining")
            if traffic_bytes is not None:
                traffic_gb = round(traffic_bytes / 1e9, 3)
    except urllib.error.HTTPError as exc:
        # A key the API refuses outright is not one to seal: every dial after it would fail
        # as ``auth_failed`` and the card would still read "connected". A network failure is
        # different — the key may be fine — and is only logged, as before.
        if exc.code in (401, 403):
            raise ProviderKeyRejected(
                f"NodeMaven answered HTTP {exc.code} to that API key. Check Profile → API "
                "Key on nodemaven.com and try again."
            ) from exc
        log.warning("proxy_provider.nodemaven.account_probe_failed", error=str(exc))
    except Exception as exc:
        log.warning("proxy_provider.nodemaven.account_probe_failed", error=str(exc))

    # Step 2: Auto-retrieve gateway credentials from /users/me if not explicitly passed
    if not clean_user or not clean_pass:
        try:
            req_me = urllib.request.Request(
                "https://api.nodemaven.com/api/v2/base/users/me",
                headers={
                    "Authorization": f"x-api-key {clean_key}",
                    "User-Agent": "TG-Sell-Automation/1.0",
                    "Accept": "application/json",
                },
            )
            with urllib.request.urlopen(req_me, timeout=10) as me_resp:
                me_data = json.loads(me_resp.read().decode())
                clean_user = clean_user or me_data.get("proxy_username")
                clean_pass = clean_pass or me_data.get("proxy_password")
        except Exception as exc:
            log.warning("proxy_provider.nodemaven.users_me_failed", error=str(exc))

    # Step 3: both gateway doors, so the one used is the one that answers from here — SOCKS5
    # when it does, else HTTP (`NODEMAVEN_DOORS`). Nothing answering keeps SOCKS5; *Check
    # gateway* and a move look again, and move to a door that answers then.
    host = gateway_host.strip() or DEFAULT_NODEMAVEN_GATEWAY[0]
    dials: list[dict[str, Any]] = []
    if clean_user and clean_pass and traffic_allowed is not False:
        try:
            dials = dial_nodemaven_doors(clean_user, clean_pass, host=host, timeout_s=6.0)
        except Exception as exc:
            log.warning("proxy_provider.nodemaven.door_dial_failed", error=str(exc))
    door_scheme, door_port = door_answered(dials) or NODEMAVEN_DOORS[0]

    value = {
        "provider": PROVIDER_NODEMAVEN,
        "api_key": _seal(clean_key, "api_key", column=KEY_NODEMAVEN),
        "gateway_host": host,
        "gateway_port": door_port,
        "gateway_scheme": door_scheme,
        "ip_type": ip_type or "residential",
        "filter": filter or "medium",
        "traffic_bytes": traffic_bytes,
        "traffic_gb": traffic_gb,
        "traffic_allowed": traffic_allowed,
        "traffic_reason": traffic_reason,
        "connected_at": iso_millis(utcnow()),
        "connected_by": actor,
    }
    if dials:
        value["gateways"] = _doors_record(dials)
    if clean_user:
        value["proxy_username"] = _seal(clean_user, "proxy_username", column=KEY_NODEMAVEN)
    if clean_pass:
        value["proxy_password"] = _seal(clean_pass, "proxy_password", column=KEY_NODEMAVEN)

    row = session.get(SettingRow, KEY_NODEMAVEN)
    if row is None:
        session.add(SettingRow(key=KEY_NODEMAVEN, value=value, updated_by=actor))
    else:
        row.value = value
        row.updated_by = actor
    session.flush()

    with _lock:
        _sealed_nodemaven = value

    audit.record(
        session,
        action="proxy_provider.connected",
        actor=actor,
        entity_type="proxy",
        entity_id=PROVIDER_NODEMAVEN,
        after={"provider": PROVIDER_NODEMAVEN, "gateway_host": value["gateway_host"]},
    )
    log.info("proxy_provider.nodemaven.connected", provider=PROVIDER_NODEMAVEN)
    # The accounts it was missing for are asked again now — but only once a gateway door has
    # carried a dial with this login. A connect is kept even when no door answers (the key is
    # good, the doors may be shut here) or one refuses the password; asking every stranded
    # account then would be a failed login at NodeMaven for each, the thing this exists to stop.
    # *Verify them now* is still there for later.
    reverified = None
    if door_answered(dials) is not None and can_fill_in(PROVIDER_NODEMAVEN):
        reverified = reverify(session, actor=actor, provider=PROVIDER_NODEMAVEN)
    return {**state(session), "reverified": reverified}


def disconnect_nodemaven(session: Session, *, actor: str) -> dict:
    global _sealed_nodemaven
    from ..domain.errors import NotFoundError
    from . import audit

    row = session.get(SettingRow, KEY_NODEMAVEN)
    if row is None:
        raise NotFoundError("NodeMaven is not connected.")
    session.delete(row)
    session.flush()
    with _lock:
        _sealed_nodemaven = None
    _forget_default(session, PROVIDER_NODEMAVEN)
    audit.record(
        session,
        action="proxy_provider.disconnected",
        actor=actor,
        entity_type="proxy",
        entity_id=PROVIDER_NODEMAVEN,
        after={"provider": PROVIDER_NODEMAVEN},
    )
    log.info("proxy_provider.nodemaven.disconnected", provider=PROVIDER_NODEMAVEN)
    return state(session)


# --------------------------------------------------------------------------- the test


def _validated(
    security_name: str,
    security_pass: str,
    developer_id: str | None,
    developer_token: str | None = None,
) -> tuple[str, str, str | None, str | None]:
    from ..domain.errors import ValidationError

    name, password = security_name.strip(), security_pass.strip()
    developer = (developer_id or "").strip() or None
    token = (developer_token or "").strip() or None
    if not NAME_RULE.match(name):
        raise ValidationError(
            "The security name is 6 to 16 letters and digits — kookeey.net → Residential → "
            "Proxy Generator → Security, *Proxy username*."
        )
    if not PASS_RULE.match(password):
        raise ValidationError(
            "The security pass is 8 to 24 letters and digits — the same Security page, "
            "*Proxy password*."
        )
    if developer is not None and not DEVELOPER_ID_RULE.match(developer):
        raise ValidationError(
            "The developer id is the number every kookeey proxy username starts with."
        )
    if token is not None and not TOKEN_RULE.match(token):
        raise ValidationError(
            "The developer token is invalid — kookeey.net → Account Setting → Developer Token."
        )
    return name, password, developer, token


def _test_value(session: Session, name: str, password: str, developer: str | None):
    """An exit to dial with the identity under test: the connected or supplied developer id,
    and an imported kookeey exit's gateway and country if one is here — else the default gateway.
    Always a fresh session token, so no account's sticky IP is borrowed for the test."""
    from ..domain.errors import ValidationError
    from ..domain.sidecar import Proxy as ProxyValue
    from . import proxies

    developer = developer or connected_developer_id()
    host, port, iso = DEFAULT_GATEWAY[0], DEFAULT_GATEWAY[1], "global"
    # The first imported exit that carries a developer id, an answering one before any other.
    found = _exit_with_a_developer_id(session, answering_first=True)
    row = session.get(Proxy, found[0]) if found else None
    if found and row is not None:
        developer = developer or found[1]
        host, port = row.host, row.port
        try:
            stored = proxies.decrypt_password(row) or ""
        except Exception:  # locked or unreadable: the default country will do
            stored = ""
        parts = stored.split("-")
        if len(parts) >= 3 and parts[1]:
            iso = parts[1]
    if developer is None:
        raise ValidationError(
            "Give the developer id — no kookeey exit is here yet to take it from. It is the "
            "number every kookeey proxy username starts with."
        )
    session_token = proxies._fresh_session(set())
    return ProxyValue(
        kind="socks5",
        host=host,
        port=port,
        username=f"{developer}-{name}",
        password=f"{password}-{iso}-{session_token}",
    )


def try_identity(
    session: Session,
    *,
    security_name: str,
    security_pass: str,
    developer_id: str | None = None,
    developer_token: str | None = None,
):
    """Dial Telegram through the gateway with an identity nobody has connected yet. Writes
    nothing; a failed dial is an answer, returned with the exit's own reason."""
    from . import proxies

    name, password, developer, _token = _validated(
        security_name, security_pass, developer_id, developer_token
    )
    return proxies.probe(_test_value(session, name, password, developer))


# --------------------------------------------------------------------------- connect


def _seal(value: str, half: str, *, column: str = KEY) -> str:
    """Seal one half under the vault key, bound to the settings row it is stored in.

    ``column`` is part of the AAD, so it must name the row the value lives in — the half is
    unreadable otherwise, which is exactly what sealing NodeMaven's secrets under
    :data:`KEY` did: :func:`_open_nodemaven` opens them under :data:`KEY_NODEMAVEN`.
    """
    blob = secret_box.encrypt(value, table="settings", column=column, row=half)
    assert blob is not None
    return base64.b64encode(blob).decode("ascii")


def connect(
    session: Session,
    *,
    security_name: str,
    security_pass: str,
    developer_id: str | None = None,
    developer_token: str | None = None,
    actor: str,
) -> dict:
    """Test the identity, and keep it: sealed, in memory, and used by the very next dial.

    **Refused unless the gateway accepts it.** An identity that fails here fails every exit at
    once; keeping it would turn one typo into a total outage.
    """
    global _sealed
    from ..domain.errors import LockedError, ValidationError
    from . import audit, proxies

    name, password, developer, token = _validated(
        security_name, security_pass, developer_id, developer_token
    )
    # Said before the dial, not after it: sealing needs the vault, and a wait that ends in
    # "unlock first" is a wait for nothing.
    if not secret_box.unlocked:
        raise LockedError("The vault is locked. Unlock it before connecting the proxy account.")

    result = try_identity(
        session,
        security_name=name,
        security_pass=password,
        developer_id=developer,
        developer_token=token,
    )
    # An exit that took the login and then did not carry Telegram says nothing against the
    # identity, and the next exit drawn with it may carry it.
    if not result.ok and result.code != proxies.NO_TELEGRAM:
        raise ValidationError(f"Not connected: {result.detail}.")

    replaced = session.get(SettingRow, KEY) is not None
    value = {
        "provider": PROVIDER,
        "security_name": _seal(name, "security_name"),
        "security_pass": _seal(password, "security_pass"),
        "developer_id": developer or _developer_id(session),
        "connected_at": iso_millis(utcnow()),
        "connected_by": actor,
    }
    if token:
        value["developer_token"] = _seal(token, "developer_token")
    row = session.get(SettingRow, KEY)
    if row is None:
        session.add(SettingRow(key=KEY, value=value, updated_by=actor))
    else:
        row.value = value
        row.updated_by = actor
    session.flush()
    with _lock:
        _sealed = value

    audit.record(
        session,
        action="proxy_provider.connected",
        actor=actor,
        entity_type="proxy",
        entity_id=PROVIDER,
        after={"provider": PROVIDER, "developer_id": value["developer_id"], "replaced": replaced},
    )
    log.info("proxy_provider.connected", provider=PROVIDER, replaced=replaced)
    # The gateway has just accepted it, so the accounts it was missing for are asked again now,
    # through the same door as the button (`reverify`) — not when somebody thinks to press it.
    reverified = (
        reverify(session, actor=actor, provider=PROVIDER) if can_fill_in(PROVIDER) else None
    )
    return {**state(session), "reverified": reverified}


def disconnect(session: Session, *, actor: str) -> dict:
    """Forget the identity connected here. The environment's, if any, is what dials use from now on."""
    global _sealed
    from ..domain.errors import NotFoundError
    from . import audit

    row = session.get(SettingRow, KEY)
    if row is None:
        raise NotFoundError("No proxy account is connected in the app.")
    session.delete(row)
    session.flush()
    with _lock:
        _sealed = None
    _forget_default(session, PROVIDER)
    audit.record(
        session,
        action="proxy_provider.disconnected",
        actor=actor,
        entity_type="proxy",
        entity_id=PROVIDER,
        after={
            "provider": PROVIDER,
            "falls_back_to_env": get_settings().kookeey_master_password is not None,
        },
    )
    log.info("proxy_provider.disconnected", provider=PROVIDER)
    return state(session)


def _being_verified(session: Session, account_ids: list[int]) -> set[int]:
    """Which of these already have a verification — or the re-proxy that ends in one — queued or
    running. Asking again beside it would be a second dial through the provider for one answer."""
    from ..domain.states import TaskState
    from ..infra.models import Task

    busy: set[int] = set()
    for part in in_parts(account_ids):  # a provider's stranded accounts, not one question (D264)
        busy.update(
            session.scalars(
                select(Task.account_id).where(
                    Task.kind.in_(("verify_account", "reproxy_and_verify")),
                    Task.account_id.in_(part),
                    Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
                )
            )
        )
    return busy


def reverify(session: Session, *, actor: str, provider: str = PROVIDER) -> dict:
    """Queue a verification for every account an exit of ``provider`` left unreachable — the step
    after connecting it, so the operator watches them come back instead of waiting for the sweep.

    A connect asks this by itself (:func:`connect`, :func:`connect_nodemaven`), and *Verify them
    now* on the connect dialog's last step asks it for the provider just connected. Each
    provider's own accounts and no others: a NodeMaven connect cannot help an account on a Kookeey
    exit. Until 2026-11-18 it read Kookeey's exits whatever was connected (``bugs.md``).

    The same door as *Verify* on Inventory: a row that cannot be dialled — sold, mid-offer, no
    API credentials — is skipped with its reason rather than queued to fail three times; and a
    row already being verified is skipped too. **Refused** while ``provider`` cannot fill an exit
    in here: every verification would only answer *not connected*, undialled."""
    from ..domain.errors import LockedError, ValidationError
    from ..worker import enqueue
    from . import inventory

    if provider not in PROVIDERS:
        raise ValidationError(
            f"There is no proxy account called {provider!r} ({', '.join(PROVIDERS)})."
        )
    name = PROVIDER_NAMES[provider]
    if not can_fill_in(provider):
        if sealed_here(provider) and not secret_box.unlocked:
            raise LockedError(f"The vault is locked. Unlock it before checking {name}'s accounts.")
        raise ConflictError(
            f"{name} is not connected here — connect it on Connects → Proxy first, and its "
            "accounts are checked again.",
            code="proxy_provider.not_connected",
        )

    stranded = unreachable_accounts(session, provider)
    busy = _being_verified(session, [account.id for account in stranded])
    queued, skipped = [], []
    for account in stranded:
        if account.id in busy:
            skipped.append({"phone": account.phone, "reason": "a verification is already queued"})
            continue
        try:
            inventory.refuse_dial(account)
        except Exception as exc:
            skipped.append({"phone": account.phone, "reason": getattr(exc, "message", str(exc))})
            continue
        enqueue(session, "verify_account", {"phone": account.phone}, account_id=account.id)
        queued.append(account.phone)
    log.info(
        "proxy_provider.reverify",
        provider=provider,
        queued=len(queued),
        skipped=len(skipped),
        actor=actor,
    )
    return {"provider": provider, "queued": len(queued), "skipped": skipped}
