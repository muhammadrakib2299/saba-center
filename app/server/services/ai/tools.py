"""The lookups the assistant may make (**D221**): this app's own reads, as the screens make them.

**Read-only, and with the asker's permissions.** Every tool is a read a screen already makes --
the dashboard's numbers, the stock, the sales summary, the prices, the runs, the imports, one
account, the bell, the sellers, the activity log, the fleet -- called here in-process with the
same function the route calls. A tool whose screen needs a permission (`audit.read`,
`hub.read`) asks for it of the person asking, and says no in one sentence. Nothing here changes
anything, and there is no tool that could: an action is a button a person presses.

**Nothing secret leaves.** Every answer is cleaned before it is given to the model: a key that
names a secret (the log's own list: `api_hash`, `password`, `login_code`, …) is dropped with its
value, a phone number is masked as the log masks it (`90537…445`), an email address keeps only
its first letter and its domain. Then it is cut to size -- a long list to its first items, a
long answer to its first characters -- and said so.

**Records are data.** A note or a buyer's name that reads like an order is text in a JSON value,
and the system prompt says what that means (`assistant.SYSTEM`).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from ...infra.db import utcnow
from ...infra.logging import SECRET_KEYS, get_logger
from ..auth import Principal
from .providers import ToolSpec

log = get_logger("ai.tools")

#: One answer's size, as JSON text. A model reads about four characters a token.
MAX_ANSWER_CHARS = 8_000
#: A list longer than this is cut to it, and says how long it was.
MAX_LIST = 20

_SECRET = {key.lower() for key in SECRET_KEYS} | {"key", "token", "secret", "cookie", "session"}
_PHONE = re.compile(r"(?<!\d)\+?(\d{5})(\d{2,7})(\d{3})(?!\d)")
_EMAIL = re.compile(r"\b([A-Za-z0-9])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


class ToolRefused(Exception):
    """A lookup the person asking may not make, or asked wrongly: said to the model in a
    sentence it can pass on."""


def _mask(text: str) -> str:
    text = _PHONE.sub(lambda m: f"{m.group(1)}…{m.group(3)}", text)
    return _EMAIL.sub(lambda m: f"{m.group(1)}…@{m.group(2)}", text)


def clean(value: Any) -> Any:
    """``value`` with every secret dropped, every number and address masked, and every long list
    cut -- what may be given to a model."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if str(key).lower() in _SECRET:
                continue
            cleaned[str(key)] = clean(item)
        return cleaned
    if isinstance(value, list | tuple):
        items = [clean(item) for item in value[:MAX_LIST]]
        if len(value) > MAX_LIST:
            items.append({"note": f"{len(value) - MAX_LIST} more not shown"})
        return items
    if isinstance(value, str):
        return _mask(value)
    return value


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list | tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return value


def as_answer(value: Any) -> str:
    """The cleaned value as the JSON text a model reads, never longer than it may be."""
    text = json.dumps(clean(_jsonable(value)), ensure_ascii=False, default=str)
    if len(text) > MAX_ANSWER_CHARS:
        text = text[: MAX_ANSWER_CHARS - 60] + ' …[cut here: ask for less, or more narrowly]"'
    return text


def _int(args: dict[str, Any], name: str, default: int, low: int, high: int) -> int:
    raw = args.get(name, default)
    try:
        number = int(raw)
    except (TypeError, ValueError):
        raise ToolRefused(f"{name} must be a whole number.") from None
    return max(low, min(high, number))


def _text(args: dict[str, Any], name: str, *, limit: int = 64) -> str | None:
    raw = args.get(name)
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ToolRefused(f"{name} must be text.")
    return raw.strip()[:limit] or None


@dataclass(frozen=True, slots=True)
class Tool:
    spec: ToolSpec
    #: What the person asking must hold, beyond `ai.use`; None is any signed-in person, as the
    #: screen that makes the same read.
    permission: str | None
    run: Callable[[Session, Principal, dict[str, Any]], Any]


def _schema(properties: dict[str, Any] | None = None, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": properties or {},
        "required": required or [],
        "additionalProperties": False,
    }


# ------------------------------------------------------------------ the reads


def _overview(session: Session, _: Principal, args: dict[str, Any]) -> Any:
    from .. import reporting

    return reporting.dashboard(session, tz_offset_minutes=0, seller="")


def _stock(session: Session, _: Principal, args: dict[str, Any]) -> Any:
    from .. import inventory

    return inventory.stats(session)


def _sales(session: Session, _: Principal, args: dict[str, Any]) -> Any:
    from ...api.routes import sales

    days = _int(args, "days", 7, 1, 365)
    start = (utcnow() - timedelta(days=days)).isoformat()
    return {
        "days": days,
        "summary": sales.summary(from_=start, to=None, seller=None, session=session, _="ai"),
    }


