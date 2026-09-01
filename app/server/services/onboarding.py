"""Where a new operator is on the road from an empty app to a live sale.

Nothing here is a new fact — every step is read from tables that already exist — but
the first screen someone sees should say *what to do next*, not present eight empty
panels. The order is the order things actually have to happen in:

    unlock → connect your own Telegram → import files → verify → prices → dry run → live
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.states import Availability, Liveness, RunState
from ..infra.db import utcnow
from ..infra.models import Account, Buyer, BuyerCountryPrice, SellerAccount, SellRun
from . import app_settings


def status(session: Session) -> dict:
    settings = get_settings()

    # "Connected" means authorised — the account is signed in. `active` is a separate
    # concept (pause), and counting it here read as *2 connected* on the Dashboard while
    # /profile said *3 connected of 4* from the same rows. One definition, and this is it.
    sellers = (
        session.scalar(
            select(func.count(SellerAccount.id)).where(SellerAccount.authorized.is_(True))
        )
        or 0
    )
    accounts = (
        session.scalar(select(func.count(Account.id)).where(Account.deleted_at.is_(None))) or 0
    )
    sellable = (
        session.scalar(
            select(func.count(Account.id)).where(
                Account.deleted_at.is_(None), Account.availability == Availability.SELLABLE
            )
        )
        or 0
    )
    alive = (
        session.scalar(
            select(func.count(Account.id)).where(
                Account.deleted_at.is_(None), Account.liveness == Liveness.ALIVE
            )
        )
        or 0
    )
    unverified = (
        session.scalar(
            select(func.count(Account.id)).where(
                Account.deleted_at.is_(None), Account.last_verified_at.is_(None)
            )
        )
        or 0
    )
    priced_countries = (
        session.scalar(select(func.count(func.distinct(BuyerCountryPrice.country_iso)))) or 0
    )
    newest_price = session.scalar(select(func.max(BuyerCountryPrice.observed_at)))
    dry_runs = (
        session.scalar(
            select(func.count(SellRun.id)).where(
                SellRun.dry_run.is_(True),
                SellRun.state.in_([RunState.COMPLETED, RunState.STOPPED]),
            )
        )
        or 0
    )
    live_buyers = (
        session.scalar(select(func.count(Buyer.id)).where(Buyer.live_runs_enabled.is_(True))) or 0
    )
    live_sales = (
        session.scalar(
            select(func.count(SellRun.id)).where(
                SellRun.dry_run.is_(False), SellRun.state == RunState.COMPLETED
            )
        )
        or 0
    )

    steps = [
        {"key": "seller", "done": sellers > 0, "count": sellers, "to": "/profile"},
        {"key": "import", "done": accounts > 0, "count": accounts, "to": "/imports"},
        {
            "key": "verify",
            "done": accounts > 0 and (sellable > 0 or alive > 0),
            "count": sellable,
            "pending": unverified,
            "to": "/inventory",
        },
        {
            "key": "prices",
            "done": priced_countries > 0,
            "count": priced_countries,
            "age_seconds": (
                int((utcnow() - newest_price).total_seconds()) if newest_price else None
            ),
            "to": "/prices",
        },
        # Selling starts on Inventory since the Sell page went (§57): tick rows, *Sell*, then
        # *Dry run* in the modal. `/sell` still redirects there, but a step should say where
        # it is actually sending you.
        {
            "key": "dry_run",
            "done": dry_runs > 0,
            "count": dry_runs,
            "to": "/inventory?availability=sellable",
        },
        {
            "key": "live",
            "done": live_buyers > 0 and not app_settings.safe_mode(),
            "count": live_sales,
            "live_buyers": live_buyers,
            "safe_mode": app_settings.safe_mode(),
            "to": "/buyers",
        },
    ]
    return {
        "steps": steps,
        "complete": all(step["done"] for step in steps),
        "telegram_fake": settings.telegram_fake,
    }
