"""The numbers for sale that a buyer already has, put to a person (**D263**).

A number a buyer has is not sold again (**D140**): the import holds it back, and no door dials it
while it is not for sale. One that was in stock and *sellable* before its receipt was read was
asked about by nobody. A run dials what is for sale, and could offer it to another buyer.

The app finds them and moves none. A person answers, on Inventory:

* **Set aside** files the number as the import does: no fate, and a dated line naming the buyer;
* **Keep for sale** is that person's word that the buyer does not have it, about what the list
  showed them and nothing later. So is a release by hand, about what this PC knew by then.

Nothing here reaches Telegram: the books are asked (``ledger.sold_before``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..domain.phones import mask
from ..domain.states import AccountEventKind, Availability
from ..infra.db import in_parts, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, AccountEvent
from . import audit, inventory, ledger

log = get_logger("with_a_buyer")

#: How many numbers one question to the books names. SQLite takes 32,766 values in a statement,
#: and the question names each number twice.
_AT_ONCE = 5_000

#: Who a release or a *Keep for sale* is filed under when a person pressed it
#: (``inventory.set_availability``'s own word). A release by the app names the job instead.
_A_PERSON = "operator"

_FOR_SALE = (Account.deleted_at.is_(None), Account.availability == Availability.SELLABLE)


@dataclass(frozen=True, slots=True)
class Found:
    account: Account
    held: ledger.SoldBefore


def evidence(held: ledger.SoldBefore) -> str:
    """What a row of the list was read from: which buyer, which sale if there is one, and when.

    A *Keep* is about this and nothing else. A time would not do: what the buyer wrote yesterday
    may be read here a minute after the answer, and then nobody has seen it.
    """
    return f"{held.buyer_id}/{held.sale_id or ''}/{held.at.isoformat() if held.at else ''}"


def proposal(session: Session) -> list[Found]:
    """The numbers for sale that a buyer has, and which buyer. Read again each time it is asked, so
    a receipt read a minute ago is in it, and a number the buyer refused is not."""
    ids = dict(session.execute(select(Account.phone, Account.id).where(*_FOR_SALE)).all())
    phones = list(ids)
    held: dict[str, ledger.SoldBefore] = {}
    for start in range(0, len(phones), _AT_ONCE):
        held |= ledger.sold_before(session, phones[start : start + _AT_ONCE])
    if not held:
        return []
    released, kept = _what_people_said(session, [ids[phone] for phone in held])

    def answered(phone: str) -> bool:
        has, account_id = held[phone], ids[phone]
        if (account_id, evidence(has)) in kept:
            return True
        word = released.get(account_id)
        return word is not None and (has.learned_at is None or has.learned_at <= word)

    asked = [phone for phone in held if not answered(phone)]
    # *For sale* once more: a run may have claimed one while the books were read.
    accounts = [
        account
        for part in in_parts(asked)
        for account in session.scalars(select(Account).where(Account.phone.in_(part), *_FOR_SALE))
    ]
    return [Found(account, held[account.phone]) for account in sorted(accounts, key=lambda a: a.id)]


def _what_people_said(session: Session, account_ids: list[int]) -> tuple[dict, set]:
    """``({account: its last release by hand}, {(account, evidence) kept for sale})``."""
    released: dict = {}
    kept: set = set()
    for part in in_parts(account_ids):
        for account_id, at, detail in session.execute(
            select(AccountEvent.account_id, AccountEvent.at, AccountEvent.detail)
            .where(
                AccountEvent.account_id.in_(part),
                AccountEvent.kind == AccountEventKind.RELEASED,
                AccountEvent.actor == _A_PERSON,
                # Not the drawer of a hand sale being closed: that ends the sale, and says
                # nothing about who has the number.
                AccountEvent.from_state != Availability.OFFERED.value,
            )
            .order_by(AccountEvent.at)
        ):
            if (about := (detail or {}).get("evidence")) is not None:
                kept.add((account_id, about))
            else:
                released[account_id] = at
    return released, kept


def set_aside(session: Session, phones: list[str], *, actor: str) -> dict:
    """The person's *yes*: these are the buyer's. Returns ``{changed, skipped}``."""

    def file(found: Found) -> None:
        account, reason = found.account, _reason(found)
        line = (
            f"{utcnow():%Y-%m-%d %H:%M}Z — Set aside by {actor}, {reason}. Release it by hand only "
            "if that buyer gave it back."
        )
        account.notes = f"{account.notes.rstrip()}\n{line}" if account.notes else line
        inventory.set_availability(
            session, account, Availability.QUARANTINED, reason=reason, actor=actor
        )

    return _answered(session, phones, file, what="set_aside")


def keep(session: Session, shown: Mapping[str, str], *, actor: str) -> dict:
    """The person's *no*: the buyer does not have these, and they stay for sale.

    ``shown`` is ``{number: the evidence its row was drawn from}``. A number is left out when the
    books say something else by now, and when a sale of it stands: no run offers that one to
    anybody else (``selling``, skip kind ``sold_before``), so *kept for sale* would be untrue and
    would take away the only notice of it.
    """
    sold = ledger.sold_before(session, list(shown), receipts=False)

    def refused(found: Found) -> str | None:
        phone = found.account.phone
        if evidence(found.held) != shown[phone]:
            return f"{mask(phone)}: the books have changed since the list was drawn. Read it again."
        if phone in sold:
            return (
                f"{mask(phone)} is {sold[phone].words}, and no run offers it to anybody else while "
                "that sale stands. Mark the sale refused if the buyer gave the number back."
            )
        return None

    def file(found: Found) -> None:
        account = found.account
        audit.account_event(
            session,
            account_id=account.id,
            kind=AccountEventKind.RELEASED,
            from_state=account.availability.value,
            to_state=account.availability.value,
            actor=_A_PERSON,
            detail={
                "reason": f"kept for sale by {actor}",
                "although": found.held.words,
                "evidence": evidence(found.held),
            },
        )
        audit.record(
            session,
            action="account.kept_for_sale",
            actor=actor,
            entity_type="account",
            entity_id=account.phone,
            after={"although": found.held.words},
        )

    return _answered(session, list(shown), file, refused, what="kept")


def _reason(found: Found) -> str:
    return f"{found.held.words} — a number already sold is not offered again (D140)"


def _answered(
    session: Session,
    phones: list[str],
    file: Callable[[Found], None],
    refused: Callable[[Found], str | None] = lambda _found: None,
    *,
    what: str,
) -> dict:
    """**Every number is asked about again now**, not taken from the list the screen drew: a run may
    have taken it in between, or the buyer may have given it back."""
    standing = {found.account.phone: found for found in proposal(session)}
    changed: list[str] = []
    skipped: list[dict] = []
    for phone in dict.fromkeys(phones):
        found = standing.get(phone)
        if found is None or not _still_for_sale(session, found.account):
            reason = (
                f"{mask(phone)} is no longer on the list: it was sold, moved or given back since."
            )
        elif (reason := refused(found)) is None:
            file(found)
            changed.append(phone)
            continue
        skipped.append({"phone": phone, "reason": reason})
    log.info(f"with_a_buyer.{what}", numbers=len(changed), skipped=len(skipped))
    return {"changed": changed, "skipped": skipped}


def _still_for_sale(session: Session, account: Account) -> bool:
    """Asked by a write that changes nothing: from here to the commit no run can claim the row, and
    one that already has is not overwritten."""
    taken = session.execute(
        update(Account)
        .where(Account.id == account.id, *_FOR_SALE)
        .values(availability=Account.availability, updated_at=Account.updated_at)
        .execution_options(synchronize_session=False)
    )
    return taken.rowcount == 1
