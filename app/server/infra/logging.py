"""Structured logging with a scrubber.

Logs here carry phone numbers, buyer text and file paths. One processor enforces I7 in
a single place: known secret keys are dropped, phones are masked. A log line that leaks
a credential is as bad as an API response that does.
"""

from __future__ import annotations

import contextlib
import json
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

#: What :func:`_mask_phones` looks at, in this order, at each place in a line.
_PHONE_RE = re.compile(
    r"(?P<digest>(?<![0-9A-Za-z])[0-9a-f]{32,}(?![0-9A-Za-z]))"
    r"|(?P<spaced>\+\d(?:[ ().\-]{0,3}\d){9,14}(?!\d))"
    r"|(?<!\d)(?P<first>\d{5})\d{2,7}(?P<last>\d{3})(?!\d)"
)


def _masked(found: re.Match[str]) -> str:
    if found["digest"]:
        return found.group()
    if found["spaced"]:
        digits = re.sub(r"\D", "", found["spaced"])
        return f"+{digits[:5]}…{digits[-3:]}"
    return f"{found['first']}…{found['last']}"


def _mask_phones(text: str) -> str:
    """A phone number in a log line, down to its first five digits and its last three.

    Ten to fifteen digits in a row, whatever stands beside them: the rule asked for a word of
    their own, and ``phone_6281234567890`` is one word with the letters before it. And a number
    written the way people write one, ``+62 812-3456-7890``, which its plus sign tells from any
    other digits with spaces between them (the security audit of 2026-12-26). A digest or an id
    of thirty-two hex letters or more is left whole: digits stand together in those by chance,
    and half of one finds nothing."""
    return _PHONE_RE.sub(_masked, text)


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


#: The upload page's address is its key (D255): ``/upload/<key>``.
_UPLOAD_PAGE = "/upload/"
#: Addresses whose query may still carry a key, from a link made before D255.
_KEY_QUERIES = frozenset({"/upload", "/api/v1/imports/upload"})


#: A key wherever an address carries it -- `//upload/…`, `/Upload/…`, a query -- by its shape
#: (``tgs_<prefix>_<secret>``), raw or with its underscores %-encoded.
_A_KEY = re.compile(r"tgs(?:_|%5[Ff])[0-9A-Za-z]+(?:_|%5[Ff])[A-Za-z0-9_%\-]+")


def address_for_the_log(path: str) -> str:
    """An address as a log may keep it: the browser sign-in's state and code, and every key an
    address carries, taken out. Every other address as it came."""
    bare = path.split("?", 1)[0]
    if bare.startswith(_UPLOAD_PAGE):
        return f"{_UPLOAD_PAGE}[redacted]"
    if (bare in _QUERY_REDACTED or bare in _KEY_QUERIES) and "?" in path:
        return f"{bare}?[redacted]"
    return _A_KEY.sub("[redacted]", path)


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
            shown = address_for_the_log(args[2])
            if shown != args[2]:
                record.args = (*args[:2], shown, *args[3:])
        return True


def keep_callback_query_out_of_the_log() -> None:
    """Put :class:`NoCallbackQuery` on uvicorn's access log, once. Called from
    :func:`configure_logging` and again where uvicorn is configured, whichever runs last."""
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(gate, NoCallbackQuery) for gate in access.filters):
        access.addFilter(NoCallbackQuery())


def _uvicorns(record: logging.LogRecord) -> bool:
    return record.name == "uvicorn" or record.name.startswith("uvicorn.")


