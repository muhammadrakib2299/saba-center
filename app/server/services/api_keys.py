"""Credentials for programs: mint, check, revoke (**D75**).

The app's own screen signs in as a person and carries a cookie. Another program on this
machine cannot, and should not be made to: a cookie is attached by the browser to every
request whether the code meant it or not, which is why every mutating route also demands an
``X-Requested-With`` header. A key is the opposite — nothing sends it by accident, because
nothing else knows it — so a keyed request needs no CSRF header, and needs everything else.

**What a key is.** ``tgs_<prefix>_<secret>``. The prefix is public and indexed, so a check is
one row and one comparison rather than a scan; the secret is 32 bytes of ``token_urlsafe`` and
only its SHA-256 is stored. The whole string exists exactly once, in the response that created
it, and is never recoverable — losing it means minting another, which is the property that
makes "was it leaked?" answerable.

**Why SHA-256 and not argon2.** Argon2 is what hashes people's passwords here, and it is the
right tool there: a human password has perhaps 40 bits of entropy and stretching is what buys
time against a dictionary. This secret has 256, so there is no dictionary — the cheapest attack
is guessing the key, which is infeasible against a plain hash and equally infeasible against a
stretched one. What stretching *would* buy is 64 MiB of memory on every single request from a
client that polls a price feed every few seconds. That trade is the wrong way round.

**Scopes are the same permissions people hold.** Not a parallel vocabulary — the keys in
``services/permissions.PERMISSIONS``, checked by the same ``require_permission`` on the same
routes. A key with no scopes can reach everything that only asks *are you authenticated*, and
nothing that names a permission: read the prices, read the inventory, read the books; start no
run, sign nothing out, reveal no secret. That is the shape a feed wants, and it is the default.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError, NotFoundError, ValidationError
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import ApiKey
from . import audit, permissions

log = get_logger("api_keys")

#: What every key starts with, so one found in a log or a config file is recognisable as
#: this app's and can be revoked without having to work out what it belongs to.
TOKEN_PREFIX = "tgs"

PREFIX_BYTES = 6
SECRET_BYTES = 32

#: The most keys one installation may hold at once. Not a scaling limit — a hygiene one: a
#: list nobody can read is a list nobody audits, and "which of these forty is still in use"
#: is the question that stops keys ever being revoked.
MAX_KEYS = 40


@dataclass(frozen=True, slots=True)
class Minted:
    """A new key, and the one moment its secret exists outside the caller."""

    row: ApiKey
    token: str


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def parse(token: str) -> tuple[str, str] | None:
    """``tgs_<prefix>_<secret>`` → ``(prefix, secret)``, or None if it is not one of ours.

    **Split twice, not on every underscore.** ``token_urlsafe`` draws from an alphabet that
    includes ``_``, so roughly a third of secrets contain one and a plain ``split("_")``
    returned four or five parts for them. The length check then rejected the key — a
    credential that worked or did not depending on which random bytes it was minted from,
    which is the shape of bug that survives a test suite by passing two runs out of three.
    The prefix is hex, so it can never carry one; everything after the second underscore is
    the secret, whatever is in it.

    Returning None rather than raising: an ``Authorization`` header this app did not issue is
    not an error to report, it is simply not a key, and the caller falls through to the cookie.
    """
    parts = (token or "").strip().split("_", 2)
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        return None
    prefix, secret = parts[1], parts[2]
    if not prefix or not secret:
        return None
    return prefix, secret


#: Permissions no key may hold (review §7 item 6). ``vault.reveal`` reads a stored api_hash,
#: a cloud password or a login code back out of the vault: with it, a key is every account
#: in stock. A person holds it and is asked about it afterwards; a key is a string in a file.
#: Refused at minting, and taken off a key that was given it before (`api.deps`).
#: Nor AI (D221): a key that could ask the assistant spends the owner's AI budget, and is a
#: string in somebody else's file.
NEVER_A_KEYS: frozenset[str] = frozenset({"vault.reveal", "ai.use", "ai.manage"})


def clean_client(value: str | None) -> str | None:
    """A client's id as the hub writes it (a UUID, lower case), or None for none. Anything
    else is refused: an id that is nearly one would tie a key to nobody."""
    if value is None or not str(value).strip():
        return None
    try:
        return str(uuid.UUID(str(value).strip()))
    except ValueError:
        raise ValidationError(
            "A client's id is the one on their page in the website's Admin Portal: "
            "32 letters and digits, in five groups."
        ) from None


def _clean_label(value: str | None) -> str:
    label = " ".join((value or "").split())
    if len(label) > 60:
        raise ValidationError("What you call the client is at most 60 characters.")
    return label


#: What a key made for the team's own stock is tied to (**D254**), in place of a client's id:
#: the hub's word for its house (`app/hub/staff_intake.HOUSE`). A word and never an id, so that
#: no client's id -- pasted or chosen -- can be taken for it, and center never needs the house's
#: id, which the hub draws at random (`app/hub/house.py`).
HOUSE = "house"


def for_team(tenant: str | None) -> bool:
    """Whether a key tied to ``tenant`` delivers the team's own accounts (**D254**)."""
    return tenant == HOUSE


