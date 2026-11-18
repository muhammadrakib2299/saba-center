"""Who can open the vault: a copy of its key for each person, under their own password (D112).

The operator, 2026-11-12: the app opens on an email and a password, and *each person's login
password unlocks the vault*. So the vault's key — the one secret every stored credential is
encrypted under — is kept once per person, in the vault's own row (``settings[vault.key]``,
the record a backup's key file is a copy of):

* **the machine half**, under the password and this PC's keyring pepper — what a sign-in
  opens;
* **the backup half**, an owner's only, under the password alone — what a backup opens with
  on a replacement PC, where this one's pepper never was.

A copy is written whenever the key is in memory and the password is in hand: when a person is
made, when they change their password or an owner resets it, and at a sign-in that finds their
copy missing or behind. It records the person's ``password_changed_at`` when it was made, so a
password changed while nothing held the key — a reset from a terminal — is seen as a copy
behind rather than tried and failed. Such a person proves the new password, the recovery key
opens the vault once, and the copy is made again then.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..domain.states import UserRole
from ..infra.db import iso_millis, utcnow
from ..infra.models import SettingRow, User
from ..infra.secrets import (
    SETTINGS_KEY,
    PreparedCopy,
    WrappedKey,
    open_copy,
    prepare_copy,
    seal_copy,
    secret_box,
)
from . import audit


def _stamp(user: User) -> str | None:
    """The time the person's password last changed, as the column stores it — milliseconds,
    UTC — so a copy made a moment ago and read back after a restart compares equal."""
    return iso_millis(user.password_changed_at) if user.password_changed_at else None


def _keeps_a_backup_copy(user: User) -> bool:
    """An owner's copy also opens a backup elsewhere; nobody else's does."""
    return UserRole(user.role) is UserRole.OWNER


def _row(session: Session) -> SettingRow | None:
    return session.get(SettingRow, SETTINGS_KEY)


def _people(row: SettingRow | None) -> dict:
    return dict((row.value or {}).get("people") or {}) if row is not None else {}


def copy_of(session: Session, user: User) -> dict | None:
    return _people(_row(session)).get(str(user.id))


def is_current(session: Session, user: User) -> bool:
    """A copy made with the password this person has now, and with a backup half exactly when
    they are an owner."""
    copy = copy_of(session, user)
    return (
        copy is not None
        and copy.get("password_changed_at") == _stamp(user)
        and bool(copy.get("backup")) == _keeps_a_backup_copy(user)
    )


def opens_with_their_password(session: Session, user: User) -> bool:
    """Whether this person's own sign-in opens the vault, as far as this installation can
    tell: they hold a copy, and it was made under the password they have now.

    Asked without a password in hand, so it proves nothing about what they will type. It is
    what the vault step reads to say *whose sign-in opens this* (`auth.who_can_open_the_vault`)
    and what :func:`open_with_password` asks before it spends a KDF.
    """
    copy = copy_of(session, user)
    return copy is not None and copy.get("password_changed_at") == _stamp(user)


def open_with_password(session: Session, user: User, password: str) -> bytes | None:
    """The vault's key, from this person's copy and the password they have now — or ``None``.

    A copy made under an earlier password is not tried: it cannot open with this one, and the
    KDF it would cost is better not spent.
    """
    copy = copy_of(session, user)
    if copy is None or not opens_with_their_password(session, user):
        return None
    return open_copy(copy, password)


def open_with_previous_password(session: Session, user: User, password: str) -> bytes | None:
    """The vault's key, from this person's copy, with whatever password it was made under —
    their *previous* one when it is behind (**D115**: a password changed on Saba MoBeLa, where
    this PC could not see it happen). ``None`` when it does not open, or there is no copy."""
    copy = copy_of(session, user)
    if copy is None or not (password or "").strip():
        return None
    return open_copy(copy, password)


def prepare(user: User, password: str) -> PreparedCopy:
    """The password, run through the KDF for this person's copy, to be sealed once the key is
    open — see :class:`~app.server.infra.secrets.PreparedCopy`."""
    return prepare_copy(password, backup=_keeps_a_backup_copy(user))


def write(
    session: Session,
    user: User,
    password: str | None = None,
    *,
    prepared: PreparedCopy | None = None,
    actor: str | None = None,
) -> None:
    """Make this person's copy, replacing any they had. The vault must be open."""
    dek = secret_box.key_to_wrap()
    row = _row(session)
    if row is None:
        return
    if prepared is None:
        assert password is not None
        prepared = prepare(user, password)
    copy = seal_copy(prepared, dek) | {
        "password_changed_at": _stamp(user),
        "written_at": utcnow().isoformat(),
    }
    people = _people(row)
    replaced = str(user.id) in people
    people[str(user.id)] = copy
    _store(row, people)
    audit.record(
        session,
        action="vault.copy_written",
        actor=actor or user.username,
        entity_type="user",
        entity_id=user.id,
        after={"replaced": replaced, "backup_copy": copy["backup"] is not None},
    )


def remove(session: Session, user: User, *, actor: str | None = None) -> None:
    """This person's copy goes: deleted, or switched off."""
    row = _row(session)
    people = _people(row)
    if row is None or str(user.id) not in people:
        return
    del people[str(user.id)]
    _store(row, people)
    audit.record(
        session,
        action="vault.copy_removed",
        actor=actor,
        entity_type="user",
        entity_id=user.id,
    )


def drop_backup_half(session: Session, user: User, *, actor: str | None = None) -> None:
    """No longer an owner: their password stops opening backups. The machine half stays, and
    their next sign-in finds the copy current."""
    row = _row(session)
    people = _people(row)
    copy = people.get(str(user.id))
    if row is None or not copy or not copy.get("backup"):
        return
    people[str(user.id)] = {**copy, "backup": None}
    _store(row, people)
    audit.record(
        session,
        action="vault.backup_copy_removed",
        actor=actor,
        entity_type="user",
        entity_id=user.id,
    )


def _store(row: SettingRow, people: dict) -> None:
    # A new dict, so the JSON column sees the change: SQLAlchemy does not watch inside one.
    value = dict(row.value or {})
    value["people"] = people
    WrappedKey.from_dict(value)  # still a key this module and the backups can read
    row.value = value
