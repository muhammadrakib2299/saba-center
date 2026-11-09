"""Structured logging with a scrubber.

Logs here carry phone numbers, buyer text and file paths. One processor enforces I7 in
a single place: known secret keys are dropped, phones are masked. A log line that leaks
a credential is as bad as an API response that does.
"""

from __future__ import annotations

import contextlib
import logging
import logging.handlers
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog

from ..config import Settings, get_settings

SECRET_KEYS = {
    "api_hash",
    "app_hash",
    "auth_key",
    "auth_key_hex",
    "twofa",
    "twoFA",
    "twofa_password",
    "password",
    "passphrase",
    "proxy_password",
    "api_key",
    "init_data",
    # The login-code keys by their own names. A bare ``code`` was here, and it matched the
    # *error* code on every ``api.app_error`` line — so the log read ``code: «redacted»``
    # about a 401 and said which failure it was to nobody. No log line has ever carried a
    # login code under any key (D44 keeps it out of the transcript, the task result and the
    # audit trail); these are the names one would arrive under if it ever did.
    "login_code",
    "otp_code",
    "twofa_code",
    "recovery_code",
    "otp",
    "session_string",
    "dek",
}

_PHONE_RE = re.compile(r"\b(\d{5})(\d{2,7})(\d{3})\b")


def _mask_phones(text: str) -> str:
    return _PHONE_RE.sub(lambda m: f"{m.group(1)}…{m.group(3)}", text)


def scrub(_logger: Any, _name: str, event_dict: dict) -> dict:
    for key in list(event_dict):
        if key.lower() in {k.lower() for k in SECRET_KEYS}:
            event_dict[key] = "«redacted»"
        elif isinstance(event_dict[key], str):
            event_dict[key] = _mask_phones(event_dict[key])
    return event_dict


#: How large a log file grows before it is rolled over, and how many rolls are kept.
#:
#: **Neither file was rotated at all** until §226. On the operator's machine `app.jsonl` had
#: reached 6.5 MB and `run.logs` 6.4 MB in eight days, both unbounded — a slow disk-exhaustion
#: outage, and a grep that gets worse every day on the one file an incident is read from.
#:
#: 32 MB × 5 is about six weeks of this installation's volume, which comfortably outlives the
#: fortnight of backups beside it: a log is only useful if it reaches back further than the
#: oldest database you might restore.
LOG_MAX_BYTES = 32 * 1024 * 1024
LOG_BACKUPS = 5


def _rotating(path: Path) -> logging.Handler:
    """A size-rolled file sink. ``delay=True`` so a path that cannot be opened costs nothing
    until something is actually logged, which keeps the read-only-volume case above honest."""
    return logging.handlers.RotatingFileHandler(
        path,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUPS,
        encoding="utf-8",
        delay=True,
    )


def configure_logging(settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    settings.ensure_dirs()

    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    with contextlib.suppress(OSError):  # a read-only volume must not stop the app
        handlers.append(_rotating(settings.logs_dir / "app.jsonl"))

    # A second, persistent sink at the project root. `run.logs` accumulates across *every*
    # run (append), separated by a banner, so the operator has one growing file to read after
    # any launch — start.bat, desktop.bat or otherwise — not just the console of the run in front
    # of them. Same scrubbed, rendered lines as app.jsonl; the scrubber still masks secrets.
    # Never under pytest: create_app() runs configure_logging once per test, which would
    # otherwise flood run.logs with thousands of lines a real run never produced.
    if "pytest" not in sys.modules:
        with contextlib.suppress(OSError):
            run_log = Path(__file__).resolve().parents[3] / "run.logs"
            with open(run_log, "a", encoding="utf-8") as banner:
                banner.write(
                    f"\n===== run started {datetime.now(UTC).isoformat(timespec='seconds')} =====\n"
                )
            handlers.append(_rotating(run_log))

    logging.basicConfig(format="%(message)s", level=level, handlers=handlers, force=True)

    # Two libraries narrate at INFO, and the narration was most of the log. Telethon printed
    # every connect and disconnect of every one-minute price pass — four thousand lines in a
    # day beside the two hundred that said something — and Alembic announced *Context impl
    # SQLiteImpl* twice for every ``/health`` poll, because reading the schema revision
    # opens a migration context. Their warnings stay: *Server closed the connection* and
    # *authentication failure* are the lines that diagnosed the exit outage of 2026-09-07.
    # httpx joined them on 2026-11-09: it logs every request's full URL at INFO, and the
    # kookeey balance reads carry their signature in the query string — the first live read
    # put two signed URLs in the log. A log is no place for them (SECURITY.md, T4).
    for noisy in ("telethon", "alembic.runtime.migration", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(max(level, logging.WARNING))

    renderer = (
        structlog.processors.JSONRenderer()
        if settings.log_json
        else structlog.dev.ConsoleRenderer(colors=False)
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            scrub,
            structlog.processors.StackInfoRenderer(),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str = "tgsell") -> Any:
    return structlog.get_logger(name)