def client_of(session: Session, prefix: str) -> str | None:
    """Whose files the key with this prefix sends (**D234**): a client's id, :data:`HOUSE` for
    a key made for the team (**D254**), or None for a key tied to nobody yet."""
    row = session.scalar(select(ApiKey).where(ApiKey.prefix == prefix))
    return row.hub_tenant_id if row is not None else None


def find(session: Session, prefix: str) -> ApiKey | None:
    """The key with this public prefix, in whatever state it is."""
    return session.scalar(select(ApiKey).where(ApiKey.prefix == prefix))


#: The permission a key needs to deliver account files (`/upload`, `/imports/push`).
DELIVERS = "imports.run"

#: What a key that delivers and is tied to nobody is told where the hub takes deliveries
#: (**D234**). One sentence, said at the three doors and by the key check (**D252**).
NO_CLIENT = (
    "This key does not say whose accounts it delivers yet -- the team's own or a client's -- "
    "so there is nobody for its files to belong to. Ask the team to set it, then send again."
)


def delivery_problem(row: ApiKey, *, hub_connected: bool) -> tuple[str, str] | None:
    """What stops this key delivering account files, as ``(code, sentence)``, or None (**D252**).

    The same three questions the doors ask, asked before a file is chosen: is it on, may it
    deliver at all, and -- where deliveries go on to the hub -- whose files are they. The
    upload page asks this the moment a key is typed, so a sender with 618 accounts picked is
    never the first to learn that the key was made without a client.
    """
    state = state_of(row)
    if state != "live":
        return ("key.not_live", f"This key is {state}. Ask the Saba Center team for a new one.")
    if DELIVERS not in (row.scopes or []):
        return (
            "key.no_scope",
            "This key may not deliver accounts: it was made for something else. Ask the Saba "
            "Center team for a delivery key.",
        )
    if hub_connected and row.hub_tenant_id is None:
        return ("key.no_client", NO_CLIENT)
    return None


@dataclass(frozen=True, slots=True)
class ClientInUse:
    """A client some key is tied to: what the team calls them, and how many keys still work."""

    label: str
    live_keys: int


def clients_in_use(session: Session) -> dict[str, ClientInUse]:
    """Every client a key has been tied to: what the team calls them (the newest label any of
    their keys carries) and how many of their keys are live (**D252**).

    The hub knows a client by id alone -- names are the website's -- so these labels are what
    lets the key dialog offer *Asha Rahman* instead of a bare UUID.
    """
    rows = session.scalars(
        select(ApiKey)
        # The team's own keys (D254) name no client: the house is never offered as one.
        .where(ApiKey.hub_tenant_id.is_not(None), ApiKey.hub_tenant_id != HOUSE)
        .order_by(ApiKey.created_at.asc(), ApiKey.id.asc())
    )
    out: dict[str, ClientInUse] = {}
    labels: dict[str, str] = {}
    live: dict[str, int] = {}
    now = utcnow()
    for row in rows:
        tenant = str(row.hub_tenant_id)
        labels.setdefault(tenant, "")
        live.setdefault(tenant, 0)
        if row.hub_tenant_label:
            labels[tenant] = row.hub_tenant_label
        if state_of(row, now=now) == "live":
            live[tenant] += 1
    for tenant, label in labels.items():
        out[tenant] = ClientInUse(label=label, live_keys=live[tenant])
    return out


