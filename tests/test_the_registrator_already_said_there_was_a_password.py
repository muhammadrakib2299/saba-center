"""A sidecar that says `twofa_protected` is believed, and stops a number being sold blind.

**Found 2026-09-15**, reading all 964 sidecars in this installation's vault against the
`accounts` rows they produced. `parse_sidecar` maps **14** fields; the registrator writes
**63**, and `account_files.PENDING_KEYS` already names the interesting ones *"what is still
owed on this account"* — but nothing ever acted on any of them.

`twofa_present` was derived from one thing: whether the sidecar carried a `twoFA` **password
string**. A registrator that knows the account has a cloud password but does not hold it
writes `twofa_protected: true` and leaves `twoFA` empty — and **283 accounts on this machine
are exactly that**, every one imported as `twofa_present = 0`.

**What this is not.** It is not stock recovery: Telegram has since answered `dead` for 274 of
those 283, so their sessions are gone and the password is moot. The value is *knowing before
dialling*. On the night this was written the only live account on the installation was
discovered mid-sale, by TG GET refusing it — an offer spent to learn something a file on disk
could have said. (That number's own sidecar carries neither key, so it would not have been
caught either; this is about the population, not about that one.)

**Telegram still decides** (**D41**). This only changes what the app believes *before* it has
asked, so a registrator that was wrong costs one verification and nothing else.
"""

from __future__ import annotations

from app.server.domain.sidecar import parse_sidecar

BASE = {"phone": "584248712668", "app_id": 6, "app_hash": "x" * 32}


def test_a_protected_flag_is_believed_when_no_password_is_held() -> None:
    sidecar = parse_sidecar({**BASE, "twoFA": "", "twofa_protected": True})
    assert sidecar.twofa_present is True
    assert sidecar.twofa == "" or not sidecar.twofa, "believing it is not inventing a password"


def test_a_password_string_still_means_a_password() -> None:
    """The original rule, untouched: a sidecar that hands over the password says so by doing it."""
    sidecar = parse_sidecar({**BASE, "twoFA": "hunter2"})
    assert sidecar.twofa_present is True
    assert sidecar.twofa == "hunter2"


def test_a_flag_that_says_no_is_not_a_password() -> None:
    for value in (False, "false", "False", 0, "0", "", None):
        sidecar = parse_sidecar({**BASE, "twoFA": "", "twofa_protected": value})
        assert sidecar.twofa_present is False, f"{value!r} read as a password"


def test_a_sidecar_that_says_nothing_says_nothing() -> None:
    """The commonest shape in this vault, and the one that must not change."""
    assert parse_sidecar({**BASE, "twoFA": ""}).twofa_present is False
    assert parse_sidecar(BASE).twofa_present is False


def test_the_registrators_own_spellings_are_read() -> None:
    """Three spellings appear across this stock; the parser has always been tolerant here."""
    for key in ("twofa_protected", "twoFA_protected"):
        assert parse_sidecar({**BASE, "twoFA": "", key: True}).twofa_present is True
    assert parse_sidecar({**BASE, "twoFA": "", "twofa_protected": "true"}).twofa_present is True
