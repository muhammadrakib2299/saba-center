"""The only module in the project that dials a buyer over HTTP.

Everything here was read from the buyer's own app on 2026-09-09 and is written down in
`docs/capture/newone-miniapp.md`. Nothing is guessed: where the observation stopped, this
module stops too.

**No buyer HTTP API existed when D25 was written** — *"Selling and prices come from Telegram
only"* — and that is still true of the three chat buyers. This is the exception D20 named in
advance: a mini-app buyer whose backend is now observed rather than guessed. It reaches the
network through `httpx` with an explicit timeout and TLS verification on, and it is only ever
handed a credential the caller minted seconds earlier.
"""

from __future__ import annotations

import httpx

from ...domain.money import bare_to_cents
from ...infra.logging import get_logger
from .gateway import (
    Account,
    Books,
    Channel,
    Limits,
    Membership,
    MiniAppAuthError,
    MiniAppError,
    Order,
    Permissions,
    SellSession,
)

log = get_logger(__name__)

#: NewOne Receiver's backend, read out of its own bundle — the only non-Telegram host in it.
#: The front end is `newonereceiver.netlify.app`; this is what that page talks to.
DEFAULT_BASE_URL = "https://numbernewone.com/api/v2"

#: Long enough for a page of the order book, short enough that a hung buyer cannot hold a
#: worker. The whole book is four pages.
TIMEOUT_S = 20.0

#: The order book is 195 rows at 50 a page. Twelve is room to grow and a stop against a
#: cursor that never terminates — which is exactly what `page=` does on this API.
MAX_PAGES = 12


def _money_cents(value: object) -> int:
    """Their money arrives as a bare decimal string — ``"11"``, ``"0"``, ``"11.50"``.

    `bare_to_cents`, not `to_cents`: the latter refuses a number with no currency mark on
    purpose, because in a *chat message* a bare number is as likely to be a count as a price.
    In a JSON field named `available_balance` it is money, and the caller is the one that
    knows that. Reading it with the wrong one turned $11 of income into $0.00 — caught by
    the test rather than by a screen, which is the whole point of having one.
    """
    if isinstance(value, int | float | str) and not isinstance(value, bool):
        return bare_to_cents(value) or 0
    return 0