def mint(
    session: Session,
    *,
    name: str,
    scopes: list[str] | None = None,
    expires_in_days: int | None = None,
    created_by: int | None = None,
    actor: str = "operator",
    replacing: bool = False,
    expires_at: datetime | None = None,
    client: str | None = None,
    client_label: str | None = None,
    team: bool = False,
) -> Minted:
    """Create a key and return it once. The secret is not stored and cannot be shown again.

    ``replacing`` and ``expires_at`` are :func:`rotate`'s: the successor of a key that is about
    to stop does not count against :data:`MAX_KEYS`, and it ends at an exact time.

    Whose accounts a delivery key sends is ``client`` -- a client's id -- or ``team`` for the
    team's own stock (**D254**), never both; who may choose either, and whether a client is
    real, is the route's to check before this is called.
    """
    if team and client is not None and str(client).strip():
        raise ValidationError(
            "A key delivers the team's own accounts or one client's, not both. Make two keys."
        )
    label = (name or "").strip()
    if not (1 <= len(label) <= 60):
        raise ValidationError("Give the key a name of up to 60 characters — what it is for.")

    wanted = list(dict.fromkeys(scopes or []))
    unknown = [key for key in wanted if key not in permissions.BY_KEY]
    if unknown:
        raise ValidationError(
            f"Not a permission this app has: {', '.join(unknown)}. "
            "A key can only be given permissions a person could hold."
        )
    # Owner-only permissions are owner-only because they are held by a person who can be
    # asked about them afterwards. A key is a string in somebody else's configuration file.
    reserved = [key for key in wanted if permissions.BY_KEY[key].owner_only]
    if reserved:
        raise ValidationError(
            f"{', '.join(reserved)} cannot be given to a key — it is an owner's to hold in "
            "person, not a program's to carry in a config file."
        )
    secret_bearing = [key for key in wanted if key in NEVER_A_KEYS]
    if secret_bearing:
        raise ValidationError(
            f"{', '.join(secret_bearing)} cannot be given to a key. It reads a stored secret "
            "back out, and whatever a key is handed is in its config file's hands afterwards."
        )

    # Live keys only (D213): an expired key works no more than a revoked one, and counting it
    # stopped new keys over keys that had already stopped by themselves.
    count = live_count(session)
    if not replacing and count >= MAX_KEYS:
        raise ValidationError(
            f"There are already {count} live keys, which is the limit. Revoke one you no "
            "longer recognise first — the Calls column says whether anything still uses it."
        )

    prefix = secrets.token_hex(PREFIX_BYTES)
    secret = secrets.token_urlsafe(SECRET_BYTES)
    if expires_in_days is not None:
        if not (1 <= int(expires_in_days) <= 3650):
            raise ValidationError("An expiry is between 1 and 3650 days, or leave it unset.")
        expires_at = utcnow() + timedelta(days=int(expires_in_days))

    tenant = HOUSE if team else clean_client(client)
    row = ApiKey(
        name=label,
        prefix=prefix,
        secret_hash=_hash(secret),
        scopes=wanted,
        created_by=created_by,
        expires_at=expires_at,
        hub_tenant_id=tenant,
        # A name is for telling clients apart; the team's own key needs none (D254).
        hub_tenant_label=_clean_label(client_label) if tenant and not team else "",
    )
    session.add(row)
    session.flush()
    audit.record(
        session,
        action="apikey.created",
        actor=actor,
        entity_type="api_key",
        entity_id=row.id,
        after={
            "name": label,
            "scopes": wanted,
            "expires_at": expires_at and expires_at.isoformat(),
            "client": tenant,
        },
    )
    log.info("apikey.created", name=label, prefix=prefix, scopes=",".join(wanted))
    return Minted(row=row, token=f"{TOKEN_PREFIX}_{prefix}_{secret}")


