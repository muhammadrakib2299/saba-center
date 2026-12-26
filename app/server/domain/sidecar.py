"""Parsing the ``<phone>.json`` sidecar into a typed value object.

Pure. No I/O.

Two things the inherited documentation got wrong and this module gets right:

* ``proxy`` is a **six-element array** ``[type, host, port, rdns, user, pass]`` — the
  PySocks/Telethon positional tuple — not the object the audit documents. Verified
  against all 31 live sidecars (docs/ANALYSIS.md#c4). The object form is accepted too,
  because a tolerant parser costs three lines and a wrong assumption costs an import.
* ``status`` answers two questions at once, so it is mapped rather than stored.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import unquote

from .phones import normalise_phone
from .proxy_kind import clean_host, kind_for

# PySocks numeric proxy types.
_PROXY_KINDS = {1: "socks4", 2: "socks5", 3: "http"}

#: Keys copied verbatim into ``device_fingerprint``. Everything Telegram is told about
#: the "device" must survive, or a re-dial looks like a different machine.
FINGERPRINT_KEYS = (
    "app_version",
    "device",
    "sdk",
    "lang_code",
    "system_lang_code",
    "lang_pack",
    "tz_offset",
    "perf_cat",
    "ipv6",
)


#: The registrator's own words for a session it saved *at* the cloud-password wall. Its note
#: in the same file says the rest: *"a file reconnected later is either dead or still at the
#: password step"*. Neither is a signed-in session (§240).
#:
#: ``timer_running`` is the same wall with the registrator's own reset started from it — read
#: from its source on 2026-11-09 (``twofa_recovery.py``): ``account.resetPassword`` from the
#: session at the password step, or ``account.deleteAccount`` when Telegram refuses that there,
#: and a seven-day timer. When it elapses the registrator wipes the old account and registers
#: the number again with one SMS. Nothing here can sign such a session in, before the date or
#: after it, so it is a wall for every purpose this app has.
WALL_STATES = frozenset({"wall_only", "session_dead", "timer_running"})


#: What a registrator writes where a provider's password goes, for the app to fill in from the
#: proxy account connected on *Connects → Proxy* (``services.proxies.resolve_password``):
#: Kookeey's security pass, ahead of the exit's own ``-<ISO>-<session>`` tail, and NodeMaven's
#: whole shared password. **Never a password** — a provider answers one with a failed login.
KOOKEEY_PASSWORD_PLACEHOLDER = "KOOKEEY_AUTHPWD"
NODEMAVEN_PASSWORD_PLACEHOLDER = "NODEMAVEN_PROXYPWD"


def placeholder_provider(password: str | None) -> str | None:
    """The provider whose placeholder ``password`` still is — ``kookeey``, ``nodemaven`` — or
    ``None`` for a real password, or none. The one test of it, so the resolver, the probe and both
    gateways cannot disagree about what must never be dialled."""
    if not password:
        return None
    if password.startswith(KOOKEEY_PASSWORD_PLACEHOLDER + "-"):
        return "kookeey"
    if password.startswith(NODEMAVEN_PASSWORD_PLACEHOLDER):
        return "nodemaven"
    return None


class SidecarError(ValueError):
    """The sidecar cannot be understood. The pair goes to quarantine, never to inventory."""


@dataclass(frozen=True, slots=True)
class Proxy:
    kind: str
    host: str
    port: int
    rdns: bool = True
    username: str | None = None
    password: str | None = None

    @property
    def fingerprint(self) -> str:
        """SHA-256 of the credential pair, hex.

        The password itself never enters an index, a log or a comparison key; only this
        fingerprint does. Two configurations with different passwords therefore have
        different identities, and a rotated credential is a *new* configuration rather
        than an in-place overwrite of one other accounts may still be using.
        """
        material = f"{(self.username or '')}\0{self.password or ''}"
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    @property
    def identity(self) -> tuple[str, str, int, str, str]:
        """Deduplication key: protocol, endpoint, username, credential fingerprint."""
        return (self.kind, self.host, self.port, self.username or "", self.fingerprint)

    @property
    def endpoint(self) -> tuple[str, str, int, str]:
        """Where the exit lives, ignoring which credential is used on it."""
        return (self.kind, self.host, self.port, self.username or "")


@dataclass(frozen=True, slots=True)
class Sidecar:
    phone: str
    telegram_user_id: int | None
    first_name: str
    last_name: str
    username: str
    api_id: int | None
    api_hash: str | None
    twofa: str | None
    register_time: int | None
    status: str | None
    reg_country: str | None
    reg_outcome: str | None
    reg_provider: str | None
    proxy: Proxy | None
    device_fingerprint: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)
    twofa_protected: bool = False
    """The registrator's own word that a cloud password stands, without handing it over."""
    twofa_state: str | None = None
    """Where the registrator says it left the cloud password — ``wall_only``, ``session_dead``,
    or whatever else it writes. Evidence, never state: :attr:`twofa_wall` is the reading."""
    twofa_reset_at: datetime | None = None
    """When the registrator's own reset completes, if it started one (``twofa_wait_until``),
    else when the registrator expects to be able to claim the number (``loginable_at``); unix
    seconds in the file. The date on a :attr:`twofa_timer` row — the registrator's, not ours."""

    @property
    def stated_number(self) -> str | None:
        """The number the file itself says it is for, or ``None`` when it says none.

        ``phone`` first. ``session_file`` only where it is a number and nothing else: some
        registrators write a path there, and the digits of a path are not a number.
        """
        said = normalise_phone(str(self.raw.get("phone") or ""))
        if said:
            return said
        name = str(self.raw.get("session_file") or "").strip().removesuffix(".session")
        return normalise_phone(name) if re.fullmatch(r"\+?\d{6,15}", name) else None

    @property
    def twofa_wall(self) -> bool:
        """Was this session saved at the cloud-password wall — never signed in?

        The registrator says so in ``twofa_state``. Such a pair dials as *dead — Telegram holds
        no authorisation*, which is true and says nothing about why: 23 of the 36 dead in the
        operator's import #13 were these, filed beside 13 plain refusals under one word.

        **Only when the password is not here.** ``twofa_state`` is genuinely multi-valued —
        this vault holds nine distinct values, `flood` ×148 and `wall_only` ×21 among them —
        so a file carrying a real ``twoFA`` *and* a state like ``session_dead`` is an ordinary
        pair whose registrator noted where the session ended. Reading the state first labelled
        it unrecoverable and told the operator *"nothing here can recover them"* about a number
        whose password we hold and which is sellable as it stands.

        A password stands on the number either way, and it is **not** :attr:`twofa_present`:
        that flag is the one every reset path is gated on, and nothing here is the §222 path —
        a reset needs a signed-in session, and this one never was (§240).
        """
        if (self.twofa or "").strip():
            return False
        return (self.twofa_state or "").strip().lower() in WALL_STATES

    @property
    def twofa_timer(self) -> bool:
        """Is the registrator's own reset already running on this account?

        ``timer_running``: from the session at the password wall the registrator started
        Telegram's seven-day reset and left the timer going; :attr:`twofa_reset_at` is its
        date. The session is **still at the wall** — the registrator's own source says what
        happens on the date: it wipes the old account and registers the number again with one
        SMS (``complete_reset`` → ``needs_recreate``). So this *is* :attr:`twofa_wall` — parked
        in 2FA Waiting, never dialled, no reset of ours — and the only thing it adds is the
        date the registrator will be done. Read only when the password is not already here,
        the same rule as the wall: a file that *carries* the password is an ordinary held pair
        whatever state it notes.
        """
        if (self.twofa or "").strip():
            return False
        return (self.twofa_state or "").strip().lower() == "timer_running"

    @property
    def twofa_reregister(self) -> bool:
        """Did the registrator's reset complete, leaving a number that must be registered again?

        ``needs_recreate``: the timer elapsed and the registrator wiped the old account
        (``status: Free`` — *"number is free to re-register"*). No password stands any more,
        and no session does either: the one in this pair is deauthorised and dials dead. The
        way back into stock is the registrator's — a fresh sign-up with one SMS — after which
        the new pair re-imports over this one. Read only when the password is not here, as
        every other state is.
        """
        if (self.twofa or "").strip():
            return False
        return (self.twofa_state or "").strip().lower() == "needs_recreate"

    @property
    def twofa_present(self) -> bool:
        """Is there a cloud password on this account, as far as the *file* knows?

        Two ways to say yes, because the registrator has two things to say. A sidecar that
        **holds** the password says so by carrying it in ``twoFA``; one that knows a password
        stands but does not have it sets ``twofa_protected`` and leaves ``twoFA`` empty.

        Only the first was read until §233, and **283 accounts in this vault are the second** —
        every one imported as though it had no password at all. What that costs is not the
        account: Telegram's own answer overrides this at the first verification (**D41**), and
        for 274 of those 283 that answer was `dead` long ago. What it costs is *knowing before
        dialling*, and the way this gets discovered instead is a buyer refusing an offer
        mid-sale, which is one spent offer per number.

        Believing the flag is not inventing a password: ``twofa`` stays empty, so `R2`'s gap —
        *a password we do not hold* — reads exactly as it should, and the cloud-password reset
        (**D59**) is the way out that the readiness check already points at.

        **The wall is deliberately not a third way to say yes.** A password does stand on a
        session saved at the wall, and saying so here put it into ``cloud_password_gap``, whose
        every consumer offers the reset — the one way out a session that was never signed in
        can never take. It is :attr:`twofa_wall`, which the import writes to a column of its
        own (§240, corrected). A :attr:`twofa_timer` pair is that wall with a date on it, and
        follows the same rule.
        """
        return bool((self.twofa or "").strip()) or self.twofa_protected

    @property
    def missing_required(self) -> tuple[str, ...]:
        """Fields without which this pair can never be dialled.

        ``build_credential`` refuses an account with no ``api_id``/``api_hash``: it cannot
        construct a Telegram client at all. Parsing is deliberately tolerant — a sidecar
        that is merely thin still parses — so the check is reported here rather than raised,
        and the caller decides whether that means "warn" or "quarantine".
        """
        missing: list[str] = []
        if not self.api_id:
            missing.append("api_id")
        if not (self.api_hash or "").strip():
            missing.append("api_hash")
        return tuple(missing)

    @property
    def missing_recommended(self) -> tuple[str, ...]:
        """Fields whose absence is survivable but worth seeing before importing.

        A proxy is the big one: every account in this stock dials through a SOCKS5 exit, so
        a pair without one would go out over the operator's own IP (**R5**).
        """
        missing: list[str] = []
        if self.proxy is None:
            missing.append("proxy")
        if not self.telegram_user_id:
            missing.append("user_id")
        if not self.device_fingerprint:
            missing.append("device fingerprint")
        return tuple(missing)

    @property
    def is_dialable(self) -> bool:
        return not self.missing_required


