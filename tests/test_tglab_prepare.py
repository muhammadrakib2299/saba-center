"""Preparing a real Telegram client for an account — routed through its exit, refused without one.

The launch itself (Telegram Portable, the Android emulator) is a shell-out that cannot run here,
so those are seams; what is tested is the contract that matters: a client is only ever prepared
behind the account's exit, the account's own details are surfaced for the hand sign-in, and no
exit means a refusal, never a direct-dial launch.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.domain.errors import ConflictError
from app.server.domain.sidecar import parse_sidecar
from app.server.domain.states import Availability, Liveness
from app.server.infra.models import Account, Base
from app.server.infra.secrets import secret_box
from app.server.infra.vault import Vault
from app.server.services import exit_bridge, softwares, tglab_prepare
from app.server.services import proxies as proxy_service


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", factory)
    secret_box.unlock(b"12345678901234567890123456789012")
    yield factory
    exit_bridge.stop_all()
    secret_box.lock()


def _seed(db, phone: str, *, iso: str | None, proxy: list | None, device: str | None = None):
    """An account on the exit ``proxy`` — its row, which is what a dial and the bridge read —
    with the same exit in its sidecar, as an import leaves it."""
    with db() as session:
        row = None
        if proxy is not None:
            value = parse_sidecar({"phone": phone, "proxy": proxy}).proxy
            row = proxy_service.get_or_create(session, value)
        session.add(
            Account(
                phone=phone,
                country_iso=iso,
                availability=Availability.SELLABLE,
                liveness=Liveness.ALIVE,
                vault_path=f"accounts/{phone}",
                proxy_id=row.id if row is not None else None,
            )
        )
        session.commit()
    sidecar: dict = {"phone": phone}
    if proxy is not None:
        sidecar["proxy"] = proxy
    if device is not None:
        sidecar["device"] = device
    path = Vault().sidecar_path(phone)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sidecar), encoding="utf-8")


def test_portable_is_prepared_through_the_exit_with_the_accounts_details(db, monkeypatch):
    _seed(
        db,
        "15551230001",
        iso="US",
        proxy=[2, "exit.example.net", 1080, True, "exit-username", "exit-password"],
        device="Samsung Galaxy S24",
    )
    launched: dict = {}

    def fake_launch(phone, *, deep_link=None):
        launched.update(phone=phone, deep_link=deep_link)
        return {"ok": True, "pid": 4242, "mode": "isolated"}

    monkeypatch.setattr(softwares, "launch_portable", fake_launch)
    try:
        result = tglab_prepare.prepare_portable("15551230001")
    finally:
        exit_bridge.stop_bridge("15551230001")

    assert result["client"] == "portable"
    # Launched for this account (always its own profile — `test_tglab_no_way_around_the_exit`),
    # handed the bridge's credential-free socks deep link.
    assert launched["phone"] == "15551230001"
    assert launched["deep_link"] == result["bridge"]["socks_url"]
    assert launched["deep_link"].startswith("tg://socks?server=127.0.0.1&port=")
    # The account's own details are surfaced for the hand sign-in — and no exit creds anywhere.
    assert result["account"]["country_name"] == "United States"
    assert result["account"]["device"]["device"] == "Samsung Galaxy S24"
    bridge_json = json.dumps(result["bridge"])
    assert "exit-password" not in bridge_json and "exit-username" not in bridge_json


def test_portable_refuses_an_account_with_no_exit(db, monkeypatch):
    _seed(db, "15551230002", iso="US", proxy=None)
    monkeypatch.setattr(
        softwares, "launch_portable", lambda **k: pytest.fail("must not launch without an exit")
    )
    with pytest.raises(ConflictError) as err:
        tglab_prepare.prepare_portable("15551230002")
    assert err.value.code == "tglab.no_exit"


def test_android_refuses_when_no_adb(db, monkeypatch):
    _seed(db, "15551230003", iso="GB", proxy=[2, "exit.example.net", 1080, True, "u", "p"])
    monkeypatch.setattr(softwares, "_find_adb_path", lambda: None)
    with pytest.raises(ConflictError) as err:
        tglab_prepare.prepare_android("15551230003")
    assert err.value.code == "tglab.no_adb"


def test_android_refuses_when_no_device(db, monkeypatch, tmp_path):
    _seed(db, "15551230004", iso="GB", proxy=[2, "exit.example.net", 1080, True, "u", "p"])
    monkeypatch.setattr(softwares, "_find_adb_path", lambda: tmp_path / "adb.exe")
    monkeypatch.setattr(tglab_prepare, "_pick_device", lambda adb: None)
    # No emulator installed either — with one, Open starts it and waits (test_tglab_opens_in_one_click).
    monkeypatch.setattr(softwares, "find_emulator", lambda: None)
    with pytest.raises(ConflictError) as err:
        tglab_prepare.prepare_android("15551230004")
    assert err.value.code == "tglab.no_device"
    # The bridge is only opened once a device is there to use it.
    assert exit_bridge.stop_bridge("15551230004") is False
