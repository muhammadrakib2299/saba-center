"""An in-memory mini-app buyer, so the price pass can be tested without dialling anybody.

The same bargain `telegram/fake.py` makes: the rules that decide what a country is worth, and
whether a buyer's door is open, are exercised exhaustively here; the HTTP module is proved by
the operator's first real pass and nothing else.

The shapes it answers with are the ones read from the live buyer on 2026-09-09, including the
awkward ones — a country whose required prefix is narrower than its dial code, and one flagged
`high_freeze_risk` — because those are the rows that break a caller.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from .gateway import (
    AWAITING_PHONE_CODE,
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


def sample_orders() -> list[Order]:
    """A handful of real rows, kept because each one is awkward in its own way."""
    return [
        Order(
            uuid="o-ve",
            country_iso="ve",
            country_name="Venezuela",
            dial_code="+58",
            required_prefix="+58",
            price_cents=120,
            capacity=9545,
            verification_seconds=86400,
        ),
        Order(
            uuid="o-ua",
            country_iso="ua",
            country_name="Ukraine",
            dial_code="+380",
            required_prefix="+380",
            price_cents=130,
            capacity=894,
            verification_seconds=86400,
            # The only country flagged on 2026-09-09 — **[Q15]** as a boolean.
            high_freeze_risk=True,
        ),
        Order(
            uuid="o-kz",
            country_iso="kz",
            country_name="Kazakhstan",
            dial_code="+7",
            # Listed under +7, accepts only +77.
            required_prefix="+77",
            price_cents=95,
            capacity=4915,
            verification_seconds=86400,
        ),
        Order(
            uuid="o-mg",
            country_iso="mg",
            country_name="Madagascar",
            dial_code="+261",
            required_prefix="+261",
            price_cents=20,
            capacity=53612,
            # Not the flat 24 h the buyer was seeded with.
            verification_seconds=120000,
        ),
    ]


@dataclass
class FakeMiniApp:
    """The buyer's state. A test mutates this, then runs the pass."""

    orders: list[Order] = field(default_factory=sample_orders)
    membership: Membership = field(
        default_factory=lambda: Membership(
            is_member=True,
            channels=(Channel(channel_id=3962208686, url="t.me/+x", is_member=True, title="News"),),
        )
    )
    account: Account = field(
        default_factory=lambda: Account(
            level=0,
            points=8.0,
            permissions=Permissions(add_account=True, request_payment=True),
            limits=Limits(min_payment_cents=100, fee_percentage=0.0, payment_methods=("usdt",)),
        )
    )
    books: Books = field(
        default_factory=lambda: Books(
            accounts_total=12,
            accepted=11,
            rejected=1,
            acceptance_rate=91.67,
            open_orders=364,
            remaining_capacity=6_162_309,
            average_approve_delay_seconds=86400,
            income_all_time_cents=1100,
            withdrawn_cents=1100,
        )
    )
    page_size: int = 50
    """Paged like the real one, so a caller that ignores the cursor is caught here."""

    reject_init_data: bool = False
    """Set to prove the caller mints a fresh blob rather than retrying a stale one."""

    # ---- the sell half -----------------------------------------------------
    #: What `send-code` answers, when a test has not set its own. Built per call from
    #: the fields below, so the default flow works without any scripting.
    sell_price_cents: int = 120
    sell_verification_seconds: int = 86400
    sell_high_freeze_risk: bool = False
    sell_code_length: int = 5
    sell_session_expires_in: int = 300

    #: Overrides. ``None`` means *synthesise the default*, which keeps the happy path
    #: one line of set-up in a test.
    send_code_reply: SellSession | None = None
    sign_in_reply: SellSession | None = None
    check_password_reply: SellSession | None = None
    resend_code_reply: SellSession | None = None
    session_reply: SellSession | None = None

    #: The buyer's own `error_code` to refuse with, when set.
    send_code_error: str | None = None
    sign_in_error: str | None = None
    check_password_error: str | None = None

    #: The last sell session the fake produced — sign-in and check-password complete it.
    last_sell_session: SellSession | None = None
    sell_calls: list[tuple[str, str]] = field(default_factory=list)
    """One tuple per sell verb: ``(verb, "phone|submit|idem…")``, so a test can assert
    the number went over E.164 and the idempotency key changed between calls."""

    calls: list[tuple[str, str]] = field(default_factory=list)
    opened: int = 0
    token_expires_in: int = 300
    """What the real buyer answers `authenticate` with — the run keeps one session for this
    long, less its margin, before signing in again (`MiniAppSessionCache`)."""


