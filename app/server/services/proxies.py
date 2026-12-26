"""Proxy health and the circuit breaker.

Every sidecar in this stock carries the same SOCKS5 provider on the same port, so a proxy
outage is a total outage — and its signature is silent: every offer becomes `unknown` while
accounts and OTPs are spent (**R5**).

The breaker exists to make that loud. Consecutive connection failures, or consecutive
`unknown` verdicts inside a run, pause it rather than converting stock into nothing.
"""

from __future__ import annotations

import contextlib
import os
import socket
import time
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from sqlalchemy import String, and_, case, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain import telegram_hello
from ..domain.credential import data_centre
from ..domain.errors import AppError, LockedError, ProxyAccountMissing
from ..domain.proxy_kind import clean_host, is_nodemaven_host, kind_for
from ..domain.sidecar import (
    KOOKEEY_PASSWORD_PLACEHOLDER,
    NODEMAVEN_PASSWORD_PLACEHOLDER,
    placeholder_provider,
)
from ..domain.sidecar import Proxy as ProxyValue
from ..domain.states import TaskState
from ..domain.telegram_hello import DataCentre, NoAnswer
from ..infra.db import in_parts, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Proxy, Task
from ..infra.secrets import secret_box
from ..infra.vault import Vault

log = get_logger("proxies")

BREAKER_FAILURES = 3
BREAKER_UNKNOWNS = 3
DIAL_TIMEOUT_S = 8

PROBE_TIMEOUT_S = 6

#: The probe's word for an exit that opens connections and does not carry Telegram: it closed the
#: line to the data centre, reset it, kept quiet, or answered with a page of its own.
NO_TELEGRAM = "no_telegram"

#: PySocks numeric proxy types, keyed by the sidecar's own spelling.
_SOCKS_KIND = {"socks4": 1, "socks5": 2, "http": 3}

#: The probe's word for an exit whose password is still a provider's placeholder, with no proxy
#: account here to fill it in: **nothing was dialled** (``bugs.md``, 2026-11-18). It used to be
#: dialled, answered ``auth_failed``, and the exit was called dead.
NOT_CONNECTED = "not_connected"

#: Host markers for known proxy providers.
_KOOKEEY_HOST_MARKER = "kookeey"
_NODEMAVEN_HOST_MARKER = "nodemaven"
_OXYLABS_HOST_MARKER = "oxylabs"


def clean_proxy_host(host: str | None) -> str:
    """Normalize whitespace and common host typos (e.g. nodemaben -> nodemaven)."""
    return clean_host(host)


def is_kookeey(host: str | None) -> bool:
    return _KOOKEEY_HOST_MARKER in clean_proxy_host(host).lower()


def is_nodemaven(host: str | None) -> bool:
    return is_nodemaven_host(host)


def is_oxylabs(host: str | None) -> bool:
    return _OXYLABS_HOST_MARKER in clean_proxy_host(host).lower()


def normalize_proxy_kind(kind: str | None, host: str | None, port: int | None) -> str:
    """The protocol to speak to this exit — ``domain.proxy_kind.kind_for``, the one rule.

    NodeMaven by its documented port ranges; every other exit as declared (a SOCKS5 exit on
    port 8080 is SOCKS5); a guess from the port only when nothing was declared.
    """
    return kind_for(kind, host, port)


@dataclass(frozen=True, slots=True)
class ProxyProbe:
    """The result of dialling Telegram *through* one exit.

    ``check_one`` opens a bare TCP socket to the exit and can therefore say nothing about
    the SOCKS handshake — a dead exit that still accepts TCP passes it, and so does a wrong
    password. This goes all the way through: handshake, authentication, and an answer from
    Telegram out the far side.
    """

    ok: bool
    code: str
    """reachable · no_telegram (the exit opens connections, and Telegram did not answer through
    it) · auth_failed · refused · unreachable · dns_failed · no_proxy · unsupported ·
    tcp_only (the vault was locked, so only reachability could be tested) · not_connected (the
    password is a provider's placeholder and no account for it is connected here — not dialled)"""
    detail: str
    ms: int = 0
    detected_kind: str | None = None

    @property
    def summary(self) -> str:
        return self.detail or self.code


def _root(exc: BaseException) -> str:
    """The innermost message PySocks wrapped, which is the one that says what went wrong."""
    for arg in getattr(exc, "args", ()):
        if isinstance(arg, BaseException):
            return _root(arg)
    return str(exc)


def _root_exc(exc: BaseException | None) -> BaseException | None:
    """The innermost exception PySocks wrapped — the object, where :func:`_root` is its words.

    PySocks wraps in two ways: ``GeneralProxyError("Socket error", <the error>)`` from
    ``connect``, and a bare ``GeneralProxyError()`` raised *while handling* the error from
    inside the handshake, where the cause is only the exception's ``__context__``.
    """
    for arg in getattr(exc, "args", ()):
        if isinstance(arg, BaseException):
            return _root_exc(arg)
    inner = getattr(exc, "__cause__", None) or getattr(exc, "__context__", None)
    return _root_exc(inner) if inner is not None else exc


def _is_auth_failure(exc: BaseException) -> bool:
    """Did the exit reject our credentials, however deeply PySocks buried that?"""
    import socks

    if isinstance(exc, socks.SOCKS5AuthError | socks.SOCKS4Error):
        return True
    for arg in getattr(exc, "args", ()):
        if isinstance(arg, BaseException) and _is_auth_failure(arg):
            return True
    text = _root(exc).lower()
    return "authentication" in text or "username/password" in text