class HttpMiniAppSession:
    """One authenticated conversation, over one client.

    The access token lives on this object and nowhere else. It is never logged, never
    returned and never written down: the caller holds the session for the length of one pass
    and closes it.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        token: str,
        token_type: str,
        expires_in: int | None = None,
    ) -> None:
        self._client = client
        self._auth = f"{token_type or 'Bearer'} {token}"
        self.expires_in = expires_in
        """How long the buyer said the token is good for, in seconds — the one fact about it
        that may be kept (`MiniAppSessionCache` reopens before it runs out). Never the token."""

    async def _get(self, path: str) -> dict:
        try:
            response = await self._client.get(path, headers={"Authorization": self._auth})
        except httpx.HTTPError as exc:
            raise MiniAppError(f"The buyer's app did not answer: {exc}") from exc
        return _unwrap(response)

    async def _post(self, path: str, body: dict, *, idempotency_key: str) -> dict:
        """A mutating call. The buyer enforces **B6** on the `Idempotency-Key` header.

        Read out of the buyer's own bundle: every POST/PUT/PATCH/DELETE carries a
        client-generated UUID under `Idempotency-Key` (the `auth`, `quotes` and `events`
        routes excepted). A number submitted twice under two keys is answered
        `idempotency_key_reused`, and `idempotency_in_progress` carries a `Retry-After`.
        """
        headers = {"Authorization": self._auth}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        try:
            response = await self._client.post(path, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise MiniAppError(f"The buyer's app did not answer: {exc}") from exc
        return _unwrap(response)

    async def send_code(
        self, *, phone_number: str, submit_type: str, idempotency_key: str
    ) -> SellSession:
        body = await self._post(
            "/telegram/send-code",
            {"phone_number": phone_number, "submit_type": submit_type},
            idempotency_key=idempotency_key,
        )
        return _sell_session(body)

    async def sell_session(self, session_uuid: str) -> SellSession:
        return _sell_session(await self._get(f"/telegram/{session_uuid}"))

    async def sign_in(
        self,
        session_uuid: str,
        *,
        phone_code: str,
        password: str | None,
        idempotency_key: str,
    ) -> SellSession:
        body: dict = {"phone_code": phone_code}
        if password:
            body["password"] = password
        return _sell_session(
            await self._post(
                f"/telegram/{session_uuid}/sign-in", body, idempotency_key=idempotency_key
            )
        )

    async def check_password(
        self, session_uuid: str, *, password: str, idempotency_key: str
    ) -> SellSession:
        return _sell_session(
            await self._post(
                f"/telegram/{session_uuid}/check-password",
                {"password": password},
                idempotency_key=idempotency_key,
            )
        )

    async def resend_code(self, session_uuid: str, *, idempotency_key: str) -> SellSession:
        return _sell_session(
            await self._post(
                f"/telegram/{session_uuid}/resend-code", {}, idempotency_key=idempotency_key
            )
        )

    async def membership(self) -> Membership:
        body = await self._get("/membership")
        channels = tuple(
            Channel(
                channel_id=int(row.get("channel_id") or 0),
                url=str(row.get("channel_url") or ""),
                is_member=bool(row.get("is_member")),
                title=str(row.get("title") or ""),
            )
            for row in (body.get("channels") or [])
        )
        return Membership(is_member=bool(body.get("is_member")), channels=channels)

    async def account(self) -> Account:
        body = await self._get("/me")
        level = body.get("level") or {}
        limits = body.get("limits") or {}
        perms = body.get("permissions") or {}
        raw_level = level.get("level")
        return Account(
            # `level` is null at Level 0 — which is a level, not an absence, so it is read
            # as 0 rather than left as None and printed as "unknown".
            level=int(raw_level) if raw_level is not None else 0,
            points=float(level.get("points") or 0),
            joined_at=str(body.get("joined_at") or ""),
            permissions=Permissions(
                add_account=bool(perms.get("add_account")),
                register_account=bool(perms.get("register_account")),
                request_payment=bool(perms.get("request_payment")),
                invite_user=bool(perms.get("invite_user")),
                use_private_config=bool(perms.get("use_private_config")),
            ),
            limits=Limits(
                min_payment_cents=_money_cents(limits.get("min_payment_amount")),
                max_payment_cents=_money_cents(limits.get("max_payment_amount")),
                fee_percentage=(
                    float(limits["payment_fee_percentage"])
                    if limits.get("payment_fee_percentage") is not None
                    else None
                ),
                payment_delay_minutes=(
                    int(limits["payment_delay_minutes"])
                    if limits.get("payment_delay_minutes") is not None
                    else None
                ),
                email_cooldown_hours=(
                    int(limits["email_cooldown_hours"])
                    if limits.get("email_cooldown_hours") is not None
                    else None
                ),
                payment_methods=tuple(str(m) for m in (limits.get("active_payment_methods") or [])),
            ),
        )

    async def orders(self) -> list[Order]:
        orders: list[Order] = []
        seen: set[str] = set()
        path = "/orders"
        for _ in range(MAX_PAGES):
            body = await self._get(path)
            fresh = 0
            for row in body.get("results") or []:
                order = _order(row)
                if order is None or order.uuid in seen:
                    continue
                seen.add(order.uuid)
                orders.append(order)
                fresh += 1
            cursor = body.get("next_page")
            # Stop on a cursor that returns nothing new as well as on one that is absent.
            # `page=` is accepted by this API and silently answers page one for ever; the
            # first attempt at this read collected 1,500 rows that were thirty copies of the
            # same fifty. A page that adds nothing is that bug, whatever the cursor says.
            if not cursor or not fresh:
                break
            # Appended raw, not through `params=`. The cursor arrives already
            # percent-encoded (`Pg%3D%3D`), and encoding it again sends `%25` and lands back
            # on page one.
            path = f"/orders?cursor={cursor}"
        return orders

    async def books(self) -> Books:
        body = await self._get("/dashboard")
        accounts = body.get("accounts") or {}
        orders = body.get("orders") or {}
        payments = body.get("payments") or {}
        return Books(
            accounts_total=int(accounts.get("total") or 0),
            accepted=int(accounts.get("accepted") or 0),
            rejected=int(accounts.get("rejected") or 0),
            pending=int(accounts.get("pending") or 0),
            acceptance_rate=float(accounts.get("acceptance_rate") or 0),
            submitted_today=int(accounts.get("submitted_today") or 0),
            submitted_this_week=int(accounts.get("submitted_this_week") or 0),
            submitted_this_month=int(accounts.get("submitted_this_month") or 0),
            open_orders=int(orders.get("open_orders") or 0),
            remaining_capacity=int(orders.get("total_remaining_capacity") or 0),
            average_approve_delay_seconds=int(orders.get("average_approve_delay_seconds") or 0),
            available_balance_cents=_money_cents(payments.get("available_balance")),
            pending_balance_cents=_money_cents(payments.get("pending_balance")),
            income_today_cents=_money_cents(payments.get("income_today")),
            income_this_week_cents=_money_cents(payments.get("income_this_week")),
            income_this_month_cents=_money_cents(payments.get("income_this_month")),
            income_all_time_cents=_money_cents(payments.get("income_all_time")),
            withdrawn_cents=_money_cents(payments.get("withdrawn_balance")),
        )

    async def close(self) -> None:
        await self._client.aclose()


class HttpMiniAppGateway:
    async def open(self, *, init_data: str, base_url: str = "") -> HttpMiniAppSession:
        if not init_data:
            raise MiniAppError(
                "No sign-in blob for the buyer's app. It is minted per run from your "
                "connected account and never stored.",
                code="miniapp.no_init_data",
            )
        client = httpx.AsyncClient(base_url=base_url or DEFAULT_BASE_URL, timeout=TIMEOUT_S)
        try:
            response = await client.post("/auth/twa/authenticate", json={"init_data": init_data})
            body = _unwrap(response)
        except httpx.HTTPError as exc:
            await client.aclose()
            raise MiniAppError(f"The buyer's app did not answer: {exc}") from exc
        except BaseException:
            await client.aclose()
            raise
        token = str(body.get("access_token") or "")
        if not token:
            await client.aclose()
            raise MiniAppAuthError("The buyer's app returned no token.")
        # `expires_in` is logged; the token never is.
        log.info("miniapp.authenticated", expires_in=body.get("expires_in"))
        try:
            expires_in: int | None = int(body.get("expires_in"))
        except (TypeError, ValueError):
            expires_in = None
        return HttpMiniAppSession(
            client, token, str(body.get("token_type") or "Bearer"), expires_in=expires_in
        )


def _sell_session(body: dict) -> SellSession:
    """One sell-flow response, whatever the verb was. All of them share this shape."""

    def _int(value: object) -> int | None:
        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):  # pragma: no cover - a wrong type is a bad read
            return None

    def _cents(value: object) -> int | None:
        if value is None:
            return None
        return _money_cents(value)

    return SellSession(
        session_uuid=str(body.get("session_uuid") or ""),
        awaiting=str(body.get("awaiting") or ""),
        code_type=str(body.get("code_type") or ""),
        next_code_type=str(body.get("next_code_type") or "") or None,
        code_length=_int(body.get("code_length")),
        code_timeout=_int(body.get("code_timeout")),
        session_expires_in=_int(body.get("session_expires_in")),
        phone_number=str(body.get("phone_number") or ""),
        country_code=str(body.get("country_code") or ""),
        submit_type=str(body.get("submit_type") or ""),
        price_cents=_cents(body.get("price")),
        verification_seconds=_int(body.get("verification_delay_seconds")),
        high_freeze_risk=bool(body.get("high_freeze_risk")),
        email=str(body.get("email") or ""),
        email_pattern=str(body.get("email_pattern") or ""),
        email_code_length=_int(body.get("email_code_length")),
        auto_email_available=bool(body.get("auto_email_available")),
        auto_email_price_cents=_cents(body.get("auto_email_price")),
        auto_email_timeout_seconds=_int(body.get("auto_email_timeout_seconds")),
    )


def _order(row: dict) -> Order | None:
    """One order row, or ``None`` when it is missing what a price needs.

    A row without a country or a price is not a quote, and **B29** says a bad read never
    overwrites a good price — so it is dropped here rather than upserted as a zero.
    """
    iso = str(row.get("country_code") or "").strip().lower()
    # A price with no currency mark beside it, for the same reason as the balances above —
    # and read as `None` rather than `0` when it is absent, so the row is dropped instead of
    # written down as free.
    raw_price = row.get("price")
    price_cents = bare_to_cents(raw_price) if raw_price is not None else None
    if not iso or price_cents is None:
        return None
    dial = str(row.get("phone_code") or "").strip()
    return Order(
        uuid=str(row.get("uuid") or ""),
        country_iso=iso,
        country_name=str(row.get("country_name") or ""),
        dial_code=dial,
        required_prefix=str(row.get("require_phone_prefix") or dial).strip(),
        price_cents=price_cents,
        capacity=int(row.get("capacity") or 0),
        verification_seconds=int(row.get("verification_delay_seconds") or 0),
        high_freeze_risk=bool(row.get("high_freeze_risk")),
        requires_not_limited=bool(row.get("require_not_limited")),
        requires_not_old=bool(row.get("require_not_old")),
        requires_not_used=bool(row.get("require_not_used")),
        points=float(row.get("points") or 0),
        pinned=bool(row.get("pinned")),
    )


def _unwrap(response: httpx.Response) -> dict:
    """The body, or the buyer's own error raised as one of ours.

    Their envelope is ``{error_code, message, data}`` and `error_code` is the stable half —
    so it is carried through rather than flattened into prose a classifier cannot match.
    """
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    error_code = str(body.get("error_code") or "")
    if response.status_code == 401 or error_code in _AUTH_CODES:
        raise MiniAppAuthError(
            str(body.get("message") or "The buyer's app wants a fresh sign-in."),
            error_code=error_code or "invalid_access_token",
        )
    if response.status_code >= 400 or error_code:
        raise MiniAppError(
            str(body.get("message") or f"The buyer's app answered {response.status_code}."),
            error_code=error_code,
        )
    return body


#: Their words for *authenticate again*, from the bundle. Kept as a set because the difference
#: between "sign in again" and "this account may not do that" decides whether a pass retries.
_AUTH_CODES = frozenset({"invalid_access_token", "expired_access_token", "invalid_init_data"})