def resolve(session: Session, token: str, *, ip: str = "") -> ApiKey | None:
    """The live key this token names, or None. Records the use in the same transaction.

    ``compare_digest`` rather than ``==``: the prefix already narrows this to one row, so the
    only thing a timing difference could leak is the secret itself, one character at a time.
    It costs nothing to close.

    A revoked or expired key resolves to None and is logged — a program still calling with a
    key that was turned off is worth seeing, and it is invisible if the check is silent.
    """
    parsed = parse(token)
    if parsed is None:
        return None
    prefix, secret = parsed

    row = session.scalar(select(ApiKey).where(ApiKey.prefix == prefix))
    if row is None:
        return None
    if not secrets.compare_digest(row.secret_hash, _hash(secret)):
        log.warning("apikey.bad_secret", prefix=prefix)
        return None
    now = utcnow()
    if row.revoked_at is not None:
        log.warning("apikey.revoked_key_used", name=row.name, prefix=prefix)
        return None
    if row.expires_at is not None and row.expires_at <= now:
        log.warning("apikey.expired_key_used", name=row.name, prefix=prefix)
        return None

    row.last_used_at = now
    row.last_used_ip = ip or ""
    row.calls = int(row.calls or 0) + 1
    return row


def live_scopes(token: str) -> frozenset[str] | None:
    """What a token that works may do, or None. **Reads only** (as :func:`actor_for`).

    For the upload page (D255), which is drawn only for a key that may deliver: opening it is
    not a use of the key -- the page's first question to the API is, and that one is counted
    and rate-limited where every keyed request is. Checked here it wrote a row on every load,
    with no limit, for anybody holding any key (the review of D255).
    """
    from ..infra.db import session_scope

    parsed = parse(token)
    if parsed is None:
        return None
    prefix, secret = parsed
    with session_scope() as session:
        row = session.scalar(select(ApiKey).where(ApiKey.prefix == prefix))
        if row is None or not secrets.compare_digest(row.secret_hash, _hash(secret)):
            return None
        if row.revoked_at is not None:
            return None
        if row.expires_at is not None and row.expires_at <= utcnow():
            return None
        return frozenset(row.scopes or []) - NEVER_A_KEYS


def actor_for(token: str) -> str | None:
    """``key:<name>`` for a token that works, else None. **Reads only.**

    Its own function because of *where* it is called from. ``audit.record`` takes the actor
    from a context variable, and that variable can only be set in the ASGI middleware:
    FastAPI runs sync dependencies and route handlers in worker threads, each with a *copy*
    of the request context, so a value set in a dependency never reaches the handler that
    writes the audit row. Without this, everything a key did was written down under whoever
    happened to be signed in — or under nobody — and *"who changed that setting"* had no
    answer for exactly the caller that most needs one.

    Deliberately does not touch ``calls`` or ``last_used_at``. The dependency's own
    :func:`resolve` does that, once, and counting a request twice because it passed through
    two functions would make the number that decides whether revoking is safe a lie.
    """
    from ..infra.db import session_scope

    parsed = parse(token)
    if parsed is None:
        return None
    prefix, secret = parsed
    with session_scope() as session:
        row = session.scalar(select(ApiKey).where(ApiKey.prefix == prefix))
        if row is None or not secrets.compare_digest(row.secret_hash, _hash(secret)):
            return None
        if row.revoked_at is not None:
            return None
        if row.expires_at is not None and row.expires_at <= utcnow():
            return None
        return f"key:{row.name}"


def revoke(session: Session, key_id: int, *, actor: str = "operator") -> ApiKey:
    """Turn a key off. The row stays, because the audit log names what it did."""
    row = session.get(ApiKey, key_id)
    if row is None:
        raise NotFoundError("No such key.")
    if row.revoked_at is None:
        row.revoked_at = utcnow()
        audit.record(
            session,
            action="apikey.revoked",
            actor=actor,
            entity_type="api_key",
            entity_id=row.id,
            before={"name": row.name, "calls": row.calls},
        )
        log.info("apikey.revoked", name=row.name, prefix=row.prefix, calls=row.calls)
    return row


