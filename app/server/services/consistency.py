"""Does the database still agree with itself? (§225)

Every fault this project has chased has the same shape: **two rows that disagree, and nothing
looking.** §207 was a sale the buyer had answered and the books never heard. §210 was a hand
sale booked against the wrong buyer while the right buyer's offer sat beside it with no sale on
it. §220 was a *Waiting* row with no date, invisible to the only job that releases one. §224 was
nineteen dead tasks carrying a verdict nobody had filed.

Each was found by a person reading a rehearsal, days or weeks later. This module is that reading,
written down, so it happens nightly instead of when somebody happens to look.

**Two rules, and they are what keep this from becoming a second source of bugs.**

*It reports; it does not repair.* A check that quietly rewrites rows is a check whose mistakes
are invisible. The one exception is :data:`SAFE_TO_REVERIFY`, and it is not a repair — it queues
a **question to Telegram**, whose answer is what the books already treat as authoritative
(**D41**, **D69**).

*Every check names the fix.* A finding an operator cannot act on is a worry with no exit, which
is the rule `services/notifications` opens with and the one this has to keep too.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import and_, func, not_, or_, select
from sqlalchemy.orm import Session, aliased

from ..domain.states import AccountDisposition, Availability
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Offer, Sale
from . import inventory

log = get_logger("consistency")


@dataclass(frozen=True, slots=True)
class Finding:
    """One disagreement, in the operator's words, with the screen that settles it."""

    key: str
    label: str
    count: int
    fix: str
    phones: list[str] = field(default_factory=list)
    money: bool = False
    """Whether this one is about the ledger. Money findings lead the report."""


#: The fates Telegram's own answer is allowed to end.
#:
#: ``inventory.SESSION_FATES`` already says why: *dead* and *banned* are statements about the
#: **session**, so a number that signs in again is not dead any more and the row must stop
#: saying it is. Every other fate outranks a fresh sign-in — a *frozen* account is one a buyer
#: refused, and a live session is not the buyer changing its mind.
SAFE_TO_REVERIFY = inventory.SESSION_FATES

#: How stale a verification has to be before a *sellable* account is worth asking about again.
#: Longer than the readiness check's own staleness window on purpose: this is the backstop, not
#: the routine, and it should not queue work the ordinary sweep is already doing.
LONG_STALE = timedelta(days=30)


#: How far apart two sales of one number may be and still be one hand-over booked twice. The
#: same day `reconciliation.REBOOK_LEEWAY` gives a buyer's message to be about a hand sale.
SAME_HAND_OVER = timedelta(days=1)


