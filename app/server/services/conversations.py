"""Classify conversation metadata — pure, no I/O, no Telegram imports.

The gateway adapter hands over :class:`~app.server.infra.telegram.gateway.DialogMeta`;
this module turns it into the domain vocabulary. Rules, in the order they must apply:

* a bot is a user first → ``bot``;
* any other user → ``person``;
* a megagroup answers yes to both "group" and "channel" → ``supergroup`` (not channel);
* a broadcast channel → ``channel``;
* a basic group → ``group``;
* anything unsupported or ambiguous → ``unknown``.
"""

from __future__ import annotations

from collections import Counter

from ..domain.states import ConversationType
from ..infra.telegram.gateway import DialogMeta


def classify(meta: DialogMeta) -> ConversationType:
    """One conversation's type, from the adapter-neutral metadata alone."""
    if meta.is_bot:
        return ConversationType.BOT
    if meta.is_user:
        return ConversationType.PERSON
    if meta.is_supergroup:
        return ConversationType.SUPERGROUP
    if meta.is_channel:
        return ConversationType.CHANNEL
    if meta.is_group:
        return ConversationType.GROUP
    return ConversationType.UNKNOWN


def classify_many(metas: list[DialogMeta]) -> list[tuple[DialogMeta, ConversationType]]:
    """Classify a scan's worth of dialogs, preserving their order for per-item progress."""
    return [(meta, classify(meta)) for meta in metas]


def counts(classified: list[tuple[DialogMeta, ConversationType]]) -> dict[str, int]:
    """The aggregate the scan row stores, keyed by ``ConversationType.value``."""
    tally: Counter[str] = Counter()
    for _meta, kind in classified:
        tally[kind.value] += 1
    return {
        "total": len(classified),
        "person": tally["person"],
        "bot": tally["bot"],
        "group": tally["group"],
        "supergroup": tally["supergroup"],
        "channel": tally["channel"],
        "unknown": tally["unknown"],
    }