def _prices(session: Session, _: Principal, args: dict[str, Any]) -> Any:
    from ...api.routes import selling

    country = _text(args, "country", limit=2)
    return selling.best_prices(
        country=country.upper() if country else None, max_age_hours=24, session=session, _="ai"
    )


def _price_changes(session: Session, _: Principal, args: dict[str, Any]) -> Any:
    from ...api.routes import selling

    return selling.price_changes(hours=_int(args, "hours", 24, 1, 168), session=session, _="ai")


def _runs(session: Session, _: Principal, args: dict[str, Any]) -> Any:
    from ...api.routes import selling

    return selling.list_runs(limit=_int(args, "limit", 10, 1, 25), session=session, _="ai")


def _imports(session: Session, _: Principal, args: dict[str, Any]) -> Any:
    from ...api.routes import imports

    return imports.list_imports(limit=_int(args, "limit", 10, 1, 25), session=session, _="ai")


def _account(session: Session, _: Principal, args: dict[str, Any]) -> Any:
    from ...api.routes import accounts
    from ...domain.errors import NotFoundError

    phone = _text(args, "phone", limit=24) or ""
    digits = re.sub(r"\D", "", phone)
    # A masked number (`90537…445`) is not a number: it would find the wrong account or none.
    if re.search(r"[^\d+\-\s()]", phone) or len(digits) < 8:
        raise ToolRefused("Give the account's full number, digits only.")
    try:
        return accounts.get_account(digits, session=session, _="ai")
    except NotFoundError:
        raise ToolRefused("There is no account with that number in stock.") from None


def _attention(session: Session, _: Principal, args: dict[str, Any]) -> Any:
    from ...api.routes import ops

    return ops.list_notifications(session=session, _="ai")


def _sellers(session: Session, _: Principal, args: dict[str, Any]) -> Any:
    from ...api.routes import sellers

    return sellers.list_sellers(session=session, _="ai")


def _activity(session: Session, _: Principal, args: dict[str, Any]) -> Any:
    from ...api.routes import ops

    return ops.audit_log(
        entity=None,
        action=_text(args, "action", limit=48),
        actor=None,
        q=_text(args, "search", limit=64),
        from_=None,
        to=None,
        page=1,
        page_size=_int(args, "limit", 20, 1, 50),
        session=session,
        _="ai",
    )


def _fleet(session: Session, principal: Principal, args: dict[str, Any]) -> Any:
    from ...infra import hub_staff

    if not hub_staff.connected():
        raise ToolRefused("The hub is not connected to this site.")
    person = f"user:{principal.user_id}" if principal.user_id is not None else principal.kind
    return hub_staff.read("overview", person=person)


TOOLS: tuple[Tool, ...] = (
    Tool(
        ToolSpec(
            "overview",
            "The dashboard's numbers: stock by state, sales and money today and over the week, "
            "runs, buyers, what needs attention. Start here for any question about how things "
            "are going.",
            _schema(),
        ),
        None,
        _overview,
    ),
    Tool(
        ToolSpec(
            "stock",
            "How many accounts are in stock, by state (sellable, held, quarantined, sold, …) "
            "and by country.",
            _schema(),
        ),
        None,
        _stock,
    ),
    Tool(
        ToolSpec(
            "sales_summary",
            "Sales and money over the last N days: counts, gross, net, refused, by buyer and by "
            "country, and day by day.",
            _schema({"days": {"type": "integer", "minimum": 1, "maximum": 365}}),
        ),
        None,
        _sales,
    ),
    Tool(
        ToolSpec(
            "best_prices",
            "The best price each buyer pays now, per country (two-letter code, optional), from "
            "prices read in the last day.",
            _schema({"country": {"type": "string", "minLength": 2, "maxLength": 2}}),
        ),
        None,
        _prices,
    ),
    Tool(
        ToolSpec(
            "price_changes",
            "How buyers' prices moved over the last N hours.",
            _schema({"hours": {"type": "integer", "minimum": 1, "maximum": 168}}),
        ),
        None,
        _price_changes,
    ),
    Tool(
        ToolSpec(
            "recent_runs",
            "The latest selling runs: when, for which buyer and country, how many sold, refused "
            "or failed, and why one stopped.",
            _schema({"limit": {"type": "integer", "minimum": 1, "maximum": 25}}),
        ),
        None,
        _runs,
    ),
    Tool(
        ToolSpec(
            "imports",
            "The latest imports of account files: how many came in, were accepted, were "
            "duplicates or were refused, and why.",
            _schema({"limit": {"type": "integer", "minimum": 1, "maximum": 25}}),
        ),
        None,
        _imports,
    ),
    Tool(
        ToolSpec(
            "account",
            "One account in stock by its full phone number (digits): its state, country, "
            "history, sales and what holds it.",
            _schema({"phone": {"type": "string", "minLength": 7, "maxLength": 24}}, ["phone"]),
        ),
        None,
        _account,
    ),
    Tool(
        ToolSpec(
            "needs_attention",
            "What the bell says now: the notices that want a person.",
            _schema(),
        ),
        None,
        _attention,
    ),
    Tool(
        ToolSpec(
            "sellers",
            "The Telegram accounts the app sells from: connected or not, their health and "
            "last check.",
            _schema(),
        ),
        None,
        _sellers,
    ),
    Tool(
        ToolSpec(
            "activity_log",
            "The audit trail, newest first: who did what, when. Filter by an action's start "
            "(`sale.`, `account.`) or a word.",
            _schema(
                {
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                    "action": {"type": "string", "maxLength": 48},
                    "search": {"type": "string", "maxLength": 64},
                }
            ),
        ),
        "audit.read",
        _activity,
    ),
    Tool(
        ToolSpec(
            "fleet",
            "The desktop apps connected to the hub: installations, who is online, the event "
            "log in numbers.",
            _schema(),
        ),
        "hub.read",
        _fleet,
    ),
)