def check(session: Session) -> list[Finding]:
    """Every check, newest concern first. Reads only."""
    now = utcnow()
    out: list[Finding] = []

    # ---------------------------------------------------------------- the ledger
    #
    # A sale is the one row here that is money. Each of these was a real incident.

    orphan_sales = session.scalar(
        select(func.count(Sale.id)).where(
            Sale.offer_id.is_not(None),
            ~select(Offer.id).where(Offer.id == Sale.offer_id).exists(),
        )
    )
    if orphan_sales:
        out.append(
            Finding(
                "sale_without_offer",
                "Sales whose offer has gone",
                orphan_sales,
                "The offer a sale cites is its evidence. Restore from a backup before acting.",
                money=True,
            )
        )

    sold_no_offer = session.scalars(
        select(Account.phone).where(
            Account.deleted_at.is_(None),
            Account.availability == Availability.SOLD,
            Account.sold_offer_id.is_(None),
        )
    ).all()
    if sold_no_offer:
        out.append(
            Finding(
                "sold_without_offer",
                "Sold accounts that name no offer",
                len(sold_no_offer),
                "Sales → Reconcile rebuilds the link from the buyer's own chat.",
                list(sold_no_offer[:25]),
                money=True,
            )
        )

    # One hand-over, two paid sales (review **P5**). A hand sale filed under the wrong buyer
    # and marked paid was passed over by the move that corrects the buyer, and the right
    # buyer's credit then booked a sale of its own beside it — the money counted twice. The
    # move takes a paid sale now; this is for the pairs written before it did, and for the
    # one case the move still refuses on purpose: both buyers naming the number, which is a
    # number sold twice and is a person's to settle.
    #
    # Only within a day of each other, and only with a hand sale in the pair. One number can
    # be several accounts over time (**D41**), and a copy sold to one buyer in March and
    # another in June is two sales.
    first, second = aliased(Sale), aliased(Sale)
    paid_twice = sorted(
        {
            phone
            for phone, one_at, other_at in session.execute(
                select(first.account_phone, first.sold_at, second.sold_at).where(
                    first.account_phone == second.account_phone,
                    first.id < second.id,
                    first.buyer_id != second.buyer_id,
                    first.verified_at.is_not(None),
                    second.verified_at.is_not(None),
                    first.rejected_at.is_(None),
                    second.rejected_at.is_(None),
                    or_(first.source == "manual", second.source == "manual"),
                )
            )
            if abs(one_at - other_at) <= SAME_HAND_OVER
        }
    )
    if paid_twice:
        out.append(
            Finding(
                "paid_by_two_buyers",
                "One number, paid for by two buyers",
                len(paid_twice),
                "Sales → search the number. If the sale recorded by hand names a buyer whose "
                "chat never mentions the number, it is the copy: adjust it to zero and say "
                "why. If the number really went to both, leave both.",
                list(paid_twice[:25]),
                money=True,
            )
        )

    # A number a buyer has, on a row that says it is not sold (**D140**, the owner, 2026-11-18).
    # An import sets such a number aside and the preview skips it for every other buyer; this
    # is for the rows that came before the rule, a sale booked against a number already in
    # stock, and a release made while the sale stood. A refused sale is the number given back
    # and is not counted; a `sold` row agrees with its sale and is not counted either.
    #
    # **Nor is a number set aside with no fate** (the review of the merge, 2026-11-18, finding
    # 5). That is the state D140's import leaves such a number in, and the state this finding's
    # own advice asks for; counted, every number held back on purpose was named again each
    # night for as long as its sale stood, whatever a person did. A fate — dead, frozen — says
    # what became of the number, which a standing sale contradicts, so a fated row still counts.
    standing = session.scalars(
        select(Account.phone)
        .where(
            Account.deleted_at.is_(None),
            Account.availability != Availability.SOLD,
            ~and_(
                Account.availability == Availability.QUARANTINED,
                Account.disposition.is_(None),
            ),
            Account.phone.in_(select(Sale.account_phone).where(Sale.rejected_at.is_(None))),
        )
        .order_by(Account.id)
    ).all()
    if standing:
        out.append(
            Finding(
                "unsold_with_a_standing_sale",
                "Not sold, though a buyer's sale stands for the number",
                len(standing),
                "Sales → search the number. If the buyer gave it back, mark that sale refused; "
                "otherwise it is the buyer's — set it aside in Inventory with no fate, as an "
                "import does (D140), and it is not named here again.",
                list(standing[:25]),
                money=True,
            )
        )

    # ------------------------------------------------------------------ the stock

    # **The one the operator is living with.** 11 accounts on this installation read
    # `disposition = dead` while the app's own last verification says the session is `alive`,
    # eight of them with `verify_result = alive`. With no sellable stock at all, these are the
    # only candidates on the machine — and the fate says the opposite of the measurement.
    contradicted = session.scalars(
        select(Account.phone).where(
            Account.deleted_at.is_(None),
            Account.disposition.in_(list(SAFE_TO_REVERIFY)),
            Account.liveness == "alive",
        )
    ).all()
    if contradicted:
        out.append(
            Finding(
                "fate_contradicts_liveness",
                "Set aside as dead, but the session still signs in",
                len(contradicted),
                "Re-verified automatically — Telegram's answer decides (D41, D69). One that a "
                "buyer may have goes to Held, not on sale (D98).",
                list(contradicted[:25]),
            )
        )

    stranded = session.scalars(
        select(Account.phone).where(
            Account.deleted_at.is_(None),
            Account.disposition == AccountDisposition.WAITING,
            Account.waiting_until.is_(None),
        )
    ).all()
    if stranded:
        out.append(
            Finding(
                "waiting_without_a_date",
                "Waiting for ever",
                len(stranded),
                "Nothing releases a Waiting row with no date. Set a date or release it.",
                list(stranded[:25]),
            )
        )

    never = session.scalar(
        select(func.count(Account.id)).where(
            Account.deleted_at.is_(None),
            Account.availability == Availability.SELLABLE,
            or_(
                Account.last_verified_at.is_(None),
                Account.last_verified_at < now - LONG_STALE,
            ),
        )
    )
    if never:
        out.append(
            Finding(
                "sellable_but_unproven",
                "Sellable, but not checked this month",
                never,
                "Inventory → select → Verify, or wait for the twice-daily sweep.",
            )
        )

    # A password nobody here holds on a row that says it can be sold. Verification stopped
    # writing this combination in §236 (**D84**) and the hourly sweep moves any it finds; a
    # row here between sweeps is a row a run would offer and a buyer would refuse, at one
    # spent offer per number — 29 went through this state on the operator's laptop.
    gap = session.scalars(
        select(Account.phone)
        .where(
            Account.deleted_at.is_(None),
            Account.availability == Availability.SELLABLE,
            Account.twofa_present.is_(True),
            Account.twofa_password_enc.is_(None),
            # A wall session cannot take the advice this finding gives (§240).
            Account.twofa_wall.is_(False),
        )
        .order_by(Account.id)
    ).all()
    if gap:
        out.append(
            Finding(
                "sellable_with_a_password_nobody_holds",
                "Sellable, with a cloud password nobody here holds",
                len(gap),
                "The hourly 2FA sweep moves these to 2FA Waiting and starts the reset "
                "(Settings → Site Settings → Selling); or open the row and ask for the reset.",
                list(gap[:25]),
            )
        )

    # A lease nobody is holding. `recover_stale_leases` clears these at startup, so one seen
    # here means a process is either running or died since — worth saying, never worth fixing
    # from a read-only pass.
    stale_leases = session.scalar(
        select(func.count(Account.id)).where(
            Account.deleted_at.is_(None),
            Account.lease_owner.is_not(None),
            Account.lease_until < now,
        )
    )
    if stale_leases:
        out.append(
            Finding(
                "lease_outlived_its_holder",
                "Accounts held by a process that is gone",
                stale_leases,
                "Restart the app; startup recovery gives them back.",
            )
        )

    # An account offered to a buyer with no open offer behind it — the shape a hand sale left
    # when the drawer was closed without cancelling, before §221 stopped reserving on open.
    dangling = session.scalars(
        select(Account.phone).where(
            Account.deleted_at.is_(None),
            Account.availability == Availability.OFFERED,
            ~select(Offer.id)
            .where(
                and_(
                    Offer.account_id == Account.id,
                    Offer.settled_at.is_(None),
                )
            )
            .exists(),
        )
    ).all()
    if dangling:
        out.append(
            Finding(
                "offered_with_no_open_offer",
                "Offered, with nothing offering it",
                len(dangling),
                "Release them from Inventory; no buyer is waiting on these.",
                list(dangling[:25]),
            )
        )

    return out


