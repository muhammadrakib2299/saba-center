# ruff: noqa: F811 — see the import of `client` below
"""Every PC dials an account as the same device — the one it was signed in on.

The operator, 2026-11-18: *"ensure same parameter use during access from every pc sessions
easily access"*.

What Telegram is told about the device goes out with every connection (``initConnection``).
The file's own values were replayed for five of its fields. Two things were not the same from
one dial, or one PC, to the next:

* **The language pack was never sent.** ``lang_pack`` is in ``sidecar.FINGERPRINT_KEYS`` so
  that a re-dial does not look like a different machine, and Telethon builds the request with
  ``lang_pack=''`` whatever it is given — its constructor takes no such argument. The stock is
  signed in under the official Android ``api_id`` by an app that said ``android`` (273 of 275
  accounts on the operator's PC): the same key, presented by a different client, on every dial.
  It is replayed now, as written.
* **A file that names no device was dialled as** ``Desktop`` · ``Windows`` · ``1.0`` — a Windows
  desktop under an Android ``api_id``, on an app version that does not exist. It is given a
  phone now, picked by the number alone, so it is the same phone from any PC, in any delivery,
  on any day — and the importer writes it into the stored sidecar, so it travels with the pair.

No network: the library's own client is built and never connected.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select
from test_a_thin_sidecar_borrows_the_deliverys_api_credentials import THIN
from test_the_registrator_reset_timer_is_read_at_import import (
    _forge_session,
    _pair,
    _run_import,
    client,  # noqa: F401
)

from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.infra.telegram import telethon_gateway as adapter
from app.server.infra.telegram.gateway import AccountCredential, ProxySpec
from app.server.infra.telegram.telethon_gateway import TelethonGateway
from app.server.infra.vault import Vault
from app.server.services import importing
from app.server.services.importing import DEVICE_MARK, STABLE_DEVICES, stable_device

EXIT = ProxySpec(kind="socks5", host="gate.example", port=1000, username="u", password="p")

#: What the registrator writes for a number it signed in.
ON_THE_FILE = {
    "device": "Realme RMX3830",
    "sdk": "SDK 32",
    "app_version": "12.9.4 (69912)",
    "lang_code": "en",
    "system_lang_code": "en-lc",
    "lang_pack": "android",
}

THIN_NUMBER = "5355042651"
#: The phone that number gets, written out: a pick that came from Python's own ``hash()`` —
#: salted per process — or from the delivery would not be this one twice.
ITS_PHONE = {
    "device": "Xiaomi 12 Lite NE",
    "sdk": "SDK 31",
    "app_version": "13.0.0 (70129)",
    "lang_code": "en",
    "system_lang_code": "en-us",
    "lang_pack": "android",
}


# ------------------------------------------------------------------ what the dial sends


@pytest.fixture(autouse=True)
def _no_pack_refused_yet():
    """What Telegram has refused is remembered for the life of the process — not of a test."""
    adapter._REFUSED_LANG_PACKS.clear()
    yield
    adapter._REFUSED_LANG_PACKS.clear()


def _credential(tmp_path: Path, fingerprint: dict, name: str = "account") -> AccountCredential:
    return AccountCredential(
        phone="14730000001",
        session_path=tmp_path / f"{name}.session",
        api_id=6,
        api_hash="eb06d4abfb49dc3eeb1aeb98ae0f581e",
        device_fingerprint=fingerprint,
        proxy=EXIT,
    )


async def test_a_pack_telegram_refuses_is_dropped_and_the_dial_goes_on(tmp_path, monkeypatch):
    """The replay cannot be tried against Telegram from a test, so being wrong about it must
    cost nothing: a refusal at the connect is answered by connecting once more exactly as every
    dial did before — no pack — and that pack is not offered again while the app runs."""
    import telethon
    from telethon import errors

    connects: list[str] = []

    async def connect(self) -> None:
        connects.append(self._init_request.lang_pack)
        if self._init_request.lang_pack:
            raise errors.ConnectionLangPackInvalidError(request=None)

    monkeypatch.setattr(telethon.TelegramClient, "connect", connect)

    session = await TelethonGateway().account_session(_credential(tmp_path, ON_THE_FILE))

    assert connects == ["android", ""], "the dial did not go on without the pack"
    assert session._client._init_request.lang_pack == ""
    # The device itself is still the file's: only the pack was dropped.
    assert session._client._init_request.device_model == "Realme RMX3830"
    session._client.session.close()

    # One refusal is the answer for every account with that pack: the next is not asked.
    connects.clear()
    other = await TelethonGateway().account_session(_credential(tmp_path, ON_THE_FILE, "other"))
    assert connects == [""], "a pack Telegram had refused was sent again"
    other._client.session.close()


async def _what_is_sent(tmp_path: Path, monkeypatch, fingerprint: dict):
    """Build the adapter's real client for this fingerprint — never connected — and hand back
    the ``initConnection`` request it would open every connection with."""
    import telethon

    async def no_dial(self) -> None:
        return None

    monkeypatch.setattr(telethon.TelegramClient, "connect", no_dial)
    session = await TelethonGateway().account_session(_credential(tmp_path, fingerprint))
    try:
        return session._client._init_request
    finally:
        session._client.session.close()


async def test_the_language_pack_on_the_file_is_sent(tmp_path, monkeypatch):
    sent = await _what_is_sent(tmp_path, monkeypatch, ON_THE_FILE)

    assert sent.lang_pack == "android", "the registrator's app said android; this dial did not"


async def test_every_field_the_file_names_is_sent_as_written(tmp_path, monkeypatch):
    """The whole device, on every dial — the same from any PC that holds the file."""
    sent = await _what_is_sent(tmp_path, monkeypatch, ON_THE_FILE)

    assert (sent.device_model, sent.system_version, sent.app_version) == (
        "Realme RMX3830",
        "SDK 32",
        "12.9.4 (69912)",
    )
    assert (sent.lang_code, sent.system_lang_code, sent.lang_pack) == ("en", "en-lc", "android")
    assert sent.api_id == 6


async def test_a_file_that_names_no_language_pack_sends_none(tmp_path, monkeypatch):
    """Sent as written means an older file, which wrote none, is dialled as it always was."""
    older = {key: value for key, value in ON_THE_FILE.items() if key != "lang_pack"}

    sent = await _what_is_sent(tmp_path, monkeypatch, older)

    assert sent.lang_pack == ""


def test_the_library_still_sends_no_language_pack_by_itself(tmp_path):
    """Why the replay exists, read from the library that is installed: it takes no such
    argument and builds the request without one. If this fails the replay may be redundant."""
    import inspect

    import telethon

    assert "lang_pack" not in inspect.signature(telethon.TelegramClient.__init__).parameters
    built = telethon.TelegramClient(str(tmp_path / "plain.session"), 6, "hash")
    try:
        assert built._init_request.lang_pack == ""
    finally:
        built.session.close()


# ------------------------------------------------------------------ a file with no device


def test_a_number_always_gets_the_same_phone():
    assert stable_device(THIN_NUMBER, 6) == ITS_PHONE
    assert stable_device(THIN_NUMBER, 6) == stable_device(THIN_NUMBER, 6)
    # Android's other official id reads the same list.
    assert stable_device(THIN_NUMBER, 4) == ITS_PHONE


def test_it_is_one_of_the_registrators_own_phones():
    phone = stable_device("996771956452", 6)

    assert (phone["device"], phone["sdk"]) in STABLE_DEVICES


def test_no_android_phone_under_another_apps_id():
    """A phone reported under Telegram Desktop's id would be the mismatch this removes."""
    assert stable_device(THIN_NUMBER, 2040) == {}
    assert stable_device(THIN_NUMBER, None) == {}


