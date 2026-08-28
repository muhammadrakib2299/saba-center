"""Linking a connected account's chat list to the buyers the app already knows.

When one of the operator's own accounts is scanned, its chat list is compared with what the
app can already vouch for — a buyer's bot by its **pinned peer id** (or its exact ``@handle``
when the buyer was never pinned), and a buyer's price channel by the **channel id** recorded
in the seeds or attached before on another account. Anything that matches is linked on the
spot: the account is noted as reaching the buyer, and the channel is attached as that buyer's
price feed.

What is deliberately *not* done here is guessing. A chat that merely *looks* like a buyer —
a channel whose title contains the buyer's name — stays a suggestion for the operator to
confirm in the picker (**D37**): the channel once supplied for NewOne turned out to be a
competitor's (**C10**). An exact id is not a guess; a title is (**D38**).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..infra.logging import get_logger
from ..infra.models import BuyerChannel, SellerAccount
from ..infra.telegram.gateway import DialogMeta
from . import audit
from . import buyers as buyers_service

log = get_logger("buyer_links")


@dataclass
class LinkReport:
    phone: str
    buyers_reached: list[str] = field(default_factory=list)
    """Buyers whose bot this account has a chat with — an observed route."""
    buyers_pinned: list[str] = field(default_factory=list)
    """Buyers that had no pinned peer id and gained one from an exact handle match."""
    channels_attached: list[str] = field(default_factory=list)
    """``buyer:title`` for every price channel attached on this pass."""
    channels_known: int = 0
    """Price channels the account follows that were already attached."""

    def as_dict(self) -> dict:
        return {
            "buyers_reached": self.buyers_reached,
            "buyers_pinned": self.buyers_pinned,
            "channels_attached": self.channels_attached,
            "channels_known": self.channels_known,
        }


def link_known_chats(
    session: Session, seller: SellerAccount, metas: list[DialogMeta], *, actor: str = "scan"
) -> LinkReport:
    """Link what the account can reach to the buyers the app knows. Idempotent."""
    report = LinkReport(phone=seller.phone)
    buyers = buyers_service.list_buyers(session)
    by_peer = {int(b.peer_id): b for b in buyers if b.peer_id}
    by_handle = {buyers_service.handle_root(b.bot_handle): b for b in buyers if b.bot_handle}
    known_channels = buyers_service.known_price_channels(session)
    buyers_by_key = {b.key: b for b in buyers}

    for meta in metas:
        if meta.peer_id is None:
            continue
        peer = int(meta.peer_id)

        if meta.is_bot:
            buyer = by_peer.get(peer)
            if buyer is None and meta.username:
                candidate = by_handle.get(buyers_service.handle_root(meta.username))
                # Only a buyer nobody has pinned yet is pinned from a handle — an existing pin
                # is an identity, and a handle resolving elsewhere is a warning, never a
                # routine update (**B13**, **N1**).
                if candidate is not None and candidate.peer_id is None:
                    buyers_service.pin_peer(session, candidate.key, peer, actor=actor)
                    by_peer[peer] = candidate
                    report.buyers_pinned.append(candidate.key)
                    buyer = candidate
            if buyer is not None and buyer.key not in report.buyers_reached:
                report.buyers_reached.append(buyer.key)
            continue

        if not (meta.is_channel or meta.is_supergroup):
            continue
        key = known_channels.get(peer)
        if key is None:
            continue
        buyer = buyers_by_key.get(key)
        if buyer is None:  # pragma: no cover - a seed names a buyer that was never inserted
            continue
        existing = session.scalar(
            select(BuyerChannel).where(
                BuyerChannel.buyer_id == buyer.id, BuyerChannel.channel_peer_id == peer
            )
        )
        if existing is not None:
            report.channels_known += 1
            if not existing.title and meta.title:
                existing.title = meta.title[:160]
            continue
        session.add(
            BuyerChannel(
                buyer_id=buyer.id,
                channel_peer_id=peer,
                title=(meta.title or "")[:160],
                invite_or_handle=meta.username or "",
                joined=True,
                active=True,
            )
        )
        session.flush()
        report.channels_attached.append(f"{buyer.key}:{meta.title or peer}")
        audit.record(
            session,
            action="buyer.channel_auto_attached",
            actor=actor,
            entity_type="buyer",
            entity_id=buyer.key,
            after={"channel_peer_id": peer, "title": meta.title, "via": seller.phone},
            note="the connected account already follows this channel; attached by its pinned id",
        )

    if report.channels_attached or report.buyers_pinned:
        log.info("buyer_links.linked", phone=seller.phone, **report.as_dict())
    return report
