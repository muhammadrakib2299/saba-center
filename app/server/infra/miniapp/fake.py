"""An in-memory mini-app buyer, so the price pass can be tested without dialling anybody.

The same bargain `telegram/fake.py` makes: the rules that decide what a country is worth, and
whether a buyer's door is open, are exercised exhaustively here; the HTTP module is proved by
the operator's first real pass and nothing else.

The shapes it answers with are the ones read from the live buyer on 2026-09-09, including the
awkward ones — a country whose required prefix is narrower than its dial code, and one flagged
`high_freeze_risk` — because those are the rows that break a caller.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .gateway import (
    Account,
    Books,
    Channel,
    Limits,
    Membership,
    MiniAppAuthError,
    Order,
    Permissions,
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

    calls: list[tuple[str, str]] = field(default_factory=list)
    opened: int = 0


class FakeMiniAppSession:
    def __init__(self, app: FakeMiniApp) -> None:
        self._app = app
        self.closed = 0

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
