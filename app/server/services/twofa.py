"""Time-based one-time passwords — the second factor after the passphrase.

The threat this actually addresses, stated plainly: someone who has learned the vault
passphrase but does not hold the operator's phone. On a loopback single-operator app that
is the whole of it, and it is real — a leaked or shoulder-surfed passphrase no longer opens
the app on its own.

**The secret is sealed with the passphrase-derived key**, so there is no circularity and no
plaintext factor on disk. Unlocking the vault with the passphrase is what makes the TOTP
secret *readable*; a live 6-digit code is then still required before the browser is granted a
session. The passphrase alone gets you a decryptable secret and nothing to do with it.

TOTP itself (RFC 6238 over HOTP/RFC 4226) is implemented here on the standard library —
`hmac`, `hashlib`, `base64` — rather than pulled in as a dependency. It is a short, exactly
specified algorithm, and `test_twofa.py` checks this implementation against the RFC's own
published test vectors, which is the only assurance that matters for a security primitive.
Comparisons are constant-time (`hmac.compare_digest`).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets as pysecrets
import struct
import time
from dataclasses import dataclass
from urllib.parse import quote

#: RFC 6238 defaults. 6 digits, 30-second step, SHA-1 — what every authenticator app assumes
#: when a provisioning URI omits them, so we neither send nor rely on the parameters.
DIGITS = 6
PERIOD = 30
_ISSUER = "TG Sell"

#: Accept the immediately-adjacent steps as well as the current one, so a code typed as its
#: window turns over, or a phone clock a few seconds off, still verifies. One step each way is
#: the usual, conservative tolerance.
_WINDOW = 1

#: How many recovery codes are minted at enrolment, and their alphabet. High-entropy
#: (~50 bits each), so a plain SHA-256 with a constant-time compare is the right store — there
#: is nothing to brute-force at that entropy, and argon2 would only slow an honest check.
RECOVERY_CODES = 10
_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no I/O/0/1
_RECOVERY_GROUPS = (4, 4)  # e.g. "K7QW-3MRT"


def generate_secret() -> str:
    """A fresh base32 TOTP secret, 160 bits — the RFC's recommended SHA-1 key length."""
    return base64.b32encode(pysecrets.token_bytes(20)).decode("ascii").rstrip("=")


def _hotp(secret_b32: str, counter: int) -> str:
    """One HOTP value (RFC 4226) for an explicit counter."""
    # Authenticator apps emit uppercase, un-padded base32; be lenient about both on the way in.
    padded = secret_b32.strip().replace(" ", "").upper()
    padded += "=" * (-len(padded) % 8)
    key = base64.b32decode(padded)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10**DIGITS)
    return str(code).zfill(DIGITS)


def totp(secret_b32: str, at: float | None = None) -> str:
    """The current code, for tests and for confirming enrolment."""
    now = int(at if at is not None else time.time())
    return _hotp(secret_b32, now // PERIOD)


def verify_totp(secret_b32: str, code: str, at: float | None = None) -> bool:
    """True when ``code`` is valid for the current step (± one), in constant time."""
    candidate = (code or "").strip().replace(" ", "")
    if len(candidate) != DIGITS or not candidate.isdigit():
        return False
    now = int(at if at is not None else time.time())
    step = now // PERIOD
    ok = False
    for drift in range(-_WINDOW, _WINDOW + 1):
        # No early return: check every window every time, so a valid code is not distinguished
        # from an invalid one by how long the comparison took.
        ok |= hmac.compare_digest(_hotp(secret_b32, step + drift), candidate)
    return ok


def provisioning_uri(secret_b32: str, *, account: str, issuer: str = _ISSUER) -> str:
    """The ``otpauth://`` URI an authenticator app scans."""
    label = quote(f"{issuer}:{account}")
    params = f"secret={secret_b32}&issuer={quote(issuer)}&digits={DIGITS}&period={PERIOD}"
    return f"otpauth://totp/{label}?{params}"


def qr_svg(uri: str) -> str:
    """The provisioning URI as an inline SVG string — pure-Python, no network, no raster.

    Returned to the browser and dropped straight into the DOM; the secret never becomes an
    image file on disk.
    """
    import io

    import segno

    # segno writes SVG as bytes; a BytesIO then a utf-8 decode gives the inline string.
    buffer = io.BytesIO()
    segno.make(uri, error="m").save(buffer, kind="svg", scale=4, border=2, xmldecl=False)
    return buffer.getvalue().decode("utf-8")


# --- recovery codes --------------------------------------------------------
def generate_recovery_codes() -> list[str]:
    """Human-typeable, single-use, high-entropy. Shown once; only hashes are kept."""
    codes: list[str] = []
    for _ in range(RECOVERY_CODES):
        raw = "".join(pysecrets.choice(_RECOVERY_ALPHABET) for _ in range(sum(_RECOVERY_GROUPS)))
        parts, index = [], 0
        for size in _RECOVERY_GROUPS:
            parts.append(raw[index : index + size])
            index += size
        codes.append("-".join(parts))
    return codes


def _normalise_recovery(code: str) -> str:
    return (code or "").strip().upper().replace(" ", "").replace("-", "")


def hash_recovery(code: str) -> str:
    return hashlib.sha256(_normalise_recovery(code).encode("ascii")).hexdigest()


def match_recovery(code: str, hashes: list[str]) -> str | None:
    """The stored hash a code matches, or ``None`` — constant-time against each candidate."""
    target = hash_recovery(code)
    for stored in hashes:
        if hmac.compare_digest(stored, target):
            return stored
    return None


@dataclass(frozen=True, slots=True)
class Enrolment:
    """What a fresh enrolment hands back: the secret to seal, its QR, and the recovery codes.

    The recovery codes are plaintext here and *only* here — the caller shows them once and
    stores their hashes. Nothing in this object is written to disk by this module.
    """

    secret: str
    uri: str
    svg: str
    recovery_codes: list[str]


def begin_enrolment(account: str) -> Enrolment:
    secret = generate_secret()
    uri = provisioning_uri(secret, account=account)
    return Enrolment(
        secret=secret,
        uri=uri,
        svg=qr_svg(uri),
        recovery_codes=generate_recovery_codes(),
    )