class ServerLinesOnly(logging.Filter):
    """Of uvicorn's lines, the ones a file keeps: what it says about the server, masked.

    uvicorn wrote its lines to the console alone, and the installed app's console was nobody's:
    *Application startup failed*, a port it could not bind, the traceback of a start that raised
    left nothing on disk (install review, startup A3). Its logger now hands them on to the app's
    handlers as well (`serving.log_config`), and this decides what a file is given:

    * what uvicorn says about the server's own life -- starting, listening, stopping, and failing
      to -- is kept, its phone numbers masked as every line here has them (I7);
    * what it says about one request (its ``protocols`` package) is not: a request that raised
      is in the log already, scrubbed, as ``api.unhandled``, and would be there twice, unmasked.

    Lines from anything but uvicorn pass untouched.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if not _uvicorns(record):
            return True
        # PyInstaller's bundle names a module by its path inside the bundle, with `\`.
        if "uvicorn/protocols/" in record.pathname.replace("\\", "/"):
            return False
        # A filter that raises is not caught by `logging`, as a handler's write is: it would
        # raise out of uvicorn's own call. A line that cannot be read is left for the handler.
        try:
            message = record.getMessage()
            if record.exc_info and not record.exc_text:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
        except Exception:
            return True
        record.msg, record.args = _mask_phones(message), None
        if record.exc_text:
            record.exc_text = _mask_phones(record.exc_text)
        return True


class LeftToUvicorn(logging.Filter):
    """Leave uvicorn's lines off the app's console handler. uvicorn prints them on the console
    itself, and since they also reach the app's handlers, the console would show each twice."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not _uvicorns(record)


def keep_uvicorns_console_to_the_server() -> None:
    """In the installed app uvicorn's console is a file a person may be asked to send
    (`desktop/startup.cjs`): only what it says about the server goes there, masked, as in the
    app's own log. Called where uvicorn is configured, after it has made its handlers.

    What nothing caught reaches that file too, and is masked by the bundle's entry point
    (`desktop_backend.py`), not here. Not masked: faulthandler's dump of a crash, which the
    runtime writes itself and which names files, lines and functions, not what they held; and a
    traceback from before the app could be loaded, which is about the code."""
    for handler in logging.getLogger("uvicorn").handlers:
        if not any(isinstance(gate, ServerLinesOnly) for gate in handler.filters):
            handler.addFilter(ServerLinesOnly())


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


class _Made(str):
    """A line of the app's own, made into JSON already (:func:`_one_json_line`)."""


def _one_json_line(logger: Any, name: str, event_dict: dict) -> _Made:
    return _Made(structlog.processors.JSONRenderer()(logger, name, event_dict))


class EveryLineIsJson(logging.Formatter):
    """A library's line as JSON too: what it said, when, how bad, and which library.

    The app's lines arrive as JSON and a library's as its bare sentence, so ``app.jsonl`` was not
    the JSON Lines its name says (I5: 1,183 of Telethon's in one night). It is masked here as the
    app's own are (I7), and its traceback stays on its line.
    """

    def format(self, record: logging.LogRecord) -> str:
        if isinstance(record.msg, _Made):
            return record.msg
        try:
            said = record.getMessage()
        except Exception:  # the words and what goes in them do not fit: the words, then
            said = str(record.msg)
        line = {
            "event": said,
            "logger": record.name,
            "level": record.levelname.lower(),
            "timestamp": datetime.fromtimestamp(record.created, UTC)
            .isoformat()
            .replace("+00:00", "Z"),
        }
        if record.exc_text or record.exc_info:
            line["exception"] = record.exc_text or self.formatException(record.exc_info)
        return json.dumps(scrub(None, "", line), ensure_ascii=False)


def configure_logging(settings: Settings | None = None) -> None:
    global _run_banner_written
    settings = settings or get_settings()
    settings.ensure_dirs()

    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    handlers: list[logging.Handler] = []
    # The console, except in the installed app (install review, startup A3). There it is a file,
    # kept by the window for what never reaches this log (`desktop/startup.cjs`), and nobody
    # watches it: every line of this log was a second copy there, growing for as long as the
    # app ran. uvicorn's own lines are printed by uvicorn.
    if not settings.installed_app:
        console = logging.StreamHandler(sys.stdout)
        console.addFilter(LeftToUvicorn())
        handlers.append(console)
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

    # What uvicorn says about the server reaches the files too, masked (:class:`ServerLinesOnly`).
    for handler in handlers:
        if isinstance(handler, logging.FileHandler):
            handler.addFilter(ServerLinesOnly())

    if settings.log_json:
        for handler in handlers:
            handler.setFormatter(EveryLineIsJson())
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

    renderer = _one_json_line if settings.log_json else structlog.dev.ConsoleRenderer(colors=False)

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