def probe(
    proxy: ProxyValue | None,
    *,
    timeout_s: float = PROBE_TIMEOUT_S,
    centre: DataCentre = telegram_hello.FIRST,
) -> ProxyProbe:
    """Ask a Telegram data centre one question through ``proxy``, and report what happened.

    The question is a sign-in's first (``domain.telegram_hello``), the one *Fresh exit* asks: no
    account and no key. It was a connection to ``api.telegram.org``, the Bot API's web front, which
    exits reach while they close every connection to a data centre: 972 of 973 checks said *ok* on
    a day when 48 dials through the same gateway failed (``bugs.md``, 2026-12-23). ``centre`` is
    the account's own where the caller knows the account.

    Pure network, no database: it takes the parsed sidecar value so it can run at *preview*
    time, before a Proxy row exists. Every failure mode is mapped to a distinct code,
    because "the exit is gone" and "the password is wrong" need different fixes.

    The declared protocol is dialled first, with the whole budget. If it fails without the
    exit refusing us outright — not unreachable, not an auth failure, not NodeMaven (whose
    port is its protocol) — the other protocol is tried once, and a success reports it as
    ``detected_kind``. ``_apply`` writes that onto the row, and because a declared kind is
    what every dial speaks (``domain.proxy_kind``), the corrected one is used from then on.
    """
    if proxy is None:
        return ProxyProbe(False, "no_proxy", "the sidecar carries no proxy")
    if (provider := placeholder_provider(proxy.password)) is not None:
        # The second lock (`bugs.md`, 2026-11-18). Every caller resolves first and is refused
        # there (`resolve_password`); this is for one that hands over a value it did not resolve.
        # A placeholder is never a password, and sending it is a failed login on the provider's
        # books from this machine's address.
        return ProxyProbe(False, NOT_CONNECTED, account_missing(provider).message)

    host = clean_proxy_host(proxy.host)
    initial_kind_str = normalize_proxy_kind(proxy.kind, host, proxy.port)
    initial_kind = _SOCKS_KIND.get(initial_kind_str.lower())
    if initial_kind is None:
        return ProxyProbe(False, "unsupported", f"unknown proxy type {proxy.kind!r}")

    try:
        import socks
    except ImportError:  # pragma: no cover - PySocks is a pinned dependency
        return ProxyProbe(False, "unsupported", "PySocks is not installed")

    def _dial(kind_code: int, timeout: float) -> tuple[bool, int, BaseException | None]:
        t0 = time.monotonic()
        s = socks.socksocket()
        s.settimeout(timeout)
        s.set_proxy(
            kind_code,
            host,
            proxy.port,
            rdns=proxy.rdns,
            username=proxy.username,
            password=proxy.password,
        )
        try:
            s.connect((centre.address, centre.port))
            _ask(s, timeout)
            elapsed = int((time.monotonic() - t0) * 1000)
            return True, elapsed, None
        except Exception as exc:
            return False, 0, exc
        finally:
            with contextlib.suppress(OSError):
                s.close()

    # Step 1: the declared protocol, with the whole budget. It was cut to 4 s to leave room
    # for the fallback, and a residential SOCKS5 exit drawing a fresh peer can take longer than
    # that — NodeMaven's took 766 ms on one dial and timed out at 4 s on the one before. The
    # import then reported a working exit as one that "refused the connection".
    ok, ms, exc = _dial(initial_kind, timeout_s)
    if ok:
        return ProxyProbe(
            True,
            "reachable",
            f"Telegram's data centre {centre.id} answered through the exit in {ms} ms",
            ms,
            detected_kind=initial_kind_str,
        )

    if isinstance(exc, NoAnswer):
        # The exit took the login and opened the connection, so its protocol is the right one and
        # asking in the other cannot help.
        return ProxyProbe(
            False,
            NO_TELEGRAM,
            f"the exit opens a connection, and Telegram's data centre {centre.id} did not answer "
            f"through it: {exc}",
        )

    # If DNS resolution failed, the host cannot be reached regardless of protocol.
    if isinstance(exc, socket.gaierror):
        return ProxyProbe(False, "dns_failed", f"could not resolve the exit: {exc}")

    # If explicit authentication rejection occurred on valid handshake, don't fallback.
    if exc is not None and _is_auth_failure(exc):
        return ProxyProbe(False, "auth_failed", f"the exit rejected the credentials: {_root(exc)}")

    # Step 2: Protocol Fallback.
    # If SOCKS5 (2) timed out or had handshake mismatch on an HTTP port, try HTTP (3).
    # If HTTP (3) failed on a SOCKS port, try SOCKS5 (2).
    # Not when the exit itself could not be reached: that is a TCP connect to the proxy,
    # before either protocol says a word, and asking again in the other one only doubles
    # the wait on every dead exit.
    # Nor on NodeMaven, whose port *is* its protocol (`domain.proxy_kind`): the other one on
    # the same port cannot answer.
    alt_kind = 3 if initial_kind == 2 else (2 if initial_kind == 3 else None)
    if isinstance(exc, socks.ProxyConnectionError) or is_nodemaven(host):
        alt_kind = None
    alt_kind_str = "http" if alt_kind == 3 else ("socks5" if alt_kind == 2 else None)

    if alt_kind is not None and alt_kind_str is not None:
        alt_ok, alt_ms, _ = _dial(alt_kind, max(2.5, timeout_s / 2))
        if alt_ok:
            log.info(
                "proxies.protocol_fallback_succeeded",
                host=host,
                port=proxy.port,
                configured_kind=initial_kind_str,
                detected_kind=alt_kind_str,
                ms=alt_ms,
            )
            return ProxyProbe(
                True,
                "reachable",
                f"Telegram's data centre {centre.id} answered through the exit in {alt_ms} ms "
                f"({alt_kind_str})",
                alt_ms,
                detected_kind=alt_kind_str,
            )

    # Both or primary failed: categorize the original error.
    if isinstance(exc, socks.ProxyConnectionError):
        return ProxyProbe(False, "unreachable", f"could not reach the exit: {_root(exc)}")
    # A wait that ran out is not a refusal. PySocks wraps it as `GeneralProxyError("Socket
    # error", timeout)`, a `ProxyError`, and it was read as one: "the exit refused the
    # connection: Socket error: timed out" — on the import page, for an exit that was merely
    # slow, which an operator reads as the account being turned away.
    if isinstance(_root_exc(exc), TimeoutError):
        return ProxyProbe(False, "unreachable", f"the exit did not answer within {timeout_s:g} s")
    if isinstance(exc, socks.ProxyError):
        return ProxyProbe(False, "refused", f"the exit refused the connection: {_root(exc)}")
    if isinstance(exc, (TimeoutError, OSError)):
        return ProxyProbe(False, "unreachable", f"{type(exc).__name__}: {exc}")

    return ProxyProbe(False, "unreachable", f"connection failed: {exc}")


def _ask(s: socket.socket, timeout: float) -> None:
    """Telegram's answer on an open connection, or :class:`NoAnswer` with what came instead."""
    nonce = os.urandom(16)
    ends = time.monotonic() + timeout

    def receive(count: int) -> bytes:
        s.settimeout(max(0.01, ends - time.monotonic()))
        return s.recv(count)

    try:
        s.sendall(telegram_hello.question(nonce, now=time.time()))
        telegram_hello.hear(receive, nonce)
    except TimeoutError as exc:
        raise NoAnswer(f"no answer within {timeout:g} s") from exc
    except OSError as exc:
        raise NoAnswer(f"the connection broke ({exc})") from exc


def data_centres(accounts: Iterable[tuple[ProxyValue | None, Path | None]]) -> dict:
    """``{exit's identity: data centre}``, from the session files of the accounts on those exits:
    what :func:`probe_many` takes as ``centres``. The first account that names one speaks for an
    exit that several share."""
    out: dict[tuple, DataCentre] = {}
    for proxy, session_path in accounts:
        if proxy is None or session_path is None or proxy.identity in out:
            continue
        if (centre := data_centre(session_path)) is not None:
            out[proxy.identity] = centre
    return out


def probe_many(
    proxies: Sequence[ProxyValue | None],
    *,
    timeout_s: float = PROBE_TIMEOUT_S,
    centres: Mapping[tuple, DataCentre] | None = None,
) -> dict[tuple, ProxyProbe]:
    """Probe each *distinct* configuration once, concurrently, keyed by the full identity.

    Identity includes the credential fingerprint, so two accounts that share an endpoint
    and a username but carry different passwords are probed separately — the database
    represents them as separate rows, and this must match.
    """
    unique: dict[tuple, ProxyValue] = {}
    for proxy in proxies:
        if proxy is not None:
            unique.setdefault(proxy.identity, proxy)
    if not unique:
        return {}

    results: dict[tuple, ProxyProbe] = {}
    with ThreadPoolExecutor(max_workers=min(8, len(unique))) as pool:
        futures = {
            pool.submit(probe, proxy, timeout_s=timeout_s, **_at(centres, key)): key
            for key, proxy in unique.items()
        }
        for future in as_completed(futures):
            results[futures[future]] = future.result()
    return results


def _at(centres: Mapping[tuple, DataCentre] | None, key: tuple) -> dict:
    """The data centre to ask through this exit, where one is known."""
    return {"centre": centres[key]} if centres and key in centres else {}


def probe_key(proxy: ProxyValue | None) -> tuple | None:
    """The key ``probe_many`` filed a result under."""
    return None if proxy is None else proxy.identity


@dataclass
class ProxyHealth:
    proxy_id: int
    host: str
    port: int
    ok: bool
    detail: str
    accounts: int


def _tcp_only(proxy: Proxy) -> ProxyProbe:
    """Reachability without credentials, for when the vault is locked.

    It proves the exit is still listening and nothing more — which is exactly what the old
    check did, and exactly why it was not enough. Reported under its own code so a caller is
    never told an exit is healthy on evidence that cannot show it.
    """
    try:
        with socket.create_connection((proxy.host, proxy.port), timeout=DIAL_TIMEOUT_S):
            return ProxyProbe(
                False,
                "tcp_only",
                "the exit is listening, but the vault is locked so its credentials were "
                "not tested — unlock and check again for a real answer",
            )
    except OSError as exc:
        return ProxyProbe(False, "unreachable", f"{type(exc).__name__}: {exc}")