def sweep(session: Session, *, limit: int = 50) -> dict:
    """The nightly pass: report everything, and ask Telegram about the one safe case.

    Queueing a verification is not a repair. It is the question the books already treat as
    authoritative, and its answer files the fate either way — the account signs in and stops
    being dead, or Telegram refuses and **D69** writes the same fate back with its own sentence
    on it. Either outcome is better than a row that disagrees with itself for ever.

    Signing in is not being for sale: a number a buyer may have is held by that check, until a
    person says what became of it (**D98**).
    """
    from ..worker import enqueue

    findings = check(session)
    queued: list[str] = []

    for finding in findings:
        if finding.key != "fate_contradicts_liveness":
            continue
        rows = session.scalars(
            select(Account)
            .where(
                Account.deleted_at.is_(None),
                Account.disposition.in_(list(SAFE_TO_REVERIFY)),
                Account.liveness == "alive",
                # Still reported; not dialled while a buyer has the number (**D140**).
                not_(inventory.is_a_buyers()),
            )
            .limit(limit)
        ).all()
        for account in rows:
            enqueue(
                session,
                "verify_account",
                {"phone": account.phone},
                # One question per account per day, however often this runs.
                idempotency_key=f"consistency:verify:{account.phone}:{utcnow():%Y%m%d}",
                account_id=account.id,
            )
            queued.append(account.phone)

    if findings:
        log.info(
            "consistency.swept",
            findings=len(findings),
            queued=len(queued),
            keys=",".join(f.key for f in findings),
        )
    return {
        "findings": [
            {
                "key": f.key,
                "label": f.label,
                "count": f.count,
                "fix": f.fix,
                "phones": f.phones,
                "money": f.money,
            }
            for f in findings
        ],
        "queued": queued,
    }
