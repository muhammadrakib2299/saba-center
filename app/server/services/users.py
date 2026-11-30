"""People: creating, editing, grouping and guarding them.

Every rule about *who may do what to whom* is here, on the server, and the routes call it
before they touch a row — the browser only decides what to draw. Three rules carry most of
the weight:

* **Nobody edits their own standing.** Deactivating, demoting or deleting yourself goes through
  nothing; the account page (``/me``) changes profile fields and the password, and that is all
  a person may do to themselves.
* **Rank is guarded upward.** A member is managed with ``users.manage``; an admin only with
  ``users.manage_admins`` (owner-only); an owner only by an owner. The same keys gate what a
  role may be *changed to*.
* **The last owner stays.** Whatever else happens, one active owner remains, so an
  installation cannot lock itself out of its own management.

Soft deletion everywhere: audit rows and sign-in history name these ids for ever.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Protocol

import phonenumbers
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.errors import AppError, ConflictError, NotFoundError, ValidationError
from ..domain.states import UserRole
from ..infra.db import utcnow
from ..infra.models import User
from ..infra.secrets import secret_box
from . import audit, passwords, permissions, vault_keys

USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,31}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
TEAM_NAME_RE = re.compile(r"^[^\s].{0,58}[^\s]$|^[^\s]$")

#: An upload larger than this is refused before it is read. A profile picture, not a photo.
AVATAR_MAX_BYTES = 1024 * 1024
_PNG = b"\x89PNG\r\n\x1a\n"
_JPEG = b"\xff\xd8\xff"


class Actor(Protocol):
    """What the guards need to know about the person acting — ``auth.Principal`` fits."""

    user_id: int | None
    role: str
    permissions: frozenset[str]
    username: str


class ForbiddenError(AppError):
    code = "auth.forbidden"
    http_status = 403
    title = "Not allowed"


# ------------------------------------------------------------------ normalising


def normalise_username(raw: str) -> str:
    value = (raw or "").strip()
    if not USERNAME_RE.match(value):
        raise ValidationError(
            "A username is 3–32 characters: letters, digits, dots, dashes or underscores, "
            "starting with a letter or digit."
        )
    return value


def username_key(username: str) -> str:
    return username.strip().lower()


def normalise_email(raw: str) -> str:
    value = (raw or "").strip()
    if len(value) > 254 or not EMAIL_RE.match(value):
        raise ValidationError("That does not look like an email address.")
    return value


def email_key(email: str) -> str:
    return email.strip().lower()


def normalise_phone(raw: str | None, *, required: bool = False) -> str:
    """E.164 with the ``+``, or ``""`` when nothing was given and nothing is required."""
    value = (raw or "").strip().replace(" ", "").replace("-", "")
    if not value:
        if required:
            raise ValidationError("A phone number is required.")
        return ""
    if not value.startswith("+"):
        value = "+" + (value[2:] if value.startswith("00") else value)
    try:
        parsed = phonenumbers.parse(value, None)
    except phonenumbers.NumberParseException:
        raise ValidationError(
            "Enter the phone number with its country code, like +44 7700 900123."
        ) from None
    if not phonenumbers.is_valid_number(parsed):
        raise ValidationError("That phone number is not valid for its country code.")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def normalise_team(raw: str | None) -> str | None:
    """A label, tidied: inner whitespace collapsed, at most 60 characters, empty is none."""
    value = " ".join((raw or "").split())
    if not value:
        return None
    if len(value) > 60:
        raise ValidationError("A team label is at most 60 characters.")
    return value


def normalise_full_name(raw: str | None) -> str:
    value = " ".join((raw or "").split())
    if len(value) > 120:
        raise ValidationError("A name cannot be longer than 120 characters.")
    return value


# ------------------------------------------------------------------- reading


def _live() -> select:
    return select(User).where(User.deleted_at.is_(None))


def count_users(session: Session) -> int:
    return session.scalar(select(func.count(User.id)).where(User.deleted_at.is_(None))) or 0


def get_user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise NotFoundError("There is no such user.")
    return user


def find_by_identifier(session: Session, identifier: str) -> User | None:
    key = (identifier or "").strip().lower()
    if not key:
        return None
    column = User.email_key if "@" in key else User.username_key
    return session.scalar(_live().where(column == key))


def active_owner_count(session: Session, *, excluding: int | None = None) -> int:
    stmt = (
        select(func.count(User.id))
        .where(User.deleted_at.is_(None))
        .where(User.role == UserRole.OWNER)
        .where(User.active.is_(True))
    )
    if excluding is not None:
        stmt = stmt.where(User.id != excluding)
    return session.scalar(stmt) or 0


def list_users(
    session: Session,
    *,
    q: str | None = None,
    role: str | None = None,
    status: str | None = None,
    team: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[User], int]:
    stmt = _live()
    if q:
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            (User.username_key.like(like))
            | (User.email_key.like(like))
            | (func.lower(User.full_name).like(like))
            | (User.phone.like(like))
        )
    if role:
        stmt = stmt.where(User.role == UserRole(role))
    if status == "active":
        stmt = stmt.where(User.active.is_(True))
    elif status == "inactive":
        stmt = stmt.where(User.active.is_(False))
    if team:
        stmt = stmt.where(func.lower(User.team) == team.strip().lower())
    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    rows = list(
        session.scalars(
            stmt.order_by(User.username_key).offset((page - 1) * page_size).limit(page_size)
        )
    )
    return rows, total


def summarise(session: Session, user: User) -> dict:
    """The user as every response carries it. No hash, no sealed factor, nothing secret."""
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "phone": user.phone or "",
        "full_name": user.full_name or "",
        "role": user.role.value if isinstance(user.role, UserRole) else str(user.role),
        "permissions": sorted(permissions.permissions_for(user.role, user.extra_permissions)),
        "extra_permissions": sorted(user.extra_permissions or []),
        "active": bool(user.active),
        "must_change_password": bool(user.must_change_password),
        "twofa_enrolled": user.twofa_enc is not None,
        "avatar_at": user.avatar_at,
        "login_count": user.login_count or 0,
        "failed_login_count": user.failed_login_count or 0,
        "first_login_at": user.first_login_at,
        "last_login_at": user.last_login_at,
        "last_login_ip": user.last_login_ip,
        "last_failed_at": user.last_failed_at,
        "locked_until": user.locked_until if _still_locked(user) else None,
        "password_changed_at": user.password_changed_at,
        "created_at": user.created_at,
        "updated_at": user.updated_at,
        "deleted_at": user.deleted_at,
        "team": user.team or "",
        "website_account_id": user.website_account_id,
    }


def _still_locked(user: User) -> bool:
    return user.locked_until is not None and user.locked_until > utcnow()


# ------------------------------------------------------------------- guards


def _has(actor: Actor, key: str) -> bool:
    return key in actor.permissions


def _role_of(actor: Actor) -> UserRole:
    """The actor's role as the enum, or *owner* for the passphrase-only session.

    ``UserRole(actor.role)`` raised ``ValueError`` — a 500 — for the legacy role name, which
    is not one of the three. The routes refuse that session before it gets here now; this
    keeps the service honest if another caller does not. Owner-equivalent because that
    session holds every key.
    """
    try:
        return UserRole(actor.role)
    except ValueError:
        return UserRole.OWNER


def assert_can_read(actor: Actor) -> None:
    if not _has(actor, "users.read"):
        raise ForbiddenError("You cannot see other people's accounts.")


def assert_can_manage(actor: Actor, target: User, *, action: str) -> None:
    """May ``actor`` do ``action`` to ``target``? Raises with the reason if not."""
    if actor.user_id is not None and actor.user_id == target.id:
        raise ForbiddenError(
            f"You cannot {action} your own account. Use your account page for your own details."
        )
    target_role = UserRole(target.role)
    if target_role == UserRole.OWNER:
        if _role_of(actor) != UserRole.OWNER and actor.user_id is not None:
            raise ForbiddenError(f"Only an owner can {action} an owner.")
        return
    if target_role == UserRole.ADMIN:
        if not _has(actor, "users.manage_admins"):
            raise ForbiddenError(f"Only an owner can {action} an admin.")
        return
    if not _has(actor, "users.manage"):
        raise ForbiddenError(f"You do not have permission to {action} users.")


def assert_can_assign_role(actor: Actor, role: UserRole) -> None:
    if role == UserRole.OWNER and _role_of(actor) != UserRole.OWNER and actor.user_id:
        raise ForbiddenError("Only an owner can make someone an owner.")
    if role == UserRole.ADMIN and not _has(actor, "users.manage_admins"):
        raise ForbiddenError("Only an owner can make someone an admin.")
    if role == UserRole.MEMBER and not _has(actor, "users.manage"):
        raise ForbiddenError("You do not have permission to manage users.")


def _protect_last_owner(session: Session, target: User, *, what: str) -> None:
    if (
        UserRole(target.role) == UserRole.OWNER
        and target.active
        and active_owner_count(session, excluding=target.id) == 0
    ):
        raise ConflictError(
            f"{target.username} is the only active owner. Make someone else an owner "
            f"before you {what} them."
        )


# ------------------------------------------------------------------- writing


def _assert_unique(session: Session, *, username: str, email: str, except_id: int | None) -> None:
    ukey, ekey = username_key(username), email_key(email)
    clash = session.scalar(select(User).where(User.username_key == ukey))
    if clash is not None and clash.id != except_id:
        raise ConflictError("That username is already taken.")
    clash = session.scalar(select(User).where(User.email_key == ekey))
    if clash is not None and clash.id != except_id:
        raise ConflictError("That email address already belongs to an account.")


def create_user(
    session: Session,
    *,
    username: str,
    email: str,
    password: str,
    phone: str | None = None,
    full_name: str | None = None,
    team: str | None = None,
    role: UserRole | str = UserRole.MEMBER,
    extra_permissions: list[str] | None = None,
    created_by: int | None = None,
    must_change_password: bool = False,
    phone_required: bool = False,
    actor: str | None = None,
) -> User:
    username = normalise_username(username)
    email = normalise_email(email)
    phone = normalise_phone(phone, required=phone_required)
    full_name = normalise_full_name(full_name)
    role = UserRole(role)
    grants = permissions.validate_grants(extra_permissions or [])
    passwords.check_policy(password, username=username, email=email)
    _assert_unique(session, username=username, email=email, except_id=None)

    user = User(
        username=username,
        username_key=username_key(username),
        email=email,
        email_key=email_key(email),
        phone=phone,
        full_name=full_name,
        team=normalise_team(team),
        password_hash=passwords.hash_password(password),
        role=role,
        extra_permissions=grants,
        active=True,
        must_change_password=must_change_password,
        created_by=created_by,
        password_changed_at=utcnow(),
    )
    session.add(user)
    session.flush()
    audit.record(
        session,
        action="user.created",
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        after={"username": user.username, "email": user.email, "role": role.value},
    )
    # The password opens the vault for them from their first sign-in (D112). With the vault
    # shut there is no key to wrap; their first sign-in once it is open makes the copy.
    if secret_box.unlocked:
        vault_keys.write(session, user, password, actor=actor)
    return user


def _username_from_email(session: Session, email: str) -> str:
    """A free username made from the address's local part: ``pat.example`` from
    ``Pat.Example@…``, then ``pat.example2`` and onward when it is taken."""
    local = re.sub(r"[^a-z0-9._-]", ".", email.split("@", 1)[0].lower()).strip("._-")
    base = (local or "member")[:28]
    if len(base) < 3:
        base = f"{base}.member"[:28]
    if not base[0].isalnum():
        base = f"m{base}"[:28]
    candidate, n = base, 1
    while session.scalar(select(User.id).where(User.username_key == username_key(candidate))):
        n += 1
        candidate = f"{base}{n}"
    return candidate


#: What ``password_hash`` holds for a person whose password this installation has never seen:
#: somebody made by the hand-off from the website (**D128**), which proves who they are and
#: carries no password. Nothing verifies against it (`passwords.verify_password` checks an
#: empty hash against a decoy, at the same cost, and says no), and the next sign-in on the
#: form replaces it with the hash of the password the sign-in server accepted.
NO_PASSWORD_KNOWN = ""


def password_known(user: User) -> bool:
    """Whether this installation has seen this person's password: ``False`` only for somebody
    who has come in from the website and never yet signed in on the form (**D128**). For them,
    anything that asks for their password fails until they have — and says so."""
    return bool(user.password_hash)


#: The words for :func:`password_known` being ``False``, wherever a password is asked for.
NO_PASSWORD_YET = (
    "You came in from the website, so this app has not seen your password yet. Sign out, "
    "then sign in here once with your email, password and code; after that it can ask for it."
)


def create_center_member(
    session: Session,
    *,
    email: str,
    password: str | None,
    full_name: str | None,
    role: UserRole,
    via: str = "saba_center",
) -> User:
    """Somebody Saba Center signed in, new to this PC (**D115**).

    The gateway proved the address, the password and the code, and its project switch says
    they may use Saba Center; what they may do *here* is this PC's to say, and starts at ``role``.
    No local password rule is applied: the password is the platform's, judged by its policy,
    and is kept here only as the hash a sign-in without the gateway is checked against.

    ``password`` is ``None`` for somebody the website vouched for by a hand-off (**D128**,
    ``via="handoff"``): no password was in hand, so none is kept (:data:`NO_PASSWORD_KNOWN`)
    and no copy of the vault's key is made under one. Their first sign-in on the form does both.
    """
    email = normalise_email(email)
    username = _username_from_email(session, email)
    _assert_unique(session, username=username, email=email, except_id=None)
    now = utcnow()
    user = User(
        username=username,
        username_key=username_key(username),
        email=email,
        email_key=email_key(email),
        phone="",
        full_name=normalise_full_name(full_name),
        password_hash=(
            passwords.hash_password(password) if password is not None else NO_PASSWORD_KNOWN
        ),
        role=role,
        extra_permissions=[],
        active=True,
        must_change_password=False,
        created_by=None,
        password_changed_at=now if password is not None else None,
        center_linked_at=now,
    )
    session.add(user)
    session.flush()
    audit.record(
        session,
        action="user.created",
        actor=username,
        entity_type="user",
        entity_id=user.id,
        after={"username": username, "email": email, "role": role.value, "via": via},
    )
    if secret_box.unlocked and password is not None:
        vault_keys.write(session, user, password, actor=username)
    return user


def update_profile(
    session: Session,
    user: User,
    *,
    username: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    full_name: str | None = None,
    team: str | None = None,
    actor: str | None = None,
) -> User:
    before: dict = {}
    after: dict = {}
    new_username = user.username if username is None else normalise_username(username)
    new_email = user.email if email is None else normalise_email(email)
    if new_email != user.email and user.center_linked_at is not None:
        # The address is the link (2026-11-25): a sign-in through Saba MoBeLa finds its person
        # here by it (`find_by_identifier`). Changed here, the next sign-in found nobody and made
        # a new member -- the owner's role, and their copy of the vault key, left behind.
        raise ConflictError(
            "This email is the Saba MoBeLa account the person signs in with, and how this app "
            "finds them at every sign-in, so it is not changed here."
        )
    _assert_unique(session, username=new_username, email=new_email, except_id=user.id)

    if new_username != user.username:
        before["username"], after["username"] = user.username, new_username
        user.username, user.username_key = new_username, username_key(new_username)
    if new_email != user.email:
        before["email"], after["email"] = user.email, new_email
        user.email, user.email_key = new_email, email_key(new_email)
    if phone is not None:
        value = normalise_phone(phone)
        if value != (user.phone or ""):
            before["phone"], after["phone"] = user.phone, value
            user.phone = value
    if full_name is not None:
        value = normalise_full_name(full_name)
        if value != (user.full_name or ""):
            before["full_name"], after["full_name"] = user.full_name, value
            user.full_name = value
    if team is not None:
        label = normalise_team(team)
        if label != user.team:
            before["team"], after["team"] = user.team, label
            user.team = label

    if after:
        audit.record(
            session,
            action="user.updated",
            actor=actor,
            entity_type="user",
            entity_id=user.id,
            before=before,
            after=after,
        )
    return user


def set_role(session: Session, user: User, role: UserRole | str, *, actor: str | None) -> User:
    role = UserRole(role)
    current = UserRole(user.role)
    if role == current:
        return user
    if current == UserRole.OWNER:
        _protect_last_owner(session, user, what="demote")
        # No longer an owner: their password stops opening backups elsewhere (D112).
        vault_keys.drop_backup_half(session, user, actor=actor)
    audit.record(
        session,
        action="user.role_changed",
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        before={"role": current.value},
        after={"role": role.value},
        note=f"{user.username}: {current.value} → {role.value}",
    )
    user.role = role
    return user


def set_grants(session: Session, user: User, keys: list[str], *, actor: str | None) -> User:
    grants = permissions.validate_grants(keys)
    if grants == sorted(user.extra_permissions or []):
        return user
    audit.record(
        session,
        action="user.permissions_changed",
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        before={"extra_permissions": sorted(user.extra_permissions or [])},
        after={"extra_permissions": grants},
    )
    user.extra_permissions = grants
    return user


def set_active(session: Session, user: User, active: bool, *, actor: str | None) -> User:
    if bool(user.active) == active:
        return user
    if not active:
        _protect_last_owner(session, user, what="deactivate")
        # Switched off, their password opens no backup. The sign-in half can stay: an
        # inactive person is refused before the vault is asked anything.
        vault_keys.drop_backup_half(session, user, actor=actor)
    user.active = active
    audit.record(
        session,
        action="user.activated" if active else "user.deactivated",
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        note=user.username,
    )
    return user


def soft_delete(session: Session, user: User, *, actor: str | None) -> User:
    _protect_last_owner(session, user, what="delete")
    vault_keys.remove(session, user, actor=actor)
    user.deleted_at = utcnow()
    user.active = False
    # Free the name and the address for someone else; the row keeps what was written.
    user.username_key = f"{user.username_key}#{user.id}"
    user.email_key = f"{user.email_key}#{user.id}"
    audit.record(
        session,
        action="user.deleted",
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        note=user.username,
    )
    return user


def change_password(
    session: Session,
    user: User,
    *,
    current_password: str,
    new_password: str,
    actor: str | None,
) -> User:
    if not password_known(user):
        raise ValidationError(NO_PASSWORD_YET)
    if not passwords.verify_password(user.password_hash, current_password):
        raise ValidationError("The current password is not right.")
    passwords.check_policy(new_password, username=user.username, email=user.email)
    if passwords.verify_password(user.password_hash, new_password):
        raise ValidationError("Choose a password you have not used before.")
    user.password_hash = passwords.hash_password(new_password)
    user.must_change_password = False
    user.password_changed_at = utcnow()
    if secret_box.unlocked:
        vault_keys.write(session, user, new_password, actor=actor)
    audit.record(
        session,
        action="auth.password_changed",
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        note=user.username,
    )
    return user


# ------------------------------------------------------------------- avatars


def avatar_path(user_id: int) -> Path:
    return get_settings().avatars_dir / f"{user_id}.img"


def avatar_media_type(user_id: int) -> str | None:
    path = avatar_path(user_id)
    if not path.is_file():
        return None
    with path.open("rb") as handle:
        head = handle.read(8)
    if head.startswith(_PNG):
        return "image/png"
    if head.startswith(_JPEG):
        return "image/jpeg"
    return None


def set_avatar(session: Session, user: User, data: bytes, *, actor: str | None) -> User:
    if len(data) > AVATAR_MAX_BYTES:
        raise ValidationError("A profile picture must be under 1 MB.")
    if not (data.startswith(_PNG) or data.startswith(_JPEG)):
        raise ValidationError("A profile picture must be a PNG or a JPEG.")
    path = avatar_path(user.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    user.avatar_at = utcnow()
    audit.record(
        session, action="user.avatar_set", actor=actor, entity_type="user", entity_id=user.id
    )
    return user


def remove_avatar(session: Session, user: User, *, actor: str | None) -> User:
    path = avatar_path(user.id)
    if path.is_file():
        path.unlink()
    user.avatar_at = None
    audit.record(
        session, action="user.avatar_removed", actor=actor, entity_type="user", entity_id=user.id
    )
    return user


def touch_lockout(user: User, until: datetime | None) -> None:
    user.locked_until = until
