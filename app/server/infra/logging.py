"""Structured logging with a scrubber.

Logs here carry phone numbers, buyer text and file paths. One processor enforces I7 in
a single place: known secret keys are dropped, phones are masked. A log line that leaks
a credential is as bad as an API response that does.
"""

from __future__ import annotations

import contextlib
import logging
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


def configure_logging(settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    settings.ensure_dirs()

    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    with contextlib.suppress(OSError):  # a read-only volume must not stop the app
        handlers.append(logging.FileHandler(settings.logs_dir / "app.jsonl", encoding="utf-8"))

    # A second, persistent sink at the project root. `run.logs` accumulates across *every*
    # run (append), separated by a banner, so the operator has one growing file to read after
    # any launch — run.cmd, start.bat or otherwise — not just the console of the run in front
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
            handlers.append(logging.FileHandler(run_log, encoding="utf-8"))

    logging.basicConfig(format="%(message)s", level=level, handlers=handlers, force=True)

    # Two libraries narrate at INFO, and the narration was most of the log. Telethon printed
    # every connect and disconnect of every one-minute price pass — four thousand lines in a
    # day beside the two hundred that said something — and Alembic announced *Context impl
    # SQLiteImpl* twice for every ``/health`` poll, because reading the schema revision
    # opens a migration context. Their warnings stay: *Server closed the connection* and
    # *authentication failure* are the lines that diagnosed the exit outage of 2026-09-07.
    for noisy in ("telethon", "alembic.runtime.migration"):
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
