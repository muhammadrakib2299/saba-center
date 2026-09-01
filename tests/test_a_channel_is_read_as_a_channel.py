"""A peer id alone does not say what the peer is, and it does not carry an access hash.

Two failures on 2026-09-01, one cause. *Refresh all* on Prices answered *"416 prices read, with
problems"* and handed the operator a library docs URL:

    tglion channel TG-Liои We buy frом you: Could not find the input entity for
    PeerUser(user_id=2335370166) (PeerUser). Please read https://docs.telethon.dev/...

and the 90-day chat export for `@STTAR1_BOT` would not run either.

`2335370166` is a **channel** — but `history()` passed the bare integer, and a bare positive
integer is a `PeerUser` to Telethon. Worse, the connected account does not *follow* that channel
(it follows *TG-Liои Abouт новости*, id 2482662293), so no amount of priming the dialog list
could ever produce an access hash for it. What it does have is a public name, `@TGLion_API`,
which the seed has always known and the pinned row had stored as `''`.

So the recovery is two-step and the steps fix different things: prime the dialog cache for a chat
the account **has**, resolve the public `@name` for one it has **never joined**. Both live in
`_fetch`, so `history()` and `read()` can no longer disagree about the same peer.

Identity is unchanged: the name only *finds* the channel, and a resolved id that is not the
pinned one is refused as a hijack (**D9**, **B13**, **N1**).
"""

from __future__ import annotations

import pytest

from app.server.infra.telegram.gateway import PinnedPeer, TelegramError
from app.server.infra.telegram.telethon_gateway import TelethonSellerSession, _peer_for

CHANNEL_ID = 2335370166
HANDLE = "TGLion_API"


class StubClient:
    """The three answers Telethon actually gives, scripted.

    ``misses`` is how many ``get_messages`` calls raise the cache miss before one succeeds, which
    is what lets a test say *"priming fixed it"* apart from *"the handle fixed it"*.
    """

    def __init__(self, *, misses: int, entity_id: int | None = None, has_dialogs: bool = True):
        self.misses = misses
        self.entity_id = entity_id
        self.has_dialogs = has_dialogs
        self.calls: list[str] = []
        self.read_targets: list[object] = []

    async def get_messages(self, target, **kwargs):
        self.calls.append("get_messages")
        if self.misses > 0:
            self.misses -= 1
            raise ValueError(f"Could not find the input entity for {target}")
        self.read_targets.append(target)
        return []

    async def get_dialogs(self, limit=500):
        self.calls.append("get_dialogs")
        if not self.has_dialogs:
            raise RuntimeError("no dialogs")
        return []

    async def get_entity(self, handle):
        self.calls.append(f"get_entity:{handle}")
        if self.entity_id is None:
            raise ValueError("no such username")
        return type("Entity", (), {"id": self.entity_id})()


def _session(client) -> TelethonSellerSession:
    return TelethonSellerSession(client)


def test_a_bare_id_is_read_as_a_user_which_is_half_the_bug() -> None:
    """Pinned so nobody restores it by accident."""
    from telethon.tl.types import PeerChannel, PeerUser

    assert isinstance(_peer_for("", CHANNEL_ID), PeerUser)
    assert isinstance(_peer_for("channel", CHANNEL_ID), PeerChannel)


def test_a_peer_can_carry_what_it_is_and_what_it_is_called() -> None:
    """Both optional, so a caller that knows neither is unchanged."""
    bare = PinnedPeer(peer_id=1)
    assert (bare.kind, bare.handle) == ("", "")
    full = PinnedPeer(peer_id=CHANNEL_ID, kind="channel", handle=HANDLE)
    assert (full.kind, full.handle) == ("channel", HANDLE)


@pytest.mark.asyncio
async def test_the_ordinary_read_does_not_prime_anything() -> None:
    """The recovery costs a round trip, so it must only happen on an actual miss."""
    client = StubClient(misses=0)

    await _session(client).history(PinnedPeer(peer_id=CHANNEL_ID, kind="channel"))

    assert client.calls == ["get_messages"]


@pytest.mark.asyncio
async def test_a_chat_the_account_has_is_recovered_by_priming_the_cache() -> None:
    """One `get_dialogs()`, then the same read again — no handle needed."""
    client = StubClient(misses=1)

    await _session(client).history(PinnedPeer(peer_id=CHANNEL_ID, kind="channel"))

    assert client.calls == ["get_messages", "get_dialogs", "get_messages"]


@pytest.mark.asyncio
async def test_a_channel_the_account_never_joined_is_recovered_by_its_public_name() -> None:
    """The tglion case exactly: priming cannot help, because the chat is not in the dialogs."""
    client = StubClient(misses=2, entity_id=CHANNEL_ID)

    await _session(client).history(PinnedPeer(peer_id=CHANNEL_ID, kind="channel", handle=HANDLE))

    assert f"get_entity:@{HANDLE}" in client.calls
    assert client.read_targets, "and the messages were read from the resolved entity"


@pytest.mark.asyncio
async def test_a_handle_that_resolves_somewhere_else_is_refused() -> None:
    """A name is how the channel is *found*; the id is what it *is*. A handle pointing at a
    different id is a hijack (**D9**, **B13**, **N1**), not a pin to update."""
    client = StubClient(misses=2, entity_id=999999)

    with pytest.raises(TelegramError, match="Refusing to read it"):
        await _session(client).history(
            PinnedPeer(peer_id=CHANNEL_ID, kind="channel", handle=HANDLE)
        )


@pytest.mark.asyncio
async def test_with_no_name_to_fall_back_on_the_operator_is_told_what_to_do() -> None:
    """Not a docs URL, and not "rescan" for a chat that is already in the scan."""
    client = StubClient(misses=2)

    with pytest.raises(TelegramError) as raised:
        await _session(client).history(PinnedPeer(peer_id=CHANNEL_ID, kind="channel"))

    assert "no public @name is recorded" in str(raised.value)
    assert "docs.telethon" not in str(raised.value)


@pytest.mark.asyncio
async def test_the_chat_export_gets_the_same_recovery() -> None:
    """`read()` had the kind but answered a cache miss with "Rescan, then retry" — advice that
    cannot work for a bot sitting in the very list the export was opened from (@STTAR1_BOT)."""
    client = StubClient(misses=1)

    await _session(client).read(7791593059, "bot", handle="STTAR1_BOT")

    assert client.calls == ["get_messages", "get_dialogs", "get_messages"]


def test_the_seed_knows_the_channels_public_name() -> None:
    """It always did — the row just never stored it."""
    from app.server.services.buyers import KNOWN_CHANNEL_HANDLES

    assert KNOWN_CHANNEL_HANDLES[CHANNEL_ID] == HANDLE


def test_both_syncs_say_which_kind_of_peer_they_are_reading() -> None:
    from pathlib import Path

    prices = Path("app/server/services/price_sync.py").read_text(encoding="utf-8")
    history = Path("app/server/services/buyer_history.py").read_text(encoding="utf-8")

    assert 'kind="channel"' in prices
    assert 'PinnedPeer(peer_id=peer_id, kind="bot")' in history
    assert 'PinnedPeer(peer_id=peer_id, kind="channel")' in history
