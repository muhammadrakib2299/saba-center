"""A peer id alone does not say what the peer is, and Telethon guesses **user**.

On 2026-09-01 *Refresh all* on the Prices page reported *"416 prices read, with problems"* and
handed the operator a library docs URL:

    tglion channel TG-Liои We buy frом you: Could not find the input entity for
    PeerUser(user_id=2335370166) (PeerUser). Please read https://docs.telethon.dev/...

`2335370166` is a **channel** — the column storing it is called `channel_peer_id`, and the same
channel had 160 posts already captured. But `history()` passed the bare integer, and a bare
positive integer is a `PeerUser` to Telethon, so the read only ever worked while that id
happened to be sitting in the session's entity cache from some earlier call.

The adapter already knew better in the other direction: `read()` has always built its peer with
`_peer_for(kind, peer_id)`. Two paths, one peer, different answers.

These tests are about the *shape* of the fix — that the kind reaches the adapter — because the
adapter itself is only ever proved against live Telegram (see its module docstring).
"""

from __future__ import annotations

import pytest

from app.server.infra.telegram.gateway import PinnedPeer
from app.server.infra.telegram.telethon_gateway import _peer_for


def test_a_bare_id_is_read_as_a_user_which_is_the_whole_bug() -> None:
    """The behaviour that produced the error, pinned so nobody restores it by accident."""
    from telethon.tl.types import PeerChannel, PeerUser

    assert isinstance(_peer_for("", 2335370166), PeerUser)
    assert isinstance(_peer_for("channel", 2335370166), PeerChannel)


def test_a_peer_can_carry_what_it_is() -> None:
    """`kind` is optional and empty means "unknown", so nothing that never knew is changed."""
    assert PinnedPeer(peer_id=1).kind == ""
    assert PinnedPeer(peer_id=2335370166, kind="channel").kind == "channel"


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("channel", "PeerChannel"), ("supergroup", "PeerChannel"), ("group", "PeerChat")],
)
def test_every_kind_that_is_not_a_user_resolves_to_something_that_is_not_a_user(
    kind, expected
) -> None:
    assert type(_peer_for(kind, 42)).__name__ == expected


def test_the_price_sync_tells_the_adapter_it_is_reading_a_channel() -> None:
    """The caller has always known: the row it reads from is `buyer_channels`."""
    from pathlib import Path

    source = Path("app/server/services/price_sync.py").read_text(encoding="utf-8")
    assert 'PinnedPeer(peer_id=channel["peer_id"], handle="", kind="channel")' in source


def test_the_buyer_history_sync_says_which_of_the_two_it_is_reading() -> None:
    """It walks bots and channels in two separate loops and used to pass a bare id from both."""
    from pathlib import Path

    source = Path("app/server/services/buyer_history.py").read_text(encoding="utf-8")
    assert 'PinnedPeer(peer_id=peer_id, kind="bot")' in source
    assert 'PinnedPeer(peer_id=peer_id, kind="channel")' in source


def test_a_cold_cache_is_retried_and_then_explained_in_words() -> None:
    """Two things the old path did not do: prime and retry, then say something actionable.

    A price sync that dies with a docs URL has told the operator nothing they can act on. The
    ordinary cause is a cold entity cache, which one `get_dialogs()` fixes; anything surviving
    that is a real access problem and gets a sentence."""
    from pathlib import Path

    source = Path("app/server/infra/telegram/telethon_gateway.py").read_text(encoding="utf-8")
    history = source.split("async def history(", 1)[1].split("async def await_reply", 1)[0]

    assert "_prime_entity_cache" in history, "a cold cache is primed"
    assert history.count("get_messages") == 2, "and the read is tried again after priming"
    assert "not in its dialogs" in history, "and a real failure is said in the operator's words"
    assert "docs.telethon" not in history
