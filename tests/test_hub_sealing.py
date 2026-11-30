"""D189, D223: sealed files, bundles, the file store's keys and the blind index -- and the rules
that make a bundle an account. Pure: no database, no files."""

from __future__ import annotations

import json
import struct

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from app.hub import make_keys
from app.hub.account_checks import judge
from app.hub.sealing import (
    MasterKey,
    SealError,
    blind_index,
    bundle,
    decrypt_file,
    encrypt_file,
    seal,
    sealed_kid,
    unbundle,
    unseal,
    x25519_public_raw,
)

SESSION = b"SQLite format 3\x00" + b"\x00" * 64


def _account(phone: str = "8801712345678", sidecar: dict | None = None) -> list[tuple[str, bytes]]:
    files = [(f"{phone}.session", SESSION)]
    if sidecar is not None:
        files.append((f"{phone}.json", json.dumps(sidecar).encode()))
    return files


def test_a_sealed_bundle_opens_with_the_key_it_names_and_no_other() -> None:
    intake, other = X25519PrivateKey.generate(), X25519PrivateKey.generate()
    data = bundle(_account(sidecar={"phone": "8801712345678"}))

    sealed = seal(data, intake.public_key(), "i1")

    assert sealed_kid(sealed) == "i1"
    assert unseal(sealed, {"i1": intake}) == data
    with pytest.raises(SealError, match="another key"):
        unseal(sealed, {"i1": other})
    with pytest.raises(SealError, match="does not hold"):
        unseal(sealed, {"i2": intake})