def check_one(session: Session, proxy: Proxy) -> ProxyHealth:
    """A full SOCKS5 handshake and an answer from Telegram *through* the exit.

    This used to be a bare TCP connect, which could only answer "did something accept a
    socket on that port". It could not tell a working exit from one whose subscription had
    lapsed — the exit still listens, so it passed — and that is exactly the failure this
    stock hits (**R5**). The probe now authenticates and dials Telegram, and the reason is
    kept: "the credentials were rejected" and "the host is gone" need different fixes.

    Testing credentials means decrypting them, which needs an unlocked vault — and this runs
    as a *scheduled* job, so most of the time it is not. Rather than fail, it falls back to
    bare reachability, says so, and records ``health="unknown"``: claiming an exit is healthy
    on a test that cannot see authentication is how the silent outage happened in the first
    place, and so is letting an older claim stand unchallenged.
    """
    ((_, result),) = _probe_rows([proxy], _phones_on(session, [proxy]))
    return _apply(session, proxy, result)


def _phones_on(session: Session, rows: list[Proxy]) -> dict[int, list[str]]:
    """The accounts on each of these exits: one of them says which data centre to ask."""
    out: dict[int, list[str]] = {}
    # In parts: every exit in service is more names than one question takes (D264).
    for part in in_parts(sorted(row.id for row in rows)):
        for proxy_id, phone in session.execute(
            select(Account.proxy_id, Account.phone)
            .where(Account.proxy_id.in_(part), Account.deleted_at.is_(None))
            .order_by(Account.id)
        ):
            out.setdefault(proxy_id, []).append(phone)
    return out


def _dialable(proxy: Proxy) -> ProxyValue | ProxyProbe:
    """The stored exit as a dial would send it — or, when its placeholder cannot be filled in,
    the answer that says so, **with nothing dialled** (``bugs.md``, 2026-11-18). It used to be
    dialled as it stood, rejected, written ``auth_failed`` and called dead."""
    try:
        return _as_value(proxy)
    except ProxyAccountMissing as exc:
        return ProxyProbe(False, NOT_CONNECTED, exc.message)
    except LockedError:
        return _tcp_only(proxy)


def _probe_rows(
    rows: list[Proxy], phones: Mapping[int, list[str]]
) -> list[tuple[Proxy, ProxyProbe]]:
    """Dial every exit first, concurrently, and only then hand the results back to be written.

    The sweep used to dial one exit and write its verdict, dial the next and write, on one
    session — so from the first write to the last dial the database's single write lock was
    held for the whole sweep: four unreachable exits at eight seconds each is half a minute,
    and every write the operator made in that window (starting a run, holding an account,
    recording a sale) waited out SQLite's busy timeout and failed with *database is locked*.
    A real inventory has more exits and deader ones. Now the dials happen with nothing held,
    and the writes take milliseconds at the end.
    """
    authenticated = [row for row in rows if secret_box.unlocked or row.password_enc is None]
    checked_ids = {row.id for row in authenticated}
    unauthenticated = [row for row in rows if row.id not in checked_ids]
    results: dict[int, ProxyProbe] = {}
    values: dict[int, ProxyValue] = {}
    for row in authenticated:
        value = _dialable(row)
        if isinstance(value, ProxyProbe):
            results[row.id] = value  # answered without a dial
        else:
            values[row.id] = value
    if values:
        vault = Vault()
        centres = data_centres(
            (value, vault.session_path(phone))
            for row_id, value in values.items()
            for phone in phones.get(row_id, ())
        )
        probed = probe_many(list(values.values()), timeout_s=DIAL_TIMEOUT_S, centres=centres)
        for row_id, value in values.items():
            results[row_id] = probed.get(
                probe_key(value), ProxyProbe(False, "unreachable", "the probe returned no result")
            )
    for row in unauthenticated:
        results[row.id] = _tcp_only(row)
    return [(row, results[row.id]) for row in rows]


def _apply(session: Session, proxy: Proxy, result: ProxyProbe) -> ProxyHealth:
    """Write one probe's verdict onto its row. The only part of a check that touches the
    database, kept apart from the dial so the two never share a transaction."""
    ok, detail = result.ok, result.detail

    proxy.last_check_at = utcnow()
    proxy.last_code = result.code
    proxy.last_detail = detail[:300]
    if result.code == NOT_CONNECTED:
        # Not dialled: its password is a provider's placeholder and nothing here can fill it
        # in. Nothing is known against the exit, so it is not called dead — that is what tripped
        # the breaker and lit the bell when the placeholder was dialled — and nothing is known
        # for it either. The words say what is missing; connecting it is the fix.
        proxy.health = "unknown"
        log.info("proxy.not_dialled", host=proxy.host, port=proxy.port, reason=result.code)
        return ProxyHealth(
            proxy.id,
            proxy.host,
            proxy.port,
            ok,
            detail,
            session.scalar(select(func.count(Account.id)).where(Account.proxy_id == proxy.id)) or 0,
        )
    if result.code == "tcp_only":
        # Nothing was proved either way, so say exactly that.
        #
        # This used to leave the previous verdict standing, which sounds conservative and is
        # the opposite: the previous verdict is almost always `ok`, and the scheduled check
        # runs at *startup*, when the vault is always still locked. One stale `ok` then
        # outlived a total outage — readiness read it as "Exit: reachable" and called three
        # unreachable accounts sellable, while `breaker_open` (which counts only `dead`)
        # stayed shut. An honest `unknown` is worth more than a confident stale answer.
        proxy.health = "unknown"
        log.info("proxy.checked_unauthenticated", host=proxy.host, port=proxy.port)
        return ProxyHealth(
            proxy.id,
            proxy.host,
            proxy.port,
            ok,
            detail,
            session.scalar(select(func.count(Account.id)).where(Account.proxy_id == proxy.id)) or 0,
        )
    if ok:
        proxy.success_count += 1
        proxy.fail_count = 0
        proxy.health = "ok"
        if result.detected_kind and result.detected_kind != proxy.kind:
            log.info(
                "proxy.kind_corrected",
                host=proxy.host,
                port=proxy.port,
                old_kind=proxy.kind,
                new_kind=result.detected_kind,
            )
            proxy.kind = result.detected_kind
    else:
        proxy.fail_count += 1
        # A rejected credential is not a flaky connection: one clear answer from the exit is
        # enough to call it dead, and waiting for three makes an outage look intermittent.
        if result.code == "auth_failed" or proxy.fail_count >= BREAKER_FAILURES:
            proxy.health = "dead"
        else:
            proxy.health = "degraded"

    accounts = (
        session.scalar(select(func.count(Account.id)).where(Account.proxy_id == proxy.id)) or 0
    )
    log.info("proxy.checked", host=proxy.host, port=proxy.port, ok=ok)
    return ProxyHealth(proxy.id, proxy.host, proxy.port, ok, detail, accounts)


def _as_value(proxy: Proxy) -> ProxyValue:
    """The stored exit as the value object :func:`probe` takes, credentials included.

    Both halves are resolved exactly as ``build_credential`` resolves them for a real dial,
    and for the same reason: **a probe that dials something the application never dials is
    not a test of anything.**

    It used to hand over ``proxy.username`` and the stored password verbatim. 211 of the 226
    sidecars in this stock carry the literal ``KOOKEEY_AUTHPWD-<iso>-<session>`` template
    rather than a password, so the sweep dialled a placeholder, was rejected, and wrote
    ``auth_failed`` onto 208 exits the app itself would have reached — while the 15 sidecars
    holding a real password were, near enough, the 14 that read ``reachable``.

    The cost was not a wrong number on a screen. ``_apply`` trips the breaker on
    ``auth_failed``, and the standing notice it raises has been read as *"the security
    identity in .env is stale"* — sending the operator to rotate a credential that was
    correct all along. Both resolvers are idempotent, so an already-resolved value and a
    non-kookeey exit pass through untouched — and a placeholder nothing here can fill in is
    refused (`resolve_password`), which :func:`_dialable` turns into an answer with no dial.
    """
    host = clean_proxy_host(proxy.host)
    kind = normalize_proxy_kind(proxy.kind, host, proxy.port)
    return ProxyValue(
        kind=kind,
        host=host,
        port=proxy.port,
        rdns=bool(proxy.rdns),
        username=resolve_username(proxy.username, host=host),
        password=resolve_password(decrypt_password(proxy)),
    )


