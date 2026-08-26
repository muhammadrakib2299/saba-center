"""Phase 6 — conversation classification through the gateway abstraction.

Classification rules are pure and tested directly; the fake gateway is tested for the
``dialogs()`` port; and the Telethon adapter's dialog→metadata mapping is tested against
stub dialogs shaped like the real Telethon objects (no Telethon import needed).
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.server.domain.states import ConversationType
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import AccountCredential, DialogMeta
from app.server.infra.telegram.telethon_gateway import _dialog_to_meta
from app.server.services.conversations import classify, classify_many, counts


def meta(**overrides) -> DialogMeta:
    fields = {"peer_id": None}
    fields.update(overrides)
    return DialogMeta(**fields)


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"is_user": True}, ConversationType.PERSON),
        ({"is_user": True, "is_bot": True}, ConversationType.BOT),
        ({"is_group": True}, ConversationType.GROUP),
        ({"is_supergroup": True}, ConversationType.SUPERGROUP),
        ({"is_channel": True}, ConversationType.CHANNEL),
        ({}, ConversationType.UNKNOWN),
    ],
)
def test_classify_assigns_each_category(overrides, expected) -> None:
    assert classify(meta(**overrides)) is expected


def test_classify_many_keeps_order_and_counts_aggregate() -> None:
    metas = [
        meta(peer_id=1, is_user=True),
        meta(peer_id=2, is_user=True, is_bot=True),
        meta(peer_id=3, is_group=True),
        meta(peer_id=4, is_supergroup=True),
        meta(peer_id=5, is_channel=True),
        meta(peer_id=6),
    ]
    classified = classify_many(metas)

    assert [kind.value for _m, kind in classified] == [
        "person",
        "bot",
        "group",
        "supergroup",
        "channel",
        "unknown",
    ]
    assert counts(classified) == {
        "total": 6,
        "person": 1,
        "bot": 1,
        "group": 1,
        "supergroup": 1,
        "channel": 1,
        "unknown": 1,
    }


@pytest.mark.asyncio
async def test_fake_gateway_hands_back_the_scripted_conversations() -> None:
    gateway = FakeGateway()
    gateway.set_account(
        "2385912118",
        conversations=[
            meta(peer_id=10, is_user=True),
            meta(peer_id=11, is_user=True, is_bot=True),
        ],
    )
    session = await gateway.account_session(
        AccountCredential(phone="2385912118", session_path=None, api_id=6, api_hash="x")
    )
    dialogs = await session.dialogs()

    assert [d.peer_id for d in dialogs] == [10, 11]
    assert classify(dialogs[0]) is ConversationType.PERSON
    assert classify(dialogs[1]) is ConversationType.BOT


def _dialog(is_user=False, is_group=False, is_channel=False, *, bot=False, peer_id=None, **extra):
    entity = SimpleNamespace(id=peer_id, bot=bot, username="")
    attrs = {
        "entity": entity,
        "is_user": is_user,
        "is_group": is_group,
        "is_channel": is_channel,
        "name": "",
        "archived": False,
        "pinned": False,
        "date": None,
        **extra,
    }
    return SimpleNamespace(**attrs)


def test_telethon_dialog_mapping_for_each_entity_shape() -> None:
    person = _dialog_to_meta(_dialog(is_user=True, peer_id=100))
    bot = _dialog_to_meta(_dialog(is_user=True, bot=True, peer_id=101))
    basic_group = _dialog_to_meta(_dialog(is_group=True, peer_id=102))
    supergroup = _dialog_to_meta(_dialog(is_group=True, is_channel=True, peer_id=103))
    channel = _dialog_to_meta(_dialog(is_channel=True, peer_id=104))

    assert (person.is_user, person.is_bot) == (True, False)
    assert (bot.is_user, bot.is_bot) == (True, True)
    assert (basic_group.is_group, basic_group.is_supergroup) == (True, False)
    # A megagroup is *not* a basic group: the mapping reserves `is_group` for plain groups
    # and reports the megagroup under `is_supergroup` instead.
    assert (supergroup.is_group, supergroup.is_supergroup) == (False, True)
    assert (channel.is_channel, channel.is_group) == (True, False)


def test_telethon_dialog_mapping_keeps_identity_metadata_only() -> None:
    stamp = datetime(2026, 8, 27, tzinfo=UTC)
    mapped = _dialog_to_meta(
        _dialog(
            is_channel=True,
            peer_id=200,
            name="Prices",
            archived=True,
            pinned=True,
            date=stamp,
        )
    )

    assert mapped.peer_id == 200
    assert mapped.title == "Prices"
    assert mapped.is_archived is True and mapped.is_pinned is True
    assert mapped.last_activity_at == stamp
    assert mapped.username == ""
