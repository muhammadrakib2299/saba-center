"""Where a new operator is on the road from an empty app to a live sale.

Nothing here is a new fact — every step is read from tables, or from where the proxy
identity lives, that already exist — but the first screen someone sees should say *what to
do next*, not present eight empty panels. The order is the order things actually have to
happen in:

    unlock → connect your own Telegram → connect the proxy account → import files → verify
           → prices → live

The proxy account joined on 2026-10-08 (todo.md §9), at the operator's request — *"tell user
to connect proxy account like telegram accounts connections"*. It sits before the import
because the import's health scan dials every new account through an exit built from it —
kookeey's or NodeMaven's, whichever the account's own file names: with neither anywhere, each
dial is refused at the gateway and nothing verifies.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.states import Availability, Liveness, RunState
from ..infra.db import iso_millis, utcnow
from ..infra.models import (
    Account,
    AuditEvent,
    Buyer,
    BuyerCountryPrice,
    SellerAccount,
    SellRun,
    SettingRow,
)
from . import proxy_provider

#: When this installation first had a Telegram account and a proxy account connected together:
#: the end of the guided setup (D243). Not under `config.` — that prefix is Site Settings'
#: allow-list.
SETUP_DONE_KEY = "onboarding.setup_done"


def setup_done_at(session: Session, *, done_now: bool) -> str | None:
    """When the guided setup was finished here, recorded the first time it is seen finished.

    The journey is a first run (D243). Until 2026-11-25 the screens asked "are both connected?"
    every thirty seconds, so a working app was taken away and the journey drawn again whenever
    a connection dropped: the only Telegram account disconnected or signed out at Telegram's
    end, or the proxy account disconnected. The record is kept from then on, whatever is
    connected later; a lost connection is the checklist's and the bell's to report.

    Written by a read, once, and safe if two reads write it together: the second meets the
    first record and keeps it, rather than failing the request.
    """
    row = session.get(SettingRow, SETUP_DONE_KEY)
    if row is not None:
        return _recorded(row)
    finished = utcnow() if done_now else _finished_before_there_was_a_record(session)
    if finished is None:
        return None
    at = iso_millis(finished)
    try:
        with session.begin_nested():
            session.add(SettingRow(key=SETUP_DONE_KEY, value={"at": at}, updated_by="onboarding"))
    except IntegrityError:
        row = session.get(SettingRow, SETUP_DONE_KEY)
        return _recorded(row) if row is not None else at
    return at


def _finished_before_there_was_a_record(session: Session) -> datetime | None:
    """When both connections had been in once, by the audit trail.

    For an installation older than the record whose Telegram account is signed out on the day it
    updates: nothing was written down, so the journey took its Inventory away until it was back.
    """
    first = dict(
        session.execute(
            select(AuditEvent.action, func.min(AuditEvent.at))
            .where(AuditEvent.action.in_(("seller.connected", "proxy_provider.connected")))
            .group_by(AuditEvent.action)
        ).all()
    )
    return max(first.values()) if len(first) == 2 else None


def _recorded(row: SettingRow) -> str:
    """The moment on the record. The row is the record, so one that lost its moment — edited
    by hand — still counts, at the row's own time: the screens wait on this answer, and an
    error here would hold a PC at *Setup not checked*."""
    value = row.value if isinstance(row.value, dict) else {}
    return str(value.get("at") or iso_millis(row.updated_at))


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
    # Waiting to be checked is the Dashboard's *Not yet verified* tile: `availability =
    # unverified`, stock not yet proved. Counting every row never verified took in sold and
    # set-aside numbers too — "78 waiting to be checked" beside the tile's 3 (2026-11-23). It is
    # not either scan's own selection: the import's scan also skips a 2FA-locked number with no
    # password, and the twice-daily sweep (`verification.stale_candidates`) also re-dials held
    # and stale sellable numbers, and none without an exit.
    unverified = (
        session.scalar(
            select(func.count(Account.id)).where(
                Account.deleted_at.is_(None), Account.availability == Availability.UNVERIFIED
            )
        )
        or 0
    )
    priced_countries = (
        session.scalar(select(func.count(func.distinct(BuyerCountryPrice.country_iso)))) or 0
    )
    newest_price = session.scalar(select(func.max(BuyerCountryPrice.observed_at)))
    # A buyer that can sell live has **both** columns on (`buyers.sells_live`, one switch on the
    # page since D266). A live run refuses a buyer it may not settle with as firmly as one with
    # live runs off, so counting the first alone told the operator to go and sell
    # from Inventory, where *Start selling* then stayed dead. And an inactive buyer has no live
    # runs at all (the Buyers page draws its switch disabled).
    live_buyers = (
        session.scalar(
            select(func.count(Buyer.id)).where(
                Buyer.active.is_(True),
                Buyer.live_runs_enabled.is_(True),
                Buyer.supports_automated_settlement.is_(True),
            )
        )
        or 0
    )
    proxy_accounts = proxy_provider.connected_providers()
    live_sales = (
        session.scalar(
            select(func.count(SellRun.id)).where(
                SellRun.dry_run.is_(False), SellRun.state == RunState.COMPLETED
            )
        )
        or 0
    )

    # Both *Connect* steps open their connect flow on arrival (`?connect=1`, `?provider=1`)
    # rather than landing on the page and leaving the button to be found a second time.
    steps = [
        {"key": "seller", "done": sellers > 0, "count": sellers, "to": "/profile?connect=1"},
        # Either proxy account finishes the step: the journey offers both, and an import dials
        # through whichever one each account's file names. `providers` names those connected,
        # for the step's line. `source` is where kookeey's identity comes from — connected here
        # or read from the process environment — and "app" for NodeMaven alone, which is only
        # ever connected here.
        {
            "key": "proxy",
            "done": bool(proxy_accounts),
            "count": len(proxy_accounts),
            "providers": proxy_accounts,
            "source": proxy_provider.source() or ("app" if proxy_accounts else None),
            "to": "/profile?tab=proxy&provider=1",
        },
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
        # There is no rehearsal step any more. It was never a gate — what lifts a live block
        # is the buyer's own switch, *Live runs* (D266) — and a checklist
        # that asks for a button the selling dialog no longer has is a checklist nobody can
        # finish.
        #
        # **And this step no longer asks for the safety guard to be off.** It did until
        # 2026-09-05, and that was a leftover from before **D48**: back when safe mode was a
        # session-wide switch you genuinely had to turn off to sell, "live" meant "guard off".
        # D48 made the window per account and opened by the sale itself, and the step's own
        # description has said *"Safe mode stays on"* ever since — while the condition beside
        # it still demanded the opposite.
        #
        # The cost was not cosmetic. The checklist could never be finished with the guard on,
        # so the one step left undone told the operator to go and turn off the single control
        # standing between a mistake and an account that cannot be got back. The audit log on
        # this machine shows the guard switched off and back on three times in two days.
        {
            "key": "live",
            "done": live_buyers > 0,
            "count": live_sales,
            "live_buyers": live_buyers,
            "to": "/buyers",
        },
    ]
    return {
        "steps": steps,
        "complete": all(step["done"] for step in steps),
        "telegram_fake": settings.telegram_fake,
        # Both connect steps done, now or at some time before: the screens keep the app open.
        "setup_done_at": setup_done_at(session, done_now=sellers > 0 and bool(proxy_accounts)),
    }