def delete_key(session: Session, key_id: int, *, actor: str = "operator") -> None:
    """Permanently delete a key that is already off — revoked or expired.

    A live key is refused (decided with the owner, 2026-11-23). :func:`revoke` keeps the row
    because the audit log names what the key did; deleting a working key in one step took
    that history with it before anything had seen the key refused. Revoke first: the next
    call it makes is refused and written down, and *then* the row can go.
    """
    row = session.get(ApiKey, key_id)
    if row is None:
        raise NotFoundError("No such key.")
    if state_of(row) == "live":
        raise ConflictError(
            f"{row.name} is still live. Revoke it first, then delete it — a live key's calls "
            "would otherwise vanish from the record without it ever being refused."
        )
    audit.record(
        session,
        action="apikey.deleted",
        actor=actor,
        entity_type="api_key",
        entity_id=row.id,
        before={"name": row.name, "prefix": row.prefix},
    )
    session.delete(row)
    session.flush()
    log.info("apikey.deleted", name=row.name, prefix=row.prefix)


def live_count(session: Session) -> int:
    """How many keys would work now: not revoked, not past their expiry."""
    now = utcnow()
    return int(
        session.scalar(
            select(func.count(ApiKey.id)).where(
                ApiKey.revoked_at.is_(None),
                or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now),
            )
        )
        or 0
    )


def _live(session: Session, key_id: int) -> ApiKey:
    row = session.get(ApiKey, key_id)
    if row is None:
        raise NotFoundError("No such key.")
    if state_of(row) != "live":
        raise ConflictError(
            f"{row.name} is {state_of(row)}. A key that is off stays as it is: mint a new one."
        )
    return row


def _shape(row: ApiKey) -> dict:
    return {
        "name": row.name,
        "scopes": list(row.scopes or []),
        "expires_at": row.expires_at and row.expires_at.isoformat(),
        "client": row.hub_tenant_id,
        "client_label": row.hub_tenant_label or "",
    }


def update(
    session: Session,
    key_id: int,
    *,
    name: str | None = None,
    scopes: list[str] | None = None,
    expires_in_days: int | None = None,
    actor: str = "operator",
    client: str | None = None,
    client_label: str | None = None,
    team: bool = False,
) -> ApiKey:
    """Rename a live key, take permissions off it, or bring its end closer (**D213**).

    Never the other way. A key's secret sits in somebody else's configuration file, so
    whatever is added to a key is added for whoever holds that file: today's partner, or
    whoever copied it. Giving a key more, or more time, is a new key (:func:`rotate`, or
    *New key*), which the other side has to be handed on purpose.

    A key that says nobody's accounts yet may be told whose, once: a client (**D234**) or the
    team's own stock (``team``, **D254**).
    """
    if team and client is not None and str(client).strip():
        raise ValidationError(
            "A key delivers the team's own accounts or one client's, not both. Make two keys."
        )
    row = _live(session, key_id)
    before = _shape(row)
    if name is not None:
        label = name.strip()
        if not (1 <= len(label) <= 60):
            raise ValidationError("Give the key a name of up to 60 characters: what it is for.")
        row.name = label
    if scopes is not None:
        wanted = list(dict.fromkeys(scopes))
        added = [key for key in wanted if key not in (row.scopes or [])]
        if added:
            raise ValidationError(
                f"A key cannot be given more than it was minted with ({', '.join(added)}). "
                "Mint a new key with what it needs, and hand that one over."
            )
        row.scopes = wanted
    if expires_in_days is not None:
        if not (1 <= int(expires_in_days) <= 3650):
            raise ValidationError("An expiry is between 1 and 3650 days.")
        end = utcnow() + timedelta(days=int(expires_in_days))
        if row.expires_at is not None and end > row.expires_at:
            raise ValidationError(
                "A key's end can be brought closer, never moved later. Rotate it for a new "
                "key with a new end."
            )
        row.expires_at = end
    tenant = HOUSE if team else clean_client(client)
    if tenant is not None and tenant != row.hub_tenant_id:
        # Set once (D234, D254). The key's secret is in somebody's hands: tying it elsewhere
        # would carry their next files into another's name -- a client's into the team's own
        # stock, or the team's into a client's.
        if row.hub_tenant_id is not None:
            raise ValidationError(
                "This key already says whose accounts it delivers, and that is not changed. "
                "Make a new key for the other one."
            )
        row.hub_tenant_id = tenant
    if (
        client_label is not None
        and row.hub_tenant_id is not None
        and not for_team(row.hub_tenant_id)
    ):
        row.hub_tenant_label = _clean_label(client_label)
    after = _shape(row)
    if after != before:
        session.flush()
        audit.record(
            session,
            action="apikey.updated",
            actor=actor,
            entity_type="api_key",
            entity_id=row.id,
            before=before,
            after=after,
        )
        log.info("apikey.updated", name=row.name, prefix=row.prefix)
    return row