class FakeMiniAppSession:
    def __init__(self, app: FakeMiniApp) -> None:
        self._app = app
        self.closed = 0
        self.expires_in = app.token_expires_in

    async def membership(self) -> Membership:
        self._app.calls.append(("membership", ""))
        return self._app.membership

    async def account(self) -> Account:
        self._app.calls.append(("account", ""))
        return self._app.account

    async def orders(self) -> list[Order]:
        self._app.calls.append(("orders", ""))
        return list(self._app.orders)

    async def books(self) -> Books:
        self._app.calls.append(("books", ""))
        return self._app.books

    # ---- the sell half -----------------------------------------------------

    def _record(self, verb: str, *parts: str) -> str:
        key = "|".join(parts)
        self._app.sell_calls.append((verb, key))
        return key

    def _raise_if(self, error_code: str | None) -> None:
        if error_code:
            raise MiniAppError(f"The buyer's app answered {error_code}.", error_code=error_code)

    def _default_send_code(self, phone_number: str, submit_type: str) -> SellSession:
        session = SellSession(
            session_uuid=f"fake-sell-{len(self._app.sell_calls)}",
            awaiting=AWAITING_PHONE_CODE,
            code_type="SentCodeTypeSms",
            code_length=self._app.sell_code_length,
            session_expires_in=self._app.sell_session_expires_in,
            phone_number=phone_number,
            submit_type=submit_type,
            price_cents=self._app.sell_price_cents,
            verification_seconds=self._app.sell_verification_seconds,
            high_freeze_risk=self._app.sell_high_freeze_risk,
        )
        self._app.last_sell_session = session
        return session

    def _completed(self, session: SellSession) -> SellSession:
        """The terminal state: empty `awaiting`, the account has been added."""
        return replace(session, awaiting="")

    async def send_code(
        self, *, phone_number: str, submit_type: str, idempotency_key: str
    ) -> SellSession:
        self._record("send_code", phone_number, submit_type, idempotency_key[:8])
        self._raise_if(self._app.send_code_error)
        reply = self._app.send_code_reply or self._default_send_code(phone_number, submit_type)
        self._app.last_sell_session = reply
        return reply

    async def sell_session(self, session_uuid: str) -> SellSession:
        self._record("session", session_uuid)
        if self._app.session_reply is not None:
            return self._app.session_reply
        if self._app.last_sell_session is not None:
            return self._app.last_sell_session
        return SellSession(session_uuid=session_uuid, awaiting="")

    async def sign_in(
        self,
        session_uuid: str,
        *,
        phone_code: str,
        password: str | None,
        idempotency_key: str,
    ) -> SellSession:
        self._record("sign_in", session_uuid, idempotency_key[:8])
        self._raise_if(self._app.sign_in_error)
        base = self._app.last_sell_session or SellSession(session_uuid=session_uuid)
        reply = self._app.sign_in_reply or self._completed(base)
        self._app.last_sell_session = reply
        return reply

    async def check_password(
        self, session_uuid: str, *, password: str, idempotency_key: str
    ) -> SellSession:
        self._record("check_password", session_uuid, idempotency_key[:8])
        self._raise_if(self._app.check_password_error)
        base = self._app.last_sell_session or SellSession(session_uuid=session_uuid)
        reply = self._app.check_password_reply or self._completed(base)
        self._app.last_sell_session = reply
        return reply

    async def resend_code(self, session_uuid: str, *, idempotency_key: str) -> SellSession:
        self._record("resend_code", session_uuid, idempotency_key[:8])
        base = self._app.last_sell_session or SellSession(
            session_uuid=session_uuid, awaiting=AWAITING_PHONE_CODE
        )
        reply = self._app.resend_code_reply or replace(base, awaiting=AWAITING_PHONE_CODE)
        self._app.last_sell_session = reply
        return reply

    async def close(self) -> None:
        self.closed += 1
        self._app.calls.append(("close", ""))


class FakeMiniAppGateway:
    def __init__(self, app: FakeMiniApp | None = None) -> None:
        self.app = app or FakeMiniApp()

    async def open(self, *, init_data: str, base_url: str = "") -> FakeMiniAppSession:
        self.app.calls.append(("open", init_data[:8]))
        if self.app.reject_init_data or not init_data:
            raise MiniAppAuthError(
                "The buyer's app wants a fresh sign-in.", error_code="invalid_init_data"
            )
        self.app.opened += 1
        return FakeMiniAppSession(self.app)
