"""Inventory endpoints.

Every filter is a named parameter — therefore indexed, therefore reviewable. There is no
generic filter DSL and no ``DELETE``: accounts are quarantined or purged by policy, never
deleted by a request.
"""

from __future__ import annotations

import time
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...domain.batches import batch_id
from ...domain.errors import AppError, ConflictError, NotFoundError, ValidationError
from ...domain.notes import with_what_was_added
from ...domain.phones import country_name, mask
from ...domain.states import AccountDisposition, Availability, Liveness
from ...infra.models import Account, Buyer, ConversationScan, Offer, Proxy, Sale, SellerAccount
from ...infra.secrets import secret_box
from ...infra.vault import Vault
from ...services import account_files as account_file_reader
from ...services import (
    audit,
    conversations,
    inventory,
    ledger,
    login_codes,
    manual_sales,
    possession,
    readiness,
    sellers,
)
from ...services.auth import Principal
from ...services.inventory import AccountFilter
from ...worker import enqueue
from ..deps import (
    ApprovalRequired,
    ForbiddenError,
    db_session,
    pc_only,
    require_a_person,
    require_operator,
    require_permission,
    require_principal,
    stale_before,
)
from ..downloads import attachment
from ..schemas import (
    AccountConversationOut,
    AccountDetail,
    AccountEventOut,
    AccountFacetsOut,
    AccountFilesOut,
    AccountPage,
    AccountPatch,
    AccountStats,
    AccountSummary,
    BulkAction,
    ConversationScanCancelOut,
    ConversationScanOut,
    ConversationScanRequest,
    ExitOut,
    ExitProvidersOut,
    ExitProvidersRequest,
    ExitRequest,
    LoginCodeRequest,
    ManualSaleCancelOut,
    ManualSaleOut,
    ManualSalePreviewOut,
    ManualSalePreviewRequest,
    ManualSaleRequest,
    ManualSaleReservationOut,
    MarkDeadRequest,
    ProxyOut,
    ReadinessCheckOut,
    ReadinessOut,
    ReadinessSummaryOut,
    SecretOut,
    TaskOut,
    TwofaRecoveryBatchOut,
    TwofaRecoveryBatchPreviewRequest,
    UnreachableAccountOut,
    UnreachableProposalOut,
    WithABuyerAccountOut,
    WithABuyerAnswerOut,
    WithABuyerKeep,
    WithABuyerProposalOut,
    WithABuyerRequest,
)

router = APIRouter(prefix="/accounts", tags=["inventory"])


def _sales_for(session: Session, accounts: list, *, any_state: bool = False) -> dict[str, Any]:
    """The most recent sale for each of these accounts, keyed by phone.

    Only the accounts on this page, and only one query for all of them. An account that was
    never sold is simply absent, which is what the row model reads as "no sale". The list asks
    for `sold` rows only — the Sold view is the one that draws the sale; the detail asks with
    ``any_state`` so a frozen account's drawer can say *TG GET refused this sale* (D62, §171).
    """
    phones = [a.phone for a in accounts if any_state or str(a.availability) == "sold"]
    if not phones:
        return {}
    # `Offer.signed_out` rides along because a sale whose credential is still live is the one
    # an operator has to come back to — TG GET will not credit while our session is up, and the
    # Sold tab said "blocked — sign the account out" with nothing on the row that could.
    # An outer join: a reconstructed sale (`buyer_history`) has no offer, and must still appear.
    # Which of the operator's own accounts sold it comes down that same offer — one more outer
    # join rather than a second query, and outer for the same reason twice over, because an
    # offer made by hand names no seller. Either way the row says nothing rather than guessing.
    # What the sale is worth now rides along too: the figure booked first plus every correction
    # (**B19**), by the one definition every money screen reads (`ledger.net_sql`) and in this
    # same query. The row sent the booked figure alone, so Inventory's Sold *Paid* and the
    # Sales page's *Paid* disagreed about any sale that had been corrected (the audit's F11).
    rows = session.execute(
        select(
            Sale,
            Buyer.key,
            Offer.signed_out,
            Offer.error_detail,
            SellerAccount.label,
            SellerAccount.username,
            SellerAccount.phone,
            ledger.net_sql(),
        )
        .join(Buyer, Buyer.id == Sale.buyer_id)
        .outerjoin(Offer, Offer.id == Sale.offer_id)
        .outerjoin(SellerAccount, SellerAccount.id == Offer.seller_account_id)
        .where(Sale.account_phone.in_(phones))
        .order_by(Sale.sold_at.desc())
    ).all()
    found: dict[str, Any] = {}
    for sale, buyer_key, signed_out, error_detail, label, username, seller_phone, net in rows:
        # First wins: the query is newest-first, so a re-sold number keeps its latest sale.
        if sale.account_phone not in found:
            sale.buyer_key = buyer_key
            sale.net_cents = int(net)
            # No offer means nothing to sign out from here, so it must not read as unfinished.
            sale.signed_out = True if signed_out is None else bool(signed_out)
            # What this app read the buyer as saying when it handed the number back. Only
            # meaningful on a refused sale; `from_account` asks for it only then.
            sale.refused_detail = error_detail
            sale.seller_label = sellers.display_name(label, username, seller_phone)
            sale.seller_masked = mask(seller_phone) if seller_phone else None
            found[sale.account_phone] = sale
    return found


def _proxy_health(session: Session) -> dict[int, str]:
    """One query, not one per row: the exit is part of every account's health.

    Two columns, not the rows: the export asks about every exit there is, and building 40,000
    of them to read one word from each was most of its time (D264).
    """
    return dict(session.execute(select(Proxy.id, Proxy.health)).all())


def _proxy_info(session: Session, accounts: list) -> dict[int, tuple[str, str, str]]:
    """(health, host, provider) for the exits of these accounts — one query, not one per row.

    **Of these accounts**, not of the inventory: with an exit for each account this built
    every one of them on every request to name the fifty on the page — 40,000 after the
    owner's import of 2026-12-23, by each open tab every few seconds (D264).
    """
    from ...infra.db import in_parts
    from ...services import proxies

    wanted = sorted({account.proxy_id for account in accounts if account.proxy_id})
    return {
        row.id: (row.health, row.host, proxies.provider_of(row.host))
        for part in in_parts(wanted)
        for row in session.scalars(select(Proxy).where(Proxy.id.in_(part)))
    }


def _states(name: str, given: list[str] | None, kind: type[StrEnum]) -> tuple[str, ...]:
    """One state filter's values: a blank is no filter, and anything else must be a state.

    These go straight into a SQL ``IN`` over an enum column, where a value that is not a member
    fails as a ``LookupError`` — a 500. An empty ``?availability=`` in a hand-typed link did
    exactly that on 2026-11-18, every twenty seconds while the inventory re-asked. A blank now
    means *no filter*, and a value that is not one of ``kind`` is a 422 that names the real ones.
    """
    picked = tuple(value.strip() for value in given or () if value and value.strip())
    allowed = sorted(member.value for member in kind)
    unknown = [value for value in picked if value not in allowed]
    if unknown:
        raise ValidationError(
            f"There is no {name} {unknown[0]!r}. It is one of: {', '.join(allowed)}."
        )
    return picked


def _parse_iso_dt(raw: str | None, *, end_of_day: bool = False) -> datetime | None:
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    try:
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            # Plain YYYY-MM-DD from a date input: start or end of UTC day.
            parsed = datetime.fromisoformat(
                f"{text}T23:59:59.999999+00:00" if end_of_day else f"{text}T00:00:00+00:00"
            )
        else:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            from datetime import UTC

            parsed = parsed.replace(tzinfo=UTC)
        return parsed
    except ValueError:
        raise ValidationError(
            f"Invalid date/time {raw!r}; expected ISO-8601 (YYYY-MM-DD)."
        ) from None