def record_dial_success(session: Session, proxy_id: int | None) -> None:
    """An account reached Telegram through this exit, so the exit works. Write that down.

    ``check_one`` is not the only thing that learns whether an exit is good — it is just the
    only thing that *recorded* it. A verification that comes back with any verdict at all,
    even ``dead``, has completed a SOCKS5 handshake and carried MTProto to Telegram and back;
    that is strictly stronger evidence than the probe's own test, and it was being discarded.

    Left unrecorded, an exit that had just carried a real sign-in still read ``unknown``, and
    the operator was told **"no exit has ever been tested with its credentials"** — critical,
    and false. A notice that cries wolf is one nobody reads.

    One direction only. A failed dial is *not* recorded as a failure here: an account can be
    unreachable because Telegram is refusing it, and demoting a working exit on that evidence
    is how a proxy outage gets invented. Failure stays ``check_one``'s judgement to make.
    """
    if proxy_id is None:
        return
    proxy = session.get(Proxy, proxy_id)
    if proxy is None:
        return
    proxy.health = "ok"
    proxy.last_code = "reachable"
    proxy.last_detail = "an account signed in to Telegram through this exit"
    proxy.last_check_at = utcnow()
    proxy.success_count += 1
    proxy.fail_count = 0


#: An exit is in service when nothing has retired it. See :func:`retire_unused`.
IN_SERVICE = Proxy.retired_at.is_(None)

#: An account we still hold dials through the exit. A deleted account does not count, or a
#: swapped-out Telegram account would keep ninety exits in service for it.
HELD = select(Account.id).where(Account.proxy_id == Proxy.id, Account.deleted_at.is_(None)).exists()

#: What the outage checks judge — the breaker and the bell: every exit in service except a
#: saved one nothing dials through yet. A spare carries no connection, so it can neither raise
#: an outage nor hide one: a healthy spare beside a dead exit in use is still every account
#: down, and a dead spare is a red row on *Connects → Proxy*, not an alarm. An exit that was
#: not saved counts while it is in service, as it always has — a fresh install's exits have
#: not been swept yet, and they carry the stock all the same.
IN_USE = and_(IN_SERVICE, or_(Proxy.saved_at.is_(None), HELD))


def retire_unused(session: Session) -> tuple[int, int]:
    """Take out of service every exit no account we still hold dials through, and put back
    any retired one that has picked an account up again. Returns ``(retired, revived)``.

    Custody and admission are separate (**D41**), so a number Telegram refuses leaves
    inventory and leaves its exit behind. Nothing collected them: 97 accounts came to sit
    beside 254 exit rows, and the hourly sweep dialled all 254 — 6 min 18 s, two thirds of it
    on exits carrying nothing, with the app answering requests in 7.9 s while it ran.

    **This writes, so it must never run inside the sweep's transaction.** From the first write
    to the last dial SQLite holds its single write lock, which is the whole of §96: four
    unreachable exits at eight seconds each was enough to fail every write the operator made
    meanwhile with *database is locked*. Its caller gives it a session of its own that commits
    before any dialling starts, and ``check_all`` below only reads the flag.

    Retired is not deleted. The row holds a sealed credential and is named by offers and by
    history, so it stays — dated, and out of the way.

    **A saved exit is never retired here** (*Connects → Proxy*): it was saved to wait for an
    account, so carrying none is what it is for, not a sign that it is left over.
    """
    now = utcnow()

    retired = 0
    for proxy in session.scalars(select(Proxy).where(IN_SERVICE, ~HELD, Proxy.saved_at.is_(None))):
        proxy.retired_at = now
        retired += 1

    revived = 0
    for proxy in session.scalars(select(Proxy).where(Proxy.retired_at.is_not(None), HELD)):
        proxy.retired_at = None
        revived += 1

    if retired or revived:
        log.info("proxies.service_changed", retired=retired, revived=revived)
    return retired, revived


def check_all(session: Session) -> list[ProxyHealth]:
    """Every exit **in service**, in one task: the ``check_proxies`` job with no list. Dials
    first, writes last (`_probe_rows`).

    As a schedule that job is switched off (**D175**, ``jobs.AUTO_DISABLED_JOBS``); it runs
    when an operator runs it. It is **not** in parts: with tens of thousands of exits, *Check
    exits* is the way to ask (``queue_check``, parts of ``EXITS_A_CHECK``), and this is hours
    in one task (``todo.md`` §50).

    Reads ``retired_at``; never sets it. Retirement is :func:`retire_unused`'s job and runs in
    its own transaction, because a write here would hold the database's write lock across
    every dial (§96).
    """
    rows = list(session.scalars(select(Proxy).where(IN_SERVICE)))
    probed = _probe_rows(rows, _phones_on(session, rows))
    return [_apply(session, proxy, result) for proxy, result in probed]


def check_ids(session: Session, proxy_ids: list[int]) -> list[ProxyHealth]:
    """Check exactly the named exits — the post-import variant.

    The import task carries the ids of the exits its accounts use, so an import never
    surprises unrelated proxies with a check they were not part of. ``check_all`` remains
    the explicitly named "every configured exit" operation (the hourly job).
    """
    if not proxy_ids:
        return []
    rows: list[Proxy] = []
    for part in in_parts(proxy_ids):  # an import's exits are not named in one question (D264)
        rows.extend(session.scalars(select(Proxy).where(Proxy.id.in_(part))))
    probed = _probe_rows(rows, _phones_on(session, rows))
    return [_apply(session, proxy, result) for proxy, result in probed]


def breaker_open(session: Session) -> tuple[bool, str]:
    """Should a run refuse to start?"""
    # In use only. Counting retired rows here means "every configured proxy is failing" can
    # never be true while a single leftover sits at `unknown` for ever — and counting a saved
    # spare would let one healthy exit nobody dials through hide a total outage (`IN_USE`).
    total = session.scalar(select(func.count(Proxy.id)).where(IN_USE)) or 0
    if not total:
        return False, ""

    dead = session.scalar(select(func.count(Proxy.id)).where(Proxy.health == "dead", IN_USE)) or 0
    if dead == total:
        return True, f"every configured proxy ({total}) is failing"

    # Not proof of failure, but not proof of health either. An exit is `unknown` when the only
    # check that could run did so against a locked vault, so it never saw authentication. A run
    # started on that evidence is exactly R5: offers come back `unknown` while accounts and OTPs
    # are spent. Warn rather than block — the operator may have just imported and not yet
    # unlocked — but never let silence read as consent.
    unproven = (
        session.scalar(select(func.count(Proxy.id)).where(Proxy.health == "unknown", IN_USE)) or 0
    )
    if unproven and unproven + dead == total:
        return False, (
            f"no exit has been tested with its credentials ({unproven} of {total} unproven) — "
            "unlock the app and check the exits before starting a run"
        )

    stale = (
        session.scalar(
            select(func.count(Proxy.id)).where(
                IN_USE,
                or_(
                    Proxy.last_check_at.is_(None),
                    Proxy.last_check_at < utcnow() - timedelta(days=1),
                ),
            )
        )
        or 0
    )
    if stale == total:
        return False, (
            "proxy health has not been checked in over a day — check the exits on Connects → "
            "Proxy before trusting a run to them"
        )
    return False, ""


#: How many exits one answer of the list carries (**D264**). A page reads a page: the list
#: was every exit in service, and after an import of 40,000 accounts that is 40,000 rows — a
#: minute of this one process to build, and a table no browser draws. Past this many the
#: failing come first (:data:`_ATTENTION`), and :func:`counts` says what there is of each sort.
EXITS_LISTED = 500