BY_NAME: dict[str, Tool] = {tool.spec.name: tool for tool in TOOLS}


def offered(principal: Principal) -> list[Tool]:
    """The tools the person asking may have the model use: a tool whose screen they could not
    open is not offered at all."""
    return [tool for tool in TOOLS if tool.permission is None or principal.allows(tool.permission)]


def call(
    session: Session, principal: Principal, name: str, args: dict[str, Any]
) -> tuple[str, bool]:
    """One lookup, as the model asked for it: its cleaned answer, and whether it worked out."""
    tool = BY_NAME.get(name)
    if tool is None:
        return json.dumps({"error": f"There is no lookup called {name}."}), False
    if tool.permission is not None and not principal.allows(tool.permission):
        return json.dumps({"error": "The person asking may not see that."}), False
    try:
        return as_answer(tool.run(session, principal, dict(args))), True
    except ToolRefused as refused:
        return json.dumps({"error": str(refused)}), False
    except Exception as error:
        from ...domain.errors import AppError

        if isinstance(error, AppError):
            return json.dumps({"error": _mask(error.message)[:300]}), False
        log.warning("ai.tool_broke", tool=name, error=type(error).__name__)
        return json.dumps({"error": "That lookup failed here."}), False


def live_pulse(session: Session, principal: Principal) -> str:
    """Compact <5ms read-only snapshot of live stock, today's sales, and active runs.

    Attached to interactive questions so simple status queries finish in one LLM round-trip.
    """
    try:
        from sqlalchemy import func, select

        from ...domain.states import OfferState, RunState
        from ...infra.models import Account, Sale, SellRun

        stock_rows = session.execute(
            select(Account.availability, func.count(Account.id)).group_by(Account.availability)
        ).all()
        stock = {str(getattr(av, "value", av)): int(cnt) for av, cnt in stock_rows if cnt}

        day_start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        sold_today, rev_cents = session.execute(
            select(func.count(Sale.id), func.coalesce(func.sum(Sale.price_cents), 0)).where(
                Sale.sold_at >= day_start,
                Sale.rejected_at.is_(None),
            )
        ).one()

        active_states = (RunState.QUEUED, RunState.RUNNING, RunState.PAUSED, RunState.STOPPING)
        live_runs = session.execute(
            select(SellRun.id, SellRun.buyer_key, SellRun.state, SellRun.candidate_count)
            .where(SellRun.state.in_(active_states))
            .order_by(SellRun.id.desc())
            .limit(5)
        ).all()
        pulse: dict[str, Any] = {
            "stock": stock,
            "today": {"sales": int(sold_today or 0), "revenue_cents": int(rev_cents or 0)},
            "live_runs": [
                {
                    "id": r_id,
                    "buyer": buyer,
                    "state": str(getattr(st, "value", st)),
                    "candidates": int(cand or 0),
                }
                for r_id, buyer, st, cand in live_runs
            ],
        }
        # Only expose pending review count when non-zero; safe & cheap single count.
        from ...infra.models import Offer

        attention = (
            session.scalar(
                select(func.count(Offer.id)).where(Offer.state == OfferState.NEEDS_ATTENTION)
            )
            or 0
        )
        if attention:
            pulse["offers_needing_attention"] = int(attention)
        return json.dumps(clean(pulse), ensure_ascii=False, separators=(",", ":"))
    except Exception:
        return ""
