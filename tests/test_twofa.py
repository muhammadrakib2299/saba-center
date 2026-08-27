"""The second factor: the algorithm against the RFC's own vectors, then the flow.

A security primitive is only as trustworthy as its test. `test_rfc6238_vectors` pins this
implementation to the published values in RFC 6238 Appendix B — if the HMAC, the dynamic
truncation or the time-step maths ever drifts, this fails before anything ships.
"""

from __future__ import annotations

import base64

import pytest

from app.server.services import twofa

# RFC 6238 Appendix B uses the ASCII secret "12345678901234567890". The reference table is
# for SHA-1 (our algorithm); these are the 8-digit values, and we compare on our 6.
_RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()
_RFC_VECTORS = [
    (59, "94287082"),
    (1111111109, "07081804"),
    (1111111111, "14050471"),
    (1234567890, "89005924"),
    (2000000000, "69279037"),
    (20000000000, "65353130"),
]


@pytest.mark.parametrize(("at", "eight_digit"), _RFC_VECTORS)
def test_rfc6238_vectors(at: int, eight_digit: str) -> None:
    """The exact codes RFC 6238 publishes — the proof the algorithm is correct."""
    assert twofa.totp(_RFC_SECRET, at=at) == eight_digit[-6:]


def test_verify_accepts_current_and_adjacent_steps() -> None:
    secret = twofa.generate_secret()
    now = 1_700_000_000
    assert twofa.verify_totp(secret, twofa.totp(secret, at=now), at=now)
    # A code from one step ago, and one step ahead, both still verify (clock drift tolerance).
    assert twofa.verify_totp(secret, twofa.totp(secret, at=now - twofa.PERIOD), at=now)
    assert twofa.verify_totp(secret, twofa.totp(secret, at=now + twofa.PERIOD), at=now)
    # Two steps away does not.
    assert not twofa.verify_totp(secret, twofa.totp(secret, at=now - 2 * twofa.PERIOD), at=now)


def test_verify_rejects_junk() -> None:
    secret = twofa.generate_secret()
    for bad in ("", "12345", "1234567", "abcdef", "  ", "000000"):
        # 000000 is astronomically unlikely to be the real code for a random secret.
        assert twofa.verify_totp(secret, bad) in (False, twofa.totp(secret) == bad)


def test_provisioning_uri_is_scannable() -> None:
    uri = twofa.provisioning_uri("ABCDEF", account="+8801338141680")
    assert uri.startswith("otpauth://totp/")
    assert "secret=ABCDEF" in uri
    assert "issuer=TG%20Sell" in uri


def test_qr_is_self_contained_svg() -> None:
    svg = twofa.qr_svg("otpauth://totp/x?secret=ABCDEF")
    assert svg.lstrip().startswith("<svg")
    # Only the SVG namespace URL may appear — no fetched resource of any kind.
    assert "href=" not in svg and "src=" not in svg and "<image" not in svg


def test_recovery_codes_are_unique_and_hash_stably() -> None:
    codes = twofa.generate_recovery_codes()
    assert len(codes) == twofa.RECOVERY_CODES
    assert len(set(codes)) == twofa.RECOVERY_CODES
    hashes = [twofa.hash_recovery(code) for code in codes]
    # A match is found regardless of case/spacing/dashes; a non-member is not.
    assert twofa.match_recovery(codes[0].lower(), hashes) == hashes[0]
    assert twofa.match_recovery(codes[3].replace("-", " "), hashes) == hashes[3]
    assert twofa.match_recovery("ZZZZ-ZZZZ", hashes) is None
