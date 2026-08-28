"""The two price channels, as the operator captured them on 2026-08-29.

Verbatim samples, including the noise: NewOne posts several countries per message with a rule
of dashes between them, sometimes drops the ``$``, and interleaves payout notices, scam
warnings and status words; TG-Lion's channel writes the dial code first and the amount last,
and prints ``?`` where it has no flag.
"""

from __future__ import annotations

from app.server.domain.price_parsers import parse_line, parse_price_list

NEWONE_POSTS = [
    "+992 | Tajikistan | 0.35$ | 🇹🇯\n------------------------------",
    "+961 | Lebanon | 0.55$ | 🇱🇧\n---------------------------\n+964 | Iraq | 2.10$ | 🇮🇶\n------------------------",
    "Withdrawal requests accepted.\n\nThe money has been deposited for everyone.\n\nMethods of withdrawing money🪙\nTRX TRC 20 OPEN 🪙\nUSDT BEP 20 OPEN 🪙",
    "+52 | Mexico | 0.47$ | 🇲🇽\n------------------------\n+231 | Liberia | 0.38$ | 🇱🇷\n--------------------------\n+60 | Malaysia | 0.40$ | 🇲🇾\n---------------------------",
    "TTdtgfUZThgFWr11ZJgCgQuGfjy8oAjyDd\n\n7194233679\n7505249834\n\n0xbe0433c963cec918428f05649f2bd52fae80aa15\n\nBlock all of this person's associates. This person recovers accounts. He is a scammer.",
    "+39 | Italy | 0.40$ | 🇮🇹\n-----------------------\nRisk control",
    "+964 | Iraq | 3.10 | 🇮🇶\n------------------------",
    "+98 | Iran | 0.36$ | 🇮🇷\n-----------------------\nTime 2h",
    "Open again",
    "Open\nRisk control active for this country",
    "+380 | Ukraine | 1.70$ | 🇺🇦\n---------------------------\n+268 | Eswatini | 0.50$ | 🇸🇿\n----------------------------\n+43 | Austria | 0.70$ | 🇦🇹\n--------------------------\n+971 | Emirates | 1.60$ | 🇦🇪\n----------------------------------------\n+505 | Nicaragua | 0.50$ | 🇳🇮\n-----------------------------\n+590 | Guadeloupe | 0.70$ | 🇬🇵\n------------------------------\n\n\n+39 | Italy | 0.65$ | 🇮🇹\n-----------------------\nRisk control",
]

TGLION_POSTS = [
    "+966 | 🇸🇦 | Saudi Arabia | 2.5$\n+-----------+-------------+----------+----------|\n\n@TGLionAPI_bot",
    "+92 | 🇵🇰 | Pakistan | 0.30$\n+-----------+-------------+----------+----------|\n\n@TGLionAPI_bot",
    "+1 | 🇺🇸 | United States | 0.25$\n+-----------+-------------+----------+----------|\n\n@TGLionAPI_bot",
    "+972 | ? | Israel | 0.55$\n+-----------+-------------+----------+----------|\n\n@TGLionAPI_bot",
    "+965 | 🇰🇼 | Kuwait | 3$\n+-----------+-------------+----------+----------|\n\n@TGLionAPI_bot",
    "+420 | 🇨🇿 | Czech | 1$\n+-----------+-------------+----------+----------|\n\n@TGLionAPI_bot",
]


def _quotes(text: str) -> dict[str, int]:
    return {q.country_iso: q.price_cents for q in parse_price_list(text).quotes}


def test_newone_posts_read_every_country_and_nothing_else() -> None:
    read: dict[str, int] = {}
    noise = 0
    for post in NEWONE_POSTS:
        result = parse_price_list(post)
        assert result.unparsed == [], (
            f"nothing in a NewOne post should be flagged: {result.unparsed}"
        )
        if not result.quotes:
            noise += 1
        read.update({q.country_iso: q.price_cents for q in result.quotes})
    assert noise == 4, "the payout notice, the scam warning and the two status posts carry no price"
    assert read["tj"] == 35 and read["lb"] == 55
    assert read["mx"] == 47 and read["lr"] == 38 and read["my"] == 40
    assert read["ua"] == 170 and read["sz"] == 50 and read["at"] == 70
    assert read["ae"] == 160 and read["ni"] == 50 and read["gp"] == 70
    assert read["ir"] == 36


def test_newone_reads_a_price_that_dropped_its_currency_mark() -> None:
    assert _quotes("+964 | Iraq | 3.10 | 🇮🇶\n------------------------") == {"iq": 310}
    assert _quotes("+964 | Iraq | 3.35 | 🇮🇶") == {"iq": 335}
    # A bare integer stays ambiguous with a dial code and is left alone.
    assert parse_line("+964 | Iraq | 3 | 🇮🇶") is None


def test_the_last_line_wins_when_a_post_prices_one_country_twice() -> None:
    post = NEWONE_POSTS[-1]
    assert _quotes(post)["it"] == 65


def test_a_status_word_under_a_price_does_not_change_it() -> None:
    assert _quotes("+39 | Italy | 0.55$ | 🇮🇹\n-----------------------\nRisk control") == {"it": 55}
    assert _quotes("+98 | Iran | 0.36$ | 🇮🇷\n-----------------------\nTime 2h") == {"ir": 36}


def test_tglion_posts_read_dial_first_amount_last() -> None:
    read: dict[str, int] = {}
    for post in TGLION_POSTS:
        result = parse_price_list(post)
        assert result.unparsed == [], result.unparsed
        assert len(result.quotes) == 1, "one country per post"
        read.update({q.country_iso: q.price_cents for q in result.quotes})
    assert read == {"sa": 250, "pk": 30, "us": 25, "il": 55, "kw": 300, "cz": 100}


def test_a_missing_flag_falls_back_to_the_dial_code_when_it_is_unambiguous() -> None:
    quote = parse_line("+972 | ? | Israel | 0.55$")
    assert quote is not None and (quote.country_iso, quote.dial_code) == ("il", "+972")
    # +1 is a dozen territories; the flag is what settles it.
    quote = parse_line("+1 | 🇺🇸 | United States | 0.25$")
    assert quote is not None and quote.country_iso == "us"
    assert parse_line("+1 | ? | United States | 0.25$") is None


def test_the_table_rule_and_the_bot_handle_are_not_prices() -> None:
    assert (
        parse_price_list(
            "+-----------+-------------+----------+----------|\n\n@TGLionAPI_bot"
        ).quotes
        == []
    )