def _filter(
    availability: list[str] | None,
    liveness: list[str] | None,
    country: list[str] | None,
    q: str | None,
    stale: bool | None,
    has_2fa: bool | None,
    import_id: int | None,
    country_ambiguous: bool | None,
    ready: bool | None = None,
    disposition: list[str] | None = None,
    undispositioned: bool | None = None,
    twofa_waiting: bool | None = None,
    twofa_wall: bool | None = None,
    twofa: list[str] | None = None,
    proxy_health: list[str] | None = None,
    proxy_provider: list[str] | None = None,
    reg_outcome: list[str] | None = None,
    import_ids: list[int] | None = None,
    has_notes: bool | None = None,
    blocker: list[str] | None = None,
    sold_to: list[str] | None = None,
    sold_by: list[str] | None = None,
    sale_status: list[str] | None = None,
    imported_from: str | None = None,
    imported_to: str | None = None,
    registered_from: str | None = None,
    registered_to: str | None = None,
    sold_from: str | None = None,
    sold_until: str | None = None,
    *,
    sold_quoted: list[str] | None = None,
    sold_price: list[str] | None = None,
    sold_window: list[str] | None = None,
    worth: list[str] | None = None,
) -> AccountFilter:
    return AccountFilter(
        availability=_states("availability", availability, Availability),
        liveness=_states("liveness", liveness, Liveness),
        disposition=_states("disposition", disposition, AccountDisposition),
        undispositioned=undispositioned,
        twofa_waiting=twofa_waiting,
        twofa_wall=twofa_wall,
        twofa=tuple(v.strip() for v in twofa or () if v and v.strip()),
        country=tuple(v.strip() for v in country or () if v and v.strip()),
        q=q,
        stale=stale,
        has_2fa=has_2fa,
        import_id=import_id,
        import_ids=tuple(import_ids or ()),
        country_ambiguous=country_ambiguous,
        proxy_health=tuple(v.strip() for v in proxy_health or () if v and v.strip()),
        proxy_provider=tuple(v.strip() for v in proxy_provider or () if v and v.strip()),
        reg_outcome=tuple(v.strip() for v in reg_outcome or () if v and v.strip()),
        has_notes=has_notes,
        blocker=tuple(v.strip() for v in blocker or () if v and v.strip()),
        sold_to=tuple(v.strip() for v in sold_to or () if v and v.strip()),
        sold_by=tuple(v.strip() for v in sold_by or () if v and v.strip()),
        sale_status=tuple(v.strip() for v in sale_status or () if v and v.strip()),
        sold_quoted=tuple(v.strip() for v in sold_quoted or () if v and v.strip()),
        sold_price=tuple(v.strip() for v in sold_price or () if v and v.strip()),
        sold_window=tuple(v.strip() for v in sold_window or () if v and v.strip()),
        worth=tuple(v.strip() for v in worth or () if v and v.strip()),
        imported_from=_parse_iso_dt(imported_from),
        imported_to=_parse_iso_dt(imported_to, end_of_day=True),
        registered_from=_parse_iso_dt(registered_from),
        registered_to=_parse_iso_dt(registered_to, end_of_day=True),
        sold_from=_parse_iso_dt(sold_from),
        sold_to_date=_parse_iso_dt(sold_until, end_of_day=True),
        ready=ready,
    )