#: The most rows one answer may be asked for (``limit``).
EXITS_LISTED_MOST = 1000

#: How many exits *Check exits* dials inside its own request. Eight are dialled at a time with
#: eight seconds each at most, so this many is under two minutes at the worst; more than this
#: is queued (:func:`queue_check`), and the request answers at once.
EXITS_CHECKED_NOW = 100

#: How many exits one queued ``check_proxies`` task is given — an import's, and *Check exits*
#: past :data:`EXITS_CHECKED_NOW`. A part is over in under ten minutes at the worst and its
#: verdicts are written then, not when the last exit of forty thousand has been asked.
EXITS_A_CHECK = 500

#: The key of a check of every exit that *Check exits* queued, part by part. While one of
#: them waits or runs, the button queues nothing more.
_CHECK_ASKED_FOR = "check:exits:"

#: The order of a list that does not fit: what is failing, then what nobody has tested, then
#: what answers. The exits a person opens the list for are the ones that need them.
_ATTENTION = case(
    (Proxy.health == "dead", 0),
    (Proxy.health == "degraded", 1),
    (Proxy.health == "unknown", 2),
    else_=3,
)

#: An account dials through the exit — any account, as the *Accounts* figure of its row counts
#: them, so *In use* and *Idle* list exactly the rows whose figure says so.
_CARRIES = select(Account.id).where(Account.proxy_id == Proxy.id).exists()


def _asked_for(
    *,
    health: str | None = None,
    saved: bool | None = None,
    kind: str | None = None,
    provider: str | None = None,
    usage: str | None = None,
    q: str | None = None,
) -> list:
    """The page's filters, as conditions for the database (**D264**).

    They were applied in the browser to the whole list. With a list that is cut, a filter must
    be asked of every exit, or *Failing* would be the failing among the first five hundred.
    """
    wanted = [IN_SERVICE]
    if health == "ok":
        wanted.append(Proxy.health == "ok")
    elif health == "failing":
        wanted.append(Proxy.health.in_(("dead", "degraded")))
    elif health == "untested":
        wanted.append(Proxy.health == "unknown")
    if saved is not None:
        wanted.append(Proxy.saved_at.is_not(None) if saved else Proxy.saved_at.is_(None))
    if kind:
        wanted.append(func.lower(Proxy.kind) == kind.lower())
    if provider:
        wanted.append(func.lower(Proxy.host).contains(provider.lower(), autoescape=True))
    if usage == "in_use":
        wanted.append(_CARRIES)
    elif usage == "idle":
        wanted.append(~_CARRIES)
    if q and q.strip():
        # What the search box always looked through: the exit as it is written, and what the
        # last check said of it. As typed — a `%` is looked for, it is not a wildcard.
        said = q.strip().lower()
        written = func.lower(Proxy.kind) + "://" + func.lower(Proxy.host) + ":"
        wanted.append(
            or_(
                (written + cast(Proxy.port, String)).contains(said, autoescape=True),
                func.lower(func.coalesce(Proxy.last_code, "")).contains(said, autoescape=True),
                func.lower(func.coalesce(Proxy.last_detail, "")).contains(said, autoescape=True),
            )
        )
    return wanted


def counts(session: Session, **asked) -> dict:
    """How many exits are in service, by health, and how many the filters match (**D264**).

    One question, and no exit is built to answer it: the tab's badge on *Connects* asked for
    the whole list to count the dead ones in the browser.
    """

    def of(condition) -> object:
        return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)

    total, ok, degraded, dead, unknown, saved = session.execute(
        select(
            func.count(Proxy.id),
            of(Proxy.health == "ok"),
            of(Proxy.health == "degraded"),
            of(Proxy.health == "dead"),
            of(Proxy.health == "unknown"),
            of(Proxy.saved_at.is_not(None)),
        ).where(IN_SERVICE)
    ).one()
    filtered = any(value not in (None, "") for value in asked.values())
    matching = (
        session.scalar(select(func.count(Proxy.id)).where(*_asked_for(**asked))) or 0
        if filtered
        else total
    )
    return {
        "total": total,
        "ok": ok,
        "degraded": degraded,
        "dead": dead,
        "unknown": unknown,
        "saved": saved,
        "matching": matching,
    }


def summary(session: Session, *, limit: int | None = None, **asked) -> list[dict]:
    """Host and port only. The credentials exist; they are never displayed (**I7**).

    At most ``limit`` rows (:data:`EXITS_LISTED` when none is given) of the exits the filters
    match. A list that fits is in the order it always had, by host. One that does not is the
    failing first — and :func:`counts` is how the page knows there are more.
    """
    # Retired rows are kept, not shown: 157 leftovers at `unknown` for ever is not a list of
    # your exits, it is the thing that made this list unreadable.
    wanted = _asked_for(**asked)
    most = limit or EXITS_LISTED
    matching = session.scalar(select(func.count(Proxy.id)).where(*wanted)) or 0
    by_name = (Proxy.host, Proxy.port, Proxy.id)
    order = by_name if matching <= most else (_ATTENTION, *by_name)
    rows = list(session.scalars(select(Proxy).where(*wanted).order_by(*order).limit(most)))
    carried = _accounts_on(session, [proxy.id for proxy in rows])
    return [_described(proxy, carried.get(proxy.id, 0)) for proxy in rows]


def _accounts_on(session: Session, proxy_ids: Sequence[int]) -> dict[int, int]:
    """How many accounts dial through each of these exits, counted together (**D264**).

    One question for each exit was 40,000 questions for the list of a large inventory: a
    minute, of which the database's own share was three seconds.
    """
    carried: dict[int, int] = {}
    for part in in_parts(proxy_ids):
        carried.update(
            session.execute(
                select(Account.proxy_id, func.count(Account.id))
                .where(Account.proxy_id.in_(part))
                .group_by(Account.proxy_id)
            ).all()
        )
    return carried


def describe(session: Session, proxy: Proxy) -> dict:
    """One row of :func:`summary` — what the list, and an answer about one exit, show."""
    accounts = (
        session.scalar(select(func.count(Account.id)).where(Account.proxy_id == proxy.id)) or 0
    )
    return _described(proxy, accounts)


def queue_check(session: Session) -> tuple[int, bool]:
    """Queue a check of every exit in service, in parts, the failing first (**D264**).

    For *Check exits* when there are more exits than a request can dial
    (:data:`EXITS_CHECKED_NOW`): 40,000 of them inside the request was hours of a request
    nobody was still waiting for, and pressing the button again started the hours again.
    Each part is one ``check_proxies`` task naming its exits, as an import queues the check of
    its own. Returns how many tasks were queued, and whether an earlier press is still being
    worked through — in which case nothing is queued.
    """
    from ..worker import Queued, enqueue_many

    waiting = session.scalar(
        select(func.count(Task.id)).where(
            Task.kind == "check_proxies",
            Task.state.in_((TaskState.PENDING, TaskState.LEASED)),
            Task.idempotency_key.startswith(_CHECK_ASKED_FOR, autoescape=True),
        )
    )
    if waiting:
        return 0, True
    ids = session.scalars(select(Proxy.id).where(IN_SERVICE).order_by(_ATTENTION, Proxy.id)).all()
    queued = enqueue_many(
        session,
        "check_proxies",
        [
            Queued({"proxy_ids": part}, f"{_CHECK_ASKED_FOR}{index}")
            for index, part in enumerate(in_parts(ids, EXITS_A_CHECK))
        ],
    )
    return queued, False


def _described(proxy: Proxy, accounts: int) -> dict:
    return {
        "id": proxy.id,
        "kind": proxy.kind,
        "host": proxy.host,
        "port": proxy.port,
        "has_credentials": bool(proxy.username or proxy.password_enc),
        "health": proxy.health,
        "last_code": proxy.last_code,
        "last_detail": proxy.last_detail,
        "fail_count": proxy.fail_count,
        "last_check_at": proxy.last_check_at,
        "accounts": accounts,
        "saved": proxy.saved_at is not None,
    }


