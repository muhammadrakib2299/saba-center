"""BOT - STAR's price channel, verbatim from the operator's own installation.

Every line here was read off `price_alerts` on 2026-09-03, where 972 rows carried 35 distinct
lines — the same thirty-five, re-read and re-failed once a minute since the channel was
attached. The buyer publishes prices continuously; the app could not read one of them, so its
column in the matrix was empty, routing could never rank it, and the bell carried a permanent
"prices have gone stale" about a feed that was never late.

The format is the fifth, and the only one that names the country in words. The country name is
not what the parser reads: the flag is, because a flag *is* an ISO code and a calling code is
not — `+7` is Kazakhstan and Russia both, and this list prices Kazakhstan.
"""

from __future__ import annotations

from app.server.domain.price_parsers import parse_line, parse_price_list

#: All 35 distinct lines, as published.
CHANNEL_LINES = [
    "-Afghanistan: 🇦🇫 - $0.30 - +93",
    "-Algeria: 🇩🇿 - $0.40 - +213",
    "-Algeria: 🇩🇿 - $0.45 - +213",
    "-Austria: 🇦🇹 - $0.70 - +43",
    "-Brazil: 🇧🇷 - $0.30 - +55",
    "-Burkina Faso: 🇧🇫 - $0.35 - +226",
    "-Colombia: 🇨🇴 - $0.15 - +57",
    "-Croatia: 🇭🇷 - $0.60 - +385",
    "-Croatia: 🇭🇷 - $0.80 - +385",
    "-Cuba: 🇨🇺 - $0.40 - +53",
    "-Estonia: 🇪🇪 - $0.65 - +372",
    "-Eswatini: 🇸🇿 - $0.40 - +268",
    "-France: 🇫🇷 - $1 - +33",
    "-Germany: 🇩🇪 - $1 - +49",
    "-Germany: 🇩🇪 - $1.10 - +49",
    "-Haiti: 🇭🇹 - $0.35 - +509",
    "-Hungary: 🇭🇺 - $0.80 - +36",
    "-Iceland: 🇮🇸 - $0.80 - +354",
    "-Italy: 🇮🇹 - $0.55 - +39",
    "-Kazakhstan: 🇰🇿 - $0.90 - +7",
    "-Kuwait: 🇰🇼 - $1.35 - +965",
    "-Kyrgyzstan: 🇰🇬 - $0.90 - +996",
    "-Martinique: 🇲🇶 - $0.30 - +596",
    "-Mauritania: 🇲🇷 - $0.45 - +222",
    "-Mexico: 🇲🇽 - $0.40 - +52",
    "-Nicaragua: 🇳🇮 - $0.45 - +505",
    "-Paraguay: 🇵🇾 - $0.60 - +595",
    "-Saudi Arabia: 🇸🇦 - $0.70 - +966",
    "-Sri Lanka: 🇱🇰 - $0.45 - +94",
    "-Thailand: 🇹🇭 - $0.30 - +66",
    "-Thailand: 🇹🇭 - $0.32 - +66",
    "-United Arab Emirates: 🇦🇪 - $1.40 - +971",
    "-United States: 🇺🇸 - $0.15 - +1",
    "-United States: 🇺🇸 - $0.17 - +1",
    "-Venezuela: 🇻🇪 - $0.80 - +58",
]


def test_every_line_the_channel_publishes_is_read() -> None:
    """Thirty-five of thirty-five. The whole point: none of them used to parse."""
    unread = [line for line in CHANNEL_LINES if parse_line(line) is None]
    assert unread == []


def test_the_flag_decides_the_country_not_the_calling_code() -> None:
    """`+7` belongs to Kazakhstan and Russia, and this list prices Kazakhstan.

    Reading the country off the dial code would file it under Russia and route Kazakh stock
    to whoever pays most for the wrong country.
    """
    quote = parse_line("-Kazakhstan: 🇰🇿 - $0.90 - +7")
    assert quote is not None
    assert quote.country_iso == "kz"
    assert quote.dial_code == "+7"
    assert quote.price_cents == 90


def test_the_amounts_are_read_in_cents() -> None:
    by_iso = {
        q.country_iso: q.price_cents for q in parse_price_list("\n".join(CHANNEL_LINES)).quotes
    }
    # A whole dollar with no decimal, and a two-decimal amount.
    assert by_iso["fr"] == 100
    assert by_iso["th"] == 32
    assert by_iso["ae"] == 140
    assert by_iso["us"] == 17


def test_a_repeated_country_keeps_the_last_price_posted() -> None:
    """The channel re-posts a country when its price moves; the later line wins.

    `parse_price_list` keys by ISO, so Croatia at $0.60 then $0.80 leaves $0.80 — which is the
    order the channel publishes in and the price the buyer is paying now.
    """
    result = parse_price_list("-Croatia: 🇭🇷 - $0.60 - +385\n-Croatia: 🇭🇷 - $0.80 - +385")
    assert [(q.country_iso, q.price_cents) for q in result.quotes] == [("hr", 80)]


def test_the_whole_list_leaves_nothing_unreadable() -> None:
    """No line is parsed *and* also reported as unreadable — that pair is what fed the flood."""
    result = parse_price_list("\n".join(CHANNEL_LINES))
    assert result.unparsed == []
    # 35 lines, 30 countries: Algeria, Croatia, Germany, Thailand and the United States are
    # each posted twice, which is how the channel publishes a price that has moved.
    assert len(result.quotes) == 30


def test_a_line_whose_flag_and_dial_disagree_is_refused() -> None:
    """A misread price routes stock to the wrong buyer, so disagreement is not a guess to make."""
    assert parse_line("-Croatia: 🇭🇷 - $0.80 - +49") is None


def test_the_other_four_formats_still_parse() -> None:
    """The fifth pattern must not have eaten a line one of the other four owns."""
    assert parse_line("🇺🇿+998–UZ: 0.40$") is not None
    assert parse_line("🇽🇰XK +383 → $1") is not None
    assert parse_line("1-🇫🇰 +500-FK: $8") is not None
    assert parse_line("+7 | 🇷🇺 | Russia | 1.4$") is not None
