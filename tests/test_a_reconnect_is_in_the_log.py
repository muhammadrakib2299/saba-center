"""When Telethon reconnects by itself, the log says so (review T5).

T5 is *inferred*, and cannot be settled in a test: the adapter keeps Telethon's
``auto_reconnect``, so when a residential exit drops, the client redials through the same proxy
session by itself — and the provider may answer that session from a new IP, under a key
Telegram is watching. Whether that happens on the operator's exits is a question for the live
machine, and the review says how to ask it: *count reconnects*.

They could not be counted. Telethon says *"Closing current connection to begin reconnect..."*
at INFO, and the app quiets Telethon to WARNING — rightly: its narration was four thousand
lines a day. So that one sentence is let through, as one counted line of the app's own.

Judged on the filter itself and on what ``configure_logging`` sets, not by emitting through
the logging tree: another test in the suite leaves global logging state behind, and an
emit-and-capture test flakes between running alone and in the suite
(`test_the_log_keeps_no_signed_urls.py`).
"""

from __future__ import annotations

import logging

from app.server.infra.logging import ReconnectsOnly, configure_logging

SENDER = "telethon.network.mtprotosender"


def _record(level: int, message: str, *args) -> logging.LogRecord:
    return logging.LogRecord(SENDER, level, __file__, 1, message, args, None)


def test_a_reconnect_is_counted_and_reported_once_each() -> None:
    seen: list[int] = []
    gate = ReconnectsOnly(report=seen.append)

    for _ in range(3):
        assert (
            gate.filter(_record(logging.INFO, "Closing current connection to begin reconnect..."))
            is False
        )

    assert seen == [1, 2, 3]


def test_the_rest_of_the_narration_still_stays_out() -> None:
    seen: list[int] = []
    gate = ReconnectsOnly(report=seen.append)

    for line in ("Connecting to %s...", "Connection to %s complete!", "Disconnecting from %s..."):
        assert gate.filter(_record(logging.INFO, line, "149.154.167.51:443/TcpFull")) is False

    assert seen == []


def test_a_warning_is_passed_on_as_it_always_was() -> None:
    """*Server closed the connection* and *authentication failure* diagnosed the exit outage
    of 2026-09-07. They are warnings, and nothing here may cost them."""
    gate = ReconnectsOnly(report=lambda _count: None)

    assert (
        gate.filter(_record(logging.WARNING, "Server closed the connection: %s", "reset")) is True
    )
    assert (
        gate.filter(_record(logging.ERROR, "Automatic reconnection failed %d time(s)", 5)) is True
    )


def test_the_sender_is_listened_to_and_everything_else_in_telethon_is_not() -> None:
    configure_logging()
    configure_logging()  # `create_app` runs it again and again; one gate, not one per call

    sender = logging.getLogger(SENDER)
    assert len([gate for gate in sender.filters if isinstance(gate, ReconnectsOnly)]) == 1
    assert sender.getEffectiveLevel() <= logging.INFO, "the sentence would be dropped unread"
    for quiet in ("telethon", "telethon.client.users", "telethon.network.connection.connection"):
        assert logging.getLogger(quiet).getEffectiveLevel() >= logging.WARNING