@router.get("", response_model=AccountPage)
def list_accounts(
    availability: Annotated[list[str] | None, Query()] = None,
    liveness: Annotated[list[str] | None, Query()] = None,
    disposition: Annotated[list[str] | None, Query()] = None,
    undispositioned: bool | None = None,
    #: The **2FA Waiting** tab: the cloud-password problem and its waiting room, one set.
    twofa_waiting: bool | None = None,
    #: Only the cloud-password-wall sessions (never signed in, unrecoverable — §240), so the
    #: operator can isolate them from the genuinely-revoked numbers they sit beside in Dead.
    twofa_wall: bool | None = None,
    twofa: Annotated[list[str] | None, Query()] = None,
    country: Annotated[list[str] | None, Query()] = None,
    q: str | None = None,
    stale: bool | None = None,
    has_2fa: bool | None = None,
    import_id: int | None = None,
    import_ids: Annotated[list[int] | None, Query()] = None,
    country_ambiguous: bool | None = None,
    proxy_health: Annotated[list[str] | None, Query()] = None,
    proxy_provider: Annotated[list[str] | None, Query()] = None,
    reg_outcome: Annotated[list[str] | None, Query()] = None,
    has_notes: bool | None = None,
    blocker: Annotated[list[str] | None, Query()] = None,
    sold_to: Annotated[list[str] | None, Query()] = None,
    sold_by: Annotated[list[str] | None, Query()] = None,
    sale_status: Annotated[list[str] | None, Query()] = None,
    sold_quoted: Annotated[list[str] | None, Query()] = None,
    sold_price: Annotated[list[str] | None, Query()] = None,
    sold_window: Annotated[list[str] | None, Query()] = None,
    worth: Annotated[list[str] | None, Query()] = None,
    imported_from: str | None = None,
    imported_to: str | None = None,
    registered_from: str | None = None,
    registered_to: str | None = None,
    sold_from: str | None = None,
    sold_until: str | None = None,
    ready: bool | None = None,
    page: int = 1,
    page_size: int = 50,
    sort: str = "-imported_at",
    #: The counts of the whole stock with the rows, read in the same moment.
    with_counts: bool = False,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> AccountPage:
    flt = _filter(
        availability,
        liveness,
        country,
        q,
        stale,
        has_2fa,
        import_id,
        country_ambiguous,
        ready,
        disposition,
        undispositioned,
        twofa_waiting,
        twofa_wall,
        twofa,
        proxy_health,
        proxy_provider,
        reg_outcome,
        import_ids,
        has_notes,
        blocker,
        sold_to,
        sold_by,
        sale_status,
        imported_from,
        imported_to,
        registered_from,
        registered_to,
        sold_from,
        sold_until,
        sold_quoted=sold_quoted,
        sold_price=sold_price,
        sold_window=sold_window,
        worth=worth,
    )
    if with_counts:
        from ...infra.db import read_one_moment

        read_one_moment(session)
    rows, total = inventory.list_accounts(session, flt, page=page, page_size=page_size, sort=sort)
    counts = AccountStats(**inventory.stats(session)) if with_counts else None
    cutoff: datetime = stale_before()  # type: ignore[assignment]
    proxy_info = _proxy_info(session, rows)
    # One source of truth for "ready to sell": the readiness service, evaluated once for
    # the whole page (one price index, one capacity pass — never one query per row).
    ready_map = readiness.evaluate(session, rows)
    # Which of these an operator is already selling by hand — one query for the page, so the row
    # can tell "a run is offering this" from "you left this sale open".
    reserved = manual_sales.open_reservations_for(session, rows)
    # And which are mid-clear — queued or running — so fifty ticked rows say so themselves.
    from ...services import scrubbing

    clears = scrubbing.open_clears_for(session, rows)
    # What each sold account sold for. One grouped query for the page, like the two above —
    # never one per row. Newest first so an account sold twice (a re-sale after a return)
    # shows the sale that is current rather than whichever the database happened to return.
    sales_by_phone = _sales_for(session, rows)
    # And the held numbers a buyer received whose sign-out is still owed: they have no sale
    # yet, so without this the row had nothing to sign them out with (F1, 2026-11-18).
    owed = possession.owed_sign_outs(session, rows)
    refused = inventory.new_exit_refusals(session, rows)
    return AccountPage(
        counts=counts,
        items=[
            AccountSummary.from_account(
                a,
                stale_before=cutoff,
                proxy_health=proxy_info[a.proxy_id][0]
                if a.proxy_id and a.proxy_id in proxy_info
                else None,
                proxy_host=proxy_info[a.proxy_id][1]
                if a.proxy_id and a.proxy_id in proxy_info
                else None,
                proxy_provider=proxy_info[a.proxy_id][2]
                if a.proxy_id and a.proxy_id in proxy_info
                else None,
                ready=ready_map[a.id][0],
                blocker=ready_map[a.id][1],
                hand_sale_offer_id=reserved.get(a.phone),
                sale=sales_by_phone.get(a.phone),
                clearing=clears.get(a.phone),
                owed_sign_out=owed.get(a.phone),
                new_exit_refused=refused.get(a.phone),
            )
            for a in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/export.csv")
def export_accounts_csv(
    availability: Annotated[list[str] | None, Query()] = None,
    liveness: Annotated[list[str] | None, Query()] = None,
    disposition: Annotated[list[str] | None, Query()] = None,
    undispositioned: bool | None = None,
    #: The **2FA Waiting** tab: the cloud-password problem and its waiting room, one set.
    twofa_waiting: bool | None = None,
    #: Only the cloud-password-wall sessions (never signed in, unrecoverable — §240), so the
    #: operator can isolate them from the genuinely-revoked numbers they sit beside in Dead.
    twofa_wall: bool | None = None,
    twofa: Annotated[list[str] | None, Query()] = None,
    country: Annotated[list[str] | None, Query()] = None,
    q: str | None = None,
    stale: bool | None = None,
    has_2fa: bool | None = None,
    import_id: int | None = None,
    import_ids: Annotated[list[int] | None, Query()] = None,
    country_ambiguous: bool | None = None,
    proxy_health: Annotated[list[str] | None, Query()] = None,
    proxy_provider: Annotated[list[str] | None, Query()] = None,
    reg_outcome: Annotated[list[str] | None, Query()] = None,
    has_notes: bool | None = None,
    blocker: Annotated[list[str] | None, Query()] = None,
    sold_to: Annotated[list[str] | None, Query()] = None,
    sold_by: Annotated[list[str] | None, Query()] = None,
    sale_status: Annotated[list[str] | None, Query()] = None,
    sold_quoted: Annotated[list[str] | None, Query()] = None,
    sold_price: Annotated[list[str] | None, Query()] = None,
    sold_window: Annotated[list[str] | None, Query()] = None,
    worth: Annotated[list[str] | None, Query()] = None,
    imported_from: str | None = None,
    imported_to: str | None = None,
    registered_from: str | None = None,
    registered_to: str | None = None,
    sold_from: str | None = None,
    sold_until: str | None = None,
    ready: bool | None = None,
    sort: str = "-imported_at",
    reveal: bool = False,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
):
    """The current filter, as a spreadsheet. Phones masked unless asked otherwise.

    Nothing secret can appear here — the row model cannot carry it — and leading
    formula characters are escaped because the names came from a registrator, not us.
    """
    import csv
    import io

    from fastapi.responses import StreamingResponse

    flt = _filter(
        availability,
        liveness,
        country,
        q,
        stale,
        has_2fa,
        import_id,
        country_ambiguous,
        ready,
        disposition,
        undispositioned,
        twofa_waiting,
        twofa_wall,
        twofa,
        proxy_health,
        proxy_provider,
        reg_outcome,
        import_ids,
        has_notes,
        blocker,
        sold_to,
        sold_by,
        sale_status,
        imported_from,
        imported_to,
        registered_from,
        registered_to,
        sold_from,
        sold_until,
        sold_quoted=sold_quoted,
        sold_price=sold_price,
        sold_window=sold_window,
        worth=worth,
    )
    rows, _total = inventory.list_accounts(session, flt, page=1, page_size=200, sort=sort)
    # Everything matching, not one page: 200 is the API's page cap, so walk the pages.
    page = 2
    while len(rows) < _total:
        more, _ = inventory.list_accounts(session, flt, page=page, page_size=200, sort=sort)
        if not more:
            break
        rows.extend(more)
        page += 1

    health = _proxy_health(session)

    def safe(value: object) -> str:
        text = "" if value is None else str(value)
        return "'" + text if text[:1] in ("=", "+", "-", "@") else text

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "phone",
            "country",
            "country_name",
            "dial_code",
            "state",
            "disposition",
            "alive",
            "name",
            "username",
            "twofa",
            "verified_at",
            "verify_result",
            "proxy_health",
            "imported_at",
            "registered_at",
            # How the number became an account — `registered` · `adopted` · `2fa` · blank.
            # On the row since §213; a column the table shows and the export drops is a
            # spreadsheet that cannot answer a question the screen just taught the operator
            # to ask.
            "reg_outcome",
            "batch_id",
            # The table's own *Note*, *Buyer*, *Quoted*, *Paid* and *Sold*. In cents, as the
            # Sales page's file has them; empty for a number that is not sold.
            "note",
            "sold_to",
            "sold_at",
            "quoted_cents",
            "paid_cents",
        ]
    )
    names = dict(session.execute(select(Buyer.key, Buyer.display_name)).all())
    sales: dict[str, Any] = {}
    for start in range(0, len(rows), 500):
        sales.update(_sales_for(session, rows[start : start + 500]))
    for account in rows:
        sale = sales.get(account.phone)
        writer.writerow(
            [
                account.phone if reveal else mask(account.phone),
                (account.country_iso or "").upper(),
                country_name(account.country_iso) or "",
                safe(account.dial_code or ""),
                account.availability.value,
                account.disposition.value if account.disposition else "",
                account.liveness.value,
                safe(" ".join(p for p in (account.first_name, account.last_name) if p)),
                safe(account.username or ""),
                # A password stands either way; the wall says it can never be asked to go.
                ("wall" if account.twofa_wall else "set")
                if account.twofa_present or account.twofa_wall
                else "",
                account.last_verified_at.isoformat() if account.last_verified_at else "",
                account.verify_result or "",
                health.get(account.proxy_id, "") if account.proxy_id else "",
                account.imported_at.isoformat(),
                account.register_time.isoformat() if account.register_time else "",
                account.reg_outcome or "",
                batch_id(account.import_id) if account.import_id else "",
                safe(account.notes or ""),
                safe(names.get(sale.buyer_key, sale.buyer_key)) if sale else "",
                sale.sold_at.isoformat() if sale else "",
                (sale.quoted_price_cents if sale.quoted_price_cents is not None else "")
                if sale
                else "",
                # A price nobody stated is not a price of nothing.
                ("" if sale.price_source == "unstated" and not sale.net_cents else sale.net_cents)
                if sale
                else "",
            ]
        )
    # The mark at the start is how Excel knows that the file is UTF-8.
    return StreamingResponse(
        iter(["\ufeff" + buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": attachment("inventory.csv")},
    )


@router.get("/stats", response_model=AccountStats)
def account_stats(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> AccountStats:
    return AccountStats(**inventory.stats(session))


@router.get("/facets", response_model=AccountFacetsOut)
def account_facets(
    availability: Annotated[list[str] | None, Query()] = None,
    liveness: Annotated[list[str] | None, Query()] = None,
    disposition: Annotated[list[str] | None, Query()] = None,
    undispositioned: bool | None = None,
    twofa_waiting: bool | None = None,
    twofa_wall: bool | None = None,
    twofa: Annotated[list[str] | None, Query()] = None,
    country: Annotated[list[str] | None, Query()] = None,
    q: str | None = None,
    stale: bool | None = None,
    has_2fa: bool | None = None,
    import_id: int | None = None,
    import_ids: Annotated[list[int] | None, Query()] = None,
    country_ambiguous: bool | None = None,
    proxy_health: Annotated[list[str] | None, Query()] = None,
    proxy_provider: Annotated[list[str] | None, Query()] = None,
    reg_outcome: Annotated[list[str] | None, Query()] = None,
    has_notes: bool | None = None,
    blocker: Annotated[list[str] | None, Query()] = None,
    sold_to: Annotated[list[str] | None, Query()] = None,
    sold_by: Annotated[list[str] | None, Query()] = None,
    sale_status: Annotated[list[str] | None, Query()] = None,
    sold_quoted: Annotated[list[str] | None, Query()] = None,
    sold_price: Annotated[list[str] | None, Query()] = None,
    sold_window: Annotated[list[str] | None, Query()] = None,
    worth: Annotated[list[str] | None, Query()] = None,
    imported_from: str | None = None,
    imported_to: str | None = None,
    registered_from: str | None = None,
    registered_to: str | None = None,
    sold_from: str | None = None,
    sold_until: str | None = None,
    ready: bool | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> AccountFacetsOut:
    """Disjunctive facet counts for Inventory's multi-select filters."""
    flt = _filter(
        availability,
        liveness,
        country,
        q,
        stale,
        has_2fa,
        import_id,
        country_ambiguous,
        ready,
        disposition,
        undispositioned,
        twofa_waiting,
        twofa_wall,
        twofa,
        proxy_health,
        proxy_provider,
        reg_outcome,
        import_ids,
        has_notes,
        blocker,
        sold_to,
        sold_by,
        sale_status,
        imported_from,
        imported_to,
        registered_from,
        registered_to,
        sold_from,
        sold_until,
        sold_quoted=sold_quoted,
        sold_price=sold_price,
        sold_window=sold_window,
        worth=worth,
    )
    return AccountFacetsOut.model_validate(inventory.facets(session, flt))


@router.get("/readiness:summary", response_model=ReadinessSummaryOut)
def readiness_summary(
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ReadinessSummaryOut:
    """The whole inventory in one line, with each account counted against its first blocker."""
    summary = readiness.summarise(session)
    return ReadinessSummaryOut(
        total=summary.total,
        ready=summary.ready,
        in_flight=summary.in_flight,
        set_aside=summary.set_aside,
        blockers=summary.blockers,
        revenue_cents=summary.revenue_cents,
    )


@router.post(
    "/reproxy:unreachable",
    response_model=dict,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def reproxy_unreachable(
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Give every unreachable account a fresh exit — whatever page it is on.

    The header's *Fresh exit* used to hand the re-proxy the **rows in view**. A delivery whose
    unreachable accounts land together is the common case and that covered it, but an import
    spread over three pages needed a click per page, and the count on the button described one
    of them. This takes no phone list: the query *is* the set, so the button and the action
    cannot describe different accounts.

    A number already waiting for this is not queued twice — `enqueue` de-duplicates only on an
    idempotency key, and a key that lasts for ever would refuse the *next* honest attempt, so
    the guard is the pending queue rather than a key.
    """
    from ...domain.states import TaskState
    from ...infra.models import Task

    waiting = {
        str((task.payload or {}).get("phone") or "")
        for task in session.scalars(
            select(Task).where(
                Task.kind == "reproxy_and_verify",
                Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
            )
        )
    }
    # The set the header's count is taken over, and nothing else: no sold account, none
    # mid-offer, no row without credentials (§258).
    rows = list(session.scalars(select(Account).where(*inventory.fresh_exit_can_reach())))
    queued = 0
    for account in rows:
        if account.phone in waiting:
            continue
        enqueue(session, "reproxy_and_verify", {"phone": account.phone}, account_id=account.id)
        queued += 1
    audit.record(
        session,
        action="accounts.reproxy_unreachable",
        entity_type="account",
        after={"unreachable": len(rows), "queued": queued},
    )
    return {"action": "refresh_exit", "unreachable": len(rows), "queued": queued}


@router.get("/unreachable:proposal", response_model=UnreachableProposalOut)
def unreachable_proposal(
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> UnreachableProposalOut:
    """The accounts the retry ladder has not reached Telegram for in a week, with the evidence.

    One question where there used to be a click per account (§260): *these have not answered in
    seven days of retries — mark them dead?* Only accounts still in the pool; the ones
    already marked dead by hand are decided, and the ladder keeps asking Telegram about them.
    """
    from ...services import unreachable

    rows = unreachable.proposal(session)
    exits = {
        proxy.id: proxy
        for proxy in session.scalars(
            select(Proxy).where(Proxy.id.in_([a.proxy_id for a in rows if a.proxy_id]))
        )
    }
    return UnreachableProposalOut(
        days=unreachable.PROPOSE_AFTER.days,
        min_attempts=unreachable.PROPOSE_MIN_ATTEMPTS,
        accounts=[
            UnreachableAccountOut(
                phone=account.phone,
                phone_masked=mask(account.phone),
                country_iso=account.country_iso,
                country_name=country_name(account.country_iso),
                availability=str(account.availability),
                since=account.unreachable_since,
                attempts=account.unreachable_attempts,
                last_at=account.unreachable_last_at,
                exit=(
                    f"{exits[account.proxy_id].host}:{exits[account.proxy_id].port}"
                    if account.proxy_id in exits
                    else None
                ),
                exit_health=exits[account.proxy_id].health if account.proxy_id in exits else None,
            )
            for account in rows
        ],
    )


@router.post(
    "/unreachable:mark-dead",
    response_model=dict,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def unreachable_mark_dead(
    payload: MarkDeadRequest,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> dict:
    """The person's answer to the proposal. Each number is checked against the proposal again at
    the moment this is pressed, and one Telegram has answered since is skipped with the reason."""
    from ...services import unreachable

    return unreachable.mark_dead(session, payload.phones, actor=actor)


@router.get("/with-a-buyer:proposal", response_model=WithABuyerProposalOut)
def with_a_buyer_proposal(
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> WithABuyerProposalOut:
    """The numbers for sale that a buyer already has, and which buyer (**D263**). Read from the
    books: nothing is dialled and nothing is moved."""
    from ...services import with_a_buyer

    return WithABuyerProposalOut(
        accounts=[
            WithABuyerAccountOut(
                phone=found.account.phone,
                phone_masked=mask(found.account.phone),
                country_iso=found.account.country_iso,
                country_name=country_name(found.account.country_iso),
                buyer=found.held.buyer_name,
                at=found.held.at,
                why=found.held.words,
                evidence=with_a_buyer.evidence(found.held),
            )
            for found in with_a_buyer.proposal(session)
        ]
    )


@router.post(
    "/with-a-buyer:set-aside",
    response_model=WithABuyerAnswerOut,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def with_a_buyer_set_aside(
    payload: WithABuyerRequest,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> dict:
    """The buyer has these: set aside, as the import sets such a number aside (**D140**)."""
    from ...services import with_a_buyer

    return with_a_buyer.set_aside(session, payload.phones, actor=actor)


@router.post(
    "/with-a-buyer:keep",
    response_model=WithABuyerAnswerOut,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def with_a_buyer_keep(
    payload: WithABuyerKeep,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> dict:
    """The buyer does not have these: a person's word, kept on the trail. They stay for sale and
    are not asked about again until the books say something else than what was read. Refused for a
    number whose sale stands: no run offers it before that sale is marked refused."""
    from ...services import with_a_buyer

    shown = {row.phone: row.evidence for row in payload.accounts}
    return with_a_buyer.keep(session, shown, actor=actor)


@router.post(
    "/exits:providers",
    response_model=ExitProvidersOut,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def exit_providers(
    payload: ExitProvidersRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ExitProvidersOut:
    """*Change proxy → From a proxy account*, before it is pressed: each proxy account exits can
    be composed from — connected or not, usable or why not — and what moving this selection
    onto it would do. Writes nothing; the move itself is the bulk ``provider_exit``."""
    from ...services import provider_exits

    return ExitProvidersOut.model_validate(provider_exits.preview(session, payload.phones))


@router.get("/{phone}", response_model=AccountDetail)
def get_account(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> AccountDetail:
    account = inventory.get_account(session, phone)
    cutoff: datetime = stale_before()  # type: ignore[assignment]
    row = session.get(Proxy, account.proxy_id) if account.proxy_id else None
    held = manual_sales.open_reservation(session, account)
    from ...services import proxies, scrubbing

    # The drawer never carried the sale: the list joined it (§147) and the detail did not, so
    # opening a sold row showed a buyer-less, price-less account (§171).
    base = AccountSummary.from_account(
        account,
        stale_before=cutoff,
        proxy_health=row.health if row is not None else None,
        proxy_host=row.host if row is not None else None,
        proxy_provider=proxies.provider_of(row.host) if row is not None else None,
        hand_sale_offer_id=held.id if held is not None else None,
        sale=_sales_for(session, [account], any_state=True).get(account.phone),
        clearing=scrubbing.open_clears_for(session, [account]).get(account.phone),
        new_exit_refused=inventory.new_exit_refusals(session, [account]).get(account.phone),
    )
    proxy = (
        ProxyOut(
            id=row.id,
            kind=row.kind,
            host=row.host,
            port=row.port,
            has_credentials=bool(row.username or row.password_enc),
            health=row.health,
            provider=proxies.provider_of(row.host),
        )
        if row is not None
        else None
    )

    return AccountDetail(
        **base.model_dump(),
        telegram_user_id=account.telegram_user_id,
        api_id=account.api_id,
        api_hash_present=account.api_hash_enc is not None,
        device_fingerprint=account.device_fingerprint or {},
        has_photo=bool(account.has_photo),
        photo_at=account.photo_at,
        dialogs=account.dialogs or {},
        dialogs_at=account.dialogs_at,
        scrubbed_at=account.scrubbed_at,
        reg_provider=account.reg_provider,
        sidecar_country=account.sidecar_country,
        cost_cents=account.cost_cents,
        # `notes` arrives in `**base.model_dump()` now that the row model carries it for the
        # table's Note column — and `reg_outcome` does too since §213, for Inventory's
        # **Registered** column. Passing either again here is the same value twice, which
        # Python rejects outright — the good failure, caught the moment the field moved up.
        # Derived, not the stored column. `accounts.vault_path` is absolute and was written
        # by whichever machine imported the account -- on this installation all 226 rows still
        # name a path that does not exist here (§189). Nothing ever *opens* it; every real
        # file access goes through `vault.account_dir`. But a drawer showing a path the
        # operator cannot find is a small lie told confidently, so it says where the file
        # actually is.
        vault_path=str(Vault().account_dir(account.phone)),
        proxy=proxy,
        other_sessions_detail=list(account.other_sessions_detail or []),
        events=[AccountEventOut.model_validate(e) for e in account.events[:20]],
    )


@router.get("/{phone}/photo")
def account_photo(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> FileResponse:
    """The account's own profile photo, as Telegram had it at the last verification.

    404 is a real answer here and the drawer draws it: plenty of these accounts have no
    photo, and an operator needs to see the difference between "no picture" and "we have
    never looked".
    """
    account = inventory.get_account(session, phone)
    path = Vault().photo_path(account.phone)
    if not account.has_photo or not path.is_file():
        raise NotFoundError(f"{mask(phone)} has no stored profile photo.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/{phone}/files", response_model=AccountFilesOut)
def account_files(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> AccountFilesOut:
    """Everything the account's two files say, read from the vault at the moment you ask.

    The importer keeps the pair and maps part of it onto columns; this is the rest. A real
    sidecar here carries 37–46 keys and the row has a home for about half — the registrator's
    activation id, the SMS service, and the hand-written note explaining what is still owed
    on the account survive only in the file. The session half answers what no column records:
    which datacentre this credential belongs to, and whether its auth key is still whole.

    Read, never written, and no secret in the response (**I7**): `api_hash`, `twoFA` and the
    proxy password come back as a length, and the auth key not even as that. The one door to
    a value is ``POST /{phone}/reveal/{field}``, which writes an audit line.
    """
    account = inventory.get_account(session, phone)
    files = account_file_reader.read_files(account.phone)
    return AccountFilesOut.model_validate(files, from_attributes=True)


@router.post(
    "/{phone}/reveal/{field}",
    response_model=SecretOut,
    # A person holding the permission. A key is never given it and never let in here.
    dependencies=[Depends(require_permission("vault.reveal")), Depends(require_a_person)],
)
def reveal_secret(
    phone: str,
    field: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> SecretOut:
    """Hand back one stored secret, by name, and write down that it happened.

    The operator owns these credentials and the app runs on their own machine, so refusing
    to show them would be theatre. Making it a deliberate POST with an audit line is not:
    a secret that is never *asked* for is never sent, never logged by anything in between,
    and never sitting in a response the browser caches.
    """
    account = inventory.get_account(session, phone)
    stored = {"api_hash": account.api_hash_enc, "twofa_password": account.twofa_password_enc}
    if field not in stored:
        raise NotFoundError(f"There is no secret called {field!r} on an account.")
    blob = stored[field]
    if blob is None:
        raise NotFoundError(f"{mask(phone)} has no {field} stored.")
    aad_column = "twofa" if field == "twofa_password" else field
    try:
        value = secret_box.decrypt(blob, table="accounts", column=aad_column, row=account.phone)
    except Exception:
        if aad_column == field:
            raise
        value = secret_box.decrypt(blob, table="accounts", column=field, row=account.phone)
    if not value:
        raise NotFoundError(f"{mask(phone)} has no {field} stored.")
    audit.record(
        session,
        action="account.secret_revealed",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        after={"field": field},
    )
    return SecretOut(phone=account.phone, field=field, value=value.decode())


@router.patch(
    "/{phone}",
    response_model=AccountDetail,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def patch_account(
    phone: str,
    payload: AccountPatch,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> AccountDetail:
    account = inventory.get_account(session, phone)
    # *Sent as null* and *not sent at all* are different requests, and treating them the same
    # made a field un-clearable: `if payload.notes is not None` accepted every note and refused
    # every deletion, so an operator could write a note and never take it back. `model_fields_set`
    # is what Pydantic knows about the body that arrived, which is the question being asked.
    sent = payload.model_fields_set
    if "notes" in sent:
        # A save that says which note it was typed over keeps what the app has added since.
        # One that does not say (a program, an older page) replaces the note, as before.
        account.notes = (
            with_what_was_added(payload.notes, seen=payload.notes_seen, now=account.notes)
            if "notes_seen" in sent
            else payload.notes
        )
    if "held_reason" in sent:
        account.held_reason = payload.held_reason
    if "cost_cents" in sent:
        account.cost_cents = payload.cost_cents
    session.flush()
    return get_account(phone, session=session, _="operator")


@router.get("/{phone}/readiness", response_model=ReadinessOut)
def account_readiness(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ReadinessOut:
    """Could this account be sold right now — and if not, what is the first thing to fix?

    Six facts that already exist, gathered into one answer. Nothing is dialled: every check
    reads something an earlier step recorded.
    """
    account = inventory.get_account(session, phone)
    report = readiness.for_account(session, account)
    if (why := readiness.for_sale(account)) is not None:
        report.checks.insert(0, readiness.Check("for_sale", "For sale", False, why))
        report.best_buyer = report.best_price_cents = None
    blocker = report.blocker
    return ReadinessOut(
        phone_masked=mask(account.phone),
        ready=report.ready,
        blocker=blocker.key if blocker else None,
        best_buyer=report.best_buyer,
        best_price_cents=report.best_price_cents,
        checks=[
            ReadinessCheckOut(key=c.key, label=c.label, ok=c.ok, detail=c.detail)
            for c in report.checks
        ],
    )


@router.post(
    "/{phone}/verify",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def verify(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    """Queue a proof-of-sign-in. Never runs inside the request — it dials Telegram.

    Refused, in words, for a sold account and for a row with no credentials (§258): both used to
    be queued and then fail three times over into a dead task.
    """
    account = inventory.get_account(session, phone)
    inventory.refuse_dial(account)
    task = enqueue(
        session,
        "verify_account",
        {"phone": account.phone},
        account_id=account.id,
        idempotency_key=None,
    )
    return TaskOut.model_validate(task)


@router.post(
    "/{phone}/sessions/end",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("sell.run"))],
)
def end_other_sessions(
    phone: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> TaskOut:
    """Sign every other device out of this account, from its own connection (**D57**).

    Queued, never run inside the request: it dials Telegram. The task's result says how many
    devices were signed out, how many are left, and — when Telegram refused because our own
    session is under a day old — from when it will be allowed. Before a hand-over only; a
    sold account is refused.
    """
    task = manual_sales.end_other_sessions_now(session, phone, actor=actor)
    return TaskOut.model_validate(task)


@router.post(
    "/{phone}/exit",
    response_model=ExitOut,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def set_exit(
    phone: str,
    payload: ExitRequest,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> ExitOut:
    """Point this account at an exit the operator typed, and queue the proof.

    Every other path picks the exit *for* the operator — the sidecar's on import, a fresh
    kookeey session in the same country on *Try a fresh exit*, nothing at all once a pool is
    down. None of them can use the line a provider handed over five minutes ago, and that is
    the case a dead pool leaves an operator in.

    Nothing dials inside this request: the line is parsed and written, and a verification is
    queued, because a proved sign-in is the only thing that says an exit works for *this*
    account (**B3**). A malformed line is refused with the shape it should have had rather than
    written and discovered later by a run.

    Or one of the saved proxies, by id (*Connects → Proxy*): an exit the operator already typed,
    tested and kept for exactly this. Only a saved one — an id is not a way past that list.
    """
    from ...services import proxies as proxy_service

    account = inventory.get_account(session, phone)
    # Sold, mid-offer, or nothing to dial with — the same door as *Verify now* (§258).
    inventory.refuse_dial(account, new_exit=True)

    target = (
        proxy_service.saved_exit(session, payload.proxy_id)
        if payload.proxy_id is not None
        else proxy_service.parse_line(payload.line or "", kind=payload.kind)
    )
    row = proxy_service.assign_to_account(session, account, target, actor=actor)
    assert row is not None
    task = None
    if payload.verify:
        task = enqueue(
            session,
            "verify_account",
            {"phone": account.phone},
            account_id=account.id,
        )
    return ExitOut(
        phone=account.phone,
        proxy=ProxyOut(
            id=row.id,
            kind=row.kind,
            host=row.host,
            port=row.port,
            has_credentials=bool(row.username or row.password_enc),
            health=row.health,
            provider=proxy_service.provider_of(row.host),
        ),
        verify_task_id=task.id if task is not None else None,
        detail=(
            f"{row.kind} {row.host}:{row.port} — verifying now"
            if task is not None
            else f"{row.kind} {row.host}:{row.port}"
        ),
    )


@router.delete(
    "/{phone}/exit",
    response_model=ExitOut,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def clear_exit(
    phone: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> ExitOut:
    """Stop dialling this account through anything.

    A real thing to want — an exit that no longer exists is worse than none — and a dangerous
    one: without an exit nothing dials the account (**D99**), so it is not checked, not read a
    login code for and not sold until it has another. Nothing is verified afterwards, on purpose.
    """
    from ...services import proxies as proxy_service

    account = inventory.get_account(session, phone)
    if account.availability is Availability.SOLD:
        raise ConflictError(
            "That account is sold — there is nothing left to dial.", code="account.sold"
        )
    if account.availability is Availability.OFFERED:
        raise ConflictError(
            "That account is being offered to a buyer right now; its exit stays as it is until "
            "the offer ends.",
            code="account.offered",
        )
    proxy_service.assign_to_account(session, account, None, actor=actor)
    return ExitOut(
        phone=account.phone,
        proxy=None,
        verify_task_id=None,
        detail="no exit — nothing dials this account until it has one",
    )


@router.post(
    "/{phone}/scrub",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def scrub(
    phone: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> TaskOut:
    """*Clear all data*: strip the account back to what a fresh signup looks like.

    Photos, last name, bio, username, contacts, drafts, chat history, block list and every
    other device — gone **at Telegram**, irreversibly. The first name stays (Telegram refuses
    an empty one) and so does 2FA (removing a cloud password needs the password, **R2**).

    **It is not a sign-out.** The credential is untouched, the account stays signed in and
    stays exactly as sellable as it was; a sale still goes through the hand-sale drawer and
    settlement's one and only door (**B7**, **I3**). Queued, because it dials Telegram; the
    task's result names every step and what it did.
    """
    from ...services import scrubbing

    return TaskOut.model_validate(scrubbing.queue(session, phone, actor=actor))


@router.post(
    "/{phone}/cloud-password/reset",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def reset_cloud_password(
    phone: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> TaskOut:
    """Ask Telegram to remove the account's cloud password (**D59**). Queued: it dials.

    The first answer starts Telegram's seven-day timer and parks the account as *Waiting*
    with the date; the hourly sweep asks again on the day, and Telegram's *ok* puts it back
    sellable and re-verified. Refused for a sold account, or one with no password.
    """
    from ...services import cloud_password

    return TaskOut.model_validate(cloud_password.request_reset(session, phone, actor=actor))


@router.post(
    "/{phone}/cloud-password/remove",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def remove_cloud_password(
    phone: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> TaskOut:
    """Remove a standing cloud password immediately using the password held here (todo §29).

    Queued because it dials Telegram. On success the account is re-verified; if Telegram rejects
    the held password, it is cleared and falls back to the seven-day reset.
    """
    from ...services import cloud_password

    return TaskOut.model_validate(cloud_password.request_removal(session, phone, actor=actor))


@router.post(
    "/recovery/2fa/batches/preview",
    response_model=TwofaRecoveryBatchOut,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def preview_twofa_recovery_batch(
    payload: TwofaRecoveryBatchPreviewRequest,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> TwofaRecoveryBatchOut:
    """Preview at most 500 explicitly selected accounts; queues no Telegram work."""
    from ...services import twofa_recovery

    return TwofaRecoveryBatchOut.model_validate(
        twofa_recovery.preview(session, payload.phones, actor=actor)
    )


@router.post(
    "/recovery/2fa/batches/{batch_id}/confirm",
    response_model=TwofaRecoveryBatchOut,
    status_code=202,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def confirm_twofa_recovery_batch(
    batch_id: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> TwofaRecoveryBatchOut:
    """Recheck every preview row and enqueue eligible resets exactly once."""
    from ...services import twofa_recovery

    return TwofaRecoveryBatchOut.model_validate(
        twofa_recovery.confirm(session, batch_id, actor=actor)
    )


@router.get(
    "/recovery/2fa/batches/{batch_id}",
    response_model=TwofaRecoveryBatchOut,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def get_twofa_recovery_batch(
    batch_id: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> TwofaRecoveryBatchOut:
    """Read a preview or refresh-safe progress for the operator who created it."""
    from ...services import twofa_recovery

    return TwofaRecoveryBatchOut.model_validate(
        twofa_recovery.get_batch(session, batch_id, actor=actor)
    )


@router.post(
    "/{phone}/cloud-password/cancel",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def cancel_cloud_password_reset(
    phone: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> TaskOut:
    """Withdraw a pending reset. The account goes back to *locked* (it still has a password)."""
    from ...services import cloud_password

    return TaskOut.model_validate(cloud_password.request_cancel(session, phone, actor=actor))


@router.post(
    "/{phone}/login-code",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("sell.run"))],
)
def login_code(
    phone: str,
    payload: LoginCodeRequest | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    """Read the login code Telegram sends to this account while a buyer signs in.

    The manual-sale handover. It dials as the account, so it is a task; the UI polls it
    and shows the code once. Read-only — this path has no verb that signs anything out.
    """
    account = inventory.get_account(session, phone)
    if account.availability is Availability.SOLD:
        raise ConflictError("That account is sold; its session is gone.")
    inventory.refuse_a_buyers_number(account)
    inventory.refuse_undialable(account)
    task = enqueue(
        session,
        "read_login_code",
        {
            "phone": account.phone,
            "timeout_s": payload.timeout_s if payload else None,
            # When it was asked, so the reader can refuse a code that was already there.
            **({"since": time.time()} if payload and payload.fresh_only else {}),
        },
        account_id=account.id,
    )
    # Asking for the code *is* the operator saying the buyer has asked for it — the drawer's
    # button reads "The buyer asked — get the code", and nothing else in the manual path knows
    # that fact. Recorded on the reservation, so a reload comes back to step 2 instead of step 1.
    # Nothing is inferred beyond the click itself: no receipt, no "code sent", no stage the
    # operator has not actually reached.
    #
    # Only when the hand sale asked, though. The row drawer and TG Lab read codes too, and
    # a read from either used to advance an open hand sale to *the buyer asked for the code*
    # — which also ends the watch on the buyer's chat — when nothing had been seen.
    if payload is not None and payload.hand_sale:
        manual_sales.note_code_requested(session, account)
    return TaskOut.model_validate(task)


@router.get("/{phone}/manual-sale", response_model=ManualSaleReservationOut | None)
def manual_sale_state(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ManualSaleReservationOut | None:
    """Where this account's open hand sale has got to — the drawer's poll.

    `stage` is what moves without anybody clicking: `watch_hand_sale` reads the buyer's own
    chat every few seconds while a sale is open and advances it to `otp_requested` the moment
    the bot asks. Being a plain read, it also answers after a refresh, after the drawer was
    closed and reopened, and after a backend restart — the state is on the offer row, not in
    the page.
    """
    found = manual_sales.state(session, phone)
    return ManualSaleReservationOut(**found) if found else None


@router.post(
    "/{phone}/manual-sale/start",
    response_model=ManualSaleReservationOut,
    dependencies=[Depends(pc_only("Selling")), Depends(require_permission("sell.run"))],
)
def start_manual_sale(
    phone: str,
    payload: ManualSalePreviewRequest,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> ManualSaleReservationOut:
    """Reserve this account for a hand-sale, and say where that sale has got to.

    The workflow used to live entirely in the browser: nothing on the server knew a sale was
    under way, so a reload lost it, two tabs raced, and a run could pick the account up
    mid-sale. This is the reservation — idempotent, so a reload or a second tab resumes the
    same sale rather than starting another.
    """
    return ManualSaleReservationOut(
        **manual_sales.start(session, phone, payload.buyer, actor=actor)
    )


@router.post(
    "/{phone}/manual-sale/handed-over",
    response_model=ManualSaleReservationOut,
    dependencies=[Depends(pc_only("Selling")), Depends(require_permission("sell.run"))],
)
def manual_sale_handed_over(
    phone: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> ManualSaleReservationOut:
    """The number has gone to the buyer — start watching that chat for the code request.

    Sent when the operator copies the number, which is the moment the sale actually begins.
    Watching used to start when the *drawer opened*: a poll every eight seconds against a buyer
    who had been sent nothing, and a half-hour deadline counted from the wrong end. Idempotent —
    a second click, a reload and a second tab all join the one watch.
    """
    return ManualSaleReservationOut(**manual_sales.note_handed_over(session, phone, actor=actor))


@router.post(
    "/{phone}/manual-sale/cancel",
    response_model=ManualSaleCancelOut,
    dependencies=[Depends(require_permission("sell.run"))],
)
def cancel_manual_sale(
    phone: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> ManualSaleCancelOut:
    """Give a reserved account back, unsold. Nothing was dialled and nothing was promised."""
    return ManualSaleCancelOut(**manual_sales.cancel(session, phone, actor=actor))


@router.post(
    "/{phone}/login-code/reveal",
    response_model=SecretOut,
    # A login code is the account for the next minute. `sell.run` alone let a key ask for one.
    dependencies=[Depends(require_permission("sell.run")), Depends(require_a_person)],
)
def reveal_login_code(
    phone: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> SecretOut:
    """Hand over the login code the reader is holding — **once** — and write down that it happened.

    The code is never persisted. The reader leaves it in memory for a few minutes
    (`services/login_codes`) and this takes it, evicting it on the way out, so a second call finds
    nothing and a leaked database contains no codes at all. The same shape as
    ``POST /{phone}/reveal/{field}``: a deliberate POST with an audit line, never a field on a GET
    that some proxy or browser might keep.

    404 when there is nothing held — the reader has not finished, the code aged out, or it has
    already been revealed. All three mean *ask the buyer to send another*.
    """
    account = inventory.get_account(session, phone)
    code = login_codes.take(account.phone)
    if not code:
        raise NotFoundError(
            f"No login code is being held for {mask(phone)}. Read one, or ask the buyer to send "
            "another — a code is shown once and expires within minutes."
        )
    audit.record(
        session,
        action="account.login_code_revealed",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        # That it was revealed, never what it was.
        after={"digits": len(code)},
    )
    return SecretOut(phone=account.phone, field="login_code", value=code)


@router.post(
    "/{phone}/manual-sale/preview",
    response_model=ManualSalePreviewOut,
    dependencies=[Depends(pc_only("Selling")), Depends(require_permission("sell.run"))],
)
def manual_sale_preview(
    phone: str,
    payload: ManualSalePreviewRequest,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> ManualSalePreviewOut:
    """What recording a hand-sale would do, and — if a person asks — the token for the
    sign-out. A program's key is shown the preview without one (review §7 item 6)."""
    return ManualSalePreviewOut(
        **manual_sales.preview(
            session,
            phone,
            payload.buyer,
            sign_out=payload.sign_out and principal.kind != "key",
        )
    )


@router.post(
    "/{phone}/manual-sale",
    response_model=ManualSaleOut,
    status_code=201,
    dependencies=[Depends(pc_only("Selling")), Depends(require_permission("sell.run"))],
)
def manual_sale(
    phone: str,
    payload: ManualSaleRequest,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> ManualSaleOut:
    """Record a sale made by hand. The books get a row; the account becomes sold.

    Signing out is optional and goes through settlement — the same token, archive and
    single ``log_out`` call site as an automated run. **The sign-out is a person's**: it
    ends our session on the number for good, so a program records the sale and leaves the
    sign-out to someone signed in (review §7 item 6).
    """
    if payload.sign_out and principal.kind == "key":
        raise ApprovalRequired(
            "Signing a sold account out ends our session on it for good, so a person has "
            "to ask for it. Record the sale without the sign-out; someone signed in does "
            "the rest from the app."
        )
    result = manual_sales.record(
        session,
        phone,
        buyer_key=payload.buyer,
        price_cents=payload.price_cents,
        quoted_price_cents=payload.quoted_price_cents,
        note=payload.note,
        sign_out=payload.sign_out,
        confirm_token=payload.confirm_token,
        offer_id=payload.offer_id,
    )
    return ManualSaleOut(**result)


@router.post(
    "/{phone}/conversation-scan",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def start_conversation_scan(
    phone: str,
    payload: ConversationScanRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    """Queue a conversation-classification scan for one account.

    A scan runs in the worker — never inside this request. A second request while a scan is
    pending/running gets a 409 rather than a second task.
    """
    account = inventory.get_account(session, phone)
    scan = conversations.create_scan(session, account.id)
    task = enqueue(
        session,
        "conversation_scan",
        {"scan_id": scan.id, "store_details": payload.store_details},
        account_id=account.id,
    )
    audit.record(
        session,
        action="conversation_scan.requested",
        entity_type="conversation_scan",
        entity_id=scan.id,
        after={"phone_masked": mask(account.phone), "store_details": payload.store_details},
    )
    return TaskOut.model_validate(task)


@router.post(
    "/{phone}/conversation-scan/cancel",
    response_model=ConversationScanCancelOut,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def cancel_conversation_scan(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ConversationScanCancelOut:
    """Soft-cancel the account's active scan: its queued task never runs, the row closes.

    A worker already mid-scan is not interrupted — it finishes the current call, and the
    row is still closed because its result is no longer wanted. Already-stored rows are
    kept; cancellation never deletes data.
    """
    account = inventory.get_account(session, phone)
    scan, task_id = conversations.cancel_scan(session, account.id)
    audit.record(
        session,
        action="conversation_scan.cancelled",
        entity_type="conversation_scan",
        entity_id=scan.id,
        after={"phone_masked": mask(account.phone), "task_id": task_id},
    )
    return ConversationScanCancelOut(scan_id=scan.id, task_id=task_id, status=scan.status.value)


@router.get("/{phone}/conversation-scan", response_model=ConversationScanOut)
def latest_conversation_scan(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ConversationScanOut:
    account = inventory.get_account(session, phone)
    scan = conversations.latest_scan(session, account.id)
    if scan is None:
        raise NotFoundError(f"No conversation scan for {mask(account.phone)} yet.")
    return ConversationScanOut.model_validate(scan)


@router.get("/{phone}/conversations", response_model=list[AccountConversationOut])
def account_conversations(
    phone: str,
    scan_id: int | None = None,
    limit: int = Query(200, ge=1, le=500),
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[AccountConversationOut]:
    account = inventory.get_account(session, phone)
    rows = conversations.list_conversations(session, account.id, scan_id=scan_id, limit=limit)
    return [AccountConversationOut.model_validate(row) for row in rows]


@router.get("/{phone}/conversations/export.csv")
def export_conversations_csv(
    phone: str,
    scan_id: int | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Response:
    """The classified conversations, as a spreadsheet — metadata only, never content. Every
    row of the latest scan (or of ``scan_id``), through the same builder the connected
    accounts use."""

    from ...infra.db import utcnow
    from ...services import conversation_export as export_service

    account = inventory.get_account(session, phone)
    rows = conversations.all_conversations(session, account_id=account.id, scan_id=scan_id)
    scan = session.get(ConversationScan, rows[0].scan_id) if rows else None
    context = export_service.ExportContext(
        phone=phone,
        generated_at=utcnow(),
        scan_id=scan.id if scan is not None else None,
        scanned_at=(scan.finished_at or scan.started_at) if scan is not None else None,
    )
    body, media_type = export_service.render(rows, context, "csv")
    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Content-Disposition": attachment(f"conversations-{phone}.csv"),
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/{phone}/conversation-scan/rescan",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def rescan_conversations(
    phone: str,
    payload: ConversationScanRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    """A fresh, deliberate scan — the same 409 applies if one is already running."""
    account = inventory.get_account(session, phone)
    scan = conversations.create_scan(session, account.id)
    task = enqueue(
        session,
        "conversation_scan",
        {"scan_id": scan.id, "store_details": payload.store_details},
        account_id=account.id,
    )
    audit.record(
        session,
        action="conversation_scan.rescan",
        entity_type="conversation_scan",
        entity_id=scan.id,
        after={"phone_masked": mask(account.phone), "store_details": payload.store_details},
    )
    return TaskOut.model_validate(task)


@router.post(
    "/bulk", response_model=dict, dependencies=[Depends(require_permission("inventory.write"))]
)
def bulk(
    payload: BulkAction,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
    principal: Principal = Depends(require_principal),
) -> dict:
    if payload.action in {"verify", "refresh_exit"}:
        # `refresh_exit`, for an unreachable account: give it a fresh kookeey exit (a new IP in
        # its own country) and re-verify. A proved sign-in promotes it to `sellable` on its own.
        #
        # A row that cannot be dialled is a skip with its reason, as every other bulk action
        # reports one (§258) — these two used to queue whatever they were handed, and a sold or
        # credential-less row came back three failed attempts later as a dead task.
        kind = "verify_account" if payload.action == "verify" else "reproxy_and_verify"
        queued, skipped = [], []
        for phone in payload.phones:
            try:
                account = inventory.get_account(session, phone)
                inventory.refuse_dial(account, new_exit=payload.action == "refresh_exit")
            except Exception as exc:  # a refused number must not abort the batch
                skipped.append({"phone": phone, "reason": str(exc)})
                continue
            enqueue(session, kind, {"phone": account.phone}, account_id=account.id)
            queued.append(phone)
        return {"action": payload.action, "changed": len(queued), "skipped": skipped}

    if payload.action in {"set_exit", "end_sessions", "scrub"}:
        return _console_actions(session, payload, actor=actor, principal=principal)

    if payload.action == "provider_exit":
        # Each account its *own* exit from the chosen proxy account, in its own country — one
        # task per account, because each one probes and proves through the network
        # (`services/provider_exits.py`). A provider that cannot be used refuses the request.
        from ...services import provider_exits

        assert payload.provider is not None  # the schema requires it for this action
        return provider_exits.queue(session, payload.phones, payload.provider, actor=actor)

    if payload.action == "reset_2fa":
        from ...services import cloud_password

        queued, skipped = [], []
        for phone in payload.phones:
            try:
                cloud_password.request_reset(session, phone, actor=actor)
                queued.append(phone)
            except Exception as exc:
                skipped.append({"phone": phone, "reason": str(exc)})
        return {"action": "reset_2fa", "changed": len(queued), "skipped": skipped}

    if payload.action == "recover_frozen":
        from ...services import account_recovery

        queued, skipped = [], []
        for phone in payload.phones:
            try:
                account_recovery.queue_frozen_recheck(session, phone, actor=actor)
                queued.append(phone)
            except Exception as exc:
                skipped.append({"phone": phone, "reason": str(exc)})
        return {"action": "recover_frozen", "changed": len(queued), "skipped": skipped}

    from ...domain.states import AccountDisposition

    # The six fates set an account aside with a recorded disposition; the standing three
    # move availability with no fate. `release` clears both, which is what makes a fate
    # reversible — including `waiting`, which is the one that is *expected* to be released.
    fate = {
        "frozen": AccountDisposition.FROZEN,
        "banned": AccountDisposition.BANNED,
        "dead": AccountDisposition.DEAD,
        "deleted": AccountDisposition.DELETED,
        "waiting": AccountDisposition.WAITING,
        "duplicate": AccountDisposition.DUPLICATE,
    }.get(payload.action)
    if fate is not None:
        target = Availability.QUARANTINED
    else:
        target = {
            "hold": Availability.HELD,
            "release": Availability.SELLABLE,
            "quarantine": Availability.QUARANTINED,
        }[payload.action]

    # Two questions before a number moves (`bugs.md`, 2026-11-18). Is a sale still using it —
    # a run mid-conversation, or a hand-sale whose drawer ends it with a fate? And, for a
    # release: may a buyer be signed in to it? A release puts the number back on sale, so for
    # a number with an open offer it waits for a person's word (`buyer_does_not_have_it`),
    # which the trail keeps. *Waiting* is a release with a date, so it is asked the same
    # (2026-12-26, **D98**). Both are asked before anything is written, like every other
    # refusal here, so one refused row never poisons the transaction the rest share.
    ends_a_hand_sale = fate is not None or payload.action == "quarantine"
    waits = fate is AccountDisposition.WAITING
    changed, skipped = 0, []
    for phone in payload.phones:
        try:
            account = inventory.get_account(session, phone)
            why = possession.in_a_sale(session, account, ends_a_hand_sale=ends_a_hand_sale)
            if why is not None:
                raise ConflictError(why, code=possession.IN_A_SALE)
            standing = (
                possession.a_buyer_may_have(session, account)
                if waits or payload.action == "release"
                else None
            )
            if standing is not None and not payload.buyer_does_not_have_it:
                raise possession.refuse_a_release(session, account, standing, waits=waits)
            inventory.set_availability(
                session,
                account,
                target,
                reason=payload.reason,
                disposition=fate,
                until=payload.until if fate is AccountDisposition.WAITING else None,
            )
            if standing is not None:
                possession.released_from_a_buyer(session, account, standing, actor=actor)
            changed += 1
        except AppError as exc:  # a refused row must not abort the batch; its code says why
            # …and, for a release a person has to answer, who may have the number and the
            # offer that says so: the screen asks by name (`bulkAnswer.releaseQuestion`).
            named = {key: exc.details[key] for key in ("buyer", "offer_id") if key in exc.details}
            skipped.append({"phone": phone, "reason": str(exc), "code": exc.code, **named})
        except Exception as exc:  # a bad row must not abort the batch
            skipped.append({"phone": phone, "reason": str(exc)})
    return {"action": payload.action, "changed": changed, "skipped": skipped}


def _console_actions(
    session: Session, payload: BulkAction, *, actor: str, principal: Principal
) -> dict:
    """Three of the registrator console's four per-account buttons, over a selection.

    *Change proxy*, *Sign out other devices* and *Clear all data* each existed for one account
    — in the drawer's Actions tab and on the row's ``…`` menu — and each was a menu per number
    when the operator had already ticked twelve. Nothing new happens here: every phone goes
    through the **same service the single-account route calls**, so the guards, the audit line
    and the queued task are the ones already tested, and this loop only decides what a batch
    does when one number refuses.

    **It refuses that one and keeps going.** A sold account is not ours to clear, an `offered`
    one is mid-conversation with a buyer, a number may not be here at all — and none of those
    is a reason to abandon the other eleven. The refusal comes back named, in the service's own
    words, under ``skipped``; the screen shows the first of them. Every refusal is raised
    *before* anything is written, so the transaction the survivors share is never poisoned by
    one that failed.

    The console's fourth button, *Sign out*, is deliberately absent: here a sign-out **is** the
    sale and settlement is its one door (**B7**, **I3**), so a bulk form of it would be a button
    that destroys twelve credentials on one click.
    """

    # `end_sessions` dials Telegram on the operator's behalf and its own route is gated on
    # `sell.run`, while this one is gated on `inventory.write`. Doing it to twelve accounts at
    # once must not be the cheaper way in, so the stricter key is asked for by hand.
    if payload.action == "end_sessions" and not principal.allows("sell.run"):
        from ...services import permissions

        raise ForbiddenError(
            "Your role cannot do this. It needs: "
            f"{permissions.BY_KEY['sell.run'].label}. Ask an owner for the permission."
        )

    # Parsed once, before a single account is touched: a malformed line is a bad request, not
    # the same skip reported twelve times. A saved proxy is looked up once for the same reason.
    value = None
    if payload.action == "set_exit":
        from ...services import proxies as proxy_service

        value = (
            proxy_service.saved_exit(session, payload.proxy_id)
            if payload.proxy_id is not None
            else proxy_service.parse_line(payload.line or "", kind=payload.kind)
        )

    changed, skipped = 0, []
    for phone in payload.phones:
        try:
            if payload.action == "scrub":
                from ...services import scrubbing

                scrubbing.queue(session, phone, actor=actor)
            elif payload.action == "end_sessions":
                manual_sales.end_other_sessions_now(session, phone, actor=actor)
            else:
                from ...services import proxies as proxy_service

                account = inventory.get_account(session, phone)
                inventory.refuse_dial(account, new_exit=True)
                proxy_service.assign_to_account(session, account, value, actor=actor)
                enqueue(
                    session,
                    "verify_account",
                    {"phone": account.phone},
                    account_id=account.id,
                )
            changed += 1
        except Exception as exc:  # a refused number must not abort the batch
            skipped.append({"phone": phone, "reason": str(exc)})
    return {"action": payload.action, "changed": changed, "skipped": skipped}