def decrypt_password(proxy: Proxy) -> str | None:
    blob = secret_box.decrypt(
        proxy.password_enc, table="proxies", column="password", row=f"{proxy.host}:{proxy.port}"
    )
    return blob.decode() if blob else None


#: Some registrators write this literal template into the sidecar instead of the real
#: per-account password. The real password is the operator's master password followed by
#: the template's suffix (``-CC-xxxxxxxx``), verified against the live exit on 2026-08-27.
#: The domain's names (``domain.sidecar``), kept here under the names the callers already use.
_KOOKEEY_PASSWORD_TEMPLATE = KOOKEEY_PASSWORD_PLACEHOLDER
_NODEMAVEN_PASSWORD_TEMPLATE = NODEMAVEN_PASSWORD_PLACEHOLDER


def account_missing(provider: str) -> AppError:
    """Why a ``provider`` placeholder cannot be filled in here, as the error to raise.

    * **Nothing for it is connected** — on *Connects → Proxy* or, for Kookeey, in the process
      environment: :class:`ProxyAccountMissing`, in the words the operator reads.
    * **One is connected and the vault is shut**: the vault's to say, as everywhere else — and
      the worker waits for an unlock rather than spend an attempt (:class:`LockedError`).
    * **One is connected and has no password this app can open** — none was stored, or another
      vault sealed it: :class:`ProxyAccountMissing` in words that do not deny the connection.
    """
    from . import proxy_provider

    name = proxy_provider.PROVIDER_NAMES.get(provider, provider)
    if not proxy_provider.sealed_here(provider):
        return ProxyAccountMissing.for_provider(provider, name)
    if not secret_box.unlocked:
        return LockedError(
            f"The vault is locked, so the {name} account connected here cannot fill in this "
            "exit's password. Unlock the app first."
        )
    return ProxyAccountMissing.unusable(provider, name)


def resolve_password(raw: str | None) -> str | None:
    """Turn a sidecar password into the password the exit actually expects.

    Fills in both providers' placeholders (``domain.sidecar``): Kookeey's security pass ahead of
    the exit's own tail, NodeMaven's whole shared password — from the account connected here,
    and for Kookeey from the process environment after it.

    **A placeholder nothing here can fill in is refused, never handed back** (``bugs.md``,
    2026-11-18). It used to be returned as it stood "so the failure stays visible", and it was
    visible as a failed login at the provider: 49 NodeMaven accounts dialled with
    ``NODEMAVEN_PROXYPWD`` as their password, answered ``407`` every time, retried, from the
    operator's own address. Every dial and every probe resolves through here, so this one
    refusal covers them all — :func:`account_missing` says which refusal and in what words.
    """
    if not raw:
        return raw
    if raw.startswith(_KOOKEEY_PASSWORD_TEMPLATE + "-"):
        # The identity connected on Connects → Proxy outranks the environment's (todo.md §7).
        from .proxy_provider import connected_pass

        master = connected_pass() or get_settings().kookeey_master_password
        if not master:
            raise account_missing("kookeey")
        return master + raw[len(_KOOKEEY_PASSWORD_TEMPLATE) :]

    if raw.startswith(_NODEMAVEN_PASSWORD_TEMPLATE):
        from .proxy_provider import connected_nodemaven_pass

        nodemaven_pass = connected_nodemaven_pass()
        if not nodemaven_pass:
            raise account_missing("nodemaven")
        return nodemaven_pass

    return raw


# Host markers and helpers defined above (is_kookeey, is_nodemaven, is_oxylabs)


#: What the app calls an exit it does not recognise.
OTHER_PROVIDER = "other"
NO_PROVIDER = "none"


def provider_of(host: str | None) -> str:
    """Which provider an exit belongs to, by hostname.

    Recognizes Kookeey, NodeMaven, and Oxylabs gateways.
    """
    if not host:
        return NO_PROVIDER
    h = host.lower()
    if is_kookeey(h):
        return "kookeey"
    if is_nodemaven(h):
        return "nodemaven"
    if is_oxylabs(h):
        return "oxylabs"
    return OTHER_PROVIDER


def resolve_username(raw: str | None, *, host: str | None = None) -> str | None:
    """Put the connected account's *current* developer id and security name into a kookeey
    gateway username.

    kookeey composes the username as ``<developer id>-<security name>``. Both halves identify
    one account (Residential → Proxy Generator → Security), while a sidecar is a snapshot written
    by a registrator — either with an older security name, or from another kookeey account
    whose ``developer_id`` differs from the one connected in Saba Center. Mixing a foreign
    ``developer_id`` with our ``security_name`` (and ``security_pass``) produces ``407 Proxy
    Authentication Required``.

    Idempotent and scoped to kookeey hosts. When a kookeey account is connected in the app (and
    the vault is unlocked), both ``developer_id`` (if stored) and ``security_name`` come from
    that connected account; when only ``TGSELL_KOOKEEY_SECURITY_NAME`` is configured in the
    environment or a legacy sealed row has no ``developer_id``, the sidecar's own
    ``developer_id`` is preserved.
    """
    if not raw or not is_kookeey(host):
        return raw
    # The identity connected on Connects → Proxy outranks the environment's (todo.md §7).
    from .proxy_provider import connected_developer_id, connected_name

    app_name = connected_name()
    name = app_name or get_settings().kookeey_security_name
    if not name:
        return raw
    developer_id, separator, _stale_name = raw.partition("-")
    if not separator or not developer_id:
        return raw
    target_developer_id = (connected_developer_id() if app_name else None) or developer_id
    return f"{target_developer_id}-{name}"


def stored_exit(session: Session, account: Account) -> ProxyValue | None:
    """The exit this account is on now, **as stored** — a provider's template still a template.

    The row is the exit (``account.proxy_id``). The sidecar is what the registrator wrote at
    import, and *Change proxy*, *Fresh exit* and a move to a proxy account all change the row and
    leave the file alone — so the file names the exit an account had, not the one it has.
    ``None`` when there is no exit, or its row is gone.
    """
    if not account.proxy_id:
        return None
    row = session.get(Proxy, account.proxy_id)
    if row is None:
        return None
    return ProxyValue(
        kind=row.kind,
        host=row.host,
        port=row.port,
        rdns=bool(row.rdns),
        username=row.username,
        password=decrypt_password(row),
    )


def current_exit(session: Session, account: Account) -> ProxyValue | None:
    """The exit a dial goes through — the account's own, resolved as every dial resolves it.

    One function, so the things that leave through an account's exit cannot drift apart again:
    the dial (``verification.build_credential``) and TG Lab's GUI bridge (``exit_bridge``) both
    ask here. The bridge used to read the sidecar instead, and after any change of exit the GUI
    Telegram and *Live OTP* signed one account in from two IPs (``docs/TODO.md``, T1).

    Raises :class:`ProxyAccountMissing` when the exit's password is a provider's placeholder
    nothing here can fill in (``resolve_password``): since every dial of a stock account asks
    here, none of them sends it (``bugs.md``, 2026-11-18).
    """
    return resolved_value(stored_exit(session, account))


def resolved_value(proxy: ProxyValue | None) -> ProxyValue | None:
    """The sidecar's proxy with both credential halves resolved to what the exit expects.

    Raises what :func:`resolve_password` raises for a placeholder nothing here can fill in: this
    is what a dial or a probe sends, and a placeholder is never sent. Keeping an exit is not
    sending it — see :func:`storable_value`.
    """
    if proxy is None:
        return None
    host = clean_proxy_host(proxy.host)
    kind = normalize_proxy_kind(proxy.kind, host, proxy.port)
    return ProxyValue(
        kind=kind,
        host=host,
        port=proxy.port,
        rdns=proxy.rdns,
        username=resolve_username(proxy.username, host=host),
        password=resolve_password(proxy.password),
    )