def test_a_sealed_file_changed_by_one_byte_does_not_open() -> None:
    intake = X25519PrivateKey.generate()
    sealed = bytearray(seal(bundle(_account()), intake.public_key(), "i1"))
    for at in (6, len(sealed) // 2, len(sealed) - 1):  # the header, the body, the tag
        changed = bytearray(sealed)
        changed[at] ^= 0x01
        with pytest.raises(SealError):
            unseal(bytes(changed), {"i1": intake})
    with pytest.raises(SealError):
        unseal(b"not sealed at all", {"i1": intake})


def test_two_seals_of_one_bundle_differ() -> None:
    intake = X25519PrivateKey.generate()
    data = bundle(_account())
    assert seal(data, intake.public_key(), "i1") != seal(data, intake.public_key(), "i1")


def test_a_bundle_reads_back_and_refuses_what_is_not_one() -> None:
    files = _account(sidecar={"phone": "8801712345678"})
    assert unbundle(bundle(files)) == files
    good = bundle(files)
    with pytest.raises(SealError):
        unbundle(good + b"extra")
    with pytest.raises(SealError):
        unbundle(good[:-1])
    with pytest.raises(SealError):
        bundle([])
    for name in ("../8801712345678.session", "dir/8801712345678.session", ".."):
        with pytest.raises(SealError):
            unbundle(bundle([(name, SESSION)]))
    with pytest.raises(SealError, match="twice"):
        unbundle(bundle([("a.session", SESSION), ("a.session", SESSION)]))


def _raw_bundle(header: bytes, body: bytes = b"") -> bytes:
    """A bundle as a sender of any kind might write it: the magic, the header's size, the
    header as given, the files."""
    good = bundle(_account())
    return good[:4] + struct.pack(">I", len(header)) + header + body


def test_a_bundle_of_another_shape_is_refused_not_a_crash() -> None:
    """A list for a header, an entry that is not an object, a header nested past what the
    parser follows: each raised something other than a refusal, and the batch it came in failed
    whole (the audit of 2026-11-30, H-INTAKE-6)."""
    shapes = {
        "a list": b"[1, 2]",
        "an entry that is not an object": json.dumps({"v": 1, "files": [1]}).encode(),
        # Inside the header's 4 KiB: as deep as the parser is asked to follow.
        "nested too deep": b"[" * 2_000 + b"]" * 2_000,
    }
    for shape, header in shapes.items():
        with pytest.raises(SealError):
            unbundle(_raw_bundle(header))
        assert shape


def test_a_number_in_other_digits_is_not_one() -> None:
    """`isdigit` takes Arabic-Indic and Devanagari digits; the hub seals a number as ASCII."""
    verdict = judge([("\u0668\u0668\u0660\u0661\u0667\u0661\u0662.session", SESSION)])
    assert verdict.kind == "rejected"
    deep = judge(
        [
            ("8801712345678.session", SESSION),
            # Inside a sidecar's 64 KiB.
            ("8801712345678.json", b"[" * 32_000 + b"]" * 32_000),
        ]
    )
    assert deep.kind == "rejected"


def test_a_data_key_is_wrapped_for_one_account_by_one_master_key() -> None:
    master = MasterKey("m1", b"k" * 32)
    stored, data_key = encrypt_file(b"the bundle", account="acc-1")

    wrapped = master.wrap(data_key, account="acc-1")

    assert (
        decrypt_file(stored, master.unwrap(wrapped, account="acc-1"), account="acc-1")
        == b"the bundle"
    )
    with pytest.raises(SealError):
        master.unwrap(wrapped, account="acc-2")
    with pytest.raises(SealError):
        MasterKey("m1", b"x" * 32).unwrap(wrapped, account="acc-1")
    with pytest.raises(SealError):
        decrypt_file(stored, data_key, account="acc-2")
    assert b"the bundle" not in stored


def test_a_number_is_sealed_for_its_account_and_its_index_is_keyed() -> None:
    master = MasterKey("m1", b"k" * 32)
    sealed = master.seal_number("8801712345678", account="acc-1")
    assert "8801712345678" not in sealed
    assert master.open_number(sealed, account="acc-1") == "8801712345678"
    index = blind_index("8801712345678", b"b" * 32)
    assert index == blind_index("8801712345678", b"b" * 32)
    assert index != blind_index("8801712345678", b"c" * 32)
    assert index != blind_index("8801712345679", b"b" * 32)


def test_the_importers_rules_judge_a_bundle() -> None:
    good = judge(_account(sidecar={"phone": "+880 1712-345678"}))
    assert (good.kind, good.phone, good.country) == ("account", "8801712345678", "BD")
    assert judge(_account()).kind == "account"  # a sidecar is not required

    other = judge(_account(sidecar={"phone": "4479001234567"}))
    assert (other.kind, other.phone) == ("quarantined", "8801712345678")

    cases = {
        "not a session": [("8801712345678.session", b"plain text")],
        "two sessions": [*_account(), ("8801712345679.session", SESSION)],
        "a stranger file": [*_account(), ("readme.txt", b"hi")],
        "no number": [("my-account.session", SESSION)],
        "a sidecar of another name": [("8801712345678.session", SESSION), ("880.json", b"{}")],
        "a sidecar that is not JSON": [
            ("8801712345678.session", SESSION),
            ("8801712345678.json", b"{"),
        ],
        "a sidecar that is a list": [
            ("8801712345678.session", SESSION),
            ("8801712345678.json", b"[]"),
        ],
    }
    for case, files in cases.items():
        verdict = judge(files)
        assert verdict.kind == "rejected", case
        assert verdict.reason, case


def test_the_keys_are_made_once_and_only_those_missing() -> None:
    lines = make_keys.made(set())
    names = [line.split("=", 1)[0] for line in lines]
    assert names == [
        "HUB_INTAKE_PRIVATE_KEY",
        "HUB_INTAKE_PUBLIC_KEY",
        "HUB_SIGNING_KEY",
        "HUB_SIGNING_PUBLIC_KEY",
        "HUB_MASTER_KEY",
        "HUB_BLIND_KEY",
    ]
    assert make_keys.made(set(names)) == []
    assert [line.split("=", 1)[0] for line in make_keys.made(set(names) - {"HUB_BLIND_KEY"})] == [
        "HUB_BLIND_KEY"
    ]
    # The intake pair is a pair.
    values = dict(line.split("=", 1) for line in lines)
    from app.hub.sealing import b64, x25519_private

    private = x25519_private(values["HUB_INTAKE_PRIVATE_KEY"])
    assert b64(x25519_public_raw(private)) == values["HUB_INTAKE_PUBLIC_KEY"]
