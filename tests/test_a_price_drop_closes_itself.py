"""A price drop closes itself when the price comes back, and reading its notice closes it too.

The manual-work audit's item 7 (§255). Three of the alert kinds close themselves: a *delisted*
country when it returns in a whole list, *no_reply* when the bot answers, *parse_failed* when a
later pass reads the line. Two never did:

* **``price_drop``** — raised when a buyer cuts a country by more than the Site Settings
  percentage, one open per buyer and country (§192), and then open for good. On this machine,
  2026-09-18: **8** of them — every one still below where it fell from, so real cuts, and
  nothing that reading them could close.
* **``short_list``** — raised when a bot's answer carries a fraction of what the same buyer
  published before, so the sweep does not delist half the world. The next whole answer is the
  proof that the short one was a delivery fault, and nothing read it that way.

And **nothing could close one by hand**. ``POST /prices/alerts/{id}/ack`` was built, and the
client defined it — twice — and no screen called it since the Prices page's *Needs a look*
strip went (§172). Marking the bell's notice read wrote to that browser's storage and nowhere
else, so the bell's own *A buyer cut its price* stood in the list for ever.

Why it matters beyond the bell: the schedule page's own design (``docs/TODO.md``) refuses to
fire a plan over *an unacknowledged price_drop alert standing for that country* — a guard that
can only be as good as the alerts are current.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.server.api.schemas import NoticeOut
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, PriceAlert
from app.server.services import notifications
from app.server.services.pricing import ingest_price_list
from tests.conftest import TEST_PASSPHRASE

HEADERS = {"X-Requested-With": "tg-sell"}


def _buyer(session) -> Buyer:
    buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
    if buyer is None:
        buyer = Buyer(
            key="tglion",
            display_name="TG-LioN | API",
            bot_handle="@tglion",
            peer_id=555,
            active=True,
        )
        session.add(buyer)
        session.flush()
    return buyer


def _say(cents: int, *, minutes: int, iso: str = "sy", dial: int = 963) -> None:
    """The buyer answers its price command with one country at ``cents``."""
    with session_scope() as session:
        ingest_price_list(
            session,
            _buyer(session),
            f"+{dial}–{iso.upper()}: {cents / 100:.2f}$",
            source="command",
            observed_at=utcnow() + timedelta(minutes=minutes),
        )


def _alerts(code: str = "price_drop") -> list[PriceAlert]:
    with session_scope() as session:
        rows = list(
            session.scalars(
                select(PriceAlert).where(PriceAlert.code == code).order_by(PriceAlert.id)
            )
        )
        session.expunge_all()
        return rows


def _open(code: str = "price_drop") -> list[PriceAlert]:
    return [alert for alert in _alerts(code) if alert.acknowledged_at is None]


# ------------------------------------------------------------------- it closes itself


def test_a_drop_closes_when_the_price_is_back_where_it_fell_from(data_dir) -> None:
    _say(90, minutes=0)
    _say(50, minutes=1)
    [raised] = _open()
    assert (raised.from_cents, raised.to_cents) == (90, 50), "the premise"

    _say(90, minutes=2)

    assert _open() == []
    [closed] = _alerts()
    assert closed.acknowledged_at is not None


def test_a_rise_past_where_it_fell_from_closes_it_too(data_dir) -> None:
    _say(90, minutes=0)
    _say(50, minutes=1)
    _say(120, minutes=2)

    assert _open() == []


def test_a_price_already_back_is_answered_by_the_next_look(data_dir) -> None:
    """A cut whose price came back before this existed: the price is observed *unchanged* from
    then on, so a check made only on a change would never reach it. Every observation that
    stands is asked."""
    _say(90, minutes=0)
    _say(50, minutes=1)
    with session_scope() as session:
        # The world as the deployment finds it: back at $0.90, the alert still open.
        from app.server.infra.models import BuyerCountryPrice

        row = session.scalar(select(BuyerCountryPrice).where(BuyerCountryPrice.country_iso == "sy"))
        row.price_cents = 90
    assert len(_open()) == 1, "the premise"

    _say(90, minutes=2)

    assert _open() == []


def test_half_way_back_is_still_a_drop(data_dir) -> None:
    """The alert says *fell from $0.90*; $0.70 has not undone that, and closing it would hide
    a cut the operator has not seen."""
    _say(90, minutes=0)
    _say(50, minutes=1)
    _say(70, minutes=2)

    [still] = _open()
    assert (still.from_cents, still.to_cents) == (90, 50)


def test_a_second_fall_after_a_recovery_is_a_new_alert(data_dir) -> None:
    """One open per buyer and country (§192) is about the *same* fall. A recovery ends it."""
    _say(90, minutes=0)
    _say(50, minutes=1)
    _say(90, minutes=2)
    _say(40, minutes=3)

    [fresh] = _open()
    assert (fresh.from_cents, fresh.to_cents) == (90, 40)
    assert len(_alerts()) == 2


def test_a_recovery_in_one_country_leaves_another_countrys_drop_alone(data_dir) -> None:
    _say(90, minutes=0)
    _say(80, minutes=0, iso="th", dial=66)
    _say(50, minutes=1)
    _say(30, minutes=1, iso="th", dial=66)

    _say(90, minutes=2)

    [left] = _open()
    assert left.country_iso == "th"


# ------------------------------------------------------------------ a short list ends


#: Ten real dial codes, in the shape `parse_price_list` reads (`+963–SY: 0.50$`).
DIAL = {
    "sy": 963,
    "th": 66,
    "fk": 500,
    "xk": 383,
    "sn": 221,
    "bn": 673,
    "nr": 674,
    "iq": 964,
    "ve": 58,
    "kz": 7,
}


def _answer(isos: list[str], *, minutes: int) -> None:
    with session_scope() as session:
        ingest_price_list(
            session,
            _buyer(session),
            "\n".join(f"+{DIAL[iso]}–{iso.upper()}: 0.50$" for iso in isos),
            source="command",
            full_list=True,
            observed_at=utcnow() + timedelta(minutes=minutes),
        )


def test_a_short_list_closes_when_a_whole_one_comes_back(data_dir) -> None:
    everything = list(DIAL)
    _answer(everything, minutes=0)
    _answer(everything[:3], minutes=1)
    assert len(_open("short_list")) == 1, "the premise: a fraction of the list raised it"

    _answer(everything, minutes=2)

    assert _open("short_list") == []


def test_a_list_still_short_keeps_it_open(data_dir) -> None:
    everything = list(DIAL)
    _answer(everything, minutes=0)
    _answer(everything[:3], minutes=1)
    _answer(everything[:4], minutes=2)

    assert len(_open("short_list")) == 1


# ---------------------------------------------------- the notice acknowledges its alerts


def test_the_standing_notice_names_the_alerts_it_stands_for(data_dir) -> None:
    _say(90, minutes=0)
    _say(50, minutes=1)
    [alert] = _open()

    with session_scope() as session:
        [notice] = [n for n in notifications.collect(session) if n["key"] == "price_drops"]
    assert notice["alert_ids"] == [alert.id]


def test_the_news_item_for_a_cut_names_its_alert(data_dir) -> None:
    _say(90, minutes=0)
    _say(50, minutes=1)
    [alert] = _open()

    with session_scope() as session:
        [item] = [n for n in notifications.news(session) if n.key == f"price_drop:{alert.id}"]
    assert item.as_dict()["alert_ids"] == [alert.id]


def test_a_notice_reaches_the_browser_with_everything_it_carries() -> None:
    """``NoticeOut`` declared neither the numbers nor, now, the alerts — and pydantic drops
    what a model does not declare. ``Notice.phones`` has been *"so it can be checked against a
    row rather than believed"* since it was written, and no response ever carried it."""
    notice = notifications.Notice(
        key="k",
        severity="warning",
        title="t",
        detail="d",
        to="/prices",
        phones=["584244951134"],
        alert_ids=[7],
    )
    out = NoticeOut(**notice.as_dict()).model_dump()
    assert out["phones"] == ["584244951134"]
    assert out["alert_ids"] == [7]