def storable_value(proxy: ProxyValue | None) -> ProxyValue | None:
    """The exit as the importer keeps it: resolved when it can be, the placeholder kept when not.

    Keeping is not dialling. An import takes custody of a pair whose proxy account is not
    connected here yet — the preview has said so — and the placeholder is filled in at every dial
    (``verification.build_credential``), so the account works the moment the account is
    connected. ``proxy-refresh`` keys its comparison on the same value, so the two agree.
    """
    if proxy is None:
        return None
    try:
        return resolved_value(proxy)
    except (ProxyAccountMissing, LockedError):
        host = clean_proxy_host(proxy.host)
        return ProxyValue(
            kind=normalize_proxy_kind(proxy.kind, host, proxy.port),
            host=host,
            port=proxy.port,
            rdns=proxy.rdns,
            username=resolve_username(proxy.username, host=host),
            password=proxy.password,
        )


#: How many random digits a fresh kookeey session token carries. The sidecars in this stock use
#: eight (`…-CV-40343079`); the provider's required length is unconfirmed (**kookeey/DYNAMIC_PROXY
#: [X]**), so matching the observed shape is the safe bet.
_SESSION_LENGTH = 8


def _split_kookeey_password(password: str) -> tuple[str, str, str, str | None] | None:
    """``<security pass>-<iso code>-<session str>[-<rotate time>]`` → its four segments.

    Returns ``None`` for anything that does not carry the three required segments — so a
    non-kookeey password, already handled by the host guard, cannot be mangled here either.
    """
    parts = password.split("-")
    if len(parts) < 3:
        return None
    return parts[0], parts[1], parts[2], (parts[3] if len(parts) > 3 else None)


def _fresh_session(avoid: set[str]) -> str:
    import secrets

    while True:
        token = "".join(secrets.choice("0123456789") for _ in range(_SESSION_LENGTH))
        if token not in avoid:
            return token


def fresh_exit_candidates(template: ProxyValue | None, *, count: int = 4) -> list[ProxyValue]:
    """Distinct fresh sticky sessions for a kookeey exit — same country, a different IP.

    kookeey encodes the exit in the credential: the ``session str`` segment selects the sticky
    IP, and a different token draws another (**kookeey/DYNAMIC_PROXY.md**). So a *fresh exit* for
    an account whose current one is dead is composed, not requested — only that one segment
    changes, which keeps the account in its **own** country (the ``iso code``) and moves only the
    IP. Each candidate is returned **resolved** (both security halves substituted), ready to probe
    and to store.

    Empty for a non-kookeey exit, or a password that carries no session to replace — the caller
    then falls back to a plain re-verify. Never touches the sidecar or the database; pure
    composition. Raises :class:`ProxyAccountMissing` when the template's placeholder cannot be
    filled in here: a candidate is composed to be probed, and a placeholder is never sent.
    """
    if template is None:
        return []

    if is_nodemaven(template.host):
        import re
        import secrets

        raw_user = template.username or ""
        candidates: list[ProxyValue] = []
        for _ in range(max(1, count)):
            new_sid = secrets.token_hex(7)[:13]
            if "-sid-" in raw_user:
                new_user = re.sub(r"-sid-[a-zA-Z0-9_]+", f"-sid-{new_sid}", raw_user)
            else:
                new_user = f"{raw_user}-sid-{new_sid}"
            resolved = resolved_value(
                ProxyValue(
                    kind=template.kind,
                    host=template.host,
                    port=template.port,
                    rdns=template.rdns,
                    username=new_user,
                    password=template.password,
                )
            )
            if resolved is not None:
                candidates.append(resolved)
        return candidates

    if template.password is None or not is_kookeey(template.host):
        return []
    parsed = _split_kookeey_password(template.password)
    if parsed is None:
        return []
    security_pass, iso, current, rotate = parsed
    from .proxy_provider import security_pass as kookeey_security_pass

    if security_pass != _KOOKEEY_PASSWORD_TEMPLATE and kookeey_security_pass():
        security_pass = _KOOKEEY_PASSWORD_TEMPLATE
    used = {current}
    candidates: list[ProxyValue] = []
    for _ in range(max(1, count)):
        session = _fresh_session(used)
        used.add(session)
        segments = [security_pass, iso, session] + ([rotate] if rotate else [])
        resolved = resolved_value(
            ProxyValue(
                kind=template.kind,
                host=template.host,
                port=template.port,
                rdns=template.rdns,
                username=template.username,
                password="-".join(segments),
            )
        )
        if resolved is not None:
            candidates.append(resolved)
    return candidates


def get_or_create(session: Session, proxy: ProxyValue) -> Proxy:
    """Find the proxy row with this exact identity, or create it.

    Identity is protocol + endpoint + username + credential fingerprint, so the same
    endpoint with a different password is a *different* row. Nothing is overwritten in
    place: a rotated credential creates a new configuration and the account is
    re-associated to it, leaving rows other accounts still use untouched.
    """
    kind, host, port, username, fingerprint = proxy.identity
    this_one = select(Proxy).where(
        Proxy.kind == kind,
        Proxy.host == host,
        Proxy.port == port,
        Proxy.username == (username or None),
        Proxy.credential_fingerprint == fingerprint,
    )
    existing = session.scalar(this_one)
    if existing is not None:
        # Back in service the moment something dials through it again. This is the path an
        # import onto an exit that used to be retired takes, so a returning exit needs no
        # sweep, no job and no operator action to be swept and counted again.
        existing.retired_at = None
        return existing

    row = Proxy(
        kind=kind,
        host=host,
        port=port,
        username=username or None,
        password_enc=secret_box.encrypt(
            proxy.password, table="proxies", column="password", row=f"{host}:{port}"
        ),
        credential_fingerprint=fingerprint,
        rdns=proxy.rdns,
    )
    try:
        with session.begin_nested():
            session.add(row)
    except IntegrityError:
        # Another pair brought the same new exit between the look and the write: pairs are taken
        # several at a time (D264), and folders too. Its row is this one's.
        existing = session.scalar(this_one)
        if existing is None:  # pragma: no cover - some other key, and a real fault
            raise
        existing.retired_at = None
        return existing
    return row


# --------------------------------------------------------------------------
# An exit typed by hand
#
# Every other path here picks an exit *for* the operator: the importer takes the sidecar's,
# `reproxy` composes a fresh kookeey session in the same country, the sweep retires what
# nothing dials. None of them can point one account at an exit the operator was handed on a
# Telegram channel five minutes ago — and that is the case a dead pool leaves them in.
# --------------------------------------------------------------------------

#: The transports a line may declare. Telethon speaks all three (`_PROXY_TYPE` in the adapter).
LINE_KINDS = ("socks5", "http", "socks4")


def parse_line(line: str, *, kind: str = "socks5") -> ProxyValue:
    """``host:port`` or ``host:port:username:password`` → one exit.

    The provider's own format, colon-separated, which is how these arrive: pasted from a
    dashboard or a message. Nothing is guessed — a line that is not one of those two shapes is
    refused with the shape it should have had, because an exit assembled out of a typo is an
    account that stops signing in for a reason nobody can see.
    """
    from ..domain.errors import ValidationError

    s = str(line or "").strip()
    if "://" in s:
        scheme, s = s.split("://", 1)
        if scheme.lower() in LINE_KINDS:
            kind = scheme.lower()

    if kind not in LINE_KINDS:
        raise ValidationError(
            f"{kind!r} is not a transport this app can dial ({', '.join(LINE_KINDS)})."
        )

    parts = [part.strip() for part in s.split(":")]
    if len(parts) not in (2, 4) or not all(parts[:2]):
        raise ValidationError(
            f"An exit is host:port, or host:port:username:password. {line.strip()!r} is neither."
        )
    return typed_exit(
        kind=kind,
        host=parts[0],
        port=parts[1],
        username=parts[2] if len(parts) == 4 else None,
        password=parts[3] if len(parts) == 4 else None,
    )


