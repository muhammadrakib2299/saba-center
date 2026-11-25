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

#: The log of a copy of the code, at its root: see :func:`configure_logging`.
RUN_LOG = Path(__file__).resolve().parents[3] / "run.logs"

#: Whether this process has written its banner into `run.logs`. `serve` sets logging up twice,
#: in `cli.main` and again in the app's lifespan, and each call wrote one: two for one start.
_run_banner_written = False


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


#: The one route whose address carries a way back's state and code (D210, Ruling 18).
_DEVICE_CALLBACK = "/api/v1/auth/device/callback"
#: The window's poll asks with the state in its query every second and a half (D218): with it,
#: anyone reading the log could end a sign-in that is waiting.
_DEVICE_STATUS = "/api/v1/auth/device/status"
_QUERY_REDACTED = frozenset({_DEVICE_CALLBACK, _DEVICE_STATUS})


class NoCallbackQuery(logging.Filter):
    """Blank the query of the browser sign-in's callback in uvicorn's access line.

    The system browser arrives at ``/api/v1/auth/device/callback?state=…&code=…``. While the
    window waits, the state is half of what names the sign-in, and the code is the website's
    one-time grant: neither belongs in a log a person may be sent. Every other request's line
    is left as uvicorn wrote it.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        # uvicorn's access record: (client address, method, path with query, http version, status)
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            path = args[2]
            bare = path.split("?", 1)[0]
            if bare in _QUERY_REDACTED and "?" in path:
                record.args = (*args[:2], f"{bare}?[redacted]", *args[3:])
        return True


def keep_callback_query_out_of_the_log() -> None:
    """Put :class:`NoCallbackQuery` on uvicorn's access log, once. Called from
    :func:`configure_logging` and again where uvicorn is configured, whichever runs last."""
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(gate, NoCallbackQuery) for gate in access.filters):
        access.addFilter(NoCallbackQuery())


class ReconnectsOnly(logging.Filter):
    """Let Telethon's sender say one thing below WARNING: that it is reconnecting.

    The adapter keeps Telethon's ``auto_reconnect``. When an exit drops, the client redials
    through the same proxy session by itself, and a residential provider may answer that
    session from a new IP — under a key Telegram is watching, which is the move that has cost
    sessions before (`lessons.md` §28). Whether it happens on this installation's exits is
    review **T5**, *inferred*, and the way to find out is to count: Telethon says *"Closing
    current connection to begin reconnect..."* at INFO, and its INFO is quieted above — four
    thousand lines a day of connects and disconnects.

    So that sentence alone is counted and reported as one line of the app's own,
    ``telegram.reconnecting``, and every other line below WARNING is dropped as before.
    Warnings and errors pass untouched. It cannot name the account — the sender does not know
    one — so the line is read beside the task and verify lines around it.

    **Counted, 2026-11-17**: 1,169 of these lines in twenty-eight minutes on the operator's
    PC, in bursts of up to 247 a minute, all beside four accounts whose exit accepted the
    connection and closed it again. Since then a verification's connection is not redialled
    (`TelegramGateway.account_session`). The library still says this sentence once when such
    a connection drops — it says it before it looks at whether it may redial — so one line
    is one drop, and the words below say no more than that.
    """

    def __init__(self, report=None) -> None:
        super().__init__()
        self.count = 0
        self._report = report or self._to_the_log

    @staticmethod
    def _to_the_log(count: int) -> None:
        get_logger("telegram").warning(
            "telegram.reconnecting",
            count=count,
            detail=(
                "a connection dropped; Telethon redials it through the same exit by itself, "
                "unless the dial asked it not to (a verification does)"
            ),
        )

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno >= logging.WARNING:
            return True
        if "begin reconnect" in str(record.msg):
            self.count += 1
            self._report(self.count)
        return False


def configure_logging(settings: Settings | None = None) -> None:
    global _run_banner_written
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
    #
    # Never in the installed app either (install review, startup A6): PyInstaller's bundle keeps
    # this module under `_internal`, so three folders up is the program's own folder, not a copy
    # of the code. Every start wrote a second copy of the log there, up to six files of 32 MB,
    # which nobody would look for, which every update and uninstall deleted, and which an install
    # for all users could not write at all. Its log is `data\logs\app.jsonl`, above.
    if "pytest" not in sys.modules and not getattr(sys, "frozen", False):
        with contextlib.suppress(OSError):
            if not _run_banner_written:
                with open(RUN_LOG, "a", encoding="utf-8") as banner:
                    banner.write(
                        f"\n===== run started {datetime.now(UTC).isoformat(timespec='seconds')} =====\n"
                    )
                _run_banner_written = True
            handlers.append(_rotating(RUN_LOG))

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

    # One sentence of that narration is let back in, counted (review T5): Telethon's sender
    # saying it is reconnecting by itself. See :class:`ReconnectsOnly`.
    keep_callback_query_out_of_the_log()

    sender = logging.getLogger("telethon.network.mtprotosender")
    sender.setLevel(logging.INFO)
    if not any(isinstance(gate, ReconnectsOnly) for gate in sender.filters):
        sender.addFilter(ReconnectsOnly())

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