def test_the_list_is_only_ever_added_to():
    """The pick is an index into it: reordering or removing an entry hands a different phone
    to a number that already has one on another PC. New phones go on the end."""
    assert STABLE_DEVICES[:12] == (
        ("Vivo X90", "SDK 33"),
        ("Xiaomi 22041216C", "SDK 31"),
        ("Motorola Moto G50 5G", "SDK 34"),
        ("Samsung Galaxy M13 5G", "SDK 33"),
        ("Samsung SM-A245FDSN", "SDK 34"),
        ("Samsung Galaxy M23", "SDK 34"),
        ("Motorola XT2201-2", "SDK 31"),
        ("Xiaomi M2103K19PY", "SDK 31"),
        ("Realme 10", "SDK 34"),
        ("Xiaomi 12 Lite NE", "SDK 31"),
        ("Realme 9 Pro", "SDK 33"),
        ("Xiaomi Black Shark 5 Pro", "SDK 31"),
    )


# ------------------------------------------------------------------ at the import


def _thin(folder: Path, phone: str) -> None:
    _forge_session(folder / f"{phone}.session")
    (folder / f"{phone}.json").write_text(json.dumps({"phone": phone, **THIN}))


def _stored(phone: str) -> dict:
    return json.loads(Vault().sidecar_path(phone).read_text(encoding="utf-8-sig"))


def _fingerprint_of(phone: str) -> dict:
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account is not None
        return dict(account.device_fingerprint or {})


@pytest.mark.parametrize(
    "neighbours",
    [
        ["5351105985"],
        ["5351105985", "5350777154", "5352383567"],
    ],
    ids=["a delivery of two", "the same folder, grown"],
)
def test_a_file_with_no_device_is_given_its_numbers_phone(client, tmp_path, neighbours):
    """Whatever else is in the delivery — the folder this was found in grew from 58 pairs to
    71 in an afternoon, and a second PC importing it later must reach the same phone."""
    folder = tmp_path / "active"
    folder.mkdir()
    _thin(folder, THIN_NUMBER)
    for phone in neighbours:
        _pair(folder, phone, device="Samsung SM-A326B", sdk="SDK 31", lang_pack="android")

    _run_import(folder)

    stored = _stored(THIN_NUMBER)
    assert {key: stored[key] for key in ITS_PHONE} == ITS_PHONE
    assert stored[DEVICE_MARK] is True, "a device of ours must not read as the registrator's"
    # …and the row carries it, so every dial from here sends it.
    sent = _fingerprint_of(THIN_NUMBER)
    assert {key: sent[key] for key in ITS_PHONE} == ITS_PHONE


def test_a_file_that_names_its_own_device_keeps_every_field(client, tmp_path):
    folder = tmp_path / "active"
    folder.mkdir()
    _pair(folder, "5351105985", **ON_THE_FILE)

    _run_import(folder)

    stored = _stored("5351105985")
    assert {key: stored[key] for key in ON_THE_FILE} == ON_THE_FILE
    assert DEVICE_MARK not in stored
    sent = _fingerprint_of("5351105985")
    assert {key: sent[key] for key in ON_THE_FILE} == ON_THE_FILE


def test_a_session_with_no_file_at_all_gets_its_numbers_phone_too(client, tmp_path):
    """The rebuilt sidecar wrote no device, and was dialled as a Windows desktop."""
    folder = tmp_path / "active"
    folder.mkdir()
    _forge_session(folder / f"{THIN_NUMBER}.session")  # no .json beside it
    _pair(folder, "5351105985")

    _run_import(folder)

    stored = _stored(THIN_NUMBER)
    assert stored[importing.REBUILT_MARK] is True
    assert {key: stored[key] for key in ITS_PHONE} == ITS_PHONE
    assert "the same on every PC" in stored["rebuilt_note"]