def typed_exit(
    *,
    kind: str,
    host: str,
    port: int | str,
    username: str | None = None,
    password: str | None = None,
) -> ProxyValue:
    """One exit from its parts — a pasted line's pieces, or the *Add a proxy* form's boxes.

    One set of rules whichever way it arrived. The Proxy tab asks box by box rather than for a
    line because a password may hold a colon, and a line cannot say where it ends.
    """
    from ..domain.errors import ValidationError

    raw_host = str(host or "").strip()
    cleaned_host = clean_proxy_host(raw_host)
    if not cleaned_host or any(ch.isspace() or ch in ":/@" for ch in cleaned_host):
        raise ValidationError(
            f"{raw_host!r} is not a host. Give the name or the address alone — no scheme, no port, "
            "no credentials."
        )
    raw_port = str(port).strip()
    try:
        number = int(raw_port)
    except ValueError:
        raise ValidationError(f"{raw_port!r} is not a port number.") from None
    if not 1 <= number <= 65535:
        raise ValidationError(f"{number} is not a port number.")

    normalized_kind = normalize_proxy_kind(kind, cleaned_host, number)
    if normalized_kind not in LINE_KINDS:
        raise ValidationError(
            f"{normalized_kind!r} is not a transport this app can dial ({', '.join(LINE_KINDS)})."
        )

    username = str(username or "").strip() or None
    password = str(password or "").strip() or None
    if (username is None) != (password is None):
        raise ValidationError("Give a username *and* a password, or neither.")
    return ProxyValue(
        kind=normalized_kind, host=cleaned_host, port=number, username=username, password=password
    )


def assign_to_account(
    session: Session, account: Account, proxy: ProxyValue | Proxy | None, *, actor: str
) -> Proxy | None:
    """Point one account at one exit — or at none — and say so in the audit trail.

    A value is a line the operator typed; a row is a saved exit they picked by name
    (:func:`saved_exit`). ``None`` clears it, which is a real thing to want (an exit that no
    longer exists is worse than no exit) and a dangerous one: the account is then dialled from
    this machine's own address, which is not the address Telegram registered it from. The
    caller warns; this records.

    Never writes over the exit *row* — `get_or_create` makes a new configuration when the
    credential differs, so other accounts still on the old one are untouched.
    """
    before = account.proxy_id
    if isinstance(proxy, Proxy):
        row = proxy
    else:
        row = get_or_create(session, proxy) if proxy is not None else None
    account.proxy_id = row.id if row is not None else None
    account.updated_at = utcnow()

    from . import audit

    audit.record(
        session,
        action="account.exit_set" if row is not None else "account.exit_cleared",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        before={"proxy_id": before},
        after=(
            {"proxy_id": row.id, "kind": row.kind, "host": row.host, "port": row.port}
            if row is not None
            else {"proxy_id": None}
        ),
    )
    log.info(
        "proxies.assigned_by_hand",
        phone=account.phone,
        proxy_id=row.id if row is not None else None,
    )
    return row


# --------------------------------------------------------------------------
# Saved exits — *Connects → Proxy*
#
# Asked for by the operator on 2026-10-07: an exit a provider handed over, typed in box by box,
# tested, and kept for imported accounts. A saved exit is a pool entry, not a connection: it is
# offered by name in *Change proxy*, checked every hour like any other, and never retired for
# carrying nothing. The operator's own connected accounts are untouched by any of it — they
# connect from this machine's own address, as they always have.
# --------------------------------------------------------------------------


def try_exit(value: ProxyValue) -> ProxyProbe:
    """Dial Telegram through an exit nobody has saved yet — the *Test* button.

    Pure network, like the import preview's probe: nothing is written, so it can be pressed as
    often as the operator likes. Dialled the way the app would dial it (`resolved_value`), or a
    pass here would say nothing about the exit an account is then given — and refused the way
    the app would refuse it: a line pasted from a sidecar, placeholder and all, is not sent to the
    provider unless the account it needs is connected here.
    """
    try:
        resolved = resolved_value(value)
    except (ProxyAccountMissing, LockedError) as exc:
        return ProxyProbe(False, NOT_CONNECTED, exc.message)
    return probe(resolved)


def save(session: Session, value: ProxyValue, *, actor: str) -> Proxy:
    """Test an exit the operator typed, and keep it for imported accounts.

    **Tested before it is kept, and refused if Telegram cannot be reached through it.** A saved
    exit is one the operator will later hand to accounts without looking again, and an account
    given a dead exit stops signing in for a reason nobody sees. The verdict is written onto the
    row, so it arrives on the list already checked rather than `unknown`.

    The identity is the exit's own (`get_or_create`), so saving one that already exists — an
    import's, or one retired long ago — marks that row rather than making a second, and saving
    the same exit twice re-tests it and changes nothing else.
    """
    from ..domain.errors import LockedError, ValidationError
    from . import audit

    # Said before the dial rather than after it: sealing the password needs the vault, and six
    # seconds of waiting should not end in "unlock first".
    if value.password and not secret_box.unlocked:
        raise LockedError("The vault is locked. Unlock it before saving a proxy with a password.")

    result = try_exit(value)
    if not result.ok:
        raise ValidationError(f"Not saved: {result.detail}.")

    row = get_or_create(session, value)
    first_time = row.saved_at is None
    if first_time:
        row.saved_at = utcnow()
    _apply(session, row, result)
    if first_time:
        audit.record(
            session,
            action="proxy.saved",
            actor=actor,
            entity_type="proxy",
            entity_id=str(row.id),
            after={
                "kind": row.kind,
                "host": row.host,
                "port": row.port,
                "has_credentials": bool(row.username or row.password_enc),
            },
        )
    log.info("proxies.saved", proxy_id=row.id, host=row.host, port=row.port, again=not first_time)
    return row


def saved_exit(session: Session, proxy_id: int) -> Proxy:
    """One of the saved exits, as *Change proxy* offers them — or a refusal that says why not.

    Only a saved one: the dialog offers that list and nothing else, and an id is not a way to
    reach past it to an exit nobody chose to keep.
    """
    from ..domain.errors import ValidationError

    row = session.get(Proxy, proxy_id)
    if row is None or row.saved_at is None or row.retired_at is not None:
        raise ValidationError(
            f"Proxy #{proxy_id} is not one of the saved proxies. Pick one from the list, or "
            "type the line."
        )
    return row


def remove(session: Session, proxy_id: int, *, actor: str) -> Proxy:
    """Take an exit off the list — the *Remove* button beside a saved proxy.

    Refused while an account we hold still dials through it: removing it would not stop those
    dials, only hide them, so the operator moves them first (*Change proxy*). Otherwise it is
    retired the way every unused exit is — **not deleted**: the row holds a sealed credential
    and is named by offers and by history.
    """
    from ..domain.errors import ConflictError, NotFoundError
    from . import audit

    row = session.get(Proxy, proxy_id)
    if row is None or row.retired_at is not None:
        raise NotFoundError(f"There is no proxy #{proxy_id} on the list.")
    holding = (
        session.scalar(
            select(func.count(Account.id)).where(
                Account.proxy_id == row.id, Account.deleted_at.is_(None)
            )
        )
        or 0
    )
    if holding:
        one = holding == 1
        raise ConflictError(
            f"{holding} account{'' if one else 's'} still dial{'s' if one else ''} through "
            f"{row.host}:{row.port}. Move {'it' if one else 'them'} to another proxy first "
            "(Change proxy), then remove it."
        )

    was_saved = row.saved_at is not None
    row.saved_at = None
    row.retired_at = utcnow()
    audit.record(
        session,
        action="proxy.removed",
        actor=actor,
        entity_type="proxy",
        entity_id=str(row.id),
        before={"saved": was_saved},
        after={"host": row.host, "port": row.port, "retired": True},
    )
    log.info("proxies.removed", proxy_id=row.id, host=row.host, port=row.port)
    return row
