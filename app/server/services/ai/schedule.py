"""The brief on a schedule (**D221**, AI-05): at the hour the owner set, once a day, written by the
default provider and put in the bell of everyone who may use AI.

Asked every ten minutes by the `ai_brief` job; it does nothing on a PC, without an hour set,
before the hour, once today's brief is written, or without a key. A failure is logged and tried
again at the next tick -- at most a few times a day, since each is a real call.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ...config import get_settings
from ...domain.errors import AppError
from ...infra.db import session_scope, utcnow
from ...infra.logging import get_logger
from . import store
from .providers import PROVIDERS

log = get_logger("ai.schedule")

#: Tries a day before the schedule gives up until tomorrow.
MAX_TRIES = 3
_tries: dict[str, int] = {}


def due(brief_at: str | None, made_day: str | None, now: datetime) -> bool:
    """Whether the day's brief should be written now: an hour is set, it has passed today (UTC),
    and today's is not written yet."""
    if not brief_at:
        return False
    try:
        hour, minute = (int(part) for part in brief_at.split(":", 1))
    except ValueError:
        return False
    if made_day == now.date().isoformat():
        return False
    return (now.hour, now.minute) >= (hour, minute)


def scheduled_brief(now: datetime | None = None) -> dict[str, Any]:
    if not get_settings().server_mode:
        return {"made": False, "reason": "not a server"}
    current = now or utcnow()
    with session_scope() as session:
        config = store.config(session)
        kept = store.brief(session) or {}
        has_key = any(store.record(session, name) is not None for name in PROVIDERS)
    if not has_key:
        return {"made": False, "reason": "no key"}
    if not due(config.brief_at, kept.get("day"), current):
        return {"made": False, "reason": "not due"}
    day = current.date().isoformat()
    if _tries.get(day, 0) >= MAX_TRIES:
        return {"made": False, "reason": "gave up for today"}
    _tries[day] = _tries.get(day, 0) + 1
    from .assistant import make_brief

    try:
        made = make_brief(None)
    except AppError as error:
        log.warning("ai.brief_failed", code=error.code)
        return {"made": False, "reason": error.code}
    return {"made": True, "day": made["day"], "provider": made["provider"]}