def _text(value: Any) -> str | None:
    """A sidecar field that the rest of the system treats as text, as text.

    JSON says nothing about the *type* a registrator writes, and two of these fields are
    routinely all digits: a Telegram cloud password (``"twoFA": 12345678``) and, from at
    least one tool, ``api_hash``. Written unquoted they arrive as ``int``, and every later
    ``.strip()`` on them raised ``AttributeError`` — which is not a ``SidecarError``, so it
    escaped the parser's own handler: one such file made ``preview()`` fail for the whole
    folder, and a numeric ``twoFA`` passed preview and then failed the import with
    "unexpected failure". Found 2026-08-31.

    Empty and whitespace-only collapse to ``None`` so ``missing_required`` still sees them
    as absent rather than as a blank string that looks present.
    """
    if value is None:
        return None
    text = value.strip() if isinstance(value, str) else str(value).strip()
    return text or None


#: What a registrator writes for "yes" in a flag. JSON says nothing about the type, and this
#: stock carries both the boolean and the string — the same tolerance `_text` exists for.
_TRUE = frozenset({"true", "yes", "1"})


def _flag(value: Any) -> bool:
    """A sidecar flag as a boolean, however the registrator spelled it.

    Deliberately strict about what counts as *yes*: anything unrecognised is **no**. A flag
    this one feeds — ``twofa_protected`` — decides whether a number is treated as having a
    cloud password, and reading an unknown value as yes would put sellable stock behind a
    seven-day reset it never needed.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value == 1
    return str(value).strip().lower() in _TRUE


def _parse_proxy(value: Any) -> Proxy | None:
    """The exit a sidecar names, or ``None`` for *no exit*, however that is written.

    A registrator with no proxy to give writes ``null``, an empty list, or the whole row with
    nothing in it. No address and no port is *no exit* in each of them. One of the two without
    the other is a broken line, and is refused.
    """
    if isinstance(value, str):
        value = value.strip()
    if not value:
        return None

    if isinstance(value, (list, tuple)):
        # (proxy_type, addr, port, rdns, username, password)
        if len(value) < 3:
            raise SidecarError(f"proxy array too short: {len(value)} elements")
        kind_raw, host, port = value[0], value[1], value[2]
        rdns = bool(value[3]) if len(value) > 3 else True
        username = value[4] if len(value) > 4 else None
        password = value[5] if len(value) > 5 else None
    elif isinstance(value, dict):
        kind_raw = value.get("proxy_type") or value.get("type") or value.get("kind")
        host = value.get("addr") or value.get("host") or value.get("ip")
        port = value.get("port")
        rdns = bool(value.get("rdns", True))
        username = value.get("username") or value.get("user")
        password = value.get("password") or value.get("pass")
    elif isinstance(value, str):
        # Support string format: scheme://user:pass@host:port or host:port:user:pass or host:port
        s = value
        kind_raw = None
        # In an address the characters it uses itself are written as %3A and the like, in the
        # name and the password. In ``host:port:user:pass`` nothing is, and a % is a %.
        plain = str
        if "://" in s:
            scheme, s = s.split("://", 1)
            kind_raw = scheme.lower()
            s = s.rstrip("/")
            plain = unquote
        if "@" in s:
            # The last "@": a password may contain one, a host never does.
            creds, addr = s.rsplit("@", 1)
            u_p = creds.split(":", 1)
            username = plain(u_p[0])
            password = plain(u_p[1]) if len(u_p) > 1 else None
            h_p = addr.split(":", 1)
            host = h_p[0]
            port = h_p[1] if len(h_p) > 1 else None
            rdns = True
        else:
            # Three cuts and no more: what follows the third colon is the password, colons
            # and all.
            parts = [p.strip() for p in s.split(":", 3)]
            if len(parts) >= 2:
                host, port = parts[0], parts[1]
                username = parts[2] if len(parts) > 2 else None
                password = parts[3] if len(parts) > 3 else None
                rdns = True
            else:
                raise SidecarError(f"unparseable proxy string {value!r}")
    else:
        raise SidecarError(f"proxy has unsupported type {type(value).__name__}")

    host_str = clean_host(host)
    if not host_str and str(port or "").strip() in ("", "0"):
        return None
    if not host_str or port is None:
        raise SidecarError("proxy is missing a host or a port")

    try:
        port_int = int(port)
    except (TypeError, ValueError) as exc:  # pragma: no cover - defensive
        raise SidecarError(f"proxy port is not a number: {port!r}") from exc

    if isinstance(kind_raw, int):
        declared = _PROXY_KINDS.get(kind_raw, f"unknown:{kind_raw}")
    else:
        declared = str(kind_raw or "").lower()
    # One rule for the parser, the probe and the dial (`domain.proxy_kind`): NodeMaven by its
    # port ranges, every other exit as declared, a guess from the port only when nothing is.
    kind = kind_for(declared, host_str, port_int)

    return Proxy(
        kind=kind,
        host=host_str,
        port=port_int,
        rdns=rdns,
        username=str(username) if username else None,
        password=str(password) if password else None,
    )


def _reset_at(data: dict[str, Any]) -> datetime | None:
    """The registrator's own reset-completion date, from ``twofa_wait_until`` or
    ``loginable_at`` (unix seconds). Either can be absent or junk; a bad value is no date."""
    raw = data.get("twofa_wait_until")
    if raw in (None, ""):
        raw = data.get("loginable_at")
    if raw in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(float(raw), tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def parse_sidecar(data: Any, *, fallback_phone: str | None = None) -> Sidecar:
    """Build a :class:`Sidecar` from decoded JSON.

    ``fallback_phone`` is the filename stem, used when the sidecar's own ``phone`` field
    is missing — the file name is evidence too.
    """
    if not isinstance(data, dict):
        raise SidecarError(f"sidecar is {type(data).__name__}, expected an object")

    phone = normalise_phone(
        str(data.get("phone") or data.get("session_file") or fallback_phone or "")
    )
    if not phone:
        raise SidecarError("sidecar carries no phone number")

    user_id = data.get("user_id")
    try:
        user_id_int = int(user_id) if user_id not in (None, "") else None
    except (TypeError, ValueError):
        user_id_int = None

    api_id = data.get("api_id") or data.get("app_id")
    try:
        api_id_int = int(api_id) if api_id not in (None, "") else None
    except (TypeError, ValueError):
        api_id_int = None

    register_time = data.get("register_time")
    try:
        register_time_int = int(register_time) if register_time not in (None, "") else None
    except (TypeError, ValueError):
        register_time_int = None

    fingerprint = {k: data[k] for k in FINGERPRINT_KEYS if k in data}

    return Sidecar(
        phone=phone,
        telegram_user_id=user_id_int,
        first_name=str(data.get("first_name") or ""),
        last_name=str(data.get("last_name") or ""),
        username=str(data.get("username") or ""),
        api_id=api_id_int,
        api_hash=_text(data.get("api_hash") or data.get("app_hash")),
        twofa=_text(data.get("twoFA") or data.get("twofa")),
        register_time=register_time_int,
        status=data.get("status"),
        reg_country=data.get("reg_country"),
        reg_outcome=data.get("reg_outcome"),
        reg_provider=data.get("reg_provider"),
        proxy=_parse_proxy(data.get("proxy")),
        device_fingerprint=fingerprint,
        raw=data,
        # Both spellings: `twoFA` and `twofa` already have precedent above, and the same hand
        # wrote both files.
        twofa_protected=_flag(data.get("twofa_protected") or data.get("twoFA_protected")),
        twofa_state=_text(data.get("twofa_state")),
        twofa_reset_at=_reset_at(data),
    )
