"""The HTTP client's request lines stay out of the log (2026-11-09).

``httpx`` logs every request's full URL at INFO. The kookeey balance reads carry their signature
in the query string, so the first live read put two signed URLs in ``data/logs/app.jsonl``
(``bugs.md``, Low). ``configure_logging`` now quiets it the way it quiets Telethon and Alembic:
the narration goes, the warnings stay — a refused connection is still worth a line.

Judged on the loggers' own levels. Another test in the suite leaves ``logging.disable`` raised,
which would make every logger look silent; it is lifted for the length of these tests and put
back, so they say the same thing alone and in the full run.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator

import pytest

from app.server.infra.logging import configure_logging

SIGNED = (
    "HTTP Request: GET https://www.kookeey.com/clientapi/info?u=1&ts=2&accessid=1"
    '&signature=ZDQyNmExY2Fi "HTTP/1.1 200 OK"'
)


class _Keep(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def nothing_disabled() -> Iterator[None]:
    before = logging.root.manager.disable
    logging.disable(logging.NOTSET)
    try:
        yield
    finally:
        logging.disable(before)


def test_the_http_client_does_not_narrate_at_info(nothing_disabled: None) -> None:
    configure_logging()
    for name in ("httpx", "httpcore"):
        level = logging.getLogger(name).getEffectiveLevel()
        assert level > logging.INFO, f"{name} narrates at INFO"
        assert level <= logging.WARNING, f"{name}'s warnings are kept"


def test_a_signed_request_line_is_dropped_and_a_warning_is_kept(nothing_disabled: None) -> None:
    configure_logging()
    keep = _Keep()
    root = logging.getLogger()
    root.addHandler(keep)
    try:
        logging.getLogger("httpx").info(SIGNED)
        logging.getLogger("httpx").warning(
            "HTTP Request: GET https://www.kookeey.com/ failed: refused"
        )
    finally:
        root.removeHandler(keep)
    texts = [record.getMessage() for record in keep.records if record.name == "httpx"]
    assert all("signature=" not in text for text in texts), texts
    assert any("refused" in text for text in texts), "the warning still reaches the log"
