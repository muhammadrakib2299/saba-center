"""A skipped task says why — and a pass that did its work is not called skipped (bugs.md §3).

The first run on a new machine logged four `task.skipped` warnings, every one with
`"reason": ""`. `task.skipped` was written for the backup's answer, `{"skipped": True,
"reason": …}`, and read `reason` whenever `skipped` was truthy; two other answers use the key
for something else. The sweeps put the reason *in* it — `"skipped": "switched off"` — so it was
dropped. The price and books passes keep a *list of notes* there, things passed over while the
pass worked, so any note made a pass that did its job read as a skipped one, every minute.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.server import worker
from app.server.infra.db import session_scope
from app.server.services import buyer_history, price_sync
from app.server.services.price_sync import SyncReport

NO_ACCOUNT = "no Telegram account is connected — prices cannot be pulled without one"
NO_BOOKS = "no connected account, or no buyer exposes an account command"
LOCKED = (
    "The vault is locked, so a backup could only have been written in plaintext. "
    "Unlock the app and run it again."
)


@pytest.mark.parametrize(
    ("result", "reason"),
    [
        ({"skipped": True, "reason": LOCKED}, LOCKED),  # the backup's own contract
        ({"skipped": True}, "no reason was given"),  # declined, and said nothing more
        ({"skipped": False, "database": "app.db.enc"}, None),  # a backup that ran
        ({"queued": [], "skipped": "switched off"}, "switched off"),  # a sweep, switched off
        ({"queued": ["+447000000001"], "skipped": ""}, None),  # a sweep that ran
        ({"queued": [], "parked": 2, "skipped": ""}, None),  # parked is work, not a skip
        ({"asked": ["tglion"], "skipped": ["tglion: no pinned peer id"]}, None),  # notes
        ({"skipped": [NO_ACCOUNT], "declined": NO_ACCOUNT}, NO_ACCOUNT),  # a pass that did not run
        ({"note": "no price text supplied; nothing to parse"}, None),
        (None, None),
        ("done", None),
    ],
)
def test_every_way_a_handler_answers_is_read_as_it_means(result: Any, reason: str | None) -> None:
    assert worker.declined_because(result) == reason


def test_a_pass_with_notes_did_its_work() -> None:
    """A freeze-risk note on a pass that asked a buyer and moved twelve prices is a note."""
    report = SyncReport(asked=["tglion"], updated=12)
    report.skipped.append("tglion: they flag freeze risk on KZ — sell those elsewhere")

    assert worker.declined_because(report.as_dict()) is None


def test_a_pass_that_did_not_happen_says_why_where_it_always_did() -> None:
    result = SyncReport().decline(NO_ACCOUNT).as_dict()

    assert worker.declined_because(result) == NO_ACCOUNT
    assert result["skipped"] == [NO_ACCOUNT], "the screens read the reason here, and still can"


def test_a_report_that_did_its_work_reads_exactly_as_it_did() -> None:
    """`declined` appears only when it is set, so every other report, log line and response is
    unchanged."""
    assert "declined" not in SyncReport(asked=["tglion"]).as_dict()
    assert "declined" not in buyer_history.HistoryReport(phone="447000000001", days=90).as_dict()


async def test_the_price_passes_decline_when_no_account_is_connected(data_dir) -> None:
    prices = await price_sync.sync_all()
    channels = await price_sync.sync_all(channels_only=True)
    books = await price_sync.sync_buyer_books()

    assert prices.declined == channels.declined == NO_ACCOUNT
    assert books.declined == NO_BOOKS


async def test_the_record_declines_for_an_account_that_is_not_connected(data_dir) -> None:
    report = await buyer_history.sync_seller_history("447000000001")

    assert report.declined == "the account is not connected"
    assert report.skipped == ["the account is not connected"]


class _Log:
    """Stands in for the worker's logger: this project logs through structlog, and `caplog`
    never sees an event once `configure_logging` has replaced the root handlers."""

    def __init__(self) -> None:
        self.lines: list[tuple[str, str, dict]] = []

    def __getattr__(self, level: str):
        def record(event: str, **fields: Any) -> None:
            self.lines.append((level, event, fields))

        return record


@pytest.mark.parametrize(
    ("kind", "reason"),
    [
        ("clear_sweep", "switched off"),
        ("sync_price_channels", NO_ACCOUNT),
        ("sync_prices_all", NO_ACCOUNT),
        ("sync_buyer_books", NO_BOOKS),
    ],
)
def test_the_first_runs_four_skips_now_say_why(
    data_dir, monkeypatch: pytest.MonkeyPatch, kind: str, reason: str
) -> None:
    """The four lines from the pasted log, through the worker for real."""
    log = _Log()
    monkeypatch.setattr(worker, "log", log)
    with session_scope() as session:
        worker.enqueue(session, kind, {})

    assert worker.run_once()

    [(level, skip)] = [(lvl, fields) for lvl, event, fields in log.lines if event == "task.skipped"]
    assert (level, skip["kind"], skip["reason"]) == ("warning", kind, reason)