#: The longest an old key may keep working beside its successor: a day, to redeploy a program.
MAX_GRACE_MINUTES = 24 * 60


def rotate(
    session: Session,
    key_id: int,
    *,
    grace_minutes: int = 0,
    created_by: int | None = None,
    actor: str = "operator",
) -> Minted:
    """A new secret for a live key (**D213**). The successor has its name, its permissions and
    as long a life as it had; the old key stops now, or after ``grace_minutes`` (a day at most)
    so the program holding it can be handed the new one first.

    During a grace the old key is not revoked: its end is brought to the grace's end, so it
    stops by itself and shows *expired*, and the two keys' *Calls* say when the program moved.
    A grace of 0 revokes it at once.
    """
    if not (0 <= int(grace_minutes) <= MAX_GRACE_MINUTES):
        raise ValidationError(f"A grace is between 0 and {MAX_GRACE_MINUTES} minutes.")
    old = _live(session, key_id)
    now = utcnow()
    end: datetime | None = None
    if old.expires_at is not None:
        lifetime = min(old.expires_at - old.created_at, timedelta(days=3650))
        end = now + max(lifetime, timedelta(days=1))
    successor = mint(
        session,
        name=old.name,
        scopes=list(old.scopes or []),
        created_by=created_by,
        actor=actor,
        replacing=True,
        expires_at=end,
        # The same owner of its files -- a client, or the team's own stock (D254): a new secret
        # is the same key, for the same sender.
        client=None if for_team(old.hub_tenant_id) else old.hub_tenant_id,
        client_label=old.hub_tenant_label,
        team=for_team(old.hub_tenant_id),
    )
    if grace_minutes:
        stop = now + timedelta(minutes=int(grace_minutes))
        if old.expires_at is None or stop < old.expires_at:
            old.expires_at = stop
    else:
        old.revoked_at = now
    session.flush()
    stops = old.revoked_at or old.expires_at
    audit.record(
        session,
        action="apikey.rotated",
        actor=actor,
        entity_type="api_key",
        entity_id=old.id,
        before={"name": old.name, "prefix": old.prefix, "calls": old.calls},
        after={
            "successor_id": successor.row.id,
            "successor_prefix": successor.row.prefix,
            "grace_minutes": int(grace_minutes),
            "old_stops_at": stops and stops.isoformat(),
        },
    )
    log.info("apikey.rotated", name=old.name, prefix=old.prefix, successor=successor.row.prefix)
    return successor


def listing(session: Session, *, include_revoked: bool = False) -> list[ApiKey]:
    """Every key, newest first. Never a secret — there is none stored to leak."""
    stmt = select(ApiKey)
    if not include_revoked:
        stmt = stmt.where(ApiKey.revoked_at.is_(None))
    return list(session.scalars(stmt.order_by(ApiKey.created_at.desc(), ApiKey.id.desc())))


def state_of(row: ApiKey, *, now: datetime | None = None) -> str:
    """``live`` · ``revoked`` · ``expired``. One word, because three columns of dates is not
    an answer to *"will this key work?"*"""
    now = now or utcnow()
    if row.revoked_at is not None:
        return "revoked"
    if row.expires_at is not None and row.expires_at <= now:
        return "expired"
    return "live"
