"""``app.jsonl`` is JSON Lines, whoever wrote the line, and a library's line is masked too.

The app's own lines were JSON and every library's went in as its bare sentence: 1,183 of Telethon's
in one night (I5, 2026-11-18). A tool that reads the file stopped at the first, and nothing said
when it was written or by what. Nor was a phone number in one masked, as every line here has them.
"""

from __future__ import annotations

import json
import logging

import pytest

from app.server.config import get_settings
from app.server.infra.logging import EveryLineIsJson, configure_logging, get_logger


@pytest.fixture
def lines():
    configure_logging()
    log_file = get_settings().logs_dir / "app.jsonl"
    before = log_file.stat().st_size if log_file.exists() else 0

    def read() -> list[dict]:
        for handler in logging.getLogger().handlers:
            handler.flush()
        with open(log_file, encoding="utf-8") as opened:
            opened.seek(before)
            return [json.loads(line) for line in opened.read().splitlines()]

    yield read
    for handler in list(logging.getLogger().handlers):
        if isinstance(handler, logging.FileHandler):
            logging.getLogger().removeHandler(handler)
            handler.close()


def test_a_librarys_line_says_what_when_and_who(lines) -> None:
    logging.getLogger("telethon.network").warning("Server closed the connection: %s", "gone")

    (line,) = lines()

    assert line["event"] == "Server closed the connection: gone"
    assert line["level"] == "warning"
    assert line["logger"] == "telethon.network"
    assert line["timestamp"].endswith("Z")


def test_its_numbers_are_masked_and_its_traceback_stays_on_the_line(lines) -> None:
    try:
        raise ValueError("no such number 573001234567")
    except ValueError:
        logging.getLogger("telethon").exception("could not read 573001234567")

    (line,) = lines()

    assert "573001234567" not in json.dumps(line)
    assert line["event"].startswith("could not read 57300")
    assert line["exception"].endswith("567") and "ValueError" in line["exception"]


def test_the_apps_own_line_is_written_as_it_was_made(lines) -> None:
    get_logger("here").warning("thing.happened", count=3, said='a "quoted" word')

    (line,) = lines()

    assert (line["event"], line["count"], line["said"]) == ("thing.happened", 3, 'a "quoted" word')
    assert "logger" not in line


def test_a_line_that_cannot_be_put_together_is_still_a_line() -> None:
    odd = logging.LogRecord("a.library", logging.WARNING, "x.py", 1, "%s and %s", ("one",), None)

    assert json.loads(EveryLineIsJson().format(odd))["event"] == "%s and %s"