def test_reading_the_notice_acknowledges_what_it_stands_for(client) -> None:
    unlocked = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert unlocked.status_code == 200, unlocked.text
    _say(90, minutes=0)
    _say(50, minutes=1)
    _say(80, minutes=0, iso="th", dial=66)
    _say(30, minutes=1, iso="th", dial=66)
    ids = [alert.id for alert in _open()]
    assert len(ids) == 2

    response = client.post("/api/v1/prices/alerts:ack", json={"ids": ids}, headers=HEADERS)

    assert response.status_code == 200, response.text
    assert response.json()["acknowledged"] == 2
    assert _open() == []
    notices = client.get("/api/v1/notifications", headers=HEADERS).json()
    assert "price_drops" not in [notice["key"] for notice in notices]


def test_acknowledging_twice_is_harmless(client) -> None:
    """The bell sends what it was shown; a second tab, or a second click, sends it again."""
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS)
    _say(90, minutes=0)
    _say(50, minutes=1)
    [alert] = _open()

    first = client.post("/api/v1/prices/alerts:ack", json={"ids": [alert.id]}, headers=HEADERS)
    again = client.post("/api/v1/prices/alerts:ack", json={"ids": [alert.id]}, headers=HEADERS)

    assert first.json()["acknowledged"] == 1
    assert again.status_code == 200
    assert again.json()["acknowledged"] == 0
    [closed] = _alerts()
    assert closed.acknowledged_at is not None
