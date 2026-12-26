"""Tests for Guided Buyer Management, Templates, Creation, Deletion guards, and Health Checks."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.domain.errors import ConflictError, NotFoundError
from app.server.infra.models import Base, BuyerMarker, Sale
from app.server.services import buyers as buyers_service


@pytest.fixture
def db_session():
    temp_dir = tempfile.mkdtemp(prefix="tgsell_buyer_test_")
    db_path = Path(temp_dir) / "test.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    engine = create_engine(db_url)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def test_get_buyer_templates():
    templates = buyers_service.get_buyer_templates()
    keys = {t["key"] for t in templates}
    assert "tglion" in keys
    assert "tg_get2" in keys
    assert "botstar" in keys
    assert "mini_app" in keys
    assert "custom" in keys
    for t in templates:
        assert "name" in t
        assert "description" in t
        assert "transport" in t
        assert "commands" in t


def test_create_buyer_from_template(db_session):
    # Test adding @TgCheetahAPI_bot with tglion template
    buyer = buyers_service.create_buyer(
        db_session,
        {
            "key": "cheetah",
            "display_name": "Tg Cheetah Bot",
            "bot_handle": "TgCheetahAPI_bot",
            "template_key": "tglion",
            "channel": "@cheetah_announcements",
            "notes": "Fast payout buyer",
        },
        actor="operator_test",
    )
    assert buyer.key == "cheetah"
    assert buyer.bot_handle == "@TgCheetahAPI_bot"
    assert buyer.live_runs_enabled is False  # Must be enforced False
    assert buyer.supports_automated_settlement is False  # Must be enforced False
    assert buyer.active is True
    assert buyer.commands.get("sell") == "/sell"
    assert buyer.expects_otp is True  # derived from dialogue read_otp

    # Check default markers were installed
    markers = db_session.query(BuyerMarker).filter(BuyerMarker.buyer_id == buyer.id).all()
    assert len(markers) > 0

    # Duplicate key rejection
    with pytest.raises(ConflictError):
        buyers_service.create_buyer(
            db_session,
            {
                "key": "cheetah",
                "display_name": "Duplicate Cheetah",
                "bot_handle": "@other_handle",
            },
        )

    # Duplicate bot handle rejection
    with pytest.raises(ConflictError):
        buyers_service.create_buyer(
            db_session,
            {
                "key": "cheetah2",
                "display_name": "Cheetah 2",
                "bot_handle": "@TgCheetahAPI_bot",
            },
        )


def test_create_user_specified_buyers(db_session):
    # A bot the app has never seen, built like BOT - STAR. It was @ELITETGBOT here until the bot's
    # own menu was read (2026-12-26): it has no */coin* and is built like TG GET
    # (tests/test_the_three_new_bots_are_known_buyers.py).
    b_like = buyers_service.create_buyer(
        db_session,
        {
            "key": "likestar",
            "display_name": "Like Star",
            "bot_handle": "@like_star_bot",
            "template_key": "botstar",
        },
    )
    assert b_like.key == "likestar"
    assert b_like.requires_sign_out is True
    assert b_like.live_runs_enabled is False
    # The BOT - STAR protocol as the seed has it: the code it asks for is read and sent, and
    # the button its payment waits for is pressed (2026-12-09).
    assert any(step["step"] == "read_otp" for step in b_like.dialogue)
    assert b_like.expects_otp is True
    assert b_like.commands["confirm_button"] == "You will get"
    assert b_like.commands["close_code_prompt"] == "/cancel"

    # Test adding @SuperReceiverBot with botstar template
    b_super = buyers_service.create_buyer(
        db_session,
        {
            "key": "superrecv",
            "display_name": "Super Receiver",
            "bot_handle": "@SuperReceiverBot",
            "template_key": "botstar",
        },
    )
    assert b_super.key == "superrecv"
    assert b_super.bot_handle == "@SuperReceiverBot"


def test_delete_buyer_guard_and_clean_delete(db_session):
    buyer = buyers_service.create_buyer(
        db_session,
        {
            "key": "tempbuyer",
            "display_name": "Temporary Buyer",
            "bot_handle": "@tempbuyerbot",
            "template_key": "custom",
        },
    )

    # Safe delete when no history exists
    buyers_service.delete_buyer(db_session, "tempbuyer")
    assert db_session.query(BuyerMarker).filter(BuyerMarker.buyer_id == buyer.id).count() == 0
    with pytest.raises(NotFoundError):
        buyers_service.get_buyer(db_session, "tempbuyer")

    # Now create another buyer with a sale record
    buyer2 = buyers_service.create_buyer(
        db_session,
        {
            "key": "protected_buyer",
            "display_name": "Protected Buyer",
            "bot_handle": "@protectedbuyerbot",
        },
    )
    sale = Sale(
        buyer_id=buyer2.id,
        account_phone="+1234567890",
        account_country_iso="us",
        price_cents=100,
    )
    db_session.add(sale)
    db_session.commit()

    # Attempt delete -> must raise ConflictError to protect financial records
    with pytest.raises(ConflictError) as exc_info:
        buyers_service.delete_buyer(db_session, "protected_buyer")
    assert "Deactivate the buyer instead" in str(exc_info.value)


def test_check_buyer_health(db_session):
    buyer = buyers_service.create_buyer(
        db_session,
        {
            "key": "healthbuyer",
            "display_name": "Health Buyer",
            "bot_handle": "@healthbuyerbot",
        },
    )
    # Peer unpinned
    health = buyers_service.check_buyer_health(db_session, "healthbuyer")
    assert health["peer_pinned"] is False
    assert health["status"] == "unpinned"

    # Set peer_id
    buyer.peer_id = 99887766
    db_session.commit()

    # Peer pinned but no active seller conversation
    health2 = buyers_service.check_buyer_health(db_session, "healthbuyer")
    assert health2["peer_pinned"] is True
    assert health2["status"] == "unreachable"
    assert health2["connected"] is False
